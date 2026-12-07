"""Long polling, for development: the bot's own dispatcher and Sender over getUpdates. A webhook still set would make
Telegram refuse getUpdates, and ``start_polling`` never deletes one, so it is deleted first, keeping the updates
waiting.

Run with ``PYTHONPATH=src python -m coach.bot.poll``; the settings come from the environment over ``.env``."""

import asyncio
import logging
import os
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.base import BaseSession
from aiogram.enums import ParseMode

from coach.bot.app import Deps, build_dispatcher, set_commands
from coach.bot.sender import Sender
from coach.settings import Settings, read_env_file
from coach.store.content import ContentCache
from coach.store.db import open_pool


async def main(
    settings: Settings, *, session: BaseSession | None = None, clock: Callable[[], datetime] | None = None
) -> None:
    now = clock or (lambda: datetime.now(UTC))
    pool = await open_pool(settings.database_url)
    bot = Bot(settings.bot_token, session=session, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    try:
        deps = Deps(pool=pool, contents=ContentCache(), sender=Sender(pool, clock=now), clock=now, settings=settings)
        dp = build_dispatcher(deps)
        await bot.delete_webhook(drop_pending_updates=False)
        await set_commands(bot)
        await dp.start_polling(bot, allowed_updates=["message", "callback_query", "my_chat_member"])
    finally:
        await bot.session.close()
        await pool.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    env_path = Path(".env")
    env_file = read_env_file(env_path) if env_path.exists() else {}
    asyncio.run(main(Settings.from_env({**env_file, **os.environ})))
