"""The pilot run: the pipeline driven for a list of themes, one theme after another. A theme's writer notes are first
settled, with no human step: drafted when it has none or when a load has since taken away a tag they name, audited,
revised from the audit's doubts, and stored without the mistakes the audit still doubts (``settle_notes``). Then the
run's orders on it are planned, once, and every open one is written and checked, a few side by side, each accepted
exercise joining the stock as it is accepted.

Everything is stored as it happens: a theme's settled notes with their doubts, the orders, each attempt as it ends, each
exercise with its order's closing. So a run can be stopped at any moment, by its own limit, by OpenAI's quota or by a
crash, and running the same plan again goes on from what was stored without paying again for what was stored; the
calls of a theme's notes that were cut off before the notes were stored are paid again. No database connection is held
while an AI call is awaited.

``second_check`` then has a second model blind-solve every exercise the run accepted, each verdict stored as it comes,
so that it too stops and goes on as a run does.

``python -m coach.pipeline.pilot --themes ID[,ID...] --per-theme N [--max-usd X] [--max-tokens N] [--run NAME]
[--interests I[,I...]] [--notes-only] [--parallel N] [--write-effort EFFORT] [--second-checker MODEL] [--report PATH]
[--allow-remote]`` (``main``) carries out such a plan on the database ``COACH_DATABASE_URL`` names, through the OpenAI
clients its settings name, read from the process environment over a ``.env`` in the working directory: the one place
where real money is spent. Every call's cost is stored under the run's name, and the report is printed and written as
JSON at the end when the run finished, stopped or ended on an error from OpenAI, or when the second checker was refused
once the run had finished. A plan the run cannot carry out ends the command with one line and no report; any other
error ends it with its traceback and no report."""

import argparse
import asyncio
import json
import logging
import os
import random
import re
import sys
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from contextlib import AsyncExitStack
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from functools import partial
from pathlib import Path
from typing import Any

from psycopg.conninfo import conninfo_to_dict

from coach.ai.api import Ai, AiError, AiOutOfQuota, AiRefused, Step
from coach.ai.meter import RESERVE, TOKENS, USD, BudgetReached, Meter, Spend
from coach.ai.openai_client import EFFORT, EFFORTS, OpenAiClient
from coach.ai.prices import PRICES
from coach.content.languages import ENGLISH
from coach.content.load import LOCAL_HOSTS
from coach.content.model import INTERESTS, Content, Exercise, ExerciseKind, WriterNotes
from coach.pipeline.candidate import CandidateDraft, stock_key, stock_text, to_exercise
from coach.pipeline.checks import blind_solve
from coach.pipeline.notes import DraftError, doubted_tags, draft_notes
from coach.pipeline.orders import plan_orders
from coach.pipeline.report import build_report, render_text, to_json
from coach.pipeline.run import Attempt, Lesson, fulfil, lesson
from coach.pipeline.settle import AUDIT_REFUSED, UNSETTLED, Settled, settle_notes
from coach.pipeline.writer import REFUSED, UNFIT, notes_serving
from coach.settings import Settings, SettingsError, read_env_file
from coach.store.content import get_exercise, load_course
from coach.store.db import Pool, open_pool
from coach.store.night import NIGHT_PREFIX
from coach.store.notes import NotesError, audit_pending, store_settled, usable_tags
from coach.store.pipeline import (
    OWN_STEPS,
    SOLVE_RECHECK,
    StoredOrder,
    add_exercise,
    awaiting_recheck,
    close_order,
    last_attempt,
    open_orders,
    record_attempt,
    record_recheck,
    record_spend,
    run_orders,
    spend_models,
    stocked_exercises,
)

log = logging.getLogger(__name__)

FINISHED = "finished"
BUDGET = "budget"  # the run's own limit was reached
QUOTA = "quota"  # OpenAI answered that the account or project has no quota left
_STOPPED = {BUDGET: "the run's own limit is reached", QUOTA: "OpenAI says the account or project has no quota left"}
AVOID_MOST = 40  # (default) the most exercises in stock an order's writer is shown, to repeat none of them


@dataclass(frozen=True)
class PilotPlan:
    run: str  # the run's name: orders, attempts and spend are filed under it (see ``check_run_name``)
    themes: tuple[str, ...]
    per_theme: int  # orders planned for each theme
    interests: tuple[str, ...] = ("general",)
    parallel: int = 4  # (default) orders written at the same time
    notes_only: bool = False  # settle the notes, write nothing
    seed: int = 1


class PlanError(ValueError):
    """A run or a second check that cannot be carried out as it was asked for, refused before any call; the message
    says why."""


_RUN_NAME = re.compile(r"[a-z0-9-]{1,30}")


def check_run_name(run: str) -> str:
    """``run`` when it can name a run: 1 to 30 lowercase letters, digits and hyphens, since it becomes part of the key
    of every exercise the run stores (``ai-<run>-<order id>``), and not beginning with ``NIGHT_PREFIX``, since the
    nights' runs are named so and read their spend back by name. Raises PlanError for any other name."""
    if _RUN_NAME.fullmatch(run) is None:
        raise PlanError(f"a run's name is 1 to 30 lowercase letters, digits and hyphens, not {run!r}")
    if run.startswith(NIGHT_PREFIX):
        raise PlanError(f"a run's name may not begin with {NIGHT_PREFIX!r}, which names the nights' runs: {run!r}")
    return run


async def run_pilot(pool: Pool, ai: Ai, plan: PilotPlan, clock: Callable[[], datetime]) -> str:
    """Carry out ``plan``, its themes one after another, and say how it ended: ``FINISHED``, or ``BUDGET`` or ``QUOTA``
    when ``BudgetReached`` or ``AiOutOfQuota`` stopped it. Each database write is stamped with ``clock()``.

    For each theme, in the plan's order:

    1. Notes. The theme's notes are settled (``settle_notes``: audited, revised from the audit's doubts and audited
       again, at most ``REVISIONS`` times, and a mistake the audit still doubts left out) and then stored with the
       doubts that stand, in one transaction (``store_settled``), before anything is written from them. The first of
       these cases that applies to the theme decides:

       - No notes, or notes that name a tag the theme may no longer use (``usable_tags``): they are drafted
         (``draft_notes``) and settled. Nothing is stored before they are settled, so the map gets only the new tags of
         the mistakes that stay.
       - Notes stored with no doubts at all, whose audit never ran (``audit_pending``): they are settled from a first
         audit.
       - Notes with a stored doubt about a mistake they still hold (``doubted_tags``), unless ``UNSETTLED`` is among
         their doubts: they are settled from the stored doubts, which take the place of the first audit. This is how
         notes stored before runs settled notes are settled, once.
       - Any other notes are used as they are, with no call.

       One info line says how many revisions were made, how many doubts were stored and which mistakes were left out.
       Each theme is settled from the content as the run's last store returned it, so a tag one theme has just added
       is a listed tag for the next. A theme whose notes cannot be had (``DraftError``, or ``NotesError`` when the map
       changed under the notes) is skipped, with one warning, and nothing of it is stored. An auditor that refuses ends
       the settling with ``AUDIT_REFUSED`` in place of the doubts: the notes are stored and used as they stand, with
       one warning.
    2. A theme whose stored doubts hold ``UNSETTLED`` (the audit doubts so many of its mistakes that too few would be
       left, so the notes were stored whole and are not used) is skipped, with one warning: no order is planned or
       written for it, and an open one is left as it is. Its notes are drafted again only once they name a tag the
       theme may no longer use.
    3. With ``notes_only``, the next theme.
    4. Orders. A run without orders on the theme plans ``per_theme`` of them and opens them; one that has them never
       plans them again.
    5. Writing. Every open order of the theme is fulfilled, at most ``parallel`` at a time, its attempts numbered on
       from those it has had, each stored as it ends (see ``_Writing``). An order continued from a stored attempt
       starts from that attempt's ``lesson``. An open order its theme's notes cannot serve (they were drafted or
       settled again since it was planned), and one whose last stored attempt is the writer's ``UNFIT`` (which an
       order is closed with, so only an order stored before that rule can be open after it), are closed as flagged
       without a call.

    ``BudgetReached`` or ``AiOutOfQuota`` ends the run quietly: no new order starts, the orders in flight finish or
    meet the same stop, what they finish is stored, and the first stop seen names the result. Any other exception ends
    the run by being raised, after the orders in flight have finished or failed: the first one an order raised, even
    when a stop was seen too; each later one is logged as a warning, by its class. What was stored stays, and running
    the same plan again goes on from it. A stop or an error while a theme's notes are being drafted or settled ends the
    run the same way, before anything of them is stored, so the next run starts that theme's notes again.

    Raises PlanError, a ValueError, before any call, for a plan that cannot be carried out: a run name that cannot be
    part of an exercise's key (``check_run_name``), a theme that is not a live theme, a negative ``per_theme``, a
    ``parallel`` below one, or no interests or one the coach does not know."""
    async with pool.connection() as conn:
        content = await load_course(conn, ENGLISH)
    _check(plan, content)
    pilot = _Pilot(pool, ai, plan, clock)
    for theme_id in plan.themes:
        try:
            noted = await pilot.notes(content, theme_id)
        except BudgetReached:
            return pilot.stopped(theme_id, BUDGET)
        except AiOutOfQuota:
            return pilot.stopped(theme_id, QUOTA)
        if noted is None:
            continue
        content = noted
        if UNSETTLED in content.themes[theme_id].doubts:
            pilot.say(
                logging.WARNING,
                theme_id,
                "no exercise is written from its notes: the audit still doubts too many of their mistakes, and they"
                " are drafted again only once a load takes away a tag they name",
            )
            continue
        if plan.notes_only:
            continue
        stop = await _Writing(pilot, content, theme_id).write()
        if stop is not None:
            return stop
    return FINISHED


async def second_check(pool: Pool, ai: Ai, run: str, model: str, clock: Callable[[], datetime]) -> str:
    """The second checker (§21: the pilot's sample is checked by a second model too, and the difference shows what the
    same model checking its own writing misses). Every exercise ``run`` accepted that has no re-check by ``model`` yet
    is solved blind (``blind_solve``) through ``ai``, a client whose checker model is ``model``: one exercise after
    another in id order, the options mixed by the exercise's id, each verdict stored as a re-check of kind
    ``SOLVE_RECHECK`` by ``model``, stamped with ``clock()``, as soon as it comes. A refusal is stored as a re-check
    that did not pass, with the detail ``REFUSED``. No database connection is held while a call is awaited.

    Returns ``FINISHED``, or ``BUDGET`` or ``QUOTA`` when ``BudgetReached`` or ``AiOutOfQuota`` stopped it: nothing is
    stored for the exercise whose solve was cut off, so running it again asks about that exercise and those after it,
    and never about one it has a verdict on. Any other exception is raised.

    Raises PlanError, a ValueError, before any call, when ``ai`` would ask another model than ``model``, and when
    ``model`` wrote or checked the run, which its spend shows in a step of ``OWN_STEPS``: a second opinion needs another
    model, and the report tells the second checker's spend from the run's by its model."""
    asked = ai.model_for(Step.SOLVE)
    if asked != model:
        raise PlanError(f"the second checker is to be {model!r}, but its client would ask {asked!r}")
    async with pool.connection() as conn:
        if model in await spend_models(conn, run, OWN_STEPS):
            raise PlanError(
                f"{model!r} wrote or checked the run {run!r}, so it cannot be its second checker:"
                " a second opinion needs a model the run did not use"
            )
        waiting = [await get_exercise(conn, i) for i in await awaiting_recheck(conn, run, model, SOLVE_RECHECK)]
    solved = 0
    for exercise in waiting:
        try:
            passed, detail = await _solved(ai, exercise)
        except BudgetReached:
            return _second_stopped(run, model, BUDGET)
        except AiOutOfQuota:
            return _second_stopped(run, model, QUOTA)
        async with pool.connection() as conn:
            await record_recheck(conn, exercise.id, model, SOLVE_RECHECK, passed, detail, clock())
        solved += passed
    log.info(
        "run %s: the second checker %s solved %d of the %d exercises asked about", run, model, solved, len(waiting)
    )
    return FINISHED


async def _solved(ai: Ai, exercise: Exercise) -> tuple[bool, str]:
    """Whether ``ai`` solves ``exercise`` blind, and why not: the failed solve's detail, or ``REFUSED``."""
    texts = [option.text for option in exercise.options]
    [right] = [index for index, option in enumerate(exercise.options) if option.right]
    try:
        verdict = await blind_solve(ai, exercise.kind, exercise.sentence, texts, right, exercise.id)
    except AiRefused:
        return False, REFUSED
    return verdict.passed, verdict.detail


def _second_stopped(run: str, model: str, stop: str) -> str:
    log.warning("run %s: the second checker %s stopped, as %s; running it again goes on", run, model, _STOPPED[stop])
    return stop


def _check(plan: PilotPlan, content: Content) -> None:
    """Raises PlanError for a plan that cannot be carried out on ``content`` (see ``run_pilot``)."""
    check_run_name(plan.run)
    unknown = [theme_id for theme_id in plan.themes if theme_id not in content.tmap.themes]
    if unknown:
        raise PlanError(f"not live themes: {', '.join(map(repr, unknown))}")
    if plan.per_theme < 0:
        raise PlanError(f"the number of orders for each theme must not be negative, and is {plan.per_theme}")
    if plan.parallel < 1:
        raise PlanError(f"at least one order must be written at a time, not {plan.parallel}")
    if not plan.interests:
        raise PlanError("orders need at least one interest")
    strange = [interest for interest in plan.interests if interest not in INTERESTS]
    if strange:
        raise PlanError(f"not interests the coach knows: {', '.join(map(repr, strange))}")


@dataclass(frozen=True)
class _Pilot:
    """What every step of a run uses."""

    pool: Pool
    ai: Ai
    plan: PilotPlan
    clock: Callable[[], datetime]

    def say(self, level: int, theme_id: str, message: str, *args: Any) -> None:
        """Log ``message`` under the run's name and the theme: never a prompt, a reply or a secret."""
        log.log(level, "run %s, theme %s: " + message, self.plan.run, theme_id, *args)

    def stopped(self, theme_id: str, stop: str) -> str:
        self.say(logging.WARNING, theme_id, "stopped, as %s; the same plan continues the run", _STOPPED[stop])
        return stop

    async def notes(self, content: Content, theme_id: str) -> Content | None:
        """The content with the theme's notes settled and stored (see ``run_pilot``, step 1); None when they cannot be
        had. ``BudgetReached`` and every ``AiError`` other than a refusal pass through, and nothing of the theme is
        stored then."""
        info = content.themes[theme_id]
        notes = info.notes
        if notes is None or _stale(content, theme_id, notes):
            if notes is not None:
                self.say(logging.INFO, theme_id, "its notes name a tag it may no longer use, so they are drafted again")
            try:
                drafted, new_tags = await draft_notes(self.ai, content, theme_id)
            except DraftError as error:
                self.say(logging.WARNING, theme_id, "skipped, as its notes cannot be had: %s", error)
                return None
            settled = await settle_notes(self.ai, content, theme_id, drafted, new_tags)
        else:
            async with self.pool.connection() as conn:
                pending = await audit_pending(conn, theme_id)
            if pending:  # stored, but their audit never was
                settled = await settle_notes(self.ai, content, theme_id, notes, {})
            elif doubted_tags(notes, info.doubts) and UNSETTLED not in info.doubts:
                settled = await settle_notes(self.ai, content, theme_id, notes, {}, info.doubts)
            else:
                return content
        return await self._store(theme_id, settled)

    async def _store(self, theme_id: str, settled: Settled) -> Content | None:
        """Store the theme's settled notes with their doubts, and return the content as stored; None, with a warning,
        when the map changed under the notes (``NotesError``) and they were not stored."""
        try:
            async with self.pool.connection() as conn:
                stored = await store_settled(
                    conn, theme_id, settled.notes, settled.new_tags, settled.doubts, self.clock()
                )
        except NotesError as error:
            self.say(logging.WARNING, theme_id, "skipped, as its notes cannot be had: %s", error)
            return None
        if AUDIT_REFUSED in settled.doubts:
            self.say(logging.WARNING, theme_id, "the auditor refused; a doubt says the notes were not audited")
        self.say(
            logging.INFO,
            theme_id,
            "notes settled and stored (revisions: %d, doubts stored: %d, mistakes left out: %s)",
            settled.revisions,
            len(settled.doubts),
            ", ".join(settled.dropped) or "none",
        )
        return stored


class _Writing:
    """The writing of the open orders of one theme, ``plan.parallel`` at a time: what they share, and how it ended.

    An attempt is stored as it ends, in its own transaction, so before the next attempt's writer call. An accepted one
    is stored in one transaction with what becomes of it: its exercise, keyed ``ai-<run>-<order id>`` and its options
    mixed by ``seed + order id``, joins the stock and the order is closed as done. The duplicate rule sees the
    ``stock_key`` of every exercise of the theme in stock and of those accepted earlier in this run. A draft that
    passed every check is claimed, its key looked up and taken in one step no other order can come between; when
    another order took it while this one was being checked, the attempt fails on ``duplicate``, is stored as any failed
    attempt is, and the order goes on to its next attempt. An order whose attempts have all failed is closed as
    flagged. An attempt the writer answered ``UNFIT`` is stored in one transaction with the order's closing as
    flagged, so that an unfit order is never continued.

    Each order's writer is shown the theme's exercises of the order's kind as written (``stock_text``), the newest
    first, those accepted earlier in this run being the newest, at most ``AVOID_MOST`` of them."""

    def __init__(self, pilot: _Pilot, content: Content, theme_id: str) -> None:
        """``content`` holds the theme's notes; its map's families are those of the exercises stored."""
        self.pilot = pilot
        self.theme_id = theme_id
        self.info = content.themes[theme_id]
        self.families = content.tmap.families
        self.taken: set[str] = set()  # the stock_key of every exercise of the theme, stored or accepted in this run
        self.written: dict[ExerciseKind, list[str]] = {}  # those exercises of each kind as written, the newest first
        self.stop: str | None = None
        self.error: Exception | None = None

    async def write(self) -> str | None:
        """Write the theme's open orders, planning them first when the run has none on it. Returns the stop that ended
        the writing, None when every order was written; raises the first error an order raised and logs each later
        one."""
        plan = self.pilot.plan
        async with self.pilot.pool.connection() as conn:
            stored = await run_orders(conn, plan.run, self.theme_id)
            if not stored:
                orders = plan_orders(self.info, plan.per_theme, plan.interests, plan.seed)
                stored = await open_orders(conn, plan.run, orders, self.pilot.clock())
                self.pilot.say(logging.INFO, self.theme_id, "%d orders planned", len(stored))
            stocked = await stocked_exercises(conn, self.theme_id)
        for each in stocked:
            self.taken.add(stock_key(each.kind, each.sentence, each.full_sentence))
            self.written.setdefault(each.kind, []).append(stock_text(each.kind, each.sentence, each.full_sentence))
        waiting = deque(order for order in stored if order.status == "open")
        writers = [self._writer(waiting) for _ in range(min(plan.parallel, len(waiting)))]
        await asyncio.gather(*writers, return_exceptions=True)  # each writer keeps its own error in self.error
        if self.error is not None:
            raise self.error
        return self.stop

    async def _writer(self, waiting: deque[StoredOrder]) -> None:
        """Fulfil the waiting orders one after another, until none waits or the writing has stopped or failed."""
        while waiting and self.stop is None and self.error is None:
            stored = waiting.popleft()
            try:
                await self._fulfil(stored)
            except BudgetReached:
                self._stopped(BUDGET)
            except AiOutOfQuota:
                self._stopped(QUOTA)
            except Exception as error:
                if self.error is None:
                    self.error = error
                else:  # only the first is raised; a later one is logged by its class: its message may hold a secret
                    self.pilot.say(
                        logging.WARNING,
                        self.theme_id,
                        "another order ended on an error too, %s; only the first error is raised",
                        type(error).__name__,
                    )
                raise

    def _stopped(self, stop: str) -> None:
        if self.stop is None:
            self.stop = self.pilot.stopped(self.theme_id, stop)

    async def _fulfil(self, stored: StoredOrder) -> None:
        pilot = self.pilot
        try:
            notes_serving(stored.order, self.info)
        except ValueError as unserved:
            async with pilot.pool.connection() as conn:
                await close_order(conn, stored.id, None)
            pilot.say(
                logging.WARNING, self.theme_id, "order %d closed as flagged without a call: %s", stored.id, unserved
            )
            return
        last = await self._last_attempt(stored)
        if last is not None and last.faults == (UNFIT,):
            async with pilot.pool.connection() as conn:
                await close_order(conn, stored.id, None)
            pilot.say(logging.INFO, self.theme_id, "order %d, answered unfit, closed as flagged", stored.id)
            return
        told = Lesson((), None) if last is None else lesson(stored.order, last)
        result = await fulfil(
            pilot.ai,
            stored.order,
            self.info,
            self.taken,
            _order_seed(pilot.plan.seed, stored.id),
            done=stored.attempts,
            avoid=tuple(self.written.get(stored.order.kind, ())[:AVOID_MOST]),
            feedback=told.feedback,
            previous=told.previous,
            claim=partial(self._claim, stored),
            on_attempt=partial(self._store, stored),
        )
        if result.unfit:  # closed with its attempt
            pilot.say(logging.INFO, self.theme_id, "order %d flagged: the writer answered unfit", stored.id)
        elif result.draft is None:
            async with pilot.pool.connection() as conn:
                await close_order(conn, stored.id, None)
            had = stored.attempts + len(result.attempts)
            pilot.say(logging.INFO, self.theme_id, "order %d flagged after %d failed attempts", stored.id, had)

    async def _last_attempt(self, stored: StoredOrder) -> Attempt | None:
        """The last stored attempt of ``stored``, whose ``lesson`` its first writer is told; None when it had none."""
        if not stored.attempts:
            return None
        async with self.pilot.pool.connection() as conn:
            return await last_attempt(conn, stored.id)

    def _claim(self, stored: StoredOrder, draft: CandidateDraft) -> bool:
        """Take the exercise of ``draft``, a draft of ``stored`` that passed every check, for this order: False when
        another order took it meanwhile. Synchronous, so that no other order comes between the look and the take."""
        kind = stored.order.kind
        key = stock_key(kind, draft.sentence, draft.full_sentence)
        if key in self.taken:
            self.pilot.say(
                logging.INFO, self.theme_id, "order %d: another order took its exercise meanwhile", stored.id
            )
            return False
        self.taken.add(key)
        self.written.setdefault(kind, []).insert(0, stock_text(kind, draft.sentence, draft.full_sentence))
        return True

    async def _store(self, stored: StoredOrder, attempt: Attempt) -> None:
        """Store ``attempt`` at its order, and with an accepted one what becomes of it (see the class)."""
        pilot, now = self.pilot, self.pilot.clock()
        if attempt.faults == (UNFIT,):
            async with pilot.pool.connection() as conn, conn.transaction():
                await record_attempt(conn, stored.id, attempt, now)
                await close_order(conn, stored.id, None)
            return
        if not attempt.accepted:
            async with pilot.pool.connection() as conn:
                await record_attempt(conn, stored.id, attempt, now)
            return
        assert attempt.draft is not None, "an accepted attempt has its draft"
        key = f"ai-{pilot.plan.run}-{stored.id}"
        exercise = to_exercise(stored.order, attempt.draft, self.info, key, pilot.plan.seed + stored.id)
        async with pilot.pool.connection() as conn, conn.transaction():
            await record_attempt(conn, stored.id, attempt, now)
            await close_order(conn, stored.id, await add_exercise(conn, exercise, self.families))
        pilot.say(logging.INFO, self.theme_id, "order %d done at attempt %d", stored.id, attempt.number)


def _stale(content: Content, theme_id: str, notes: WriterNotes) -> bool:
    """Whether ``notes`` name a tag the theme may no longer use: a load since they were stored retired, moved or
    removed it."""
    usable = usable_tags(content, theme_id)
    return any(mistake.tag not in usable for mistake in notes.mistakes)


def _order_seed(seed: int, order_id: int) -> int:
    """The seed ``fulfil`` mixes the options its checks show by, for the order ``order_id``: drawn from the plan's
    ``seed`` and the id alone, so a continued run, or a run of the same plan on a fresh database, shows the same."""
    return random.Random(f"{seed}:{order_id}").getrandbits(64)


# The command

ENV_FILE = Path(".env")
NO_LIMIT = "no --max-usd and no --max-tokens: only the OpenAI project's own limit stops this run"
PRICES_FILE = "src/coach/ai/prices.py"
EXIT_FAILED = 1  # a setting is missing, or OpenAI answered with an error that is not a stop
EXIT_REFUSED = 2  # what was asked cannot be carried out, and nothing was asked of OpenAI for it
EXIT_STOPPED = 3  # a limit or OpenAI's quota stopped it; the same command continues it
_AMOUNT = re.compile(r"[0-9]+(\.[0-9]{1,2})?")
_WHOLE = re.compile(r"[0-9]+")


def main(argv: list[str], *, env: Mapping[str, str] | None = None, client: Callable[..., Ai] | None = None) -> int:
    """The command of the module's docstring; returns its exit code. 0: everything finished. ``EXIT_STOPPED``: the run,
    or its second check, stopped at a limit or for OpenAI's quota. ``EXIT_FAILED``: a setting is missing, or OpenAI
    answered with another error. ``EXIT_REFUSED``: what was asked cannot be carried out (and argparse's own refusals).

    Before any call it refuses, each with one line on stderr and no report: settings it cannot read, a database on
    another machine without ``--allow-remote``, no content key, a model without a price in ``PRICES``, a second
    checker that writes or checks the run itself, a writer's reasoning effort the SDK does not know (``--write-effort``,
    else ``COACH_AI_WRITE_EFFORT``), a ``--report`` whose folder does not exist, and a plan the run cannot carry out (a
    ``PlanError`` from ``run_pilot``). Once the run has begun, the report is printed on stdout and written as JSON at
    ``--report`` when the run (and its second check) finished, stopped, or ended on an error from OpenAI, and when
    ``second_check`` refused a second checker that wrote or checked the run (``EXIT_REFUSED``); one line on stderr says
    why it did not finish. Any other error is raised, with its traceback and no report: what the run stored stays, and
    the same command continues it.

    ``env`` given: the settings come from it alone, and no ``.env`` is opened. ``client`` builds the OpenAI clients,
    called as ``OpenAiClient`` (the default) is, with the content key, the writer and checker models and the writer's
    effort; a test's fake takes its place."""
    args = _parser().parse_args(argv)
    if env is None:
        env = {**(read_env_file(ENV_FILE) if ENV_FILE.exists() else {}), **os.environ}
    try:
        settings = Settings.from_env(env)
    except SettingsError as error:  # it names the variable, never its value
        return _end(EXIT_FAILED, str(error))
    host = conninfo_to_dict(settings.database_url).get("host")  # read already by the settings
    if host not in LOCAL_HOSTS and not args.allow_remote:
        return _end(EXIT_REFUSED, f"refusing to run the pilot on the database at {host}: pass --allow-remote")
    key = settings.openai_content_key
    if key is None:
        return _end(EXIT_FAILED, "COACH_OPENAI_CONTENT_KEY is not set: the pilot spends from the content project's key")
    second: str | None = args.second_checker
    models = [
        ("COACH_AI_WRITER_MODEL", settings.ai_writer_model),
        ("COACH_AI_CHECKER_MODEL", settings.ai_checker_model),
    ]
    for name, model in models if second is None else [*models, ("--second-checker", second)]:
        if model not in PRICES:
            return _end(
                EXIT_REFUSED,
                f"{name} names the model {model!r}, which has no price: add its list price to {PRICES_FILE}",
            )
    if second in (settings.ai_writer_model, settings.ai_checker_model):
        return _end(
            EXIT_REFUSED,
            f"--second-checker {second} writes or checks the run itself: a second opinion needs another model",
        )
    effort, named = settings.ai_write_effort, "COACH_AI_WRITE_EFFORT"
    if args.write_effort is not None:  # the flag wins over the setting
        effort, named = args.write_effort, "--write-effort"
    if effort is not None and effort not in EFFORTS:
        return _end(
            EXIT_REFUSED,
            f"{named} names the reasoning effort {effort!r}, which the OpenAI SDK does not know: it knows"
            f" {', '.join(sorted(EFFORTS))}",
        )
    report_path: Path = args.report if args.report is not None else Path(f"pilot-{args.run}.json")
    if not report_path.parent.is_dir():
        return _end(
            EXIT_REFUSED, f"--report {report_path} cannot be written: the folder {report_path.parent} is missing"
        )
    limits = _Limits(args.max_usd, args.max_tokens)
    if limits.usd is None and limits.tokens is None:
        print(NO_LIMIT, file=sys.stderr)
    plan = PilotPlan(
        args.run, args.themes, args.per_theme, args.interests, parallel=args.parallel, notes_only=args.notes_only
    )
    make = OpenAiClient if client is None else client
    write_effort = EFFORT[Step.WRITE] if effort is None else effort
    return asyncio.run(
        _command(
            plan, settings, key, make, limits=limits, write_effort=write_effort, second=second, report_path=report_path
        )
    )


@dataclass(frozen=True)
class _Limits:
    """The command's limits, ``--max-usd`` and ``--max-tokens``; None: not given."""

    usd: Decimal | None
    tokens: int | None

    def left(self, meter: Meter) -> "_Limits":
        """What is left of each limit once ``meter`` has counted its calls: zero or below once it reached it."""
        return _Limits(
            None if self.usd is None else self.usd - meter.spent,
            None if self.tokens is None else self.tokens - meter.tokens,
        )

    def reached(self, *meters: Meter) -> list[str]:
        """Each of these limits that refused a call of ``meters``, named as the command's line names it: the limit in
        tokens refuses a call before it could be crossed, so it may stop the command short of the tokens it names."""
        refused = set().union(*(meter.refused for meter in meters))
        named = []
        if self.usd is not None and USD in refused:
            named.append(f"the limit of {self.usd} USD that --max-usd set")
        if self.tokens is not None and TOKENS in refused:
            named.append(f"the limit of {self.tokens} tokens that --max-tokens set")
        return named


async def _command(
    plan: PilotPlan,
    settings: Settings,
    key: str,
    make: Callable[..., Ai],
    *,
    limits: _Limits,
    write_effort: str,
    second: str | None,
    report_path: Path,
) -> int:
    """Carry out ``plan`` and then, when it finished, the second check by ``second``, the two under the same
    ``limits``; then print and write the report, which names ``write_effort``. Returns the exit code (see ``main``).

    Each phase asks through a client of its own, built by ``make`` with the writer's effort ``write_effort``, and
    behind a ``Meter`` that stores every spend under the run's name, each in its own short transaction: the report's
    totals, the second checker's cost and its guard against a model of the run all read it. Each meter keeps
    ``RESERVE`` free under the limit in tokens, so it starts no call that could cross it. The second checker's meter
    has what the run left of each limit. The clients and the pool are closed on every way out."""
    async with AsyncExitStack() as stack:
        pool = await open_pool(settings.database_url)
        stack.push_async_callback(pool.close)

        async def record(spend: Spend) -> None:
            try:
                async with pool.connection() as conn:
                    await record_spend(conn, plan.run, spend, _now())
            except Exception:  # the call is paid for: its cost is shown here, as it is stored nowhere
                log.exception(
                    "run %s: a %s call to %s cost %s USD, which could not be stored",
                    plan.run,
                    spend.step,
                    spend.model,
                    spend.cost,
                )
                raise

        def metered(writer_model: str, checker_model: str, caps: _Limits) -> Meter:
            built = make(key, writer_model=writer_model, checker_model=checker_model, write_effort=write_effort)
            stack.push_async_callback(_close, built)
            return Meter(built, caps.usd, record, caps.tokens, reserve=RESERVE)

        meter = metered(settings.ai_writer_model, settings.ai_checker_model, limits)
        try:
            ended = await run_pilot(pool, meter, plan, _now)
            code, why = _outcome(f"run {plan.run}", ended, limits.reached(meter))
        except PlanError as refused:
            return _end(EXIT_REFUSED, f"the pilot cannot carry out this plan: {refused}")
        except AiError as error:
            code, why = _failed(f"run {plan.run}", error)
        if code == 0 and second is not None:
            who = f"the second checker {second}"
            checker = metered(second, second, limits.left(meter))
            try:
                ended = await second_check(pool, checker, plan.run, second, _now)
                code, why = _outcome(who, ended, limits.reached(meter, checker))
            except PlanError as refused:
                code, why = EXIT_REFUSED, f"{who} cannot check this run: {refused}"
            except AiError as error:
                code, why = _failed(who, error)
        async with pool.connection() as conn:
            report = await build_report(conn, plan.run, themes=plan.themes, write_effort=write_effort)
    print(render_text(report), end="")  # first, so that a --report that cannot be written still leaves it shown
    report_path.write_text(json.dumps(to_json(report), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"the report as JSON: {report_path}", file=sys.stderr)
    return code if why is None else _end(code, why)


def _outcome(who: str, ended: str, reached: Sequence[str]) -> tuple[int, str | None]:
    """The exit code for ``who``, the run or the second checker, ending as ``ended``, and the line that says why it did
    not finish; a stop at the limits names those ``reached`` (see ``_Limits.reached``)."""
    if ended == FINISHED:
        return 0, None
    if ended == BUDGET:
        why = f"{who} stopped at {' and at '.join(reached)}; the same command continues it"
        return EXIT_STOPPED, why + ", and may spend that much again"
    return (
        EXIT_STOPPED,
        f"{who} stopped, as {_STOPPED[QUOTA]}; once there is quota again, the same command continues it",
    )


def _failed(who: str, error: AiError) -> tuple[int, str]:
    """``EXIT_FAILED`` and the line for ``who`` ended by ``error``, whose text the adapter keeps free of secrets."""
    return (
        EXIT_FAILED,
        f"{who} ended on an error from OpenAI: {error}; once it is mended, the same command continues it",
    )


def _end(code: int, line: str) -> int:
    print(line, file=sys.stderr)
    return code


def _now() -> datetime:
    return datetime.now(UTC)


async def _close(client: Ai) -> None:
    """Close ``client`` when it can be closed, as an ``OpenAiClient``, which holds connections, can."""
    aclose = getattr(client, "aclose", None)
    if aclose is not None:
        await aclose()


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m coach.pipeline.pilot",
        description="Write and check exercises with AI for a few themes, store them, and report what it cost.",
    )
    parser.add_argument("--themes", type=_names, required=True, metavar="ID[,ID...]", help="the themes, in this order")
    parser.add_argument("--per-theme", type=int, required=True, metavar="N", help="the exercises ordered on each theme")
    parser.add_argument(
        "--max-usd", type=_amount, metavar="X", help="stop once this command has spent X USD (default: no limit)"
    )
    parser.add_argument(
        "--max-tokens",
        type=_tokens,
        metavar="N",
        help="start no call that could take this command's calls past N tokens, input and output (default: no limit)",
    )
    parser.add_argument(
        "--run",
        type=_run_name,
        default="pilot",
        metavar="NAME",
        help="the run's name: the same name continues the run (default %(default)s)",
    )
    parser.add_argument(
        "--interests",
        type=_names,
        default=("general",),
        metavar="I[,I...]",
        help="the interests the exercises are set in (default general)",
    )
    parser.add_argument(
        "--notes-only", action="store_true", help="settle the themes' notes (draft, audit, revise) and write nothing"
    )
    parser.add_argument(
        "--parallel", type=int, default=4, metavar="N", help="orders written at the same time (default %(default)s)"
    )
    parser.add_argument(
        "--write-effort",
        metavar="EFFORT",
        help=f"the writer's reasoning effort, one of {', '.join(sorted(EFFORTS))}"
        f" (default COACH_AI_WRITE_EFFORT, else {EFFORT[Step.WRITE]})",
    )
    parser.add_argument(
        "--second-checker", metavar="MODEL", help="then have MODEL blind-solve every exercise the run accepted"
    )
    parser.add_argument("--report", type=Path, metavar="PATH", help="the JSON report's file (default pilot-<run>.json)")
    parser.add_argument("--allow-remote", action="store_true", help="allow a database host other than this machine")
    return parser


def _amount(text: str) -> Decimal:
    """``--max-usd``: a positive amount of USD with at most two decimals."""
    if _AMOUNT.fullmatch(text) is None or Decimal(text) <= 0:
        raise argparse.ArgumentTypeError(
            f"a positive amount of USD with at most two decimals, such as 5 or 2.50, is needed, not {text!r}"
        )
    return Decimal(text)


def _tokens(text: str) -> int:
    """``--max-tokens``: a positive whole number of tokens."""
    if _WHOLE.fullmatch(text) is None or int(text) <= 0:
        raise argparse.ArgumentTypeError(f"a positive whole number of tokens, such as 250000, is needed, not {text!r}")
    return int(text)


def _names(text: str) -> tuple[str, ...]:
    """A comma-separated list of names, none of them empty."""
    names = tuple(name.strip() for name in text.split(","))
    if not all(names):
        raise argparse.ArgumentTypeError(
            f"a comma-separated list of names, none of them empty, is needed, not {text!r}"
        )
    return names


def _run_name(text: str) -> str:
    """``--run``: a name ``check_run_name`` takes."""
    try:
        return check_run_name(text)
    except PlanError as error:
        raise argparse.ArgumentTypeError(str(error)) from None


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)  # on stderr: stdout holds the report alone
    sys.exit(main(sys.argv[1:]))
