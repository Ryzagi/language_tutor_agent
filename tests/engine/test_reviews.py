from dataclasses import replace

import pytest

from coach.engine.counter import count_answer, is_passed
from coach.engine.notebook import Origin, Outcome, ThemeProgress, ThemeState
from coach.engine.reviews import (
    add_signal,
    days_overdue,
    drop,
    dropped_review,
    keep,
    reopen,
    review,
    should_reopen,
    start_reviews,
)

NOT_RIGHT = [Outcome.WRONG, Outcome.DONT_KNOW]
GAPS = (3, 7, 14, 30, 60, 120)  # §11 Reviews


def repeating(step: int, last: int, **fields) -> ThemeProgress:
    return ThemeProgress(
        "a2-past-simple",
        ThemeState.PASSED_REPEATING,
        counter=15,
        review_step=step,
        last_review_on=last,
        review_due=last + GAPS[step],
        **fields,
    )


def dropped(**fields) -> ThemeProgress:
    return ThemeProgress(
        "a2-past-simple",
        ThemeState.PASSED_DROPPED,
        counter=15,
        review_due=41,
        repeat_chosen=True,
        **fields,
    )


def test_a_passed_theme_waits_for_no_entry_check():
    waiting = ThemeProgress("a2-past-simple", ThemeState.IN_PLAN, counter=15, entry_check=True)
    assert start_reviews(waiting, 20).entry_check is False


def test_a_reopened_theme_waits_for_no_entry_check():
    assert reopen(repeating(2, 100, entry_check=True)).entry_check is False


def test_a_passed_theme_first_comes_back_after_3_days():
    active = ThemeProgress("a2-past-simple", ThemeState.ACTIVE, counter=15, signals=(True,))
    p = start_reviews(active, 20)
    assert (p.state, p.passed_on, p.review_step, p.review_due, p.last_review_on, p.signals) == (
        ThemeState.PASSED_REPEATING,
        20,
        0,
        23,
        20,
        (),
    )


@pytest.mark.parametrize(
    "step, day, new_step, due",
    [(0, 103, 1, 110), (1, 107, 2, 121), (2, 114, 3, 144), (3, 130, 4, 190), (4, 160, 5, 280)],
)
def test_a_right_review_on_time_moves_to_the_next_gap(step, day, new_step, due):
    p = review(repeating(step, 100), Outcome.RIGHT, day)
    assert (p.state, p.review_step, p.review_due, p.last_review_on, p.signals) == (
        ThemeState.PASSED_REPEATING,
        new_step,
        due,
        day,
        (False,),
    )


@pytest.mark.parametrize(
    "step, last, day, new_step, due",
    [
        (1, 10, 30, 3, 60),  # 20 days passed: the first gap longer than 20 is 30
        (0, 10, 24, 3, 54),  # 14 days passed: "longer than" 14 is 30, not 14
        (4, 100, 240, 5, 360),  # 140 days passed: capped at 120, and not retired
        (3, 10, 20, 4, 80),  # brought forward after 10 days: still one step on
    ],
)
def test_a_late_review_moves_to_the_first_gap_longer_than_the_time_passed(step, last, day, new_step, due):
    p = review(repeating(step, last), Outcome.RIGHT, day)
    assert (p.state, p.review_step, p.review_due) == (ThemeState.PASSED_REPEATING, new_step, due)


@pytest.mark.parametrize("outcome", NOT_RIGHT)
@pytest.mark.parametrize("step", [2, 5])
def test_a_wrong_review_goes_back_to_3_days(step, outcome):
    p = review(repeating(step, 100), outcome, 250)
    assert (p.state, p.review_step, p.review_due, p.last_review_on, p.signals) == (
        ThemeState.PASSED_REPEATING,
        0,
        253,
        250,
        (True,),
    )


@pytest.mark.parametrize("day", [220, 300])  # on time and late
def test_one_right_answer_at_the_120_day_gap_retires_the_theme(day):
    p = review(repeating(5, 100), Outcome.RIGHT, day)
    assert (p.state, p.review_due) == (ThemeState.PASSED_RETIRED, None)
    assert days_overdue(p, day + 200) == 0


def test_only_the_last_3_signals_count():
    p = add_signal(repeating(2, 100, signals=(True, False, False)), True)
    assert p.signals == (False, False, True)
    assert not should_reopen(p)


@pytest.mark.parametrize(
    "signals, reopens",
    [
        ((True, True), True),
        ((True, False, True), True),
        ((False, True, True), True),
        ((False, True), False),
        ((True, False, False), False),
        ((), False),
    ],
)
def test_should_reopen_at_2_failed_of_the_last_3(signals, reopens):
    assert should_reopen(repeating(2, 100, signals=signals)) is reopens


def test_a_wrong_review_adds_a_failed_signal_but_does_not_reopen():
    p = review(repeating(2, 100, signals=(False, True)), Outcome.WRONG, 114)
    assert (p.state, p.signals) == (ThemeState.PASSED_REPEATING, (False, True, True))
    assert should_reopen(p)


def test_a_reopened_theme_restarts_at_counter_8():
    p = reopen(repeating(2, 100, signals=(True, False, True), answers_since_start=31))
    assert (p.state, p.origin, p.counter, p.signals, p.answers_since_start, p.review_due) == (
        ThemeState.IN_PLAN,
        Origin.REOPENED,
        8,
        (),
        0,
        None,
    )


def test_a_reopened_theme_passes_at_15_without_the_day_minimum():
    tested_out = repeating(2, 100, answer_days=frozenset({3}))  # passed by test-out on day 3
    p = replace(reopen(tested_out), state=ThemeState.ACTIVE)
    for _ in range(6):
        p = count_answer(p, True, 120, counts_as_day=True)
    assert (p.counter, is_passed(p)) == (14, False)
    p = count_answer(p, True, 120, counts_as_day=True)
    assert (p.counter, is_passed(p)) == (15, True)


@pytest.mark.parametrize(
    "state, due, day, overdue",
    [
        (ThemeState.PASSED_REPEATING, 10, 9, 0),
        (ThemeState.PASSED_REPEATING, 10, 10, 0),
        (ThemeState.PASSED_REPEATING, 10, 12, 2),
        (ThemeState.PASSED_DROPPED, 10, 12, 2),
        (ThemeState.PASSED_DROPPED, None, 12, 0),
        (ThemeState.PASSED_RETIRED, None, 12, 0),
    ],
)
def test_days_overdue(state, due, day, overdue):
    assert days_overdue(ThemeProgress("a2-past-simple", state, review_due=due), day) == overdue


def test_drop_and_keep():
    p = repeating(1, 100)
    gone = drop(p)
    assert (gone.state, gone.review_due, gone.repeat_chosen) == (ThemeState.PASSED_DROPPED, None, True)
    kept = keep(p)
    assert (kept.state, kept.review_due, kept.repeat_chosen) == (ThemeState.PASSED_REPEATING, 107, True)


def test_a_right_review_of_a_dropped_theme_keeps_it_dropped():
    p = dropped_review(dropped(), Outcome.RIGHT, 41)
    assert (p.state, p.review_due) == (ThemeState.PASSED_DROPPED, None)


@pytest.mark.parametrize("outcome", NOT_RIGHT)
def test_a_failed_review_of_a_dropped_theme_repeats_it_from_3_days(outcome):
    p = dropped_review(dropped(review_step=3, signals=(False,)), outcome, 41)
    assert (p.state, p.review_step, p.review_due, p.signals, p.last_review_on) == (
        ThemeState.PASSED_REPEATING,
        0,
        44,
        (True,),
        41,
    )
