import pytest

from coach.engine.checks import confirm_ready, second_check, second_check_ready, spot_check
from coach.engine.notebook import Outcome, ThemeProgress, ThemeState

NOT_RIGHT = [Outcome.WRONG, Outcome.DONT_KNOW]


def theme(state: ThemeState, **fields) -> ThemeProgress:
    return ThemeProgress("a1-articles", state, **fields)


def test_a_right_first_spot_check_marks_checked_once():
    p = spot_check(theme(ThemeState.ASSUMED_KNOWN), Outcome.RIGHT, 12)
    assert (p.state, p.checked_right_on) == (ThemeState.CHECKED_ONCE, 12)


@pytest.mark.parametrize("outcome", NOT_RIGHT)
@pytest.mark.parametrize(
    "state", [ThemeState.ASSUMED_KNOWN, ThemeState.CHECKED_ONCE, ThemeState.CHECKED]
)
def test_a_failed_spot_check_marks_suspect(state, outcome):
    p = spot_check(theme(state, checked_right_on=5), outcome, 40)
    assert (p.state, p.suspect_on) == (ThemeState.SUSPECT, 40)


def test_the_confirming_check_needs_30_days():  # §9 "at least 30 days later"
    p = theme(ThemeState.CHECKED_ONCE, checked_right_on=10)
    early = spot_check(p, Outcome.RIGHT, 39)
    assert (early.state, early.checked_right_on) == (ThemeState.CHECKED_ONCE, 10)
    assert spot_check(p, Outcome.RIGHT, 40).state is ThemeState.CHECKED


def test_a_checked_theme_stays_checked_on_a_right_check():
    p = theme(ThemeState.CHECKED, checked_right_on=10)
    assert spot_check(p, Outcome.RIGHT, 90) == p


def test_a_right_entry_check_counts_the_theme_as_done():  # §13 "skipped if right"
    p = spot_check(theme(ThemeState.IN_PLAN, entry_check=True), Outcome.RIGHT, 20)
    assert (p.state, p.checked_right_on, p.entry_check) == (ThemeState.CHECKED_ONCE, 20, False)


@pytest.mark.parametrize("outcome", NOT_RIGHT)
def test_a_failed_entry_check_leaves_the_theme_in_the_plan(outcome):
    p = spot_check(theme(ThemeState.IN_PLAN, entry_check=True), outcome, 20)
    assert (p.state, p.entry_check, p.suspect_on) == (ThemeState.IN_PLAN, False, None)


@pytest.mark.parametrize(
    "state",
    [ThemeState.IN_PLAN, ThemeState.SUSPECT, ThemeState.HOLE, ThemeState.ACTIVE,
     ThemeState.PASSED_REPEATING],
)
def test_a_spot_check_on_any_other_state_changes_nothing(state):
    p = theme(state, counter=4, suspect_on=3)
    assert spot_check(p, Outcome.WRONG, 20) == p
    assert spot_check(p, Outcome.RIGHT, 20) == p


def test_a_right_second_check_returns_to_checked_once():
    p = second_check(theme(ThemeState.SUSPECT, suspect_on=10), Outcome.RIGHT, 11)
    assert (p.state, p.checked_right_on) == (ThemeState.CHECKED_ONCE, 11)


@pytest.mark.parametrize("outcome", NOT_RIGHT)
def test_a_failed_second_check_makes_a_hole(outcome):
    p = second_check(theme(ThemeState.SUSPECT, suspect_on=10), outcome, 11)
    assert p.state is ThemeState.HOLE


def test_a_second_check_is_never_on_the_day_of_the_first():  # §11 side-slot order, item 1
    p = spot_check(theme(ThemeState.ASSUMED_KNOWN), Outcome.WRONG, 10)
    assert (second_check_ready(p, 10), second_check_ready(p, 11)) == (False, True)
    assert not second_check_ready(theme(ThemeState.HOLE, suspect_on=10), 11)


def test_confirm_ready_from_30_days_after_the_first_right_answer():
    p = theme(ThemeState.CHECKED_ONCE, checked_right_on=10)
    assert (confirm_ready(p, 39), confirm_ready(p, 40)) == (False, True)
    assert not confirm_ready(theme(ThemeState.CHECKED, checked_right_on=10), 90)


def test_placement_marks_without_a_day_count_from_day_1():
    suspect, once = theme(ThemeState.SUSPECT), theme(ThemeState.CHECKED_ONCE)
    assert (second_check_ready(suspect, 1), second_check_ready(suspect, 2)) == (False, True)
    assert (confirm_ready(once, 30), confirm_ready(once, 31)) == (False, True)
