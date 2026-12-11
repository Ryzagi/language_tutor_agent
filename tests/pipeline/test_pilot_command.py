"""The pilot command, ``python -m coach.pipeline.pilot``: what it refuses before any call, the clients it builds from
the settings, the spend it stores under the run's name, and the report it prints and writes, however the run ends.

Every test gives ``main`` its own ``env`` and a fake ``client``: no test reads a ``.env``, and none reaches OpenAI."""

import asyncio
import json
import logging
import os
import re
from collections.abc import Callable, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any, NamedTuple

import pytest
from psycopg.conninfo import make_conninfo
from pydantic import BaseModel

from coach.ai import openai_client
from coach.ai.api import WRITER_STEPS, AiError, AiOutOfQuota, Step, Usage
from coach.ai.prices import cost_usd
from coach.content.model import Content, ThemeInfo
from coach.pipeline import pilot
from coach.pipeline.candidate import CandidateDraft
from coach.pipeline.checks import Fit, Flags, Pick, Safe
from coach.pipeline.pilot import PilotPlan, PlanError, check_run_name, main, run_pilot
from coach.pipeline.report import build_report, render_text, to_json
from coach.store.db import Pool, open_pool
from coach.store.notes import set_doubts, set_notes
from tests.pipeline.fake_ai import USAGE, AnsweringAi, Call
from tests.pipeline.samples import draft_for, notes_for, order_for
from tests.shell.conftest import T0

THEME = "b1-present-perfect"  # B1: an order has four options
RUN = "pilot-1"
LOGGER = "coach.pipeline.pilot"
MODEL = "gpt-5.4"  # the writer's and the checker's: the settings' default
SECOND = "gpt-5.4-mini"  # the second checker
KEY = "sk-test-content-key-never-shown"
TOKEN = "123456:TEST"
PASSWORD = "s3cret-pw"
REMOTE = f"postgresql://coach:{PASSWORD}@db.example.invalid:5432/postgres"
NOWHERE = f"postgresql://coach_owner:{PASSWORD}@127.0.0.1:1/never"  # local, and never reached: refused before
NO_LIMIT = "no --max-usd and no --max-tokens: only the OpenAI project's own limit stops this run"
RIGHT = "walks"  # the right option of every fill_gap draft of ``draft_for``
NAMES = ("Anna", "Boris", "Clara", "Denis", "Elena", "Fedor")  # each sets a draft in a sentence of its own
CALLS = (
    9  # the calls of an attempt accepted at a B1 fill_gap order: write, sense, 2 solves, 3 pairwise, explain, safety
)
# A call of a client the tests build costs USAGE at its model's price: 0.001 USD at MODEL, 0.0003 at SECOND.


def fair(call: Call) -> BaseModel:
    """A fair checker's answer to ``call``, a check of a draft whose right option is ``RIGHT``."""
    if call.step is Step.SOLVE:
        shown = re.findall(r"^(\d+)\. (.+)$", call.prompt, flags=re.MULTILINE)
        [number] = [int(number) for number, text in shown if text == RIGHT]
        return Pick(choice=number, more_than_one_fits=False)
    if call.step is Step.PAIRWISE:
        return Fit(fits="first" if f"first: {RIGHT}" in call.prompt.splitlines() else "second")
    if call.step is Step.EXPLAIN:
        return Flags(flags=[], translation=None, gloss=None)
    assert call.step is Step.SAFETY, call.step
    return Safe(ok=True, why="")


class FakeClient(AnsweringAi):
    """Stands in for ``OpenAiClient``, built as the command builds one: the writer steps ask ``writer_model``, the
    others ``checker_model``; ``write_effort`` is the writer's effort it was given, and ``closed`` says whether the
    command closed it."""

    def __init__(
        self,
        api_key: str,
        writer_model: str,
        checker_model: str,
        write_effort: str,
        answers: Callable[[Call], BaseModel | Exception],
        usage: Usage,
    ) -> None:
        super().__init__(answers, usage=usage, model=checker_model)
        self.api_key = api_key
        self.writer_model = writer_model
        self.write_effort = write_effort
        self.closed = False

    def model_for(self, step: Step) -> str:
        return self.writer_model if step in WRITER_STEPS else self.model

    async def aclose(self) -> None:
        self.closed = True


class Answers:
    """The answers to a run on THEME: the n-th WRITE call gets ``writes[n]``, every check a fair checker's answer."""

    def __init__(self, writes: Sequence[CandidateDraft | Exception]) -> None:
        self.writes = list(writes)
        self.written = 0

    def __call__(self, call: Call) -> BaseModel | Exception:
        if call.step is not Step.WRITE:
            return fair(call)
        assert self.written < len(self.writes), "a WRITE call no reply was planned for"
        self.written += 1
        return self.writes[self.written - 1]


class Clients:
    """The command's ``client``: each client it builds is a ``FakeClient`` answering from one ``Answers``, each call
    billed ``usage[model]`` for the client's checker model, or ``USAGE``; a client whose checker model ``failing``
    names answers every call with that exception. Every client built is kept in ``built``."""

    def __init__(
        self,
        writes: Sequence[CandidateDraft | Exception] = (),
        usage: dict[str, Usage] | None = None,
        failing: dict[str, Exception] | None = None,
    ) -> None:
        self.answers = Answers(writes)
        self.usage = usage or {}
        self.failing = failing or {}
        self.built: list[FakeClient] = []

    def __call__(self, api_key: str, *, writer_model: str, checker_model: str, write_effort: str) -> FakeClient:
        usage = self.usage.get(checker_model, USAGE)
        failure = self.failing.get(checker_model)
        answers = self.answers if failure is None else (lambda call: failure)
        client = FakeClient(api_key, writer_model, checker_model, write_effort, answers, usage)
        self.built.append(client)
        return client

    def steps(self) -> list[Step]:
        return [call.step for client in self.built for call in client.calls]


def never(*args: Any, **kwargs: Any) -> Any:
    raise AssertionError("the command built a client")


class Ran(NamedTuple):
    code: int
    out: str
    err: str


async def command(capsys: pytest.CaptureFixture[str], argv: list[str], env: dict[str, str], clients: Any) -> Ran:
    """``main`` as the command line calls it, run in a thread of its own since it runs its own event loop."""
    code = await asyncio.to_thread(main, argv, env=env, client=clients)
    out, err = capsys.readouterr()
    return Ran(code, out, err)


def refused(capsys: pytest.CaptureFixture[str], argv: list[str], env: dict[str, str]) -> Ran:
    """``main`` for a command refused before it connects to anything: it builds no client."""
    code = main(argv, env=env, client=never)
    out, err = capsys.readouterr()
    return Ran(code, out, err)


def usage_error(capsys: pytest.CaptureFixture[str], argv: list[str]) -> str:
    """What the command line says about ``argv``, refused as a usage error (exit 2) before anything else."""
    with pytest.raises(SystemExit) as exited:
        main(argv, env=settings(NOWHERE), client=never)
    assert exited.value.code == 2
    out, err = capsys.readouterr()
    assert out == ""
    return err


def settings(dsn: str, **changes: str) -> dict[str, str]:
    """The settings the command is given: a bot token, ``dsn``, the content key; ``changes`` add or replace some."""
    env = {"COACH_BOT_TOKEN": TOKEN, "COACH_DATABASE_URL": dsn, "COACH_OPENAI_CONTENT_KEY": KEY, **changes}
    return {name: value for name, value in env.items() if value}


def dsn_of(pool: Pool) -> str:
    """The connection string of the test's database, with a password, so a test can see that it is never shown (the
    test cluster trusts every local connection and does not ask for it)."""
    return make_conninfo(pool.conninfo, password=PASSWORD)


def args(*more: str, run: str = RUN, report: Path | None = None, per_theme: int = 2) -> list[str]:
    argv = ["--themes", THEME, "--per-theme", str(per_theme), "--run", run, *more]
    return argv if report is None else [*argv, "--report", str(report)]


@pytest.fixture
async def info(pool: Pool, content: Content, monkeypatch: pytest.MonkeyPatch) -> ThemeInfo:
    """THEME with its notes stored and audited, the run planning every order on it as ``order_for`` shapes one, so
    that the drafts of ``drafts`` fit; the theme as stored."""
    async with pool.connection() as conn:
        stored = await set_notes(conn, THEME, notes_for(content, THEME), {}, T0)
        await set_doubts(conn, THEME, (), T0)
    monkeypatch.setattr(pilot, "plan_orders", lambda info, count, interests, seed: [order_for(info)] * count)
    return stored.themes[THEME]


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> list[Pool]:
    """The pools the command opens, kept so that a test sees that it closed them."""
    pools: list[Pool] = []

    async def keeping(dsn: str) -> Pool:
        pools.append(await open_pool(dsn))
        return pools[-1]

    monkeypatch.setattr(pilot, "open_pool", keeping)
    return pools


def drafts(info: ThemeInfo) -> list[CandidateDraft]:
    """Good drafts for the orders the run plans on THEME, each set in a sentence of its own."""
    draft = draft_for(order_for(info), info)
    return [
        draft.model_copy(
            update={field: getattr(draft, field).replace("She", name, 1) for field in ("sentence", "full_sentence")}
        )
        for name in NAMES
    ]


async def rows(pool: Pool, query: str, *params: Any) -> list[dict[str, Any]]:
    async with pool.connection() as conn:
        return await (await conn.execute(query, params or None)).fetchall()


async def spend(pool: Pool, run: str = RUN) -> dict[tuple[str, str], int]:
    """The calls the run's spend holds, by step and model."""
    found = await rows(
        pool, "select step, model, count(*) as calls from coach.ai_spend where run = %s group by step, model", run
    )
    return {(row["step"], row["model"]): row["calls"] for row in found}


async def statuses(pool: Pool, run: str = RUN) -> list[str]:
    return [
        row["status"]
        for row in await rows(pool, "select status from coach.write_order where run = %s order by id", run)
    ]


def report_at(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


# The guard every pipeline test runs under (tests/pipeline/conftest.py)


def test_no_test_can_reach_the_real_env_or_build_the_real_client_through_the_pilot(tmp_path, no_real_env_or_client):
    assert pilot.ENV_FILE.is_relative_to(tmp_path) and not pilot.ENV_FILE.exists()
    assert Path.cwd() == tmp_path  # where a ``.env`` named by a relative path would be looked for
    assert not [name for name in os.environ if name.startswith("COACH_")]
    with pytest.raises(AssertionError, match="real OpenAI client"):
        pilot.OpenAiClient(KEY, writer_model=MODEL, checker_model=MODEL)
    assert pilot.OpenAiClient is not openai_client.OpenAiClient  # the adapter's own tests build it on a mock transport
    no_real_env_or_client.clear()  # tried on purpose here


# Refused before anything


@pytest.mark.parametrize("value", ["0", "-1", "abc", "1.234"])
def test_a_limit_that_is_not_a_positive_amount_is_refused(capsys, value):
    err = usage_error(capsys, [*args(), "--max-usd", value])
    assert "--max-usd" in err


@pytest.mark.parametrize("value", ["5", "0.01", "2.50", "100"])
def test_a_positive_amount_with_at_most_two_decimals_is_a_limit(capsys, value):
    ran = refused(capsys, [*args(), "--max-usd", value], settings(NOWHERE, COACH_OPENAI_CONTENT_KEY=""))
    assert ran.code == 1 and "COACH_OPENAI_CONTENT_KEY" in ran.err  # it got past the flags to the settings


@pytest.mark.parametrize("value", ["0", "-5", "1.5", "abc"])
def test_a_token_limit_that_is_not_a_positive_whole_number_is_refused(capsys, value):
    err = usage_error(capsys, [*args(), "--max-tokens", value])
    assert "--max-tokens" in err


@pytest.mark.parametrize("value", ["1", "250000"])
def test_a_positive_whole_number_is_a_token_limit(capsys, value):
    ran = refused(capsys, [*args(), "--max-tokens", value], settings(NOWHERE, COACH_OPENAI_CONTENT_KEY=""))
    assert ran.code == 1 and "COACH_OPENAI_CONTENT_KEY" in ran.err  # it got past the flags to the settings


@pytest.mark.parametrize(
    "more, changes, named",
    [
        (("--write-effort", "extreme"), {}, "--write-effort"),
        ((), {"COACH_AI_WRITE_EFFORT": "extreme"}, "COACH_AI_WRITE_EFFORT"),
        (("--write-effort", "extreme"), {"COACH_AI_WRITE_EFFORT": "low"}, "--write-effort"),
    ],
    ids=["the-flag", "the-setting", "the-flag-over-a-good-setting"],
)
def test_an_unknown_write_effort_is_refused_before_any_call(capsys, monkeypatch, more, changes, named):
    monkeypatch.setattr(pilot, "open_pool", never)  # refused before the database too
    ran = refused(capsys, [*args(), *more], settings(NOWHERE, **changes))
    assert ran.code == 2 and named in ran.err and "'extreme'" in ran.err and "medium" in ran.err  # the ones it knows
    assert len(ran.err.splitlines()) == 1 and ran.out == ""


@pytest.mark.parametrize("name", ["Pilot", "a b", "x~1", "a" * 31, ""])
def test_a_run_name_that_cannot_be_part_of_a_key_is_refused(capsys, name):
    err = usage_error(capsys, args(run=name))
    assert "--run" in err


@pytest.mark.parametrize("name", ["Pilot", "a b", "x~1", "a" * 31, ""])
async def test_run_pilot_refuses_the_same_names_before_any_call(pool, name):
    ai = AnsweringAi(fair)
    with pytest.raises(PlanError, match="run"):  # the command catches PlanError, and no other ValueError
        await run_pilot(pool, ai, PilotPlan(name, (THEME,), 1), lambda: T0)
    assert ai.calls == []


@pytest.mark.parametrize("name", ["pilot", "a1-b2", "a" * 30, "2026-12-09-b1"])
def test_a_run_name_of_lowercase_letters_digits_and_hyphens_is_taken(name):
    assert check_run_name(name) == name


@pytest.mark.parametrize(
    "dsn", ["", "postgresql://u:s3cret-pw@[db.example.invalid/postgres"], ids=["unset", "unreadable"]
)
def test_no_database_url_ends_before_anything(capsys, dsn):
    ran = refused(capsys, args(), settings(dsn))
    assert ran.code == 1 and "COACH_DATABASE_URL" in ran.err
    assert len(ran.err.splitlines()) == 1 and ran.out == ""
    assert PASSWORD not in ran.err


def test_a_remote_database_needs_the_flag(capsys):
    ran = refused(capsys, args(), settings(REMOTE))
    assert ran.code == 2 and "db.example.invalid" in ran.err and "--allow-remote" in ran.err
    assert PASSWORD not in ran.err and REMOTE not in ran.err
    assert len(ran.err.splitlines()) == 1 and ran.out == ""


def test_with_the_flag_a_remote_database_is_used(monkeypatch):
    class Reached(Exception):
        pass

    async def reached(dsn: str) -> Pool:
        assert dsn == REMOTE
        raise Reached  # no connection is made

    monkeypatch.setattr(pilot, "open_pool", reached)
    with pytest.raises(Reached):
        main([*args(), "--allow-remote"], env=settings(REMOTE), client=never)


def test_no_key_ends_before_any_call(capsys):
    ran = refused(capsys, args(), settings(NOWHERE, COACH_OPENAI_CONTENT_KEY=""))
    assert ran.code == 1 and "COACH_OPENAI_CONTENT_KEY" in ran.err
    assert len(ran.err.splitlines()) == 1 and ran.out == ""


@pytest.mark.parametrize(
    "changes, more",
    [
        ({"COACH_AI_WRITER_MODEL": "new-model"}, ()),
        ({"COACH_AI_CHECKER_MODEL": "new-model"}, ()),
        ({}, ("--second-checker", "new-model")),
    ],
    ids=["writer", "checker", "second-checker"],
)
def test_a_model_without_a_price_is_refused_and_named(capsys, changes, more):
    ran = refused(capsys, [*args(), *more], settings(NOWHERE, **changes))
    assert ran.code == 2 and "new-model" in ran.err and "coach/ai/prices.py" in ran.err
    assert len(ran.err.splitlines()) == 1 and ran.out == ""


@pytest.mark.parametrize("changes", [{}, {"COACH_AI_CHECKER_MODEL": SECOND}], ids=["the-writer", "the-checker"])
def test_a_second_checker_that_writes_or_checks_the_run_is_refused(capsys, changes):
    ran = refused(
        capsys,
        [*args(), "--second-checker", changes.get("COACH_AI_CHECKER_MODEL", MODEL)],
        settings(NOWHERE, **changes),
    )
    assert ran.code == 2 and "--second-checker" in ran.err and "another model" in ran.err
    assert len(ran.err.splitlines()) == 1 and ran.out == ""


def test_a_report_whose_folder_is_missing_is_refused_before_any_call(capsys, tmp_path):
    missing = tmp_path / "missing" / "report.json"
    ran = refused(capsys, args(report=missing), settings(NOWHERE))
    assert ran.code == 2 and "--report" in ran.err and str(missing.parent) in ran.err
    assert len(ran.err.splitlines()) == 1 and ran.out == ""


async def test_with_env_given_no_dotenv_and_no_process_variable_is_read(pool, tmp_path, monkeypatch, capsys):
    dotenv = tmp_path / "other.env"  # on top of the guard's: a file that exists, with other values
    dotenv.write_text(f"COACH_DATABASE_URL={REMOTE}\nCOACH_OPENAI_CONTENT_KEY=sk-from-dotenv\n")
    monkeypatch.setattr(pilot, "ENV_FILE", dotenv)
    monkeypatch.setenv("COACH_OPENAI_CONTENT_KEY", "sk-from-the-process")
    ran = await command(capsys, args(), settings(dsn_of(pool), COACH_OPENAI_CONTENT_KEY=""), never)
    assert ran.code == 1 and "COACH_OPENAI_CONTENT_KEY" in ran.err  # neither the .env's key nor the process's was seen


# A run


async def test_a_run_without_a_limit_says_so_and_runs(pool, info, tmp_path, capsys):
    clients = Clients(drafts(info)[:2])
    ran = await command(capsys, args(report=tmp_path / "r.json"), settings(dsn_of(pool)), clients)
    assert ran.code == 0, ran.err
    assert ran.err.splitlines()[0] == NO_LIMIT
    assert await spend(pool) == {
        ("write", MODEL): 2,
        ("sense", MODEL): 2,
        ("solve", MODEL): 4,
        ("pairwise", MODEL): 6,
        ("explain", MODEL): 2,
        ("safety", MODEL): 2,
    }
    assert await statuses(pool) == ["done", "done"]


async def test_a_run_prints_the_report_and_writes_it_as_json(pool, info, tmp_path, capsys, opened):
    clients = Clients(drafts(info)[:2])
    path = tmp_path / "report.json"
    ran = await command(capsys, [*args(report=path), "--max-usd", "5"], settings(dsn_of(pool)), clients)
    assert ran.code == 0, ran.err
    async with pool.connection() as conn:
        report = await build_report(conn, RUN, themes=(THEME,), write_effort="medium")  # the default
    assert ran.out == render_text(report)  # stdout holds the report and nothing else
    assert THEME in ran.out
    assert report_at(path) == json.loads(json.dumps(to_json(report)))
    assert report_at(path)["run"] == RUN and report.themes[0].accepted == 2
    assert NO_LIMIT not in ran.err
    assert sum((await spend(pool)).values()) == 2 * CALLS
    [client] = clients.built
    assert (client.api_key, client.writer_model, client.model, client.closed) == (KEY, MODEL, MODEL, True)
    [own] = opened
    assert own.closed


async def test_the_report_goes_to_pilot_run_json_in_the_working_directory(pool, info, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    ran = await command(capsys, [*args(run="trial-2"), "--notes-only"], settings(dsn_of(pool)), Clients())
    assert ran.code == 0, ran.err
    data = report_at(tmp_path / "pilot-trial-2.json")
    assert data["run"] == "trial-2"
    [line] = data["themes"]  # a notes-only run has no orders, and its themes are listed all the same
    assert (line["theme_id"], line["orders"], line["notes"]) == (THEME, 0, True)


@pytest.mark.parametrize(
    "more, changes, effort",
    [
        ((), {}, "medium"),
        ((), {"COACH_AI_WRITE_EFFORT": "high"}, "high"),
        (("--write-effort", "low"), {"COACH_AI_WRITE_EFFORT": "high"}, "low"),
    ],
    ids=["the-default", "the-setting", "the-flag-over-the-setting"],
)
async def test_the_report_names_the_writer_s_effort(pool, info, tmp_path, capsys, more, changes, effort):
    path = tmp_path / "report.json"
    clients = Clients(drafts(info)[:1])
    argv = [*args(report=path, per_theme=1), "--second-checker", SECOND, *more]
    ran = await command(capsys, argv, settings(dsn_of(pool), **changes), clients)
    assert ran.code == 0, ran.err
    assert [client.write_effort for client in clients.built] == [effort, effort]  # the run's client, the second's
    assert report_at(path)["write_effort"] == effort
    assert f"Writer's reasoning effort in this command: {effort}" in ran.out.splitlines()


async def test_a_run_that_stops_at_the_limit_exits_3_and_still_reports(pool, info, tmp_path, capsys):
    first, second, *_ = drafts(info)
    path = tmp_path / "report.json"
    limited = [*args(report=path), "--parallel", "1", "--max-usd", "0.01"]  # ten calls at 0.001 USD
    clients = Clients([first, second])
    ran = await command(capsys, limited, settings(dsn_of(pool)), clients)
    assert ran.code == 3
    assert len(clients.steps()) == 10  # the first order, then the second's WRITE and first SOLVE
    assert await statuses(pool) == ["done", "open"]
    [line] = report_at(path)["themes"]
    assert (line["accepted"], line["open"]) == (1, 1)
    last = ran.err.splitlines()[-1]
    assert "limit" in last and "0.01" in last and "same command" in last
    again = await command(capsys, limited, settings(dsn_of(pool)), Clients([second]))
    assert again.code == 0, again.err
    assert await statuses(pool) == ["done", "done"]
    assert report_at(path)["themes"][0]["accepted"] == 2


async def test_a_run_that_stops_at_the_token_limit_exits_3_and_says_so(pool, info, tmp_path, capsys):
    first, second, *_ = drafts(info)
    path = tmp_path / "report.json"
    # Calls of 150 tokens, at 0.001 USD each. The first order's nine calls use 1350 tokens, each starting with its
    # reserve under the limit; the second order's writer is not started, since its reserve of 16000 could take the
    # command past 17000. The limit in money is far.
    limited = [*args(report=path), "--parallel", "1", "--max-tokens", "17000", "--max-usd", "5"]
    clients = Clients([first, second])
    ran = await command(capsys, limited, settings(dsn_of(pool)), clients)
    assert ran.code == 3
    assert len(clients.steps()) == CALLS  # the first order, and nothing of the second
    assert await statuses(pool) == ["done", "open"]
    [line] = report_at(path)["themes"]
    assert (line["accepted"], line["open"], line["attempts"]) == (1, 1, 1)
    assert NO_LIMIT not in ran.err
    last = ran.err.splitlines()[-1]
    assert last.startswith(f"run {RUN} stopped at the limit of 17000 tokens that --max-tokens set;")
    assert "same command" in last and "USD" not in last  # the limit in money was not reached


async def test_a_run_that_openai_stops_for_quota_exits_3_and_still_reports(pool, info, tmp_path, capsys):
    first, *_ = drafts(info)
    path = tmp_path / "report.json"
    clients = Clients([first, AiOutOfQuota("the quota is used up")])
    ran = await command(capsys, [*args(report=path), "--parallel", "1"], settings(dsn_of(pool)), clients)
    assert ran.code == 3
    last = ran.err.splitlines()[-1]
    assert "quota" in last and "same command" in last
    assert report_at(path)["themes"][0]["accepted"] == 1
    assert [client.closed for client in clients.built] == [True]


async def test_an_error_from_openai_ends_the_run_with_exit_1_and_still_reports(pool, info, tmp_path, capsys, opened):
    path = tmp_path / "report.json"
    clients = Clients([AiError("AuthenticationError 401", retryable=False)])
    ran = await command(capsys, args(report=path, per_theme=1), settings(dsn_of(pool)), clients)
    assert ran.code == 1
    assert "AuthenticationError 401" in ran.err.splitlines()[-1] and "Traceback" not in ran.err
    assert report_at(path)["themes"][0]["open"] == 1
    assert [client.closed for client in clients.built] == [True]
    assert [each.closed for each in opened] == [True]


@pytest.mark.parametrize(
    "argv, named",
    [
        (["--themes", "zz-no-such-theme", "--per-theme", "1"], "zz-no-such-theme"),
        ([*args(), "--interests", "general,chess"], "chess"),
        (["--themes", THEME, "--per-theme", "-1"], "-1"),
    ],
    ids=["unknown-theme", "unknown-interest", "negative-count"],
)
async def test_a_plan_the_run_cannot_carry_out_is_refused_before_any_call(pool, tmp_path, capsys, opened, argv, named):
    path = tmp_path / "report.json"
    clients = Clients()
    ran = await command(capsys, [*argv, "--report", str(path)], settings(dsn_of(pool)), clients)
    assert ran.code == 2
    assert named in ran.err.splitlines()[-1] and ran.out == ""
    assert clients.steps() == [] and not path.exists()
    assert [client.closed for client in clients.built] == [True]
    assert [each.closed for each in opened] == [True]


# The second checker


async def test_the_second_checker_solves_the_run_s_exercises_through_a_client_of_its_own(pool, info, tmp_path, capsys):
    path = tmp_path / "report.json"
    clients = Clients(drafts(info)[:2])
    ran = await command(capsys, [*args(report=path), "--second-checker", SECOND], settings(dsn_of(pool)), clients)
    assert ran.code == 0, ran.err
    run_client, second = clients.built
    assert (run_client.writer_model, run_client.model) == (MODEL, MODEL)
    assert (second.api_key, second.model_for(Step.SOLVE), second.closed) == (KEY, SECOND, True)
    assert {call.step for call in second.calls} == {Step.SOLVE}
    assert (await spend(pool))[("solve", SECOND)] == len(second.calls)  # stored under the run's name
    data = report_at(path)
    assert (data["second_model"], data["second_checked"], data["second_disagreed"]) == (SECOND, 2, [])
    assert Decimal(data["second_cost"]) == cost_usd(USAGE, SECOND) * len(second.calls) > 0


async def test_the_second_checker_spends_what_is_left_of_the_limit(pool, info, tmp_path, capsys):
    # The run's eight calls cost 0.008 USD of the 0.01, so the second checker has 0.002 left; one of its calls costs
    # 0.00525, so it makes one call and stops. With a limit of its own it would have made both of its exercise's.
    clients = Clients(drafts(info)[:1], usage={SECOND: Usage(1000, 1000)})
    argv = [*args(report=tmp_path / "r.json", per_theme=1), "--max-usd", "0.01", "--second-checker", SECOND]
    ran = await command(capsys, argv, settings(dsn_of(pool)), clients)
    assert ran.code == 3
    _run_client, second = clients.built
    assert len(second.calls) == 1
    last = ran.err.splitlines()[-1]
    assert SECOND in last and "limit" in last and "same command" in last
    assert await rows(pool, "select id from coach.recheck") == []


@pytest.mark.parametrize(
    ("limit", "used", "calls"),
    [("17550", Usage(1000, 500), 1), ("16000", Usage(1000, 500), 0), ("44000", Usage(4000, 1000), 0)],
    ids=["some", "none", "below"],
)
async def test_the_second_checker_gets_what_is_left_of_the_tokens(pool, info, tmp_path, capsys, limit, used, calls):
    # The run's nine calls each start with their reserve under the limit and use 13500 tokens (1500 each), or 45000
    # (5000 each, more than a check's reserve). The second checker has 4050 tokens left, 2500, or less than none. A
    # solve keeps 4000 free and its calls use 150, so it makes one call, or none, and stops; with a limit of its own
    # it would have made both of its exercise's.
    clients = Clients(drafts(info)[:1], usage={MODEL: used})
    argv = [*args(report=tmp_path / "r.json", per_theme=1), "--max-tokens", limit, "--second-checker", SECOND]
    ran = await command(capsys, argv, settings(dsn_of(pool)), clients)
    assert ran.code == 3
    run_client, second = clients.built
    assert len(run_client.calls) == CALLS and len(second.calls) == calls
    assert NO_LIMIT not in ran.err  # a token limit alone is a limit
    last = ran.err.splitlines()[-1]
    assert last.startswith(f"the second checker {SECOND} stopped at the limit of {limit} tokens that --max-tokens set;")
    assert await rows(pool, "select id from coach.recheck") == []


async def test_a_run_that_stopped_has_no_second_check(pool, info, tmp_path, capsys):
    clients = Clients([AiOutOfQuota("the quota is used up")])
    argv = [*args(report=tmp_path / "r.json", per_theme=1), "--second-checker", SECOND]
    ran = await command(capsys, argv, settings(dsn_of(pool)), clients)
    assert ran.code == 3 and len(clients.built) == 1


async def test_a_second_checker_that_checked_the_run_before_is_refused_and_the_run_reported(
    pool, info, tmp_path, capsys
):
    path = tmp_path / "report.json"
    earlier = await command(
        capsys,
        args(report=path, per_theme=1),
        settings(dsn_of(pool), COACH_AI_CHECKER_MODEL=SECOND),
        Clients(drafts(info)[:1]),
    )
    assert earlier.code == 0, earlier.err  # the run was checked by SECOND then
    path.unlink()
    clients = Clients()
    ran = await command(
        capsys, [*args(report=path, per_theme=1), "--second-checker", SECOND], settings(dsn_of(pool)), clients
    )
    assert ran.code == 2
    last = ran.err.splitlines()[-1]
    assert last.startswith(f"the second checker {SECOND} cannot check this run") and "wrote or checked" in last
    assert clients.steps() == [] and [client.closed for client in clients.built] == [True, True]
    assert report_at(path)["themes"][0]["accepted"] == 1


@pytest.mark.parametrize(
    "failure, code, named",
    [
        (AiOutOfQuota("the quota is used up"), 3, "no quota left"),
        (AiError("InternalServerError 500", retryable=True), 1, "InternalServerError 500"),
    ],
    ids=["quota", "error"],
)
async def test_a_second_checker_that_openai_stops_or_fails_still_reports_the_run(
    pool, info, tmp_path, capsys, failure, code, named
):
    path = tmp_path / "report.json"
    clients = Clients(drafts(info)[:1], failing={SECOND: failure})
    argv = [*args(report=path, per_theme=1), "--second-checker", SECOND]
    ran = await command(capsys, argv, settings(dsn_of(pool)), clients)
    assert ran.code == code
    last = ran.err.splitlines()[-1]
    assert last.startswith(f"the second checker {SECOND} ") and named in last and "same command" in last
    assert "Traceback" not in ran.err
    assert report_at(path)["themes"][0]["accepted"] == 1  # the run's own work is reported
    assert [client.closed for client in clients.built] == [True, True]
    assert await rows(pool, "select id from coach.recheck") == []


# A spend that cannot be stored


async def test_a_spend_that_cannot_be_stored_is_logged_with_its_cost_and_ends_the_command(
    pool, info, tmp_path, capsys, caplog, monkeypatch, opened
):
    caplog.set_level(logging.INFO, logger=LOGGER)

    async def broken(*args: Any) -> None:
        raise RuntimeError("the database went away")

    monkeypatch.setattr(pilot, "record_spend", broken)
    clients = Clients(drafts(info)[:1])
    path = tmp_path / "report.json"
    with pytest.raises(RuntimeError, match="went away"):
        await command(capsys, args(report=path, per_theme=1), settings(dsn_of(pool)), clients)
    [logged] = [record for record in caplog.records if record.name == LOGGER and record.levelno >= logging.ERROR]
    cost = cost_usd(USAGE, MODEL)
    assert logged.getMessage() == f"run {RUN}: a write call to {MODEL} cost {cost} USD, which could not be stored"
    assert logged.exc_info is not None
    assert [client.closed for client in clients.built] == [True] and [each.closed for each in opened] == [True]
    assert not path.exists()  # an error the command does not know ends it without a report


# Secrets


async def test_nothing_printed_holds_the_key_or_the_connection_string(
    pool, info, tmp_path, monkeypatch, capsys, caplog
):
    caplog.set_level(logging.INFO)  # every logger's lines, as the command line shows them on stderr
    monkeypatch.chdir(tmp_path)  # where a report written by mistake would be found
    dsn = dsn_of(pool)
    first, second, third, fourth, *_ = drafts(info)
    finished = [*args(run="done"), "--second-checker", SECOND]
    limited = [*args(run="limit"), "--parallel", "1", "--max-usd", "0.01"]
    cases: list[tuple[list[str], dict[str, str], Any]] = [
        (finished, settings(dsn), Clients([first, second])),  # exit 0
        (limited, settings(dsn), Clients([third, fourth])),  # exit 3, at the limit
        (args(run="quota", per_theme=1), settings(dsn), Clients([AiOutOfQuota("no quota")])),  # exit 3, the quota
        (args(run="error", per_theme=1), settings(dsn), Clients([AiError("APIConnectionError", retryable=True)])),
        (["--themes", "zz-no-such-theme", "--per-theme", "1"], settings(dsn), Clients()),  # the plan refused
        (args(), settings(REMOTE), never),
        (args(), settings("postgresql://u:s3cret-pw@[db.example.invalid/postgres"), never),
        (args(), settings(dsn, COACH_AI_CHECKER_MODEL="new-model"), never),
        (args(), settings(dsn, COACH_OPENAI_CONTENT_KEY=""), never),
    ]
    said: list[str] = []
    codes: list[int] = []
    for argv, env, clients in cases:
        ran = await command(capsys, argv, env, clients)
        codes.append(ran.code)
        said += [ran.out, ran.err]
    assert codes == [0, 3, 3, 1, 2, 2, 1, 2, 1]
    reports = sorted(path.name for path in tmp_path.glob("*.json"))
    assert reports == ["pilot-done.json", "pilot-error.json", "pilot-limit.json", "pilot-quota.json"]
    said += [(tmp_path / name).read_text(encoding="utf-8") for name in reports]
    assert f"run done, theme {THEME}: " in caplog.text  # the log lines are among what is searched
    said.append(caplog.text)
    for secret in (KEY, PASSWORD, dsn, REMOTE, TOKEN):
        assert not any(secret in text for text in said), secret
