"""The errors of a process as events: while ``ServerErrors`` runs, every log record of level ERROR and above becomes one
``server_error`` event without a learner, in the web process and in the worker.

An event says only where the record was logged and the class of its exception. The message, its arguments and the
traceback are never read: they can quote a learner's text or a key.

It must not hurt the process it watches. The handler puts a small tuple on a bounded queue and returns; a task of its
own writes the rows every second. At most ``PER_MINUTE`` rows are written in any minute; whatever is not written, for
that or because the queue was full or the database failed, is counted, and the next row carries the count as
``skipped``. Its own trouble is one WARNING a minute at most, and nothing logged while it writes is recorded."""

import asyncio
import contextlib
import logging
import threading
import time
from collections import deque
from collections.abc import Callable, Sequence
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from psycopg.types.json import Jsonb

from coach.store.db import Pool

log = logging.getLogger(__name__)

SERVER_ERROR = "server_error"  # the event's kind
ROOT = ""  # the root logger's name for ``logging.getLogger``
PER_MINUTE = 20  # rows
QUEUE_MOST = 100  # records waiting for the next write
WRITE_EVERY_SECONDS = 1.0
CONNECT_SECONDS, WRITE_SECONDS = 5.0, 10.0  # for a connection of the pool, and for a write with it
STOP_SECONDS = 2.0
_CANCEL_SECONDS = 0.05  # the end of the time to stop, kept for a write that has to be cancelled
_MINUTE = 60.0

_INSERT = "insert into coach.event (learner_id, at, kind, data) values (null, %s, %s, %s)"
_SEEN = "_coach_server_errors"  # set on a record: the handler that has it already
_writing: ContextVar[bool] = ContextVar("writing_server_errors", default=False)


@dataclass(frozen=True)
class _Error:
    at: float  # the record's own time, in seconds since the epoch
    logger: str
    func: str
    line: int
    type: str


class _Handler(logging.Handler):
    """Keeps each record's five facts for the writer. Safe from any thread, and never raises.

    The guard is re-entrant: a garbage collection may run wherever Python allocates, and asyncio logs the failed tasks
    it frees, so ``emit`` can be called by the very thread that is inside ``emit`` or ``take``."""

    def __init__(self) -> None:
        super().__init__(logging.ERROR)
        self._guard = threading.RLock()
        self._waiting: list[_Error] = []
        self._dropped = 0

    def emit(self, record: logging.LogRecord) -> None:
        if _writing.get():
            return
        try:
            if getattr(record, _SEEN, None) is self:  # from a logger listened on, and again from one above it
                return
            setattr(record, _SEEN, self)
            raised = record.exc_info[0] if record.exc_info else None
            error = _Error(
                at=record.created,
                logger=record.name,
                func=(record.funcName or "none").strip("<>"),  # "<module>" at module level
                line=record.lineno,
                type="none" if raised is None else raised.__name__,
            )
            with self._guard:
                if len(self._waiting) < QUEUE_MOST:
                    self._waiting.append(error)
                else:
                    self._dropped += 1
        except Exception:  # noqa: BLE001, S110 - the code that logged must go on, and there is nobody to tell
            pass

    def take(self) -> tuple[list[_Error], int]:
        """The records that wait, and how many came after them and found the queue full."""
        fresh: list[_Error] = []
        with self._guard:  # nothing is allocated in here, so nothing can be logged between a read and its reset
            waiting = self._waiting
            self._waiting = fresh
            dropped = self._dropped
            self._dropped = 0
        return waiting, dropped


class ServerErrors:
    """The handler on the ``loggers`` and the task that writes what it kept, from ``start`` to ``stop``; both are called
    while ``pool`` is open. The root logger hears every logger but those that do not propagate to it, which have to be
    named; a record that reaches two of them is recorded once."""

    def __init__(
        self,
        pool: Pool,
        *,
        loggers: Sequence[str] = (ROOT,),
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._pool, self._monotonic = pool, monotonic
        self._loggers = [logging.getLogger(name) for name in loggers]
        self._handler = _Handler()
        self._stopping = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._written: deque[float] = deque()  # when each row of the last minute was written
        self._skipped = 0  # not written since the last row that was
        self._untold = 0  # not written since the last warning
        self._told_at: float | None = None

    def start(self) -> None:
        self._task = asyncio.create_task(self._run())
        for logger in self._loggers:
            logger.addHandler(self._handler)

    async def stop(self, within: float = STOP_SECONDS) -> None:
        """Take no more records, and write those that wait if ``within`` seconds are enough."""
        for logger in self._loggers:
            logger.removeHandler(self._handler)
        self._stopping.set()
        if self._task is None:
            return
        await asyncio.wait({self._task}, timeout=max(0.0, within - _CANCEL_SECONDS))
        if not self._task.done():
            self._task.cancel()
            await asyncio.wait({self._task}, timeout=_CANCEL_SECONDS)

    async def flush(self) -> None:
        """Write what waits, as far as the minute's limit allows. Never raises."""
        errors, dropped = self._handler.take()
        now = self._monotonic()
        while self._written and now - self._written[0] >= _MINUTE:
            self._written.popleft()
        room = PER_MINUTE - len(self._written)
        rows, skipped = [_row(error) for error in errors[:room]], len(errors[room:]) + dropped
        if rows:
            if self._skipped:
                rows[0][2].obj["skipped"] = self._skipped
            if await self._write(rows):
                self._written.extend([now] * len(rows))
                self._skipped = 0
            else:
                skipped += len(rows)
        self._skipped += skipped
        self._untold += skipped
        if self._untold and (self._told_at is None or now - self._told_at >= _MINUTE):
            log.warning("errors not recorded as events: %d", self._untold)
            self._untold, self._told_at = 0, now

    async def _run(self) -> None:
        while True:
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(WRITE_EVERY_SECONDS):
                    await self._stopping.wait()
            last = self._stopping.is_set()
            await self.flush()
            if last:
                return

    async def _write(self, rows: list[tuple[datetime, str, Jsonb]]) -> bool:
        token = _writing.set(True)
        try:
            async with (
                asyncio.timeout(WRITE_SECONDS),
                self._pool.connection(timeout=CONNECT_SECONDS) as conn,
                conn.cursor() as cur,
            ):
                await cur.executemany(_INSERT, rows)
        except Exception:  # noqa: BLE001 - the rows are counted as skipped, and the warning tells
            return False
        finally:
            _writing.reset(token)
        return True


def _row(error: _Error) -> tuple[datetime, str, Jsonb]:
    data: dict[str, Any] = {"logger": error.logger, "func": error.func, "line": error.line, "type": error.type}
    return datetime.fromtimestamp(error.at, UTC), SERVER_ERROR, Jsonb(data)
