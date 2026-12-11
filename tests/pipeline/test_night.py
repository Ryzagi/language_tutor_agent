"""The night's writing: exercises for learners' own topics only, dealt pair by pair to the least unseen stock, within
two pools of tokens, under a lease, read back and continued when started again the same night; and the worker's
starter, which starts it once a night and is never stopped by it.

Every test asks a fake AI: none reaches OpenAI, and the real client is never built (see conftest.py)."""

import asyncio
import logging
import re
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from psycopg.types.json import Jsonb
from pydantic import BaseModel

from coach.ai import openai_client
from coach.ai.api import WRITER_STEPS, AiError, AiOutOfQuota, Step, Usage
from coach.content.model import Content, ThemeInfo
from coach.content.topics import OwnTopic, normalise_topic, quoted_text, topic_key
from coach.engine.levels import Level
from coach.engine.notebook import Notebook, ThemeState, progress_of, with_progress
from coach.engine.session import new_notebook
from coach.pipeline import night
from coach.pipeline.candidate import CandidateDraft, to_exercise
from coach.pipeline.checks import Fit, Flags, Pick, Safe
from coach.pipeline.night import (
    BUDGET,
    BUSY,
    ERROR,
    FINISHED,
    LATE,
    LEASE,
    NIGHT_START,
    QUOTA,
    RETRY,
    NightStarter,
    _pair_seed,
    main,
    night_name,
    night_off,
    night_starter,
    run_night,
)
from coach.pipeline.orders import next_order
from coach.pipeline.screen import TopicVerdict
from coach.settings import Settings
from coach.store.content import load_content
from coach.store.db import Pool
from coach.store.night import claim_night, end_night, failing_pairs, renew_lease, run_tokens
from coach.store.notes import set_doubts, set_notes
from coach.store.pipeline import add_exercise
from coach.store.topics import retired_pairs
from tests.pipeline.fake_ai import USAGE, AnsweringAi, Call
from tests.pipeline.samples import draft_for, notes_for, order_for
from tests.shell.conftest import T0, Clock, make_learner

NIGHT = datetime(2026, 12, 11, 0, 10, tzinfo=UTC)  # 00:10 UTC: the night of 2026-12-11 starts
RUN = "night-20261211"
DAY = timedelta(days=1)
THEME = "b1-present-perfect"  # B1: an order has four options, so an accepted attempt makes nine calls
OTHER = "b1-perfect-or-past"
BARE = "b1-passive"  # a theme the tests never give notes
DOTA, CHESS = "Dota 2", "Шахматы"
WRITER, CHECKER = "gpt-5.4", "gpt-5.4-mini"
PLENTY = 10_000_000
RIGHT = "walks"  # the right option of every fill_gap draft of ``draft_for``
NAMES = ("Anna", "Boris", "Clara", "Denis", "Elena", "Fedor", "Galina", "Igor")
ACCEPTED = [  # the calls of an attempt accepted at a B1 fill_gap order
    Step.WRITE,
    Step.SENSE,
    Step.SOLVE,
    Step.SOLVE,
    Step.PAIRWISE,
    Step.PAIRWISE,
    Step.PAIRWISE,
    Step.EXPLAIN,
    Step.SAFETY,
]
OK_TOPIC = TopicVerdict(ok=True, medical=False, why="")
LOGGER = "coach.pipeline.night"


class Crash(BaseException):
    """The process dies in the middle of a call: nothing after it runs, and the night is not ended."""


def fair(call: Call, right: str = RIGHT) -> BaseModel:
    """A fair checker's answer to a check of a draft whose right option is ``right``."""
    if call.step is Step.SOLVE:
        shown = re.findall(r"^(\d+)\. (.+)$", call.prompt, flags=re.MULTILINE)
        [number] = [int(number) for number, text in shown if text == right]
        return Pick(choice=number, more_than_one_fits=False)
    if call.step is Step.PAIRWISE:
        return Fit(fits="first" if f"first: {right}" in call.prompt.splitlines() else "second")
    if call.step is Step.EXPLAIN:
        return Flags(flags=[], translation=None, gloss=None)
    assert call.step is Step.SAFETY, call.step
    return Safe(ok=True, why="")


class Answers:
    """The answers of a night: the n-th WRITE call gets ``writes[n]``, or a good draft set in a name of its own once
    they are used up; a SCREEN call ``screen``, or what ``screen(call)`` gives when it is a function; every check a
    fair checker's, who knows the right option of the last draft written. ``before(call)`` is called first."""

    def __init__(
        self,
        info: ThemeInfo,
        writes: Sequence[CandidateDraft | BaseException] = (),
        screen: BaseModel | BaseException | Callable[[Call], Any] = OK_TOPIC,
        before: Callable[[Call], None] | None = None,
    ) -> None:
        good = draft_for(order_for(info), info)
        self.writes = [*writes, *(set_in(good, name) for name in NAMES)]
        self.written = 0
        self.screen = screen
        self.before = before
        self.right = RIGHT

    def __call__(self, call: Call) -> Any:
        if self.before is not None:
            self.before(call)
        if call.step is Step.SCREEN:
            return self.screen(call) if callable(self.screen) else self.screen
        if call.step is Step.WRITE:
            self.written += 1
            reply = self.writes[self.written - 1]
            if isinstance(reply, BaseException) and not isinstance(reply, Exception):
                raise reply  # a crash, raised from inside the call
            if isinstance(reply, CandidateDraft):
                self.right = next((option.text for option in reply.options if option.right), RIGHT)
            return reply
        return fair(call, self.right)


class Fake(AnsweringAi):
    """An ``AnsweringAi`` whose writer steps ask ``writer`` and every other step ``checker``, as the OpenAI client's
    do."""

    def __init__(self, answers: Answers, writer: str = WRITER, checker: str = WRITER, usage: Usage = USAGE) -> None:
        super().__init__(answers, usage=usage, model=checker)
        self.writer = writer

    def model_for(self, step: Step) -> str:
        return self.writer if step in WRITER_STEPS else self.model


def set_in(draft: CandidateDraft, name: str) -> CandidateDraft:
    """``draft`` set in a sentence about ``name``, with the same options: it passes the free checks too."""
    return draft.model_copy(
        update={
            "sentence": draft.sentence.replace("She", name, 1),
            "full_sentence": draft.full_sentence.replace("She", name, 1),
        }
    )


def two_right(draft: CandidateDraft) -> CandidateDraft:
    """``draft`` with its first wrong option marked right as well: a free fault, so no check is paid for."""
    right, first_wrong, *rest = draft.options
    return draft.model_copy(update={"options": [right, first_wrong.model_copy(update={"right": True}), *rest]})


def unfit(draft: CandidateDraft) -> CandidateDraft:
    return draft.model_copy(update={"unfit": "No natural sentence fits these mistakes."})


def steps(ai: AnsweringAi) -> list[Step]:
    return [call.step for call in ai.calls]


def active_in(content: Content, *theme_ids: str) -> Notebook:
    """A B1 notebook whose active themes are ``theme_ids`` and no others."""
    nb = new_notebook(Level.B1, content.tmap)
    for progress in list(nb.progress.values()):
        if progress.state is ThemeState.ACTIVE:
            nb = with_progress(nb, replace(progress, state=ThemeState.IN_PLAN))
    for theme_id in theme_ids:
        nb = with_progress(nb, replace(progress_of(nb, theme_id), state=ThemeState.ACTIVE, started_on=1))
    return nb


async def rows(pool: Pool, query: str, *args: Any) -> list[dict[str, Any]]:
    async with pool.connection() as conn:
        return await (await conn.execute(query, args or None)).fetchall()


async def learner(
    pool: Pool,
    content: Content,
    tg: int,
    topic: str | None = DOTA,
    themes: Sequence[str] = (THEME,),
    answered: datetime | None = NIGHT - DAY,
    interests: Sequence[str] = ("general", "custom"),
) -> int:
    """A learner with his own topic ``topic`` among ``interests``, ``themes`` active, and his last answer at
    ``answered`` (None: never)."""
    made = await make_learner(
        pool, content, tg_user_id=tg, nb=active_in(content, *themes), interests=list(interests), custom_interest=topic
    )
    if answered is not None:
        [exercise] = await rows(pool, "select id from coach.exercise where theme_id = 'a0-to-be' order by id limit 1")
        async with pool.connection() as conn:
            await conn.execute(
                "insert into coach.sent (learner_id, serial, exercise_id, learner_day, purpose, request, sent_at,"
                " answered_at) values (%s, 1, %s, 1, 'main', %s, %s, %s)",
                (made.id, exercise["id"], Jsonb({}), answered, answered),
            )
    return made.id


async def given_notes(pool: Pool, *theme_ids: str) -> ThemeInfo:
    """The notes of ``notes_for`` stored and audited for each theme; the first theme as stored."""
    async with pool.connection() as conn:
        content = await load_content(conn)
        for theme_id in theme_ids:
            content = await set_notes(conn, theme_id, notes_for(content, theme_id), {}, T0)
            await set_doubts(conn, theme_id, (), T0)
        return (await load_content(conn)).themes[theme_ids[0]]


async def screened(pool: Pool, text: str, verdict: str) -> None:
    async with pool.connection() as conn:
        await conn.execute(
            "insert into coach.topic (key, norm, text, verdict, created_at) values (%s, %s, %s, %s, %s)",
            (topic_key(text), normalise_topic(text), quoted_text(text), verdict, T0),
        )


def known_orders(monkeypatch: pytest.MonkeyPatch) -> None:
    """The night deals every order as ``order_for`` shapes one on its theme, set in its pair's topic, so that the
    drafts of ``Answers`` fit."""

    def dealt(info: ThemeInfo, interest: str, k: int, seed: int, topic: OwnTopic | None = None) -> Any:
        return order_for(info, interest=interest, topic=topic)

    monkeypatch.setattr(night, "next_order", dealt)


async def orders(pool: Pool) -> list[dict[str, Any]]:
    return await rows(
        pool,
        "select id, run, interest, theme_id, kind, mistakes, status, exercise_id from coach.write_order order by id",
    )


async def night_row(pool: Pool) -> dict[str, Any]:
    [row] = await rows(pool, "select run, limit_tokens, ended, ended_at, report from coach.night_run")
    return row


async def write_night(
    pool: Pool, ai: Fake, clock: Callable[[], datetime] | None = None, writer: int = PLENTY, checker: int = PLENTY
) -> str:
    return await run_night(pool, ai, writer, checker, clock or (lambda: NIGHT))


# What the night writes, and for whom


async def test_it_writes_only_for_own_topics_on_active_themes_of_learners_who_answered_lately(
    pool, content, monkeypatch
):
    info = await given_notes(pool, THEME, OTHER)
    known_orders(monkeypatch)
    monkeypatch.setattr(night, "ENOUGH", 1)
    await learner(pool, content, 1001)  # Dota 2 on THEME, answered yesterday
    await learner(pool, content, 1002, topic=CHESS, answered=NIGHT - 4 * DAY)  # silent for four days
    await learner(pool, content, 1003, topic=CHESS, interests=("lol",))  # his topic is not among his interests
    await learner(pool, content, 1004, topic=None, interests=("general",))
    ai = Fake(Answers(info))
    assert await write_night(pool, ai) == FINISHED
    assert steps(ai) == [Step.SCREEN, *ACCEPTED]
    [order] = await orders(pool)
    assert (order["run"], order["interest"], order["theme_id"], order["status"]) == (
        RUN,
        topic_key(DOTA),
        THEME,
        "done",
    )
    [exercise] = await rows(pool, "select key, interest, origin, status from coach.exercise where origin = 'pipeline'")
    assert exercise == {
        "key": f"ai-{RUN}-{order['id']}",
        "interest": topic_key(DOTA),
        "origin": "pipeline",
        "status": "live",
    }
    assert [row["key"] for row in await rows(pool, "select key from coach.topic")] == [topic_key(DOTA)]
    write = next(call for call in ai.calls if call.step is Step.WRITE)
    assert "He typed it himself: «Dota 2»." in write.prompt


async def test_a_theme_without_notes_is_skipped_with_no_call(pool, content):
    info = await given_notes(pool, OTHER)  # another theme has notes; his active one has none
    await learner(pool, content, 1001, themes=(BARE,))
    ai = Fake(Answers(info))
    assert await write_night(pool, ai) == FINISHED
    assert ai.calls == [] and await orders(pool) == []
    assert (await night_row(pool))["ended"] == FINISHED


async def test_a_topic_a_prompt_cannot_quote_gets_no_screening_and_no_order(pool, content):
    info = await given_notes(pool, THEME)
    await learner(pool, content, 1001, topic="<<>>")
    assert topic_key("<<>>") is not None and quoted_text("<<>>") == ""
    ai = Fake(Answers(info))
    assert await write_night(pool, ai) == FINISHED
    assert ai.calls == [] and await rows(pool, "select key from coach.topic") == []


async def test_learners_with_the_same_normal_form_share_one_topic(pool, content, monkeypatch):
    info = await given_notes(pool, THEME)
    known_orders(monkeypatch)
    monkeypatch.setattr(night, "ENOUGH", 1)
    await learner(pool, content, 1001, topic="Dota 2")
    await learner(pool, content, 1002, topic="  DOTA   2 ")
    ai = Fake(Answers(info))
    assert await write_night(pool, ai) == FINISHED
    assert steps(ai) == [Step.SCREEN, *ACCEPTED]  # one screening, one order: both learners see it unseen
    assert [row["text"] for row in await rows(pool, "select text from coach.topic")] == ["Dota 2"]


async def test_the_pair_with_the_least_unseen_stock_comes_first(pool, content, monkeypatch):
    info = await given_notes(pool, THEME)
    known_orders(monkeypatch)
    monkeypatch.setattr(night, "ENOUGH", 2)
    await learner(pool, content, 1001, topic=DOTA)
    await learner(pool, content, 1002, topic=CHESS)
    await screened(pool, DOTA, "ok")
    await screened(pool, CHESS, "ok")
    dota = OwnTopic(topic_key(DOTA), DOTA, False)
    good = draft_for(order_for(info), info)
    async with pool.connection() as conn:  # Dota 2 has one exercise its learner has not seen
        order = order_for(info, interest=dota.key, topic=dota)
        exercise = to_exercise(order, set_in(good, "Zoya"), info, "before-1", 1)
        await add_exercise(conn, exercise, content.tmap.families)
    ai = Fake(Answers(info))
    assert await write_night(pool, ai) == FINISHED
    # Chess (0 unseen) first; then 1 and 1, the tie to Dota with fewer orders tonight; then Chess; then both have 2
    assert [order["interest"] for order in await orders(pool)] == [topic_key(CHESS), dota.key, topic_key(CHESS)]
    assert steps(ai) == ACCEPTED * 3  # both topics were screened before


async def test_a_pair_with_enough_unseen_exercises_gets_no_order(pool, content, monkeypatch):
    info = await given_notes(pool, THEME)
    monkeypatch.setattr(night, "ENOUGH", 1)
    await learner(pool, content, 1001)
    await screened(pool, DOTA, "ok")
    dota = OwnTopic(topic_key(DOTA), DOTA, False)
    async with pool.connection() as conn:
        exercise = to_exercise(
            order_for(info, interest=dota.key, topic=dota), draft_for(order_for(info), info), info, "k", 1
        )
        await add_exercise(conn, exercise, content.tmap.families)
    ai = Fake(Answers(info))
    assert await write_night(pool, ai) == FINISHED
    assert ai.calls == [] and await orders(pool) == []


async def test_orders_are_dealt_as_the_pair_s_endless_sequence(pool, content):
    """With the real dealing: the pair's orders are its sequence's orders 0, 1, ... by the pair's own seed; here each
    is answered unfit, and the second unfit order retires the pair."""
    info = await given_notes(pool, THEME)
    await learner(pool, content, 1001)
    await screened(pool, DOTA, "ok")
    good = draft_for(order_for(info), info)
    ai = Fake(Answers(info, writes=[unfit(good), unfit(good)]))
    assert await write_night(pool, ai) == FINISHED
    assert steps(ai) == [Step.WRITE, Step.WRITE]
    dota = OwnTopic(topic_key(DOTA), DOTA, False)
    expected = [next_order(info, dota.key, k, _pair_seed(1, dota.key, THEME), dota) for k in range(2)]
    stored = await orders(pool)
    assert [(row["kind"], tuple(row["mistakes"]), row["status"]) for row in stored] == [
        (order.kind.value, order.mistakes, "unfit") for order in expected
    ]


# Screening


async def test_a_topic_is_screened_once_before_its_first_order(pool, content, monkeypatch):
    info = await given_notes(pool, THEME)
    known_orders(monkeypatch)
    monkeypatch.setattr(night, "ENOUGH", 1)
    await learner(pool, content, 1001)
    ai = Fake(Answers(info, screen=TopicVerdict(ok=True, medical=True, why="")))
    assert await write_night(pool, ai) == FINISHED
    assert steps(ai)[0] is Step.SCREEN and steps(ai).count(Step.SCREEN) == 1
    [topic] = await rows(pool, "select verdict, medical, run, screened_at from coach.topic")
    assert topic == {"verdict": "ok", "medical": True, "run": RUN, "screened_at": NIGHT}
    write = next(call for call in ai.calls if call.step is Step.WRITE)
    assert "Medicine:" in write.prompt  # a topic screened medical is written as medicine is


@pytest.mark.parametrize("before", [None, "rejected"], ids=["screened-tonight", "rejected-before"])
async def test_a_rejected_topic_gets_no_order(pool, content, before):
    info = await given_notes(pool, THEME)
    await learner(pool, content, 1001)
    if before is not None:
        await screened(pool, DOTA, before)
    ai = Fake(Answers(info, screen=TopicVerdict(ok=False, medical=False, why="It names gambling.")))
    assert await write_night(pool, ai) == FINISHED
    assert steps(ai) == ([] if before else [Step.SCREEN])
    assert await orders(pool) == []
    [topic] = await rows(pool, "select verdict from coach.topic")
    assert topic["verdict"] == "rejected"


# The two pools


@pytest.mark.parametrize(("writer", "checker"), [(10_000, 2_500_000), (250_000, 20_000)], ids=["writer", "checker"])
async def test_a_pool_that_cannot_pay_for_an_attempt_stops_the_night_before_its_writer_is_paid(
    pool, content, monkeypatch, writer, checker
):
    """The writer's pool cannot pay for one writer call (16000), or the checkers' for an attempt's checks (30000 at
    four options): the night ends as budget with the other pool nearly unspent, and no draft is paid for without its
    checks."""
    info = await given_notes(pool, THEME)
    known_orders(monkeypatch)
    await learner(pool, content, 1001)
    ai = Fake(Answers(info), writer=WRITER, checker=CHECKER)
    assert await write_night(pool, ai, writer=writer, checker=checker) == BUDGET
    assert steps(ai) == [Step.SCREEN]  # the screening is the checkers' and fits; the attempt is not started
    assert await orders(pool) == []  # nothing is dealt that cannot be written
    report = (await night_row(pool))["report"]
    assert report["ended"] == BUDGET
    assert report["pools"] == [
        {"pool": "writer", "model": WRITER, "spent": 0, "limit": writer},
        {"pool": "checker", "model": CHECKER, "spent": 150, "limit": checker},
    ]


async def test_the_checks_draw_on_their_own_pool_and_the_writer_on_its_own(pool, content, monkeypatch):
    info = await given_notes(pool, THEME)
    known_orders(monkeypatch)
    await learner(pool, content, 1001)
    # the writer's pool pays for one writer call (16000) and not two; the checkers' for many attempts
    ai = Fake(Answers(info), writer=WRITER, checker=CHECKER)
    assert await write_night(pool, ai, writer=16_100, checker=PLENTY) == BUDGET
    assert steps(ai) == [Step.SCREEN, *ACCEPTED]
    async with pool.connection() as conn:
        assert await run_tokens(conn, RUN) == {CHECKER: 9 * 150, WRITER: 150}  # the screening and eight checks


async def test_with_one_model_every_call_draws_on_the_one_pool(pool, content, monkeypatch):
    """One model writes and checks: the screening (150), one attempt (1350) and the reserve of the next attempt
    (46000 at four options) would cross 47000, so one exercise is written; COACH_NIGHT_CHECK_TOKENS is not used."""
    info = await given_notes(pool, THEME)
    known_orders(monkeypatch)
    await learner(pool, content, 1001)
    ai = Fake(Answers(info), writer=WRITER, checker=WRITER)
    assert await write_night(pool, ai, writer=47_000, checker=0) == BUDGET
    assert steps(ai) == [Step.SCREEN, *ACCEPTED]
    assert [order["status"] for order in await orders(pool)] == ["done"]
    report = (await night_row(pool))["report"]
    assert report["pools"] == [{"pool": "writer", "model": WRITER, "spent": 1500, "limit": 47_000}]


async def test_a_limit_of_20000_tokens_stops_before_a_call_that_could_cross_it(pool, content, monkeypatch):
    info = await given_notes(pool, THEME)
    known_orders(monkeypatch)
    await learner(pool, content, 1001)
    ai = Fake(Answers(info))
    assert await write_night(pool, ai, writer=20_000) == BUDGET
    assert steps(ai) == [Step.SCREEN]  # 150 used: an attempt's 46000 could cross 20000
    assert (await night_row(pool))["limit_tokens"] == 20_000


# Started again the same night


async def test_a_restart_reads_the_spend_back_and_continues_the_open_order_without_screening_again(
    pool, content, monkeypatch
):
    info = await given_notes(pool, THEME)
    known_orders(monkeypatch)
    monkeypatch.setattr(night, "ENOUGH", 1)
    await learner(pool, content, 1001)
    good = draft_for(order_for(info), info)
    first = Fake(Answers(info, writes=[two_right(good), Crash()]))
    with pytest.raises(Crash):
        await write_night(pool, first, writer=PLENTY)
    assert steps(first) == [Step.SCREEN, Step.WRITE, Step.WRITE]  # the second writer call died in flight
    [order] = await orders(pool)
    assert order["status"] == "open"
    async with pool.connection() as conn:
        assert await run_tokens(conn, RUN) == {WRITER: 300}  # the screening and the first writer call
    assert (await night_row(pool))["ended"] is None
    # Within the lease another start is busy and does nothing.
    busy = Fake(Answers(info))
    assert await write_night(pool, busy, clock=lambda: NIGHT + timedelta(minutes=5)) == BUSY
    assert busy.calls == []
    # Once it lapsed, a start whose limit is all but spent by the stored spend writes nothing.
    later = NIGHT + LEASE
    short = Fake(Answers(info))
    assert await write_night(pool, short, clock=lambda: later, writer=46_000 + 299) == BUDGET
    assert short.calls == []
    assert (await night_row(pool))["ended"] == BUDGET


async def test_a_restart_continues_the_open_order_from_its_last_attempt(pool, content, monkeypatch):
    info = await given_notes(pool, THEME)
    known_orders(monkeypatch)
    monkeypatch.setattr(night, "ENOUGH", 1)
    await learner(pool, content, 1001)
    good = draft_for(order_for(info), info)
    first = Fake(Answers(info, writes=[two_right(good), Crash()]))
    with pytest.raises(Crash):
        await write_night(pool, first)
    again = Fake(Answers(info))
    assert await write_night(pool, again, clock=lambda: NIGHT + LEASE) == FINISHED
    assert steps(again) == ACCEPTED  # no screening again, no new order
    [order] = await orders(pool)
    assert order["status"] == "done"
    attempts = await rows(pool, "select number, faults, accepted from coach.write_attempt order by number")
    assert [(row["number"], row["faults"][:1], row["accepted"]) for row in attempts] == [
        (1, ["one-right"], False),  # with the free faults that follow from it
        (2, [], True),
    ]
    write = again.calls[0].prompt
    assert "The previous attempt at this exercise gave this draft:" in write and "one-right" in write


async def test_an_open_order_left_by_an_earlier_night_is_finished_before_a_new_one_is_dealt(pool, content, monkeypatch):
    info = await given_notes(pool, THEME)
    known_orders(monkeypatch)
    monkeypatch.setattr(night, "ENOUGH", 1)
    await learner(pool, content, 1001, answered=NIGHT - DAY)
    good = draft_for(order_for(info), info)
    yesterday = NIGHT - DAY
    first = Fake(Answers(info, writes=[two_right(good), Crash()]))
    with pytest.raises(Crash):
        await write_night(pool, first, clock=lambda: yesterday)
    again = Fake(Answers(info))
    assert await write_night(pool, again) == FINISHED
    assert steps(again) == ACCEPTED
    [order] = await orders(pool)
    assert (order["run"], order["status"]) == (night_name(yesterday.date()), "done")
    [exercise] = await rows(pool, "select key from coach.exercise where origin = 'pipeline'")
    assert exercise["key"] == f"ai-{night_name(yesterday.date())}-{order['id']}"
    spent = await rows(pool, "select run, count(*) as calls from coach.ai_spend group by run order by run")
    assert [(row["run"], row["calls"]) for row in spent] == [(night_name(yesterday.date()), 2), (RUN, 9)]


async def test_a_night_that_has_ended_is_not_started_again(pool, content, monkeypatch):
    info = await given_notes(pool, THEME)
    known_orders(monkeypatch)
    monkeypatch.setattr(night, "ENOUGH", 1)
    await learner(pool, content, 1001)
    assert await write_night(pool, Fake(Answers(info))) == FINISHED
    again = Fake(Answers(info))
    assert await write_night(pool, again, clock=lambda: NIGHT + timedelta(hours=2)) == FINISHED
    assert again.calls == []


async def test_a_lease_is_taken_over_once_it_lapsed_and_the_old_holder_can_neither_renew_nor_end_it(pool):
    async with pool.connection() as conn:
        held = await claim_night(conn, RUN, 1000, NIGHT, LEASE)
        assert held == NIGHT + LEASE
        assert await claim_night(conn, RUN, 1000, NIGHT + LEASE - timedelta(seconds=1), LEASE) is None
        taken = await claim_night(conn, RUN, 1000, NIGHT + LEASE, LEASE)
        assert taken == NIGHT + 2 * LEASE
        assert await renew_lease(conn, RUN, held, NIGHT + LEASE, LEASE) is None
        assert not await end_night(conn, RUN, held, FINISHED, None, NIGHT + LEASE)
        assert await end_night(conn, RUN, taken, FINISHED, {"ended": FINISHED}, NIGHT + LEASE)
        assert await claim_night(conn, RUN, 1000, NIGHT + 9 * LEASE, LEASE) is None  # an ended night stays ended


# Unfit answers


async def test_one_unfit_order_does_not_retire_a_pair(pool, content, monkeypatch):
    info = await given_notes(pool, THEME)
    known_orders(monkeypatch)
    monkeypatch.setattr(night, "ENOUGH", 2)  # the unfit order counts as failed tonight: 1 below 2, so one more
    await learner(pool, content, 1001)
    await screened(pool, DOTA, "ok")
    good = draft_for(order_for(info), info)
    ai = Fake(Answers(info, writes=[unfit(good), set_in(good, "Petr")]))
    assert await write_night(pool, ai) == FINISHED
    assert steps(ai) == [Step.WRITE, *ACCEPTED]  # the pair got its next order, and it was written
    assert [order["status"] for order in await orders(pool)] == ["unfit", "done"]
    async with pool.connection() as conn:
        assert await retired_pairs(conn) == set()


async def test_two_unfit_orders_retire_the_pair(pool, content, monkeypatch):
    info = await given_notes(pool, THEME)
    known_orders(monkeypatch)
    await learner(pool, content, 1001)
    await screened(pool, DOTA, "ok")
    good = draft_for(order_for(info), info)
    ai = Fake(Answers(info, writes=[unfit(good), unfit(good)]))
    assert await write_night(pool, ai) == FINISHED
    assert steps(ai) == [Step.WRITE, Step.WRITE]
    assert [order["status"] for order in await orders(pool)] == ["unfit", "unfit"]
    async with pool.connection() as conn:
        assert await retired_pairs(conn) == {(topic_key(DOTA), THEME)}
    again = Fake(Answers(info))
    assert await write_night(pool, again, clock=lambda: NIGHT + DAY) == FINISHED  # the next night too
    assert again.calls == []


async def test_retired_pairs_counts_unfit_orders_only_from_two(pool, content):
    info = await given_notes(pool, THEME)
    async with pool.connection() as conn:
        for interest, theme_id, status in [
            ("own-aaaaaaaaaaaaaaaa", THEME, "unfit"),
            ("own-aaaaaaaaaaaaaaaa", THEME, "flagged"),
            ("own-bbbbbbbbbbbbbbbb", THEME, "unfit"),
            ("own-bbbbbbbbbbbbbbbb", THEME, "unfit"),
            ("own-bbbbbbbbbbbbbbbb", OTHER, "unfit"),
        ]:
            await conn.execute(
                "insert into coach.write_order (run, theme_id, kind, interest, options, mistakes, contrast, status,"
                " created_at) values ('night-20261210', %s, 'fill_gap', %s, 4, %s, false, %s, %s)",
                (theme_id, interest, list(order_for(info).mistakes), status, NIGHT),
            )
        assert await retired_pairs(conn) == {("own-bbbbbbbbbbbbbbbb", THEME)}


async def test_an_open_order_whose_last_attempt_was_unfit_is_closed_and_not_resumed(pool, content, monkeypatch):
    """The night stores an unfit attempt with its order's closing; an order open after one (stored before that rule)
    is closed as unfit without a call, so no writer is told a bare "unfit"."""
    info = await given_notes(pool, THEME)
    monkeypatch.setattr(night, "ENOUGH", 0)  # no new order: only tonight's open one
    await screened(pool, DOTA, "ok")
    good = draft_for(order_for(info), info)
    async with pool.connection() as conn:
        stored = await (
            await conn.execute(
                "insert into coach.write_order (run, theme_id, kind, interest, options, mistakes, contrast, created_at)"
                " values (%s, %s, 'fill_gap', %s, 4, %s, false, %s) returning id",
                (RUN, THEME, topic_key(DOTA), list(order_for(info).mistakes), NIGHT),
            )
        ).fetchone()
        await conn.execute(
            "insert into coach.write_attempt (order_id, number, draft, faults, verdicts, accepted, at)"
            " values (%s, 1, %s, %s, %s, false, %s)",
            (stored["id"], Jsonb(unfit(good).model_dump(mode="json")), ["unfit"], Jsonb([]), NIGHT),
        )
    ai = Fake(Answers(info))
    assert await write_night(pool, ai) == FINISHED
    assert ai.calls == []
    assert [order["status"] for order in await orders(pool)] == ["unfit"]


# How a night ends


async def test_the_report_is_logged_and_stored_with_the_end(pool, content, monkeypatch, caplog):
    info = await given_notes(pool, THEME)
    known_orders(monkeypatch)
    monkeypatch.setattr(night, "ENOUGH", 1)
    await learner(pool, content, 1001)
    caplog.set_level(logging.INFO, logger=LOGGER)
    ai = Fake(Answers(info), writer=WRITER, checker=CHECKER)
    assert await write_night(pool, ai, writer=250_000, checker=2_500_000) == FINISHED
    row = await night_row(pool)
    assert (row["run"], row["ended"], row["ended_at"], row["limit_tokens"]) == (RUN, FINISHED, NIGHT, 250_000)
    report = row["report"]
    assert report["run"] == RUN and report["ended"] == FINISHED
    [line] = report["interests"]
    assert (line["interest"], line["orders"], line["accepted"]) == (topic_key(DOTA), 1, 1)
    assert report["pools"] == [  # the writer's call; the screening and the eight checks
        {"pool": "writer", "model": WRITER, "spent": 150, "limit": 250_000},
        {"pool": "checker", "model": CHECKER, "spent": 1350, "limit": 2_500_000},
    ]
    [said] = [r.getMessage() for r in caplog.records if r.name == LOGGER and "ended as finished" in r.getMessage()]
    assert f"Night run {RUN}" in said and "Tokens of the writer's pool (gpt-5.4): 150 of 250000" in said
    assert DOTA not in caplog.text  # a learner's text is never logged


async def test_the_date_change_ends_the_night_as_late_before_another_attempt(pool, content, monkeypatch):
    info = await given_notes(pool, THEME)
    known_orders(monkeypatch)
    await learner(pool, content, 1001)
    clock = Clock(NIGHT)
    good = draft_for(order_for(info), info)

    def midnight(call: Call) -> None:
        if call.step is Step.WRITE:
            clock.set(datetime(2026, 12, 12, 0, 0, 1, tzinfo=UTC))

    ai = Fake(Answers(info, writes=[two_right(good)], before=midnight))
    assert await write_night(pool, ai, clock=clock) == LATE
    assert steps(ai) == [Step.SCREEN, Step.WRITE]  # the second attempt is not started after midnight
    row = await night_row(pool)
    assert (row["run"], row["ended"]) == (RUN, LATE)  # the night of its own date
    [order] = await orders(pool)
    assert order["status"] == "open"


async def test_openai_s_quota_ends_the_night_as_quota(pool, content, monkeypatch):
    info = await given_notes(pool, THEME)
    known_orders(monkeypatch)
    await learner(pool, content, 1001)
    ai = Fake(Answers(info, writes=[AiOutOfQuota("insufficient_quota")]))
    assert await write_night(pool, ai) == QUOTA
    assert (await night_row(pool))["ended"] == QUOTA


async def test_any_other_error_ends_the_night_as_error_logged_by_its_class_alone(pool, content, monkeypatch, caplog):
    info = await given_notes(pool, THEME)
    known_orders(monkeypatch)
    await learner(pool, content, 1001)
    caplog.set_level(logging.INFO, logger=LOGGER)
    secret = "sk-proj-SECRET and the learner's Dota 2"
    ai = Fake(Answers(info, writes=[RuntimeError(secret)]))
    assert await write_night(pool, ai) == ERROR
    assert (await night_row(pool))["ended"] == ERROR
    assert "night night-20261211 ended on an error, RuntimeError" in caplog.text
    assert "SECRET" not in caplog.text and "Dota" not in caplog.text


# Errors from the AI, one pair at a time

BAD_REQUEST = "BadRequestError 400"


async def topic_row(pool: Pool, text: str) -> dict[str, Any]:
    [row] = await rows(pool, "select verdict, reason, screen_errors from coach.topic where key = %s", topic_key(text))
    return row


async def test_a_topic_whose_screening_meets_an_error_is_skipped_and_the_others_are_written(
    pool, content, monkeypatch, caplog
):
    """Night after night the first topic's screening meets an error: the second topic is written all the same, and the
    third error rejects the first, with the reason "error"."""
    info = await given_notes(pool, THEME)
    known_orders(monkeypatch)
    monkeypatch.setattr(night, "ENOUGH", 1)
    later = NIGHT + 3 * DAY
    await learner(pool, content, 1001, topic=DOTA, answered=later)  # its key comes first: it is picked first
    await learner(pool, content, 1002, topic=CHESS, answered=later)
    assert topic_key(DOTA) < topic_key(CHESS)

    def screening(call: Call) -> Any:
        return AiError(BAD_REQUEST, retryable=False) if "«Dota 2»" in call.prompt else OK_TOPIC

    first = Fake(Answers(info, screen=screening))
    assert await write_night(pool, first) == FINISHED
    assert steps(first) == [Step.SCREEN, Step.SCREEN, *ACCEPTED]  # Dota 2 skipped for the night, Chess written
    assert [order["interest"] for order in await orders(pool)] == [topic_key(CHESS)]
    assert await topic_row(pool, DOTA) == {"verdict": None, "reason": None, "screen_errors": 1}
    assert "met an error, AiError (1 so far)" in caplog.text
    for night_number, count in [(1, 2), (2, 3)]:
        again = Fake(Answers(info, screen=screening))
        assert await write_night(pool, again, clock=lambda n=night_number: NIGHT + n * DAY) == FINISHED
        assert steps(again) == [Step.SCREEN]
        assert (await topic_row(pool, DOTA))["screen_errors"] == count
    assert await topic_row(pool, DOTA) == {"verdict": "rejected", "reason": "error", "screen_errors": 3}
    last = Fake(Answers(info, screen=screening))
    assert await write_night(pool, last, clock=lambda: later) == FINISHED
    assert last.calls == []  # rejected: no screening, no order


@pytest.mark.parametrize("where", [Step.WRITE, Step.SOLVE])
async def test_an_error_of_the_writer_or_a_check_fails_its_order_and_the_night_goes_on(
    pool, content, monkeypatch, where
):
    info = await given_notes(pool, THEME)
    known_orders(monkeypatch)
    monkeypatch.setattr(night, "ENOUGH", 1)
    await learner(pool, content, 1001, topic=DOTA)
    await learner(pool, content, 1002, topic=CHESS)
    await screened(pool, DOTA, "ok")
    await screened(pool, CHESS, "ok")
    failed = []

    def first_call_fails(call: Call) -> None:
        if call.step is where and not failed:
            failed.append(call)
            raise AiError("APITimeoutError", retryable=True)

    ai = Fake(Answers(info, before=first_call_fails))
    assert await write_night(pool, ai) == FINISHED
    stored = await orders(pool)
    assert [(order["interest"], order["status"]) for order in stored] == [
        (topic_key(DOTA), "flagged"),  # its one attempt failed on the error: a failed order of the pair
        (topic_key(CHESS), "done"),
    ]
    [attempt] = await rows(
        pool,
        "select number, faults, draft is null as no_draft from coach.write_attempt where order_id = %s",
        stored[0]["id"],
    )
    assert (attempt["number"], attempt["faults"], attempt["no_draft"]) == (1, ["error"], where is Step.WRITE)
    report = (await night_row(pool))["report"]
    assert report["kinds"][0]["failures"] == {"error": 1}


async def test_three_errors_in_a_row_end_the_night_as_error(pool, content, monkeypatch, caplog):
    info = await given_notes(pool, THEME)
    known_orders(monkeypatch)
    await learner(pool, content, 1001)
    await screened(pool, DOTA, "ok")
    error = AiError("InternalServerError 500", retryable=True)
    ai = Fake(Answers(info, writes=[error, error, error, error]))
    assert await write_night(pool, ai) == ERROR
    assert steps(ai) == [Step.WRITE] * 3
    assert (await night_row(pool))["ended"] == ERROR
    assert "3 errors from the AI with no exercise accepted between them" in caplog.text


async def test_an_accepted_exercise_starts_the_count_of_errors_again(pool, content, monkeypatch):
    info = await given_notes(pool, THEME)
    known_orders(monkeypatch)
    await learner(pool, content, 1001, topic=DOTA)
    await learner(pool, content, 1002, topic=CHESS)
    await screened(pool, DOTA, "ok")
    await screened(pool, CHESS, "ok")
    error = AiError("InternalServerError 500", retryable=True)
    good = draft_for(order_for(info), info)
    ai = Fake(Answers(info, writes=[error, error, set_in(good, "Petr"), error, error]))
    assert await write_night(pool, ai) == FINISHED  # never three errors in a row: each run of two ends accepted
    assert [order["status"] for order in await orders(pool)] == [
        "flagged",
        "flagged",
        "done",
        "flagged",
        "flagged",
        "done",
    ]


# Fewer orders for a pair that keeps failing


async def test_a_pair_gets_at_most_three_orders_a_night_and_then_cools_down_for_a_week(pool, content, monkeypatch):
    info = await given_notes(pool, THEME)
    known_orders(monkeypatch)
    await learner(pool, content, 1001, answered=NIGHT + 8 * DAY)
    await screened(pool, DOTA, "ok")
    good = draft_for(order_for(info), info)
    failing = [two_right(good)] * 12  # every attempt fails its free checks

    first = Fake(Answers(info, writes=failing))
    assert await write_night(pool, first) == FINISHED
    assert steps(first) == [Step.WRITE] * 9  # three orders of three attempts, not ten orders
    assert [order["status"] for order in await orders(pool)] == ["flagged"] * 3
    for day in (1, 6):  # its last three orders all failed: none for seven days after the last of them
        cooled = Fake(Answers(info, writes=failing))
        assert await write_night(pool, cooled, clock=lambda d=day: NIGHT + d * DAY) == FINISHED
        assert cooled.calls == [], day
    monkeypatch.setattr(night, "ENOUGH", 1)  # one exercise is enough now
    week = Fake(Answers(info))
    assert await write_night(pool, week, clock=lambda: NIGHT + 7 * DAY) == FINISHED
    assert steps(week) == ACCEPTED
    assert [order["status"] for order in await orders(pool)] == ["flagged"] * 3 + ["done"]


async def test_failing_pairs_are_those_whose_last_three_closed_orders_all_failed(pool, content):
    info = await given_notes(pool, THEME)
    mistakes = list(order_for(info).mistakes)
    a, b, c = "own-aaaaaaaaaaaaaaaa", "own-bbbbbbbbbbbbbbbb", "own-cccccccccccccccc"
    async with pool.connection() as conn:
        for interest, status, at in [
            (a, "flagged", NIGHT),
            (a, "unfit", NIGHT + DAY),
            (a, "flagged", NIGHT + 2 * DAY),  # a: its last three all failed, the last on day 2
            (b, "flagged", NIGHT),
            (b, "done", NIGHT),
            (b, "flagged", NIGHT),
            (b, "flagged", NIGHT),  # b: a done one among its last three
            (c, "flagged", NIGHT),
            (c, "flagged", NIGHT),
            (c, "open", NIGHT),  # c: two closed only
        ]:
            await conn.execute(
                "insert into coach.write_order (run, theme_id, kind, interest, options, mistakes, contrast, status,"
                " created_at) values ('night-20261201', %s, 'fill_gap', %s, 4, %s, false, %s, %s)",
                (THEME, interest, mistakes, status, at),
            )
        assert await failing_pairs(conn, 3) == {(a, THEME): NIGHT + 2 * DAY}


# The reserve of an attempt


async def test_an_attempt_holds_its_reserve_so_no_check_is_refused_after_its_draft_was_paid(pool, content, monkeypatch):
    """Each call uses 5500 tokens, more than a check's reserve: the eight checks still run within one attempt held for
    46000, where the last of them, checked call by call, could not have started."""
    info = await given_notes(pool, THEME)
    known_orders(monkeypatch)
    await learner(pool, content, 1001)
    await screened(pool, DOTA, "ok")
    ai = Fake(Answers(info), usage=Usage(5_000, 500))
    assert await write_night(pool, ai, writer=46_000) == BUDGET
    assert steps(ai) == ACCEPTED
    assert [order["status"] for order in await orders(pool)] == ["done"]


async def test_what_a_failed_attempt_did_not_use_is_free_for_the_next(pool, content, monkeypatch):
    """One model and 46300 tokens: each attempt holds 46000 and fails at its free checks after its writer's 150; the
    next attempt holds again (the third at 300 + 46000) only because the last one's unused reserve was freed. The next
    order could not be paid."""
    info = await given_notes(pool, THEME)
    known_orders(monkeypatch)
    await learner(pool, content, 1001)
    await screened(pool, DOTA, "ok")
    good = draft_for(order_for(info), info)
    ai = Fake(Answers(info, writes=[two_right(good)] * 3))
    assert await write_night(pool, ai, writer=46_300) == BUDGET
    assert steps(ai) == [Step.WRITE] * 3
    assert [order["status"] for order in await orders(pool)] == ["flagged"]


# Orders as the night really deals them


async def test_an_order_of_three_options_from_a_slot_of_two_mistakes_is_written_and_accepted(
    pool, content, monkeypatch
):
    monkeypatch.setattr(night, "ENOUGH", 1)
    async with pool.connection() as conn:
        stored = await load_content(conn)
        notes = notes_for(stored, THEME)
        two = replace(notes, mistakes=notes.mistakes[:2])
        await set_notes(conn, THEME, two, {}, T0)
        await set_doubts(conn, THEME, (), T0)
        info = (await load_content(conn)).themes[THEME]
    await learner(pool, content, 1001)
    await screened(pool, DOTA, "ok")
    dota = OwnTopic(topic_key(DOTA), DOTA, False)
    order = next_order(info, dota.key, 0, _pair_seed(1, dota.key, THEME), dota)
    assert order.options == 3 and len(order.mistakes) == 2  # B1, but a slot of two gives three options
    ai = Fake(Answers(info, writes=[set_in(draft_for(order, info), "Petr")]))
    assert await write_night(pool, ai) == FINISHED
    assert steps(ai) == [
        Step.WRITE,
        Step.SENSE,
        Step.SOLVE,
        Step.SOLVE,
        Step.PAIRWISE,  # one for each of the two wrong options
        Step.PAIRWISE,
        Step.EXPLAIN,
        Step.SAFETY,
    ]
    [stored] = await orders(pool)
    assert (stored["kind"], tuple(stored["mistakes"]), stored["status"]) == (order.kind.value, order.mistakes, "done")
    [exercise] = await rows(pool, "select body from coach.exercise where id = %s", stored["exercise_id"])
    assert len(exercise["body"]["options"]) == 3


async def test_a_contrast_order_is_written_and_accepted(pool, content, monkeypatch):
    monkeypatch.setattr(night, "ENOUGH", 1)
    info = await given_notes(pool, THEME)
    await learner(pool, content, 1001)
    await screened(pool, DOTA, "ok")
    dota = OwnTopic(topic_key(DOTA), DOTA, False)
    async with pool.connection() as conn:  # three orders the pair had on an earlier night: the next is number 3
        for _ in range(3):
            await conn.execute(
                "insert into coach.write_order (run, theme_id, kind, interest, options, mistakes, contrast, status,"
                " created_at) values ('night-20261201', %s, 'fill_gap', %s, 4, %s, false, 'done', %s)",
                (THEME, dota.key, list(order_for(info).mistakes), NIGHT - 9 * DAY),
            )
    order = next_order(info, dota.key, 3, _pair_seed(1, dota.key, THEME), dota)
    assert order.contrast
    ai = Fake(Answers(info, writes=[set_in(draft_for(order, info), "Petr")]))
    assert await write_night(pool, ai) == FINISHED
    assert steps(ai) == [
        Step.WRITE,
        Step.SENSE,
        Step.SOLVE,
        Step.SOLVE,
        *[Step.PAIRWISE] * (order.options - 1),
        Step.EXPLAIN,
        Step.SAFETY,
    ]
    [tonight] = [row for row in await orders(pool) if row["run"] == RUN]
    assert (tonight["kind"], tuple(tonight["mistakes"]), tonight["status"]) == (
        order.kind.value,
        order.mistakes,
        "done",
    )
    assert "Contrast: this is a contrast exercise" in ai.calls[0].prompt
    [exercise] = await rows(pool, "select contrast from coach.exercise where id = %s", tonight["exercise_id"])
    assert exercise["contrast"] is True


# Who counts


async def test_blocked_learners_and_learners_in_onboarding_get_nothing(pool, content):
    info = await given_notes(pool, THEME)
    blocked = await learner(pool, content, 1001)
    onboarding = await learner(pool, content, 1002, topic=CHESS)
    async with pool.connection() as conn:
        await conn.execute("update coach.learner set blocked_at = %s where id = %s", (T0, blocked))
        await conn.execute("update coach.learner set onboarding_step = 'zone' where id = %s", (onboarding,))
    ai = Fake(Answers(info))
    assert await write_night(pool, ai) == FINISHED
    assert ai.calls == [] and await rows(pool, "select key from coach.topic") == []


async def test_learners_who_share_a_topic_get_its_exercises_on_each_of_their_active_themes(pool, content, monkeypatch):
    info = await given_notes(pool, THEME, OTHER)
    async with pool.connection() as conn:
        other = (await load_content(conn)).themes[OTHER]
    known_orders(monkeypatch)
    monkeypatch.setattr(night, "ENOUGH", 1)
    await learner(pool, content, 1001, topic="Dota 2", themes=(THEME,))
    await learner(pool, content, 1002, topic="dota 2", themes=(OTHER,))
    # (key, OTHER) comes first: its theme's id sorts first
    writes = [set_in(draft_for(order_for(other), other), "Petr"), set_in(draft_for(order_for(info), info), "Olga")]
    ai = Fake(Answers(info, writes=writes))
    assert await write_night(pool, ai) == FINISHED
    assert steps(ai) == [Step.SCREEN, *ACCEPTED, *ACCEPTED]  # one topic, screened once
    assert [(order["interest"], order["theme_id"], order["status"]) for order in await orders(pool)] == [
        (topic_key(DOTA), OTHER, "done"),
        (topic_key(DOTA), THEME, "done"),
    ]


# Off, and the worker's starter


def settings(**changes: Any) -> Settings:
    values = {
        "bot_token": "123456:TEST",
        "database_url": "postgresql://unused",
        "openai_content_key": "sk-test-never-used",
        "night_tokens": 250_000,
        "night_check_tokens": 2_500_000,
        "ai_checker_model": CHECKER,
        **changes,
    }
    return Settings(**values)


def never(*args: Any, **kwargs: Any) -> Any:
    raise AssertionError("a client was built")


@pytest.mark.parametrize(
    "changes, why",
    [
        ({"openai_content_key": None}, "COACH_OPENAI_CONTENT_KEY is not set"),
        ({"night_tokens": 0}, "COACH_NIGHT_TOKENS is 0"),
        ({"night_check_tokens": 0}, "COACH_NIGHT_CHECK_TOKENS is 0"),
        ({"ai_checker_model": "gpt-9"}, "COACH_AI_CHECKER_MODEL"),
        ({"ai_write_effort": "huge"}, "COACH_AI_WRITE_EFFORT"),
    ],
    ids=["no-key", "no-tokens", "no-check-tokens", "no-price", "unknown-effort"],
)
async def test_the_night_is_off_and_builds_no_client(pool, changes, why):
    off = settings(**changes)
    assert why in (night_off(off) or "")
    assert night_starter(off, pool, lambda: NIGHT, client=never) is None
    assert "sk-test" not in (night_off(off) or "")


async def test_with_one_model_the_checkers_limit_is_not_needed(pool):
    one = settings(ai_checker_model=WRITER, night_check_tokens=0)
    assert night_off(one) is None
    assert night_starter(one, pool, lambda: NIGHT, client=never) is not None  # built at its first night, not now


async def test_the_starter_starts_the_night_once_a_date_at_or_after_00_10_utc(pool):
    started: list[datetime] = []
    now = Clock(NIGHT - timedelta(minutes=5))

    async def job(pool_, ai, writer, checker, clock, *, seed=1):
        started.append(clock())
        return FINISHED

    built: list[Any] = []
    starter = NightStarter(pool, lambda: built.append("ai") or "ai", 250_000, 2_500_000, now, job=job)
    for at in [
        NIGHT - timedelta(minutes=5),
        NIGHT,
        NIGHT + timedelta(minutes=1),
        NIGHT + timedelta(hours=20),
        NIGHT + DAY - timedelta(seconds=1),
        NIGHT + DAY,
    ]:
        now.set(at)
        starter.poke(at)
        await starter.join()
    assert started == [NIGHT, NIGHT + DAY] and built == ["ai"]  # the client is built once, at the first night
    assert NIGHT_START.hour == 0 and NIGHT_START.minute == 10
    await starter.aclose()


async def test_a_failed_or_busy_night_is_tried_again_later_the_same_date(pool, caplog):
    outcomes: list[Any] = [RuntimeError("sk-proj-SECRET"), BUSY, FINISHED]
    started: list[datetime] = []
    now = Clock(NIGHT)

    async def job(pool_, ai, writer, checker, clock, *, seed=1):
        started.append(clock())
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    starter = NightStarter(pool, lambda: "ai", 1, 1, now, job=job)
    for at in [NIGHT, NIGHT + RETRY / 2, NIGHT + RETRY, NIGHT + 2 * RETRY, NIGHT + 3 * RETRY]:
        now.set(at)
        starter.poke(at)
        await starter.join()
    assert started == [NIGHT, NIGHT + RETRY, NIGHT + 2 * RETRY]
    assert "the night's job failed, RuntimeError" in caplog.text and "SECRET" not in caplog.text
    await starter.aclose()


async def test_aclose_stops_a_running_night_and_closes_the_client(pool):
    class Client:
        closed = False

        async def aclose(self) -> None:
            self.closed = True

    client = Client()
    running = []

    async def job(pool_, ai, writer, checker, clock, *, seed=1):
        running.append(True)
        await asyncio.Event().wait()  # never set: only aclose ends it
        return FINISHED

    starter = NightStarter(pool, lambda: client, 1, 1, lambda: NIGHT, job=job)
    starter.poke(NIGHT)
    for _ in range(3):
        await asyncio.sleep(0)  # gives the night its turn; nothing waits on real time
    assert running == [True]
    await starter.aclose()
    assert client.closed


def test_no_test_can_reach_the_real_env_or_build_the_real_client_through_the_night(tmp_path, no_real_env_or_client):
    assert night.ENV_FILE.is_relative_to(tmp_path) and not night.ENV_FILE.exists()
    with pytest.raises(AssertionError, match="real OpenAI client"):
        night.OpenAiClient("sk-test", writer_model=WRITER, checker_model=WRITER)
    assert night.OpenAiClient is not openai_client.OpenAiClient
    assert no_real_env_or_client == ["OpenAiClient"]  # recorded, so a night that caught the error still fails its test
    no_real_env_or_client.clear()  # tried on purpose here


async def test_the_default_starter_builds_its_client_only_when_its_first_night_starts(pool, no_real_env_or_client):
    """Through ``night.OpenAiClient``, which conftest.py makes fail: building the starter builds nothing."""
    starter = night_starter(settings(ai_checker_model=WRITER), pool, lambda: NIGHT)
    assert starter is not None and no_real_env_or_client == []
    starter.poke(NIGHT - timedelta(minutes=1))  # before 00:10: not started
    await starter.join()
    assert no_real_env_or_client == []
    await starter.aclose()


# The command


def command_env(dsn: str, **changes: str) -> dict[str, str]:
    env = {
        "COACH_BOT_TOKEN": "123456:TEST",
        "COACH_DATABASE_URL": dsn,
        "COACH_OPENAI_CONTENT_KEY": "sk-test-content-key-never-shown",
        "COACH_NIGHT_TOKENS": "250000",
        **changes,
    }
    return {name: value for name, value in env.items() if value}


def test_the_command_refuses_another_machine_s_database_before_it_connects(capsys):
    env = command_env("postgresql://coach:pw@db.example.invalid:5432/postgres")
    assert main([], env=env, client=never) == 2
    assert "pass --allow-remote" in capsys.readouterr().err


def test_the_command_says_why_the_night_is_off(capsys):
    env = command_env("postgresql://coach@127.0.0.1:1/never", COACH_NIGHT_TOKENS="")
    assert main([], env=env, client=never) == 1
    err = capsys.readouterr().err
    assert "the night's writing is off: COACH_NIGHT_TOKENS is 0" in err and "sk-test" not in err


async def test_the_command_writes_tonight_s_night_once(pool, content, monkeypatch, capsys):
    info = await given_notes(pool, THEME)
    monkeypatch.setattr(night, "_now", lambda: NIGHT)
    built: list[Fake] = []

    def client(key: str, **options: Any) -> Fake:
        assert key == "sk-test-content-key-never-shown"
        # no retry, and a check waits less than the writer: a hung call is not sent again unseen while the lease lapses
        assert options == {
            "writer_model": WRITER,
            "checker_model": WRITER,
            "write_effort": "medium",
            "timeout": 300.0,
            "check_timeout": 180.0,
            "max_retries": 0,
        }
        built.append(Fake(Answers(info)))
        return built[-1]

    code = await asyncio.to_thread(main, [], env=command_env(pool.conninfo), client=client)
    assert code == 0 and len(built) == 1 and built[0].calls == []  # no learner has his own topic
    assert capsys.readouterr().err.splitlines()[-1] == "tonight's night ended as finished"
    assert (await night_row(pool))["ended"] == FINISHED
