"""The worker: a tick every 20 seconds, each queueing the learners' notifications in the outbox, which the web process
drains. A tick that failed is logged and the next one runs as usual.

Run with ``PYTHONPATH=src python -m coach.worker.main``; the settings come from the environment over ``.env``."""

import asyncio
import logging
import os
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path

from coach.settings import Settings, read_env_file
from coach.store.content import ContentCache
from coach.store.db import open_pool
from coach.worker.tick import tick

log = logging.getLogger(__name__)

TICK_EVERY_SECONDS = 20


async def run(
    settings: Settings,
    *,
    clock: Callable[[], datetime],
    sleep: Callable[[float], Awaitable[None]],
    ticks: int | None = None,
) -> None:
    """Tick at ``clock()`` every ``TICK_EVERY_SECONDS``; after ``ticks`` ticks when given, else for ever."""
    pool = await open_pool(settings.database_url)
    contents = ContentCache()
    try:
        done = 0
        while True:
            try:
                stats = await tick(pool, contents, clock())
            except Exception:
                log.exception("the tick failed")
            else:
                log.info("tick: %s", stats)
            done += 1
            if ticks is not None and done >= ticks:
                return
            await sleep(TICK_EVERY_SECONDS)
    finally:
        await pool.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    env_path = Path(".env")
    env_file = read_env_file(env_path) if env_path.exists() else {}
    settings = Settings.from_env({**env_file, **os.environ})
    asyncio.run(run(settings, clock=lambda: datetime.now(UTC), sleep=asyncio.sleep))
