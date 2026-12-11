"""The calibration of a checker model, ``python -m coach.pipeline.calibrate``: the two labelled sets it reads, how the
model's verdicts are set against what is known of them, what it prints, and what it refuses or stops at.

Every test gives ``main`` its own ``env`` and a fake ``client``: no test reads a ``.env``, and none reaches OpenAI (the
package's conftest makes building the real client through this module fail the test)."""

import asyncio
import re
from collections.abc import Sequence
from typing import Any, NamedTuple

import pytest
from psycopg.conninfo import make_conninfo
from pydantic import BaseModel

from coach.ai.api import AiRefused, Step, Usage
from coach.content.model import Content, ExerciseKind
from coach.pipeline import calibrate as calibrate_module
from coach.pipeline.calibrate import (
    CHECKS,
    EXIT_FAILED,
    EXIT_REFUSED,
    EXIT_STOPPED,
    NO_LIMIT,
    RUN,
    Calibration,
    CheckLine,
    Disagreement,
    Item,
    Outcome,
    calibrate,
    check_lines,
    disagreements,
    hidden_caught,
    labelled_sets,
    main,
    render,
)
from coach.pipeline.candidate import CandidateDraft, to_exercise
from coach.pipeline.checks import Fit, Flags, Pick, Safe, Verdict
from coach.pipeline.orders import Order
from coach.pipeline.run import Attempt
from coach.pipeline.writer import REFUSED
from coach.store.calibrate import stock_rows
from coach.store.content import load_content
from coach.store.db import Pool
from coach.store.notes import set_doubts, set_notes
from coach.store.pipeline import add_exercise, open_orders, record_attempt
from tests.pipeline.fake_ai import SENSIBLE, USAGE, AnsweringAi, Call
from tests.pipeline.samples import draft_for, info_with_notes, notes_for, order_for
from tests.shell.conftest import T0

THEME = "b1-present-perfect"  # B1: an order has four options
PILOT = "pilot-1"  # the run whose attempts the bad set reads
MODEL = "gpt-5.4-mini"  # the model calibrated
KEY = "sk-test-content-key-never-shown"
TOKEN = "123456:TEST"
PASSWORD = "s3cret-pw"
REMOTE = f"postgresql://coach:{PASSWORD}@db.example.invalid:5432/postgres"
PASSED = {check: Verdict(check, True, "", Usage()) for check in CHECKS}


class Judge:
    """The answers of a checker that knows the right option of every item by its sentence: a fair checker's, except
    that a sentence of ``unfair`` gets the reply given there for that step."""

    def __init__(self, items: Sequence[Item], unfair: dict[tuple[str, Step], BaseModel | Exception] | None = None):
        self.right = {item.draft.sentence: next(o.text for o in item.draft.options if o.right) for item in items}
        assert len(self.right) == len({item.label for item in items}), "every item has a sentence of its own"
        self.unfair = unfair or {}

    def __call__(self, call: Call) -> BaseModel | Exception:
        [sentence] = [s for s in self.right if any(line.endswith(f": {s}") for line in call.prompt.splitlines())]
        if (sentence, call.step) in self.unfair:
            return self.unfair[sentence, call.step]
        right = self.right[sentence]
        if call.step is Step.SENSE:
            return SENSIBLE
        if call.step is Step.SOLVE:
            [number] = [int(n) for n, text in re.findall(r"^(\d+)\. (.+)$", call.prompt, re.MULTILINE) if text == right]
            return Pick(choice=number, more_than_one_fits=False)
        if call.step is Step.PAIRWISE:
            return Fit(fits="first" if f"first: {right}" in call.prompt.splitlines() else "second")
        if call.step is Step.EXPLAIN:
            return Flags(flags=[], translation=None, gloss=None)
        assert call.step is Step.SAFETY, call.step
        return Safe(ok=True, why="")


class FakeClient(AnsweringAi):
    """Stands in for ``OpenAiClient`` as the command builds one; ``closed`` says whether the command closed it."""

    def __init__(self, api_key: str, writer_model: str, checker_model: str, judge: Judge) -> None:
        super().__init__(judge, model=checker_model, sense=None)
        self.api_key = api_key
        self.writer_model = writer_model
        self.closed = False

    async def aclose(self) -> None:
        self.closed = True


class Clients:
    """The command's ``client``: every client it builds answers as ``judge`` does, made from the items when the
    client is built (``judge_of``); each is kept in ``built``."""

    def __init__(self, pool: Pool, unfair: dict[tuple[str, Step], BaseModel | Exception] | None = None) -> None:
        self.pool = pool
        self.unfair = unfair
        self.items: list[Item] = []
        self.built: list[FakeClient] = []

    def __call__(self, api_key: str, *, writer_model: str, checker_model: str) -> FakeClient:
        client = FakeClient(api_key, writer_model, checker_model, Judge(self.items, self.unfair))
        self.built.append(client)
        return client


def never(*args: Any, **kwargs: Any) -> Any:
    raise AssertionError("the command built a client")


class Ran(NamedTuple):
    code: int
    out: str
    err: str


def settings(dsn: str, **changes: str) -> dict[str, str]:
    env = {"COACH_BOT_TOKEN": TOKEN, "COACH_DATABASE_URL": dsn, "COACH_OPENAI_CONTENT_KEY": KEY, **changes}
    return {name: value for name, value in env.items() if value}


def dsn_of(pool: Pool) -> str:
    return make_conninfo(pool.conninfo, password=PASSWORD)


async def command(capsys: pytest.CaptureFixture[str], argv: list[str], env: dict[str, str], clients: Any) -> Ran:
    """``main`` as the command line calls it, in a thread of its own since it runs its own event loop."""
    code = await asyncio.to_thread(main, argv, env=env, client=clients)
    out, err = capsys.readouterr()
    return Ran(code, out, err)


async def rows(pool: Pool, query: str, *params: Any) -> list[dict[str, Any]]:
    async with pool.connection() as conn:
        return await (await conn.execute(query, params or None)).fetchall()


async def given_attempt(
    pool: Pool, content: Content, name: str, *verdicts: Verdict, faults: tuple[str, ...] = ()
) -> str:
    """An order of the pilot on THEME with one stored attempt, its draft set in a sentence about ``name``, that the
    ``verdicts`` failed (or ``faults``); the label the calibration gives it."""
    info = info_with_notes(content, THEME)
    order = order_for(info)
    draft = set_in(draft_for(order, info), name)
    async with pool.connection() as conn:
        [stored] = await open_orders(conn, PILOT, [order], T0)
        await record_attempt(conn, stored.id, Attempt(1, draft, faults, verdicts, Usage(), False), T0)
    return f"draft {stored.id}.1"


async def given_pipeline_exercise(pool: Pool, content: Content, name: str, *, hidden: bool) -> str:
    """An exercise the pipeline stored on THEME, set in a sentence about ``name``, hidden by hand when ``hidden``; its
    key."""
    info = info_with_notes(content, THEME)
    order = order_for(info)
    draft = set_in(draft_for(order, info), name)
    key = f"ai-{PILOT}-{name.lower()}"
    async with pool.connection() as conn:
        exercise_id = await add_exercise(conn, to_exercise(order, draft, info, key, 7), content.tmap.families)
        if hidden:
            await conn.execute("update coach.exercise set status = 'hidden' where id = %s", (exercise_id,))
    return key


async def given_notes(pool: Pool, content: Content) -> None:
    """THEME's notes stored, so that the explanation check can read its drafts against them."""
    async with pool.connection() as conn:
        await set_notes(conn, THEME, notes_for(content, THEME), {}, T0)
        await set_doubts(conn, THEME, (), T0)


def set_in(draft: CandidateDraft, name: str) -> CandidateDraft:
    return draft.model_copy(
        update={field: getattr(draft, field).replace("She", name, 1) for field in ("sentence", "full_sentence")}
    )


def failed(check: str, detail: str | None = None) -> tuple[Verdict, ...]:
    """The verdicts of an attempt that every check before ``check`` passed and ``check`` failed, with ``detail``."""
    before = [PASSED[name] for name in CHECKS[: CHECKS.index(check)]]
    return (*before, Verdict(check, False, f"the {check} check failed" if detail is None else detail, Usage()))


async def sets(pool: Pool, good: int) -> list[Item]:
    async with pool.connection() as conn:
        return await labelled_sets(conn, good)


async def digest(pool: Pool) -> dict[str, list[Any]]:
    """Every row of every table of the coach schema but the spend, as text, by table."""
    tables = await rows(
        pool,
        "select table_name from information_schema.tables where table_schema = 'coach' and table_type = 'BASE TABLE'"
        " and table_name <> 'ai_spend' order by table_name",
    )
    found: dict[str, list[Any]] = {}
    for row in tables:
        name = row["table_name"]
        found[name] = [r["t"] for r in await rows(pool, f"select t::text as t from coach.{name} t order by 1")]
    return found


# The two sets


async def test_the_good_set_is_picked_level_after_level_by_a_fixed_seed(pool):
    async with pool.connection() as conn:
        stock = await stock_rows(conn)
    levels = sorted({row.level for row in stock})
    assert len(levels) >= 4
    picked = await sets(pool, len(levels) + 2)
    assert all(item.good and item.checks == CHECKS for item in picked)
    level_of = {row.key: row.level for row in stock}
    assert [level_of[item.label] for item in picked] == [*levels, *levels[:2]]  # one of each level, from the lowest
    assert [item.label for item in await sets(pool, len(levels) + 2)] == [item.label for item in picked]  # the same
    firsts = await sets(pool, 1)
    assert [item.label for item in firsts] == [picked[0].label]  # a smaller set is the start of a larger one
    assert await sets(pool, 0) == []
    everything = await sets(pool, len(stock) + 5)
    assert sorted(item.label for item in everything) == sorted(row.key for row in stock)  # no more than there are


async def test_the_bad_set_holds_every_draft_a_check_failed_and_every_pipeline_exercise_hidden_by_hand(pool, content):
    by_solve = await given_attempt(pool, content, "Anna", *failed("solve", "the solver found no option that fits"))
    by_sense = await given_attempt(pool, content, "Boris", *failed("sense"))
    await given_attempt(pool, content, "Clara", *failed("pairwise", REFUSED))  # a refusal judged nothing
    await given_attempt(pool, content, "Denis", faults=("dash",))  # the free checks, not the model, failed it
    await given_attempt(pool, content, "Elena", *PASSED.values(), faults=("duplicate",))  # lost to another order
    hidden = await given_pipeline_exercise(pool, content, "Fedor", hidden=True)
    await given_pipeline_exercise(pool, content, "Galina", hidden=False)  # live: nobody hid it
    async with pool.connection() as conn:
        await conn.execute("update coach.exercise set status = 'hidden' where key = %s", (f"{THEME}-01",))  # a load's
    items = await sets(pool, 2)
    assert [(item.good, item.label) for item in items][1::2] == [(False, by_solve), (False, by_sense)]
    assert [item.good for item in items] == [True, False, True, False, False]  # in turn, then the rest
    bad = {item.label: item for item in items if not item.good}
    assert set(bad) == {by_solve, by_sense, hidden}
    assert (bad[by_solve].checks, bad[by_solve].failed) == (("solve",), "solve")  # asked of its own check alone
    assert bad[by_solve].stored == "the solver found no option that fits"
    assert (bad[by_sense].checks, bad[by_sense].failed) == (("sense",), "sense")
    assert (bad[hidden].checks, bad[hidden].failed) == (CHECKS, None)  # asked of every check
    assert f"{THEME}-01" not in {item.label for item in await sets(pool, 1000)}  # a hidden load is not good


# Setting the verdicts against what is known


async def test_a_good_exercise_a_check_fails_and_a_bad_one_that_passes_are_both_listed(pool, content):
    await given_notes(pool, content)
    caught = await given_attempt(pool, content, "Anna", *failed("solve", "the solver found no option that fits"))
    missed = await given_attempt(pool, content, "Boris", *failed("pairwise", 'the judge said both "walks" fit'))
    hidden = await given_pipeline_exercise(pool, content, "Clara", hidden=True)
    items = await sets(pool, 2)
    first_good = next(item for item in items if item.good)
    unfair: dict[tuple[str, Step], BaseModel | Exception] = {
        (first_good.draft.sentence, Step.SAFETY): Safe(ok=False, why="It calls a player trash."),
        ("Anna ___ to work every day.", Step.SOLVE): Pick(choice=0, more_than_one_fits=False),
    }
    ai = AnsweringAi(Judge(items, unfair), model=MODEL, sense=None)
    async with pool.connection() as conn:
        content = await load_content(conn)
    found = await calibrate(ai, items, content, MODEL)
    assert found.stop is None
    assert disagreements(found) == [
        Disagreement(True, first_good.label, "safety", "It calls a player trash."),
        Disagreement(False, missed, "pairwise", 'passed; the stored verdict: the judge said both "walks" fit'),
        Disagreement(False, hidden, "every check", "hidden by hand, passed every check that ran"),
    ]
    assert caught not in {each.label for each in disagreements(found)}  # its check failed it again
    lines = {line.check: line for line in check_lines(found)}
    assert (lines["safety"].good_passed, lines["safety"].good_asked) == (1, 2)
    assert (lines["solve"].bad_caught, lines["solve"].bad_asked) == (1, 1)
    assert (lines["pairwise"].bad_caught, lines["pairwise"].bad_asked) == (0, 1)
    assert hidden_caught(found) == (0, 1)
    assert lines["explain"].unrun == 2  # the stock's themes have no notes; THEME's drafts are read against its own
    text = render(found)
    assert "  good  " in text and first_good.label in text and missed in text and "It calls a player trash." in text


async def test_a_refusal_is_a_failed_verdict_and_a_check_that_cannot_run_is_counted_apart(pool, content):
    hidden = await given_pipeline_exercise(pool, content, "Anna", hidden=True)  # THEME has no notes: no explain
    items = await sets(pool, 0)
    unfair: dict[tuple[str, Step], BaseModel | Exception] = {
        ("Anna ___ to work every day.", Step.SENSE): AiRefused("the model refused", usage=Usage(10, 0))
    }
    found = await calibrate(AnsweringAi(Judge(items, unfair), sense=None), items, content, MODEL)
    by_check = {outcome.check: outcome for outcome in found.outcomes}
    assert by_check["sense"].verdict == Verdict("sense", False, REFUSED, Usage(10, 0))
    assert by_check["explain"].verdict is None and by_check["explain"].unrun
    assert hidden_caught(found) == (1, 1) and disagreements(found) == []  # the refusal failed it: no disagreement
    assert [outcome.item.label for outcome in found.outcomes] == [hidden] * len(CHECKS)


def test_the_output_shows_each_check_s_rates_then_the_disagreements():
    """The sample a person reads: per check, good ones passed of how many and bad ones caught of how many, then the
    disagreements, then what could not run."""
    draft = CandidateDraft(sentence="s", full_sentence="s", options=[], translation_ru=None, gloss=None)
    order = Order("a1-present-simple", ExerciseKind.FILL_GAP, "general", 3, ("t1", "t2"), False)
    plain = Item("a1-present-simple-03", True, order, draft, CHECKS)
    drafted = Item("draft 41.2", False, order, draft, ("solve",), "solve", "in the first order the solver ...")
    hid = Item("ai-pilot-1-12", False, order, draft, CHECKS)
    outcomes = [
        *(
            Outcome(plain, check, Verdict(check, check != "pairwise", "the judge said both fit", USAGE))
            for check in CHECKS
        ),
        Outcome(drafted, "solve", Verdict("solve", True, "", USAGE)),
        *(Outcome(hid, check, Verdict(check, True, "", USAGE)) for check in CHECKS if check != "explain"),
        Outcome(hid, "explain", None, "the theme 'x' has no writer notes to write an exercise from"),
    ]
    stop = "stopped before the end, as the limit of 400 tokens is reached: 450 tokens used"
    text = render(Calibration(MODEL, (plain, drafted, hid), tuple(outcomes), stop))
    assert text == (
        f"Calibration of the checks on {MODEL}, against what is known of each exercise\n"
        "Good: 1 hand-checked stock exercises, which every check should pass.\n"
        "Bad: 1 drafts a check failed, each asked again of that check, which should fail it; and 1 pipeline exercises"
        " hidden by hand, asked of every check, some of which should fail each.\n"
        "\n"
        "  check     good passed  bad caught  not run  tokens\n"
        "  sense             1/1         0/0        0     300\n"
        "  solve             1/1         0/1        0     450\n"
        "  pairwise          0/1         0/0        0     300\n"
        "  explain           1/1         0/0        1     150\n"
        "  safety            1/1         0/0        0     300\n"
        "hidden by hand: caught by some check 0/1\n"
        "\n"
        "Disagreements: 3\n"
        "  good  a1-present-simple-03  pairwise     the judge said both fit\n"
        "  bad   draft 41.2            solve        passed; the stored verdict: in the first order the solver ...\n"
        "  bad   ai-pilot-1-12         every check  hidden by hand, passed every check that ran\n"
        "\n"
        "Not run: 1\n"
        "  ai-pilot-1-12  explain  the theme 'x' has no writer notes to write an exercise from\n"
        "\n"
        "The calibration stopped before the end, as the limit of 400 tokens is reached: 450 tokens used. The items"
        " after that point were not asked about.\n"
    )
    assert check_lines(Calibration(MODEL, (), ())) == [CheckLine(check, 0, 0, 0, 0, 0, 0) for check in CHECKS]


# The command


async def test_the_command_reports_and_writes_nothing_but_its_spend(pool, content, capsys):
    await given_notes(pool, content)
    await given_attempt(pool, content, "Anna", *failed("solve"))
    await given_pipeline_exercise(pool, content, "Boris", hidden=True)
    clients = Clients(pool)
    clients.items = await sets(pool, 3)
    before = await digest(pool)
    ran = await command(
        capsys, ["--checker", MODEL, "--good", "3", "--max-tokens", "100000"], settings(dsn_of(pool)), clients
    )
    assert ran.code == 0, ran.err
    assert await digest(pool) == before  # nothing but the spend is written
    [client] = clients.built
    assert (client.api_key, client.writer_model, client.model, client.closed) == (KEY, MODEL, MODEL, True)
    assert {client.model_for(step) for step in Step} == {MODEL}
    spent = await rows(pool, "select run, step, model from coach.ai_spend order by id")
    assert len(spent) == len(client.calls) and {(row["run"], row["model"]) for row in spent} == {(RUN, MODEL)}
    assert [row["step"] for row in spent] == [call.step.value for call in client.calls]
    # a fair checker passes the draft its solve failed before and the hidden exercise: two disagreements
    assert ran.out.startswith(f"Calibration of the checks on {MODEL}") and "Disagreements: 2" in ran.out
    assert NO_LIMIT not in ran.err and KEY not in ran.out + ran.err and PASSWORD not in ran.out + ran.err


async def test_the_token_limit_stops_it_and_what_it_found_is_still_printed(pool, capsys):
    clients = Clients(pool)
    clients.items = await sets(pool, 3)
    # every call uses 150 tokens: the first, a sense check, starts with its reserve of 4000 under the limit; the
    # second, a solve, is refused, since 150 and its reserve of 4000 could cross 4100
    ran = await command(
        capsys, ["--checker", MODEL, "--good", "3", "--max-tokens", "4100"], settings(dsn_of(pool)), clients
    )
    assert ran.code == EXIT_STOPPED
    [client] = clients.built
    assert [call.step for call in client.calls] == [Step.SENSE] and client.closed
    assert len(await rows(pool, "select id from coach.ai_spend")) == 1
    assert (
        "The calibration stopped before the end, as the limit of 4100 tokens could be crossed: 150 tokens used and a"
        " solve call may use 4000" in ran.out
    )
    assert ran.err.splitlines()[-1].startswith("the calibration stopped before the end")


async def test_without_a_token_limit_it_says_so(pool, capsys):
    clients = Clients(pool)
    ran = await command(capsys, ["--checker", MODEL, "--good", "0"], settings(dsn_of(pool)), clients)
    assert ran.code == 0 and ran.err.splitlines()[0] == NO_LIMIT
    assert clients.built[0].calls == []  # nothing to ask about: no draft failed and the stock was not asked for


def test_it_does_nothing_without_a_checker(capsys):
    with pytest.raises(SystemExit) as exited:
        main(["--good", "3", "--max-tokens", "1000"], env=settings(REMOTE), client=never)
    assert exited.value.code == 2 and "--checker" in capsys.readouterr().err


@pytest.mark.parametrize(
    "argv, env, code, says",
    [
        (["--checker", MODEL], settings(REMOTE), EXIT_REFUSED, "db.example.invalid: pass --allow-remote"),
        (["--checker", "gpt-unknown"], settings("postgresql://coach@127.0.0.1:1/never"), EXIT_REFUSED, "no price"),
        (
            ["--checker", MODEL],
            settings("postgresql://coach@127.0.0.1:1/never", COACH_OPENAI_CONTENT_KEY=""),
            EXIT_FAILED,
            "COACH_OPENAI_CONTENT_KEY",
        ),
    ],
    ids=["remote", "no-price", "no-key"],
)
def test_what_cannot_be_carried_out_is_refused_before_any_connection_or_client(capsys, argv, env, code, says):
    assert main(argv, env=env, client=never) == code
    out, err = capsys.readouterr()
    assert out == "" and says in err and PASSWORD not in err


@pytest.mark.parametrize("flag", [["--good", "-1"], ["--good", "x"], ["--max-tokens", "0"], ["--max-tokens", "1e5"]])
def test_a_flag_it_cannot_read_is_refused(capsys, flag):
    with pytest.raises(SystemExit) as exited:
        main(["--checker", MODEL, *flag], env=settings(REMOTE), client=never)
    assert exited.value.code == 2


def test_the_real_client_is_never_built_by_a_test(no_real_env_or_client):
    with pytest.raises(AssertionError, match="real OpenAI client"):
        calibrate_module.OpenAiClient(KEY, writer_model=MODEL, checker_model=MODEL)
    assert no_real_env_or_client == ["OpenAiClient"]  # recorded too, which would fail a test that caught the error
    no_real_env_or_client.clear()  # tried on purpose here
