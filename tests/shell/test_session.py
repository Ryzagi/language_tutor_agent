import asyncio
import logging
import re
import socket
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
from coach.bot.session import KEEPALIVE_PROBES, KEEPALIVE_SECONDS, POLL_GRACE_SECONDS, TelegramSession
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


async def test_every_connection_to_telegram_is_set_to_send_keep_alive_packets_after_two_seconds_of_silence(monkeypatch):
    """The server's stalls, recorded on 2026-12-23: Telegram's answer to a long poll was sent and did not reach the
    bot until the bot itself sent a packet on that connection, which it did only when it gave the poll up. That the
    packets then go out is the kernel's work and is not tested here: only that every socket is told to send them."""
    made = []
    real = session.keepalive_socket

    def recording(addr_info):
        sock = real(addr_info)
        idle = getattr(socket, "TCP_KEEPIDLE", None) or socket.TCP_KEEPALIVE  # Linux's name, or macOS's
        made.append(
            (
                bool(sock.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE)),
                sock.getsockopt(socket.IPPROTO_TCP, idle),
                sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL),
                sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT),
            )
        )
        return sock

    async def nothing_new(request: web.Request) -> web.Response:
        return web.json_response({"ok": True, "result": []})

    monkeypatch.setattr(session, "keepalive_socket", recording)
    api = web.Application()
    api.router.add_post("/{path:.*}", nothing_new)
    async with TestServer(api) as server:
        telegram = TelegramSession(api=TelegramAPIServer.from_base(str(server.make_url("")).rstrip("/")))
        bot = Bot(TOKEN, session=telegram)
        try:
            assert await bot(GetUpdates(timeout=0)) == []
            await telegram.close()  # aiogram builds its connector anew after this, as after a change of proxy
            assert await bot(GetUpdates(timeout=0)) == []
        finally:
            await telegram.close()
    # Both connections were opened through this module: on, first packet after 2 seconds, then every 2, given up at 8.
    assert made == [(True, 2, 2, 8)] * 2
    # Given up only after a silence longer than a poll is waited for, so this never cuts a poll that is still awaited.
    assert KEEPALIVE_SECONDS * (1 + KEEPALIVE_PROBES) > 10 + POLL_GRACE_SECONDS


async def test_a_long_poll_answered_late_is_logged_and_one_answered_in_time_is_not(monkeypatch, caplog):
    """A stall that the keep-alive packets cut short ends in no error, so without this line it would pass for cured."""
    delays = iter([0.0, 0.8])

    async def nothing_new(request: web.Request) -> web.Response:
        await asyncio.sleep(next(delays))
        return web.json_response({"ok": True, "result": []})

    assert session.POLL_LATE_SECONDS == 0.15
    monkeypatch.setattr(session, "POLL_LATE_SECONDS", 0.5)  # room for a slow machine in the poll that is in time
    api = web.Application()
    api.router.add_post("/{path:.*}", nothing_new)
    async with TestServer(api) as server:
        telegram = TelegramSession(api=TelegramAPIServer.from_base(str(server.make_url("")).rstrip("/")))
        bot = Bot(TOKEN, session=telegram)
        try:
            with caplog.at_level(logging.WARNING, logger="coach.bot.session"):
                assert await bot(GetUpdates(timeout=0)) == []
                assert [r for r in caplog.records if r.name == "coach.bot.session"] == []
                assert await bot(GetUpdates(timeout=0)) == []
        finally:
            await telegram.close()
    [late] = [r for r in caplog.records if r.name == "coach.bot.session"]
    assert late.levelno == logging.WARNING
    said = re.fullmatch(r"a long poll of 0 seconds was answered after (\d+\.\d\d) seconds", late.getMessage())
    assert said is not None and float(said.group(1)) >= 0.8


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
