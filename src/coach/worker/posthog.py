"""The learners' events, and a few of the server, forwarded to PostHog Cloud for the founder's charts: after each tick
the worker sends the events that wait, in the order of their ids. The database stays the source of truth; what the copy
holds is decided in ``coach.worker.posthog_events``. Off without ``COACH_POSTHOG_KEY``: then nothing is built, read or
sent.

An event is marked as sent only after PostHog took it, so none is lost; one sent twice, after an answer that never
arrived, has the same uuid, name, person and time, and PostHog removes the duplicate in the end; until then its charts
can count both copies. Nothing here holds a transaction or a lock while it waits for PostHog, and no failure reaches the
worker's loop: the events wait and the next try comes later.

An error logged here becomes an event of the server itself (``coach.store.server_errors``), sent from here in its turn.
So that this never feeds itself, a server's event PostHog drops is a warning, not an error, and one it takes does not
start the waits over from a minute.

The request is Capture v1's, https://posthog.com/docs/api/capture-v1."""

import asyncio
import json
import logging
import random
import re
import time
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Any
from uuid import uuid4

import httpx2

from coach.settings import Settings
from coach.store import forward as store
from coach.store.db import Pool
from coach.store.forward import Waiting
from coach.worker.posthog_events import event, rfc3339

log = logging.getLogger(__name__)

PATH = "/i/v1/analytics/events"
CLIENT = "pocket-coach/1.0"  # the User-Agent, and the library PostHog names on each event
PER_REQUEST = 200  # events
PER_RUN = 1000
TIMEOUT_SECONDS = 10.0  # for a whole request, its answer included
RUN_SECONDS = 15.0  # no further request starts after this: the next tick waits for a run
BACK_OFF_FROM, BACK_OFF_TO = timedelta(minutes=1), timedelta(hours=1)
LONGEST_WAIT = timedelta(days=1)  # for a Retry-After longer than an hour
FINAL_STATUSES = frozenset({400, 401, 402, 413, 415})  # a retry cannot cure these: sleep for BACK_OFF_TO
_LABEL = re.compile(r"[a-z0-9_]{1,60}")


@dataclass
class _Request:
    """A request PostHog has not answered for every event: tried again under the same id, for the events left."""

    ids: list[int]
    id: str
    attempt: int = 0


@dataclass(frozen=True)
class _Taken:
    events: int
    learners: int  # those of them that are a learner's


def open_client() -> httpx2.AsyncClient:
    """It follows no redirect, which could take the events and the token elsewhere, and retries nothing by itself."""
    return httpx2.AsyncClient(timeout=TIMEOUT_SECONDS)


def forwarder(settings: Settings, pool: Pool, clock: Callable[[], datetime]) -> "Forwarder | None":
    """The worker's forwarder, or None when it is off; one line in the log says which."""
    if settings.posthog_key is None:
        log.info("forwarding events to PostHog is off: COACH_POSTHOG_KEY is not set")
        return None
    log.info("forwarding events to PostHog is on, to %s", settings.posthog_host)
    return Forwarder(
        pool, open_client(), settings.posthog_key, settings.posthog_host, clock, admin_chat_id=settings.admin_chat_id
    )


class Forwarder:
    def __init__(
        self,
        pool: Pool,
        http: httpx2.AsyncClient,
        key: str,
        host: str,
        clock: Callable[[], datetime],
        *,
        admin_chat_id: int | None = None,
        jitter: Callable[[], float] = random.random,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._pool, self._http, self._key, self._url = pool, http, key, host.rstrip("/") + PATH
        self._clock, self._jitter, self._monotonic = clock, jitter, monotonic
        self._admin = admin_chat_id  # its learner is marked as internal
        self._open: list[_Request] = []
        self._failures = 0  # in a row, without one learner's event taken
        self._not_before: datetime | None = None
        self._themes: frozenset[str] | None = None  # the stored theme ids, read once in a run that sends something

    async def aclose(self) -> None:
        await self._http.aclose()

    async def run(self, now: datetime) -> None:
        """Send what waits, at most ``PER_RUN`` events, unless an earlier failure still has it wait. Never raises."""
        if self._not_before is not None and now < self._not_before:
            return
        self._themes = None
        try:
            await self._send_waiting()
        except Exception as exc:  # noqa: BLE001 - only its class is logged: its text could quote a row or the token
            self._back_off(type(exc).__name__)

    async def _send_waiting(self) -> None:
        left, until = PER_RUN, self._monotonic() + RUN_SECONDS
        learners, again = 0, 0  # the learners' events taken, and all those to be sent again
        for request in list(self._open):  # these first; new events still follow, so one refused for ever stops no other
            if len(request.ids) > left or self._monotonic() >= until:
                break
            rows = await store.still_waiting(self._pool, request.ids, admin=self._admin)
            if not rows:
                self._open.remove(request)
                continue
            left -= len(rows)
            took = await self._send(request, rows)
            if took is None:
                return
            learners, again = learners + took.learners, again + len(rows) - took.events
        while left > 0 and self._monotonic() < until:
            held = [each for request in self._open for each in request.ids]
            rows = await store.waiting(self._pool, min(PER_REQUEST, left), but=held, admin=self._admin)
            if not rows:
                break
            left -= len(rows)
            request = _Request([row.id for row in rows], str(uuid4()))
            self._open.append(request)
            took = await self._send(request, rows)
            if took is None:
                return
            learners, again = learners + took.learners, again + len(rows) - took.events
            if took.events < len(rows):
                break
        if learners or not again:
            self._failures = 0
        if again:
            self._back_off(f"PostHog could not store {again} events yet")
        else:
            self._not_before = None

    async def _send(self, request: _Request, rows: Sequence[Waiting]) -> _Taken | None:
        """Send ``rows`` and mark those PostHog is done with; how many they are, the others staying in ``request``.
        None when the whole request failed: nothing is marked and the next run is put off."""
        request.ids, request.attempt = [row.id for row in rows], request.attempt + 1
        if self._themes is None:
            self._themes = await store.theme_ids(self._pool)
        events = [event(row, self._themes) for row in rows]
        try:
            async with asyncio.timeout(TIMEOUT_SECONDS):
                response = await self._post(request, events)
        except (httpx2.HTTPError, TimeoutError) as exc:
            self._back_off(type(exc).__name__)
            return None
        if response.status_code in FINAL_STATUSES:
            self._open.remove(request)  # the next try is a new request
            self._put_off(BACK_OFF_TO, _status(response))
            return None
        if response.status_code != 200:
            self._back_off(_status(response), at_least=_retry_after(response, self._clock()))
            return None
        results = _object(response).get("results")
        if not isinstance(results, dict):
            self._back_off("status 200 without results")
            return None
        done: list[int] = []
        learners = 0
        dropped: list[Any] = []
        level = logging.WARNING  # of the line about dropped events: an error once a learner's is among them
        warned: list[Any] = []
        for row, sent in zip(rows, events, strict=True):
            answer = results.get(sent["uuid"])
            if not isinstance(answer, dict) or answer.get("result") == "retry":
                continue
            done.append(row.id)  # "drop" too, which must not be sent again, and a result the documentation may add
            learners += row.person is not None
            if answer.get("result") == "drop" and row.person is not None:
                level = logging.ERROR
            if answer.get("result") in ("drop", "warning"):
                (dropped if answer["result"] == "drop" else warned).append(answer.get("details"))
        await store.mark(self._pool, done, self._clock())
        request.ids = [row.id for row in rows if row.id not in set(done)]
        if not request.ids:
            self._open.remove(request)
        if dropped:
            log.log(level, "PostHog dropped %d of %d events: %s", len(dropped), len(rows), _tally(dropped))
        if warned:
            log.warning("PostHog warned about %d of %d events: %s", len(warned), len(rows), _tally(warned))
        return _Taken(len(done), learners)

    async def _post(self, request: _Request, events: list[dict[str, Any]]) -> httpx2.Response:
        now = rfc3339(self._clock())
        headers = {
            "Authorization": f"Bearer {self._key}",
            "Content-Type": "application/json",
            "User-Agent": CLIENT,
            "PostHog-Sdk-Info": CLIENT,
            "PostHog-Request-Id": request.id,
            "PostHog-Attempt": str(request.attempt),
            "PostHog-Request-Timestamp": now,
        }
        body = json.dumps({"created_at": now, "batch": events}, separators=(",", ":"))
        return await self._http.post(self._url, content=body.encode(), headers=headers)

    def _back_off(self, why: str, *, at_least: timedelta = timedelta(0)) -> None:
        """Put the next run off by a minute, doubled with every failure in a row up to an hour, and a random part."""
        wait = BACK_OFF_FROM * 2 ** min(self._failures, 6) * (1 + self._jitter() / 4)
        self._failures += 1
        self._put_off(max(min(wait, BACK_OFF_TO), at_least), why)

    def _put_off(self, wait: timedelta, why: str) -> None:
        self._not_before = self._clock() + wait
        log.error("events were not forwarded to PostHog: %s; the next try in %d seconds", why, wait.total_seconds())


def _object(response: httpx2.Response) -> dict[str, Any]:
    """The answer's JSON object; an empty one when it holds something else, as a proxy's error page does."""
    try:
        body = response.json()
    except (ValueError, RecursionError):
        return {}
    return body if isinstance(body, dict) else {}


def _status(response: httpx2.Response) -> str:
    """The status, with PostHog's own tag of the error."""
    tag = _object(response).get("error")
    return f"status {response.status_code}" + (f" {_tag(tag)}" if tag is not None else "")


def _tag(value: Any) -> str:
    return value if isinstance(value, str) and _LABEL.fullmatch(value) else "(no tag)"


def _tally(details: Iterable[Any]) -> str:
    return ", ".join(f"{tag} {count}" for tag, count in Counter(map(_tag, details)).most_common(5))


def _retry_after(response: httpx2.Response, now: datetime) -> timedelta:
    """How long the answer's Retry-After, in seconds or as a date, asks to wait; nothing without one."""
    value = response.headers.get("Retry-After", "").strip()
    try:
        if value.isdecimal():
            wait = timedelta(seconds=min(int(value), LONGEST_WAIT.total_seconds()))
        else:
            at = parsedate_to_datetime(value)
            wait = (at if at.tzinfo is not None else at.replace(tzinfo=UTC)) - now
    except (TypeError, ValueError):
        return timedelta(0)
    return min(max(wait, timedelta(0)), LONGEST_WAIT)
