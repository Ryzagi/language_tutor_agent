"""The errors of a process recorded as events without a learner."""

import asyncio
import contextlib
import logging
from types import SimpleNamespace

import pytest
from aiogram import Dispatcher
from aiogram.exceptions import TelegramNetworkError
from aiogram.methods import GetUpdates
from aiogram.utils.backoff import BackoffConfig

import coach.web.app as web_app
import coach.worker.main as worker_main
from coach.settings import Settings
from coach.store import server_errors
from coach.store.server_errors import PER_MINUTE, QUEUE_MOST, ServerErrors
from tests.shell.conftest import T0, TOKEN, RecordingSession

log = logging.getLogger("some.module")


class Monotonic:
    now = 0.0

    def __call__(self):
        return self.now


async def recorded(pool):
    async with pool.connection() as conn:
        query = "select learner_id, data from coach.event where kind = 'server_error' order by id"
        rows = await (await conn.execute(query)).fetchall()
    assert all(row["learner_id"] is None for row in rows)
    return [row["data"] for row in rows]


@pytest.fixture
def time():
    return Monotonic()


@pytest.fixture
async def errors(pool, time, monkeypatch):
    """Running, with its own task asleep: a test calls ``flush``."""
    monkeypatch.setattr(server_errors, "WRITE_EVERY_SECONDS", 3600.0)
    running = ServerErrors(pool, monotonic=time)
    running.start()
    yield running
    await running.stop()


async def test_a_record_leaves_its_place_and_the_exceptions_class_and_nothing_it_says(pool, errors, caplog):
    secret = "sekret-79161234567"
    try:
        raise ValueError(secret)
    except ValueError:
        log.exception("he typed %s and " + secret, secret, extra={"more": secret})
    log.critical("%s", secret)
    log.warning(secret)  # below ERROR
    top = {"name": "top", "levelno": logging.ERROR, "levelname": "ERROR", "funcName": "<module>", "lineno": 3}
    logging.getLogger().handle(logging.makeLogRecord(top))
    await errors.flush()
    rows = await recorded(pool)
    here = "test_a_record_leaves_its_place_and_the_exceptions_class_and_nothing_it_says"
    assert [(r["logger"], r["func"], r["type"]) for r in rows] == [
        ("some.module", here, "ValueError"),
        ("some.module", here, "none"),
        ("top", "module", "none"),
    ]
    assert all(set(r) == {"logger", "func", "line", "type"} and isinstance(r["line"], int) for r in rows)
    async with pool.connection() as conn:
        everything = await (await conn.execute("select e::text as line from coach.event e")).fetchall()
    assert secret not in repr(everything)


async def test_a_flood_is_capped_and_the_next_row_says_how_many_were_skipped(pool, errors, time, caplog):
    for _ in range(QUEUE_MOST + 30):  # the last 30 find the queue full
        log.error("x")
    await errors.flush()
    rows = await recorded(pool)
    assert len(rows) == PER_MINUTE == 20 and not any("skipped" in row for row in rows)
    time.now = 59.0
    log.error("x")
    await errors.flush()
    assert len(await recorded(pool)) == 20
    time.now = 60.0
    log.error("x")
    log.error("x")
    await errors.flush()
    assert [row.get("skipped") for row in (await recorded(pool))[20:]] == [111, None]
    warned = [r.getMessage() for r in caplog.records if r.name == server_errors.__name__]
    assert warned == ["errors not recorded as events: 110", "errors not recorded as events: 1"]


async def test_a_failing_pool_raises_nothing_logs_no_error_and_warns_once_a_minute(pool, time, caplog):
    class Pool:
        broken = True

        def connection(self, timeout):
            if self.broken:
                logging.getLogger("psycopg.pool").error("logged while a row is written")
                raise RuntimeError("no database")
            return pool.connection(timeout)

    broken = Pool()
    errors = ServerErrors(broken, monotonic=time)
    logging.getLogger().addHandler(errors._handler)
    try:
        for _ in range(3):
            log.error("x")
            await errors.flush()
            time.now += 25
        mine = [r for r in caplog.records if r.name == server_errors.__name__]
        assert [(r.levelname, r.getMessage()) for r in mine] == [("WARNING", "errors not recorded as events: 1")]
        broken.broken = False
        log.error("x")
        await errors.flush()
        assert [(row["logger"], row["skipped"]) for row in await recorded(pool)] == [("some.module", 3)]
        assert [r.getMessage() for r in caplog.records if r.name == server_errors.__name__][1:] == [
            "errors not recorded as events: 2"
        ]
    finally:
        logging.getLogger().removeHandler(errors._handler)


async def test_a_record_that_cannot_be_read_does_not_reach_the_code_that_logged(errors):
    record = logging.makeLogRecord({"levelno": logging.ERROR, "exc_info": ("no class",)})
    errors._handler.handle(record)


async def test_stopping_writes_what_waits_and_never_takes_longer_than_it_may(pool, monkeypatch):
    errors = ServerErrors(pool)
    errors.start()
    log.error("x")
    await errors.stop()
    log.error("after")
    assert len(await recorded(pool)) == 1 and errors._handler not in logging.getLogger().handlers

    async def hang(rows):
        await asyncio.Event().wait()

    stuck = ServerErrors(pool)
    monkeypatch.setattr(stuck, "_write", hang)
    stuck.start()
    log.error("x")
    began = asyncio.get_running_loop().time()
    await stuck.stop(0.25)
    assert asyncio.get_running_loop().time() - began < 1 and stuck._task.cancelled()


async def test_a_failed_long_poll_is_recorded_as_aiograms_dispatcher(pool, errors):
    class Bot:
        id, session, calls = 1, SimpleNamespace(timeout=60), 0

        async def __call__(self, method, **kwargs):
            self.calls += 1
            if self.calls == 1:
                raise TelegramNetworkError(method=GetUpdates(), message="the token 123:SECRET timed out")
            return ["update"]

    quick = BackoffConfig(min_delay=0.001, max_delay=0.002, factor=1.1, jitter=0)
    updates = Dispatcher._listen_updates(Bot(), backoff_config=quick)
    with contextlib.suppress(AttributeError):  # the plain string has no update_id
        assert await anext(updates) == "update"
    await updates.aclose()
    await errors.flush()
    (row,) = await recorded(pool)
    assert (row["logger"], row["func"], row["type"]) == ("aiogram.dispatcher", "_listen_updates", "none")
    assert "SECRET" not in repr(row)


async def test_the_web_process_records_its_errors_until_it_stops(pool):
    settings = Settings(
        bot_token=TOKEN, database_url=pool.conninfo, webhook_url="https://coach.example/t", webhook_secret="s"
    )
    app = web_app.create_app(settings, session=RecordingSession(), clock=lambda: T0)
    before = list(logging.getLogger().handlers)
    async with app.router.lifespan_context(app):
        log.error("x")
    assert [row["logger"] for row in await recorded(pool)] == ["some.module"]
    assert logging.getLogger().handlers == before


async def test_the_worker_records_a_tick_that_failed(pool, monkeypatch):
    async def tick(*args):
        raise KeyError("what he typed")

    monkeypatch.setattr(worker_main, "tick", tick)
    before = list(logging.getLogger().handlers)
    settings = Settings(bot_token=TOKEN, database_url=pool.conninfo)
    await worker_main.run(settings, clock=lambda: T0, sleep=asyncio.sleep, ticks=1)
    (row,) = await recorded(pool)
    assert (row["logger"], row["func"], row["type"]) == ("coach.worker.main", "run", "KeyError")
    assert logging.getLogger().handlers == before
