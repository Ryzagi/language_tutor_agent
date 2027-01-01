"""The adaptive placement test: a handful of questions that estimate a new learner's level (§10)."""

import math
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, replace
from statistics import NormalDist

from coach.engine.levels import Level
from coach.engine.notebook import Outcome, ThemeState
from coach.engine.rules import RULES, Rules
from coach.engine.themes import ThemeMap

GRID: tuple[float, ...] = tuple(round(-0.5 + 0.05 * k, 2) for k in range(141))  # abilities the belief spans
_HIGHEST = Level.C1  # the test never places above C1


@dataclass(frozen=True)
class PlacementItem:
    id: str
    theme_id: str
    level: Level


@dataclass(frozen=True)
class PlacementAnswer:
    item: PlacementItem
    outcome: Outcome
    chosen_tag: str | None = None  # specific tag of the wrong option he chose


@dataclass(frozen=True)
class Placement:
    weights: tuple[float, ...]  # belief over GRID, summing to 1
    answers: tuple[PlacementAnswer, ...] = ()


def start(declared: Level | None = None, rules: Rules = RULES) -> Placement:
    """The starting belief: a normal prior, centred on the middle of the level he declared if he declared one."""
    if declared is None:
        prior = NormalDist(rules.placement_prior_mean, rules.placement_prior_sd)
    else:
        prior = NormalDist(declared + 0.5, rules.placement_declared_sd)
    return Placement(_normalised(prior.pdf(a) for a in GRID))


def next_item(pl: Placement, pool: Sequence[PlacementItem], rules: Rules = RULES) -> PlacementItem | None:
    """The unused item on an unasked theme pitched closest to the current mean, or None when the test is over."""
    if len(pl.answers) >= rules.placement_questions:
        return None
    used_ids = {answer.item.id for answer in pl.answers}
    asked_themes = {answer.item.theme_id for answer in pl.answers}
    mean = _mean(pl)
    return min(
        (item for item in pool if item.id not in used_ids and item.theme_id not in asked_themes),
        key=lambda item: (abs(item.level + 0.5 - mean), item.id),
        default=None,
    )


def next_level(pl: Placement, levels: Collection[Level]) -> Level:
    """The one of ``levels`` a question is pitched closest to the current mean at; the lower of two equally far."""
    mean = _mean(pl)
    return min(levels, key=lambda level: (abs(level + 0.5 - mean), level))


def record(
    pl: Placement,
    item: PlacementItem,
    outcome: Outcome,
    chosen_tag: str | None = None,
    rules: Rules = RULES,
    *,
    options: int | None = None,
) -> Placement:
    """``pl`` updated by his answer to ``item``, a question of so many ``options``: by default as many as the test's own
    questions have. Of fewer a guess is right more often, so a right answer says less."""
    guess = 1 / (options or rules.placement_options)
    weights = _normalised(w * _likelihood(a, item, outcome, guess, rules) for w, a in zip(pl.weights, GRID))
    return replace(pl, weights=weights, answers=pl.answers + (PlacementAnswer(item, outcome, chosen_tag),))


def result(pl: Placement, rules: Rules = RULES) -> Level:
    """The level with the most belief, or the one below it when that one comes within the tie margin."""
    mass = [0.0] * (_HIGHEST + 1)
    for w, a in zip(pl.weights, GRID):
        mass[_level_of(a)] += w
    top = max(range(len(mass)), key=mass.__getitem__)  # the first maximum: the lowest level on an exact tie
    if top > Level.A0 and mass[top - 1] >= rules.placement_tie_margin * mass[top]:
        return Level(top - 1)
    return Level(top)


def estimate_rounded_down(pl: Placement) -> Level:
    """The starting level for an unfinished test: the mean rounded down, from A0 to C1."""
    return _level_of(_mean(pl))


def marks(pl: Placement, final: Level, tmap: ThemeMap) -> dict[str, ThemeState]:
    """The state of each answered theme below ``final``: checked once if right; a hole if wrong with a mistake tag the
    theme itself owns; else, "I don't know" among them, a suspect."""
    states: dict[str, ThemeState] = {}
    for answer in pl.answers:
        theme_id = answer.item.theme_id
        if tmap.get(theme_id).level >= final:
            continue
        if answer.outcome is Outcome.RIGHT:
            states[theme_id] = ThemeState.CHECKED_ONCE
        elif (
            answer.outcome is Outcome.WRONG
            and answer.chosen_tag is not None
            and tmap.owner(answer.chosen_tag) == theme_id
        ):
            states[theme_id] = ThemeState.HOLE
        else:
            states[theme_id] = ThemeState.SUSPECT
    return states


def _likelihood(ability: float, item: PlacementItem, outcome: Outcome, guess: float, rules: Rules) -> float:
    """The chance of ``outcome`` on ``item`` for a learner of ``ability``; ``guess``: the chance that a guess is right."""
    s = 1 / (1 + math.exp(-rules.placement_slope * (ability - (item.level + 0.5))))
    k = rules.placement_idk_rate  # share of the questions he cannot answer on which he taps "I don't know"
    if outcome is Outcome.RIGHT:
        return s + (1 - s) * (1 - k) * guess
    if outcome is Outcome.DONT_KNOW:
        return (1 - s) * k
    return (1 - s) * (1 - k) * (1 - guess)


def _normalised(weights: Iterable[float]) -> tuple[float, ...]:
    values = tuple(weights)
    total = sum(values)
    return tuple(w / total for w in values)


def _mean(pl: Placement) -> float:
    return sum(w * a for w, a in zip(pl.weights, GRID))


def _level_of(ability: float) -> Level:
    """The level an ability falls in: level L covers [L, L + 1), below 1.0 is A0 and from 5.0 up is C1."""
    return Level(min(max(math.floor(ability), Level.A0), _HIGHEST))
