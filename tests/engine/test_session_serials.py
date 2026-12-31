from dataclasses import replace

import pytest

from coach.engine.levels import Level
from coach.engine.notebook import (
    Answer,
    DayState,
    ExerciseRequest,
    LevelUpCheck,
    Outcome,
    Purpose,
    ThemeProgress,
    ThemeState,
    progress_of,
    with_progress,
)
from coach.engine.requests import KIND_FOR
from coach.engine.session import (
    answer_level_up_offer,
    ask_anew,
    begin_day,
    extras_now,
    new_notebook,
    next_request,
    one_more,
    record_answer,
    start_test_out,
)
from tests.fixtures.maps import tiny_map
from tests.fixtures.notebooks import plain_notebook

M = tiny_map()
PP = "b1-present-perfect"
CO = "b1-conditionals"


def tap(req, *, late=False):
    """His right answer to the question sent for ``req``: the shell puts the request's serial in the answer."""
    return Answer(req.theme_id, KIND_FOR[req.purpose], Outcome.RIGHT, late=late, serial=req.serial)


def at40():
    """B1 on day 40, b1-present-perfect active and answered before, nothing open, the last serial issued 7."""
    nb = plain_notebook(Level.B1, M, questions_per_day=1)
    nb = with_progress(nb, ThemeProgress(PP, ThemeState.ACTIVE, counter=4, main_answers=4, started_on=30))
    return replace(nb, day=40, serial=7, today=DayState(main_slots=1))


def test_each_request_next_request_opens_takes_the_next_serial():
    nb, r1 = next_request(new_notebook(Level.B1, M), M)
    assert (r1.serial, nb.serial, nb.today.open.serial) == (1, 1, 1)
    nb, _ = record_answer(nb, M, tap(r1))
    nb, r2 = next_request(nb, M)
    assert (r2.serial, nb.serial) == (2, 2)


def test_a_skipped_slot_takes_no_serial():
    nb, req = next_request(new_notebook(Level.C1, M), M)  # nothing at C1 in tiny_map: two slots skipped first
    assert (nb.today.skipped, req.serial, nb.serial) == (2, 1, 1)


def test_the_open_request_comes_back_with_its_serial():
    nb, _ = next_request(new_notebook(Level.B1, M), M)
    again, req = next_request(nb, M)
    assert again is nb and (req.serial, again.serial) == (1, 1)


OPENERS = {
    "extra": lambda nb: extras_now(replace(nb, today=replace(nb.today, extras_theme=PP, extras_left=2))),
    "one-more": lambda nb: one_more(nb, M),
    "test-out": lambda nb: start_test_out(nb, M, CO),
    "level-up-check": lambda nb: answer_level_up_offer(replace(nb, level_up_check=LevelUpCheck()), M, True),
}


@pytest.mark.parametrize("opener", list(OPENERS))
def test_each_unplanned_request_takes_the_next_serial(opener):
    nb, req = OPENERS[opener](at40())
    assert (req.serial, nb.serial, nb.today.open.serial) == (8, 8, 8)


@pytest.mark.parametrize("opener", ["test-out", "level-up-check"])
def test_each_next_question_of_a_run_takes_the_next_serial(opener):
    nb, first = OPENERS[opener](at40())
    nb, _ = record_answer(nb, M, tap(first))
    assert (nb.today.open.purpose, nb.today.open.serial, nb.serial) == (first.purpose, 9, 9)
    again, effects = record_answer(nb, M, tap(first))  # the first question's button, tapped again
    assert again is nb and effects == []


def test_a_redelivered_tap_cannot_answer_the_next_question():  # Review Focus: a doubled tap
    nb, r1 = next_request(new_notebook(Level.B1, M), M)
    nb, _ = record_answer(nb, M, tap(r1))
    nb, r2 = next_request(nb, M)  # the same theme and kind as r1
    again, effects = record_answer(nb, M, tap(r1))  # Telegram redelivers tap 1
    assert again is nb and effects == []
    assert (nb.today.answered, nb.today.open.serial, progress_of(nb, PP).counter) == (1, 2, 1)
    nb, _ = record_answer(nb, M, tap(r2))
    assert (nb.today.answered, nb.today.open, progress_of(nb, PP).counter) == (2, None, 2)


def test_yesterdays_question_takes_only_a_late_tap_with_its_serial():
    nb, r1 = next_request(new_notebook(Level.B1, M), M)  # day 1, left unanswered
    nb, _ = begin_day(nb, M)
    assert (nb.today.late.serial, nb.serial) == (1, 1)
    nb, r2 = next_request(nb, M)  # day 2: the same theme and kind, serial 2
    for stale in (tap(r1), tap(r2, late=True)):
        again, effects = record_answer(nb, M, stale)
        assert again is nb and effects == []
    nb, _ = record_answer(nb, M, tap(r1, late=True))
    assert (nb.today.late, nb.today.open.serial, progress_of(nb, PP).counter) == (None, 2, 1)


def test_a_two_day_old_tap_is_refused():  # Review Focus: a tap from days ago
    nb, r1 = next_request(new_notebook(Level.B1, M), M)  # day 1, left unanswered
    nb, _ = begin_day(nb, M)
    nb, r2 = next_request(nb, M)  # day 2, left unanswered as well
    nb, _ = begin_day(nb, M)  # day 3 keeps r2 for a late answer; r1 is gone
    assert nb.today.late.serial == r2.serial == 2
    again, effects = record_answer(nb, M, tap(r1, late=True))  # accepted as r2's answer before this task
    assert again is nb and effects == []
    assert progress_of(nb, PP).counter == 0


def test_request_equality_ignores_the_serial():
    assert ExerciseRequest(PP, Purpose.MAIN, serial=5) == ExerciseRequest(PP, Purpose.MAIN)
    assert hash(ExerciseRequest(PP, Purpose.MAIN, serial=5)) == hash(ExerciseRequest(PP, Purpose.MAIN))


def test_an_open_request_asked_anew_is_the_same_under_the_next_serial():
    nb, req = start_test_out(at40(), M, CO)
    again, anew = ask_anew(nb)
    assert anew == replace(req, serial=req.serial + 1) == again.today.open
    assert again == replace(nb, serial=req.serial + 1, today=replace(nb.today, open=anew))  # his test is where it was
    assert ask_anew(at40()) == (at40(), None)
