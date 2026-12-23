"""Long polling, for development: the bot's own dispatcher and Sender over getUpdates, with the outbox drained beside
it as the web process drains it. A webhook still set would make Telegram refuse getUpdates, and ``start_polling`` never
deletes one, so it is deleted first, keeping the updates waiting.

Run with ``PYTHONPATH=src python -m coach.bot.poll``; the settings come from the environment over ``.env``."""

import asyncio
import contextlib
import logging
import os
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.base import BaseSession
from aiogram.enums import ParseMode

from coach.bot import asking
from coach.bot.app import ALLOWED_UPDATES, Deps, bot_username, build_dispatcher, set_commands, system_seed
from coach.bot.sender import Sender
from coach.bot.session import telegram_session
from coach.settings import Settings, read_env_file
from coach.store import outbox
from coach.store.content import ContentCache
from coach.store.db import open_pool

log = logging.getLogger(__name__)

DRAIN_EVERY_SECONDS = 1.0  # as the web process


async def _drain_forever(deps: Deps, bot: Bot) -> None:
    while True:
        await asyncio.sleep(DRAIN_EVERY_SECONDS)  # the module value, read on every turn
        try:
            await outbox.drain_once(deps.pool, bot, deps.sender, deps.clock())
        except Exception:
            log.exception("outbox drain failed")


async def main(
    settings: Settings, *, session: BaseSession | None = None, clock: Callable[[], datetime] | None = None
) -> None:
    now = clock or (lambda: datetime.now(UTC))
    pool = await open_pool(settings.database_url)
    bot = Bot(
        settings.bot_token,
        session=telegram_session(session),
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    try:
        deps = Deps(
            pool=pool,
            contents=ContentCache(),
            sender=Sender(pool, clock=now),
            clock=now,
            settings=settings,
            bot_username=await bot_username(bot),
            seeds=system_seed,
        )
        dp = build_dispatcher(deps)
        await bot.delete_webhook(drop_pending_updates=False)
        await set_commands(bot)
        deps.ask = asking.open_desk(settings, pool, deps.contents, deps.sender, now)
        drain = asyncio.create_task(_drain_forever(deps, bot))
        try:
            await dp.start_polling(bot, allowed_updates=ALLOWED_UPDATES)
        finally:
            drain.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await drain
            if deps.ask is not None:
                await deps.ask.aclose()
    finally:
        await bot.session.close()
        await pool.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    env_path = Path(".env")
    env_file = read_env_file(env_path) if env_path.exists() else {}
    asyncio.run(main(Settings.from_env({**env_file, **os.environ})))
