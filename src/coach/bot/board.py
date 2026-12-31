"""A tap on a word of the sentence a learner is building: the word goes into his row (``stock.place``) and the message is
drawn again.

People tap words faster than Telegram takes edits. The taps on one message are taken one after the other, and a tap
with another waiting behind it draws nothing: the last one draws them all. What is kept here is only who is waiting;
the sentence itself is in the database at every tap, so a restart between two taps loses nothing, and handing the
sentence in reads it from there, once the words tapped before it are in (``settled``). A tap on a word is no answer and opens no day, so it goes past ``learner_tx`` and is
not recorded as a tap: the answer is.

A question answered in the phone app stays in the chat as one to build. A tap on it is then left to the caller, who
shows the explanation in its place (``daily.answered_elsewhere``)."""

import asyncio
import contextlib
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import CallbackQuery

from coach.bot.sender import Sender
from coach.flow import daily
from coach.flow.out import Edit
from coach.render import texts
from coach.render.callbacks import Tile
from coach.store import stock
from coach.store.db import Pool
from coach.store.taps import note_old


@dataclass
class _Taps:
    """The taps on one message that are being handled."""

    turn: asyncio.Lock = field(default_factory=asyncio.Lock)
    count: int = 0


class Boards:
    def __init__(self, pool: Pool, sender: Sender, clock: Callable[[], datetime]) -> None:
        self._pool = pool
        self._sender = sender
        self._clock = clock
        self._taps: dict[tuple[int, int], _Taps] = {}

    async def tap(self, bot: Bot, query: CallbackQuery, tile: Tile) -> bool:
        """Put the word in, or take the last one back, and draw the sentence unless a later tap is about to. A tap on a
        question that is answered, expired or was sent again since is told that the button is old. False, and the tap
        not told anything yet, when its question was answered elsewhere: an answer given in the chat has been drawn in
        its message, or is about to be."""
        chat_id, message_id = query.from_user.id, query.message.message_id if query.message is not None else 0
        taps = self._taps.setdefault((chat_id, message_id), _Taps())
        taps.count += 1
        try:
            async with taps.turn:
                board = await stock.place(self._pool, chat_id, tile.s, message_id, tile.i)
                if board is None:
                    drawn = self._clock() - daily.IN_FLIGHT
                    if await stock.answered_before(self._pool, chat_id, tile.s, message_id, drawn):
                        return False
                    await self._old(bot, query)
                elif taps.count > 1:
                    await _answer(bot, query)
                else:
                    edit = Edit(message_id, daily.board_screen(board, tile.s))
                    await asyncio.gather(_answer(bot, query), self._sender.redraw(bot, chat_id, edit))
        except Exception:
            await _answer(bot, query)  # the tap is answered even when it failed
            raise
        finally:
            taps.count -= 1
            if not taps.count:
                self._taps.pop((chat_id, message_id), None)
        return True

    async def settled(self, chat_id: int, message_id: int) -> None:
        """Wait until the words he tapped in this message before now are in his sentence and the message is drawn. A
        sentence handed in without this could be judged without its last word, or its explanation drawn over."""
        taps = self._taps.get((chat_id, message_id))
        if taps is not None:
            async with taps.turn:  # a lock is given in the order it was asked for
                pass

    async def _old(self, bot: Bot, query: CallbackQuery) -> None:
        user = query.from_user
        code = await note_old(self._pool, user.id, self._clock(), stranger=user.language_code)
        await _answer(bot, query, texts.of(code).TOAST_OLD_BUTTON)


async def _answer(bot: Bot, query: CallbackQuery, toast: str | None = None) -> None:
    with contextlib.suppress(TelegramAPIError):
        await bot.answer_callback_query(query.id, text=toast)
