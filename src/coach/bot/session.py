"""The bot's connection to Telegram's servers."""

from __future__ import annotations

from typing import TYPE_CHECKING

from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.methods import GetUpdates, TelegramMethod
from aiogram.methods.base import TelegramType

if TYPE_CHECKING:
    from aiogram import Bot
    from aiogram.client.session.base import BaseSession

# Telegram answers a long poll the moment the poll's time is up: 10.001 seconds for a 10-second poll, measured on the
# server on 2026-12-23. An answer that has not come this long after that moment is not coming.
POLL_GRACE_SECONDS = 5


class TelegramSession(AiohttpSession):
    """aiogram's session, except that a long poll with no answer is given up soon after its answer was due.

    aiogram waits for a poll's answer for the session's whole timeout on top of the poll's own time: 70 seconds for a
    10-second poll. On the server some polls never got an answer (five on 2026-12-23, each within nine minutes of a
    start), and for those 70 seconds no learner's tap reached the bot; one tap waited so long that Telegram refused
    its answer. Nothing is lost either way: Telegram keeps the updates until a later poll takes them."""

    async def make_request(
        self, bot: Bot, method: TelegramMethod[TelegramType], timeout: int | None = None
    ) -> TelegramType:
        if isinstance(method, GetUpdates):
            timeout = (method.timeout or 0) + POLL_GRACE_SECONDS
        return await super().make_request(bot, method, timeout=timeout)


def telegram_session(given: BaseSession | None) -> BaseSession:
    """The session a bot is built with: the one given (a test's fake Telegram), or this module's."""
    return given if given is not None else TelegramSession()
