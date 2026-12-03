from dataclasses import replace

import pytest

from coach.engine.levels import Level
from coach.engine.notebook import DayState, ThemeState, progress_of, with_progress
from coach.engine.rules import RULES
from coach.engine.slots import day_slots, effective_questions, overdue_reviews
from tests.fixtures.maps import full_map, tiny_map
from tests.fixtures.notebooks import plain_notebook

LOWER = ["a1-be", "a1-articles", "a1-plural", "a2-past-simple", "a2-comparatives", "a2-some-any"]


def put(nb, theme_id, **changes):
    return with_progress(nb, replace(progress_of(nb, theme_id), **changes))


def due(nb, theme_id, review_due):
    return put(nb, theme_id, state=ThemeState.PASSED_REPEATING, review_due=review_due)


def b1(per_day=3, **changes):
    return replace(plain_notebook(Level.B1, tiny_map(), questions_per_day=per_day), **changes)


@pytest.mark.parametrize("per_day, main, side", [(3, 2, 1), (5, 3, 2), (10, 7, 3)])
def test_main_and_side_slots_per_setting(per_day, main, side):
    assert day_slots(b1(per_day, day=20)) == DayState(main_slots=main, side_slots=side)


@pytest.mark.parametrize("day, main, side", [(6, 1, 0), (7, 0, 1), (10, 0, 1), (13, 1, 0), (14, 0, 1)])
def test_one_a_day_side_days_are_days_3_and_6_of_the_setting_week(day, main, side):
    # 1 a day since day 5: week days 3 and 6 fall on days 7, 10, 14, 17, ...
    s = day_slots(b1(1, setting_since=5, day=day))
    assert (s.main_slots, s.side_slots) == (main, side)


def test_a_fast_start_runs_at_three_and_its_end_restarts_the_week():
    nb = b1(1, fast_start_until=7, day=7)
    assert effective_questions(nb) == 3
    assert day_slots(nb) == DayState(main_slots=2, side_slots=1)
    after = replace(nb, day=8, setting_since=8)
    assert effective_questions(after) == 1
    assert day_slots(after) == DayState(main_slots=1)
    assert day_slots(replace(after, day=10)) == DayState(side_slots=1)  # week day 3 from day 8


def test_first_theme_period_is_all_main_without_overflow():
    nb = b1(5, day=5, first_theme_ends_on=7)
    for theme_id in LOWER[:3]:
        nb = due(nb, theme_id, 2)
    assert day_slots(nb) == DayState(main_slots=5)
    assert day_slots(replace(nb, questions_per_day=1, day=3)) == DayState(main_slots=1)  # not a side day


@pytest.mark.parametrize(
    "dues, overflow",
    [
        ((20, 19), 0),  # due today is not overdue: 1 overdue
        ((19, 18), 1),  # 2 overdue
        ((19, 18, 17), 2),  # 3 overdue
        ((19, 18, 17, 16, 15), 2),  # never more than 2
    ],
)
def test_review_overflow_counts_reviews_due_before_today(dues, overflow):
    nb = b1(3, day=20)
    for theme_id, review_due in zip(LOWER, dues):
        nb = due(nb, theme_id, review_due)
    assert day_slots(nb) == DayState(main_slots=2, side_slots=1, overflow_slots=overflow)


def test_overflow_never_exceeds_the_main_slots():
    nb = b1(1, day=9)  # week day 2: one main slot
    for theme_id in LOWER[:3]:
        nb = due(nb, theme_id, 5)
    assert day_slots(nb) == DayState(main_slots=1, overflow_slots=1)
    assert day_slots(replace(nb, day=10)) == DayState(side_slots=1)  # week day 3: no main slot


def test_a_returning_learner_gets_exactly_one_overflow_slot():
    nb = b1(3, day=60, catching_up=True)
    for theme_id in LOWER[:4]:
        nb = due(nb, theme_id, 30)
    assert day_slots(nb).overflow_slots == 1  # §17: in place of the overflow rule
    assert day_slots(replace(nb, catching_up=False)).overflow_slots == 2
    assert day_slots(due(b1(3, day=60, catching_up=True), "a1-be", 59)).overflow_slots == 1
    assert day_slots(b1(3, day=60, catching_up=True)).overflow_slots == 0


def test_overflow_and_catch_up_slots_come_from_the_rules():
    rules = replace(RULES, overflow_slots_at_one=0, overflow_slots_at_two=1, catch_up_slots=2)
    nb = b1(5, day=60)  # 3 main slots
    nb = due(nb, "a1-be", 30)
    nb = due(nb, "a1-articles", 30)
    assert day_slots(nb, rules).overflow_slots == 0  # 2 overdue
    nb = due(nb, "a1-plural", 30)
    assert day_slots(nb, rules).overflow_slots == 1  # 3 overdue
    assert day_slots(replace(nb, catching_up=True), rules).overflow_slots == 2


def test_overdue_reviews_most_overdue_first_then_id():
    nb = b1(3, day=20)
    nb = due(nb, "a1-plural", 18)
    nb = due(nb, "a1-be", 15)
    nb = due(nb, "a1-articles", 18)
    nb = due(nb, "a2-comparatives", 20)  # due today
    nb = put(nb, "a2-some-any", state=ThemeState.PASSED_DROPPED, review_due=19)  # one-off review
    nb = put(nb, "a2-past-simple", state=ThemeState.PASSED_RETIRED)
    assert overdue_reviews(nb) == ["a1-be", "a1-articles", "a1-plural", "a2-some-any"]


def test_slot_counts_do_not_depend_on_what_can_be_served():
    # Review Focus "Nothing left to ask": the day keeps its slots; Task 20 turns an empty
    # side slot into a main slot and skips a slot with nothing to serve.
    a0 = replace(plain_notebook(Level.A0, full_map(), questions_per_day=5), day=20)
    assert day_slots(a0) == DayState(main_slots=3, side_slots=2)
    done = b1(3, day=20)
    for theme_id in tiny_map().themes:
        done = put(done, theme_id, state=ThemeState.PASSED_RETIRED)
    assert day_slots(done) == DayState(main_slots=2, side_slots=1)
    assert overdue_reviews(done) == []
