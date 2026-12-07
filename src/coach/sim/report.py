"""The design's section 22 targets: the simulated populations they are measured on, the figures the spec sets, and a
table of each measured figure beside its target. Run from the repository root:
``PYTHONPATH=src uv run python -m coach.sim.report``."""

import math
import random
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import cache, partial
from types import MappingProxyType
from typing import Literal

from coach.engine.levels import Level
from coach.engine.rules import QUESTIONS_PER_DAY
from coach.sim.learner import LearnerModel
from coach.sim.run import Run, Trace, simulate
from tests.fixtures.maps import full_map

ALLOWANCE = 0.05  # for sampling and for differences from the simulator the spec's figures came from
LEARNERS = 600  # simulated learners per population
HELD = (0.55, 0.60)  # shares right on a fresh theme at which a learner is held, for the stuck rule

CHANGE_OFFERED = 0.10
MOVE_DOWN_BY_DAY_60: Mapping[int, float] = MappingProxyType({1: 0.20, 3: 0.50, 5: 0.65, 10: 0.75})
OVERDUE_ABOVE_FIVE = 0.01
SECOND_CHECKS_LATE = 0.0
PREREQS_CHECKED = 0.92
STUCK_HELPED = 0.70
PASSED_BY_DAY_7 = 0.90

Bound = Literal["at least", "at most", "below"]


@dataclass(frozen=True)
class Figure:
    value: float  # the measured share
    out_of: int  # how many cases it is a share of


@dataclass(frozen=True)
class Target:
    name: str
    spec: float
    bound: Bound
    allowance: float
    by_construction: bool = False  # the engine's rules guarantee it, whatever the quality of its choices


TMAP = full_map(0)


def _ability_for(p: float, level: Level) -> float:
    """Ability at which a fresh theme of `level` is right with probability p after its
    rule card (-0.3), default model: 3.156 for 0.55 and 3.332 for 0.60 at B1."""
    m = LearnerModel(ability=0.0)
    guess = (1 - m.idk) / m.options  # 0.125
    s = (p - guess) / (1 - guess)
    return level + 0.5 - 0.3 + math.log(s / (1 - s)) / m.slope


@cache
def _traces(population: str | float, questions: int, days: int) -> tuple[Trace, ...]:
    rng = random.Random(0)
    runs = []
    for i in range(LEARNERS):
        if population == "placed":  # ability uniform over B1, placed B1
            model = LearnerModel(ability=rng.uniform(3.0, 4.0))
        elif population == "too_high":  # ability uniform over A2, placed B1
            model = LearnerModel(ability=rng.uniform(2.0, 3.0))
        else:  # a share from HELD: right that often on a fresh B1 theme
            assert isinstance(population, float)
            model = LearnerModel(ability=_ability_for(population, Level.B1), learn=0.0, forget=0.0)
        runs.append(Run(days, questions, Level.B1, model, i))
    return tuple(simulate(run, TMAP) for run in runs)


def _share(count: int, out_of: int) -> Figure:
    """``count`` as a share of ``out_of``, or 0.0 of 0 when there was nothing to count."""
    return Figure(count / out_of if out_of else 0.0, out_of)


# The measures: each a share over the traces it is given, whatever population they come from.


def share_offered_a_change(traces: Sequence[Trace]) -> Figure:
    """Learners offered a move down or a level-up check."""
    offered = sum(t.move_down_offer_day is not None or t.level_up_offer_day is not None for t in traces)
    return _share(offered, len(traces))


def share_offered_the_move_down(traces: Sequence[Trace]) -> Figure:
    """Learners offered the move down."""
    return _share(sum(t.move_down_offer_day is not None for t in traces), len(traces))


def share_overdue_above_five(traces: Sequence[Trace]) -> Figure:
    """Learner-days that opened with more than 5 overdue reviews."""
    days = [n for t in traces for n in t.overdue_by_day]
    return _share(sum(n > 5 for n in days), len(days))


def share_second_checks_late(traces: Sequence[Trace]) -> Figure:
    """Second checks served that waited past a side slot."""
    delays = [d for t in traces for d in t.second_check_delays]
    return _share(sum(d > 0 for d in delays), len(delays))


def share_prereqs_checked(traces: Sequence[Trace]) -> Figure:
    """Prerequisites taken as known at sign-up that were checked before their theme's first exercise, over every
    learner's started themes together."""
    checked = sum(t.prereqs_checked_before_start[0] for t in traces)
    return _share(checked, sum(t.prereqs_checked_before_start[1] for t in traces))


def share_stuck_helped(traces: Sequence[Trace], theme_id: str) -> Figure:
    """Learners whom the stuck rule helped on ``theme_id``."""
    return _share(sum(theme_id in t.stuck_help_day for t in traces), len(traces))


def share_passed_by_day_7(traces: Sequence[Trace]) -> Figure:
    """Learners who passed a theme by day 7."""
    return _share(sum(t.first_pass_day is not None and t.first_pass_day <= 7 for t in traces), len(traces))


# The targets' figures: each measure on the population and the days its target names.


def offered_a_change(questions: int) -> Figure:
    """Correctly placed learners offered a move down or a level-up check within 90 days."""
    return share_offered_a_change(_traces("placed", questions, 90))


def moved_down_by_day_60(questions: int) -> Figure:
    """Learners placed a level too high offered the move down by day 60."""
    return share_offered_the_move_down(_traces("too_high", questions, 60))


def overdue_above_five(questions: int) -> Figure:
    """Learner-days of correctly placed learners over a year that opened with more than 5 overdue reviews."""
    return share_overdue_above_five(_traces("placed", questions, 365))


def second_checks_late(questions: int) -> Figure:
    """Second checks served to correctly placed learners within 90 days that waited past a side slot."""
    return share_second_checks_late(_traces("placed", questions, 90))


def prereqs_checked(questions: int) -> Figure:
    """Prerequisites taken as known at sign-up that were checked before their theme's first exercise, over the
    themes correctly placed learners started within 90 days."""
    return share_prereqs_checked(_traces("placed", questions, 90))


def stuck_helped(held: float, questions: int) -> Figure:
    """Learners held at ``held`` right on their first B1 theme whom the stuck rule helped within 21 days."""
    return share_stuck_helped(_traces(held, questions, 21), TMAP.at(Level.B1)[0].id)


def passed_by_day_7(questions: int) -> Figure:
    """Correctly placed learners who passed a theme by day 7."""
    return share_passed_by_day_7(_traces("placed", questions, 90))


def targets() -> list[tuple[Target, Callable[[], Figure]]]:
    """One target per test case of ``tests/sim/test_targets.py``, in that file's order, each with its measure
    unrun. The second-checks and prerequisites rows hold by construction: ``pick_side`` serves ready second checks
    first, and a main slot never starts a theme with a prerequisite still unchecked."""
    rows: list[tuple[Target, Callable[[], Figure]]] = []
    for q in QUESTIONS_PER_DAY:
        name = f"Correctly placed: offered a change within 90 days, {q}/day"
        rows.append((Target(name, CHANGE_OFFERED, "at most", ALLOWANCE), partial(offered_a_change, q)))
    for q in QUESTIONS_PER_DAY:
        name = f"Placed a level too high: offered the move down by day 60, {q}/day"
        rows.append((Target(name, MOVE_DOWN_BY_DAY_60[q], "at least", ALLOWANCE), partial(moved_down_by_day_60, q)))
    for q in QUESTIONS_PER_DAY:
        name = f"Learner-days with more than 5 overdue reviews, {q}/day"
        rows.append((Target(name, OVERDUE_ABOVE_FIVE, "below", 0.0), partial(overdue_above_five, q)))
    for q in QUESTIONS_PER_DAY:
        name = f"Second checks that waited past the next side slot, {q}/day"
        target = Target(name, SECOND_CHECKS_LATE, "at most", 0.0, by_construction=True)
        rows.append((target, partial(second_checks_late, q)))
    for q in QUESTIONS_PER_DAY:
        name = f"Prerequisites checked before their theme's first exercise, {q}/day"
        target = Target(name, PREREQS_CHECKED, "at least", ALLOWANCE, by_construction=True)
        rows.append((target, partial(prereqs_checked, q)))
    for q in QUESTIONS_PER_DAY:
        for held in HELD:
            name = f"Held at {held:.0%}: helped by the stuck rule within 21 days, {q}/day"
            rows.append((Target(name, STUCK_HELPED, "at least", ALLOWANCE), partial(stuck_helped, held, q)))
    for q in (3, 5, 10):
        name = f"A theme passed by day 7, {q}/day"
        rows.append((Target(name, PASSED_BY_DAY_7, "at least", ALLOWANCE), partial(passed_by_day_7, q)))
    return rows


def _meets(value: float, limit: float, bound: Bound) -> bool:
    """Whether ``value`` is on the right side of ``limit`` for ``bound``."""
    if bound == "at least":
        return value >= limit
    if bound == "at most":
        return value <= limit
    return value < limit


def verdict(target: Target, figure: Figure) -> str:
    """``"met"`` when ``figure`` meets the spec's figure, ``"within allowance"`` when it meets it moved by the
    allowance the lenient way, else ``"missed"``. A target that holds by construction is ``"holds by construction"``
    when its figure meets the spec's, else ``"missed"``. A figure of nothing measured is missed."""
    if figure.out_of == 0:
        return "missed"
    if _meets(figure.value, target.spec, target.bound):
        return "holds by construction" if target.by_construction else "met"
    if target.by_construction:
        return "missed"
    moved = target.spec - target.allowance if target.bound == "at least" else target.spec + target.allowance
    if _meets(figure.value, round(moved, 4), target.bound):
        return "within allowance"
    return "missed"


def table(results: Iterable[tuple[Target, Figure]]) -> str:
    """A Markdown table of each target's spec beside its measured figure and verdict."""
    lines = ["| Target | Spec | Measured | Verdict |", "|---|---|---|---|"]
    for target, figure in results:
        measured = f"{figure.value:.2%}" if figure.out_of else "nothing measured"
        lines.append(f"| {target.name} | {target.bound} {target.spec:.0%} | {measured} | {verdict(target, figure)} |")
    return "\n".join(lines)


def main() -> None:
    print(table((target, measure()) for target, measure in targets()))


if __name__ == "__main__":
    main()
