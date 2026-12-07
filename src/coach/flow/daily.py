"""Serving the day's questions: the next one on Next and /today, one lost on its way sent again, a theme the stock
cannot serve skipped for the day, the extras put off, the Rule button, and a learner's return after a silence or a
block.

Every engine call assigns ``tx.nb`` and is logged under its own name."""

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from coach.engine.notebook import ExerciseRequest, Notebook, Purpose
from coach.engine.rules import RULES
from coach.engine.session import extras_later, extras_now, next_request, skip_open
from coach.flow import days
from coach.flow.out import Button, Out, Screen, Send, Toast
from coach.render import texts_ru
from coach.render.callbacks import More
from coach.render.exercise import question_screen, rule_card_screen
from coach.store import stock
from coach.store.learners import LearnerTx
from coach.store.stock import SentExercise

_RULE_PURPOSES = frozenset({Purpose.MAIN, Purpose.EXTRA, Purpose.ONE_MORE})  # the questions with a Rule button
_IN_FLIGHT = timedelta(seconds=30)  # an undelivered question younger than this is still on its way


def _nb(tx: LearnerTx) -> Notebook:
    assert tx.nb is not None, "a learner is served questions only once he has a notebook"
    return tx.nb


async def reserve_open(
    tx: LearnerTx,
    name: str,
    opener: Callable[[Notebook], tuple[Notebook, ExerciseRequest | None]],
    *,
    retry: bool = True,
    **args: Any,
) -> tuple[ExerciseRequest, SentExercise] | None:
    """Open a request with ``opener`` (logged as ``name`` with ``args``) and reserve an exercise for it; None when the
    opener opens nothing. A request the stock cannot serve is skipped for the day (``skip_open``), and then the opener
    is asked again when ``retry``, else None. Each skip uses up a slot, an extra or a run, so the retries end."""
    while True:
        nb, req = opener(_nb(tx))
        tx.nb = nb
        tx.call(name, **args)
        if req is None:
            return None
        sent = await stock.reserve(tx, req)
        if sent is not None:
            return req, sent
        tx.nb = skip_open(nb)
        tx.call("skip_open")
        if not retry:
            return None


async def first_question_header(tx: LearnerTx) -> str:
    """The streak line his day's first question carries, once: the broken streak's record, or the freeze that kept
    it; "" when there is none."""
    note = tx.learner.streak_note
    if note is None:
        return ""
    tx.update(streak_note=None)
    if note["broken"]:
        return texts_ru.STREAK_NOTE_BROKEN.format(longest=note["longest"])
    if note["freeze_used"]:
        return texts_ru.STREAK_NOTE_FREEZE
    return ""


def _run_line(nb: Notebook, purpose: Purpose) -> str:
    """The "n/5" line of a test-out or level-up check question; "" for any other."""
    if purpose is Purpose.TEST_OUT and nb.test_out is not None:
        return texts_ru.RUN_COUNTER.format(n=nb.test_out.right + 1, total=RULES.test_out_length)
    if purpose is Purpose.LEVEL_UP_CHECK and nb.level_up_check is not None:
        return texts_ru.RUN_COUNTER.format(n=nb.level_up_check.asked + 1, total=RULES.level_up_check_length)
    return ""


async def question_outs(tx: LearnerTx, req: ExerciseRequest, sent: SentExercise, *, header: str = "") -> list[Send]:
    """The messages of a question: its theme's rule card first when the request shows it, then the question under
    ``header`` and its run line. Marks the day notified."""
    nb = _nb(tx)
    outs: list[Send] = []
    if req.show_rule_card:
        outs.append(Send(rule_card_screen(tx.content.themes[sent.exercise.theme_id])))
    screen = question_screen(
        sent.exercise,
        sent.serial,
        level=nb.level,
        rule_button=req.purpose in _RULE_PURPOSES,
        header="\n".join(part for part in (header, _run_line(nb, req.purpose)) if part),
    )
    outs.append(Send(screen, sent_serial=sent.serial))
    changes: dict[str, Any] = {"notified_day": nb.day}
    if tx.learner.notified_day < nb.day:
        changes["notified_at"] = tx.now
    tx.update(**changes)
    return outs


async def enter(tx: LearnerTx, now: datetime) -> list[Out]:
    """Open the days crossed since his last action. A learner back from a silence or a block is let back in: after
    onboarding he is welcomed, with the streak line, and gets his next question; otherwise nothing is said."""
    away = tx.learner.quiet or tx.learner.blocked_at is not None
    catchup = await days.advance(tx, now)
    if not away:
        return []
    tx.update(quiet=False, blocked_at=None)
    tx.event("returned", days=catchup.days)
    if tx.nb is None or tx.learner.onboarding_step != "done":
        return []  # the handler that called shows his onboarding step
    header = await first_question_header(tx)
    text = f"{header}\n\n{texts_ru.WELCOME_BACK}" if header else texts_ru.WELCOME_BACK
    return [Send(Screen(text)), *await serve_next(tx, now)]


async def serve_next(tx: LearnerTx, now: datetime, *, resend: bool = False) -> list[Out]:
    """What Next and /today (``resend``) give him: the open question, when it was lost on its way or asked for again,
    else the next one; once the planned set is used up the extras put off, then the day's end."""
    outs: list[Out] = []
    req = _nb(tx).today.open
    if req is not None:
        sent = await stock.get_sent(tx, req.serial)
        if sent is None:  # 1a: a run's next question, opened by record_answer
            sent = await stock.reserve(tx, req)
            if sent is not None:
                return [*await question_outs(tx, req, sent)]
            tx.nb = skip_open(_nb(tx))  # ends the run unused (Task 4 marks the theme)
            tx.call("skip_open")
            if req.purpose in (Purpose.TEST_OUT, Purpose.LEVEL_UP_CHECK):
                outs.append(Send(Screen(texts_ru.RUN_ENDED_NO_STOCK)))
        elif sent.sent_at == tx.now:  # 1b: served in this transaction, already on its way
            return []
        elif not resend and (sent.message_id is not None or tx.now - sent.sent_at < _IN_FLIGHT):
            return [Toast(texts_ru.TOAST_ONE_MOMENT)]  # 1c
        else:
            return [*await question_outs(tx, sent.request, sent)]  # 1d: send it again, rule card included
    got = None  # 2
    if _nb(tx).today.extras_left and not _nb(tx).today.extras_deferred:
        got = await reserve_open(tx, "extras_now", extras_now)
    if got is None:
        got = await reserve_open(tx, "next_request", lambda nb: next_request(nb, tx.content.tmap))
    if got is None and _nb(tx).today.extras_left:  # extras put off, once the planned set is used up
        got = await reserve_open(tx, "extras_now", extras_now)
    if got is not None:
        header = await first_question_header(tx) if tx.learner.notified_day < _nb(tx).day else ""
        return outs + await question_outs(tx, *got, header=header)
    if tx.learner.onboarding_step != "done":  # 3
        return outs
    if tx.learner.day_card_day < _nb(tx).day:
        return outs + await day_end(tx)
    if resend:
        more = Button(texts_ru.BUTTON_ONE_MORE, More().pack())
        return [*outs, Send(Screen(texts_ru.DAY_DONE.format(time=_next_time(tx)), ((more,),)))]
    return [*outs, Toast(texts_ru.TOAST_DAY_DONE)]


async def later(tx: LearnerTx, now: datetime) -> list[Out]:
    """The "Later today" button: the extras put off behind the planned questions, and the next question."""
    tx.nb = extras_later(_nb(tx))
    tx.call("extras_later")
    return await serve_next(tx, now)


async def rule(tx: LearnerTx, now: datetime, serial: int) -> list[Out]:
    """The rule card of the theme of the question with this serial; an unknown serial, or a question still open that
    carries no Rule button (a review, a test-out), gets the old-button toast. A retired theme keeps its card."""
    sent = await stock.get_sent(tx, serial)
    if sent is None or (sent.answered_at is None and sent.purpose not in _RULE_PURPOSES):
        return [Toast(texts_ru.TOAST_OLD_BUTTON)]
    return [Send(rule_card_screen(tx.content.themes[sent.exercise.theme_id]))]


async def day_end(tx: LearnerTx) -> list[Out]:
    """The day's end once the planned set is used up; nothing yet (Task 18 adds the day card)."""
    return []


def _next_time(tx: LearnerTx) -> str:
    """His next day's boundary on his own clock, as HH:MM."""
    boundary, zone = tx.learner.next_boundary_at, tx.learner.zone
    assert boundary is not None and zone is not None, "a learner past onboarding has a boundary and a zone"
    return boundary.astimezone(ZoneInfo(zone)).strftime("%H:%M")
