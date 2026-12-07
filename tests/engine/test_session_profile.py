"""The calls behind the profile and /plan: Repeat or Drop a finished theme, a level by hand, "I know this"."""

from dataclasses import replace

import pytest

from coach.engine.effects import TestOutOffer
from coach.engine.levels import Level
from coach.engine.notebook import (
    Answer,
    AnswerKind,
    DayState,
    ExerciseRequest,
    Outcome,
    Purpose,
    ThemeState,
    progress_of,
    with_progress,
)
from coach.engine.reviews import review
from coach.engine.session import (
    answer_move_down,
    can_set_level,
    can_test_out,
    record_answer,
    set_level,
    set_repeat,
    start_test_out,
    too_hard,
)
from tests.fixtures.maps import tiny_map
from tests.fixtures.notebooks import plain_notebook

M = tiny_map()
CO = "b1-conditionals"
DAY = 40


def learner(level=Level.B1, **fields):
    nb = plain_notebook(level, M, questions_per_day=1)
    return replace(nb, day=DAY, today=DayState(main_slots=1), **fields)


def set_theme(nb, theme_id=CO, **fields):
    return with_progress(nb, replace(progress_of(nb, theme_id), **fields))


def finished(state, chosen=True):
    # passed on day 5, last reviewed on day 12 at step 2 (the 14-day gap)
    due = 26 if state is ThemeState.PASSED_REPEATING else None
    return set_theme(
        learner(),
        state=state,
        counter=15,
        passed_on=5,
        review_step=2,
        review_due=due,
        last_review_on=12,
        repeat_chosen=chosen,
    )


def test_repeat_on_a_dropped_theme_starts_its_reviews_again_from_the_first_gap():
    p = progress_of(set_repeat(finished(ThemeState.PASSED_DROPPED), CO, repeat=True), CO)
    assert (p.state, p.review_step, p.review_due, p.last_review_on, p.repeat_chosen) == (
        ThemeState.PASSED_REPEATING,
        0,
        DAY + 3,
        DAY,
        True,
    )
    # its first review, on time, moves one gap on; kept at day 12, the 31 days since would jump it to step 4
    reviewed = review(p, Outcome.RIGHT, DAY + 3)
    assert (reviewed.review_step, reviewed.review_due) == (1, DAY + 3 + 7)


def test_repeat_on_a_repeating_theme_only_records_the_choice():
    nb = finished(ThemeState.PASSED_REPEATING, chosen=False)
    assert progress_of(set_repeat(nb, CO, repeat=True), CO) == replace(progress_of(nb, CO), repeat_chosen=True)


def test_drop_from_the_profile_works_after_the_pass_message_was_answered():
    nb = finished(ThemeState.PASSED_REPEATING, chosen=True)  # after_pass refuses here (Task 5)
    p = progress_of(set_repeat(nb, CO, repeat=False), CO)
    assert (p.state, p.review_due, p.repeat_chosen) == (ThemeState.PASSED_DROPPED, None, True)


@pytest.mark.parametrize(
    "state, repeat",
    [
        (ThemeState.PASSED_REPEATING, True),
        (ThemeState.PASSED_DROPPED, False),
        (ThemeState.PASSED_RETIRED, True),
        (ThemeState.ACTIVE, True),
    ],
)
def test_set_repeat_returns_the_notebook_itself_when_nothing_changes(state, repeat):
    nb = finished(state)
    assert set_repeat(nb, CO, repeat) is nb


def every_theme(level, state):
    nb = learner()
    for theme in M.at(level):
        nb = set_theme(nb, theme.id, state=state)
    return nb


@pytest.mark.parametrize(
    "nb, level",
    [
        (every_theme(Level.A2, ThemeState.CHECKED), Level.A2),
        (every_theme(Level.B2, ThemeState.PASSED_REPEATING), Level.B2),
    ],
    ids=["down into a checked level", "up into a passed level"],
)
def test_a_finished_level_cannot_be_set_by_hand(nb, level):
    # founder default: a finished level would move him on again at his next answer
    assert not can_set_level(nb, M, level)
    new, effects = set_level(nb, M, level)
    assert new is nb and effects == []


@pytest.mark.parametrize(
    "level, target, allowed",
    [
        (Level.B1, Level.B1, False),  # his own level
        (Level.B1, Level.C2, False),  # by hand up to C1 (§17); set_level still raises for C2
        (Level.B1, Level.A2, True),
        (Level.A1, Level.B2, True),  # several levels at once
    ],
)
def test_can_set_level(level, target, allowed):
    assert can_set_level(learner(level), M, target) is allowed


def moved_down_to_a2():
    nb, _ = answer_move_down(too_hard(learner(), M)[0], M, accept=True)
    return nb


@pytest.mark.parametrize(
    "nb, theme_id",
    [(learner(), "b2-wish"), (moved_down_to_a2(), CO)],
    ids=["b2 theme at b1", "b1 theme after moving down to a2"],
)
def test_no_test_out_above_his_level(nb, theme_id):
    # founder default; both themes are in his plan and have their attempt
    assert not can_test_out(nb, M, theme_id)
    new, req = start_test_out(nb, M, theme_id)
    assert new is nb and req is None


def test_no_test_out_on_a_theme_the_stock_could_not_serve_today():
    nb = learner()
    assert can_test_out(nb, M, CO)
    nb = replace(nb, today=replace(nb.today, unservable=frozenset({CO})))
    assert not can_test_out(nb, M, CO)
    assert start_test_out(nb, M, CO)[0] is nb


@pytest.mark.parametrize("theme_id, offered", [(CO, True), ("b2-wish", False)])
def test_the_test_out_offer_comes_only_where_the_test_out_is_allowed(theme_id, offered):
    # the 5th main answer, all 5 right (§11 Test-out); b2-wish is above his level
    nb = set_theme(
        learner(), theme_id, state=ThemeState.ACTIVE, started_on=1, counter=4, main_answers=4, opening_right=4
    )
    nb = replace(nb, today=replace(nb.today, open=ExerciseRequest(theme_id, Purpose.MAIN)))
    _, effects = record_answer(nb, M, Answer(theme_id, AnswerKind.MAIN, Outcome.RIGHT))
    assert (TestOutOffer(theme_id) in effects) is offered
