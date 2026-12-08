"""The dispatcher: the learner's handlers, then a catch-all that answers any other tap as an old button. No errors
handler: a handler's exception leaves ``feed_update`` for the webhook route or the poller to deal with."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from aiogram import Bot, Dispatcher, Router
from aiogram.types import BotCommand, CallbackQuery

from coach.bot.handlers import build_router
from coach.bot.sender import Sender
from coach.flow.out import Toast
from coach.render import texts_ru
from coach.settings import Settings
from coach.store.content import ContentCache
from coach.store.db import Pool

ALLOWED_UPDATES = ["message", "callback_query", "my_chat_member"]  # what Telegram sends, by webhook or long polling


@dataclass
class Deps:
    pool: Pool
    contents: ContentCache
    sender: Sender
    clock: Callable[[], datetime]
    settings: Settings


def build_dispatcher(deps: Deps) -> Dispatcher:
    dp = Dispatcher()
    dp.include_router(build_router(deps))
    catch_all = Router(name="catch_all")

    async def on_old_button(query: CallbackQuery, bot: Bot) -> None:
        old = [Toast(texts_ru.TOAST_OLD_BUTTON)]
        await deps.sender.deliver(bot, query.from_user.id, 0, old, callback_query_id=query.id)

    catch_all.callback_query.register(on_old_button)
    dp.include_router(catch_all)
    return dp


async def set_commands(bot: Bot) -> None:
    """The bot's command menu (§17), in this order, for every chat."""
    commands = [
        ("start", texts_ru.CMD_START),
        ("today", texts_ru.CMD_TODAY),
        ("plan", texts_ru.CMD_PLAN),
        ("stats", texts_ru.CMD_STATS),
        ("profile", texts_ru.CMD_PROFILE),
        ("help", texts_ru.CMD_HELP),
    ]
    await bot.set_my_commands([BotCommand(command=command, description=text) for command, text in commands])
