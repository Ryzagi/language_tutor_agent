"""A learner's question to the coach about an exercise he has answered: the tap that starts the wait for it, the text
he then types, and the message that ends it. The AI is asked between the last two, outside any transaction
(``coach.bot.asking``). Nothing here touches his notebook: a question never moves his plan, his counters or his day."""

import html
import re
from dataclasses import dataclass
from datetime import datetime
from types import ModuleType
from typing import Protocol

from coach.ai.api import Usage
from coach.ai.ask_prompt import ask_prompt
from coach.flow.out import MAX_TEXT, Button, Edit, Out, Screen, Send, Toast
from coach.render import texts
from coach.render.callbacks import Ask, Next
from coach.store import asks, stock
from coach.store.db import Conn
from coach.store.learners import LearnerTx
from coach.store.stock import SentExercise

MAX_QUESTION = 300  # characters of a question
MAX_ANSWER = 900  # characters of an answer's message, the line that says an AI wrote it included
# After so many failed questions on his day he asks no more that day, since a failed call may cost tokens. One still
# being answered counts too, so that several sent at once cannot pass it.
MAX_FAILURES = 3


class Limits(Protocol):
    """What the flow needs to know of the desk that answers."""

    @property
    def per_day(self) -> int:
        """The questions one learner may ask in one of his days."""
        ...

    async def can_answer(self, conn: Conn, now: datetime) -> bool:
        """Whether today's shared tokens allow one more call."""
        ...


@dataclass(frozen=True)
class Question:
    """A question taken, with all that is needed to answer it once the transaction is over."""

    id: int
    learner_id: int
    chat_id: int
    language_code: str | None
    serial: int
    message_id: int  # his message, which the answer replies to
    day: int
    at: datetime
    prompt: str


@dataclass(frozen=True)
class Outcome:
    """How the call ended. ``on_topic`` None: it failed. ``answer`` is the AI's text, only when it is on topic."""

    on_topic: bool | None
    answer: str | None
    usage: Usage


def _texts(tx: LearnerTx) -> ModuleType:
    return texts.of(tx.learner.language_code)


async def start(tx: LearnerTx, now: datetime, limits: Limits | None, serial: int) -> list[Out]:
    """The tap: wait for his question about the exercise of this serial. An old button when he has no such exercise
    answered; a toast, and nothing recorded, when his day's questions are used up, ``MAX_FAILURES`` of
    them failed, or no call can be made now."""
    t = _texts(tx)
    sent = await stock.get_sent(tx, serial)
    if tx.nb is None or sent is None or sent.answered_at is None:
        return [Toast(t.TOAST_OLD_BUTTON)]
    if limits is None:
        return [Toast(t.TOAST_ASK_CLOSED)]
    left = limits.per_day - await asks.used(tx, tx.nb.day)
    if left <= 0:
        return [Toast(t.TOAST_ASK_NONE_LEFT)]
    if await asks.at_risk(tx, tx.nb.day) >= MAX_FAILURES:
        return [Toast(t.TOAST_ASK_CLOSED)]
    if not await limits.can_answer(tx.conn, now):
        return [Toast(t.TOAST_ASK_CLOSED)]
    await asks.wait(tx, serial, sent.exercise.id)
    return [Send(Screen(t.ASK_PROMPT.format(left=left), _cancel_row(t, serial)))]


async def cancel(tx: LearnerTx, serial: int, message_id: int) -> list[Out]:
    """«Отмена»: the wait about this exercise is over, said in the tapped message; an old button when there is none."""
    t = _texts(tx)
    if not await asks.stop_waiting(tx, serial):
        return [Toast(t.TOAST_OLD_BUTTON)]
    return [Edit(message_id, Screen(t.ASK_CANCELLED))]


async def typed(
    tx: LearnerTx, now: datetime, limits: Limits, text: str | None, message_id: int
) -> tuple[list[Out] | None, Question | None]:
    """A text of his. (None, None) when it is no question to the coach: the bot waits for none, or the text is a
    command, or the bot has asked for his own topic since, which ends the wait. A question that can be asked comes back
    with no message: the desk answers it after the commit."""
    if text is None or text.startswith("/") or tx.nb is None or tx.learner.onboarding_step != "done":
        return None, None
    if tx.learner.waiting_for is not None:
        await asks.stop_waiting(tx)
        return None, None
    wait = await asks.waiting(tx)
    if wait is None:
        return None, None
    (ask_id, serial), t, question = wait, _texts(tx), text.strip()
    if len(question) > MAX_QUESTION:
        too_long = t.ASK_TOO_LONG.format(limit=MAX_QUESTION)
        return [Send(Screen(too_long, _cancel_row(t, serial)))], None
    sent = await stock.get_sent(tx, serial)
    assert sent is not None, "the bot waits only for a question about an exercise he was sent"
    day = tx.nb.day
    if await asks.used(tx, day) >= limits.per_day:  # the limit was lowered while the bot waited
        await asks.stop_waiting(tx)
        return [Toast(t.TOAST_ASK_NONE_LEFT)], None
    if await asks.at_risk(tx, day) >= MAX_FAILURES:  # a question has failed since this wait began
        await asks.stop_waiting(tx)
        return [Toast(t.TOAST_ASK_CLOSED)], None
    await asks.take(tx, ask_id, day, question)
    taken = Question(
        id=ask_id,
        learner_id=tx.learner.id,
        chat_id=tx.learner.chat_id,
        language_code=tx.learner.language_code,
        serial=serial,
        message_id=message_id,
        day=day,
        at=now,
        prompt=_prompt(tx, sent, question),
    )
    if not await limits.can_answer(tx.conn, now):
        return await settle(tx, limits, taken, Outcome(None, None, Usage())), None
    return [], taken


async def settle(tx: LearnerTx, limits: Limits, question: Question, outcome: Outcome) -> list[Out]:
    """Record how the question ended and tell him, as a reply to it."""
    state = asks.FAILED if outcome.on_topic is None else asks.ANSWERED
    await asks.settle(tx, question.id, state, on_topic=outcome.on_topic, answer=outcome.answer, usage=outcome.usage)
    tx.event("ask", serial=question.serial, on_topic=outcome.on_topic, state=state)
    t = _texts(tx)
    if outcome.on_topic is None:
        text = t.ASK_FAILED
    elif outcome.answer is None:
        text = t.ASK_OFF_TOPIC
    else:
        text = _answer(t, outcome.answer)
    day = question.day if tx.nb is None else tx.nb.day
    row = []
    if await asks.used(tx, day) < limits.per_day and await asks.at_risk(tx, day) < MAX_FAILURES:
        row.append(Button(t.BUTTON_ASK_AGAIN, Ask(k="ask", s=question.serial).pack()))
    if await _next_is_free(tx):
        row.append(Button(t.BUTTON_NEXT, Next().pack()))
    return [Send(Screen(text, (tuple(row),) if row else ()), reply_to=question.message_id)]


def failed(question: Question) -> list[Out]:
    """The message of a question that failed when even that could not be recorded: the row stays 'asked', which stops
    counting by itself (``asks.IN_FLIGHT``)."""
    return [Send(Screen(texts.of(question.language_code).ASK_FAILED), reply_to=question.message_id)]


async def _next_is_free(tx: LearnerTx) -> bool:
    """Whether Next would carry on. Tapped twice or from any message it never serves a question twice, but while a
    question he was sent waits for its answer it only says that one is on its way: then it is not offered."""
    if tx.nb is None:
        return False
    waiting = tx.nb.today.open
    return waiting is None or await stock.get_sent(tx, waiting.serial) is None


def _prompt(tx: LearnerTx, sent: SentExercise, question: str) -> str:
    assert tx.nb is not None, "only a learner with a notebook asks"
    ex = sent.exercise
    return ask_prompt(
        ex,
        sent.option_index,
        tx.content.themes[ex.theme_id],
        level=tx.nb.level,
        explain_lang=tx.learner.explain_lang,
        question=question,
    )


def _cancel_row(t: ModuleType, serial: int) -> tuple[tuple[Button, ...], ...]:
    return ((Button(t.BUTTON_ASK_CANCEL, Ask(k="no", s=serial).pack()),),)


def _answer(t: ModuleType, answer: str) -> str:
    """The AI's answer, escaped, over the line that says an AI wrote it: at most ``MAX_ANSWER`` characters as he sees
    them, and short enough as HTML that ``Screen`` never cuts that line off."""
    around = re.sub(r"<[^>]*>", "", t.ASK_ANSWER.format(answer=""))
    room = MAX_ANSWER - len(around)
    while True:
        cut = answer if len(answer) <= room else answer[: room - 1].rstrip() + "…"
        text: str = t.ASK_ANSWER.format(answer=html.escape(cut))
        if len(text) <= MAX_TEXT:
            return text
        room -= 50
