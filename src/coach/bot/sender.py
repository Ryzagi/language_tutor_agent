"""The one Sender of the web process: it answers a tap and delivers a flow's messages after the transaction has
committed, keeping to Telegram's limits (§20): about 25 messages a second overall and about one a second per chat.

Two token buckets refill continuously from ``monotonic()``: a global one of ``per_second`` tokens and one per chat of
``chat_burst`` tokens refilling one a second. Every message, an edit too, takes one token from each; answering a tap
takes none. The sentence he is building is redrawn at every word he taps, so its edits have a bucket of their own, of
``BOARD_BURST`` tokens refilling ``BOARD_PER_SECOND`` a second, and never make the explanation after them wait.
A background delivery (the outbox drain) takes a global token only while more than ``reply_reserve`` are
left, so a reply always finds one.

A message with a recording (``Send.voice``) is sent after it. Telegram fetches a recording from the storage bucket
(``audio_url``) once and gives it a file id, which every later message sends (``store.recordings``). A learner may take
no voice messages, and a recording may be missing: the message then shows what the question asks in Russian. A recording
on its own (``Play``) is left out then.

A screen with a film (``Screen.film``) goes out as one message, the film with the text under it. The first time the bot
uploads the film, and Telegram's file id serves from then on, as with a recording. When it does not go out, the text goes
alone.

The check-and-take has no ``await`` inside, so concurrent deliveries share the
buckets safely."""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Iterator, Sequence
from dataclasses import dataclass, replace
from datetime import datetime

import psycopg
from aiogram import Bot
from aiogram.exceptions import (
    TelegramAPIError,
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramNetworkError,
    TelegramRetryAfter,
)
from aiogram.types import (
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputMediaAnimation,
    Message,
    ReplyParameters,
)

from coach.flow.out import Button, Edit, Out, Play, Screen, Send, Toast, Voice
from coach.render import films
from coach.store import learners, recordings, stock
from coach.store.db import Pool

log = logging.getLogger(__name__)

_NOT_MODIFIED = "message is not modified"
BOARD_BURST, BOARD_PER_SECOND = 6, 2
BOARD_SECONDS = 5  # an edit of the board that has no answer by then is given up
VOICE_SECONDS = 10  # and a recording, which Telegram may have to fetch first: he then reads the question
FILM_SECONDS = 20  # and a film, which the bot may have to upload first
_BLOCK = """
with blocked as (
  update coach.learner set blocked_at = %(at)s where id = %(learner)s and blocked_at is null returning id
)
insert into coach.event (learner_id, at, kind, data)
select id, %(at)s, 'blocked', '{"by": "send"}'::jsonb from blocked;
"""


@dataclass
class _Bucket:
    tokens: float
    at: float  # the monotonic instant ``tokens`` was counted at


@dataclass(frozen=True)
class _Speech:
    """A voice message: Telegram's file id of a recording, or the address Telegram fetches it from."""

    source: str
    caption: str | None = None


@dataclass(frozen=True)
class _Film:
    """A message with a film above its text: ``out`` and Telegram's file id of the film, or the file to upload."""

    out: Send | Edit
    source: str | FSInputFile


class Sender:
    def __init__(
        self,
        pool: Pool,
        *,
        clock: Callable[[], datetime],
        audio_url: str | None,
        per_second: int = 25,
        chat_burst: int = 3,
        reply_reserve: int = 5,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._pool = pool
        self._clock = clock
        self._audio_url = audio_url
        self._per_second = per_second
        self._chat_burst = chat_burst
        self._reply_reserve = reply_reserve
        self._sleep = sleep
        self._monotonic = monotonic
        self._global = _Bucket(float(per_second), monotonic())
        self._chats: dict[int, _Bucket] = {}
        self._boards: dict[int, _Bucket] = {}

    async def deliver(
        self,
        bot: Bot,
        chat_id: int,
        learner_id: int,
        outs: Sequence[Out],
        *,
        callback_query_id: str | None = None,
        background: bool = False,
    ) -> bool:
        """Answer the tap, with the first toast's text, then send and edit in order; a toast goes as a message only
        when there is no tap. ``False`` when he has blocked the bot: he is marked blocked and the rest is not sent.
        ``learner_id`` 0 (no learner row) records nothing. A second 429 on one message, and any error that is not a
        400, goes on to the caller."""
        accepted = await self.deliver_counting(
            bot, chat_id, learner_id, outs, callback_query_id=callback_query_id, background=background
        )
        return accepted is not None

    async def deliver_counting(
        self,
        bot: Bot,
        chat_id: int,
        learner_id: int,
        outs: Sequence[Out],
        *,
        callback_query_id: str | None = None,
        background: bool = False,
    ) -> int | None:
        """``deliver``, for a caller who must know whether anything arrived: how many of the messages Telegram accepted,
        those it refused with a 400 left out, or ``None`` when he has blocked the bot."""
        accepted = 0
        if callback_query_id is not None:
            toast = next((out.text for out in outs if isinstance(out, Toast)), "")
            try:
                await bot.answer_callback_query(callback_query_id, text=toast or None)
            except TelegramBadRequest as e:  # "query is too old" on a redelivered update
                log.info("tap %s not answered: %s", callback_query_id, e.message)
        for out in _messages(outs, tapped=callback_query_id is not None):
            try:
                if isinstance(out, Play):
                    await self._recording(bot, chat_id, out.path, background, caption=out.caption)
                    continue
                if isinstance(out, Send) and out.voice is not None:
                    out = await self._speak(bot, chat_id, learner_id, out, out.voice, background)
                if out.screen.film is not None:
                    message = await self._film(bot, chat_id, out, out.screen.film, background)
                else:
                    message = await self._message(bot, chat_id, out, background)
            except TelegramForbiddenError:
                if learner_id:
                    await self._block(learner_id)
                log.info("chat %s blocked the bot", chat_id)
                return None
            accepted += message is not None
            if learner_id and isinstance(out, Send) and isinstance(message, Message):
                await self._record(learner_id, out, message.message_id)
        return accepted

    async def send(self, bot: Bot, chat_id: int, learner_id: int, out: Send) -> bool:
        """One message as ``deliver`` sends it, for a caller who must know whether it arrived: False when Telegram
        refused it with a 400, which ``deliver`` only logs, or he has blocked the bot, who is then marked blocked."""
        try:
            return isinstance(await self._message(bot, chat_id, out, False), Message)
        except TelegramForbiddenError:
            await self._block(learner_id)
            log.info("chat %s blocked the bot", chat_id)
            return False

    async def redraw(self, bot: Bot, chat_id: int, out: Edit) -> None:
        """Edit the sentence he is building. A learner who has blocked the bot since is left to the next message; an
        edit Telegram has not answered in ``BOARD_SECONDS`` is given up, as his next tap waits for it and draws all."""
        try:
            await self._message(bot, chat_id, out, False, board=True)
        except TelegramForbiddenError:
            log.info("chat %s blocked the bot", chat_id)
        except TelegramNetworkError as e:
            log.warning("a sentence being built was not drawn in chat %s: %s", chat_id, e.message)

    async def _speak(self, bot: Bot, chat_id: int, learner_id: int, out: Send, voice: Voice, background: bool) -> Send:
        """Send the recording of ``out``, and give back the message to send after it: ``out`` itself, or, when no
        recording went out, the one that asks in Russian, and then his question is no longer one to hear. Whatever
        goes wrong with the recording, the question itself is sent."""
        if await self._recording(bot, chat_id, voice.path, background):
            return out
        if learner_id and out.sent_serial is not None:
            await stock.unheard(self._pool, learner_id, out.sent_serial)
        return replace(out, screen=voice.unheard, voice=None)

    async def _recording(
        self, bot: Bot, chat_id: int, path: str, background: bool, *, caption: str | None = None
    ) -> bool:
        """Send the recording at ``path`` as a voice message: Telegram's copy, else from its address. False when it did
        not go out; only a learner who has blocked the bot is an error."""
        address = None if self._audio_url is None else f"{self._audio_url}/{path}"
        for source in (await recordings.file_id(self._pool, path), address):
            if source is None:
                continue
            try:
                message = await self._message(bot, chat_id, _Speech(source, caption), background)
            except TelegramForbiddenError:
                raise
            except TelegramAPIError as e:  # no network, no answer in time, a second 429, a fault of Telegram's
                log.warning("the recording %s failed in chat %s: %s", path, chat_id, e.message)
                break
            if isinstance(message, Message):
                if source == address and message.voice is not None:
                    try:
                        await recordings.keep(self._pool, path, message.voice.file_id)
                    except psycopg.Error:
                        log.warning("the file id of the recording %s was not stored", path, exc_info=True)
                return True
        why = "refused" if address is not None else "refused, or COACH_AUDIO_URL is not set"
        log.warning("the recording %s was not sent to chat %s: %s", path, chat_id, why)
        return False

    async def _film(
        self, bot: Bot, chat_id: int, out: Send | Edit, film: str, background: bool
    ) -> Message | bool | None:
        """Send ``out`` with its film above it, or edit a message into it: Telegram's copy of the film, else the file.
        When neither goes out, the text goes alone, and as a new message in place of an edit: the message to edit may
        hold a film, whose text cannot be edited as a message's."""
        key, file = films.key(film), FSInputFile(films.FILMS / film)
        copy: str | None = None
        try:
            copy = await recordings.file_id(self._pool, key)
        except psycopg.Error:
            log.warning("the file id of the film %s was not read", film, exc_info=True)
        for source in (copy, file):
            if source is None:
                continue
            try:
                message = await self._message(bot, chat_id, _Film(out, source), background)
            except TelegramForbiddenError:
                raise
            except TelegramAPIError as e:
                log.warning("the film %s failed in chat %s: %s", film, chat_id, e.message)
                break
            if message is None:
                continue
            if source is file and isinstance(message, Message) and message.animation is not None:
                try:
                    await recordings.keep(self._pool, key, message.animation.file_id)
                except psycopg.Error:
                    log.warning("the file id of the film %s was not stored", film, exc_info=True)
            return message
        plain = replace(out.screen, film=None)
        return await self._message(
            bot, chat_id, Send(plain) if isinstance(out, Edit) else replace(out, screen=plain), background
        )

    async def _message(
        self, bot: Bot, chat_id: int, out: Send | Edit | _Speech | _Film, background: bool, *, board: bool = False
    ) -> Message | bool | None:
        """Telegram's answer to one message, or ``None`` when it refused it with a 400. A 429 is waited out once."""
        retried = False
        while True:
            await self._take(chat_id, background, board=board)
            try:
                return await _call(bot, chat_id, out, BOARD_SECONDS if board else None)
            except TelegramRetryAfter as e:
                if retried:
                    raise
                retried = True
                await self._sleep(e.retry_after)
            except TelegramBadRequest as e:
                level = logging.DEBUG if _NOT_MODIFIED in e.message else logging.WARNING
                log.log(level, "message to chat %s skipped: %s", chat_id, e.message)
                return None

    async def _record(self, learner_id: int, send: Send, message_id: int) -> None:
        """What Telegram's acceptance of ``send`` settles: the message id of his question and the cards shown."""
        if send.sent_serial is not None:
            await stock.set_message_id(self._pool, learner_id, send.sent_serial, message_id)
        if send.marks:
            await learners.mark_shown(self._pool, learner_id, **send.marks)

    async def _take(self, chat_id: int, background: bool, *, board: bool = False) -> None:
        """Take one token from the global bucket and one from the chat's, or from its ``board``'s, sleeping until both
        are there."""
        buckets = (self._boards, BOARD_BURST, BOARD_PER_SECOND) if board else (self._chats, self._chat_burst, 1)
        need = self._reply_reserve + 1 if background else 1
        while True:
            now = self._monotonic()
            self._refill(self._global, self._per_second, self._per_second, now)
            chat = self._chat(chat_id, now, *buckets)
            global_wait = (need - self._global.tokens) / self._per_second
            chat_wait = (1 - chat.tokens) / buckets[2]
            if global_wait <= 0 and chat_wait <= 0:
                self._global.tokens -= 1
                chat.tokens -= 1
                return
            await self._sleep(max(global_wait, chat_wait))

    def _chat(self, chat_id: int, now: float, chats: dict[int, _Bucket], burst: int, per_second: int) -> _Bucket:
        """The chat's bucket in ``chats``, refilled to ``now``. A bucket idle long enough to be full again is the same as
        a new one, so those are dropped and the map holds only the chats of the last few seconds."""
        for idle in [c for c, b in chats.items() if (now - b.at) * per_second >= burst]:
            del chats[idle]
        chat = chats.setdefault(chat_id, _Bucket(float(burst), now))
        self._refill(chat, burst, per_second, now)
        return chat

    @staticmethod
    def _refill(bucket: _Bucket, capacity: int, per_second: float, now: float) -> None:
        bucket.tokens = min(float(capacity), bucket.tokens + (now - bucket.at) * per_second)
        bucket.at = now

    async def _block(self, learner_id: int) -> None:
        """Mark him blocked, stamped with the injected clock; a learner already blocked changes nothing."""
        async with self._pool.connection() as conn:
            await conn.execute(_BLOCK, {"at": self._clock(), "learner": learner_id})


def _messages(outs: Sequence[Out], *, tapped: bool) -> Iterator[Send | Edit | Play]:
    """The messages of ``outs`` in order: a toast becomes a plain message only when there is no tap to answer."""
    for out in outs:
        if not isinstance(out, Toast):
            yield out
        elif not tapped and out.text:
            yield Send(Screen(out.text))


async def _call(
    bot: Bot, chat_id: int, out: Send | Edit | _Speech | _Film, seconds: int | None = None
) -> Message | bool:
    """One message: a silent send goes without sound, and so does a recording, whose question follows at once; any other
    as Telegram's default has it. An edit is waited for ``seconds``, as long as any other call when None."""
    if isinstance(out, _Speech):
        return await bot.send_voice(
            chat_id,
            out.source,
            caption=out.caption,
            parse_mode="HTML",
            disable_notification=True,
            request_timeout=VOICE_SECONDS,
        )
    if isinstance(out, _Film):
        screen, keyboard = out.out.screen, _keyboard(out.out.screen)
        if isinstance(out.out, Send):
            return await bot.send_animation(
                chat_id,
                out.source,
                width=films.WIDTH,
                height=films.HEIGHT,
                caption=screen.text,
                parse_mode="HTML",
                reply_markup=keyboard,
                disable_notification=True if out.out.silent else None,
                request_timeout=FILM_SECONDS,
            )
        return await bot.edit_message_media(
            InputMediaAnimation(
                media=out.source, width=films.WIDTH, height=films.HEIGHT, caption=screen.text, parse_mode="HTML"
            ),
            chat_id=chat_id,
            message_id=out.out.message_id,
            reply_markup=keyboard,
            request_timeout=FILM_SECONDS,
        )
    keyboard = _keyboard(out.screen)
    if isinstance(out, Send):
        silent = True if out.silent else None
        reply = None
        if out.reply_to is not None:
            reply = ReplyParameters(message_id=out.reply_to, allow_sending_without_reply=True)
        return await bot.send_message(
            chat_id,
            out.screen.text,
            parse_mode="HTML",
            reply_markup=keyboard,
            disable_notification=silent,
            reply_parameters=reply,
        )
    return await bot.edit_message_text(
        text=out.screen.text,
        chat_id=chat_id,
        message_id=out.message_id,
        parse_mode="HTML",
        reply_markup=keyboard,
        request_timeout=seconds,
    )


def _keyboard(screen: Screen) -> InlineKeyboardMarkup | None:
    """The screen's buttons, or ``None`` when it has none: an edit without a keyboard drops the old one."""
    if not screen.rows:
        return None
    return InlineKeyboardMarkup(inline_keyboard=[[_key(b) for b in row] for row in screen.rows])


def _key(button: Button) -> InlineKeyboardButton:
    """A link button opens its URL; any other sends its callback data."""
    if button.url is not None:
        return InlineKeyboardButton(text=button.text, url=button.url)
    return InlineKeyboardButton(text=button.text, callback_data=button.data)
