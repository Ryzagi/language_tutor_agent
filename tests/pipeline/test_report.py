"""The pilot's report, read from what a run stored: its themes in map order with what became of their orders, what
failed each attempt, the tokens and cost of every step and of one accepted exercise; and the second checker, a second
model that blind-solves every exercise the run accepted."""

import json
import re
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from pydantic import BaseModel

from coach.ai.api import AiOutOfQuota, AiRefused, Step, Usage
from coach.ai.meter import Meter, Spend
from coach.ai.prices import cost_usd
from coach.content.model import Content, Doubt, ExerciseKind
from coach.content.topics import topic_key
from coach.engine.levels import Level
from coach.pipeline.candidate import CandidateDraft, to_exercise
from coach.pipeline.checks import Pick, Verdict, blind_solve
from coach.pipeline.pilot import BUDGET, FINISHED, QUOTA, second_check
from coach.pipeline.report import InterestLine, KindLine, Report, ThemeLine, build_report, render_text, to_json
from coach.pipeline.run import Attempt
from coach.pipeline.writer import REFUSED, UNFIT
from coach.store.content import get_exercise
from coach.store.db import Pool
from coach.store.notes import set_doubts, set_notes
from coach.store.pipeline import (
    OWN_STEPS,
    add_exercise,
    close_order,
    open_orders,
    record_attempt,
    record_recheck,
    record_spend,
)
from tests.pipeline.fake_ai import USAGE, AnsweringAi, Call
from tests.pipeline.samples import draft_for, info_with_notes, notes_for, order_for
from tests.shell.conftest import T0

RUN = "pilot-1"
THEME = "b1-present-perfect"  # B1: an order has four options
FIRST = "gpt-5.4"  # the run's own checker
SECOND = "gpt-5.4-mini"  # the second checker
RIGHT = "walks"  # the right option of every fill_gap draft of ``draft_for``
CHECKS = ("sense", "solve", "pairwise", "explain", "safety")
PASSED = tuple(Verdict(check, True, "", Usage()) for check in CHECKS)
# the keys of the pilot's JSON report, as they were before reports could be built by interest
PILOT_JSON = [
    "run",
    "write_effort",
    "themes",
    "kinds",
    "steps",
    "tokens",
    "cost",
    "total_cost",
    "notes_cost",
    "second_cost",
    "second_tokens",
    "writing_cost",
    "cost_per_accepted",
    "second_model",
    "second_checked",
    "second_disagreed",
]
DOUBT = Doubt("right-right", "ps-for-pp: right", "It may sound unnatural.")
LONG_DASHES = ("—", "–")
UPPER = "Cached input tokens are counted at the full input price, so the costs shown are an upper estimate."


def clock() -> datetime:
    return T0


def attempt(number: int, draft: CandidateDraft, how: str) -> Attempt:
    """Attempt ``number`` at an order, as the run stores it, written ``how``: "accepted"; "refused", the writer refused;
    "unfit", the writer answered that the topic does not fit; "free:<code>+<code>", the free checks found these faults;
    "lost", accepted but its sentence taken by another order meanwhile; "<check>", that paid check failed; "<check>
    refused", that paid check refused."""
    if how == "accepted":
        return Attempt(number, draft, (), PASSED, Usage(), True)
    if how == "refused":
        return Attempt(number, None, (REFUSED,), (), Usage(), False)
    if how == "unfit":
        return Attempt(number, draft.model_copy(update={"unfit": "No natural sentence."}), (UNFIT,), (), Usage(), False)
    if how.startswith("free:"):
        return Attempt(number, draft, tuple(how.removeprefix("free:").split("+")), (), Usage(), False)
    if how == "lost":
        return Attempt(number, draft, ("duplicate",), PASSED, Usage(), False)
    check, _, refused = how.partition(" ")
    failed = Verdict(check, False, REFUSED if refused else f"the {check} check failed", Usage())
    return Attempt(number, draft, (), (*PASSED[: CHECKS.index(check)], failed), Usage(), False)


@dataclass(frozen=True)
class Given:
    order_id: int
    key: str  # the key its exercise has, once accepted
    exercise_id: int | None  # None while it has none


async def given_order(
    pool: Pool,
    content: Content,
    theme_id: str,
    *attempts: str,
    flagged: bool = False,
    run: str = RUN,
    name: str = "She",
    kind: ExerciseKind = ExerciseKind.FILL_GAP,
    interest: str = "general",
) -> Given:
    """An order of ``run`` on ``theme_id`` for an exercise of ``kind`` in ``interest``, stored with ``attempts`` (see
    ``attempt``), its draft set in a sentence about ``name``: closed as done with its exercise in stock when the last
    attempt is accepted, as flagged when ``flagged``, as unfit, the way the night closes it, when the last attempt is
    "unfit", and left open otherwise."""
    info = info_with_notes(content, theme_id)
    order = order_for(info, kind, interest=interest)
    draft = draft_for(order, info)
    draft = draft.model_copy(
        update={field: getattr(draft, field).replace("She", name, 1) for field in ("sentence", "full_sentence")}
    )
    exercise_id = None
    async with pool.connection() as conn:
        [stored] = await open_orders(conn, run, [order], T0)
        for number, how in enumerate(attempts, 1):
            await record_attempt(conn, stored.id, attempt(number, draft, how), T0)
        key = f"ai-{run}-{stored.id}"
        if attempts[-1:] == ("accepted",):
            exercise_id = await add_exercise(
                conn, to_exercise(order, draft, info, key, stored.id), content.tmap.families
            )
            await close_order(conn, stored.id, exercise_id)
        elif flagged:
            await close_order(conn, stored.id, None)
        elif attempts[-1:] == ("unfit",):
            await conn.execute("update coach.write_order set status = 'unfit' where id = %s", (stored.id,))
    return Given(stored.id, key, exercise_id)


async def given_notes(pool: Pool, content: Content, theme_id: str, *doubts: Doubt) -> None:
    """Store the notes of ``notes_for`` for the theme, audited with ``doubts``."""
    async with pool.connection() as conn:
        await set_notes(conn, theme_id, notes_for(content, theme_id), {}, T0)
        await set_doubts(conn, theme_id, doubts, T0)


async def report_of(pool: Pool, run: str = RUN, themes: tuple[str, ...] = ()) -> Report:
    async with pool.connection() as conn:
        return await build_report(conn, run, themes)


async def test_the_report_counts_orders_attempts_and_failures_by_check(pool, content):
    await given_notes(pool, content, THEME, DOUBT)
    await given_order(pool, content, THEME, "free:dash", "solve", "accepted")
    await given_order(pool, content, THEME, "accepted", name="Anna")
    await given_order(pool, content, THEME, "solve", "pairwise", flagged=True)
    await given_order(pool, content, THEME, "explain", "accepted", run="pilot-0", name="Boris")  # another run's
    [line] = (await report_of(pool)).themes
    assert line == ThemeLine(
        THEME,
        "B1",
        orders=3,
        accepted=2,
        flagged=1,
        open=0,
        attempts=6,
        failures={"free:dash": 1, "solve": 2, "pairwise": 1},
        doubts=1,
        notes=True,
    )


async def test_refusals_lost_sentences_and_every_free_fault_are_counted(pool, content):
    await given_order(pool, content, THEME, "refused", "explain refused", "free:dash+length")  # still open
    await given_order(pool, content, THEME, "lost", flagged=True)
    await given_order(pool, content, THEME, "safety", "accepted")
    [line] = (await report_of(pool)).themes
    assert (line.orders, line.accepted, line.flagged, line.open, line.attempts) == (3, 1, 1, 1, 6)
    assert line.failures == {"free:dash": 1, "free:length": 1, "free:duplicate": 1, "safety": 1, "refused": 2}
    # in the order an attempt meets them: the free checks' codes in their own order, the paid checks, refusals
    assert list(line.failures) == ["free:dash", "free:length", "free:duplicate", "safety", "refused"]
    assert (line.notes, line.doubts) == (False, 0)


async def test_a_failed_sense_check_and_an_unfit_answer_are_counted_and_an_unfit_order_counts_as_flagged(pool, content):
    await given_order(pool, content, THEME, "sense", "accepted")
    await given_order(pool, content, THEME, "free:dash", "unfit", name="Anna")
    await given_order(pool, content, THEME, "sense refused", "solve", flagged=True, name="Boris")
    report = await report_of(pool)
    [line] = report.themes
    assert (line.orders, line.accepted, line.flagged, line.open, line.attempts) == (3, 1, 2, 0, 6)
    assert line.failures == {"free:dash": 1, "sense": 1, "solve": 1, "refused": 1, "unfit": 1}
    assert list(line.failures) == [
        "free:dash",
        "sense",
        "solve",
        "refused",
        "unfit",
    ]  # the sense check before the solve
    [kind] = report.kinds
    assert (kind.flagged, kind.failures) == (2, line.failures)


async def test_the_report_by_interest_has_a_line_for_each_interest_and_only_when_asked_for(pool, content):
    dota = topic_key("Dota 2")
    assert dota is not None
    await given_order(pool, content, THEME, "accepted", interest="lol")
    await given_order(pool, content, THEME, "sense", interest=dota, name="Anna")  # still open
    await given_order(pool, content, THEME, "unfit", interest=dota, name="Boris")
    await given_order(pool, content, THEME, "solve", "accepted", name="Clara")
    await given_order(pool, content, THEME, "accepted", interest=dota, run="pilot-0", name="Denis")  # another run's
    plain = await report_of(pool)
    async with pool.connection() as conn:
        by = await build_report(conn, RUN, by_interest=True)
    assert plain.interests == () and replace(by, interests=()) == plain
    assert by.interests == (  # the built-in interests in the order of INTERESTS, then the own topics' keys
        InterestLine("general", orders=1, accepted=1, flagged=0, open=0, attempts=2, failures={"solve": 1}),
        InterestLine("lol", orders=1, accepted=1, flagged=0, open=0, attempts=1, failures={}),
        InterestLine(dota, orders=2, accepted=0, flagged=1, open=1, attempts=2, failures={"sense": 1, "unfit": 1}),
    )
    text = render_text(by)
    assert "Interests, over all the themes (an own topic by its key):" in text
    assert any(line.startswith(dota) and line.endswith("sense 1, unfit 1") for line in text.splitlines())
    assert "Interests" not in render_text(plain)
    data = json.loads(json.dumps(to_json(by)))
    assert list(data) == [*PILOT_JSON[:4], "interests", *PILOT_JSON[4:]]
    assert data["interests"][2] == {
        "interest": dota,
        "orders": 2,
        "accepted": 0,
        "flagged": 1,
        "open": 1,
        "attempts": 2,
        "failures": {"sense": 1, "unfit": 1},
    }
    assert {name: value for name, value in data.items() if name != "interests"} == to_json(plain)


def test_the_pilot_s_json_keeps_its_shape():
    assert list(to_json(HAND)) == PILOT_JSON  # no "interests": the pilot's report is not built by interest


async def test_the_report_counts_orders_attempts_and_failures_by_kind(pool, content):
    reply, meaning = ExerciseKind.PICK_REPLY, ExerciseKind.PICK_MEANING
    await given_order(pool, content, THEME, "free:dash", "solve", "accepted")
    await given_order(pool, content, "a2-past-simple", "accepted", name="Anna")  # each kind over every theme
    await given_order(pool, content, THEME, "pairwise", "refused", kind=reply, flagged=True)
    await given_order(pool, content, THEME, "explain", kind=meaning)  # still open
    await given_order(pool, content, THEME, "accepted", kind=reply, run="pilot-0", name="Boris")  # another run's
    report = await report_of(pool)
    assert report.kinds == (  # the kinds the run has orders of, in the order of ExerciseKind
        KindLine(
            "fill_gap", orders=2, accepted=2, flagged=0, open=0, attempts=4, failures={"free:dash": 1, "solve": 1}
        ),
        KindLine(
            "pick_reply", orders=1, accepted=0, flagged=1, open=0, attempts=2, failures={"pairwise": 1, "refused": 1}
        ),
        KindLine("pick_meaning", orders=1, accepted=0, flagged=0, open=1, attempts=1, failures={"explain": 1}),
    )
    assert sum(line.orders for line in report.kinds) == sum(line.orders for line in report.themes) == 4
    assert (await report_of(pool, "no-such-run")).kinds == ()


async def test_cost_and_tokens_are_summed_by_step_and_per_accepted_exercise(pool, content):
    anna, *_ = [await given_order(pool, content, THEME, "accepted", name=name) for name in ("Anna", "Boris", "Clara")]
    assert anna.exercise_id is not None
    calls = [
        (Step.DRAFT, FIRST, Usage(2000, 500)),
        (Step.AUDIT, FIRST, Usage(1500, 200)),
        (Step.WRITE, FIRST, Usage(1000, 400, 800)),
        (Step.SOLVE, FIRST, Usage(1200, 40)),
        (Step.WRITE, FIRST, Usage(1100, 300, 800)),
        (Step.SOLVE, FIRST, Usage(1200, 40)),
        (Step.SOLVE, SECOND, Usage(1200, 40)),  # the second checker's
    ]
    async with pool.connection() as conn:
        for step, model, usage in calls:
            await record_spend(conn, RUN, Spend(step, model, usage, cost_usd(usage, model)), T0)
        await record_spend(conn, "pilot-0", Spend(Step.WRITE, FIRST, USAGE, cost_usd(USAGE, FIRST)), T0)
        await record_recheck(conn, anna.exercise_id, SECOND, "solve", True, "", T0)
    report = await report_of(pool)
    assert report.tokens == {
        "draft": Usage(2000, 500),
        "audit": Usage(1500, 200),
        "write": Usage(2100, 700, 1600),
        "solve": Usage(3600, 120),
    }
    assert report.cost == {
        "draft": Decimal("0.0125"),
        "audit": Decimal("0.00675"),
        "write": Decimal("0.01575"),
        "solve": Decimal("0.00828"),
    }
    assert list(report.tokens) == list(report.cost) == ["draft", "audit", "write", "solve"]  # in the order of a run
    assert report.total_cost == Decimal("0.04328")
    assert report.notes_cost == Decimal("0.01925")  # the draft and the audit
    assert report.second_cost == Decimal("0.00108")  # the second checker's solve, told from the run's by its model
    assert report.writing_cost == Decimal("0.02295")  # the writing, and the run's own checks
    assert report.notes_cost + report.second_cost + report.writing_cost == report.total_cost
    # the writing and checking alone shared among the three exercises, 0.00765, rounded up: never an underestimate
    assert report.cost_per_accepted == Decimal("0.0077")
    money = (*report.cost.values(), report.total_cost, report.notes_cost, report.second_cost, report.writing_cost)
    assert all(isinstance(cost, Decimal) for cost in money)
    assert report.second_tokens == Usage(1200, 40)
    data = json.loads(json.dumps(to_json(report)))  # the sums the database gives are JSON-native too
    assert data["tokens"]["write"] == {"input_tokens": 2100, "output_tokens": 700, "cached_tokens": 1600}
    assert (data["total_cost"], data["cost_per_accepted"]) == ("0.043280", "0.0077")
    assert (data["notes_cost"], data["second_cost"], data["writing_cost"]) == ("0.019250", "0.001080", "0.022950")
    assert data["second_tokens"] == {"input_tokens": 1200, "output_tokens": 40, "cached_tokens": 0}
    rows = step_rows(render_text(report))
    assert list(rows) == ["draft", "audit", "write", "solve", f"solve, second checker ({SECOND})", "all steps"]
    assert rows["solve"] == ["2400", "0", "80", "0.007200"]  # the run's own two blind solves
    assert rows[f"solve, second checker ({SECOND})"] == ["1200", "0", "40", "0.001080"]
    both = zip(rows["solve"], rows[f"solve, second checker ({SECOND})"], strict=True)
    assert [Decimal(own) + Decimal(second) for own, second in both] == [3600, 0, 120, Decimal("0.00828")]


async def test_nothing_accepted_gives_no_cost_per_exercise(pool, content):
    await given_order(pool, content, THEME, "solve", "solve", "solve", flagged=True)
    async with pool.connection() as conn:
        await record_spend(conn, RUN, Spend(Step.WRITE, FIRST, USAGE, cost_usd(USAGE, FIRST)), T0)
    report = await report_of(pool)
    assert report.total_cost == Decimal("0.001") and report.cost_per_accepted is None
    assert (report.notes_cost, report.second_cost, report.writing_cost) == (0, 0, Decimal("0.001"))  # no second checker
    assert report.second_tokens == Usage()
    assert "no exercise was accepted" in render_text(report)
    empty = await report_of(pool, "no-such-run")
    assert (empty.themes, empty.tokens, empty.cost, empty.total_cost) == ((), {}, {}, Decimal(0))
    assert (empty.notes_cost, empty.second_cost, empty.writing_cost) == (0, 0, 0)
    assert empty.cost_per_accepted is None and empty.second_model is None
    assert "no exercise was accepted" in render_text(empty)


async def test_themes_come_in_map_order_with_their_doubts(pool, content):
    chosen = ("b1-perfect-or-past", "a2-past-simple", THEME, "a1-present-simple")
    await given_notes(pool, content, THEME, DOUBT, replace(DOUBT, item="other"))
    await given_notes(pool, content, "a2-past-simple")
    for theme_id in chosen:
        await given_order(pool, content, theme_id)  # open, not written yet
    report = await report_of(pool)
    in_map_order = [theme.id for level in Level for theme in content.tmap.at(level) if theme.id in chosen]
    assert [line.theme_id for line in report.themes] == in_map_order
    assert in_map_order == ["a1-present-simple", "a2-past-simple", THEME, "b1-perfect-or-past"]
    assert [(line.level, line.notes, line.doubts, line.open) for line in report.themes] == [
        ("A1", False, 0, 1),
        ("A2", True, 0, 1),
        ("B1", True, 2, 1),
        ("B1", False, 0, 1),
    ]


async def test_a_theme_of_the_plan_without_orders_is_still_listed(pool, content):
    await given_notes(pool, content, "a0-to-be", DOUBT)  # drafted and audited by a notes-only run
    await given_order(pool, content, THEME, "accepted")
    plan = ("c2-subjunctive", THEME, "zz-no-such-theme", "a0-to-be", "c2-subjunctive")  # c2: skipped, no notes
    report = await report_of(pool, themes=plan)
    assert [(line.theme_id, line.orders, line.notes, line.doubts) for line in report.themes] == [
        ("a0-to-be", 0, True, 1),
        (THEME, 1, False, 0),
        ("c2-subjunctive", 0, False, 0),
    ]
    assert report.themes[0] == ThemeLine("a0-to-be", "A0", 0, 0, 0, 0, 0, {}, 1, True)


HAND = Report(  # a report made by hand
    run=RUN,
    themes=(
        ThemeLine("a0-to-be", "A0", 0, 0, 0, 0, 0, {}, 1, True),
        ThemeLine(THEME, "B1", 3, 2, 1, 0, 6, {"free:dash": 1, "solve": 2, "pairwise": 1}, 2, True),
        ThemeLine("b1-perfect-or-past", "B1", 12, 9, 2, 1, 15, {"free:length": 2, "explain": 1, "refused": 1}, 0, True),
        ThemeLine("c2-subjunctive", "C2", 0, 0, 0, 0, 0, {}, 0, False),
    ),
    kinds=(
        KindLine("fill_gap", 10, 7, 2, 1, 14, {"free:dash": 1, "free:length": 2, "solve": 2}),
        KindLine("pick_reply", 5, 4, 1, 0, 7, {"pairwise": 1, "explain": 1, "refused": 1}),
    ),
    tokens={"draft": Usage(2000, 500), "write": Usage(2100, 700, 1600), "solve": Usage(3600, 120)},
    cost={"draft": Decimal("0.012500"), "write": Decimal("0.015750"), "solve": Decimal("0.008280")},
    total_cost=Decimal("0.036530"),
    notes_cost=Decimal("0.012500"),
    second_cost=Decimal("0.001080"),
    second_tokens=Usage(1200, 40),
    writing_cost=Decimal("0.022950"),
    cost_per_accepted=Decimal("0.0021"),  # 0.022950 / 11, rounded up
    second_model=SECOND,
    second_checked=11,
    second_disagreed=("ai-pilot-1-7", "ai-pilot-1-12"),
)


def left(header: str, row: str, name: str) -> str:
    """The cell of ``row`` in the column the header names ``name``, a column aligned left."""
    start = header.index(name)
    assert start == 0 or row[start - 1] == " ", (name, row)
    return row[start:].split("  ")[0]


def right(header: str, row: str, name: str) -> str:
    """The cell of ``row`` in the column the header names ``name``, a column aligned right."""
    end = header.index(name) + len(name)
    assert end == len(row) or row[end] == " ", (name, row)
    return row[:end].split(" ")[-1]


STEP_COLUMNS = ("input tokens", "of them cached", "output tokens", "cost in USD")


def step_rows(text: str) -> dict[str, list[str]]:
    """The rows of the text's table of tokens and cost by step, in order: each row's name -> its cells under
    ``STEP_COLUMNS``."""
    lines = text.splitlines()
    start = next(number for number, line in enumerate(lines) if line.startswith("step "))
    header, rows = lines[start], lines[start + 1 :]
    return {
        left(header, row, "step"): [right(header, row, column) for column in STEP_COLUMNS]
        for row in rows[: rows.index("")]
    }


def test_the_text_has_a_line_for_every_theme_and_the_totals():
    text = render_text(HAND)
    lines = text.splitlines()
    assert RUN in lines[0]
    [header] = [line for line in lines if line.startswith("theme ")]
    for theme in HAND.themes:
        [row] = [line for line in lines if line.startswith(f"{theme.theme_id} ")]
        assert left(header, row, "theme") == theme.theme_id
        assert left(header, row, "level") == theme.level
        assert left(header, row, "notes") == ("yes" if theme.notes else "no")
        for name in ("orders", "accepted", "flagged", "open", "attempts", "doubts"):
            assert right(header, row, name) == str(getattr(theme, name)), name
    [row] = [line for line in lines if line.startswith(f"{THEME} ")]
    assert left(header, row, "failures by check") == "free:dash 1, solve 2, pairwise 1"
    failed = [line.split() for line in lines if re.fullmatch(r" +\S+ +\d+", line)]
    assert failed == [  # every theme's together, in the order an attempt meets them
        ["free:dash", "1"],
        ["free:length", "2"],
        ["solve", "2"],
        ["pairwise", "1"],
        ["explain", "1"],
        ["refused", "1"],
    ]
    rows = step_rows(text)
    assert rows == {
        "draft": ["2000", "0", "500", "0.012500"],
        "write": ["2100", "1600", "700", "0.015750"],
        "solve": ["2400", "0", "80", "0.007200"],  # the run's own blind solves
        f"solve, second checker ({SECOND})": ["1200", "0", "40", "0.001080"],  # told apart by its model
        "all steps": ["7700", "1600", "1320", "0.036530"],
    }
    assert list(rows) == ["draft", "write", "solve", f"solve, second checker ({SECOND})", "all steps"]
    start = lines.index("Cost in USD:")
    parts = lines[start + 1 : start + 5]
    assert [re.split(r"  +", part.strip()) for part in parts] == [
        ["notes: drafting, auditing and revising the themes' notes", "0.012500"],
        ["writing and checking: the writer's attempts at the orders and their checks", "0.022950"],
        [f"second checker ({SECOND}): its blind solves of the accepted exercises", "0.001080"],
        ["total: every call of the run", "0.036530"],
    ]
    assert len({len(part) for part in parts}) == 1  # the amounts aligned on the right
    assert lines[start + 5] == UPPER  # cached input is not priced lower, so nothing shown is an underestimate
    assert "Accepted exercises: 11" in lines
    assert "Cost of one accepted exercise, for writing and checking only: 0.0021 USD, rounded up" in lines
    [second] = [line for line in lines if line.startswith("Second checker")]
    assert SECOND in second and "11 " in second and "2:" in second and "ai-pilot-1-7, ai-pilot-1-12" in second
    assert not any(dash in text for dash in LONG_DASHES)


def test_the_text_has_a_line_for_every_kind_after_the_themes():
    lines = render_text(HAND).splitlines()
    [header] = [line for line in lines if line.startswith("kind ")]
    assert lines.index("Themes, in map order:") < lines.index(header) < lines.index(UPPER)
    assert lines[lines.index(header) - 1].startswith("Kinds of exercise")
    for kind in HAND.kinds:
        [row] = [line for line in lines if line.startswith(f"{kind.kind} ")]
        for name in ("orders", "accepted", "flagged", "open", "attempts"):
            assert right(header, row, name) == str(getattr(kind, name)), name
        assert left(header, row, "failures by check") == ", ".join(f"{c} {n}" for c, n in kind.failures.items())
    none = render_text(replace(HAND, kinds=())).splitlines()
    assert "Kinds of exercise: none, as the run has no orders" in none
    assert not any(line.startswith("kind ") for line in none)


def test_the_text_says_in_words_what_did_not_happen():
    nothing = replace(
        HAND,
        themes=(ThemeLine("c2-subjunctive", "C2", 1, 0, 1, 0, 3, {"solve": 3}, 0, True),),
        second_cost=Decimal("0.000000"),
        second_tokens=Usage(),
        writing_cost=Decimal("0.024030"),
        cost_per_accepted=None,
        second_model=None,
        second_checked=0,
        second_disagreed=(),
    )
    text = render_text(nothing)
    lines = text.splitlines()
    assert "Accepted exercises: 0" in lines
    assert "Cost of one accepted exercise, for writing and checking only: none, as no exercise was accepted" in lines
    # true too after a second check that stopped before its first verdict: its spend is then in writing and checking
    assert "Second checker: no verdict stored on this run's exercises" in lines
    [part] = [line for line in lines if line.startswith("  second checker")]
    assert re.split(r"  +", part.strip()) == [
        "second checker: no verdict stored, so any spend of one is in writing and checking",
        "0.000000",
    ]
    assert list(step_rows(text)) == ["draft", "write", "solve", "all steps"]  # one solve row
    assert step_rows(text)["solve"] == ["3600", "0", "120", "0.008280"]
    solved = render_text(replace(HAND, second_disagreed=())).splitlines()
    assert f"Second checker: {SECOND} checked 11 accepted exercises and solved every one" in solved
    no_failure = render_text(replace(HAND, themes=(HAND.themes[0],))).splitlines()
    assert "Failed attempts: none" in no_failure


def test_the_json_is_json():
    data = to_json(HAND)
    assert json.loads(json.dumps(data)) == data
    assert data["run"] == RUN
    assert data["themes"][1] == {
        "theme_id": THEME,
        "level": "B1",
        "orders": 3,
        "accepted": 2,
        "flagged": 1,
        "open": 0,
        "attempts": 6,
        "failures": {"free:dash": 1, "solve": 2, "pairwise": 1},
        "doubts": 2,
        "notes": True,
    }
    assert data["tokens"]["write"] == {"input_tokens": 2100, "output_tokens": 700, "cached_tokens": 1600}
    assert data["cost"] == {"draft": "0.012500", "write": "0.015750", "solve": "0.008280"}
    assert (data["total_cost"], data["cost_per_accepted"]) == ("0.036530", "0.0021")
    assert (data["notes_cost"], data["second_cost"], data["writing_cost"]) == ("0.012500", "0.001080", "0.022950")
    assert data["second_tokens"] == {"input_tokens": 1200, "output_tokens": 40, "cached_tokens": 0}
    assert (data["second_model"], data["second_checked"]) == (SECOND, 11)
    assert data["second_disagreed"] == ["ai-pilot-1-7", "ai-pilot-1-12"]
    assert data["kinds"] == [
        {
            "kind": "fill_gap",
            "orders": 10,
            "accepted": 7,
            "flagged": 2,
            "open": 1,
            "attempts": 14,
            "failures": {"free:dash": 1, "free:length": 2, "solve": 2},
        },
        {
            "kind": "pick_reply",
            "orders": 5,
            "accepted": 4,
            "flagged": 1,
            "open": 0,
            "attempts": 7,
            "failures": {"pairwise": 1, "explain": 1, "refused": 1},
        },
    ]
    none = to_json(replace(HAND, cost_per_accepted=None, second_model=None))
    assert json.loads(json.dumps(none)) == none
    assert none["cost_per_accepted"] is None and none["second_model"] is None


def test_the_writer_s_effort_is_said_when_the_report_is_given_it():
    lines = render_text(replace(HAND, write_effort="low")).splitlines()
    assert lines[:3] == [f"Pilot run {RUN}", "Writer's reasoning effort in this command: low", ""]
    assert to_json(replace(HAND, write_effort="low"))["write_effort"] == "low"
    assert HAND.write_effort is None  # a report built with no effort, as only a test builds one, says none
    assert not any("effort" in line for line in render_text(HAND).splitlines())
    assert to_json(HAND)["write_effort"] is None


async def test_build_report_takes_the_effort_the_command_ran_with(pool, content):
    async with pool.connection() as conn:
        assert (await build_report(conn, RUN, write_effort="high")).write_effort == "high"
        assert (await build_report(conn, RUN)).write_effort is None


@pytest.mark.parametrize("second", [True, False], ids=["with-a-second-checker", "without"])
def test_the_json_has_the_step_table_as_the_text_shows_it(second):
    report = HAND if second else replace(HAND, second_model=None, second_cost=Decimal(0), second_tokens=Usage())
    data = json.loads(json.dumps(to_json(report)))
    shown = step_rows(render_text(report))
    steps = data["steps"]
    assert [row["step"] for row in steps] == list(shown)  # the same rows, in the same order
    for row in steps:
        cells = [str(row[field]) for field in ("input_tokens", "cached_tokens", "output_tokens")]
        assert [*cells, row["cost"]] == shown[row["step"]], row
    assert (f"solve, second checker ({SECOND})" in shown) is second
    assert data["tokens"]["solve"] == {"input_tokens": 3600, "output_tokens": 120, "cached_tokens": 0}  # as it was
    assert data["cost"]["solve"] == "0.008280"
    assert to_json(replace(HAND, tokens={}, cost={}))["steps"] == []  # nothing was paid for


class Solver:
    """The second checker's answers: it picks the right option wherever the prompt shows it, but a wrong one in a
    sentence about a name of ``wrong_on``, and refuses a sentence about a name of ``refuse_on``; the call numbered
    ``quota_at``, counting from 1, finds the quota used up. Each call checks that no connection of ``pool`` is in use
    while the AI is asked."""

    def __init__(
        self, pool: Pool, wrong_on: tuple[str, ...] = (), refuse_on: tuple[str, ...] = (), quota_at: int = 0
    ) -> None:
        self.pool = pool
        self.wrong_on = wrong_on
        self.refuse_on = refuse_on
        self.quota_at = quota_at
        self.calls = 0

    def __call__(self, call: Call) -> BaseModel | Exception:
        self.calls += 1
        stats = self.pool.get_stats()
        assert stats["pool_available"] == stats["pool_size"], "a database connection is held while the AI is asked"
        assert call.step is Step.SOLVE, call.step
        if self.calls == self.quota_at:
            return AiOutOfQuota("the quota is used up")
        name = sentence_name(call)
        if name in self.refuse_on:
            return AiRefused("the model refused")
        shown = re.findall(r"^(\d+)\. (.+)$", call.prompt, flags=re.MULTILINE)
        wrong = name in self.wrong_on
        number = next(int(number) for number, text in shown if (text == RIGHT) != wrong)
        return Pick(choice=number, more_than_one_fits=False)


def sentence_name(call: Call) -> str:
    """The name the sentence shown in ``call`` is about."""
    found = re.search(r"^Sentence: (\w+) ", call.prompt, flags=re.MULTILINE)
    assert found is not None, call.prompt
    return found.group(1)


async def rechecks(pool: Pool) -> list[tuple[str, str, str, bool, str]]:
    """Every re-check, by id: the exercise's key, the model, the kind, whether it passed, and its detail."""
    async with pool.connection() as conn:
        found = await (
            await conn.execute(
                "select e.key, r.model, r.kind, r.passed, r.detail, r.at from coach.recheck r"
                " join coach.exercise e on e.id = r.exercise_id order by r.id"
            )
        ).fetchall()
    assert all(row["at"] == T0 for row in found)
    return [(row["key"], row["model"], row["kind"], row["passed"], row["detail"]) for row in found]


def second_of(report: Report) -> tuple[str | None, int, tuple[str, ...]]:
    return report.second_model, report.second_checked, report.second_disagreed


async def test_the_second_checker_solves_every_accepted_exercise_once(pool, content):
    anna = await given_order(pool, content, THEME, "accepted", name="Anna")
    boris = await given_order(pool, content, THEME, "solve", "accepted", name="Boris")
    await given_order(pool, content, THEME, "safety", flagged=True, name="Clara")  # no exercise to check
    await given_order(pool, content, THEME, "accepted", run="pilot-0", name="Denis")  # another run's
    ai = AnsweringAi(Solver(pool, wrong_on=("Boris",)), model=SECOND)
    assert await second_check(pool, ai, RUN, SECOND, clock) == FINISHED
    assert [sentence_name(call) for call in ai.calls] == ["Anna", "Anna", "Boris"]  # a failed first pick ends a solve
    [solved, missed] = await rechecks(pool)
    assert solved == (anna.key, SECOND, "solve", True, "")
    assert missed[:4] == (boris.key, SECOND, "solve", False)
    assert missed[4].startswith('in the first order the solver picked "')
    assert second_of(await report_of(pool)) == (SECOND, 2, (boris.key,))
    again = AnsweringAi(Solver(pool), model=SECOND)
    assert await second_check(pool, again, RUN, SECOND, clock) == FINISHED
    assert again.calls == []
    assert len(await rechecks(pool)) == 2


async def test_the_second_checker_shows_the_options_as_a_solve_seeded_with_the_exercise_s_id(pool, content):
    given = await given_order(pool, content, THEME, "accepted")
    assert given.exercise_id is not None
    ai = AnsweringAi(Solver(pool), model=SECOND)
    assert await second_check(pool, ai, RUN, SECOND, clock) == FINISHED
    async with pool.connection() as conn:
        exercise = await get_exercise(conn, given.exercise_id)
    texts = [option.text for option in exercise.options]
    mirror = AnsweringAi(Solver(pool), model=SECOND)
    await blind_solve(mirror, exercise.kind, exercise.sentence, texts, texts.index(RIGHT), exercise.id)
    assert [call.prompt for call in ai.calls] == [call.prompt for call in mirror.calls]
    assert len(ai.calls) == 2


async def test_the_second_checker_stops_at_the_budget(pool, content):
    anna = await given_order(pool, content, THEME, "accepted", name="Anna")
    boris = await given_order(pool, content, THEME, "accepted", name="Boris")
    inner = AnsweringAi(Solver(pool), model=SECOND)
    limit = cost_usd(USAGE, SECOND) * 2  # reached by the first exercise's two calls
    assert await second_check(pool, Meter(inner, limit), RUN, SECOND, clock) == BUDGET
    assert len(inner.calls) == 2
    assert [row[:4] for row in await rechecks(pool)] == [(anna.key, SECOND, "solve", True)]
    again = AnsweringAi(Solver(pool), model=SECOND)
    assert await second_check(pool, Meter(again), RUN, SECOND, clock) == FINISHED
    assert [sentence_name(call) for call in again.calls] == ["Boris", "Boris"]
    assert [row[0] for row in await rechecks(pool)] == [anna.key, boris.key]


async def test_the_second_checker_stops_when_the_quota_is_used_up(pool, content):
    anna = await given_order(pool, content, THEME, "accepted", name="Anna")
    boris = await given_order(pool, content, THEME, "accepted", name="Boris")
    ai = AnsweringAi(Solver(pool, quota_at=4), model=SECOND)  # the second call on Boris's exercise
    assert await second_check(pool, Meter(ai), RUN, SECOND, clock) == QUOTA
    assert [sentence_name(call) for call in ai.calls] == ["Anna", "Anna", "Boris", "Boris"]
    assert [row[:4] for row in await rechecks(pool)] == [(anna.key, SECOND, "solve", True)]  # nothing for Boris's
    again = AnsweringAi(Solver(pool), model=SECOND)
    assert await second_check(pool, Meter(again), RUN, SECOND, clock) == FINISHED
    assert [sentence_name(call) for call in again.calls] == ["Boris", "Boris"]
    assert [row[0] for row in await rechecks(pool)] == [anna.key, boris.key]


async def test_a_refusal_is_recorded_as_a_disagreement(pool, content):
    anna = await given_order(pool, content, THEME, "accepted", name="Anna")
    boris = await given_order(pool, content, THEME, "accepted", name="Boris")
    ai = AnsweringAi(Solver(pool, refuse_on=("Anna",)), model=SECOND)
    assert await second_check(pool, ai, RUN, SECOND, clock) == FINISHED  # the refusal does not stop it
    assert await rechecks(pool) == [
        (anna.key, SECOND, "solve", False, REFUSED),
        (boris.key, SECOND, "solve", True, ""),
    ]
    assert second_of(await report_of(pool)) == (SECOND, 2, (anna.key,))


async def test_a_client_that_would_ask_another_model_is_refused_before_any_call(pool, content):
    await given_order(pool, content, THEME, "accepted")
    ai = AnsweringAi(Solver(pool), model=FIRST)
    with pytest.raises(ValueError, match=SECOND):
        await second_check(pool, ai, RUN, SECOND, clock)
    assert ai.calls == [] and await rechecks(pool) == []


@pytest.mark.parametrize("step", sorted(OWN_STEPS))
async def test_the_second_checker_refuses_a_model_that_wrote_or_checked_the_run(pool, content, step):
    await given_order(pool, content, THEME, "accepted")
    async with pool.connection() as conn:
        await record_spend(conn, RUN, Spend(step, SECOND, USAGE, cost_usd(USAGE, SECOND)), T0)
    ai = AnsweringAi(Solver(pool), model=SECOND)
    with pytest.raises(ValueError, match=f"'{SECOND}' wrote or checked the run '{RUN}'"):
        await second_check(pool, ai, RUN, SECOND, clock)
    assert ai.calls == [] and await rechecks(pool) == []


async def test_a_model_whose_only_spend_is_blind_solves_may_go_on_as_the_second_checker(pool, content):
    given = await given_order(pool, content, THEME, "accepted")
    async with pool.connection() as conn:  # spend of its own, paid by a second check that stopped before a verdict
        await record_spend(conn, RUN, Spend(Step.SOLVE, SECOND, USAGE, cost_usd(USAGE, SECOND)), T0)
        await record_spend(conn, "pilot-0", Spend(Step.WRITE, SECOND, USAGE, cost_usd(USAGE, SECOND)), T0)
    ai = AnsweringAi(Solver(pool), model=SECOND)
    assert await second_check(pool, ai, RUN, SECOND, clock) == FINISHED  # another run's writing does not count
    assert await rechecks(pool) == [(given.key, SECOND, "solve", True, "")]


async def test_a_model_that_wrote_or_checked_the_run_is_not_its_second_checker(pool, content):
    anna = await given_order(pool, content, THEME, "accepted", name="Anna")
    assert anna.exercise_id is not None
    async with pool.connection() as conn:
        for step, model in [(Step.WRITE, FIRST), (Step.SOLVE, FIRST), (Step.PAIRWISE, FIRST), (Step.SOLVE, SECOND)]:
            await record_spend(conn, RUN, Spend(step, model, USAGE, cost_usd(USAGE, model)), T0)
        await record_recheck(conn, anna.exercise_id, SECOND, "solve", True, "", T0)
        # a later re-check by the run's own checker, such as one of a learner's report, is no second opinion
        await record_recheck(conn, anna.exercise_id, FIRST, "solve", False, "picked another", T0 + timedelta(hours=1))
    report = await report_of(pool)
    assert second_of(report) == (SECOND, 1, ())
    assert report.second_cost == cost_usd(USAGE, SECOND)  # its spend alone, not the run's own solves
    assert report.second_tokens == USAGE
    assert report.writing_cost == cost_usd(USAGE, FIRST) * 3


async def test_the_report_shows_the_second_model_that_checked_last(pool, content):
    anna = await given_order(pool, content, THEME, "accepted", name="Anna")
    boris = await given_order(pool, content, THEME, "accepted", name="Boris")
    other = await given_order(pool, content, THEME, "accepted", run="pilot-0", name="Clara")
    assert None not in (anna.exercise_id, boris.exercise_id, other.exercise_id)
    later = T0 + timedelta(hours=1)
    async with pool.connection() as conn:
        for given in (anna, boris):
            await record_recheck(conn, given.exercise_id, FIRST, "solve", True, "", T0)
        await record_recheck(conn, anna.exercise_id, SECOND, "solve", False, "picked another", later)
        await record_recheck(conn, other.exercise_id, SECOND, "solve", False, "picked another", later)
    assert second_of(await report_of(pool)) == (SECOND, 1, (anna.key,))
    async with pool.connection() as conn:  # FIRST checks Boris's exercise again, and now it fails
        await record_recheck(
            conn, boris.exercise_id, FIRST, "solve", False, "picked another", later + timedelta(hours=1)
        )
    assert second_of(await report_of(pool)) == (FIRST, 2, (boris.key,))
