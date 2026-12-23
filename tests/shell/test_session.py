import asyncio
import time

import pytest
from aiogram import Bot, Dispatcher
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer
from aiogram.exceptions import TelegramNetworkError
from aiogram.methods import GetUpdates, SendMessage
from aiohttp import web
from aiohttp.test_utils import TestServer

from coach.bot import poll, session
from coach.bot.session import POLL_GRACE_SECONDS, TelegramSession
from coach.settings import Settings
from coach.web import app as web_app
from tests.shell.conftest import T0, RecordingSession

TOKEN = "123456:TEST"


async def test_a_long_poll_that_gets_no_answer_is_given_up_soon_after_its_answer_was_due(monkeypatch):
    """The server's stall of 2026-12-23: Telegram took the poll and never answered it. aiogram asks for 70 seconds of
    waiting (the session's 60 on top of the poll's 10); the poll must end a few seconds after its own time instead."""
    asked = []

    async def silent(request: web.Request) -> web.Response:
        asked.append(request.path)
        await asyncio.Event().wait()  # never set: Telegram that took the poll and says nothing
        raise AssertionError("unreachable")

    api = web.Application()
    api.router.add_post("/{path:.*}", silent)
    monkeypatch.setattr(session, "POLL_GRACE_SECONDS", 1)
    async with TestServer(api) as server:
        telegram = TelegramSession(api=TelegramAPIServer.from_base(str(server.make_url("")).rstrip("/")))
        bot = Bot(TOKEN, session=telegram)
        try:
            began = time.monotonic()
            with pytest.raises(TelegramNetworkError, match="Request timeout error"):
                await bot(GetUpdates(timeout=0), request_timeout=70)  # what aiogram's polling loop passes
            waited = time.monotonic() - began
        finally:
            await telegram.close()
    assert asked == [f"/bot{TOKEN}/getUpdates"]
    assert 0.9 <= waited < 10  # its own 0 seconds and the second of grace, never the 70


async def test_a_long_poll_waits_its_own_time_and_the_grace_and_no_other_request_is_touched(monkeypatch):
    given = []

    async def make_request(self, bot, method, timeout=None):
        given.append((type(method).__name__, timeout))

    monkeypatch.setattr(AiohttpSession, "make_request", make_request)
    telegram = TelegramSession()
    bot = Bot(TOKEN, session=telegram)
    await bot(GetUpdates(timeout=10), request_timeout=70)
    await bot(GetUpdates(timeout=10))
    await bot(GetUpdates())  # a poll that does not wait at all
    await bot(SendMessage(chat_id=1, text="hello"))
    await bot(SendMessage(chat_id=1, text="hello"), request_timeout=30)
    assert POLL_GRACE_SECONDS == 5
    assert given == [
        ("GetUpdates", 15),
        ("GetUpdates", 15),
        ("GetUpdates", 5),
        ("SendMessage", None),  # the session's own timeout
        ("SendMessage", 30),
    ]


async def test_the_poller_builds_its_bot_through_this_module_when_no_session_is_given(pool, monkeypatch):
    asked, fake, polled = [], RecordingSession(), []

    def telegram_session(given):
        asked.append(given)
        return fake

    async def start_polling(self, *bots, **kwargs):
        polled.extend(bots)

    monkeypatch.setattr(poll, "telegram_session", telegram_session)
    monkeypatch.setattr(Dispatcher, "start_polling", start_polling)
    await poll.main(Settings(bot_token=TOKEN, database_url=pool.conninfo), clock=lambda: T0)
    assert asked == [None]
    assert polled[0].session is fake


async def test_the_app_builds_its_bot_through_this_module_when_no_session_is_given(pool, monkeypatch):
    asked, fake, polled = [], RecordingSession(), asyncio.Event()

    def telegram_session(given):
        asked.append(given)
        return fake

    async def start_polling(self, *bots, **kwargs):
        polled.set()
        await asyncio.Event().wait()  # a long polling that runs until the app stops it

    monkeypatch.setattr(web_app, "telegram_session", telegram_session)
    monkeypatch.setattr(Dispatcher, "start_polling", start_polling)
    settings = Settings(bot_token=TOKEN, database_url=pool.conninfo)
    app = web_app.create_app(settings, clock=lambda: T0, stop_process=lambda: None)
    async with app.router.lifespan_context(app):
        await asyncio.wait_for(polled.wait(), timeout=10)  # a guard against hanging, not a wait
        assert app.state.bot.session is fake
    assert asked == [None]


def test_a_session_that_is_given_is_the_one_used_and_none_gives_this_modules():
    given = AiohttpSession()
    assert session.telegram_session(given) is given
    assert isinstance(session.telegram_session(None), TelegramSession)
