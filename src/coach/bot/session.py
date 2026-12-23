"""The bot's connection to Telegram's servers."""

from __future__ import annotations

import logging
import socket
import time
from typing import TYPE_CHECKING, Any

from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.methods import GetUpdates, TelegramMethod
from aiogram.methods.base import TelegramType
from aiohttp import TCPConnector

if TYPE_CHECKING:
    from aiogram import Bot
    from aiogram.client.session.base import BaseSession
    from aiohttp import AddrInfoType

log = logging.getLogger(__name__)

# Telegram answers a long poll the moment the poll's time is up: 10.01 to 10.05 seconds after a 10-second poll was
# sent, measured on the server on 2026-12-23. An answer that has not come POLL_GRACE_SECONDS after that moment is not
# waited for any longer, and one that came more than POLL_LATE_SECONDS after it is logged: it was held up on the way.
POLL_GRACE_SECONDS = 5
POLL_LATE_SECONDS = 0.15

# A connection that has heard nothing for this long sends a keep-alive packet, and another every so long while no
# answer to it comes. Only after KEEPALIVE_PROBES of them unanswered (18 seconds of a dead line, longer than a poll is
# waited for) does the connection count as broken: the packets are there to keep the line in use, not to give it up.
KEEPALIVE_SECONDS = 2
KEEPALIVE_PROBES = 8


def keepalive_socket(addr_info: AddrInfoType) -> socket.socket:
    """A socket for a connection to Telegram that sends a packet of its own after KEEPALIVE_SECONDS of hearing nothing.

    It is there to make the stalls of the long polls short, and their cause is not known. The packets of six stalls
    were recorded on the server on 2026-12-23. In each, Telegram had sent its answer and none of it reached the bot's
    container for as long as the bot stayed silent on that connection, 60 seconds when the bot waited that long; the
    answer came through within 20 milliseconds of the first packet the bot sent on it (its goodbye, on giving the poll
    up). Something between Telegram and the container had stopped letting that connection's packets in, and a packet
    going out opened the way again. With a keep-alive packet every 2 seconds the way is opened before Telegram sends
    the answer again, if a packet that carries no data opens it as one with data did; the recording could not say."""
    family, kind, proto, _, _ = addr_info
    sock = socket.socket(family=family, type=kind, proto=proto)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        # The time of silence before the first packet has one name on Linux and another on macOS.
        idle = getattr(socket, "TCP_KEEPIDLE", None) or getattr(socket, "TCP_KEEPALIVE", None)
        if idle is not None:
            sock.setsockopt(socket.IPPROTO_TCP, idle, KEEPALIVE_SECONDS)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, KEEPALIVE_SECONDS)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT, KEEPALIVE_PROBES)
    except OSError:
        sock.close()
        raise
    return sock


class TelegramSession(AiohttpSession):
    """aiogram's session, with connections that keep themselves in use (``keepalive_socket``), and in which a long poll
    with no answer is given up soon after its answer was due.

    aiogram waits for a poll's answer for the session's whole timeout on top of the poll's own time: 70 seconds for a
    10-second poll. On the server some polls get no answer (eleven seen on 2026-12-23, each within nine minutes of a
    start), and for those 70 seconds no learner's tap reached the bot; one tap waited so long that Telegram refused
    its answer. Nothing is lost either way: Telegram keeps the updates until a later poll takes them."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        if self._connector_type is TCPConnector:  # a proxy's connector opens its sockets its own way
            self._connector_init["socket_factory"] = keepalive_socket

    async def make_request(
        self, bot: Bot, method: TelegramMethod[TelegramType], timeout: int | None = None
    ) -> TelegramType:
        wait = (method.timeout or 0) if isinstance(method, GetUpdates) else None
        if wait is None:  # not a long poll
            return await super().make_request(bot, method, timeout=timeout)
        began = time.monotonic()
        answer = await super().make_request(bot, method, timeout=wait + POLL_GRACE_SECONDS)
        took = time.monotonic() - began
        if took > wait + POLL_LATE_SECONDS:
            log.warning("a long poll of %d seconds was answered after %.2f seconds", wait, took)
        return answer


def telegram_session(given: BaseSession | None) -> BaseSession:
    """The session a bot is built with: the one given (a test's fake Telegram), or this module's."""
    return given if given is not None else TelegramSession()
