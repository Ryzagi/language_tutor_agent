"""The stuck rule: an active theme whose counter stays below a quarter of its answers is paused."""

from dataclasses import replace

from coach.engine.notebook import ThemeProgress, ThemeState
from coach.engine.rules import RULES, Rules


def is_stuck(p: ThemeProgress, rules: Rules = RULES) -> bool:
    """An active theme with ``stuck_from_answer`` or more answers since it started or returned, and a counter below
    ``1 / stuck_divisor`` of them (compared in integers)."""
    return (
        p.state is ThemeState.ACTIVE
        and p.answers_since_start >= rules.stuck_from_answer
        and p.counter * rules.stuck_divisor < p.answers_since_start
    )


def pause_stuck(p: ThemeProgress, day: int) -> ThemeProgress:
    """``p`` paused on ``day``, keeping its counter and answers; it waits until another theme has passed."""
    return replace(p, state=ThemeState.PAUSED, paused_on=day, resume_ready=False)
