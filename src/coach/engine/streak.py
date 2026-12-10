"""The learner's streak: closing a day grows it, spends a freeze on it, or breaks it; a freeze can also be given."""

from dataclasses import replace

from coach.engine.notebook import Streak
from coach.engine.rules import RULES, Rules


def close_day(s: Streak, *, completed: bool, day: int, paused: bool, rules: Rules = RULES) -> tuple[Streak, bool, bool]:
    """``s`` after ``day`` closes, with whether a freeze was used and whether the streak broke.

    A completed day counts even while paused: the streak grows, and a freeze is earned (up to ``max_freezes``) on day 1
    and every ``freeze_every_days`` days of streak. A missed day leaves a paused streak as it is, otherwise spends a
    freeze if one is held, otherwise resets the streak to 0; ``longest`` is kept either way."""
    if completed:
        current = s.current + 1
        earns = day == 1 or current % rules.freeze_every_days == 0
        freezes = min(s.freezes + 1, rules.max_freezes) if earns else s.freezes
        return Streak(current=current, longest=max(s.longest, current), freezes=freezes), False, False
    if paused:
        return s, False, False
    if s.freezes > 0:
        return replace(s, freezes=s.freezes - 1), True, False
    return replace(s, current=0), False, s.current > 0


def give_freeze(s: Streak, *, rules: Rules = RULES) -> tuple[Streak, bool]:
    """``s`` given one freeze, with whether it was really added: a streak holding ``max_freezes`` already stays as it
    is. Nothing else of the streak changes."""
    if s.freezes >= rules.max_freezes:
        return s, False
    return replace(s, freezes=s.freezes + 1), True
