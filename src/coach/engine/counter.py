"""A theme's counter and the rule that says when the theme is passed."""

from dataclasses import replace

from coach.engine.notebook import Origin, ThemeProgress
from coach.engine.rules import RULES, Rules


def count_answer(
    p: ThemeProgress, right: bool, day: int, *, counts_as_day: bool, rules: Rules = RULES
) -> ThemeProgress:
    """``p`` after one answer: the counter moves one up or down within 0..pass_at; ``day`` joins the answer days
    when ``counts_as_day``, right or wrong."""
    counter = min(max(p.counter + (1 if right else -1), 0), rules.pass_at)
    answer_days = p.answer_days | {day} if counts_as_day else p.answer_days
    return replace(p, counter=counter, answer_days=answer_days)


def is_passed(p: ThemeProgress, rules: Rules = RULES) -> bool:
    """The counter is at the top, with answers on enough days; a reopened theme skips the day minimum."""
    return p.counter == rules.pass_at and (len(p.answer_days) >= rules.min_answer_days or p.origin is Origin.REOPENED)
