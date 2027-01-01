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
from coach.content.languages import ENGLISH
from coach.flow.out import BLUE, MAX_TEXT, Button, Edit, Out, Screen, Send, Toast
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
    lang: str = ENGLISH  # the language of the exercise asked about


@dataclass(frozen=True)
class Outcome:
    """How the call ended. ``on_topic`` None: it failed. ``answer`` is the AI's text, only when it is on topic.
    ``called`` False: the shared limit refused the call, so none was made. ``billed`` False: nobody will tell what the
    call cost, and ``usage`` is only what it is counted as."""

    on_topic: bool | None
    answer: str | None
    usage: Usage
    called: bool = True
    billed: bool = True


def _texts(tx: LearnerTx) -> ModuleType:
    return texts.of(tx.learner.language_code)


async def start(tx: LearnerTx, now: datetime, limits: Limits | None, serial: int) -> list[Out]:
    """The tap: wait for his question about the exercise of this serial. An old button when he has no such exercise
    answered, or it is not to be shown any more (``LearnerTx.hides``); a toast, and nothing recorded, when his day's
    questions are used up, ``MAX_FAILURES`` of them failed, or no call can be made now."""
    t = _texts(tx)
    sent = await stock.get_sent(tx, serial)
    if tx.nb is None or sent is None or sent.answered_at is None or tx.hides(sent.exercise):
        return [Toast(t.TOAST_OLD_BUTTON)]
    if limits is None:
        return [Toast(t.TOAST_ASK_CLOSED)]
    left = limits.per_day - await asks.used(tx, tx.nb.day)
    if left <= 0:
        return [Toast(t.TOAST_ASK_NONE_LEFT)]
    refusal = await _too_many_failures(tx, tx.nb.day)
    if refusal is not None:
        return [refusal]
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
    assert tx.learner.chat_id is not None, "he typed the question in his chat"
    day = tx.nb.day
    if await asks.used(tx, day) >= limits.per_day:  # the limit was lowered while the bot waited
        await asks.stop_waiting(tx)
        return [Toast(t.TOAST_ASK_NONE_LEFT)], None
    refusal = await _too_many_failures(tx, day)
    if refusal is not None:  # a question has failed since this wait began
        await asks.stop_waiting(tx)
        return [refusal], None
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
        lang=tx.content.themes[sent.exercise.theme_id].lang,
    )
    # Before the row says 'asked': a new UTC day's limit counts such rows as left by a process that died.
    if not await limits.can_answer(tx.conn, now):
        return [await settle(tx, limits, taken, Outcome(None, None, Usage(), called=False))], None
    await asks.take(tx, ask_id, day, question)
    return [], taken


async def settle(tx: LearnerTx, limits: Limits, question: Question, outcome: Outcome) -> Send:
    """Record how the question ended and tell him, as a reply to it. One for which no call was made leaves no row.
    ``tx`` was opened at the moment the answer was ready."""
    state = asks.FAILED if outcome.on_topic is None else asks.ANSWERED
    if outcome.called:
        await asks.settle(tx, question.id, state, on_topic=outcome.on_topic, answer=outcome.answer, usage=outcome.usage)
    else:
        await asks.drop(tx, question.id)
    tx.event(
        "ask",
        serial=question.serial,
        on_topic=outcome.on_topic,
        state=state,
        seconds=max(0, int((tx.now - question.at).total_seconds())) if outcome.called else None,
        tokens=outcome.usage.input_tokens + outcome.usage.output_tokens if outcome.called and outcome.billed else None,
    )
    t = _texts(tx)
    day = question.day if tx.nb is None else tx.nb.day
    again = await asks.used(tx, day) < limits.per_day and await _too_many_failures(tx, day) is None
    if outcome.on_topic is None:
        text = t.ASK_FAILED if again else t.ASK_FAILED_LAST
    elif outcome.answer is None:
        text = t.ASK_OFF_TOPIC
    else:
        text = _answer(t, outcome.answer)
    row = []
    if again:
        row.append(Button(t.BUTTON_ASK_AGAIN, Ask(k="ask", s=question.serial).pack()))
    if await _next_is_free(tx):
        row.append(Button(t.BUTTON_NEXT, Next().pack(), colour=BLUE))
    return Send(Screen(text, (tuple(row),) if row else ()), reply_to=question.message_id)


def failed(question: Question) -> Send:
    """The message of a question that failed when even that could not be recorded: the row stays 'asked', which stops
    counting by itself (``asks.IN_FLIGHT``)."""
    return Send(Screen(texts.of(question.language_code).ASK_FAILED_LAST), reply_to=question.message_id)


async def _too_many_failures(tx: LearnerTx, day: int) -> Toast | None:
    """What he is told instead of asking once ``MAX_FAILURES`` questions of his day failed; that he may try later
    while it takes those still being answered to make them up."""
    failed, in_flight = await asks.failures(tx, day)
    if failed >= MAX_FAILURES:
        return Toast(_texts(tx).TOAST_ASK_NO_MORE)
    return Toast(_texts(tx).TOAST_ASK_CLOSED) if failed + in_flight >= MAX_FAILURES else None


async def _next_is_free(tx: LearnerTx) -> bool:
    """Whether Next would carry on. Tapped twice or from any message it never serves a question twice, but while a
    question he was sent waits for its answer it only says that one is on its way: then it is not offered."""
    if tx.nb is None:
        return False
    waiting = tx.nb.today.open
    return waiting is None or await stock.get_sent(tx, waiting.serial) is None


def _prompt(tx: LearnerTx, sent: SentExercise, question: str) -> str:
    assert tx.nb is not None, "only a learner with a notebook asks"
    ex, info = sent.exercise, tx.content.themes[sent.exercise.theme_id]
    return ask_prompt(
        ex,
        sent.option_index,
        info,
        level=tx.nb.level if info.lang == tx.learner.lang else info.theme.level,  # of a course he has left
        explain_lang=tx.learner.explain_lang,
        question=question,
        built=None if (built := sent.handed_in) is None else built.text,
        heard=sent.by_ear,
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
