"""The worker: a tick every 20 seconds, each queueing the learners' notifications in the outbox, which the web process
drains. A tick that failed is logged and the next one runs as usual. After each tick the night's writing is poked
(``coach.pipeline.night``): from 00:10 UTC it writes, once a night, exercises for the learners' own topics, beside the
ticks, which it never stops; it is off unless its settings turn it on. On Mondays the founder's report goes out
(``coach.worker.numbers``), when his chat is set. Last, the events that wait go to PostHog
(``coach.worker.posthog``), when its key is set.

Run with ``PYTHONPATH=src python -m coach.worker.main``; the settings come from the environment over ``.env``."""

import asyncio
import logging
import os
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path

from coach.pipeline.night import NightStarter, night_starter
from coach.settings import Settings, read_env_file
from coach.store.content import ContentCache
from coach.store.db import Pool, open_pool
from coach.store.server_errors import ServerErrors
from coach.worker import numbers
from coach.worker.posthog import Forwarder, forwarder
from coach.worker.tick import tick

log = logging.getLogger(__name__)

TICK_EVERY_SECONDS = 20

NightFactory = Callable[[Settings, Pool, Callable[[], datetime]], NightStarter | None]
ForwarderFactory = Callable[[Settings, Pool, Callable[[], datetime]], Forwarder | None]


async def run(
    settings: Settings,
    *,
    clock: Callable[[], datetime],
    sleep: Callable[[float], Awaitable[None]],
    ticks: int | None = None,
    night: NightFactory = night_starter,
    posthog: ForwarderFactory = forwarder,
) -> None:
    """Tick at ``clock()`` every ``TICK_EVERY_SECONDS``; after ``ticks`` ticks when given, else for ever. ``night``
    builds the night's starter from the settings, the pool and the clock, or gives None when the night is off; the
    starter is poked at ``clock()`` after every tick, and closed, with any night it is running, on the way out.
    ``posthog`` likewise builds what forwards the events to PostHog, or gives None when that is off. While the pool is
    open, the errors logged are recorded as events (``coach.store.server_errors``)."""
    pool = await open_pool(settings.database_url)
    errors = ServerErrors(pool)
    contents = ContentCache(names_hidden=settings.hide_game_names == "all")
    starter: NightStarter | None = None
    events: Forwarder | None = None
    try:
        errors.start()
        starter = night(settings, pool, clock)
        events = posthog(settings, pool, clock)
        done = 0
        while True:
            now = clock()
            try:
                stats = await tick(pool, contents, now)
            except Exception:
                log.exception("the tick failed")
            else:
                log.info("tick: %s", stats)
            await numbers.weekly(pool, settings, now)
            if starter is not None:
                starter.poke(clock())
            if events is not None:
                await events.run(clock())
            done += 1
            if ticks is not None and done >= ticks:
                return
            await sleep(TICK_EVERY_SECONDS)
    finally:
        try:
            if starter is not None:
                await starter.aclose()
        finally:
            try:
                if events is not None:
                    await events.aclose()
            finally:
                try:
                    await errors.stop()
                finally:
                    await pool.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    env_path = Path(".env")
    env_file = read_env_file(env_path) if env_path.exists() else {}
    settings = Settings.from_env({**env_file, **os.environ})
    asyncio.run(run(settings, clock=lambda: datetime.now(UTC), sleep=asyncio.sleep))
