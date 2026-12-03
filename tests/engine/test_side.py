from dataclasses import replace

import pytest

from coach.engine.levels import Level
from coach.engine.notebook import FocusThread, SideKind, ThemeState, progress_of, with_progress
from coach.engine.side import drop_urgent, pick_side, remember_side
from tests.fixtures.maps import full_map, tiny_map
from tests.fixtures.notebooks import plain_notebook

TMAP = tiny_map()
LOWER = ["a1-be", "a1-articles", "a1-plural", "a2-past-simple", "a2-comparatives", "a2-some-any"]


def put(nb, theme_id, **changes):
    return with_progress(nb, replace(progress_of(nb, theme_id), **changes))


def quiet():
    """B1, day 40, 3 a day: b1-conditionals active, every lower theme checked. Nothing qualifies."""
    nb = replace(plain_notebook(Level.B1, TMAP), day=40, recent_side=(SideKind.SPOT_CHECK,))
    nb = put(nb, "b1-conditionals", state=ThemeState.ACTIVE, started_on=30)
    for theme_id in LOWER:
        nb = put(nb, theme_id, state=ThemeState.CHECKED, checked_right_on=39)
    return nb


def full_house():
    """Candidates for every step. The floor is met; the focus thread was served yesterday."""
    nb = quiet()
    nb = put(nb, "a1-be", state=ThemeState.SUSPECT, suspect_on=38)                  # 1
    nb = replace(nb, urgent_checks=("a2-comparatives",))                            # 3 (checked)
    nb = replace(nb, focus=FocusThread("tense", started_on=35, last_slot_on=39))    # 4, not due
    nb = put(nb, "a2-past-simple", state=ThemeState.ASSUMED_KNOWN)                  # 5 (queue's pp)
    nb = put(nb, "b1-used-to", state=ThemeState.PASSED_REPEATING, review_due=38)    # 6
    nb = put(nb, "a1-articles", state=ThemeState.ASSUMED_KNOWN)                     # 7, high risk
    nb = put(nb, "a2-some-any", state=ThemeState.CHECKED_ONCE, checked_right_on=8)  # 7, medium risk
    nb = put(nb, "a1-plural", state=ThemeState.CHECKED_ONCE, checked_right_on=5)    # 7, low risk
    return nb


def without(nb, *steps):
    """Take away the candidates full_house() planted for the given steps."""
    if 1 in steps:
        nb = put(nb, "a1-be", state=ThemeState.CHECKED_ONCE, checked_right_on=39)
    if 3 in steps:
        nb = replace(nb, urgent_checks=())
    if 5 in steps:
        nb = put(nb, "a2-past-simple", state=ThemeState.CHECKED_ONCE, checked_right_on=39)
    if 6 in steps:
        nb = put(nb, "b1-used-to", review_due=41)
    if 7 in steps:
        for theme_id in ["a1-articles", "a2-some-any", "a1-plural"]:
            nb = put(nb, theme_id, state=ThemeState.CHECKED_ONCE, checked_right_on=39)
    return nb


@pytest.mark.parametrize("removed, expected", [
    ((), (SideKind.SECOND_CHECK, "a1-be")),
    ((1,), (SideKind.URGENT_CHECK, "a2-comparatives")),
    ((1, 3), (SideKind.PREREQ_CHECK, "a2-past-simple")),
    ((1, 3, 5), (SideKind.REVIEW, "b1-used-to")),
    ((1, 3, 5, 6), (SideKind.SPOT_CHECK, "a1-articles")),
    ((1, 3, 5, 6, 7), None),
])
def test_each_step_decides_when_the_steps_above_it_are_empty(removed, expected):
    assert pick_side(without(full_house(), *removed), TMAP) == expected


def test_no_second_check_on_the_day_of_the_first():
    nb = put(full_house(), "a1-be", suspect_on=40)
    assert pick_side(nb, TMAP) == (SideKind.URGENT_CHECK, "a2-comparatives")
    assert pick_side(replace(nb, day=41), TMAP) == (SideKind.SECOND_CHECK, "a1-be")


def test_oldest_suspect_is_checked_first():
    nb = put(full_house(), "a2-comparatives", state=ThemeState.SUSPECT, suspect_on=30)
    assert pick_side(nb, TMAP) == (SideKind.SECOND_CHECK, "a2-comparatives")


def test_urgent_check_skips_themes_no_longer_checkable():
    # Review Focus: never a request for a theme that does not exist
    nb = replace(without(full_house(), 1),
                 urgent_checks=("gone-from-map", "a2-past-simple", "a2-comparatives"))
    nb = put(nb, "a2-past-simple", state=ThemeState.HOLE)
    assert pick_side(nb, TMAP) == (SideKind.URGENT_CHECK, "a2-comparatives")


def test_prerequisites_of_active_themes_first_then_lowest_level():
    nb = without(full_house(), 1, 3)
    nb = put(nb, "a2-some-any", state=ThemeState.HOLE)        # queue: pp, a2-some-any, passive, ...
    nb = put(nb, "a1-plural", state=ThemeState.ASSUMED_KNOWN)
    assert pick_side(nb, TMAP) == (SideKind.PREREQ_CHECK, "a1-plural")
    nb = put(nb, "b1-passive", state=ThemeState.ACTIVE, started_on=35)
    assert pick_side(nb, TMAP) == (SideKind.PREREQ_CHECK, "a2-past-simple")


def test_reviews_most_overdue_first_and_due_today_counts():
    nb = without(full_house(), 1, 3, 5)
    nb = put(nb, "b1-passive", state=ThemeState.PASSED_REPEATING, review_due=39)
    assert pick_side(nb, TMAP) == (SideKind.REVIEW, "b1-used-to")      # due 38 before due 39
    nb = put(put(nb, "b1-used-to", review_due=41), "b1-passive", review_due=40)
    assert pick_side(nb, TMAP) == (SideKind.REVIEW, "b1-passive")      # due today
    nb = put(nb, "b1-passive", state=ThemeState.PASSED_DROPPED)
    assert pick_side(nb, TMAP) == (SideKind.REVIEW, "b1-passive")      # dropped theme's one review


def test_a_due_focus_thread_follows_steps_1_to_3_and_goes_ahead_of_5_to_7():
    due = replace(without(full_house(), 1),
                  focus=FocusThread("tense", started_on=35, last_slot_on=38))
    assert pick_side(due, TMAP) == (SideKind.URGENT_CHECK, "a2-comparatives")  # urgent first
    due = without(due, 3)
    assert pick_side(due, TMAP) == (SideKind.FOCUS, "tense")                    # ahead of 5 and 6
    assert pick_side(without(due, 5, 6), TMAP) == (SideKind.FOCUS, "tense")     # ahead of 7
    fresh = replace(due, focus=FocusThread("tense", started_on=35))
    assert pick_side(fresh, TMAP) == (SideKind.FOCUS, "tense")
    over = replace(due, focus=FocusThread("tense", started_on=26))              # 14 days: over
    assert pick_side(over, TMAP) == (SideKind.PREREQ_CHECK, "a2-past-simple")
    assert pick_side(replace(full_house(), focus=due.focus), TMAP) == (SideKind.SECOND_CHECK, "a1-be")


def test_focus_spacing_is_a_week_at_one_a_day():
    nb = replace(without(full_house(), 1, 3, 5, 6), questions_per_day=1)
    six_days = replace(nb, focus=FocusThread("tense", started_on=30, last_slot_on=34))
    seven_days = replace(nb, focus=FocusThread("tense", started_on=30, last_slot_on=33))
    assert pick_side(six_days, TMAP) == (SideKind.SPOT_CHECK, "a1-articles")
    assert pick_side(seven_days, TMAP) == (SideKind.FOCUS, "tense")


def test_spot_floor_reserves_a_first_spot_check():
    nb = replace(without(full_house(), 1),
                 recent_side=(SideKind.REVIEW, SideKind.FOCUS, SideKind.CONFIRM_CHECK),
                 focus=FocusThread("tense", started_on=35, last_slot_on=38))   # focus is due
    # The urgent a2-comparatives is checked, so it is no first spot check. The floor takes the
    # next one: a2-past-simple, prerequisite of b1-present-perfect at the head of the queue.
    assert pick_side(nb, TMAP) == (SideKind.PREREQ_CHECK, "a2-past-simple")
    behind = replace(nb, urgent_checks=("a2-comparatives", "a1-articles"))
    assert pick_side(behind, TMAP) == (SideKind.URGENT_CHECK, "a1-articles")  # first assumed known
    nb = without(nb, 3, 5)
    assert pick_side(nb, TMAP) == (SideKind.SPOT_CHECK, "a1-articles")        # focus would win
    four = (SideKind.SPOT_CHECK, SideKind.REVIEW, SideKind.REVIEW, SideKind.REVIEW)
    assert pick_side(replace(nb, recent_side=four), TMAP) == (SideKind.SPOT_CHECK, "a1-articles")
    suspect = put(nb, "a1-be", state=ThemeState.SUSPECT, suspect_on=38)
    assert pick_side(suspect, TMAP) == (SideKind.SECOND_CHECK, "a1-be")       # never displaced


def test_spot_floor_is_off_after_a_recent_spot_check_or_with_nothing_assumed_known():
    nb = replace(without(full_house(), 1, 3, 5),
                 recent_side=(SideKind.PREREQ_CHECK, SideKind.REVIEW, SideKind.REVIEW),
                 focus=FocusThread("tense", started_on=35, last_slot_on=38))
    assert pick_side(nb, TMAP) == (SideKind.FOCUS, "tense")
    assert pick_side(replace(without(nb, 7), recent_side=()), TMAP) == (SideKind.FOCUS, "tense")


def test_spot_checks_high_risk_first_then_nearest_level_then_map_order():
    nb = replace(plain_notebook(Level.B1, TMAP), day=40, recent_side=(SideKind.SPOT_CHECK,))
    nb = put(nb, "b1-conditionals", state=ThemeState.ACTIVE, started_on=30)
    for theme_id in ["b1-present-perfect", "b1-passive", "b1-reported"]:
        nb = put(nb, theme_id, state=ThemeState.PASSED_RETIRED)   # no queued theme needs a lower one
    picked = []
    for _ in range(7):
        choice = pick_side(nb, TMAP)
        if choice is None:
            break
        picked.append(choice)
        nb = put(nb, choice[1], state=ThemeState.CHECKED, checked_right_on=40)
    assert picked == [(SideKind.SPOT_CHECK, theme_id) for theme_id in [
        "a1-articles", "a2-past-simple", "a2-comparatives", "a2-some-any", "a1-be", "a1-plural",
    ]]


def test_confirming_checks_are_ordered_with_the_other_spot_checks():
    nb = without(full_house(), 1, 3, 5, 6)
    picked = []
    for _ in range(4):
        choice = pick_side(nb, TMAP)
        if choice is None:
            break
        picked.append(choice)
        nb = put(nb, choice[1], state=ThemeState.CHECKED, checked_right_on=40)
    assert picked == [
        (SideKind.SPOT_CHECK, "a1-articles"),      # high risk
        (SideKind.CONFIRM_CHECK, "a2-some-any"),   # medium risk, though checked after a1-plural
        (SideKind.CONFIRM_CHECK, "a1-plural"),     # low risk
    ]


def test_a_high_risk_confirming_check_goes_before_a_low_risk_first_spot_check():
    nb = put(quiet(), "a1-articles", state=ThemeState.CHECKED_ONCE, checked_right_on=5)
    nb = put(nb, "a1-plural", state=ThemeState.ASSUMED_KNOWN)
    assert pick_side(nb, TMAP) == (SideKind.CONFIRM_CHECK, "a1-articles")
    floor = replace(nb, recent_side=(SideKind.REVIEW, SideKind.REVIEW, SideKind.CONFIRM_CHECK))
    assert pick_side(floor, TMAP) == (SideKind.SPOT_CHECK, "a1-plural")   # assumed known only


def test_nothing_to_serve():
    # Review Focus "Nothing left to ask": None, never a made-up theme
    assert pick_side(quiet(), TMAP) is None
    fmap = full_map()
    assert pick_side(replace(plain_notebook(Level.A0, fmap), day=40), fmap) is None
    done = replace(plain_notebook(Level.B1, TMAP), day=40)
    for theme_id in TMAP.themes:
        done = put(done, theme_id, state=ThemeState.PASSED_RETIRED)
    assert pick_side(done, TMAP) is None


def test_remember_side_keeps_the_last_three_kinds():
    nb = replace(full_house(), recent_side=(SideKind.REVIEW, SideKind.FOCUS, SideKind.SPOT_CHECK))
    assert remember_side(nb, SideKind.CONFIRM_CHECK).recent_side == (
        SideKind.FOCUS, SideKind.SPOT_CHECK, SideKind.CONFIRM_CHECK)
    assert remember_side(replace(nb, recent_side=()), SideKind.REVIEW).recent_side == (
        SideKind.REVIEW,)


def test_remembering_a_focus_slot_records_the_day():
    assert remember_side(full_house(), SideKind.FOCUS).focus.last_slot_on == 40


def test_urgent_checks_leave_only_through_drop_urgent():
    nb = replace(full_house(), urgent_checks=("a1-be", "a2-comparatives", "a1-be"))
    assert remember_side(nb, SideKind.URGENT_CHECK).urgent_checks == nb.urgent_checks
    assert drop_urgent(nb, "a1-be").urgent_checks == ("a2-comparatives",)
    assert drop_urgent(nb, "b2-wish").urgent_checks == nb.urgent_checks
