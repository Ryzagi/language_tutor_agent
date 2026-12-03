"""Spot checks of themes taken as known, second checks of suspect themes, and the confirming check."""

from dataclasses import replace

from coach.engine.notebook import Outcome, ThemeProgress, ThemeState
from coach.engine.rules import RULES, Rules

_SPOT_CHECKED_STATES = frozenset({ThemeState.ASSUMED_KNOWN, ThemeState.CHECKED_ONCE, ThemeState.CHECKED})
_SIGN_UP_DAY = 1


def _marked_on(day: int | None) -> int:
    """The day a mark was made; a placement mark records no day and was made on the sign-up day."""
    return _SIGN_UP_DAY if day is None else day


def spot_check(p: ThemeProgress, outcome: Outcome, day: int, rules: Rules = RULES) -> ThemeProgress:
    """``p`` after a spot check on ``day``: a right answer moves a theme taken as known one step towards checked, a
    miss makes it suspect; an entry check settles whether a theme in the plan is already done."""
    right = outcome is Outcome.RIGHT
    if p.state is ThemeState.IN_PLAN and p.entry_check:
        if right:
            return replace(p, state=ThemeState.CHECKED_ONCE, checked_right_on=day, entry_check=False)
        return replace(p, entry_check=False)
    if p.state not in _SPOT_CHECKED_STATES:
        return p
    if not right:
        return replace(p, state=ThemeState.SUSPECT, suspect_on=day)
    if p.state is ThemeState.ASSUMED_KNOWN:
        return replace(p, state=ThemeState.CHECKED_ONCE, checked_right_on=day)
    if p.state is ThemeState.CHECKED_ONCE and confirm_ready(p, day, rules):
        return replace(p, state=ThemeState.CHECKED)
    return p


def second_check(p: ThemeProgress, outcome: Outcome, day: int) -> ThemeProgress:
    """``p`` after the second check of a suspect theme on ``day``: back to checked once if right, else a hole."""
    if p.state is not ThemeState.SUSPECT:
        return p
    if outcome is Outcome.RIGHT:
        return replace(p, state=ThemeState.CHECKED_ONCE, checked_right_on=day)
    return replace(p, state=ThemeState.HOLE)


def second_check_ready(p: ThemeProgress, day: int) -> bool:
    """A suspect theme gets its second check on a later day than the one it became suspect."""
    return p.state is ThemeState.SUSPECT and _marked_on(p.suspect_on) < day


def confirm_ready(p: ThemeProgress, day: int, rules: Rules = RULES) -> bool:
    """A theme checked once may be confirmed from ``confirm_check_after_days`` after its first right answer."""
    return p.state is ThemeState.CHECKED_ONCE and day - _marked_on(p.checked_right_on) >= rules.confirm_check_after_days
