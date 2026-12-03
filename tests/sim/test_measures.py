"""The section 22 measures, each on a few hand-built traces whose answer is known by hand. Each case would come out
differently if the measure swapped its numerator and denominator or moved its boundary by one."""

from dataclasses import replace

from coach.sim.report import (
    Figure,
    share_offered_a_change,
    share_offered_the_move_down,
    share_overdue_above_five,
    share_passed_by_day_7,
    share_prereqs_checked,
    share_second_checks_late,
    share_stuck_helped,
)
from coach.sim.run import Trace

EMPTY = Trace(None, [], None, None, [], [], (0, 0), {})


def trace(**fields) -> Trace:
    return replace(EMPTY, **fields)


def test_offered_a_change_counts_learners_offered_either_move():
    traces = [
        trace(move_down_offer_day=30),
        trace(level_up_offer_day=12),
        trace(move_down_offer_day=9, level_up_offer_day=50),  # both: one learner
        trace(),
    ]
    assert share_offered_a_change(traces) == Figure(0.75, 4)


def test_offered_the_move_down_counts_only_the_move_down():
    traces = [trace(move_down_offer_day=60), trace(level_up_offer_day=20), trace(), trace(move_down_offer_day=3)]
    assert share_offered_the_move_down(traces) == Figure(0.5, 4)


def test_overdue_above_five_counts_learner_days_with_six_or_more():
    traces = [trace(overdue_by_day=[5, 6, 0]), trace(overdue_by_day=[7, 5])]  # five learner-days, two above five
    assert share_overdue_above_five(traces) == Figure(0.4, 5)


def test_second_checks_late_counts_checks_that_waited_at_all():
    traces = [trace(second_check_delays=[0, 1]), trace(), trace(second_check_delays=[0, 0, 2])]
    assert share_second_checks_late(traces) == Figure(0.4, 5)
    assert share_second_checks_late([trace(), trace()]) == Figure(0.0, 0)  # nothing to measure


def test_prereqs_checked_pools_the_prerequisites_of_every_learner():
    traces = [
        trace(prereqs_checked_before_start=(3, 4)),
        trace(prereqs_checked_before_start=(1, 1)),
        trace(),  # started nothing with a prerequisite
    ]
    assert share_prereqs_checked(traces) == Figure(0.8, 5)  # 4 of 5, not the mean of 3/4 and 1/1


def test_stuck_helped_counts_learners_whose_theme_was_paused_as_stuck():
    traces = [
        trace(stuck_help_day={"b1-01": 9}),
        trace(stuck_help_day={"b1-02": 4}),  # another theme
        trace(),
        trace(stuck_help_day={"b1-01": 21, "b1-03": 2}),
    ]
    assert share_stuck_helped(traces, "b1-01") == Figure(0.5, 4)


def test_passed_by_day_7_counts_day_7_and_not_day_8():
    traces = [trace(first_pass_day=7), trace(first_pass_day=8), trace(), trace(first_pass_day=1)]
    assert share_passed_by_day_7(traces) == Figure(0.5, 4)
