from dataclasses import replace

import pytest

from coach.engine.effects import (
    DayComplete,
    ExtrasDue,
    FocusStarted,
    HoleFound,
    LevelChanged,
    LevelUpCheckOffer,
    MapFinished,
    MoveDownOffer,
    PatternNoticed,
    TestOutOffer,
    ThemePassed,
    ThemeReopened,
    ThemeStuck,
)
from coach.engine.levels import Level
from coach.engine.notebook import (
    Answer,
    AnswerKind,
    DayState,
    ExerciseRequest,
    FocusThread,
    LevelCounters,
    LevelUpCheck,
    Origin,
    Outcome,
    Purpose,
    SideKind,
    TagHit,
    ThemeState,
    progress_of,
    with_progress,
)
from coach.engine.session import record_answer
from coach.engine.side import pick_side
from tests.fixtures.maps import full_map, tiny_map
from tests.fixtures.notebooks import plain_notebook

M = tiny_map()
PP = "b1-present-perfect"  # B1; prerequisite a2-past-simple; owns tag ps-for-pp
CO = "b1-conditionals"  # next B1 theme in map order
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
    purpose = {AnswerKind.MAIN: Purpose.MAIN, AnswerKind.EXTRA: Purpose.EXTRA, AnswerKind.ONE_MORE: Purpose.ONE_MORE}[
        kind
    ]
    return ExerciseRequest(theme_id, purpose, planned=kind is AnswerKind.MAIN)


def has(effects, cls):
    return any(isinstance(e, cls) for e in effects)


@pytest.mark.parametrize(
    "open_, late_, answer",
    [
        (None, None, Answer(PP, AnswerKind.MAIN, R)),  # nothing open or kept from yesterday
        (ExerciseRequest(PP, Purpose.MAIN), None, Answer(CO, AnswerKind.MAIN, R)),  # other theme
        (ExerciseRequest(PP, Purpose.MAIN), None, Answer(PP, AnswerKind.REVIEW, R)),  # other kind
        (None, ExerciseRequest(PP, Purpose.MAIN), Answer(CO, AnswerKind.MAIN, R, late=True)),  # not yesterday's either
        (None, ExerciseRequest(PP, Purpose.MAIN), Answer(PP, AnswerKind.EXTRA, R, late=True)),
        (None, ExerciseRequest(PP, Purpose.MAIN), Answer(PP, AnswerKind.MAIN, R)),  # today's answer, nothing open today
        (ExerciseRequest(PP, Purpose.MAIN), None, Answer(PP, AnswerKind.MAIN, R, late=True)),  # late, nothing kept
    ],
)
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


@pytest.mark.parametrize("outcome", [W, DK])
@pytest.mark.parametrize("kind", [AnswerKind.MAIN, AnswerKind.EXTRA, AnswerKind.ONE_MORE])
def test_a_miss_on_a_question_he_heard_leaves_the_theme_as_it_was(kind, outcome):
    nb = opened(active(learner(), counter=6), asked(kind), extras_theme=PP, extras_left=2)
    tag = "ps-for-pp" if outcome is W else None
    new, effects = record_answer(nb, M, Answer(PP, kind, outcome, tag, heard=True))
    assert new.progress == nb.progress and new.counters == nb.counters and new.tag_hits == nb.tag_hits
    assert effects == [] and new.today.open is None
    assert new.today.answered == nb.today.answered + (kind is AnswerKind.MAIN)
    assert new.today.extras_left == 2 - (kind is AnswerKind.EXTRA)
    assert new.today.one_more_used == nb.today.one_more_used + (kind is AnswerKind.ONE_MORE)


def test_a_right_answer_to_a_question_he_heard_counts_as_any_other():
    nb = opened(active(learner(), counter=6), ExerciseRequest(PP, Purpose.MAIN))
    assert record_answer(nb, M, Answer(PP, AnswerKind.MAIN, R, heard=True)) == record_answer(
        nb, M, Answer(PP, AnswerKind.MAIN, R)
    )


@pytest.mark.parametrize("planned", [True, False])
def test_a_review_he_misheard_is_still_due(planned):
    nb = set_theme(learner(), PP, state=ThemeState.PASSED_REPEATING, review_due=DAY)
    nb = opened(nb, ExerciseRequest(PP, Purpose.REVIEW, planned=planned))
    new, effects = record_answer(nb, M, Answer(PP, AnswerKind.REVIEW, W, heard=True))
    assert progress_of(new, PP) == progress_of(nb, PP) and effects == []
    assert (new.today.answered, new.today.one_more_used) == ((1, 0) if planned else (0, 1))


def test_the_last_question_of_the_day_misheard_completes_the_day():
    nb = opened(active(learner()), ExerciseRequest(PP, Purpose.MAIN), answered=2)
    new, effects = record_answer(nb, M, Answer(PP, AnswerKind.MAIN, W, heard=True))
    assert effects == [DayComplete(DAY)] and new.today.answered == 3


def test_a_late_main_answer_counts_for_the_theme_but_not_for_today():
    # spec §11: later answers still count for learning
    nb = active(
        learner(), counter=8, main_answers=3, answers_since_start=3, opening_right=3, answer_days=frozenset({DAY - 1})
    )
    nb = from_yesterday(nb, ExerciseRequest(PP, Purpose.MAIN), open=ExerciseRequest(CO, Purpose.MAIN))
    nb = replace(nb, absent_days=1)  # yesterday went unanswered
    nb, effects = record_answer(nb, M, Answer(PP, AnswerKind.MAIN, R, late=True))
    p = progress_of(nb, PP)
    assert (p.counter, p.answer_days, p.main_answers, p.answers_since_start, p.opening_right) == (
        9,
        frozenset({DAY - 1, DAY}),
        4,
        4,
        4,
    )
    assert (nb.today.answered, nb.today.late, nb.today.open) == (0, None, ExerciseRequest(CO, Purpose.MAIN))
    assert nb.absent_days == 0  # he was here today
    assert effects == []


def test_a_late_wrong_main_answer_opens_no_extras():
    nb = from_yesterday(active(learner(), counter=8, main_answers=3), ExerciseRequest(PP, Purpose.MAIN))
    nb, effects = record_answer(nb, M, Answer(PP, AnswerKind.MAIN, W, exercise_kind="fill_gap", late=True))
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
        9,
        frozenset({DAY}),
        4,
        4,
        4,
    )
    assert (nb.today.answered, nb.today.open) == (1, None)


@pytest.mark.parametrize(
    "origin, main_answers, outcome, counters",
    [
        (Origin.LEVEL, 0, R, (1, 6)),  # spec §13: first answer right -1/+1
        (Origin.LEVEL, 0, W, (3, 2)),  # wrong +1/-3
        (Origin.LEVEL, 0, DK, (3, 2)),  # "I don't know" is wrong
        (Origin.LEVEL, 1, R, (2, 5)),  # only the first answer
        (Origin.HOLE, 0, R, (2, 5)),  # not holes
    ],
)
def test_only_the_first_main_answer_on_a_new_theme_of_his_level_is_evidence(origin, main_answers, outcome, counters):
    nb = active(learner(counters=LevelCounters(down=2, up=5)), origin=origin, main_answers=main_answers)
    nb, _ = record_answer(opened(nb, asked(AnswerKind.MAIN)), M, Answer(PP, AnswerKind.MAIN, outcome))
    assert (nb.counters.down, nb.counters.up) == counters


def test_first_wrong_main_answer_of_the_day_opens_two_extras():
    nb = opened(active(learner(), counter=8, main_answers=3), asked(AnswerKind.MAIN))
    nb, effects = record_answer(nb, M, Answer(PP, AnswerKind.MAIN, W, chosen_tag="ps-for-pp", exercise_kind="fill_gap"))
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
    nb = active(
        learner(counters=LevelCounters(down=2, up=5)),
        counter=8,
        answer_days=frozenset({DAY - 1}),
        main_answers=0,
        answers_since_start=1,
    )
    nb = opened(nb, asked(AnswerKind.EXTRA), extras_theme=PP, extras_left=2, answered=2)
    nb, effects = record_answer(nb, M, Answer(PP, AnswerKind.EXTRA, R))
    p = progress_of(nb, PP)
    assert (p.counter, p.answer_days, p.main_answers, p.answers_since_start) == (9, frozenset({DAY - 1}), 0, 2)
    assert (nb.today.answered, nb.today.extras_left) == (2, 1)
    assert nb.counters == LevelCounters(down=2, up=5)
    assert not has(effects, DayComplete)


def test_a_wrong_extra_takes_one_off_and_earns_no_more_extras():
    nb = opened(active(learner(), counter=8, main_answers=1), asked(AnswerKind.EXTRA), extras_theme=PP, extras_left=1)
    nb, effects = record_answer(nb, M, Answer(PP, AnswerKind.EXTRA, W))
    assert progress_of(nb, PP).counter == 7
    assert (nb.today.extras_theme, nb.today.extras_left) == (PP, 0)
    assert not has(effects, ExtrasDue)


def test_an_extra_on_a_passed_theme_is_practice_only():
    nb = set_theme(learner(), CO, state=ThemeState.PASSED_REPEATING, counter=15, review_due=DAY + 3, last_review_on=DAY)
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
    assert effects == []  # no extras, no evidence, no second DayComplete


@pytest.mark.parametrize("kind, offered", [(AnswerKind.MAIN, True), (AnswerKind.ONE_MORE, True)])
def test_test_out_is_offered_after_five_right_main_answers(kind, offered):
    nb = active(learner(), counter=4, main_answers=4, opening_right=4, answer_days=frozenset({36, 37, 38, 39}))
    nb, effects = record_answer(opened(nb, asked(kind)), M, Answer(PP, kind, R))
    assert (TestOutOffer(PP) in effects) is offered


@pytest.mark.parametrize(
    "kind, days, passed",
    [
        (AnswerKind.MAIN, {2, 3, 5, 7}, True),
        (AnswerKind.MAIN, {2, 3, 5, DAY}, False),  # today is already one of the days
        (AnswerKind.ONE_MORE, {2, 3, 5, 7}, True),  # one more counts as a day
        (AnswerKind.EXTRA, {2, 3, 5, 7}, False),  # an extra does not
        (AnswerKind.EXTRA, {2, 3, 5, 7, 9}, True),
    ],
)
def test_a_theme_passes_at_fifteen_on_five_different_days(kind, days, passed):
    nb = active(learner(), counter=14, answer_days=frozenset(days), main_answers=20, answers_since_start=20)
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
    nb = active(learner(), counter=14, answer_days=frozenset({2, 3, 5, 7}), main_answers=20, answers_since_start=20)
    nb = set_theme(nb, "b1-used-to", state=ThemeState.PAUSED, counter=6, started_on=2, paused_on=4, resume_ready=False)
    nb, effects = record_answer(opened(nb, asked(AnswerKind.MAIN)), M, Answer(PP, AnswerKind.MAIN, R))
    assert ThemePassed(PP, "b1-used-to") in effects  # spec §9 plan order 2
    p = progress_of(nb, "b1-used-to")
    assert (p.state, p.counter) == (ThemeState.ACTIVE, 6)


@pytest.mark.parametrize(
    "day, ends_on, after",
    [
        (5, 7, 5),  # spec §9: the first theme's week ends with today; side slots start tomorrow
        (DAY, None, None),  # a pass after the week is over leaves it over
    ],
)
def test_passing_the_first_theme_ends_its_week_today(day, ends_on, after):
    nb = active(
        learner(day=day, first_theme=PP, first_theme_ends_on=ends_on),
        counter=14,
        answer_days=frozenset({1, 2, 3, 4}),
        main_answers=20,
        answers_since_start=20,
    )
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
    assert progress_of(nb, PP).state is ThemeState.ACTIVE  # 5 at 20 answers
    assert not has(effects, ThemeStuck)


def reviewing(nb, theme_id=CO, **fields):
    base = {
        "state": ThemeState.PASSED_REPEATING,
        "counter": 15,
        "passed_on": 1,
        "review_step": 1,
        "review_due": DAY,
        "last_review_on": DAY - 7,
    }
    return set_theme(nb, theme_id, **(base | fields))


def review_request(theme_id=CO):
    return ExerciseRequest(theme_id, Purpose.REVIEW, side_kind=SideKind.REVIEW)


def test_a_right_review_moves_to_the_next_gap_and_counts_for_the_streak():
    nb = opened(reviewing(learner()), review_request())
    nb, effects = record_answer(nb, M, Answer(CO, AnswerKind.REVIEW, R))
    p = progress_of(nb, CO)
    assert (p.review_step, p.review_due, p.signals) == (2, DAY + 14, (False,))
    assert nb.today.answered == 1 and nb.recent_side == (SideKind.REVIEW,)
    assert effects == []


def test_a_wrong_review_goes_back_to_three_days_and_opens_extras():
    nb = opened(reviewing(learner()), review_request())
    nb, effects = record_answer(nb, M, Answer(CO, AnswerKind.REVIEW, W))
    p = progress_of(nb, CO)
    assert (p.state, p.review_step, p.review_due, p.signals) == (ThemeState.PASSED_REPEATING, 0, DAY + 3, (True,))
    assert ExtrasDue(CO) in effects
    assert (nb.today.extras_theme, nb.today.extras_left) == (CO, 2)


def test_two_failed_signals_of_the_last_three_reopen_the_theme():
    # no theme is active, so the reopened one takes the free slot
    nb = opened(reviewing(learner(), signals=(True, False)), review_request())
    nb, effects = record_answer(nb, M, Answer(CO, AnswerKind.REVIEW, W))
    p = progress_of(nb, CO)
    assert ThemeReopened(CO) in effects
    assert (p.state, p.origin, p.counter, p.signals) == (ThemeState.ACTIVE, Origin.REOPENED, 8, ())


def test_the_one_review_of_a_dropped_theme_returns_it_to_repeating_when_wrong():
    nb = set_theme(
        learner(), CO, state=ThemeState.PASSED_DROPPED, counter=15, passed_on=1, repeat_chosen=True, review_due=DAY
    )
    nb, _ = record_answer(opened(nb, review_request()), M, Answer(CO, AnswerKind.REVIEW, W))
    p = progress_of(nb, CO)
    assert (p.state, p.review_step, p.review_due, p.signals) == (ThemeState.PASSED_REPEATING, 0, DAY + 3, (True,))


@pytest.mark.parametrize("state", [ThemeState.PASSED_RETIRED, ThemeState.PASSED_DROPPED])
def test_a_review_of_a_theme_with_no_review_due_is_practice_only(state):
    nb = reviewing(learner(), state=state, review_step=5, review_due=None, repeat_chosen=True)
    before = progress_of(nb, CO)
    nb = opened(nb, ExerciseRequest(CO, Purpose.REVIEW))  # map-finished practice (spec §11)
    nb, effects = record_answer(nb, M, Answer(CO, AnswerKind.REVIEW, W))
    assert progress_of(nb, CO) == before
    assert ExtrasDue(CO) in effects and nb.today.answered == 1


def test_a_review_served_as_one_more_counts_toward_the_cap_not_the_streak():
    nb = opened(
        reviewing(learner()),
        ExerciseRequest(CO, Purpose.REVIEW, planned=False),
        main_slots=1,
        side_slots=0,
        answered=1,
        one_more_used=3,
    )
    nb, effects = record_answer(nb, M, Answer(CO, AnswerKind.REVIEW, R))
    assert (nb.today.answered, nb.today.one_more_used, nb.recent_side) == (1, 4, ())
    assert progress_of(nb, CO).review_due == DAY + 14
    assert not has(effects, DayComplete)


def test_a_wrong_review_served_as_one_more_earns_no_extras():
    # spec §9: an optional "one more" answer cannot trigger the two extras
    nb = opened(reviewing(learner()), ExerciseRequest(CO, Purpose.REVIEW, planned=False))
    nb, effects = record_answer(nb, M, Answer(CO, AnswerKind.REVIEW, W, exercise_kind="fill_gap"))
    assert not has(effects, ExtrasDue)
    assert (nb.today.extras_theme, nb.today.extras_left, nb.today.one_more_used) == (None, 0, 1)
    assert progress_of(nb, CO).review_due == DAY + 3  # the review still counts


@pytest.mark.parametrize(
    "theme_id, state, checked_on, outcome, after, counters, remembered",
    [
        (
            "a2-past-simple",
            ThemeState.ASSUMED_KNOWN,
            None,
            R,
            ThemeState.CHECKED_ONCE,
            (1, 6),
            SideKind.URGENT_CHECK,
        ),  # one below: -1/+1
        (
            "a1-be",
            ThemeState.ASSUMED_KNOWN,
            None,
            W,
            ThemeState.SUSPECT,
            (4, 1),
            SideKind.URGENT_CHECK,
        ),  # two below, failed: +2/-4
        (
            "a1-be",
            ThemeState.CHECKED_ONCE,
            DAY - 30,
            R,
            ThemeState.CHECKED,
            (2, 5),
            SideKind.CONFIRM_CHECK,
        ),  # confirming check: no evidence, not a first spot check
    ],
)
def test_a_spot_check_changes_the_state_and_only_the_first_is_evidence(
    theme_id, state, checked_on, outcome, after, counters, remembered
):
    nb = learner(counters=LevelCounters(down=2, up=5), urgent_checks=(theme_id,))
    nb = set_theme(nb, theme_id, state=state, checked_right_on=checked_on)
    nb = opened(nb, ExerciseRequest(theme_id, Purpose.SPOT_CHECK, side_kind=SideKind.URGENT_CHECK))
    nb, _ = record_answer(nb, M, Answer(theme_id, AnswerKind.SPOT_CHECK, outcome))
    assert progress_of(nb, theme_id).state is after
    assert (nb.counters.down, nb.counters.up) == counters
    assert (nb.urgent_checks, nb.recent_side, nb.today.answered) == ((), (remembered,), 1)


def test_an_urgent_check_of_a_checked_theme_does_not_meet_the_spot_check_floor():
    nb = learner(
        urgent_checks=("a1-be",),
        recent_side=(SideKind.REVIEW, SideKind.REVIEW),
        focus=FocusThread("tense", started_on=DAY - 2),
    )
    nb = set_theme(nb, "a1-be", state=ThemeState.CHECKED, checked_right_on=DAY - 60)
    nb = opened(nb, ExerciseRequest("a1-be", Purpose.SPOT_CHECK, side_kind=SideKind.URGENT_CHECK))
    nb, _ = record_answer(nb, M, Answer("a1-be", AnswerKind.SPOT_CHECK, R))
    assert nb.recent_side == (SideKind.REVIEW, SideKind.REVIEW, SideKind.CONFIRM_CHECK)
    # spec §11: the floor still wants a first spot check, ahead of the due focus slot
    assert pick_side(nb, M) == (SideKind.PREREQ_CHECK, "a2-past-simple")


def test_a_right_first_spot_check_keeps_its_exercise_kind():
    nb = opened(learner(), ExerciseRequest("a2-past-simple", Purpose.SPOT_CHECK, side_kind=SideKind.SPOT_CHECK))
    nb, _ = record_answer(nb, M, Answer("a2-past-simple", AnswerKind.SPOT_CHECK, R, exercise_kind="fill_gap"))
    p = progress_of(nb, "a2-past-simple")
    assert (p.state, p.checked_right_on) == (ThemeState.CHECKED_ONCE, DAY)
    assert p.checked_kind == "fill_gap"  # spec §9: the confirming check uses another kind


@pytest.mark.parametrize(
    "outcome, state, starts",
    [
        (R, ThemeState.CHECKED_ONCE, CO),  # skipped: the next theme takes its turn
        (W, ThemeState.ACTIVE, PP),  # failed: the theme starts at once
    ],
)
def test_an_entry_check_settles_the_theme_and_the_plan_moves_on(outcome, state, starts):
    nb = set_theme(learner(), PP, entry_check=True)  # left by a level change (spec §13)
    nb = opened(nb, ExerciseRequest(PP, Purpose.SPOT_CHECK))  # served in a main slot
    nb, _ = record_answer(nb, M, Answer(PP, AnswerKind.SPOT_CHECK, outcome))
    p = progress_of(nb, PP)
    assert (p.state, p.entry_check) == (state, False)
    assert progress_of(nb, starts).state is ThemeState.ACTIVE
    assert (nb.today.answered, nb.recent_side, nb.counters) == (1, (), LevelCounters())


@pytest.mark.parametrize(
    "outcome, after, effects_",
    [
        (R, ThemeState.CHECKED_ONCE, []),
        (W, ThemeState.ACTIVE, [HoleFound("a2-past-simple")]),  # a hole, started at once: nothing else is active
    ],
)
def test_a_second_check_settles_a_suspect_theme_without_evidence(outcome, after, effects_):
    nb = set_theme(
        learner(counters=LevelCounters(down=2, up=5)), "a2-past-simple", state=ThemeState.SUSPECT, suspect_on=DAY - 1
    )
    nb = opened(nb, ExerciseRequest("a2-past-simple", Purpose.SECOND_CHECK, side_kind=SideKind.SECOND_CHECK))
    nb, effects = record_answer(nb, M, Answer("a2-past-simple", AnswerKind.SECOND_CHECK, outcome))
    assert progress_of(nb, "a2-past-simple").state is after
    assert nb.counters == LevelCounters(down=2, up=5)
    assert effects == effects_ and nb.today.answered == 1


def test_a_hole_found_by_a_second_check_starts_at_once_when_there_is_room():
    # no theme is active; a2-past-simple is a prerequisite of b1-present-perfect, in his plan
    nb = set_theme(learner(), "a2-past-simple", state=ThemeState.SUSPECT, suspect_on=DAY - 1)
    nb = opened(nb, ExerciseRequest("a2-past-simple", Purpose.SECOND_CHECK, side_kind=SideKind.SECOND_CHECK))
    nb, effects = record_answer(nb, M, Answer("a2-past-simple", AnswerKind.SECOND_CHECK, W))
    p = progress_of(nb, "a2-past-simple")
    assert (p.state, p.origin, p.started_on) == (ThemeState.ACTIVE, Origin.HOLE, DAY)
    assert effects == [HoleFound("a2-past-simple")]


def test_a_focus_exercise_changes_no_theme_but_counts_and_records_its_tag():
    nb = learner(focus=FocusThread("tense", started_on=DAY - 2))
    before = dict(nb.progress)
    nb = opened(nb, ExerciseRequest("", Purpose.FOCUS, family="tense", side_kind=SideKind.FOCUS))
    nb, _ = record_answer(nb, M, Answer("a2-past-simple", AnswerKind.FOCUS, W, chosen_tag="past-form"))
    assert dict(nb.progress) == before
    assert (nb.today.answered, nb.recent_side, nb.focus.last_slot_on) == (1, (SideKind.FOCUS,), DAY)
    assert [(h.tag, h.in_theme) for h in nb.tag_hits] == [("past-form", "a2-past-simple")]


@pytest.mark.parametrize(
    "request_, answer, review_due, hits",
    [
        (review_request(), Answer(CO, AnswerKind.REVIEW, R, late=True), DAY + 14, []),
        (
            ExerciseRequest("", Purpose.FOCUS, family="tense", side_kind=SideKind.FOCUS),
            Answer("a2-past-simple", AnswerKind.FOCUS, W, chosen_tag="past-form", late=True),
            DAY,
            [("past-form", "a2-past-simple")],
        ),
    ],
    ids=["review", "focus"],
)
def test_a_late_side_answer_counts_for_learning_but_not_for_the_side_slots_or_the_day(
    request_, answer, review_due, hits
):
    nb = reviewing(learner(focus=FocusThread("tense", started_on=DAY - 2, last_slot_on=DAY - 1)))
    nb = from_yesterday(nb, request_, answered=3)  # today's set is already done
    nb, effects = record_answer(nb, M, answer)
    assert progress_of(nb, CO).review_due == review_due
    assert [(h.tag, h.in_theme) for h in nb.tag_hits] == hits
    assert (nb.today.answered, nb.today.late, nb.recent_side, nb.focus.last_slot_on) == (3, None, (), DAY - 1)
    assert effects == []  # no second DayComplete


def test_a_mistake_of_another_theme_twice_in_14_days_gets_that_theme_checked():
    old = TagHit("past-form", "tense", "a2-past-simple", "b1-passive", DAY - 5)
    nb = opened(active(learner(tag_hits=(old,)), main_answers=3), asked(AnswerKind.MAIN))
    nb, _ = record_answer(nb, M, Answer(PP, AnswerKind.MAIN, W, chosen_tag="past-form"))
    assert nb.urgent_checks == ("a2-past-simple",)
    assert nb.tag_triggered_on["a2-past-simple"] == DAY


def test_a_tag_trigger_that_reopens_a_theme_gives_it_the_free_slot():
    old = TagHit("past-form", "tense", "a2-past-simple", "b1-passive", DAY - 5)
    nb = reviewing(learner(tag_hits=(old,)))  # no theme is active
    nb = reviewing(nb, "a2-past-simple", review_due=DAY + 20, signals=(True,))
    nb = opened(nb, review_request())
    nb, effects = record_answer(nb, M, Answer(CO, AnswerKind.REVIEW, W, chosen_tag="past-form"))
    assert ThemeReopened("a2-past-simple") in effects
    p = progress_of(nb, "a2-past-simple")
    assert (p.state, p.origin) == (ThemeState.ACTIVE, Origin.REOPENED)


def test_the_third_hit_in_a_family_within_14_days_is_noticed():
    hits = tuple(TagHit("ps-for-pp", "tense", PP, PP, DAY - d) for d in (6, 2))
    nb = opened(active(learner(tag_hits=hits), main_answers=3), asked(AnswerKind.MAIN))
    nb, effects = record_answer(nb, M, Answer(PP, AnswerKind.MAIN, W, chosen_tag="ps-for-pp"))
    assert PatternNoticed("tense", 3) in effects  # spec §12: third time in two weeks
    assert nb.focus is None


def test_four_hits_across_two_themes_start_a_focus_thread():
    hits = (
        TagHit("ps-for-pp", "tense", PP, PP, DAY - 6),
        TagHit("ps-for-pp", "tense", PP, PP, DAY - 4),
        TagHit("past-form", "tense", "a2-past-simple", "a2-past-simple", DAY - 2),
    )
    nb = opened(active(learner(tag_hits=hits), main_answers=3), asked(AnswerKind.MAIN))
    nb, effects = record_answer(nb, M, Answer(PP, AnswerKind.MAIN, W, chosen_tag="ps-for-pp"))
    assert FocusStarted("tense") in effects
    assert nb.focus == FocusThread("tense", started_on=DAY)


@pytest.mark.parametrize("day, offered", [(DAY, True), (7, False)])  # no offer before day 8
def test_evidence_over_the_down_line_brings_the_move_down_offer(day, offered):
    nb = learner(day=day, counters=LevelCounters(down=7))  # 1 a day: line 8
    nb = opened(nb, ExerciseRequest("a2-past-simple", Purpose.SPOT_CHECK, side_kind=SideKind.SPOT_CHECK))
    nb, effects = record_answer(nb, M, Answer("a2-past-simple", AnswerKind.SPOT_CHECK, W))
    assert (MoveDownOffer(Level.A2) in effects, nb.move_down_offered) == (offered, offered)


def test_evidence_over_the_up_line_brings_the_level_up_check_offer():
    nb = active(learner(counters=LevelCounters(up=13)), main_answers=0)  # 1 a day: line 14
    nb, effects = record_answer(opened(nb, asked(AnswerKind.MAIN)), M, Answer(PP, AnswerKind.MAIN, R))
    assert LevelUpCheckOffer(Level.B2) in effects
    assert nb.level_up_check == LevelUpCheck()


def test_finishing_every_theme_of_his_level_moves_him_up():
    nb = learner()
    for t in (PP, CO, "b1-passive", "b1-used-to"):
        nb = set_theme(nb, t, state=ThemeState.PASSED_REPEATING, passed_on=5, review_due=DAY + 3)
    nb = active(
        nb, "b1-reported", counter=14, answer_days=frozenset({2, 3, 5, 7}), main_answers=20, answers_since_start=20
    )
    nb = opened(nb, ExerciseRequest("b1-reported", Purpose.MAIN))
    nb, effects = record_answer(nb, M, Answer("b1-reported", AnswerKind.MAIN, R))
    assert ThemePassed("b1-reported", "b2-third-conditional") in effects
    assert LevelChanged(Level.B1, Level.B2) in effects and nb.level is Level.B2
    assert progress_of(nb, "b2-third-conditional").state is ThemeState.ACTIVE


def test_a_right_second_check_that_finishes_his_level_moves_him_up():
    nb = learner(level=Level.A2)
    nb = set_theme(nb, "a2-past-simple", state=ThemeState.PASSED_REPEATING, passed_on=5, review_due=DAY + 3)
    nb = set_theme(nb, "a2-comparatives", state=ThemeState.CHECKED, checked_right_on=DAY - 50)
    nb = set_theme(nb, "a2-some-any", state=ThemeState.SUSPECT, suspect_on=DAY - 1)  # kept by a move down
    nb = opened(nb, ExerciseRequest("a2-some-any", Purpose.SECOND_CHECK, side_kind=SideKind.SECOND_CHECK))
    nb, effects = record_answer(nb, M, Answer("a2-some-any", AnswerKind.SECOND_CHECK, R))
    assert effects == [LevelChanged(Level.A2, Level.B1)]  # spec §13: every theme of A2 is done
    assert nb.level is Level.B1
    assert progress_of(nb, PP).state is ThemeState.ACTIVE


def test_finishing_c2_ends_the_map_without_a_level_move():
    # spec §13: no move above C2
    fm = full_map()
    nb = replace(plain_notebook(Level.C2, fm, questions_per_day=1), day=DAY, today=DayState(main_slots=1))
    *others, last = [theme.id for theme in fm.at(Level.C2)]
    for theme_id in others:
        nb = set_theme(nb, theme_id, state=ThemeState.PASSED_REPEATING, passed_on=5, review_due=DAY + 3)
    nb = active(nb, last, counter=14, answer_days=frozenset({2, 3, 5, 7}), main_answers=20, answers_since_start=20)
    nb, effects = record_answer(opened(nb, ExerciseRequest(last, Purpose.MAIN)), fm, Answer(last, AnswerKind.MAIN, R))
    assert ThemePassed(last, None) in effects and MapFinished() in effects
    assert not has(effects, LevelChanged) and nb.level is Level.C2


@pytest.mark.parametrize("told, said", [(False, True), (True, False)])
def test_map_finished_is_said_once(told, said):
    nb = learner(level=Level.B2, map_finished_told=told)
    nb = set_theme(nb, "b2-third-conditional", state=ThemeState.PASSED_REPEATING, passed_on=5, review_due=DAY + 3)
    nb = active(nb, "b2-wish", counter=14, answer_days=frozenset({2, 3, 5, 7}), main_answers=20, answers_since_start=20)
    nb = opened(nb, ExerciseRequest("b2-wish", Purpose.MAIN))
    nb, effects = record_answer(nb, M, Answer("b2-wish", AnswerKind.MAIN, R))
    assert (MapFinished() in effects) is said
    assert nb.map_finished_told


@pytest.mark.parametrize("answered, skipped, complete", [(1, 0, False), (2, 0, True), (1, 1, True)])
def test_day_complete_when_this_answer_finishes_the_planned_set(answered, skipped, complete):
    nb = opened(
        active(learner(), main_answers=3),
        asked(AnswerKind.MAIN),
        main_slots=2,
        side_slots=1,
        answered=answered,
        skipped=skipped,
    )
    nb, effects = record_answer(nb, M, Answer(PP, AnswerKind.MAIN, R))
    assert (DayComplete(DAY) in effects) is complete


def test_a_late_review_of_a_theme_that_was_reopened_since_is_practice_only():
    # yesterday's review question, answered after the theme went back into the plan
    nb = set_theme(
        learner(), CO, state=ThemeState.ACTIVE, origin=Origin.REOPENED, counter=8, started_on=1, review_due=None
    )
    before = progress_of(nb, CO)
    nb = from_yesterday(nb, review_request())
    nb, effects = record_answer(nb, M, Answer(CO, AnswerKind.REVIEW, R, late=True))
    assert progress_of(nb, CO) == before  # not put back on the review schedule
    assert (nb.today.late, effects) == (None, [])


def test_a_hole_is_reported_once_when_two_second_checks_on_it_are_answered():
    # yesterday's second check and today's are on the same theme; the first wrong answer makes the hole
    request = ExerciseRequest("a2-past-simple", Purpose.SECOND_CHECK, side_kind=SideKind.SECOND_CHECK)
    nb = set_theme(learner(), "a2-past-simple", state=ThemeState.SUSPECT, suspect_on=DAY - 2)
    nb = from_yesterday(nb, request, open=request)
    nb, first = record_answer(nb, M, Answer("a2-past-simple", AnswerKind.SECOND_CHECK, W, late=True))
    nb, second = record_answer(nb, M, Answer("a2-past-simple", AnswerKind.SECOND_CHECK, W))
    assert progress_of(nb, "a2-past-simple").state is ThemeState.ACTIVE  # the hole started at once: there was room
    assert first == [HoleFound("a2-past-simple")]
    assert not has(second, HoleFound)


def test_an_answer_that_pauses_its_theme_as_stuck_earns_no_extras():
    # founder default: extras on a theme paused as stuck would be practice only
    nb = active(learner(), counter=5, main_answers=19, answers_since_start=19)
    answer = Answer(PP, AnswerKind.MAIN, W, exercise_kind="fill_gap")
    nb, effects = record_answer(opened(nb, asked(AnswerKind.MAIN)), M, answer)
    assert effects == [ThemeStuck(PP)]
    assert (nb.today.extras_theme, nb.today.extras_left, nb.today.extras_avoid_kind) == (None, 0, None)
    # the theme that took the free slot: its miss is the day's first to earn extras
    assert progress_of(nb, CO).state is ThemeState.ACTIVE
    nb, effects = record_answer(opened(nb, asked(AnswerKind.MAIN, CO)), M, Answer(CO, AnswerKind.MAIN, W))
    assert ExtrasDue(CO) in effects


def test_a_stuck_pause_leaves_the_extras_an_earlier_miss_earned():
    nb = active(learner(), counter=5, main_answers=19, answers_since_start=19)
    nb = opened(nb, asked(AnswerKind.MAIN), extras_theme=CO, extras_left=2, extras_avoid_kind="pick_word")
    nb, effects = record_answer(nb, M, Answer(PP, AnswerKind.MAIN, W))
    assert ThemeStuck(PP) in effects
    assert (nb.today.extras_theme, nb.today.extras_left, nb.today.extras_avoid_kind) == (CO, 2, "pick_word")


def test_a_hole_is_reported_once_when_there_is_no_room_to_start_it():
    # 1 a day: PP holds the one active slot, so the hole stays a hole and the second wrong check meets the guard
    request = ExerciseRequest("a2-past-simple", Purpose.SECOND_CHECK, side_kind=SideKind.SECOND_CHECK)
    nb = set_theme(active(learner()), "a2-past-simple", state=ThemeState.SUSPECT, suspect_on=DAY - 2)
    nb = from_yesterday(nb, request, open=request)
    nb, first = record_answer(nb, M, Answer("a2-past-simple", AnswerKind.SECOND_CHECK, W, late=True))
    nb, second = record_answer(nb, M, Answer("a2-past-simple", AnswerKind.SECOND_CHECK, W))
    assert progress_of(nb, "a2-past-simple").state is ThemeState.HOLE
    assert first == [HoleFound("a2-past-simple")]
    assert not has(second, HoleFound)
