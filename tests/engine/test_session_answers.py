from dataclasses import replace

import pytest

from coach.engine.effects import DayComplete, ExtrasDue, TestOutOffer, ThemePassed, ThemeStuck
from coach.engine.levels import Level
from coach.engine.notebook import (
    Answer, AnswerKind, DayState, ExerciseRequest, LevelCounters, Origin, Outcome, Purpose,
    ThemeState, progress_of, with_progress,
)
from coach.engine.session import record_answer
from tests.fixtures.maps import tiny_map
from tests.fixtures.notebooks import plain_notebook

M = tiny_map()
PP = "b1-present-perfect"   # B1; prerequisite a2-past-simple; owns tag ps-for-pp
CO = "b1-conditionals"      # next B1 theme in map order
DAY = 40
R, W, DK = Outcome.RIGHT, Outcome.WRONG, Outcome.DONT_KNOW


def learner(level=Level.B1, day=DAY, **fields):
    # 1 a day: one active theme, down line 8, up line 14 (spec §13). Slots set by hand.
    nb = plain_notebook(level, M, questions_per_day=1)
    return replace(nb, day=day, today=DayState(main_slots=2, side_slots=1), **fields)


def set_theme(nb, theme_id, **fields):
    return with_progress(nb, replace(progress_of(nb, theme_id), **fields))


def active(nb, theme_id=PP, **fields):
    return set_theme(nb, theme_id, state=ThemeState.ACTIVE, started_on=1, **fields)


def opened(nb, request, **today):
    return replace(nb, today=replace(nb.today, open=request, **today))


def from_yesterday(nb, request, **today):
    """begin_day kept yesterday's still-open planned request as today.late."""
    return replace(nb, today=replace(nb.today, late=request, **today))


def asked(kind, theme_id=PP):
    purpose = {AnswerKind.MAIN: Purpose.MAIN, AnswerKind.EXTRA: Purpose.EXTRA,
               AnswerKind.ONE_MORE: Purpose.ONE_MORE}[kind]
    return ExerciseRequest(theme_id, purpose, planned=kind is AnswerKind.MAIN)


def has(effects, cls):
    return any(isinstance(e, cls) for e in effects)


@pytest.mark.parametrize("open_, late_, answer", [
    (None, None, Answer(PP, AnswerKind.MAIN, R)),                                 # nothing open or kept from yesterday
    (ExerciseRequest(PP, Purpose.MAIN), None, Answer(CO, AnswerKind.MAIN, R)),     # other theme
    (ExerciseRequest(PP, Purpose.MAIN), None, Answer(PP, AnswerKind.REVIEW, R)),   # other kind
    (None, ExerciseRequest(PP, Purpose.MAIN), Answer(CO, AnswerKind.MAIN, R, late=True)),    # not yesterday's either
    (None, ExerciseRequest(PP, Purpose.MAIN), Answer(PP, AnswerKind.EXTRA, R, late=True)),
    (None, ExerciseRequest(PP, Purpose.MAIN), Answer(PP, AnswerKind.MAIN, R)),     # today's answer, nothing open today
    (ExerciseRequest(PP, Purpose.MAIN), None, Answer(PP, AnswerKind.MAIN, R, late=True)),    # late, nothing kept
])
def test_an_answer_to_neither_the_open_nor_the_late_request_changes_nothing(open_, late_, answer):
    nb = opened(active(learner()), open_, late=late_)
    new, effects = record_answer(nb, M, answer)
    assert new is nb and effects == []


def test_a_second_tap_changes_nothing():
    nb = opened(active(learner()), ExerciseRequest(PP, Purpose.MAIN))
    once, _ = record_answer(nb, M, Answer(PP, AnswerKind.MAIN, R))
    twice, effects = record_answer(once, M, Answer(PP, AnswerKind.MAIN, R))
    assert once.today.open is None
    assert twice is once and effects == []


def test_a_late_main_answer_counts_for_the_theme_but_not_for_today():
    # spec §11: later answers still count for learning
    nb = active(learner(), counter=8, main_answers=3, answers_since_start=3, opening_right=3,
                answer_days=frozenset({DAY - 1}))
    nb = from_yesterday(nb, ExerciseRequest(PP, Purpose.MAIN), open=ExerciseRequest(CO, Purpose.MAIN))
    nb = replace(nb, absent_days=1)                       # yesterday went unanswered
    nb, effects = record_answer(nb, M, Answer(PP, AnswerKind.MAIN, R, late=True))
    p = progress_of(nb, PP)
    assert (p.counter, p.answer_days, p.main_answers, p.answers_since_start, p.opening_right) == (
        9, frozenset({DAY - 1, DAY}), 4, 4, 4)
    assert (nb.today.answered, nb.today.late, nb.today.open) == (0, None, ExerciseRequest(CO, Purpose.MAIN))
    assert nb.absent_days == 0                            # he was here today
    assert effects == []


def test_a_late_wrong_main_answer_opens_no_extras():
    nb = from_yesterday(active(learner(), counter=8, main_answers=3), ExerciseRequest(PP, Purpose.MAIN))
    nb, effects = record_answer(
        nb, M, Answer(PP, AnswerKind.MAIN, W, exercise_kind="fill_gap", late=True))
    assert (progress_of(nb, PP).counter, nb.today.extras_theme, nb.today.extras_left) == (7, None, 0)
    assert not has(effects, ExtrasDue)


def test_a_second_tap_on_yesterdays_question_changes_nothing():
    nb = from_yesterday(active(learner(), counter=8, main_answers=3), ExerciseRequest(PP, Purpose.MAIN))
    once, _ = record_answer(nb, M, Answer(PP, AnswerKind.MAIN, R, late=True))
    twice, effects = record_answer(once, M, Answer(PP, AnswerKind.MAIN, R, late=True))
    assert (once.today.late, progress_of(once, PP).counter) == (None, 9)
    assert twice is once and effects == []


def test_yesterdays_and_todays_question_on_one_theme_are_told_apart():
    # at 1 a day the rotation serves yesterday's theme again: the same request twice
    same = ExerciseRequest(PP, Purpose.MAIN)
    nb = from_yesterday(active(learner(), counter=8, main_answers=3), same, open=same)
    nb, _ = record_answer(nb, M, Answer(PP, AnswerKind.MAIN, R, late=True))
    assert (nb.today.late, nb.today.open, nb.today.answered) == (None, same, 0)
    nb, _ = record_answer(nb, M, Answer(PP, AnswerKind.MAIN, R))
    assert (nb.today.open, nb.today.answered, progress_of(nb, PP).counter) == (None, 1, 10)
    again, effects = record_answer(nb, M, Answer(PP, AnswerKind.MAIN, R, late=True))
    assert again is nb and effects == []


def test_main_answer_moves_the_counter_and_counts_a_day_and_the_streak():
    nb = active(learner(), counter=8, main_answers=3, answers_since_start=3, opening_right=3)
    nb, _ = record_answer(opened(nb, asked(AnswerKind.MAIN)), M, Answer(PP, AnswerKind.MAIN, R))
    p = progress_of(nb, PP)
    assert (p.counter, p.answer_days, p.main_answers, p.answers_since_start, p.opening_right) == (
        9, frozenset({DAY}), 4, 4, 4)
    assert (nb.today.answered, nb.today.open) == (1, None)


@pytest.mark.parametrize("origin, main_answers, outcome, counters", [
    (Origin.LEVEL, 0, R, (1, 6)),    # spec §13: first answer right -1/+1
    (Origin.LEVEL, 0, W, (3, 2)),    # wrong +1/-3
    (Origin.LEVEL, 0, DK, (3, 2)),   # "I don't know" is wrong
    (Origin.LEVEL, 1, R, (2, 5)),    # only the first answer
    (Origin.HOLE, 0, R, (2, 5)),     # not holes
])
def test_only_the_first_main_answer_on_a_new_theme_of_his_level_is_evidence(
        origin, main_answers, outcome, counters):
    nb = active(learner(counters=LevelCounters(down=2, up=5)), origin=origin, main_answers=main_answers)
    nb, _ = record_answer(opened(nb, asked(AnswerKind.MAIN)), M, Answer(PP, AnswerKind.MAIN, outcome))
    assert (nb.counters.down, nb.counters.up) == counters


def test_first_wrong_main_answer_of_the_day_opens_two_extras():
    nb = opened(active(learner(), counter=8, main_answers=3), asked(AnswerKind.MAIN))
    nb, effects = record_answer(
        nb, M, Answer(PP, AnswerKind.MAIN, W, chosen_tag="ps-for-pp", exercise_kind="fill_gap"))
    assert ExtrasDue(PP) in effects
    assert (nb.today.extras_theme, nb.today.extras_left, nb.today.extras_avoid_kind) == (PP, 2, "fill_gap")
    p = progress_of(nb, PP)
    assert (p.counter, p.opening_broken) == (7, True)


def test_no_more_extras_after_the_first_mistake_of_the_day():
    nb = opened(active(learner(), main_answers=3), asked(AnswerKind.MAIN), extras_theme=CO, extras_left=0)
    nb, effects = record_answer(nb, M, Answer(PP, AnswerKind.MAIN, W))
    assert not has(effects, ExtrasDue)
    assert (nb.today.extras_theme, nb.today.extras_left) == (CO, 0)


def test_dont_know_counts_as_wrong_and_records_no_tag():
    nb = opened(active(learner(), counter=8, main_answers=3), asked(AnswerKind.MAIN))
    nb, effects = record_answer(nb, M, Answer(PP, AnswerKind.MAIN, DK, chosen_tag="ps-for-pp"))
    assert progress_of(nb, PP).counter == 7
    assert ExtrasDue(PP) in effects
    assert nb.tag_hits == ()


def test_extra_moves_the_counter_but_not_the_days_the_streak_or_the_level():
    # main_answers=0 pins that an extra is never level evidence
    nb = active(learner(counters=LevelCounters(down=2, up=5)), counter=8,
                answer_days=frozenset({DAY - 1}), main_answers=0, answers_since_start=1)
    nb = opened(nb, asked(AnswerKind.EXTRA), extras_theme=PP, extras_left=2, answered=2)
    nb, effects = record_answer(nb, M, Answer(PP, AnswerKind.EXTRA, R))
    p = progress_of(nb, PP)
    assert (p.counter, p.answer_days, p.main_answers, p.answers_since_start) == (
        9, frozenset({DAY - 1}), 0, 2)
    assert (nb.today.answered, nb.today.extras_left) == (2, 1)
    assert nb.counters == LevelCounters(down=2, up=5)
    assert not has(effects, DayComplete)


def test_a_wrong_extra_takes_one_off_and_earns_no_more_extras():
    nb = opened(active(learner(), counter=8, main_answers=1), asked(AnswerKind.EXTRA),
                extras_theme=PP, extras_left=1)
    nb, effects = record_answer(nb, M, Answer(PP, AnswerKind.EXTRA, W))
    assert progress_of(nb, PP).counter == 7
    assert (nb.today.extras_theme, nb.today.extras_left) == (PP, 0)
    assert not has(effects, ExtrasDue)


def test_an_extra_on_a_passed_theme_is_practice_only():
    nb = set_theme(learner(), CO, state=ThemeState.PASSED_REPEATING, counter=15,
                   review_due=DAY + 3, last_review_on=DAY)
    nb = opened(nb, asked(AnswerKind.EXTRA, CO), extras_theme=CO, extras_left=2)
    before = progress_of(nb, CO)
    nb, _ = record_answer(nb, M, Answer(CO, AnswerKind.EXTRA, W))
    assert progress_of(nb, CO) == before
    assert nb.today.extras_left == 1


def test_one_more_counts_for_the_theme_and_a_day_but_not_the_streak_or_the_level():
    nb = active(learner(counters=LevelCounters(down=2, up=5)), counter=8, main_answers=0)
    nb = opened(nb, asked(AnswerKind.ONE_MORE), main_slots=1, side_slots=0, answered=1)
    nb, effects = record_answer(nb, M, Answer(PP, AnswerKind.ONE_MORE, W))
    p = progress_of(nb, PP)
    assert (p.counter, p.answer_days, p.main_answers) == (7, frozenset({DAY}), 1)
    assert (nb.today.answered, nb.today.one_more_used, nb.today.extras_left) == (1, 1, 0)
    assert nb.counters == LevelCounters(down=2, up=5)
    assert effects == []    # no extras, no evidence, no second DayComplete


@pytest.mark.parametrize("kind, offered", [(AnswerKind.MAIN, True), (AnswerKind.ONE_MORE, False)])
def test_test_out_is_offered_after_five_right_main_answers(kind, offered):
    nb = active(learner(), counter=4, main_answers=4, opening_right=4,
                answer_days=frozenset({36, 37, 38, 39}))
    nb, effects = record_answer(opened(nb, asked(kind)), M, Answer(PP, kind, R))
    assert (TestOutOffer(PP) in effects) is offered


@pytest.mark.parametrize("kind, days, passed", [
    (AnswerKind.MAIN, {2, 3, 5, 7}, True),
    (AnswerKind.MAIN, {2, 3, 5, DAY}, False),     # today is already one of the days
    (AnswerKind.ONE_MORE, {2, 3, 5, 7}, True),    # one more counts as a day
    (AnswerKind.EXTRA, {2, 3, 5, 7}, False),      # an extra does not
    (AnswerKind.EXTRA, {2, 3, 5, 7, 9}, True),
])
def test_a_theme_passes_at_fifteen_on_five_different_days(kind, days, passed):
    nb = active(learner(), counter=14, answer_days=frozenset(days), main_answers=20,
                answers_since_start=20)
    nb = opened(nb, asked(kind), extras_theme=PP, extras_left=2)
    nb, effects = record_answer(nb, M, Answer(PP, kind, R))
    p = progress_of(nb, PP)
    if passed:
        assert (p.state, p.review_due) == (ThemeState.PASSED_REPEATING, DAY + 3)
        assert ThemePassed(PP, CO) in effects
        assert progress_of(nb, CO).state is ThemeState.ACTIVE
    else:
        assert (p.state, p.counter) == (ThemeState.ACTIVE, 15)
        assert not has(effects, ThemePassed)


def test_a_pass_lets_a_paused_theme_come_back_first():
    nb = active(learner(), counter=14, answer_days=frozenset({2, 3, 5, 7}), main_answers=20,
                answers_since_start=20)
    nb = set_theme(nb, "b1-used-to", state=ThemeState.PAUSED, counter=6, started_on=2,
                   paused_on=4, resume_ready=False)
    nb, effects = record_answer(opened(nb, asked(AnswerKind.MAIN)), M, Answer(PP, AnswerKind.MAIN, R))
    assert ThemePassed(PP, "b1-used-to") in effects     # spec §9 plan order 2
    p = progress_of(nb, "b1-used-to")
    assert (p.state, p.counter) == (ThemeState.ACTIVE, 6)


@pytest.mark.parametrize("day, ends_on, after", [
    (5, 7, 5),            # spec §9: the first theme's week ends with today; side slots start tomorrow
    (DAY, None, None),    # a pass after the week is over leaves it over
])
def test_passing_the_first_theme_ends_its_week_today(day, ends_on, after):
    nb = active(learner(day=day, first_theme=PP, first_theme_ends_on=ends_on), counter=14,
                answer_days=frozenset({1, 2, 3, 4}), main_answers=20, answers_since_start=20)
    nb, effects = record_answer(opened(nb, asked(AnswerKind.MAIN)), M, Answer(PP, AnswerKind.MAIN, R))
    assert ThemePassed(PP, CO) in effects
    assert nb.first_theme_ends_on == after
    assert (nb.today.main_slots, nb.today.side_slots) == (2, 1)


@pytest.mark.parametrize("kind", [AnswerKind.MAIN, AnswerKind.EXTRA, AnswerKind.ONE_MORE])
def test_a_stuck_theme_is_paused_and_its_prerequisites_checked(kind):
    # 20th answer with counter 4: below a quarter (spec §11 stuck rule)
    nb = active(learner(), counter=5, main_answers=19, answers_since_start=19)
    nb = opened(nb, asked(kind), extras_theme=PP, extras_left=2)
    nb, effects = record_answer(nb, M, Answer(PP, kind, W))
    p = progress_of(nb, PP)
    assert ThemeStuck(PP) in effects
    assert (p.state, p.counter, p.paused_on) == (ThemeState.PAUSED, 4, DAY)
    assert nb.urgent_checks == ("a2-past-simple",)
    assert progress_of(nb, CO).state is ThemeState.ACTIVE


def test_a_counter_of_a_quarter_is_not_stuck():
    nb = active(learner(), counter=6, main_answers=19, answers_since_start=19)
    nb, effects = record_answer(opened(nb, asked(AnswerKind.MAIN)), M, Answer(PP, AnswerKind.MAIN, W))
    assert progress_of(nb, PP).state is ThemeState.ACTIVE     # 5 at 20 answers
    assert not has(effects, ThemeStuck)
