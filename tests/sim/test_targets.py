import pytest

from coach.sim.report import (
    ALLOWANCE,
    CHANGE_OFFERED,
    HELD,
    MOVE_DOWN_BY_DAY_60,
    OVERDUE_ABOVE_FIVE,
    PASSED_BY_DAY_7,
    PREREQS_CHECKED,
    SECOND_CHECKS_LATE,
    STUCK_HELPED,
    moved_down_by_day_60,
    offered_a_change,
    overdue_above_five,
    passed_by_day_7,
    prereqs_checked,
    second_checks_late,
    stuck_helped,
)

pytestmark = pytest.mark.slow

# A bound is the spec's figure moved by ALLOWANCE (plan header), rounded to 4 places
# because 0.20 - 0.05 is 0.15000000000000002 in floats.
# The overdue-review (below 1%) and second-check (none late) targets take no allowance:
# 5 points on either would hide a miss. The plan header names these two exceptions.


@pytest.mark.parametrize("questions", [1, 3, 5, 10])
def test_correctly_placed_rarely_offered_a_change(questions):
    share = offered_a_change(questions).value
    assert share <= round(CHANGE_OFFERED + ALLOWANCE, 4), (
        f"{questions}/day: {share:.1%} offered a change within 90 days "
        f"(spec §22: at most {CHANGE_OFFERED:.0%}, allowance {ALLOWANCE:.0%})"
    )


@pytest.mark.parametrize("questions", [1, 3, 5, 10])
def test_placed_too_high_offered_the_move_down_by_day_60(questions):
    target = MOVE_DOWN_BY_DAY_60[questions]
    share = moved_down_by_day_60(questions).value
    assert share >= round(target - ALLOWANCE, 4), (
        f"{questions}/day: {share:.1%} offered the move down by day 60 "
        f"(spec §22: at least {target:.0%}, allowance {ALLOWANCE:.0%})"
    )


@pytest.mark.parametrize("questions", [1, 3, 5, 10])
def test_overdue_reviews_rarely_above_five(questions):
    share = overdue_above_five(questions).value
    assert share < OVERDUE_ABOVE_FIVE, (
        f"{questions}/day: {share:.2%} of learner-days had more than 5 overdue reviews "
        f"(spec §22: below {OVERDUE_ABOVE_FIVE:.0%}, no allowance)"
    )


@pytest.mark.parametrize("questions", [1, 3, 5, 10])
def test_second_checks_served_at_the_next_side_slot(questions):
    late = second_checks_late(questions)
    assert late.out_of > 0, f"{questions}/day: no second check was served"
    assert late.value <= SECOND_CHECKS_LATE, (
        f"{questions}/day: {late.value:.1%} of {late.out_of} second checks waited "
        f"(spec §22: at most {SECOND_CHECKS_LATE:.0%}, no allowance)"
    )


@pytest.mark.parametrize("questions", [1, 3, 5, 10])
def test_prerequisites_checked_before_their_theme_starts(questions):
    checked = prereqs_checked(questions)
    assert checked.value >= round(PREREQS_CHECKED - ALLOWANCE, 4), (
        f"{questions}/day: {checked.value:.1%} of {checked.out_of} prerequisites checked first "
        f"(spec §22: at least {PREREQS_CHECKED:.0%}, allowance {ALLOWANCE:.0%})"
    )


@pytest.mark.parametrize("held", HELD)  # varies fastest: targets() loops questions outside, held inside
@pytest.mark.parametrize("questions", [1, 3, 5, 10])
def test_stuck_rule_helps_learners_held_at_55_to_60_percent(questions, held):
    share = stuck_helped(held, questions).value
    assert share >= round(STUCK_HELPED - ALLOWANCE, 4), (
        f"{questions}/day, held at {held:.0%}: {share:.1%} helped within 21 days "
        f"(spec §22: at least {STUCK_HELPED:.0%}, allowance {ALLOWANCE:.0%})"
    )


@pytest.mark.parametrize("questions", [3, 5, 10])
def test_a_theme_passed_by_day_7(questions):
    share = passed_by_day_7(questions).value
    assert share >= round(PASSED_BY_DAY_7 - ALLOWANCE, 4), (
        f"{questions}/day: {share:.1%} passed a theme by day 7 "
        f"(spec §22: at least {PASSED_BY_DAY_7:.0%}, allowance {ALLOWANCE:.0%})"
    )
