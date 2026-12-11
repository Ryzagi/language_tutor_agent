"""The pilot's report, read from what a run stored: what became of the orders on each theme and of each kind of
exercise, and what failed their attempts, the tokens and the cost of every step, what one accepted exercise cost, and
what the second checker found; and, from the command, the writer's reasoning effort it ran with, so that two runs can be
compared from their reports alone. These numbers are the reason the pilot is run: they replace the design's assumed
ones.

Money is exact: the costs ``coach.ai_spend`` holds are summed as ``Decimal``s, never as floats. ``render_text`` is
the report as its owner reads it in a terminal, ``to_json`` the same report as JSON-native data."""

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal, localcontext
from types import MappingProxyType
from typing import Any

from coach.ai.api import Step, Usage
from coach.content.model import INTERESTS, Content, ExerciseKind, ThemeInfo
from coach.pipeline.free_checks import CODES
from coach.pipeline.run import AI_ERROR
from coach.pipeline.writer import REFUSED, UNFIT
from coach.store.content import load_content
from coach.store.db import Conn
from coach.store.pipeline import COST_STEP, OWN_STEPS, SOLVE_RECHECK

PER_ACCEPTED_STEP = Decimal("0.0001")  # the cost of one accepted exercise is rounded up to this
# under the cost: a cached input token is billed below the input price, and coach.ai.prices counts it at the full one
UPPER_ESTIMATE = "Cached input tokens are counted at the full input price, so the costs shown are an upper estimate."
NOTES_STEPS = frozenset({Step.DRAFT, Step.AUDIT})  # drafting, auditing and revising the themes' notes
_FREE = "free:"  # put before a free check's fault code, where the failures are counted
# the checks' names, in the order an attempt meets them
_PAID_CHECKS = ("sense", "solve", "pairwise", "explain", "safety")
_FAILURES = (
    *(_FREE + code for code in CODES),
    *_PAID_CHECKS,
    REFUSED,
    UNFIT,
    AI_ERROR,
)  # the order failures are listed in
_STEPS = tuple(step.value for step in Step)  # the order steps are listed in: that of a run
_KINDS = tuple(kind.value for kind in ExerciseKind)  # the order kinds are listed in
_OWN = frozenset(step.value for step in OWN_STEPS)
_NOTES = frozenset(step.value for step in NOTES_STEPS)
_CLOSED_EMPTY = ("flagged", "unfit")  # the statuses of an order closed without an exercise, counted as flagged

_ORDERS = (
    "select theme_id, kind, interest, status, count(*) as orders from coach.write_order where run = %s"
    " group by theme_id, kind, interest, status"
)
_ATTEMPTS = (
    "select o.theme_id, o.kind, o.interest, a.accepted, a.faults, a.verdicts from coach.write_attempt a"
    " join coach.write_order o on o.id = a.order_id where o.run = %s"
)
_SPEND = (
    "select step, model, sum(input_tokens) as input_tokens, sum(cached_tokens) as cached_tokens,"
    " sum(output_tokens) as output_tokens, sum(cost_usd) as cost_usd from coach.ai_spend where run = %s"
    " group by step, model"
)
_RECHECKS = (  # the latest re-check by each model of each exercise the run accepted
    "select distinct on (r.model, r.exercise_id) r.model, r.passed, r.at, r.id, e.key from coach.recheck r"
    " join coach.write_order o on o.exercise_id = r.exercise_id and o.status = 'done'"
    " join coach.exercise e on e.id = r.exercise_id"
    " where o.run = %s and r.kind = %s order by r.model, r.exercise_id, r.at desc, r.id desc"
)


@dataclass(frozen=True)
class ThemeLine:
    """What a run did on one theme."""

    theme_id: str
    level: str  # the level's label
    orders: int
    accepted: int  # orders done: their exercise joined the stock
    flagged: int  # orders closed without an exercise: flagged, or ended by the writer's "unfit"
    open: int  # orders not finished yet
    attempts: int  # at all the theme's orders
    # "free:<code>", "sense", "solve", "pairwise", "explain", "safety", "refused", "unfit", "error" -> failed attempts
    failures: Mapping[str, int]
    doubts: int  # the audit's doubts about the theme's notes
    notes: bool  # the theme has writer notes


@dataclass(frozen=True)
class KindLine:
    """What a run did on one kind of exercise, over all its themes: counted as a theme's line is."""

    kind: str  # the kind's value, such as "fill_gap"
    orders: int
    accepted: int
    flagged: int
    open: int
    attempts: int
    failures: Mapping[str, int]


@dataclass(frozen=True)
class InterestLine:
    """What a run did in one interest, a built-in one or an own topic's key, over all its themes and kinds: counted as
    a theme's line is."""

    interest: str
    orders: int
    accepted: int
    flagged: int
    open: int
    attempts: int
    failures: Mapping[str, int]


@dataclass(frozen=True)
class Report:
    run: str
    themes: tuple[ThemeLine, ...]  # in map order
    kinds: tuple[KindLine, ...]  # one for each kind the run has orders of, in the order of ``ExerciseKind``
    tokens: Mapping[str, Usage]  # by step
    cost: Mapping[str, Decimal]  # by step, USD
    total_cost: Decimal
    notes_cost: Decimal  # the DRAFT and AUDIT steps: drafting, auditing and revising the themes' notes
    second_cost: Decimal  # the second checker's calls: the spend of `second_model`
    second_tokens: Usage  # the tokens of those calls, all of them blind solves, inside tokens["solve"]
    writing_cost: Decimal  # the rest: writing and checking the orders
    cost_per_accepted: Decimal | None  # writing_cost for one accepted exercise; None when nothing was accepted
    second_model: str | None  # the second checker's model, when it ran
    second_checked: int
    second_disagreed: tuple[str, ...]  # the keys of the exercises the second model did not solve
    write_effort: str | None = None  # the writer's reasoning effort in the command that reports; None: not given
    # one for each interest the run has orders in, built-in ones in the order of INTERESTS, then own topics' keys in
    # alphabetical order; only when the report was asked for by interest
    interests: tuple[InterestLine, ...] = ()


async def build_report(
    conn: Conn, run: str, themes: Sequence[str] = (), write_effort: str | None = None, *, by_interest: bool = False
) -> Report:
    """The report of ``run``. ``write_effort`` is the writer's reasoning effort in the command that reports, which
    nothing stores: an earlier command of the same run may have had another. With ``by_interest``, it also has a line
    for every interest the run has orders in, counted as a kind's line is; without it, it has none.

    It has a line for every theme the run has orders on and for every theme of ``themes`` (the plan's: a theme the run
    skipped, or one a notes-only run drafted notes for, has no orders and is still listed), each once, in map order; a
    theme of ``themes`` the content does not hold is left out. It has a line for every kind of exercise the run has
    orders of, over all their themes, in the order of ``ExerciseKind``. A failed attempt counts under what failed it:
    each of its free checks' codes as ``free:<code>`` (``free:duplicate`` too, for a draft whose sentence another order
    of the run took meanwhile), or the paid check that failed it, or ``refused`` when the writer or that check refused,
    or ``unfit`` when the writer answered that the order's topic does not fit. An accepted attempt counts nowhere. An
    order closed as ``unfit`` counts as flagged.

    The tokens and the cost are summed by step over every call the run paid for: the notes' drafting and audit, the
    writing and the checks, and the second checker's calls; ``total_cost`` is their sum. It is told apart in three
    parts: ``notes_cost``, the spend of ``NOTES_STEPS``; ``second_cost``, the spend of the second checker's model, whose
    tokens are ``second_tokens``; and ``writing_cost``, the rest. The cost of one accepted exercise is ``writing_cost``
    shared among the run's accepted exercises, rounded up to ``PER_ACCEPTED_STEP``: the notes are paid for a theme,
    not for an exercise, and a second checker is only run in the pilot.

    The second checker is a model that re-checked the run's exercises and neither wrote nor checked the run (it has no
    spend in a step of ``OWN_STEPS``); when more than one did, the one whose re-checks are the latest. Its numbers count
    each exercise once, by its latest re-check by that model."""
    content = await load_content(conn)
    orders = await _rows(conn, _ORDERS, (run,))
    attempts = await _rows(conn, _ATTEMPTS, (run,))
    spend = await _rows(conn, _SPEND, (run,))
    rechecks = await _rows(conn, _RECHECKS, (run, SOLVE_RECHECK))
    lines = _theme_lines(content, orders, attempts, themes)
    kinds = _kind_lines(orders, attempts)
    spend.sort(key=lambda row: _rank(_STEPS, row["step"]))
    tokens: dict[str, Usage] = {}
    cost: dict[str, Decimal] = {}
    for row in spend:
        step = row["step"]
        tokens[step] = tokens.get(step, Usage()) + _used(row)
        cost[step] = cost.get(step, Decimal(0)) + row["cost_usd"]
    own = {row["model"] for row in spend if row["step"] in _OWN}
    model, checked, disagreed = _second([row for row in rechecks if row["model"] not in own])
    seconds = [row for row in spend if model is not None and row["model"] == model]
    total = _spent(spend)
    notes = _spent(row for row in spend if row["step"] in _NOTES)
    second = _spent(seconds)
    writing = total - notes - second
    accepted = sum(line.accepted for line in lines)
    return Report(
        run=run,
        themes=lines,
        kinds=kinds,
        tokens=MappingProxyType(tokens),
        cost=MappingProxyType(cost),
        total_cost=total,
        notes_cost=notes,
        second_cost=second,
        second_tokens=sum((_used(row) for row in seconds), Usage()),
        writing_cost=writing,
        cost_per_accepted=_share(writing, accepted) if accepted else None,
        second_model=model,
        second_checked=checked,
        second_disagreed=disagreed,
        write_effort=write_effort,
        interests=_interest_lines(orders, attempts) if by_interest else (),
    )


def render_text(report: Report, title: str = "Pilot run") -> str:
    """The report as its owner reads it in a terminal, in plain words, under ``title`` and the run's name: the
    writer's reasoning effort when the report has it, a line for every theme, then for every kind of exercise, the
    failed attempts by what failed them, the tokens and the cost of every step, the cost in its three parts and in all,
    with the line that says the costs shown are an upper estimate, and the cost of one accepted exercise, for writing
    and checking only."""
    failures: Counter[str] = Counter()
    for line in report.themes:
        failures.update(line.failures)
    out = [f"{title} {report.run}"]
    if report.write_effort is not None:
        out.append(f"Writer's reasoning effort in this command: {report.write_effort}")
    out.append("")
    if report.themes:
        out += _theme_table(report.themes)
    else:
        out.append("Themes: none, as the run has no orders and the plan named no theme")
    out.append("")
    if report.kinds:
        out += _kind_table(report.kinds)
    else:
        out.append("Kinds of exercise: none, as the run has no orders")
    out.append("")
    if report.interests:
        out += [*_interest_table(report.interests), ""]
    if failures:
        out.append("Failed attempts, by what failed them (an attempt with two free faults counts under both):")
        rows = [[cause, str(count)] for cause, count in _ordered(failures).items()]
        out += ["  " + row for row in _table(["", ""], rows, "<>")[1:]]
    else:
        out.append("Failed attempts: none")
    out.append("")
    steps = _step_rows(report)
    if steps:
        out += _step_table(steps)
    else:
        out.append("AI calls: none were paid for")
    accepted = sum(line.accepted for line in report.themes)
    per = report.cost_per_accepted
    out += [
        "",
        *_money_lines(report),
        UPPER_ESTIMATE,
        f"Accepted exercises: {accepted}",
        "Cost of one accepted exercise, for writing and checking only: "
        + ("none, as no exercise was accepted" if per is None else f"{per} USD, rounded up"),
        _second_line(report),
    ]
    return "\n".join(out) + "\n"


def to_json(report: Report) -> dict[str, Any]:
    """The report as JSON-native data: every amount of money a string, so that no digit is lost. ``steps`` is the
    text's table of tokens and cost by step, row for row; ``tokens`` and ``cost`` are those of each step as stored.
    ``interests`` is there only when the report has lines by interest, so that a report without them keeps its shape."""
    by_interest = [
        {
            "interest": line.interest,
            "orders": line.orders,
            "accepted": line.accepted,
            "flagged": line.flagged,
            "open": line.open,
            "attempts": line.attempts,
            "failures": dict(line.failures),
        }
        for line in report.interests
    ]
    return {
        "run": report.run,
        "write_effort": report.write_effort,
        "themes": [
            {
                "theme_id": line.theme_id,
                "level": line.level,
                "orders": line.orders,
                "accepted": line.accepted,
                "flagged": line.flagged,
                "open": line.open,
                "attempts": line.attempts,
                "failures": dict(line.failures),
                "doubts": line.doubts,
                "notes": line.notes,
            }
            for line in report.themes
        ],
        "kinds": [
            {
                "kind": line.kind,
                "orders": line.orders,
                "accepted": line.accepted,
                "flagged": line.flagged,
                "open": line.open,
                "attempts": line.attempts,
                "failures": dict(line.failures),
            }
            for line in report.kinds
        ],
        **({"interests": by_interest} if by_interest else {}),
        "steps": [{"step": name, **_usage_json(usage), "cost": _usd(cost)} for name, usage, cost in _step_rows(report)],
        "tokens": {step: _usage_json(usage) for step, usage in report.tokens.items()},
        "cost": {step: str(cost) for step, cost in report.cost.items()},
        "total_cost": str(report.total_cost),
        "notes_cost": str(report.notes_cost),
        "second_cost": str(report.second_cost),
        "second_tokens": _usage_json(report.second_tokens),
        "writing_cost": str(report.writing_cost),
        "cost_per_accepted": None if report.cost_per_accepted is None else str(report.cost_per_accepted),
        "second_model": report.second_model,
        "second_checked": report.second_checked,
        "second_disagreed": list(report.second_disagreed),
    }


def _usage_json(usage: Usage) -> dict[str, int]:
    return {
        "input_tokens": usage.input_tokens,
        "output_tokens": usage.output_tokens,
        "cached_tokens": usage.cached_tokens,
    }


def _theme_lines(
    content: Content, orders: Iterable[Mapping[str, Any]], attempts: Iterable[Mapping[str, Any]], named: Sequence[str]
) -> tuple[ThemeLine, ...]:
    """A line for each theme the run has orders on and each theme of ``named`` the content holds, in map order."""
    statuses: dict[str, Counter[str]] = {}
    for row in orders:
        statuses.setdefault(row["theme_id"], Counter())[row["status"]] += row["orders"]
    tried: Counter[str] = Counter()
    failed: dict[str, Counter[str]] = {}
    for row in attempts:
        tried[row["theme_id"]] += 1
        if not row["accepted"]:
            failed.setdefault(row["theme_id"], Counter()).update(_failed_on(row["faults"], row["verdicts"]))
    listed = set(statuses) | {theme_id for theme_id in named if theme_id in content.themes}
    infos = sorted((content.themes[theme_id] for theme_id in listed), key=_map_place)
    return tuple(
        _line(info, statuses.get(info.theme.id, Counter()), tried[info.theme.id], failed.get(info.theme.id, Counter()))
        for info in infos
    )


def _line(info: ThemeInfo, statuses: Counter[str], attempts: int, failed: Counter[str]) -> ThemeLine:
    return ThemeLine(
        theme_id=info.theme.id,
        level=info.theme.level.label,
        orders=sum(statuses.values()),
        accepted=statuses["done"],
        flagged=_flagged(statuses),
        open=statuses["open"],
        attempts=attempts,
        failures=_ordered(failed),
        doubts=len(info.doubts),
        notes=info.notes is not None,
    )


def _kind_lines(orders: Iterable[Mapping[str, Any]], attempts: Iterable[Mapping[str, Any]]) -> tuple[KindLine, ...]:
    """A line for each kind the run has orders of, in the order of ``ExerciseKind``."""
    statuses: dict[str, Counter[str]] = {}
    for row in orders:
        statuses.setdefault(row["kind"], Counter())[row["status"]] += row["orders"]
    tried: Counter[str] = Counter()
    failed: dict[str, Counter[str]] = {}
    for row in attempts:
        tried[row["kind"]] += 1
        if not row["accepted"]:
            failed.setdefault(row["kind"], Counter()).update(_failed_on(row["faults"], row["verdicts"]))
    return tuple(
        KindLine(
            kind=kind,
            orders=sum(statuses[kind].values()),
            accepted=statuses[kind]["done"],
            flagged=_flagged(statuses[kind]),
            open=statuses[kind]["open"],
            attempts=tried[kind],
            failures=_ordered(failed.get(kind, Counter())),
        )
        for kind in sorted(statuses, key=lambda kind: _rank(_KINDS, kind))
    )


def _interest_lines(
    orders: Iterable[Mapping[str, Any]], attempts: Iterable[Mapping[str, Any]]
) -> tuple[InterestLine, ...]:
    """A line for each interest the run has orders in: the built-in ones in the order of ``INTERESTS``, then the own
    topics' keys in alphabetical order."""
    statuses: dict[str, Counter[str]] = {}
    for row in orders:
        statuses.setdefault(row["interest"], Counter())[row["status"]] += row["orders"]
    tried: Counter[str] = Counter()
    failed: dict[str, Counter[str]] = {}
    for row in attempts:
        tried[row["interest"]] += 1
        if not row["accepted"]:
            failed.setdefault(row["interest"], Counter()).update(_failed_on(row["faults"], row["verdicts"]))
    return tuple(
        InterestLine(
            interest=interest,
            orders=sum(statuses[interest].values()),
            accepted=statuses[interest]["done"],
            flagged=_flagged(statuses[interest]),
            open=statuses[interest]["open"],
            attempts=tried[interest],
            failures=_ordered(failed.get(interest, Counter())),
        )
        for interest in sorted(statuses, key=lambda interest: _rank(INTERESTS, interest))
    )


def _flagged(statuses: Counter[str]) -> int:
    """The orders of ``statuses`` closed without an exercise: flagged, or ended by the writer's ``unfit``."""
    return sum(statuses[status] for status in _CLOSED_EMPTY)


def _map_place(info: ThemeInfo) -> tuple[int, int, str]:
    """Where the theme stands in the map: by level, then by its order in the level. ``load_content`` reads a retired
    theme with the order 0, so it comes first in its level; the id settles a place two themes share."""
    return info.theme.level, info.theme.order, info.theme.id


def _failed_on(faults: Sequence[str], verdicts: Sequence[Mapping[str, Any]]) -> list[str]:
    """What failed an attempt stored with ``faults`` and ``verdicts`` (``{check, passed, detail}``), as the failures
    are counted: ``refused`` for the writer's refusal, ``unfit`` for the writer's answer that the topic does not fit,
    ``error`` for an error from the AI that cut the attempt off (the night's), each free fault's code, or the paid check
    whose verdict failed it, ``refused`` when that check refused. An attempt with neither counts nowhere."""
    if list(faults) in ([REFUSED], [UNFIT], [AI_ERROR]):
        return list(faults)
    if faults:
        return [_FREE + code for code in faults]
    failed = [verdict for verdict in verdicts if not verdict["passed"]]
    if not failed:
        return []
    return [REFUSED if failed[-1]["detail"] == REFUSED else failed[-1]["check"]]


def _ordered(counts: Counter[str]) -> Mapping[str, int]:
    """``counts`` by cause, in the order an attempt meets the causes."""
    return MappingProxyType(dict(sorted(counts.items(), key=lambda item: _rank(_FAILURES, item[0]))))


def _rank(known: Sequence[str], name: str) -> tuple[int, str]:
    """Where ``name`` stands among ``known``; a name not known comes after them all, in alphabetical order."""
    return (known.index(name), "") if name in known else (len(known), name)


def _used(row: Mapping[str, Any]) -> Usage:
    """The tokens of a row of spend."""
    return Usage(
        input_tokens=row["input_tokens"], output_tokens=row["output_tokens"], cached_tokens=row["cached_tokens"]
    )


def _less(usage: Usage, part: Usage) -> Usage:
    """``usage`` without ``part``, a part of it."""
    return Usage(
        usage.input_tokens - part.input_tokens,
        usage.output_tokens - part.output_tokens,
        usage.cached_tokens - part.cached_tokens,
    )


def _spent(spend: Iterable[Mapping[str, Any]]) -> Decimal:
    """What the rows of ``spend`` cost together, to the millionth of a dollar the store holds."""
    return sum((row["cost_usd"] for row in spend), Decimal(0)).quantize(COST_STEP)


def _share(total: Decimal, accepted: int) -> Decimal:
    """``total`` shared among ``accepted`` exercises, rounded up to ``PER_ACCEPTED_STEP``: never an underestimate."""
    with localcontext() as context:
        context.rounding = ROUND_CEILING
        return (total / accepted).quantize(PER_ACCEPTED_STEP)


def _second(rechecks: Sequence[Mapping[str, Any]]) -> tuple[str | None, int, tuple[str, ...]]:
    """The second checker's model, the number of the run's exercises it checked, and the keys of those it did not
    solve, from ``rechecks``, the latest re-check by each model of each exercise, by model and then exercise id."""
    if not rechecks:
        return None, 0, ()
    model = max(rechecks, key=lambda row: (row["at"], row["id"]))["model"]
    its = [row for row in rechecks if row["model"] == model]
    return model, len(its), tuple(row["key"] for row in its if not row["passed"])


def _theme_table(lines: Sequence[ThemeLine]) -> list[str]:
    header = [
        *("theme", "level", "orders", "accepted", "flagged", "open", "attempts", "notes", "doubts"),
        "failures by check",
    ]
    rows = [
        [
            line.theme_id,
            line.level,
            *(str(n) for n in (line.orders, line.accepted, line.flagged, line.open, line.attempts)),
            "yes" if line.notes else "no",
            str(line.doubts),
            ", ".join(f"{cause} {count}" for cause, count in line.failures.items()),
        ]
        for line in lines
    ]
    return [
        "Themes, in map order:",
        *_table(header, rows, "<<>>>>><><"),
        "  orders: exercises ordered from the writer; accepted: orders whose exercise passed every check and joined",
        "  the stock; flagged: orders closed without an exercise; open: orders not finished yet; attempts: the",
        "  writer's attempts at the theme's orders; notes: whether the theme has writer notes; doubts: the audit's",
        "  doubts about those notes; failures by check: the failed attempts, by what failed them (free:<code> is a",
        "  free check's fault, refused a refusal by the writer or by a checker)",
    ]


def _kind_table(lines: Sequence[KindLine]) -> list[str]:
    header = ["kind", "orders", "accepted", "flagged", "open", "attempts", "failures by check"]
    rows = [
        [
            line.kind,
            *(str(n) for n in (line.orders, line.accepted, line.flagged, line.open, line.attempts)),
            ", ".join(f"{cause} {count}" for cause, count in line.failures.items()),
        ]
        for line in lines
    ]
    return [
        "Kinds of exercise, over all the themes:",
        *_table(header, rows, "<>>>>><"),
        "  the columns are those of the themes' table, counted over the orders of each kind",
    ]


def _interest_table(lines: Sequence[InterestLine]) -> list[str]:
    header = ["interest", "orders", "accepted", "flagged", "open", "attempts", "failures by check"]
    rows = [
        [
            line.interest,
            *(str(n) for n in (line.orders, line.accepted, line.flagged, line.open, line.attempts)),
            ", ".join(f"{cause} {count}" for cause, count in line.failures.items()),
        ]
        for line in lines
    ]
    return [
        "Interests, over all the themes (an own topic by its key):",
        *_table(header, rows, "<>>>>><"),
        "  the columns are those of the themes' table, counted over the orders of each interest",
    ]


def _step_rows(report: Report) -> list[tuple[str, Usage, Decimal]]:
    """The rows of the table of tokens and cost by step: each step's name, tokens and cost, then all steps together;
    none when nothing was paid for. With a second checker, its blind solves have a row of their own under the run's
    own, so the rows still add up to the last one."""
    if not report.tokens:
        return []
    rows: list[tuple[str, Usage, Decimal]] = []
    for step, usage in report.tokens.items():
        cost = report.cost[step]
        if step == Step.SOLVE.value and report.second_model is not None:
            second = report.second_tokens
            rows.append((step, _less(usage, second), cost - report.second_cost))
            rows.append((f"solve, second checker ({report.second_model})", second, report.second_cost))
        else:
            rows.append((step, usage, cost))
    rows.append(("all steps", sum(report.tokens.values(), Usage()), report.total_cost))
    return rows


def _step_table(rows: Sequence[tuple[str, Usage, Decimal]]) -> list[str]:
    """The table of ``rows``, those of ``_step_rows``."""
    cells = [
        [name, str(usage.input_tokens), str(usage.cached_tokens), str(usage.output_tokens), _usd(cost)]
        for name, usage, cost in rows
    ]
    header = ["step", "input tokens", "of them cached", "output tokens", "cost in USD"]
    return ["Tokens and cost, by step:", *_table(header, cells, "<>>>>")]


def _usd(cost: Decimal) -> str:
    """``cost`` as a table shows it, to the millionth of a dollar."""
    return f"{cost:.6f}"


def _money_lines(report: Report) -> list[str]:
    """The run's cost in its three parts and in all, each with what it pays for."""
    if report.second_model is None:
        second = "second checker: no verdict stored, so any spend of one is in writing and checking"
    else:
        second = f"second checker ({report.second_model}): its blind solves of the accepted exercises"
    parts = [
        ("notes: drafting, auditing and revising the themes' notes", report.notes_cost),
        ("writing and checking: the writer's attempts at the orders and their checks", report.writing_cost),
        (second, report.second_cost),
        ("total: every call of the run", report.total_cost),
    ]
    table = _table(["", ""], [[part, _usd(cost)] for part, cost in parts], "<>")[1:]
    return ["Cost in USD:", *("  " + line for line in table)]


def _second_line(report: Report) -> str:
    model, checked, missed = report.second_model, report.second_checked, report.second_disagreed
    if model is None:
        return "Second checker: no verdict stored on this run's exercises"
    said = f"Second checker: {model} checked {checked} accepted exercises and "
    if not missed:
        return said + "solved every one"
    return said + f"did not solve {len(missed)}: {', '.join(missed)}"


def _table(header: Sequence[str], rows: Sequence[Sequence[str]], aligns: str) -> list[str]:
    """``header`` over ``rows`` in columns two spaces apart, each aligned as ``aligns`` says ("<" left, ">" right);
    no line ends in a space."""
    widths = [max(len(cell) for cell in column) for column in zip(header, *rows, strict=True)]
    return [
        "  ".join(f"{cell:{align}{width}}" for cell, align, width in zip(row, aligns, widths, strict=True)).rstrip()
        for row in (header, *rows)
    ]


async def _rows(conn: Conn, query: str, params: Sequence[Any]) -> list[dict[str, Any]]:
    return await (await conn.execute(query, params)).fetchall()
