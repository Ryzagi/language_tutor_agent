"""Each level button shows exactly when its tap works, and an old or doubled tap changes nothing."""

from dataclasses import replace

import pytest

from coach.engine.effects import MoveDownOffer, ThemePassed
from coach.engine.level_evidence import too_easy_allowed, too_hard_allowed
from coach.engine.levels import Level
from coach.engine.notebook import (
    Answer,
    AnswerKind,
    DayState,
    ExerciseRequest,
    LevelCounters,
    LevelUpCheck,
    Origin,
    Outcome,
    Purpose,
    ThemeState,
    progress_of,
    with_progress,
)
from coach.engine.session import after_pass, begin_day, record_answer, set_questions, too_easy, too_hard
from tests.fixtures.maps import tiny_map
from tests.fixtures.notebooks import plain_notebook

M = tiny_map()  # A1 to B2: no A0 and no C1 themes
CO = "b1-conditionals"
DAY = 40


def learner(level=Level.B1, day=DAY, questions_per_day=1, **fields):
    nb = plain_notebook(level, M, questions_per_day=questions_per_day)
    return replace(nb, day=day, today=DayState(main_slots=1), **fields)


def set_theme(nb, theme_id=CO, **fields):
    return with_progress(nb, replace(progress_of(nb, theme_id), **fields))


def a2_checked(nb):
    for theme in M.at(Level.A2):
        nb = set_theme(nb, theme.id, state=ThemeState.CHECKED)
    return nb


TOO_HARD = {  # notebook, whether the button shows
    "b1": (learner(), True),
    "a1: the empty a0 below is never done": (learner(level=Level.A1), True),
    "a0": (learner(level=Level.A0), False),
    "every a2 theme checked": (a2_checked(learner()), False),
    "the move-down offer stands": (learner(move_down_offered=True), False),
}


@pytest.mark.parametrize("case", list(TOO_HARD))
def test_too_hard_shows_exactly_when_its_tap_brings_the_offer(case):
    nb, shown = TOO_HARD[case]
    assert too_hard_allowed(nb, M) is shown
    new, effects = too_hard(nb, M)
    assert bool(effects) is shown
    assert (new is nb) is not shown


TOO_EASY = {
    "b1": (learner(), True),
    "c1": (learner(level=Level.C1), False),
    "13 days after the last tap": (learner(counters=LevelCounters(too_easy_on=DAY - 13)), False),
    "a check offered": (learner(level_up_check=LevelUpCheck()), False),
    "a check running": (learner(level_up_check=LevelUpCheck(asked=2, right=1)), False),
}


@pytest.mark.parametrize("case", list(TOO_EASY))
def test_too_easy_shows_exactly_when_its_tap_brings_the_check(case):
    nb, shown = TOO_EASY[case]
    assert too_easy_allowed(nb, M) is shown
    new, effects = too_easy(nb, M)
    assert bool(effects) is shown
    assert (new is nb) is not shown


def test_a_second_too_hard_tap_repeats_nothing():
    nb, effects = too_hard(learner(), M)
    assert effects == [MoveDownOffer(Level.A2)]
    again, effects = too_hard(nb, M)  # a doubled tap, or the old button while the offer stands
    assert again is nb and effects == []


def test_the_fast_start_answer_after_picking_one_is_honoured():
    # §7 step 6 takes two taps: 1 a day, then "yes" to the fast start
    nb = set_questions(learner(day=1, questions_per_day=3), 1)
    nb = set_questions(nb, 1, fast_start=True)
    assert (nb.questions_per_day, nb.pending_questions_per_day, nb.fast_start_until) == (1, None, 7)


def ten_a_day_since_day_2():
    nb, _ = begin_day(set_questions(learner(day=1, questions_per_day=3), 10), M)
    return nb


@pytest.mark.parametrize(
    "nb",
    [set_questions(learner(day=1, questions_per_day=3), 5), ten_a_day_since_day_2()],
    ids=["5 a day pending", "10 a day in force since day 2"],
)
def test_an_old_fast_start_tap_after_another_setting_changes_nothing(nb):
    assert set_questions(nb, 1, fast_start=True) is nb  # an old tap cannot override the later setting


def test_the_pass_message_takes_one_choice():
    nb = set_theme(
        learner(), state=ThemeState.PASSED_REPEATING, counter=15, passed_on=DAY, review_due=DAY + 3, last_review_on=DAY
    )
    nb = after_pass(nb, CO, repeat=True)
    assert after_pass(nb, CO, repeat=False) is nb  # a later tap on the same message's "Drop"


def test_an_old_drop_does_nothing_after_the_dropped_themes_review_failed():
    # he dropped it; its one review (§11) failed, so it repeats again; the old "Drop" must not drop it
    nb = set_theme(
        learner(), state=ThemeState.PASSED_DROPPED, counter=15, passed_on=5, review_due=DAY, repeat_chosen=True
    )
    nb = replace(nb, today=replace(nb.today, open=ExerciseRequest(CO, Purpose.REVIEW)))
    nb, _ = record_answer(nb, M, Answer(CO, AnswerKind.REVIEW, Outcome.WRONG))
    assert progress_of(nb, CO).state is ThemeState.PASSED_REPEATING
    assert after_pass(nb, CO, repeat=False) is nb


def test_each_pass_offers_the_choice_again():
    # reopened after an earlier pass on which he chose; reaching 15 again passes it with a choice of its own
    nb = set_theme(
        learner(),
        state=ThemeState.ACTIVE,
        origin=Origin.REOPENED,
        counter=14,
        started_on=1,
        main_answers=30,
        answers_since_start=6,
        repeat_chosen=True,
    )
    nb = replace(nb, today=replace(nb.today, open=ExerciseRequest(CO, Purpose.MAIN)))
    nb, effects = record_answer(nb, M, Answer(CO, AnswerKind.MAIN, Outcome.RIGHT))
    assert [e.theme_id for e in effects if isinstance(e, ThemePassed)] == [CO]
    assert progress_of(nb, CO).repeat_chosen is False
    assert progress_of(after_pass(nb, CO, repeat=False), CO).state is ThemeState.PASSED_DROPPED
