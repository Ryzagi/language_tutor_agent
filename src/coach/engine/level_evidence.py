"""Level evidence: the Down and Up counters, the offers they bring, the level buttons and the level-up check."""

from collections.abc import Mapping
from dataclasses import replace
from enum import StrEnum
from types import MappingProxyType
from typing import Literal

from coach.engine.levels import Level
from coach.engine.notebook import (
    Answer,
    AnswerKind,
    LevelCounters,
    LevelUpCheck,
    Notebook,
    Origin,
    Outcome,
    ThemeProgress,
    ThemeState,
)
from coach.engine.rules import RULES, Rules
from coach.engine.themes import ThemeMap


class Evidence(StrEnum):
    FIRST_ANSWER = "first_answer"  # first main answer on a newly started theme of his level
    SPOT_ONE_BELOW = "spot_one_below"  # first spot check of a theme one level below his
    SPOT_TWO_BELOW = "spot_two_below"
    SPOT_FAR_BELOW = "spot_far_below"  # three or more levels below


# (down, up) per (evidence, right); spec §13, the evidence table
WEIGHTS: Mapping[tuple[Evidence, bool], tuple[int, int]] = MappingProxyType(
    {
        (Evidence.FIRST_ANSWER, True): (-1, +1),
        (Evidence.FIRST_ANSWER, False): (+1, -3),
        (Evidence.SPOT_ONE_BELOW, True): (-1, +1),
        (Evidence.SPOT_ONE_BELOW, False): (+2, -4),
        (Evidence.SPOT_TWO_BELOW, True): (-1, 0),
        (Evidence.SPOT_TWO_BELOW, False): (+2, -4),
        (Evidence.SPOT_FAR_BELOW, True): (0, 0),
        (Evidence.SPOT_FAR_BELOW, False): (+2, -4),
    }
)


def evidence_for(nb: Notebook, tmap: ThemeMap, answer: Answer, before: ThemeProgress) -> Evidence | None:
    """The evidence ``answer`` gives about his level, judged on the theme's progress ``before`` it; None when it gives
    none. Only the first main answer on a newly started theme of his level and the first spot check of a lower theme
    count. The outcome is not looked at: the caller passes it to ``add_evidence``."""
    theme_level = tmap.get(answer.theme_id).level
    if answer.kind is AnswerKind.MAIN:
        if theme_level == nb.level and before.origin is Origin.LEVEL and before.main_answers == 0:
            return Evidence.FIRST_ANSWER
        return None
    if answer.kind is AnswerKind.SPOT_CHECK and before.state is ThemeState.ASSUMED_KNOWN:
        levels_below = nb.level - theme_level
        if levels_below == 1:
            return Evidence.SPOT_ONE_BELOW
        if levels_below == 2:
            return Evidence.SPOT_TWO_BELOW
        if levels_below >= 3:
            return Evidence.SPOT_FAR_BELOW
    return None


def add_evidence(c: LevelCounters, ev: Evidence, right: bool) -> LevelCounters:
    """``c`` with the weights of ``ev`` added to Down and Up, neither going below 0."""
    down, up = WEIGHTS[(ev, right)]
    return replace(c, down=max(0, c.down + down), up=max(0, c.up + up))


def offer_due(nb: Notebook, rules: Rules = RULES) -> Literal["down", "up"] | None:
    """The offer the counters bring today: "down" for a move down, "up" for a level-up check, else None. None before
    ``first_offer_day``; a move down comes first, then the check. Each needs its counter at the line for his
    questions-per-day setting, its quiet period over, a level to move to and no offer of its kind open."""
    if nb.day < rules.first_offer_day:
        return None
    c = nb.counters
    if (
        c.down >= rules.down_threshold[nb.questions_per_day]
        and nb.day >= c.down_quiet_until
        and nb.level > Level.A0
        and not nb.move_down_offered
    ):
        return "down"
    if (
        c.up >= rules.up_threshold[nb.questions_per_day]
        and nb.day >= c.up_quiet_until
        and nb.level < Level.C1
        and nb.level_up_check is None
    ):
        return "up"
    return None


def declined(c: LevelCounters, which: Literal["down", "up"], day: int, rules: Rules = RULES) -> LevelCounters:
    """``c`` after he said "Stay" (``which`` is "down") or declined or failed the level-up check (``which`` is "up")
    on ``day``: that counter returns to 0 and brings no offer for ``quiet_days``."""
    if which == "down":
        return replace(c, down=0, down_quiet_until=day + rules.quiet_days)
    return replace(c, up=0, up_quiet_until=day + rules.quiet_days)


def cleared(c: LevelCounters) -> LevelCounters:
    """``c`` after a level move: both counters return to 0."""
    return replace(c, down=0, up=0)


def has_level_above(nb: Notebook, tmap: ThemeMap) -> bool:
    """The map goes on above his level: nothing moves him past the last level it has themes of."""
    highest = tmap.highest()
    return highest is not None and nb.level < highest


def too_hard_allowed(nb: Notebook, tmap: ThemeMap) -> bool:
    """The "Too hard" button shows on any day, quiet period or not; not at A0, not when every theme of the level below
    is done (``can_move_down``) and not while a move-down offer stands, so its tap always brings the offer."""
    # level_change imports cleared from this module, so a top-level import is circular
    from coach.engine.level_change import can_move_down

    return can_move_down(nb, tmap) and not nb.move_down_offered


def too_easy_allowed(nb: Notebook, tmap: ThemeMap, rules: Rules = RULES) -> bool:
    """The "Too easy" button shows below C1 and below the last level of the map (``has_level_above``), at most once in
    ``too_easy_every_days``, and not while a level-up check is offered or under way, so its tap always brings the
    check."""
    last = nb.counters.too_easy_on
    return (
        nb.level < Level.C1
        and has_level_above(nb, tmap)
        and (last is None or nb.day - last >= rules.too_easy_every_days)
        and nb.level_up_check is None
    )


def check_step(chk: LevelUpCheck, outcome: Outcome, rules: Rules = RULES) -> tuple[LevelUpCheck, bool | None]:
    """``chk`` after one answer, with the verdict: True once ``level_up_check_pass`` are right, False once that can no
    longer happen within ``level_up_check_length`` questions, else None."""
    chk = replace(chk, asked=chk.asked + 1, right=chk.right + (1 if outcome is Outcome.RIGHT else 0))
    if chk.right == rules.level_up_check_pass:
        return chk, True
    if chk.right + (rules.level_up_check_length - chk.asked) < rules.level_up_check_pass:
        return chk, False
    return chk, None
