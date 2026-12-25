"""The learner's controls: One more, Too hard and Too easy, his answers to the move-down and level-up check offers,
a test-out ("I know this") started or put off, and Repeat or Drop on a passed theme.

An engine call that refuses (an old or doubled tap) changes nothing and gives a toast. Every accepted engine call
assigns ``tx.nb`` and is logged under its own name; an opener called through ``daily.reserve_open`` is logged there.
Every toast and message is in his interface language (``texts.of``)."""

from datetime import datetime
from types import ModuleType

from coach.content.languages import level_label
from coach.engine import session
from coach.engine.effects import LevelChanged
from coach.engine.levels import Level, below
from coach.engine.notebook import ExerciseRequest, Notebook
from coach.engine.rules import RULES
from coach.flow import daily
from coach.flow.out import Out, Screen, Send, Toast
from coach.render import texts
from coach.store.learners import LearnerTx


def _nb(tx: LearnerTx) -> Notebook:
    assert tx.nb is not None, "only a learner with a notebook has controls"
    return tx.nb


def _texts(tx: LearnerTx) -> ModuleType:
    """His texts, in his interface language."""
    return texts.of(tx.learner.language_code)


async def one_more(tx: LearnerTx, now: datetime) -> list[Out]:
    """One more: what Next gives while a question is open, the planned set is not used up or extras are owed; else
    a question outside the planned set, or a toast saying why there is none."""
    before, tmap = _nb(tx), tx.content.tmap
    today = before.today
    if today.open is not None or not session.set_used_up(before) or today.extras_left > 0:
        return await daily.serve_next(tx, now)
    got = await daily.reserve_open(tx, "one_more", lambda nb: session.one_more(nb, tmap))
    if got is not None:
        return [*await daily.question_outs(tx, *got)]
    if _nb(tx).today.one_more_used >= RULES.one_more_max:
        return [Toast(_texts(tx).TOAST_ONE_MORE_LIMIT)]
    return [Toast(_texts(tx).TOAST_NOTHING_MORE)]


async def too_hard(tx: LearnerTx, now: datetime) -> list[Out]:
    """Too hard: the move down offered."""
    before, tmap = _nb(tx), tx.content.tmap
    new, effects = session.too_hard(before, tmap)
    if new is before:
        return [Toast(_texts(tx).TOAST_OLD_BUTTON)]
    tx.nb = new
    tx.call("too_hard")
    tx.event("too_hard")
    return await daily.present_effects(tx, effects, cause="move_down")


async def too_easy(tx: LearnerTx, now: datetime) -> list[Out]:
    """Too easy: a level-up check offered."""
    before = _nb(tx)
    new, effects = session.too_easy(before, tx.content.tmap)
    if new is before:
        return [Toast(_texts(tx).TOAST_OLD_BUTTON)]
    tx.nb = new
    tx.call("too_easy")
    tx.event("too_easy")
    return await daily.present_effects(tx, effects, cause="check_passed")


async def move_down(tx: LearnerTx, now: datetime, accept: bool) -> list[Out]:
    """His answer to the move-down offer: one level down when he ``accept``s, unless every theme there is done."""
    before, tmap = _nb(tx), tx.content.tmap
    new, effects = session.answer_move_down(before, tmap, accept)
    if new is before:
        return [Toast(_texts(tx).TOAST_OLD_BUTTON)]
    tx.nb = new
    tx.call("answer_move_down", accept=accept)
    tx.event("offer_answer", offer="down", accept=accept)
    if not accept:
        return [Toast(_texts(tx).TOAST_STAY_LEVEL.format(level=level_label(tx.learner.lang, before.level)))]
    changes = [effect for effect in effects if isinstance(effect, LevelChanged)]
    if not changes:  # the level below is done: the offer is closed and he stays
        down = below(before.level)
        assert down is not None, "no move down is offered at the lowest level"
        return [
            Send(
                Screen(
                    _texts(tx).MOVE_DOWN_LEVEL_DONE.format(
                        below=level_label(tx.learner.lang, down), level=level_label(tx.learner.lang, before.level)
                    )
                )
            )
        ]
    for change in changes:
        tx.event("level_changed", old=int(change.old), new=int(change.new), cause="move_down")
    return await daily.present_effects(tx, effects, cause="move_down")


async def level_up(tx: LearnerTx, now: datetime, accept: bool) -> list[Out]:
    """His answer to the level-up check offer: the check's first question when he ``accept``s, else the offer ends."""
    before, tmap = _nb(tx), tx.content.tmap
    if not accept:
        new, _ = session.answer_level_up_offer(before, tmap, False)
        if new is before:
            return [Toast(_texts(tx).TOAST_OLD_BUTTON)]
        tx.nb = new
        tx.call("answer_level_up_offer", accept=False)
        tx.event("offer_answer", offer="up", accept=False)
        return [Toast(_texts(tx).TOAST_CHECK_LATER)]

    def opener(nb: Notebook) -> tuple[Notebook, ExerciseRequest | None]:
        return session.answer_level_up_offer(nb, tmap, True)

    got = await daily.reserve_open(tx, "answer_level_up_offer", opener, retry=False, accept=True)
    if got is not None:
        tx.event("offer_answer", offer="up", accept=True)
        return [*await daily.question_outs(tx, *got)]
    if tx.nb is before:  # refused: no check offered, a question is open, or nothing servable today
        if before.level_up_check is None:
            return [Toast(_texts(tx).TOAST_OLD_BUTTON)]
        if before.today.open is not None:
            return [Toast(_texts(tx).TOAST_ANSWER_OPEN_FIRST)]
        return [Toast(_texts(tx).TOAST_NO_STOCK)]  # Task 4: unseen themes remain, none servable today; offer stands
    if _nb(tx).level_up_check is None:  # accepted with nothing to ask: the engine declined it
        return [
            Send(
                Screen(
                    _texts(tx).LEVEL_UP_NOTHING_TO_ASK.format(
                        level=level_label(tx.learner.lang, Level(before.level + 1))
                    )
                )
            )
        ]
    return [Toast(_texts(tx).TOAST_NO_STOCK)]  # skip_open ended the run unused; the check stays offered


async def test_out(tx: LearnerTx, now: datetime, theme_id: str, start: bool) -> list[Out]:
    """His answer to the test-out offer of ``theme_id``: its first question when he ``start``s, else a toast."""
    before, tmap = _nb(tx), tx.content.tmap
    # A theme the map has lost, or none at all: nothing is recorded, and can_test_out would raise.
    if theme_id not in before.progress:
        return [Toast(_texts(tx).TOAST_OLD_BUTTON)]
    if not start:  # "Not now": no engine call
        tx.event("offer_answer", offer="test_out", theme_id=theme_id, accept=False)
        return [Toast(_texts(tx).TOAST_TEST_OUT_LATER)]

    def opener(nb: Notebook) -> tuple[Notebook, ExerciseRequest | None]:
        return session.start_test_out(nb, tmap, theme_id)

    got = await daily.reserve_open(tx, "start_test_out", opener, retry=False, theme_id=theme_id)
    if got is not None:
        tx.event("offer_answer", offer="test_out", theme_id=theme_id, accept=True)
        return [*await daily.question_outs(tx, *got)]
    if tx.nb is before:  # refused: not testable (an old tap), or a question is open
        busy = before.today.open is not None and session.can_test_out(before, tmap, theme_id)
        return [Toast(_texts(tx).TOAST_ANSWER_OPEN_FIRST if busy else _texts(tx).TOAST_OLD_BUTTON)]
    return [Toast(_texts(tx).TOAST_NO_STOCK)]  # skip_open gave the attempt back; the theme is unservable today


async def pass_choice(tx: LearnerTx, now: datetime, theme_id: str, repeat: bool) -> list[Out]:
    """Repeat (``repeat``) or Drop on the passed theme ``theme_id``, once per pass."""
    before = _nb(tx)
    if theme_id not in before.progress:  # a theme the map has lost
        return [Toast(_texts(tx).TOAST_OLD_BUTTON)]
    new = session.after_pass(before, theme_id, repeat)
    if new is before:
        return [Toast(_texts(tx).TOAST_OLD_BUTTON)]
    tx.nb = new
    tx.call("after_pass", theme_id=theme_id, repeat=repeat)
    tx.event("pass_choice", theme_id=theme_id, repeat=repeat)
    return [Toast(_texts(tx).TOAST_REPEAT_KEPT if repeat else _texts(tx).TOAST_DROPPED)]
