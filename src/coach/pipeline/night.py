"""The night's writing: once a night the worker has OpenAI write exercises for learners' own topics ("Своя тема"), and
for nothing else, within two limits of tokens. Built-in interests are served from the stock and never written at night.

OpenAI gives the content project's key two free pools of tokens a day, one for the large models and one, far larger,
for the small ones, both renewed at 00:00 UTC. The writer's model draws on one pool and the checkers' model on the
other: ``COACH_NIGHT_TOKENS`` limits the writer's pool, ``COACH_NIGHT_CHECK_TOKENS`` the checkers'. When the writer and
the checker are one model, every call draws on the writer's pool and the second limit is not used. The night is off,
building no client and reading and writing nothing, unless the key is set and each limit it uses is above 0.

How a night goes (``run_night``):

- **Its run and lease.** The night of a UTC date is the run ``night-YYYYMMDD``: its orders, attempts and spend are
  filed under that name, and ``coach.night_run`` holds its lease, how it ended and its report. One process holds the
  lease and writes; another that starts meanwhile returns ``BUSY`` at once, doing nothing. The lease is renewed with
  every call's spend and before every order, and a process that finds it was taken over stops.
- **Its limits.** The spend of the run is read back by model from ``coach.ai_spend`` and counted against each model's
  pool, so a night started again the same date spends only what is left. The ``Meter`` keeps ``RESERVE`` free under
  each pool's limit: no call starts that could cross the limit of its pool, and no attempt (a writer's draft with its
  checks) starts unless the pools can pay for all of its calls, whose reserves it then holds to its end, so that no
  check is refused after its draft was paid for. A screening is one call of the checkers' pool.
- **Whom it writes for.** Learners past onboarding, not blocked, with their own topic among their interests, who
  answered at least once in the last ``ACTIVE_DAYS`` days. Each pair of a topic (learners whose topics have one normal
  form share it) and an active theme of one of its learners is dealt orders, when the theme is live, has writer notes
  an order can be dealt from, and no ``UNSETTLED`` doubt, and the pair is not retired (two orders answered unfit).
  A pair gets at most ``MOST_TONIGHT`` orders a night, and none for ``COOLDOWN`` after the last of ``COOL_AFTER``
  orders in a row closed without an exercise (flagged or unfit, over all nights).
- **Fairness.** One order at a time goes to the pair with the least unseen stock: the fewest live exercises of the
  topic on the theme that one of its learners was never sent, plus the pair's orders that failed tonight; ties go to
  the pair with fewer orders tonight, then by key, then by theme. A pair that has ``ENOUGH`` gets no order; when no
  pair is below it, the night has ``FINISHED``. A learner gets whatever was accepted for his topic, with no minimum.
- **Screening.** A topic is screened once, before its first order; a rejected topic gets no order, ever (the learner is
  told by the serving side). A learner's text reaches a prompt only through ``quoted_text``; a topic of which it leaves
  nothing is neither screened nor written for. A screening an error from the AI cut off is counted on the topic,
  which is skipped for the rest of the night; its third such error rejects it, with the reason "error".
- **Writing.** The open orders of tonight's run are finished first. A picked pair's open order of an earlier night is
  finished before a new one is dealt; a new one is ``next_order`` number k of the pair, k being its orders so far.
  Each attempt is stored as it ends; an accepted exercise is stored with its order's closing, keyed
  ``ai-<run>-<order id>`` and with the topic's key as its interest; an attempt answered unfit is stored with its
  order's closing as ``unfit``, so it is never continued. An error from the AI in the writer's call or a check (other
  than OpenAI's quota) fails its attempt with the fault ``AI_ERROR``, stored with its order's closing as flagged, and
  the night goes on with the next pair.
- **Its end.** ``FINISHED``, ``BUDGET`` (a pool cannot pay for the next call or attempt), ``QUOTA`` (OpenAI says the
  quota is used up), ``LATE`` (the UTC date changed: no attempt starts after midnight) or ``ERROR``: ``ERRORS_IN_ROW``
  errors from the AI with no exercise accepted between them, or any other error, logged by its class only, since an
  error's text may hold a key or a learner's text. At every end the report, by
  interest and with both pools' spend and limits, is logged and stored with the end in ``coach.night_run``.

``NightStarter`` starts the night from the worker's loop, at or after ``NIGHT_START`` UTC, once per UTC date;
``python -m coach.pipeline.night [--allow-remote]`` (``main``) runs tonight's night once, by hand."""

import argparse
import asyncio
import logging
import os
import random
import sys
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from functools import partial
from pathlib import Path
from typing import Any, Protocol, TypeVar

from psycopg.conninfo import conninfo_to_dict

from coach.ai.api import Ai, AiError, AiOutOfQuota, Reply, Step, T
from coach.ai.meter import RESERVE, BudgetReached, Hold, Meter, Spend
from coach.ai.openai_client import EFFORT, EFFORTS, OpenAiClient
from coach.ai.prices import PRICES
from coach.content.languages import ENGLISH
from coach.content.load import LOCAL_HOSTS
from coach.content.model import Content, ThemeInfo
from coach.content.topics import OwnTopic, quoted_text, topic_key
from coach.pipeline.candidate import stock_key, stock_text, to_exercise
from coach.pipeline.orders import Order, next_order
from coach.pipeline.report import build_report, render_text, to_json
from coach.pipeline.run import AI_ERROR, Attempt, Lesson, attempt_calls, fulfil, lesson
from coach.pipeline.screen import screen_topic
from coach.pipeline.settle import UNSETTLED
from coach.pipeline.writer import UNFIT, notes_serving, quoted_topic
from coach.settings import Settings, SettingsError, read_env_file
from coach.store.content import load_course
from coach.store.db import Pool, open_pool
from coach.store.night import (
    NIGHT_PREFIX,
    NightOrder,
    PairNight,
    claim_night,
    end_night,
    failing_pairs,
    night_ended,
    open_night_orders,
    pair_nights,
    renew_lease,
    run_tokens,
)
from coach.store.pipeline import (
    StoredOrder,
    add_exercise,
    close_order,
    last_attempt,
    open_orders,
    record_attempt,
    record_spend,
    stocked_exercises,
)
from coach.store.topics import (
    OK,
    REJECTED,
    Eligible,
    Topic,
    eligible,
    ensure_topics,
    pair_orders,
    record_screen_error,
    record_screening,
    retired_pairs,
    topics,
    unseen,
)

log = logging.getLogger(__name__)
R = TypeVar("R")

NIGHT_START = time(0, 10)  # UTC: OpenAI's free daily tokens come back at 00:00 UTC
LEASE = timedelta(minutes=15)  # how long a night's lease holds without being renewed
RETRY = timedelta(minutes=5)  # after BUSY, or a job that failed before it could end its night, the next try
ACTIVE_DAYS = 3  # a learner counts while he answered at least once in this many days
ENOUGH = 10  # a pair with this many unseen exercises (with tonight's failed orders) gets no order
MOST_TONIGHT = 3  # the most orders a pair gets in one night
COOL_AFTER = 3  # a pair whose last orders this many all closed without an exercise cools down...
COOLDOWN = timedelta(days=7)  # ...for this long after the last of them
ERRORS_IN_ROW = 3  # errors from the AI with no exercise accepted between them that end the night as ERROR
WRITE_TIMEOUT = 300.0  # seconds the night's client waits for a writer's answer, with no retry...
CHECK_TIMEOUT = 180.0  # ...and for a check's or a screening's, so that a hung call is not sent again unseen
AVOID_MOST = 40  # the most exercises in stock an order's writer is shown, to repeat none of them
WRITER, CHECKER = "writer", "checker"  # the pools of tokens: the writer's model's and the checkers' model's
NIGHT_TITLE = "Night run"

FINISHED = "finished"
BUDGET = "budget"  # a pool cannot pay for the next call or the next attempt
QUOTA = "quota"  # OpenAI answered that the account or project has no quota left
LATE = "late"  # the UTC date changed
ERROR = "error"  # anything else
BUSY = "busy"  # another process holds the night's lease: nothing was done


def night_name(day: date) -> str:
    """The run of the night of the UTC date ``day``: ``night-YYYYMMDD``."""
    return f"{NIGHT_PREFIX}{day:%Y%m%d}"


@dataclass(frozen=True)
class Pools:
    """The night's pools of tokens: the writer's model's and the checkers' model's, each with its limit; one pool, the
    writer's, when the two are one model."""

    writer_model: str
    checker_model: str
    writer_tokens: int  # COACH_NIGHT_TOKENS
    checker_tokens: int  # COACH_NIGHT_CHECK_TOKENS, not used with one model

    @property
    def one(self) -> bool:
        return self.writer_model == self.checker_model

    def limits(self) -> dict[str, int]:
        """Each pool's limit, by pool."""
        return {WRITER: self.writer_tokens} if self.one else {WRITER: self.writer_tokens, CHECKER: self.checker_tokens}

    def model_of(self, pool: str) -> str:
        return self.writer_model if pool == WRITER else self.checker_model

    def spent(self, by_model: Mapping[str, int]) -> dict[str, int]:
        """The tokens of ``by_model`` (model -> tokens) by pool: a model's against its pool, and a model the night does
        not use now (the settings changed during the night) against every pool, since its pool cannot be told."""
        spent = dict.fromkeys(self.limits(), 0)
        for model, tokens in by_model.items():
            if self.one or model not in (self.writer_model, self.checker_model):
                hit = list(spent)
            else:
                hit = [WRITER if model == self.writer_model else CHECKER]
            for pool in hit:
                spent[pool] += tokens
        return spent


class _Late(Exception):
    """The UTC date changed: no attempt starts after midnight."""


class _LeaseLost(Exception):
    """Another process took over the night's lease after it expired: this one stops."""


@dataclass(frozen=True)
class _Pair:
    key: str
    theme_id: str
    topic: Topic


async def run_night(
    pool: Pool, ai: Ai, writer_tokens: int, checker_tokens: int, clock: Callable[[], datetime], *, seed: int = 1
) -> str:
    """Write tonight's exercises through ``ai`` as the module's docstring says, within ``writer_tokens`` for the
    writer's model's pool and ``checker_tokens`` for the checkers' model's (not used when ``ai`` asks one model for
    both), each database write stamped with ``clock()``, orders dealt by ``seed``. Returns how the night ended:
    ``FINISHED``, ``BUDGET``, ``QUOTA``, ``LATE`` or ``ERROR``; ``BUSY`` when another process holds its lease or took
    it over, and nothing was ended then; and how it ended before, doing nothing, when tonight's night has ended."""
    now = clock().astimezone(UTC)
    run = night_name(now.date())
    pools = Pools(ai.model_for(Step.WRITE), ai.model_for(Step.SOLVE), writer_tokens, checker_tokens)
    async with pool.connection() as conn:
        ended = await night_ended(conn, run)
        held = None if ended is not None else await claim_night(conn, run, writer_tokens, now, LEASE)
    if ended is not None:
        log.info("night %s ended before, as %s: nothing to do", run, ended)
        return ended
    if held is None:
        log.info("night %s: another process holds its lease", run)
        return BUSY
    night = _Night(pool, ai, pools, run, now.date(), held, clock, seed)
    outcome = await _caught(night.write())
    if isinstance(outcome, _LeaseLost):
        log.warning("night %s: another process took over its lease and goes on with it", run)
        return BUSY
    if isinstance(outcome, Exception):  # by its class only: its text may hold a key or a learner's text
        log.error("night %s ended on an error, %s", run, type(outcome).__name__)
        outcome = ERROR
    await night.end(outcome)
    return outcome


async def _caught(work: Awaitable[R]) -> R | Exception:
    """What awaiting ``work`` gave: its result, or the ``Exception`` it raised, handed back for the caller to tell by
    its class alone, since an error's text may hold a key or a learner's text and is never logged. Any other
    ``BaseException``, a cancellation among them, is raised."""
    [outcome] = await asyncio.gather(work, return_exceptions=True)
    if isinstance(outcome, BaseException) and not isinstance(outcome, Exception):
        raise outcome
    return outcome


class _Night:
    """One process's writing of a night, while it holds the lease."""

    def __init__(
        self,
        pool: Pool,
        ai: Ai,
        pools: Pools,
        run: str,
        day: date,
        held: datetime,
        clock: Callable[[], datetime],
        seed: int,
    ) -> None:
        self.pool, self.ai, self.pools, self.run, self.day = pool, ai, pools, run, day
        self.held = held  # the instant the lease runs to, as this process last wrote it
        self.clock, self.seed = clock, seed
        self.meter = Meter(ai)  # replaced in ``write`` by the one with what is left of each pool
        self.skipped: set[str] = set()  # the topics whose screening met an error tonight: no order for them tonight
        self.errors = 0  # errors from the AI since the last exercise accepted

    def late(self) -> bool:
        return self.clock().astimezone(UTC).date() != self.day

    def pool_of(self, step: Step) -> str:
        return WRITER if self.pools.one or self.ai.model_for(step) == self.pools.writer_model else CHECKER

    async def write(self) -> str:
        """Tonight's open orders, then orders dealt pair by pair until no pair needs one. Returns ``FINISHED``,
        ``BUDGET``, ``QUOTA`` or ``LATE``; raises ``_LeaseLost`` and any other error."""
        now = self.clock()
        async with self.pool.connection() as conn:
            spent = self.pools.spent(await run_tokens(conn, self.run))
            content = await load_course(conn, ENGLISH)
            learners = await eligible(conn, now - timedelta(days=ACTIVE_DAYS))
            await ensure_topics(conn, [learner.topic_text for learner in learners], now)
            tonight = await open_night_orders(conn, run=self.run)
        left = {pool: limit - spent[pool] for pool, limit in self.pools.limits().items()}
        self.meter = Meter(self.ai, on_spend=self._record, limits=left, pool_of=self.pool_of, reserve=RESERVE)
        themes = _writable_themes(content)
        log.info(
            "night %s: %d learners with their own topic, tokens left: %s",
            self.run,
            len(learners),
            ", ".join(f"{pool} {tokens}" for pool, tokens in left.items()),
        )
        try:
            for waiting in tonight:
                if self.late():
                    return LATE
                await self._renew()
                await self._continue(waiting, content)
                if self.errors >= ERRORS_IN_ROW:
                    return self._too_many_errors()
            while True:
                if self.late():
                    return LATE
                await self._renew()
                pair = await self._pick(themes, learners)
                if pair is None:
                    return FINISHED
                if pair.topic.verdict is None:
                    await self._screen(pair.topic)
                else:
                    await self._order(pair, content)
                if self.errors >= ERRORS_IN_ROW:
                    return self._too_many_errors()
        except BudgetReached as reached:
            log.info("night %s: %s", self.run, reached)
            return BUDGET
        except AiOutOfQuota:
            return QUOTA
        except _Late:
            return LATE

    def _too_many_errors(self) -> str:
        log.error("night %s: %d errors from the AI with no exercise accepted between them", self.run, self.errors)
        return ERROR

    async def end(self, ended: str) -> None:
        """Log the report and store it with ``ended``. A report that cannot be built is stored as none; a failure to
        store the end is logged, by its class, and the lease then lapses with the night not ended."""
        built = await _caught(self._report(ended))
        report, text = (None, "(no report: it could not be built)") if isinstance(built, Exception) else built
        if isinstance(built, Exception):
            log.error("night %s: its report could not be built, %s", self.run, type(built).__name__)
        stored = await _caught(self._end(ended, report))
        if isinstance(stored, Exception):
            log.error("night %s: its end could not be stored, %s", self.run, type(stored).__name__)
            return
        if not stored:
            log.warning("night %s: another process took over its lease, so its end is not stored here", self.run)
        log.info("night %s ended as %s\n%s", self.run, ended, text)

    async def _report(self, ended: str) -> tuple[dict[str, Any], str]:
        """The night's report, by interest and with each pool's spend and limit, as JSON and as text."""
        async with self.pool.connection() as conn:
            built = await build_report(conn, self.run, by_interest=True)
            spent = self.pools.spent(await run_tokens(conn, self.run))
        pools = [
            {"pool": pool, "model": self.pools.model_of(pool), "spent": spent[pool], "limit": limit}
            for pool, limit in self.pools.limits().items()
        ]
        text = render_text(built, NIGHT_TITLE) + "".join(_pool_line(each, self.pools.one) for each in pools)
        return {**to_json(built), "ended": ended, "pools": pools}, text

    async def _end(self, ended: str, report: dict[str, Any] | None) -> bool:
        async with self.pool.connection() as conn:
            return await end_night(conn, self.run, self.held, ended, report, self.clock())

    async def _record(self, spend: Spend) -> None:
        """The meter's ``on_spend``: store the call's spend under the run and renew the lease, in one transaction.
        The spend is stored even when the lease was lost, and the night then stops."""
        now = self.clock()
        try:
            async with self.pool.connection() as conn, conn.transaction():
                await record_spend(conn, self.run, spend, now)
                renewed = await renew_lease(conn, self.run, self.held, now, LEASE)
        except Exception as error:  # the call is paid for: its cost is shown here, as it is stored nowhere
            log.error(
                "night %s: a %s call to %s used %d tokens, which could not be stored, %s",
                self.run,
                spend.step,
                spend.model,
                spend.usage.input_tokens + spend.usage.output_tokens,
                type(error).__name__,
            )
            raise
        if renewed is None:
            raise _LeaseLost
        self.held = renewed

    async def _renew(self) -> None:
        async with self.pool.connection() as conn:
            renewed = await renew_lease(conn, self.run, self.held, self.clock(), LEASE)
        if renewed is None:
            raise _LeaseLost
        self.held = renewed

    async def _pick(self, themes: Mapping[str, ThemeInfo], learners: Sequence[Eligible]) -> _Pair | None:
        """The pair the next order goes to (see the module's docstring), on one of ``themes``, the themes it may write
        on; None when no pair needs one."""
        learners_of: dict[tuple[str, str], list[int]] = {}
        for learner in learners:
            key = topic_key(learner.topic_text)
            if key is None or not quoted_text(learner.topic_text):
                continue
            for theme_id in learner.active:
                if theme_id in themes:
                    learners_of.setdefault((key, theme_id), []).append(learner.learner_id)
        if not learners_of:
            return None
        async with self.pool.connection() as conn:
            known = await topics(conn, {key for key, _ in learners_of})
            retired = await retired_pairs(conn)
            nights = await pair_nights(conn, self.run)
            failing = await failing_pairs(conn, COOL_AFTER)
            wanted = [(learner, key, theme) for (key, theme), ids in learners_of.items() for learner in ids]
            counts = await unseen(conn, wanted)
        now = self.clock()
        ranked = []
        for (key, theme_id), ids in learners_of.items():
            topic = known.get(key)
            if topic is None or topic.verdict == REJECTED or not quoted_text(topic.text) or key in self.skipped:
                continue
            if (key, theme_id) in retired or now < failing.get((key, theme_id), now - COOLDOWN) + COOLDOWN:
                continue  # retired, or cooling down after its last orders all failed
            night = nights.get((key, theme_id), PairNight(0, 0, 0))
            if night.tonight >= MOST_TONIGHT:
                continue
            need = min(counts.get((learner, key, theme_id), 0) for learner in ids) + night.failed
            if need < ENOUGH:
                ranked.append(((need, night.tonight, key, theme_id), _Pair(key, theme_id, topic)))
        return min(ranked, key=lambda each: each[0])[1] if ranked else None

    async def _screen(self, topic: Topic) -> None:
        """Screen ``topic`` once, through the meter, and store its verdict; its text and the reason are never
        logged."""
        try:
            verdict, _ = await screen_topic(self.meter, topic.text)
        except AiError as error:
            if isinstance(error, AiOutOfQuota):
                raise
            await self._screen_failed(topic, error)
            return
        async with self.pool.connection() as conn:
            await record_screening(conn, topic.key, verdict.ok, verdict.medical, verdict.why, self.run, self.clock())
        log.info("night %s: the topic %s was screened: %s", self.run, topic.key, OK if verdict.ok else REJECTED)

    async def _screen_failed(self, topic: Topic, error: AiError) -> None:
        """Count the error on ``topic``, which is skipped for the rest of the night, and rejected at its third."""
        async with self.pool.connection() as conn:
            count = await record_screen_error(conn, topic.key, self.run, self.clock())
        self.skipped.add(topic.key)
        self.errors += 1
        log.warning(
            "night %s: the screening of the topic %s met an error, %s (%d so far)",
            self.run,
            topic.key,
            type(error).__name__,
            count,
        )

    async def _order(self, pair: _Pair, content: Content) -> None:
        """Finish the pair's oldest open order of a night, or deal it a new one when the pools can pay for an
        attempt at it, and write it."""
        async with self.pool.connection() as conn:
            waiting = await open_night_orders(conn, pair=(pair.key, pair.theme_id))
            dealt = 0 if waiting else await pair_orders(conn, pair.key, pair.theme_id)
        if waiting:
            await self._continue(waiting[0], content)
            return
        topic = OwnTopic(pair.topic.key, pair.topic.text, pair.topic.medical)
        info = content.themes[pair.theme_id]
        order = next_order(info, pair.key, dealt, _pair_seed(self.seed, pair.key, pair.theme_id), topic)
        self.meter.afford(attempt_calls(order), "an attempt")  # nothing is stored for an order that cannot be written
        async with self.pool.connection() as conn:
            [stored] = await open_orders(conn, self.run, [order], self.clock())
        await self._write(self.run, stored, order, info, content)

    async def _continue(self, waiting: NightOrder, content: Content) -> None:
        """Write an open order of a night on, with its own topic; closed as flagged without a call when that topic is
        no longer an ``OK`` one a prompt may quote or its theme is gone."""
        stored = waiting.stored
        key, theme_id = stored.order.interest, stored.order.theme_id
        async with self.pool.connection() as conn:
            topic = (await topics(conn, [key])).get(key)
        info = content.themes[theme_id] if theme_id in content.tmap.themes else None  # live themes only
        if topic is None or topic.verdict != OK or not quoted_text(topic.text) or info is None:
            await self._close(stored, "its topic or its theme can no longer be written for")
            return
        order = replace(stored.order, topic=OwnTopic(topic.key, topic.text, topic.medical))
        await self._write(waiting.run, stored, order, info, content)

    async def _write(self, run: str, stored: StoredOrder, order: Order, info: ThemeInfo, content: Content) -> None:
        """Fulfil ``stored``, an open order of ``run`` whose ``order`` names its topic, as the pilot does: each attempt
        stored as it ends, an accepted exercise with the order's closing, an unfit one with its closing as unfit, and
        one an error from the AI cut off with its closing as flagged, counted among the night's errors in a row."""
        try:
            notes_serving(order, info)
            quoted_topic(order)
        except ValueError:
            await self._close(stored, "its theme's notes or its topic cannot serve it")
            return
        last = None
        if stored.attempts:
            async with self.pool.connection() as conn:
                last = await last_attempt(conn, stored.id)
        if last is not None and last.faults in ((UNFIT,), (AI_ERROR,)):  # such an order is closed, never continued
            async with self.pool.connection() as conn:
                await close_order(conn, stored.id, None, unfit=last.faults == (UNFIT,))
            return
        told = Lesson((), None) if last is None else lesson(order, last)
        async with self.pool.connection() as conn:
            stocked = await stocked_exercises(conn, info.theme.id)
        taken = {stock_key(each.kind, each.sentence, each.full_sentence) for each in stocked}
        avoid = [
            stock_text(each.kind, each.sentence, each.full_sentence) for each in stocked if each.kind is order.kind
        ]
        gate = _Gate(self, attempt_calls(order))
        try:
            result = await fulfil(
                gate,
                order,
                info,
                taken,
                random.Random(f"{self.seed}:{stored.id}").getrandbits(64),
                done=stored.attempts,
                avoid=tuple(avoid[:AVOID_MOST]),
                feedback=told.feedback,
                previous=told.previous,
                on_attempt=partial(self._store, run, stored, order, info, content.tmap.families),
                errors_end_order=True,
            )
        finally:
            gate.release()
        if result.error:
            self.errors += 1
            log.warning("night %s: order %d flagged: an error from the AI ended it", self.run, stored.id)
        elif result.draft is not None:
            self.errors = 0
        elif not result.unfit:
            async with self.pool.connection() as conn:
                await close_order(conn, stored.id, None)
            log.info("night %s: order %d flagged", self.run, stored.id)

    async def _store(
        self,
        run: str,
        stored: StoredOrder,
        order: Order,
        info: ThemeInfo,
        families: Mapping[str, str],
        attempt: Attempt,
    ) -> None:
        """Store ``attempt`` at ``stored``, and in the same transaction what becomes of the order: closed as unfit,
        flagged when an error from the AI cut the attempt off, or done with its exercise."""
        now = self.clock()
        async with self.pool.connection() as conn, conn.transaction():
            await record_attempt(conn, stored.id, attempt, now)
            if attempt.faults in ((UNFIT,), (AI_ERROR,)):
                await close_order(conn, stored.id, None, unfit=attempt.faults == (UNFIT,))
            elif attempt.accepted:
                assert attempt.draft is not None, "an accepted attempt has its draft"
                exercise = to_exercise(order, attempt.draft, info, f"ai-{run}-{stored.id}", self.seed + stored.id)
                await close_order(conn, stored.id, await add_exercise(conn, exercise, families))
        if attempt.faults == (UNFIT,):
            log.info("night %s: order %d answered unfit", self.run, stored.id)
        elif attempt.accepted:
            log.info("night %s: order %d done at attempt %d", self.run, stored.id, attempt.number)

    async def _close(self, stored: StoredOrder, why: str) -> None:
        async with self.pool.connection() as conn:
            await close_order(conn, stored.id, None)
        log.warning("night %s: order %d closed as flagged without a call: %s", self.run, stored.id, why)


class _Gate:
    """The night's meter as the attempts at one order see it: a writer's call opens an attempt, so it starts only
    before midnight UTC and when the pools can pay for every call the attempt may make (``attempt_calls``). Their
    reserves are then held for the attempt's calls until the next attempt opens or the gate is released, so that no
    check is refused for want of tokens once its draft was paid for."""

    def __init__(self, night: _Night, calls: Mapping[Step, int]) -> None:
        self.night = night
        self.calls = calls
        self.held: Hold | None = None

    def model_for(self, step: Step) -> str:
        return self.night.meter.model_for(step)

    async def ask(self, step: Step, instructions: str, prompt: str, schema: type[T]) -> Reply[T]:
        if step is Step.WRITE:
            self.release()  # the attempt before, if any, has ended
            if self.night.late():
                raise _Late
            self.held = self.night.meter.hold(self.calls, "an attempt")
        return await self.night.meter.ask(step, instructions, prompt, schema, held=self.held)

    def release(self) -> None:
        """Free what the attempt in hand did not use."""
        if self.held is not None:
            self.held.release()
            self.held = None


def _writable_themes(content: Content) -> dict[str, ThemeInfo]:
    """The live themes the night may write on: with writer notes an order can be dealt from, and no ``UNSETTLED``
    doubt."""
    writable = {}
    for theme_id in content.tmap.themes:
        info = content.themes[theme_id]
        if info.notes is None or UNSETTLED in info.doubts:
            continue
        try:
            next_order(info, "general", 0, 0)
        except ValueError:  # notes with no slot to deal from, or that tie a contrast entry to no mistake
            continue
        writable[theme_id] = info
    return writable


def _pair_seed(seed: int, key: str, theme_id: str) -> int:
    """The seed of the endless sequence of orders of a pair: drawn from ``seed``, the key and the theme alone, so that
    every night and every process deals the same sequence."""
    return random.Random(f"{seed}:{key}:{theme_id}").getrandbits(64)


def _pool_line(pool: Mapping[str, Any], one: bool) -> str:
    named = "the one pool, the writer's and the checkers'," if one else f"the {pool['pool']}'s pool"
    return f"Tokens of {named} ({pool['model']}): {pool['spent']} of {pool['limit']}\n"


# Starting the night from the worker


class Job(Protocol):
    def __call__(
        self,
        pool: Pool,
        ai: Ai,
        writer_tokens: int,
        checker_tokens: int,
        clock: Callable[[], datetime],
        *,
        seed: int = ...,
    ) -> Awaitable[str]: ...


class NightStarter:
    """Starts the night's job (``run_night``) from the worker's loop, beside the ticks, which it never stops: at or
    after ``NIGHT_START`` UTC, once per UTC date. A night that returned ``BUSY``, and a job that failed before it could
    end its night (logged by the error's class), is tried again ``RETRY`` later the same date. The client is built at
    the first start, and kept for the next nights."""

    def __init__(
        self,
        pool: Pool,
        make_ai: Callable[[], Ai],
        writer_tokens: int,
        checker_tokens: int,
        clock: Callable[[], datetime],
        *,
        job: Job = run_night,
        seed: int = 1,
    ) -> None:
        self._pool, self._make_ai, self._clock, self._job, self._seed = pool, make_ai, clock, job, seed
        self._tokens = (writer_tokens, checker_tokens)
        self._ai: Ai | None = None
        self._task: asyncio.Task[None] | None = None
        self._done: date | None = None  # the last date whose night ended
        self._retry_at: datetime | None = None

    def poke(self, now: datetime) -> None:
        """Start tonight's night in the background when it is due at ``now``: at or after ``NIGHT_START`` UTC, no night
        running, tonight's not ended, and no retry waited for."""
        if self._task is not None and not self._task.done():
            return
        now = now.astimezone(UTC)
        if now.time() < NIGHT_START or self._done == now.date():
            return
        if self._retry_at is not None and now < self._retry_at:
            return
        self._task = asyncio.get_running_loop().create_task(self._night(now.date()))

    async def join(self) -> None:
        """Wait for the night running, if any, to end."""
        if self._task is not None:
            await asyncio.gather(self._task, return_exceptions=True)

    async def aclose(self) -> None:
        """Stop the night running, if any (its lease then lapses and the next start goes on with it), and close the
        client."""
        task, self._task = self._task, None
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        ai, self._ai = self._ai, None
        if ai is not None:
            await _close(ai)

    async def _night(self, day: date) -> None:
        ended = await _caught(self._run())
        if isinstance(ended, Exception):  # by its class only: its text may hold a key or a learner's text
            self._retry_at = self._clock() + RETRY
            log.error("the night's job failed, %s; it is tried again in %s", type(ended).__name__, RETRY)
            return
        if ended == BUSY:
            self._retry_at = self._clock() + RETRY
            return
        self._done = day

    async def _run(self) -> str:
        if self._ai is None:
            self._ai = self._make_ai()
        writer_tokens, checker_tokens = self._tokens
        return await self._job(self._pool, self._ai, writer_tokens, checker_tokens, self._clock, seed=self._seed)


def night_off(settings: Settings) -> str | None:
    """Why the night's writing is off with ``settings``, in one line that names the setting at fault and never its
    value; None when it is on."""
    if settings.openai_content_key is None:
        return "COACH_OPENAI_CONTENT_KEY is not set"
    if settings.night_tokens <= 0:
        return "COACH_NIGHT_TOKENS is 0"
    two = settings.ai_writer_model != settings.ai_checker_model
    if two and settings.night_check_tokens <= 0:
        return "COACH_NIGHT_CHECK_TOKENS is 0, and the checks have a model of their own"
    for name, model in (
        ("COACH_AI_WRITER_MODEL", settings.ai_writer_model),
        ("COACH_AI_CHECKER_MODEL", settings.ai_checker_model),
    ):
        if model not in PRICES:
            return f"{name} names the model {model!r}, which has no price in src/coach/ai/prices.py"
    effort = settings.ai_write_effort
    if effort is not None and effort not in EFFORTS:
        return f"COACH_AI_WRITE_EFFORT names the reasoning effort {effort!r}, which the OpenAI SDK does not know"
    return None


def night_starter(
    settings: Settings, pool: Pool, clock: Callable[[], datetime], *, client: Callable[..., Ai] | None = None
) -> NightStarter | None:
    """The worker's ``NightStarter``, from ``settings``; None, with one info line that says why, when the night is off
    (``night_off``), and then no client is built. ``client`` builds the OpenAI client, called as ``OpenAiClient`` (the
    default) is; a test's fake takes its place."""
    why = night_off(settings)
    if why is not None:
        log.info("the night's writing is off: %s", why)
        return None
    make = OpenAiClient if client is None else client
    return NightStarter(
        pool, partial(_client, settings, make), settings.night_tokens, settings.night_check_tokens, clock
    )


def _client(settings: Settings, make: Callable[..., Ai]) -> Ai:
    """The OpenAI client the night asks through, built by ``make`` from ``settings``, which ``night_off`` passed."""
    assert settings.openai_content_key is not None, "the night is on only with the key"
    return make(
        settings.openai_content_key,
        writer_model=settings.ai_writer_model,
        checker_model=settings.ai_checker_model,
        write_effort=settings.ai_write_effort or EFFORT[Step.WRITE],
        timeout=WRITE_TIMEOUT,
        check_timeout=CHECK_TIMEOUT,
        max_retries=0,
    )


async def _close(client: Ai) -> None:
    """Close ``client`` when it can be closed, as an ``OpenAiClient``, which holds connections, can."""
    aclose = getattr(client, "aclose", None)
    if aclose is not None:
        await aclose()


# The command

ENV_FILE = Path(".env")
EXIT_FAILED = 1  # a setting is missing, the night is off, or it ended on an error
EXIT_REFUSED = 2  # another machine's database without --allow-remote, or another process holds tonight's lease
EXIT_STOPPED = 3  # a pool's limit, OpenAI's quota or midnight UTC stopped it
_EXITS = {FINISHED: 0, BUDGET: EXIT_STOPPED, QUOTA: EXIT_STOPPED, LATE: EXIT_STOPPED, ERROR: EXIT_FAILED}


def main(argv: list[str], *, env: Mapping[str, str] | None = None, client: Callable[..., Ai] | None = None) -> int:
    """The command of the module's docstring: tonight's night, once, by hand; returns its exit code. 0: it finished
    (or had finished before). ``EXIT_STOPPED``: a pool's limit, OpenAI's quota or midnight UTC stopped it.
    ``EXIT_FAILED``: settings it cannot read, the night is off (``night_off`` says why), or it ended on an error.
    ``EXIT_REFUSED``: a database on another machine without ``--allow-remote``, before it connects, or another process
    holds tonight's lease (and argparse's own refusals). The report is logged; the last line on stderr says how it
    ended.

    ``env`` given: the settings come from it alone, and no ``.env`` is opened. ``client`` builds the OpenAI client,
    called as ``OpenAiClient`` (the default) is; a test's fake takes its place."""
    args = _parser().parse_args(argv)
    if env is None:
        env = {**(read_env_file(ENV_FILE) if ENV_FILE.exists() else {}), **os.environ}
    try:
        settings = Settings.from_env(env)
    except SettingsError as error:  # it names the variable, never its value
        return _end(EXIT_FAILED, str(error))
    host = conninfo_to_dict(settings.database_url).get("host")  # read already by the settings
    if host not in LOCAL_HOSTS and not args.allow_remote:
        return _end(
            EXIT_REFUSED, f"refusing to write tonight's exercises on the database at {host}: pass --allow-remote"
        )
    why = night_off(settings)
    if why is not None:
        return _end(EXIT_FAILED, f"the night's writing is off: {why}")
    make = OpenAiClient if client is None else client
    ended = asyncio.run(_command(settings, make))
    if ended == BUSY:
        return _end(EXIT_REFUSED, "another process holds tonight's lease: nothing was done")
    return _end(_EXITS.get(ended, EXIT_FAILED), f"tonight's night ended as {ended}")


async def _command(settings: Settings, make: Callable[..., Ai]) -> str:
    """Run tonight's night through a client ``make`` builds; the client and the pool are closed on every way out."""
    pool = await open_pool(settings.database_url)
    try:
        ai = _client(settings, make)
        try:
            return await run_night(pool, ai, settings.night_tokens, settings.night_check_tokens, _now)
        finally:
            await _close(ai)
    finally:
        await pool.close()


def _now() -> datetime:
    return datetime.now(UTC)


def _end(code: int, line: str) -> int:
    print(line, file=sys.stderr)
    return code


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m coach.pipeline.night",
        description="Write tonight's exercises for learners' own topics, once, within the night's limits of tokens.",
    )
    parser.add_argument("--allow-remote", action="store_true", help="allow a database host other than this machine")
    return parser


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)  # on stderr
    sys.exit(main(sys.argv[1:]))
