"""The dispatcher: the learner's handlers, then a catch-all that answers any other tap as an old button, in the
language of the learner who tapped it, or of a stranger's Telegram. No errors handler: a handler's exception leaves
``feed_update`` for the webhook route or the poller to deal with."""

import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from aiogram import Bot, Dispatcher, Router
from aiogram.types import BotCommand, CallbackQuery

from coach.bot.asking import Desk
from coach.bot.handlers import build_router
from coach.bot.sender import Sender
from coach.flow.out import Toast
from coach.render import texts, texts_en, texts_ru
from coach.settings import Settings
from coach.store.content import ContentCache
from coach.store.db import Pool
from coach.store.learners import stored_language_code

ALLOWED_UPDATES = ["message", "callback_query", "my_chat_member"]  # what Telegram sends, by webhook or long polling


@dataclass
class Deps:
    pool: Pool
    contents: ContentCache
    sender: Sender
    clock: Callable[[], datetime]
    settings: Settings
    bot_username: str  # read from Telegram at start-up (``bot_username``): invite links name it
    seeds: Callable[[], int]  # a fresh seed on each call, for the invite codes; ``system_seed`` in production
    ask: Desk | None = None  # learners' questions to the coach; None while they are off (``asking.open_desk``)


def system_seed() -> int:
    """A seed from the system's own randomness, so no one can foresee the invite codes drawn from it."""
    return secrets.randbits(64)


async def bot_username(bot: Bot) -> str:
    """The bot's username, asked of Telegram once; every bot has one, and an invite link cannot do without it."""
    me = await bot.me()
    if me.username is None:
        raise RuntimeError("Telegram gave the bot no username, so no invite link can name it")
    return me.username


def build_dispatcher(deps: Deps) -> Dispatcher:
    dp = Dispatcher()
    dp.include_router(build_router(deps))
    catch_all = Router(name="catch_all")

    async def on_old_button(query: CallbackQuery, bot: Bot) -> None:
        user = query.from_user
        code = await stored_language_code(deps.pool, user.id, stranger=user.language_code)
        old = [Toast(texts.of(code).TOAST_OLD_BUTTON)]
        await deps.sender.deliver(bot, query.from_user.id, 0, old, callback_query_id=query.id)

    catch_all.callback_query.register(on_old_button)
    dp.include_router(catch_all)
    return dp


async def set_commands(bot: Bot) -> None:
    """The bot's command menu, for every chat: /menu alone, whose message carries a button for every screen (the
    founder, 2026-12-22). /start and the old commands (/today, /plan, /stats, /profile, /friends, /help) still work
    when typed, so an old message's link never breaks, but the bot lists and names only /menu. Described in Russian,
    and in English for a user whose Telegram is in English: Telegram picks the list by his client's language, which
    the language he chose in the menu does not change."""
    await bot.set_my_commands([BotCommand(command="menu", description=texts_ru.CMD_MENU)])
    await bot.set_my_commands([BotCommand(command="menu", description=texts_en.CMD_MENU)], language_code="en")
