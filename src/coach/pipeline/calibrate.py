"""The calibration of a checker model: can it take the place of the one that checks today, check by check? It runs the
paid checks (sense, solve, pairwise, explain, safety) with the model over two labelled sets read from the database and
compares its verdicts with what is known of them:

- good: hand-checked exercises of the stock (those a content load stored, live), a few of each level in turn, picked
  by a fixed seed, so that two calibrations ask about the same ones. Every check should pass each of them.
- bad: every stored draft that a paid check failed, asked again of that check alone, which should fail it again; and
  every exercise the pipeline stored that is hidden now, as only a person hides one, asked of every check, some of
  which should fail it. A draft failed by a refusal, or by the free checks, says nothing of a model's judgement and is
  left out.

The two sets are asked about in turn, a good one and a bad one, so that a calibration stopped at its limit still has
both. A check that cannot run on an item (its theme has no notes that hold its mistakes, its own topic is not stored)
is counted as not run, with its reason.

``python -m coach.pipeline.calibrate --checker MODEL [--good N] [--max-tokens N] [--allow-remote]`` (``main``) runs it
on the database ``COACH_DATABASE_URL`` names, through an OpenAI client whose every step asks MODEL, read from the
process environment over a ``.env`` in the working directory. It spends real tokens, and it writes nothing but the
spend of its calls, under the run name ``RUN``."""

import argparse
import asyncio
import os
import random
import re
import sys
from collections import deque
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from psycopg.conninfo import conninfo_to_dict

from coach.ai.api import Ai, AiError, AiOutOfQuota, AiRefused, Usage
from coach.ai.meter import RESERVE, BudgetReached, Meter, Spend
from coach.ai.openai_client import OpenAiClient
from coach.ai.prices import PRICES
from coach.content.languages import ENGLISH
from coach.content.load import LOCAL_HOSTS
from coach.content.model import Content, Exercise
from coach.content.topics import OwnTopic, is_topic_interest
from coach.engine.levels import Level
from coach.pipeline.candidate import CandidateDraft, OptionDraft
from coach.pipeline.checks import Verdict, blind_solve, explanations, pairwise, safety, sense
from coach.pipeline.orders import Order
from coach.pipeline.writer import REFUSED
from coach.settings import Settings, SettingsError, read_env_file
from coach.store.calibrate import StockRow, failed_drafts, hidden_pipeline_ids, own_topics, stock_rows
from coach.store.content import get_exercise, load_course
from coach.store.db import Conn, Pool, open_pool
from coach.store.pipeline import record_spend

RUN = "calibrate"  # the run name its spend is stored under
CHECKS = ("sense", "solve", "pairwise", "explain", "safety")  # the paid checks, in the order an attempt runs them
GOOD = 20  # (default) the stock exercises asked about
PICK_SEED = 1210  # the fixed seed the stock exercises are picked by
HIDDEN = "hidden by hand"
EVERY_CHECK = "every check"  # the check a disagreement names when a hidden exercise passed every check that ran


@dataclass(frozen=True)
class Item:
    """An exercise or a draft the model is asked about, with what is known of it."""

    label: str  # how the output names it: the exercise's key, or "draft <order id>.<attempt number>"
    good: bool  # a stock exercise, which every check should pass
    order: Order
    draft: CandidateDraft
    checks: tuple[str, ...]  # the checks it is asked of
    failed: str | None = None  # a bad draft: the check whose stored verdict failed it; None otherwise
    stored: str = ""  # that verdict's detail


@dataclass(frozen=True)
class Outcome:
    """What one check found on one item, or why it could not run."""

    item: Item
    check: str
    verdict: Verdict | None  # None when the check could not run on the item
    unrun: str = ""  # why it could not


@dataclass(frozen=True)
class Calibration:
    model: str
    items: tuple[Item, ...]  # every item of the two sets, asked about or not
    outcomes: tuple[Outcome, ...]  # in the order they came
    stop: str | None = None  # why it ended before the last item: the line that says so; None when it went through


async def labelled_sets(conn: Conn, good: int) -> list[Item]:
    """The two sets the module's docstring describes, a good item and a bad one in turn, then the rest of the longer
    set. The good ones: ``good`` live exercises of the stock, picked level after level from A0 up, one at a time, each
    level's in an order ``PICK_SEED`` and the level mix, until ``good`` are picked or none is left."""
    stock = await stock_rows(conn)
    picked = [await get_exercise(conn, row.id) for row in _picked(stock, good)]
    drafts = [draft for draft in await failed_drafts(conn) if _failed_verdict(draft.verdicts) is not None]
    hidden = [await get_exercise(conn, exercise_id) for exercise_id in await hidden_pipeline_ids(conn)]
    interests = [*(e.interest for e in [*picked, *hidden]), *(d.order.interest for d in drafts)]
    topics = await own_topics(conn, [interest for interest in interests if is_topic_interest(interest)])
    good_items = [_exercise_item(exercise, topics, good=True) for exercise in picked]
    bad_items = []
    for draft in drafts:
        failed = _failed_verdict(draft.verdicts)
        assert failed is not None, "kept above for its failed verdict"
        bad_items.append(
            Item(
                f"draft {draft.order_id}.{draft.number}",
                False,
                _with_topic(draft.order, topics),
                draft.draft,
                (failed["check"],),
                failed["check"],
                failed["detail"],
            )
        )
    bad_items += [_exercise_item(exercise, topics, good=False) for exercise in hidden]
    return _alternate(good_items, bad_items)


async def calibrate(ai: Ai, items: Sequence[Item], content: Content, model: str) -> Calibration:
    """Ask ``ai`` each check of each item, in turn. A refusal is a failed verdict with the detail ``REFUSED``, as in a
    run; a check that cannot run on the item (a ValueError before its call) is an outcome with no verdict. The
    calibration stops at the first ``BudgetReached``, ``AiOutOfQuota`` or other ``AiError``, with what it found so far
    and the line that says why; the item it stopped in keeps the outcomes it had."""
    outcomes: list[Outcome] = []
    for item in items:
        for check in item.checks:
            try:
                verdict = await _check(ai, check, item, content)
            except AiRefused as refusal:
                verdict = Verdict(check, False, REFUSED, refusal.usage if refusal.usage is not None else Usage())
            except ValueError as unrun:
                outcomes.append(Outcome(item, check, None, " ".join(str(unrun).split())))
                continue
            except BudgetReached as reached:
                return Calibration(model, tuple(items), tuple(outcomes), f"stopped before the end, as {reached}")
            except AiOutOfQuota:
                stop = "stopped before the end, as OpenAI says the account or project has no quota left"
                return Calibration(model, tuple(items), tuple(outcomes), stop)
            except AiError as error:  # its text names no secret: the adapter sees to that
                return Calibration(model, tuple(items), tuple(outcomes), f"ended on an error from OpenAI: {error}")
            outcomes.append(Outcome(item, check, verdict))
    return Calibration(model, tuple(items), tuple(outcomes))


@dataclass(frozen=True)
class CheckLine:
    """What one check found over both sets."""

    check: str
    good_passed: int
    good_asked: int  # the good items it ran on
    bad_caught: int
    bad_asked: int  # the drafts it failed before, that it ran on
    unrun: int  # the items it could not run on
    tokens: int  # input and output, of every call it made


@dataclass(frozen=True)
class Disagreement:
    good: bool
    label: str
    check: str
    why: str  # the model's reason, or what the stored verdict said


def check_lines(calibration: Calibration) -> list[CheckLine]:
    """A line for each check of ``CHECKS``: its good items passed of those it ran on, the drafts it caught again of
    those it failed before and ran on now, the items it could not run on, and its tokens."""
    lines = []
    for check in CHECKS:
        mine = [outcome for outcome in calibration.outcomes if outcome.check == check]
        ran = [outcome for outcome in mine if outcome.verdict is not None]
        good = [outcome.verdict for outcome in ran if outcome.item.good and outcome.verdict is not None]
        bad = [outcome.verdict for outcome in ran if outcome.item.failed == check and outcome.verdict is not None]
        lines.append(
            CheckLine(
                check,
                sum(verdict.passed for verdict in good),
                len(good),
                sum(not verdict.passed for verdict in bad),
                len(bad),
                len(mine) - len(ran),
                sum(
                    outcome.verdict.usage.input_tokens + outcome.verdict.usage.output_tokens
                    for outcome in ran
                    if outcome.verdict is not None
                ),
            )
        )
    return lines


def hidden_caught(calibration: Calibration) -> tuple[int, int]:
    """Of the hidden exercises some check ran on, how many some check failed, and how many there are."""
    found: dict[str, bool] = {}
    for outcome in calibration.outcomes:
        if _hidden(outcome.item) and outcome.verdict is not None:
            label = outcome.item.label
            found[label] = found.get(label, False) or not outcome.verdict.passed
    return sum(found.values()), len(found)


def disagreements(calibration: Calibration) -> list[Disagreement]:
    """Each verdict of the model that is not the one known: a good item a check failed, with the model's reason; a
    draft its check now passes, with what the stored verdict said; a hidden exercise every check that ran passed. In
    the order the items were asked about."""
    hidden_passed: dict[str, bool] = {}  # a hidden exercise -> whether every check that ran passed it
    for outcome in calibration.outcomes:
        if _hidden(outcome.item) and outcome.verdict is not None:
            label = outcome.item.label
            hidden_passed[label] = hidden_passed.get(label, True) and outcome.verdict.passed
    found: list[Disagreement] = []
    for outcome in calibration.outcomes:
        item, verdict = outcome.item, outcome.verdict
        if verdict is None:
            continue
        if item.good and not verdict.passed:
            found.append(Disagreement(True, item.label, outcome.check, verdict.detail))
        elif item.failed is not None and verdict.passed:
            found.append(Disagreement(False, item.label, outcome.check, f"passed; the stored verdict: {item.stored}"))
        elif _hidden(item) and hidden_passed.pop(item.label, False):  # once, where it was first asked about
            found.append(Disagreement(False, item.label, EVERY_CHECK, f"{HIDDEN}, passed every check that ran"))
    return found


def _hidden(item: Item) -> bool:
    """Whether ``item`` is an exercise hidden by hand: neither good nor a draft a check failed."""
    return not item.good and item.failed is None


def render(calibration: Calibration) -> str:
    """The calibration as a person reads it in a terminal, to decide check by check whether the model can take the
    place of the one that checks today: the sets, a table of the checks, the hidden exercises caught, then every
    disagreement and every check that could not run."""
    items = calibration.items
    good = sum(item.good for item in items)
    drafts = sum(item.failed is not None for item in items)
    hidden = len(items) - good - drafts
    out = [
        f"Calibration of the checks on {calibration.model}, against what is known of each exercise",
        f"Good: {good} hand-checked stock exercises, which every check should pass.",
        (
            f"Bad: {drafts} drafts a check failed, each asked again of that check, which should fail it; and {hidden}"
            f" pipeline exercises {HIDDEN}, asked of every check, some of which should fail each."
        ),
        "",
    ]
    rows = [
        [
            line.check,
            f"{line.good_passed}/{line.good_asked}",
            f"{line.bad_caught}/{line.bad_asked}",
            str(line.unrun),
            str(line.tokens),
        ]
        for line in check_lines(calibration)
    ]
    out += _table(["check", "good passed", "bad caught", "not run", "tokens"], rows, "<>>>>")
    caught, asked = hidden_caught(calibration)
    out += [f"{HIDDEN}: caught by some check {caught}/{asked}", ""]
    found = disagreements(calibration)
    out.append(f"Disagreements: {len(found)}" if found else "Disagreements: none")
    out += _table(
        ["", "", "", ""],
        [["good" if each.good else "bad", each.label, each.check, each.why] for each in found],
        "<<<<",
    )[1:]
    unrun = [outcome for outcome in calibration.outcomes if outcome.verdict is None]
    if unrun:
        out += ["", f"Not run: {len(unrun)}"]
        out += _table(["", "", ""], [[o.item.label, o.check, o.unrun] for o in unrun], "<<<")[1:]
    if calibration.stop is not None:
        out += ["", f"The calibration {calibration.stop}. The items after that point were not asked about."]
    return "\n".join(out) + "\n"


async def _check(ai: Ai, check: str, item: Item, content: Content) -> Verdict:
    """The verdict of ``check`` on ``item``, with seeds drawn from its label. Raises ValueError, before any call, when
    the check cannot run on it."""
    order, draft = item.order, item.draft
    texts = [option.text for option in draft.options]
    right = [index for index, option in enumerate(draft.options) if option.right]
    if len(right) != 1:
        raise ValueError(f"it has {len(right)} options marked right, not one")
    seeds = random.Random(f"{RUN}:{item.label}")
    if check == "sense":
        return await sense(ai, order, draft)
    if check == "solve":
        return await blind_solve(ai, order.kind, draft.sentence, texts, right[0], seeds.getrandbits(64))
    if check == "pairwise":
        wrong = [text for index, text in enumerate(texts) if index != right[0]]
        return await pairwise(ai, order.kind, draft.sentence, texts[right[0]], wrong, seeds.getrandbits(64))
    if check == "explain":
        info = content.themes.get(order.theme_id)
        if info is None:
            raise ValueError(f"the content holds no theme {order.theme_id!r}")
        return await explanations(ai, order, draft, info)
    if check == "safety":
        return await safety(ai, order, draft)
    raise ValueError(f"no check is called {check!r}")


def _picked(stock: Sequence[StockRow], good: int) -> list[StockRow]:
    """``good`` rows of ``stock``, level after level from the lowest, one at a time; each level's rows in the order
    ``Random`` mixes them into by ``PICK_SEED`` and the level, from their order by key."""
    by_level: dict[Level, list[StockRow]] = {}
    for row in sorted(stock, key=lambda row: row.key):
        by_level.setdefault(row.level, []).append(row)
    queues = []
    for level in sorted(by_level):
        rows = by_level[level]
        random.Random(f"{PICK_SEED}:{level.label}").shuffle(rows)
        queues.append(deque(rows))
    picked: list[StockRow] = []
    while len(picked) < good and any(queues):
        for queue in queues:
            if queue and len(picked) < good:
                picked.append(queue.popleft())
    return picked


def _failed_verdict(verdicts: Sequence[Mapping[str, Any]]) -> Mapping[str, Any] | None:
    """The stored verdict that failed an attempt, ``{check, passed, detail}``: the last that did not pass; None when
    none failed, or the one that failed was a refusal, which judged nothing, or is no check of ``CHECKS``."""
    failed = [verdict for verdict in verdicts if not verdict["passed"]]
    if not failed or failed[-1]["detail"] == REFUSED or failed[-1]["check"] not in CHECKS:
        return None
    return failed[-1]


def _exercise_item(exercise: Exercise, topics: Mapping[str, OwnTopic], *, good: bool) -> Item:
    """A stored exercise as an item asked of every check: the order it answers, and its options as the draft's."""
    order = Order(
        exercise.theme_id,
        exercise.kind,
        exercise.interest,
        len(exercise.options),
        tuple(option.tag for option in exercise.options if option.tag is not None),
        exercise.contrast,
    )
    draft = CandidateDraft(
        sentence=exercise.sentence,
        full_sentence=exercise.full_sentence,
        options=[
            OptionDraft(text=o.text, right=o.right, tag=o.tag, why_ru=o.why_ru, why_en=o.why_en)
            for o in exercise.options
        ],
        translation_ru=exercise.translation_ru,
        gloss=exercise.gloss,
    )
    return Item(exercise.key, good, _with_topic(order, topics), draft, CHECKS)


def _with_topic(order: Order, topics: Mapping[str, OwnTopic]) -> Order:
    """``order`` with the own topic its interest is the key of, when the store holds it."""
    topic = topics.get(order.interest)
    return order if topic is None else replace(order, topic=topic)


def _alternate(first: Sequence[Item], second: Sequence[Item]) -> list[Item]:
    """The items of ``first`` and ``second`` in turn, then the rest of the longer."""
    mixed: list[Item] = []
    for number in range(max(len(first), len(second))):
        mixed += [*first[number : number + 1], *second[number : number + 1]]
    return mixed


def _table(header: Sequence[str], rows: Sequence[Sequence[str]], aligns: str) -> list[str]:
    """``header`` over ``rows`` in columns two spaces apart, each aligned as ``aligns`` says ("<" left, ">" right),
    indented by two spaces; no line ends in a space."""
    widths = [max(len(cell) for cell in column) for column in zip(header, *rows, strict=True)]
    return [
        "  "
        + "  ".join(f"{cell:{align}{width}}" for cell, align, width in zip(row, aligns, widths, strict=True)).rstrip()
        for row in (header, *rows)
    ]


# The command

ENV_FILE = Path(".env")
NO_LIMIT = "no --max-tokens: only the OpenAI project's own limit stops this calibration"
EXIT_FAILED = 1  # a setting is missing, or OpenAI answered with an error that is no stop
EXIT_REFUSED = 2  # what was asked cannot be carried out, and nothing was asked of OpenAI
EXIT_STOPPED = 3  # --max-tokens or OpenAI's quota stopped it
_WHOLE = re.compile(r"[0-9]+")


def main(argv: list[str], *, env: Mapping[str, str] | None = None, client: Callable[..., Ai] | None = None) -> int:
    """The command of the module's docstring; returns its exit code: 0 when every item was asked about,
    ``EXIT_STOPPED`` when ``--max-tokens`` or OpenAI's quota stopped it, ``EXIT_FAILED`` for a missing setting or
    another error from OpenAI, ``EXIT_REFUSED`` for what cannot be carried out (and argparse's own refusals, a missing
    ``--checker`` among them). Once it has begun, what it found is printed on stdout however it ended.

    Before it connects to anything it refuses, each with one line on stderr: settings it cannot read, a database on
    another machine without ``--allow-remote``, no content key, and a model without a price in ``PRICES``. Without
    ``--max-tokens`` it says on stderr that only the OpenAI project's own limit stops it.

    ``env`` given: the settings come from it alone, and no ``.env`` is opened. ``client`` builds the OpenAI client,
    called as ``OpenAiClient`` (the default) is, with the content key and MODEL as both the writer and the checker
    model; a test's fake takes its place."""
    args = _parser().parse_args(argv)
    if env is None:
        env = {**(read_env_file(ENV_FILE) if ENV_FILE.exists() else {}), **os.environ}
    try:
        settings = Settings.from_env(env)
    except SettingsError as error:  # it names the variable, never its value
        return _end(EXIT_FAILED, str(error))
    host = conninfo_to_dict(settings.database_url).get("host")
    if host not in LOCAL_HOSTS and not args.allow_remote:
        return _end(EXIT_REFUSED, f"refusing to calibrate on the database at {host}: pass --allow-remote")
    key = settings.openai_content_key
    if key is None:
        return _end(EXIT_FAILED, "COACH_OPENAI_CONTENT_KEY is not set: the calibration spends from the content key")
    model: str = args.checker
    if model not in PRICES:
        return _end(EXIT_REFUSED, f"--checker {model} has no price: add its list price to src/coach/ai/prices.py")
    if args.max_tokens is None:
        print(NO_LIMIT, file=sys.stderr)
    make = OpenAiClient if client is None else client
    return asyncio.run(_command(settings.database_url, key, make, model, args.good, args.max_tokens))


async def _command(dsn: str, key: str, make: Callable[..., Ai], model: str, good: int, max_tokens: int | None) -> int:
    """Read the two sets, ask the model about them behind a ``Meter`` that stores each call's spend under ``RUN`` and
    keeps ``RESERVE`` free under ``max_tokens``, so that it starts no call that could cross it; print what it found
    and return the exit code. The client and the pool are closed on every way out."""
    pool = await open_pool(dsn)
    try:
        async with pool.connection() as conn:
            content = await load_course(conn, ENGLISH)
            items = await labelled_sets(conn, good)
        built = make(key, writer_model=model, checker_model=model)
        try:
            meter = Meter(built, None, _recorder(pool), max_tokens, reserve=RESERVE)
            calibration = await calibrate(meter, items, content, model)
        finally:
            aclose = getattr(built, "aclose", None)
            if aclose is not None:
                await aclose()
    finally:
        await pool.close()
    print(render(calibration), end="")
    if calibration.stop is None:
        return 0
    if calibration.stop.startswith("ended on an error"):
        return _end(EXIT_FAILED, f"the calibration {calibration.stop}")
    return _end(EXIT_STOPPED, f"the calibration {calibration.stop}")


def _recorder(pool: Pool) -> Callable[[Spend], Awaitable[None]]:
    """The meter's ``on_spend``: each call's spend stored under ``RUN``, in a short transaction of its own."""

    async def record(spend: Spend) -> None:
        async with pool.connection() as conn:
            await record_spend(conn, RUN, spend, datetime.now(UTC))

    return record


def _end(code: int, line: str) -> int:
    print(line, file=sys.stderr)
    return code


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m coach.pipeline.calibrate",
        description="Ask a checker model the paid checks over known good and bad exercises, and compare.",
    )
    parser.add_argument("--checker", required=True, metavar="MODEL", help="the model every check asks")
    parser.add_argument(
        "--good",
        type=_count,
        default=GOOD,
        metavar="N",
        help="the hand-checked stock exercises asked about (default %(default)s)",
    )
    parser.add_argument(
        "--max-tokens",
        type=_tokens,
        metavar="N",
        help="start no call that could take the calls past N tokens, input and output (default: no limit)",
    )
    parser.add_argument("--allow-remote", action="store_true", help="allow a database host other than this machine")
    return parser


def _count(text: str) -> int:
    """``--good``: a whole number, 0 or more."""
    if _WHOLE.fullmatch(text) is None:
        raise argparse.ArgumentTypeError(f"a whole number, 0 or more, is needed, not {text!r}")
    return int(text)


def _tokens(text: str) -> int:
    """``--max-tokens``: a positive whole number of tokens."""
    if _WHOLE.fullmatch(text) is None or int(text) <= 0:
        raise argparse.ArgumentTypeError(f"a positive whole number of tokens, such as 200000, is needed, not {text!r}")
    return int(text)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
