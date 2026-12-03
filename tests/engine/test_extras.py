from dataclasses import replace

import pytest

from coach.engine.extras import defer_extras, extras_due, open_extras, take_extra
from coach.engine.notebook import AnswerKind, DayState, Outcome
from coach.engine.rules import RULES


@pytest.mark.parametrize("kind", list(AnswerKind))
def test_only_a_wrong_main_or_review_answer_earns_extras(kind):
    # §9 table, column "Can trigger the 2 extras". EXTRA is False: a wrong extra earns no more.
    expected = kind in {AnswerKind.MAIN, AnswerKind.REVIEW}
    assert extras_due(DayState(), kind, Outcome.WRONG) is expected


def test_dont_know_earns_extras_and_a_right_answer_does_not():
    assert extras_due(DayState(), AnswerKind.MAIN, Outcome.DONT_KNOW) is True
    assert extras_due(DayState(), AnswerKind.MAIN, Outcome.RIGHT) is False
    assert extras_due(DayState(), AnswerKind.REVIEW, Outcome.RIGHT) is False


def test_open_extras_sets_two_extras_on_the_missed_theme():
    before = replace(DayState(), main_slots=3, answered=1)
    today = open_extras(before, "b1-passive", "fill_gap")
    assert (today.extras_theme, today.extras_left, today.extras_avoid_kind) == ("b1-passive", 2, "fill_gap")
    assert (today.extras_deferred, today.main_slots, today.answered) == (False, 3, 1)
    assert before.extras_left == 0


def test_a_mistake_never_opens_more_than_the_days_extras():
    rules = replace(RULES, extras_per_mistake=3)  # §11: at most 2 extras a day
    assert open_extras(DayState(), "b1-passive", None, rules).extras_left == 2
    assert open_extras(DayState(), "b1-passive", None, replace(rules, max_extras_per_day=3)).extras_left == 3


def test_only_the_first_mistake_of_the_day_earns_extras():
    today = open_extras(DayState(), "b1-passive", "fill_gap")
    assert extras_due(today, AnswerKind.MAIN, Outcome.WRONG) is False
    today = take_extra(take_extra(today))
    assert today.extras_left == 0
    assert extras_due(today, AnswerKind.REVIEW, Outcome.WRONG) is False  # at most 2 extras a day


def test_take_extra_counts_down_to_zero_and_keeps_the_theme():
    today = take_extra(open_extras(DayState(), "b1-passive", None))
    assert today.extras_left == 1
    today = take_extra(take_extra(today))
    assert (today.extras_left, today.extras_theme) == (0, "b1-passive")


def test_defer_extras_keeps_them_for_later_today():
    today = defer_extras(open_extras(DayState(), "b1-passive", "fill_gap"))
    assert (today.extras_deferred, today.extras_left) == (True, 2)
