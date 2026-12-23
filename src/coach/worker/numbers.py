"""The founder's weekly report: on Monday, at the first tick at or after 07:00 UTC, the week's numbers go to the chat of
``COACH_ADMIN_CHAT_ID``, once. Without that setting nothing is sent.

The worker sends it itself, through a bot opened for this one message: the outbox carries messages to learners only,
and the founder need not be one."""

import logging
from datetime import UTC, datetime

from aiogram import Bot
from aiogram.client.session.base import BaseSession

from coach.render import numbers as render
from coach.settings import Settings
from coach.store import numbers as store
from coach.store.db import Pool

log = logging.getLogger(__name__)

MONDAY, FROM_HOUR = 0, 7  # in UTC
SEND_TIMEOUT_SECONDS = 20  # the ticks wait for this message


async def weekly(pool: Pool, settings: Settings, now: datetime) -> bool:
    """Send the week's report when it is due and not handled yet; whether it was sent. The week is marked before
    anything is read or sent, so it never goes out twice; an error after that is logged and the week is not tried
    again (/numbers gives the report at any time). Never raises."""
    if settings.admin_chat_id is None:
        return False
    utc = now.astimezone(UTC)
    if utc.weekday() != MONDAY or utc.hour < FROM_HOUR:
        return False
    try:
        if not await store.claim_week(pool, utc.strftime("%G-W%V"), now):
            return False
        numbers = await store.read(pool, now, posthog=settings.posthog_key is not None)
        await _send(settings, settings.admin_chat_id, render.report(numbers))
    except Exception:
        log.exception("the founder's weekly report failed")
        return False
    return True


async def _send(settings: Settings, chat_id: int, text: str, *, session: BaseSession | None = None) -> None:
    bot = Bot(settings.bot_token, session=session)
    try:
        await bot.send_message(chat_id, text, parse_mode="HTML", request_timeout=SEND_TIMEOUT_SECONDS)
    finally:
        await bot.session.close()
