"""The pilot run: the pipeline driven for a list of themes, one theme after another. A theme first gets its writer
notes, drafted and audited, when it has none or when a load has since taken away a tag they name; then the run's orders
on it are planned, once, and every open one is written and checked, a few side by side, each accepted exercise joining
the stock as it is accepted.

Everything is stored as it happens: the notes and their doubts, the orders, each attempt as it ends, each exercise with
its order's closing. So a run can be stopped at any moment, by its own limit, by OpenAI's quota or by a crash, and
running the same plan again goes on from what was stored without paying again for what was stored. No database
connection is held while an AI call is awaited.

``second_check`` then has a second model blind-solve every exercise the run accepted, each verdict stored as it comes,
so that it too stops and goes on as a run does."""

import asyncio
import logging
import random
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from functools import partial
from typing import Any

from coach.ai.api import Ai, AiOutOfQuota, AiRefused, Step
from coach.ai.meter import BudgetReached
from coach.content.model import INTERESTS, Content, Doubt, Exercise, WriterNotes
from coach.pipeline.audit import OTHER, audit_notes
from coach.pipeline.candidate import normalise, to_exercise
from coach.pipeline.checks import blind_solve
from coach.pipeline.notes import DraftError, draft_notes
from coach.pipeline.orders import plan_orders
from coach.pipeline.run import Attempt, fulfil
from coach.pipeline.writer import REFUSED, notes_serving
from coach.store.content import get_exercise, load_content
from coach.store.db import Pool
from coach.store.notes import NotesError, audit_pending, set_doubts, set_notes, usable_tags
from coach.store.pipeline import (
    OWN_STEPS,
    SOLVE_RECHECK,
    StoredOrder,
    add_exercise,
    awaiting_recheck,
    close_order,
    open_orders,
    record_attempt,
    record_recheck,
    run_orders,
    spend_models,
    taken_sentences,
)

log = logging.getLogger(__name__)

FINISHED = "finished"
BUDGET = "budget"  # the run's own limit was reached
QUOTA = "quota"  # OpenAI answered that the account or project has no quota left
_STOPPED = {BUDGET: "the run's own limit is reached", QUOTA: "OpenAI says the account or project has no quota left"}
_DUPLICATE = "duplicate"  # the free checks' code for a sentence in stock
AUDIT_REFUSED = Doubt(  # stored in place of the audit's doubts when the auditor refuses: the audit informs, never gates
    OTHER,
    "audit",
    "The auditor refused to answer, so these notes were not audited. Read them yourself before you rely on them.",
)


@dataclass(frozen=True)
class PilotPlan:
    run: str  # the run's name: orders, attempts and spend are filed under it
    themes: tuple[str, ...]
    per_theme: int  # orders planned for each theme
    interests: tuple[str, ...] = ("general",)
    parallel: int = 4  # (default) orders written at the same time
    notes_only: bool = False  # draft and audit the notes, write nothing
    seed: int = 1


async def run_pilot(pool: Pool, ai: Ai, plan: PilotPlan, clock: Callable[[], datetime]) -> str:
    """Carry out ``plan``, its themes one after another, and say how it ended: ``FINISHED``, or ``BUDGET`` or ``QUOTA``
    when ``BudgetReached`` or ``AiOutOfQuota`` stopped it. Each database write is stamped with ``clock()``.

    For each theme, in the plan's order:

    1. Notes. A theme without notes, or whose notes name a tag it may no longer use (``usable_tags``), gets them
       drafted, stored and audited, its doubts stored. Each theme is drafted from the content as the run's last
       ``set_notes`` returned it, so a tag one theme has just added is a listed tag for the next. A theme whose notes
       cannot be had (``DraftError``, or ``NotesError`` when the map changed under the draft) is skipped, with one
       warning. Notes stored by a run that stopped before their audit was stored (``audit_pending``) are audited
       without being drafted again. The audit informs the owner and never holds the theme back: when the auditor
       refuses, ``AUDIT_REFUSED`` is stored in place of its doubts, with one warning, and the run goes on.
    2. With ``notes_only``, the next theme.
    3. Orders. A run without orders on the theme plans ``per_theme`` of them and opens them; one that has them never
       plans them again.
    4. Writing. Every open order of the theme is fulfilled, at most ``parallel`` at a time, its attempts numbered on
       from those it has had, each stored as it ends (see ``_Writing``). An open order its theme's notes cannot serve
       (they were drafted again since it was planned) is closed as flagged without a call.

    ``BudgetReached`` or ``AiOutOfQuota`` ends the run quietly: no new order starts, the orders in flight finish or
    meet the same stop, what they finish is stored, and the first stop seen names the result. Any other exception ends
    the run by being raised, after the orders in flight have finished or failed: the first one an order raised, even
    when a stop was seen too. What was stored stays, and running the same plan again goes on from it.

    Raises ValueError, before any call, for a plan that cannot be carried out: a theme that is not a live theme, a
    negative ``per_theme``, a ``parallel`` below one, or no interests or one the coach does not know."""
    async with pool.connection() as conn:
        content = await load_content(conn)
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

    Raises ValueError, before any call, when ``ai`` would ask another model than ``model``, and when ``model`` wrote or
    checked the run, which its spend shows in a step of ``OWN_STEPS``: a second opinion needs another model, and the
    report tells the second checker's spend from the run's by its model."""
    asked = ai.model_for(Step.SOLVE)
    if asked != model:
        raise ValueError(f"the second checker is to be {model!r}, but its client would ask {asked!r}")
    async with pool.connection() as conn:
        if model in await spend_models(conn, run, OWN_STEPS):
            raise ValueError(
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
    """Raises ValueError for a plan that cannot be carried out on ``content`` (see ``run_pilot``)."""
    unknown = [theme_id for theme_id in plan.themes if theme_id not in content.tmap.themes]
    if unknown:
        raise ValueError(f"not live themes: {', '.join(map(repr, unknown))}")
    if plan.per_theme < 0:
        raise ValueError(f"the number of orders for each theme must not be negative, and is {plan.per_theme}")
    if plan.parallel < 1:
        raise ValueError(f"at least one order must be written at a time, not {plan.parallel}")
    if not plan.interests:
        raise ValueError("orders need at least one interest")
    strange = [interest for interest in plan.interests if interest not in INTERESTS]
    if strange:
        raise ValueError(f"not interests the coach knows: {', '.join(map(repr, strange))}")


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
        """The content with the theme's notes in place and audited (see ``run_pilot``, step 1); None when they cannot
        be had. ``BudgetReached`` and every ``AiError`` other than a refusal pass through."""
        notes = content.themes[theme_id].notes
        if notes is not None and not _stale(content, theme_id, notes):
            async with self.pool.connection() as conn:
                pending = await audit_pending(conn, theme_id)
            if pending:
                await self._audit(content, theme_id)
            return content
        if notes is not None:
            self.say(logging.INFO, theme_id, "its notes name a tag it may no longer use, so they are drafted again")
        try:
            drafted, new_tags = await draft_notes(self.ai, content, theme_id)
            async with self.pool.connection() as conn:
                content = await set_notes(conn, theme_id, drafted, new_tags, self.clock())
        except (DraftError, NotesError) as error:
            self.say(logging.WARNING, theme_id, "skipped, as its notes cannot be had: %s", error)
            return None
        self.say(logging.INFO, theme_id, "notes drafted and stored, bringing %d new tags", len(new_tags))
        await self._audit(content, theme_id)
        return content

    async def _audit(self, content: Content, theme_id: str) -> None:
        """Audit the theme's notes as ``content`` holds them, and store the doubts: ``AUDIT_REFUSED`` alone when the
        auditor refuses."""
        notes = content.themes[theme_id].notes
        assert notes is not None, "only notes are audited"
        try:
            doubts: tuple[Doubt, ...] = await audit_notes(self.ai, content, theme_id, notes)
        except AiRefused as refusal:
            self.say(
                logging.WARNING, theme_id, "the auditor refused (%s); a doubt says the notes were not audited", refusal
            )
            doubts = (AUDIT_REFUSED,)
        async with self.pool.connection() as conn:
            await set_doubts(conn, theme_id, doubts, self.clock())
        self.say(logging.INFO, theme_id, "the audit's doubts stored: %d", len(doubts))


class _Writing:
    """The writing of the open orders of one theme, ``plan.parallel`` at a time: what they share, and how it ended.

    An attempt is stored as it ends, in its own transaction, so before the next attempt's writer call. An accepted one
    is stored in one transaction with what becomes of it: its exercise, keyed ``ai-<run>-<order id>`` and its options
    mixed by ``seed + order id``, joins the stock and the order is closed as done. The duplicate rule sees the theme's
    stored sentences and those accepted earlier in this run: an accepted draft's sentence is looked up and taken in one
    step no other order can come between. When another order took it while this one was being checked, the draft does
    not join the stock: the attempt is stored as failed on ``duplicate`` and the order is closed as flagged, in one
    transaction. An order whose attempts have all failed is closed as flagged."""

    def __init__(self, pilot: _Pilot, content: Content, theme_id: str) -> None:
        """``content`` holds the theme's notes; its map's families are those of the exercises stored."""
        self.pilot = pilot
        self.theme_id = theme_id
        self.info = content.themes[theme_id]
        self.families = content.tmap.families
        self.taken: set[str] = set()  # normalised
        self.stop: str | None = None
        self.error: Exception | None = None

    async def write(self) -> str | None:
        """Write the theme's open orders, planning them first when the run has none on it. Returns the stop that ended
        the writing, None when every order was written; raises the first error an order raised."""
        plan = self.pilot.plan
        async with self.pilot.pool.connection() as conn:
            stored = await run_orders(conn, plan.run, self.theme_id)
            if not stored:
                orders = plan_orders(self.info, plan.per_theme, plan.interests, plan.seed)
                stored = await open_orders(conn, plan.run, orders, self.pilot.clock())
                self.pilot.say(logging.INFO, self.theme_id, "%d orders planned", len(stored))
            self.taken = await taken_sentences(conn, self.theme_id)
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
        result = await fulfil(
            pilot.ai,
            stored.order,
            self.info,
            self.taken,
            _order_seed(pilot.plan.seed, stored.id),
            done=stored.attempts,
            on_attempt=partial(self._store, stored),
        )
        if result.draft is None:
            async with pilot.pool.connection() as conn:
                await close_order(conn, stored.id, None)
            had = stored.attempts + len(result.attempts)
            pilot.say(logging.INFO, self.theme_id, "order %d flagged after %d failed attempts", stored.id, had)

    async def _store(self, stored: StoredOrder, attempt: Attempt) -> None:
        """Store ``attempt`` at its order, and with an accepted one what becomes of it (see the class)."""
        pilot, now = self.pilot, self.pilot.clock()
        if not attempt.accepted:
            async with pilot.pool.connection() as conn:
                await record_attempt(conn, stored.id, attempt, now)
            return
        assert attempt.draft is not None, "an accepted attempt has its draft"
        sentence = normalise(attempt.draft.full_sentence)
        taken = sentence in self.taken
        self.taken.add(sentence)  # with no await since the look, so no other order came between
        if taken:
            async with pilot.pool.connection() as conn, conn.transaction():
                await record_attempt(conn, stored.id, replace(attempt, faults=(_DUPLICATE,), accepted=False), now)
                await close_order(conn, stored.id, None)
            pilot.say(logging.INFO, self.theme_id, "order %d flagged: another order took its sentence", stored.id)
            return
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
