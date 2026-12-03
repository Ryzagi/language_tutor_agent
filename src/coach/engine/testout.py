"""The test-out: a short run of questions that passes a theme he already knows."""

from dataclasses import replace

from coach.engine.notebook import Origin, Outcome, TestOut, ThemeProgress, ThemeState
from coach.engine.rules import RULES, Rules

_TESTABLE_STATES = frozenset({ThemeState.ACTIVE, ThemeState.IN_PLAN})


def allowed(p: ThemeProgress) -> bool:
    """A theme of his level, active or in the plan, that has not had its one test-out yet and is not waiting for its
    entry check (the check is the shorter way to the same answer)."""
    return p.state in _TESTABLE_STATES and p.origin is Origin.LEVEL and not p.test_out_used and not p.entry_check


def offer_due(p: ThemeProgress, rules: Rules = RULES) -> bool:
    """The test-out is offered once, right after his first main answers on the theme have all been right."""
    return (
        allowed(p)
        and p.main_answers == rules.test_out_offer_after
        and p.opening_right == rules.test_out_offer_after
        and not p.opening_broken
    )


def step(t: TestOut, outcome: Outcome, rules: Rules = RULES) -> tuple[TestOut, bool | None]:
    """``t`` after one answer, with the verdict: True when the run is complete, False on the first miss, else None."""
    if outcome is not Outcome.RIGHT:
        return t, False
    t = replace(t, right=t.right + 1)
    return t, True if t.right == rules.test_out_length else None
