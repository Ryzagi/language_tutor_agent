"""The two extras a wrong main or review answer earns, once a day."""

from dataclasses import replace

from coach.engine.notebook import AnswerKind, DayState, Outcome
from coach.engine.rules import RULES, Rules

_EARNS_EXTRAS = frozenset({AnswerKind.MAIN, AnswerKind.REVIEW})


def extras_due(today: DayState, kind: AnswerKind, outcome: Outcome) -> bool:
    """A missed main or review answer earns extras, unless a mistake has already earned them today."""
    return kind in _EARNS_EXTRAS and outcome is not Outcome.RIGHT and today.extras_theme is None


def open_extras(today: DayState, theme_id: str, exercise_kind: str | None, rules: Rules = RULES) -> DayState:
    """``today`` with ``extras_per_mistake`` extras on ``theme_id``, at most ``max_extras_per_day``, served in another
    exercise kind than ``exercise_kind``."""
    extras = min(rules.extras_per_mistake, rules.max_extras_per_day)
    return replace(today, extras_theme=theme_id, extras_left=extras, extras_avoid_kind=exercise_kind)


def defer_extras(today: DayState) -> DayState:
    """``today`` with its extras put off until later in the day."""
    return replace(today, extras_deferred=True)


def take_extra(today: DayState) -> DayState:
    """``today`` after one extra is answered; the theme stays set, so no later mistake opens more extras today."""
    return replace(today, extras_left=max(today.extras_left - 1, 0))
