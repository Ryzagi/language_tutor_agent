"""The pilot run: notes had theme by theme, orders planned once and written a few at a time, every step stored as it
happens, and a run stopped by its limit, by OpenAI's quota or by an error continued by running the same plan again."""

import logging
import re
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from typing import Any

import pytest
from pydantic import BaseModel

from coach import devdb
from coach.ai.api import AiError, AiOutOfQuota, AiRefused, Reply, Step, T
from coach.ai.meter import BudgetReached, Meter
from coach.ai.prices import cost_usd
from coach.content.fixture import fixture_exercises, fixture_placement, fixture_themes
from coach.content.model import Content, Doubt, ThemeInfo, WriterNotes
from coach.pipeline import pilot
from coach.pipeline.audit import AuditReply, DoubtDraft
from coach.pipeline.candidate import CandidateDraft, to_exercise
from coach.pipeline.checks import Fit, Flags, Pick, Safe
from coach.pipeline.notes import ContrastDraft, MistakeDraft, NotesDraft
from coach.pipeline.pilot import (
    AUDIT_REFUSED,
    BUDGET,
    FINISHED,
    QUOTA,
    PilotPlan,
    PlanError,
    check_run_name,
    run_pilot,
)
from coach.pipeline.run import Attempt, lesson
from coach.pipeline.settle import REVISIONS, UNSETTLED
from coach.pipeline.writer import UNFIT, shown_draft
from coach.store.content import get_exercise, load_content, replace_content
from coach.store.db import Conn, Pool, open_pool
from coach.store.notes import MISTAKES, set_doubts, set_notes
from coach.store.pipeline import StoredOrder, open_orders, record_attempt, run_orders
from tests.pipeline.fake_ai import SENSIBLE, USAGE, AnsweringAi, Call, ScriptedAi
from tests.pipeline.samples import draft_for, info_with_notes, notes_for, order_for
from tests.shell.conftest import FIXTURE_PER_THEME, T0, TEMPLATE, admin

THEME = "b1-present-perfect"  # B1: an order has four options
NEXT_THEME = "b1-perfect-or-past"  # B1 too, so it may use a tag THEME's notes bring into the map
GONE_THEME = "a2-time-prepositions"  # no theme's prerequisite, so a load may leave it out
GONE_TAG = "in-for-on"  # GONE_THEME's tag
NEW_TAG = "pp-new-tag"
RUN = "pilot-1"
LOGGER = "coach.pipeline.pilot"
RIGHT = "walks"  # the right option of every fill_gap draft of ``draft_for``
NAMES = ("Anna", "Boris", "Clara", "Denis")  # each sets a draft in a sentence of its own
CHECKS = (Step.SENSE, Step.SOLVE, Step.PAIRWISE, Step.EXPLAIN, Step.SAFETY)
PASSING = [  # the calls of an attempt accepted at a B1 fill_gap order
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


def clock() -> datetime:
    return T0


def plan(**changes: Any) -> PilotPlan:
    """A plan of two orders on THEME, written one at a time; ``changes`` replace its fields."""
    return replace(PilotPlan(RUN, (THEME,), 2, parallel=1), **changes)


def fair(call: Call) -> BaseModel:
    """A fair checker's answer to ``call``, a check of a draft whose right option is ``RIGHT``: the solver picks it
    wherever the prompt shows it, the pairwise judge names its side, and the sense, explanation and safety checkers find
    nothing wrong."""
    if call.step is Step.SENSE:
        return SENSIBLE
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


class Fair(ScriptedAi):
    """A ``ScriptedAi`` for the drafter, the auditor and the writer, whose checks need no queue: they answer as
    ``fair`` does."""

    async def ask(self, step: Step, instructions: str, prompt: str, schema: type[T]) -> Reply[T]:
        if step not in CHECKS:
            return await super().ask(step, instructions, prompt, schema)
        call = Call(step, instructions, prompt, schema)
        self.calls.append(call)
        answer = fair(call)
        assert isinstance(answer, schema)
        return Reply(answer, self.usage, self.model)


class SideBySide:
    """The answers of an ``AnsweringAi`` to a run of orders alike: the n-th WRITE call gets ``writes[n]``, or a fair
    draft set in a name of its own once ``writes`` is used up, and every check a fair checker's answer. It counts the
    orders being written at once, an order being one from its WRITE call to its SAFETY call."""

    def __init__(self, info: ThemeInfo, writes: Sequence[CandidateDraft | Exception]) -> None:
        self.writes = [*writes, *drafts(info, len(NAMES))[len(writes) :]]
        self.written = 0
        self.writing = 0
        self.most = 0

    def __call__(self, call: Call) -> BaseModel | Exception:
        if call.step is not Step.WRITE:
            if call.step is Step.SAFETY:
                self.writing -= 1
            return fair(call)
        reply = self.writes[self.written]
        self.written += 1
        if not isinstance(reply, Exception):
            self.writing += 1
            self.most = max(self.most, self.writing)
        return reply


def steps(ai: ScriptedAi | AnsweringAi) -> list[Step]:
    return [call.step for call in ai.calls]


def set_in(draft: CandidateDraft, name: str) -> CandidateDraft:
    """``draft`` set in a sentence about ``name``, with the same options: it passes the free checks too."""
    return draft.model_copy(
        update={
            "sentence": draft.sentence.replace("She", name, 1),
            "full_sentence": draft.full_sentence.replace("She", name, 1),
        }
    )


def drafts(info: ThemeInfo, count: int) -> list[CandidateDraft]:
    """``count`` good drafts for the order ``order_for`` shapes on ``info``, each set in a sentence of its own."""
    draft = draft_for(order_for(info), info)
    assert [option.text for option in draft.options if option.right] == [RIGHT]
    return [set_in(draft, name) for name in NAMES[:count]]


def two_right(draft: CandidateDraft) -> CandidateDraft:
    """``draft`` with its first wrong option marked right as well: a fault the free checks find, so no check is paid."""
    right, first_wrong, *rest = draft.options
    return draft.model_copy(update={"options": [right, first_wrong.model_copy(update={"right": True}), *rest]})


def known_orders(monkeypatch: pytest.MonkeyPatch) -> None:
    """The run plans orders alike, each the one ``order_for`` shapes on the theme, in place of ``plan_orders``'s."""
    monkeypatch.setattr(pilot, "plan_orders", lambda info, count, interests, seed: [order_for(info)] * count)


def as_draft(notes: WriterNotes, new_tags: Mapping[str, str] | None = None) -> NotesDraft:
    """``notes`` as the drafter answers them: a listed tag with no family, each tag of ``new_tags`` with its own."""
    new_tags = new_tags or {}
    mistakes = [
        MistakeDraft(
            tag=m.tag,
            family=new_tags.get(m.tag),
            what_ru=m.what_ru,
            what_en=m.what_en,
            wrong=m.wrong,
            right=m.right,
            from_russian=m.from_russian,
        )
        for m in notes.mistakes
    ]
    return NotesDraft(
        type=notes.type,
        tests=notes.tests,
        mistakes=mistakes,
        contrast=[ContrastDraft(form=entry.form, tag=entry.tag) for entry in notes.contrast],
        both_fine=list(notes.both_fine),
    )


def audit_reply(*doubts: Doubt) -> AuditReply:
    return AuditReply(doubts=[DoubtDraft(item=d.item, where=d.where, why=d.why) for d in doubts])


DOUBT = Doubt("right-right", "ps-for-pp: right", "It may sound unnatural.")  # about a mistake of THEME's notes
CARD_DOUBT = Doubt("card", "rule card: trap", "The trap is not among the mistakes.")  # no revision can act on it
NEW_TAGS = {NEW_TAG: "tense"}


def grown(notes: WriterNotes) -> WriterNotes:
    """``notes`` with a fifth mistake, on NEW_TAG: one can be left out and enough are left."""
    return replace(notes, mistakes=(*notes.mistakes, replace(notes.mistakes[0], tag=NEW_TAG)))


def changed(notes: WriterNotes, tag: str, **fields: str) -> WriterNotes:
    """``notes`` with ``fields`` of the mistake on ``tag`` changed, as a revision changes them."""
    return replace(notes, mistakes=tuple(replace(m, **fields) if m.tag == tag else m for m in notes.mistakes))


def doubt_on(notes: WriterNotes, number: int) -> Doubt:
    """A doubt about the wrong example of the mistake ``number`` (from 0) of ``notes``."""
    return Doubt("mistake-real", f"{notes.mistakes[number].tag}: wrong", "It may be correct in British English.")


async def given_notes(pool: Pool, theme_id: str = THEME, doubts: Sequence[Doubt] = ()) -> ThemeInfo:
    """Store the notes of ``notes_for`` for the theme, audited with ``doubts``, none by default; the theme as
    stored."""
    async with pool.connection() as conn:
        content = await load_content(conn)
        stored = await set_notes(conn, theme_id, notes_for(content, theme_id), {}, T0)
        await set_doubts(conn, theme_id, doubts, T0)
    return stored.themes[theme_id]


class Watched(Fair):
    """A ``Fair`` that awaits ``before(step)`` before it answers each call: a look at the database while the run waits
    for an answer, or a change made to it meanwhile."""

    def __init__(self, before: Callable[[Step], Awaitable[None]]) -> None:
        super().__init__()
        self.before = before

    async def ask(self, step: Step, instructions: str, prompt: str, schema: type[T]) -> Reply[T]:
        await self.before(step)
        return await super().ask(step, instructions, prompt, schema)


def settled_line(caplog: pytest.LogCaptureFixture) -> str:
    """The one info line the run gives about the theme's notes once they are settled."""
    [line] = [line for line in pilot_lines(caplog) if "notes settled" in line]
    return line


async def load_without(conn: Conn, theme_id: str) -> Content:
    """Load the fixture content again without the theme ``theme_id``, which retires it and takes its tags away."""
    all_themes, families = fixture_themes()
    themes = [info for info in all_themes if info.theme.id != theme_id]
    exercises = fixture_exercises(themes, per_theme=FIXTURE_PER_THEME)
    return await replace_content(conn, themes, families, exercises, fixture_placement(themes), T0)


async def stored_theme(pool: Pool, theme_id: str = THEME) -> ThemeInfo:
    async with pool.connection() as conn:
        return (await load_content(conn)).themes[theme_id]


async def orders(pool: Pool) -> list[StoredOrder]:
    """The run's orders, by id."""
    async with pool.connection() as conn:
        return await run_orders(conn, RUN)


async def rows(pool: Pool, query: str, *args: Any) -> list[dict[str, Any]]:
    async with pool.connection() as conn:
        return await (await conn.execute(query, args or None)).fetchall()


async def stock(pool: Pool) -> list[dict[str, Any]]:
    """The exercises the pipeline stored, by id."""
    return await rows(
        pool,
        "select id, key, theme_id, status, body ->> 'full_sentence' as full_sentence from coach.exercise"
        " where origin = 'pipeline' order by id",
    )


async def attempts(pool: Pool, order_id: int) -> list[dict[str, Any]]:
    return await rows(
        pool,
        "select number, faults, accepted, at from coach.write_attempt where order_id = %s order by number",
        order_id,
    )


@asynccontextmanager
async def fresh_pool(pg_template: devdb.Cluster) -> AsyncIterator[Pool]:
    """A pool on another fresh database, cloned from the template as the ``pool`` fixture's is."""
    name = f"t_{uuid.uuid4().hex[:12]}"
    admin(pg_template, f"create database {name} template {TEMPLATE} owner coach_owner")
    opened = await open_pool(pg_template.dsn(name))
    try:
        yield opened
    finally:
        await opened.close()
        admin(pg_template, f"drop database {name} with (force)")


def pilot_lines(caplog: pytest.LogCaptureFixture, level: int = logging.INFO) -> list[str]:
    return [record.getMessage() for record in caplog.records if record.name == LOGGER and record.levelno >= level]


def written(ai: ScriptedAi | AnsweringAi) -> list[str]:
    """The prompts of the WRITE calls, in order."""
    return [call.prompt for call in ai.calls if call.step is Step.WRITE]


def avoided(prompt: str) -> list[str]:
    """The sentences a writer's prompt lists for it to avoid, in order."""
    lines = prompt.splitlines()
    starts = [number for number, line in enumerate(lines) if line.startswith("Sentences already written")]
    if not starts:
        return []
    listed = []
    for line in lines[starts[0] + 1 :]:
        if not line.startswith("- "):
            break
        listed.append(line.removeprefix("- "))
    return listed


async def stocked_of_kind(pool: Pool, kind: str) -> list[str]:
    """The full sentences of the theme's exercises of ``kind`` stored before the run, the newest first."""
    found = await rows(
        pool,
        "select kind, body ->> 'full_sentence' as full_sentence from coach.exercise"
        " where theme_id = %s and origin = 'load' order by id desc",
        THEME,
    )
    assert {row["kind"] for row in found} - {kind}  # the theme holds other kinds too, which are left out
    return [row["full_sentence"] for row in found if row["kind"] == kind]


async def test_a_theme_with_notes_gets_its_exercises(pool, monkeypatch):
    info = await given_notes(pool)
    known_orders(monkeypatch)
    first, second = drafts(info, 2)
    ai = Fair()
    ai.push(Step.WRITE, first, second)
    assert await run_pilot(pool, ai, plan(), clock) == FINISHED
    assert steps(ai) == PASSING * 2  # notes that were drafted and audited are neither drafted nor audited again
    done = await orders(pool)
    assert [(stored.status, stored.attempts) for stored in done] == [("done", 1)] * 2
    stocked = await stock(pool)
    assert [row["key"] for row in stocked] == [f"ai-{RUN}-{stored.id}" for stored in done]
    assert [row["status"] for row in stocked] == ["live"] * 2
    links = await rows(pool, "select exercise_id from coach.write_order where run = %s order by id", RUN)
    assert [row["exercise_id"] for row in links] == [row["id"] for row in stocked]
    async with pool.connection() as conn:
        for stored, draft, row in zip(done, (first, second), stocked, strict=True):
            mixed = to_exercise(stored.order, draft, info, row["key"], plan().seed + stored.id)
            assert await get_exercise(conn, row["id"]) == replace(mixed, id=row["id"])
    for stored in done:
        assert await attempts(pool, stored.id) == [{"number": 1, "faults": [], "accepted": True, "at": T0}]


async def test_a_theme_without_notes_is_drafted_and_audited_first(pool, content, monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger=LOGGER)
    known_orders(monkeypatch)
    notes = notes_for(content, THEME)
    [draft] = drafts(info_with_notes(content, THEME), 1)
    ai = Fair()
    ai.push(Step.DRAFT, as_draft(notes))
    ai.push(Step.AUDIT, audit_reply(CARD_DOUBT))  # a doubt no revision can act on: it is stored with the notes
    ai.push(Step.WRITE, draft)
    assert await run_pilot(pool, ai, plan(per_theme=1), clock) == FINISHED
    assert steps(ai) == [Step.DRAFT, Step.AUDIT, *PASSING]
    stored = await stored_theme(pool)
    assert stored.notes == notes and stored.doubts == (CARD_DOUBT,)
    assert [order.status for order in await orders(pool)] == ["done"]
    lines = pilot_lines(caplog)
    assert lines and all(f"run {RUN}, theme {THEME}: " in line for line in lines)
    said = [text for call in ai.calls for text in (call.prompt, call.instructions)]
    shown = [draft.sentence, draft.full_sentence, notes.tests, CARD_DOUBT.why, *said]
    assert not any(text in line for text in shown for line in lines)  # no prompt and no reply is logged


async def test_a_new_theme_s_notes_are_settled_before_they_are_stored(pool, content, caplog):
    caplog.set_level(logging.INFO, logger=LOGGER)
    drafted = grown(notes_for(content, THEME))
    doubt = doubt_on(drafted, 1)
    revised = changed(drafted, drafted.mistakes[1].tag, wrong="She have gone there yesterday.")
    seen: list[tuple[bool, int]] = []

    async def look(step: Step) -> None:
        [row] = await rows(
            pool,
            "select t.notes is null as unstored, m.map_version from coach.theme t, coach.content_meta m where t.id = %s",
            THEME,
        )
        seen.append((row["unstored"], row["map_version"]))

    ai = Watched(look)
    ai.push(Step.DRAFT, as_draft(drafted, NEW_TAGS), as_draft(revised, NEW_TAGS))
    ai.push(Step.AUDIT, audit_reply(doubt), audit_reply())
    assert await run_pilot(pool, ai, plan(notes_only=True), clock) == FINISHED
    assert steps(ai) == [Step.DRAFT, Step.AUDIT, Step.DRAFT, Step.AUDIT]
    assert seen == [(True, content.map_version)] * 4  # nothing was stored while the notes were being settled
    async with pool.connection() as conn:
        after = await load_content(conn)
    assert after.themes[THEME].notes == revised and after.themes[THEME].doubts == ()
    assert after.map_version == content.map_version + 1 and after.tmap.owner(NEW_TAG) == THEME  # the map rose once
    expected = "notes settled and stored (revisions: 1, doubts stored: 0, mistakes left out: none)"
    assert settled_line(caplog) == f"run {RUN}, theme {THEME}: {expected}"
    said = [text for call in ai.calls for text in (call.prompt, call.instructions)]
    shown = [doubt.why, revised.tests, *(mistake.wrong for mistake in revised.mistakes), *said]
    assert not any(text in line for text in shown for line in pilot_lines(caplog))


async def test_a_mistake_left_out_is_never_ordered(pool, content, caplog):
    caplog.set_level(logging.INFO, logger=LOGGER)
    drafted = grown(notes_for(content, THEME))
    doubt = Doubt("together", NEW_TAG, "It arises only with a subject another mistake rules out.")
    ai = Fair()
    ai.push(Step.DRAFT, *[as_draft(drafted, NEW_TAGS)] * (1 + REVISIONS))  # the revisions mend nothing
    ai.push(Step.AUDIT, *[audit_reply(doubt)] * (1 + REVISIONS))
    ai.push(Step.WRITE, AiOutOfQuota("the quota is used up"))  # the run stops once the theme's orders are planned
    assert await run_pilot(pool, ai, plan(per_theme=4), clock) == QUOTA  # the orders as plan_orders deals them
    kept = [mistake.tag for mistake in drafted.mistakes if mistake.tag != NEW_TAG]
    async with pool.connection() as conn:
        after = await load_content(conn)
    notes = after.themes[THEME].notes
    assert notes is not None and [mistake.tag for mistake in notes.mistakes] == kept
    assert after.themes[THEME].doubts == (doubt,)  # the doubt that stood is kept for the record
    assert NEW_TAG not in after.tmap.families and after.map_version == content.map_version  # its new tag never came in
    planned = await orders(pool)
    assert len(planned) == 4
    assert {tag for stored in planned for tag in stored.order.mistakes} == set(kept)  # every other mistake is dealt
    expected = f"notes settled and stored (revisions: {REVISIONS}, doubts stored: 1, mistakes left out: {NEW_TAG})"
    assert settled_line(caplog) == f"run {RUN}, theme {THEME}: {expected}"


@pytest.mark.parametrize("mended", [True, False], ids=["mended", "left-out"])
async def test_stored_notes_with_a_mistake_doubt_are_settled_once(pool, content, mended):
    notes = notes_for(content, THEME)
    await given_notes(pool, doubts=(DOUBT, CARD_DOUBT))  # audited before a run settled notes
    revised = changed(notes, "ps-for-pp", right="She has walked there every day.")
    ai = Fair()
    if mended:
        ai.push(Step.DRAFT, as_draft(revised))
        ai.push(Step.AUDIT, audit_reply(CARD_DOUBT))
        expected = (revised, (CARD_DOUBT,))
    else:  # the doubt stands after both revisions, so its mistake is left out with its contrast entry
        ai.push(Step.DRAFT, *[as_draft(revised)] * REVISIONS)
        ai.push(Step.AUDIT, *[audit_reply(DOUBT)] * REVISIONS)
        left = replace(revised, mistakes=revised.mistakes[1:], contrast=())
        expected = (left, (DOUBT,))
    assert await run_pilot(pool, ai, plan(notes_only=True), clock) == FINISHED
    assert steps(ai)[:2] == [Step.DRAFT, Step.AUDIT]  # the stored doubts save the first audit
    assert DOUBT.why in ai.calls[0].prompt and CARD_DOUBT.why not in ai.calls[0].prompt
    stored = await stored_theme(pool)
    assert (stored.notes, stored.doubts) == expected
    again = Fair()
    assert await run_pilot(pool, again, plan(notes_only=True), clock) == FINISHED
    assert again.calls == []  # settled once: what stands now is kept for the record


@pytest.mark.parametrize(
    "doubts",
    [
        (CARD_DOUBT, Doubt("narrow", "theme", "The theme spreads over two forms.")),
        (Doubt("narrow", "tests", "The tests name two choices."),),  # about a field, not a mistake
        (Doubt("mistake-real", "pp-left-out: wrong", "It is correct in British English."),),  # a mistake left out
        (AUDIT_REFUSED,),
    ],
    ids=["card-and-theme", "field", "mistake-left-out", "audit-refused"],
)
async def test_stored_notes_with_only_card_doubts_are_used_as_they_are(pool, monkeypatch, doubts):
    info = await given_notes(pool, doubts=doubts)
    known_orders(monkeypatch)
    [draft] = drafts(info, 1)
    ai = Fair()
    ai.push(Step.WRITE, draft)
    assert await run_pilot(pool, ai, plan(per_theme=1), clock) == FINISHED
    assert steps(ai) == PASSING  # no DRAFT and no AUDIT
    stored = await stored_theme(pool)
    assert (stored.notes, stored.doubts) == (info.notes, doubts)


async def test_an_unsettled_theme_is_skipped_without_a_call_and_the_next_theme_runs(pool, monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger=LOGGER)
    unsettled = await given_notes(pool, doubts=(DOUBT, UNSETTLED))
    async with pool.connection() as conn:  # opened by an earlier run of the same name
        [waiting] = await open_orders(conn, RUN, [order_for(unsettled)], T0)
    info = await given_notes(pool, NEXT_THEME)
    known_orders(monkeypatch)
    ai = Fair()
    ai.push(Step.WRITE, *drafts(info, 2))
    assert await run_pilot(pool, ai, plan(themes=(THEME, NEXT_THEME)), clock) == FINISHED
    assert steps(ai) == PASSING * 2  # no notes call, though a doubt is about a mistake, and the next theme written
    [warning] = pilot_lines(caplog, logging.WARNING)
    assert warning.startswith(f"run {RUN}, theme {THEME}: ")
    left, *written_next = await orders(pool)
    assert left == waiting  # neither written nor closed
    assert [(stored.order.theme_id, stored.status) for stored in written_next] == [(NEXT_THEME, "done")] * 2
    stored = await stored_theme(pool)
    assert (stored.notes, stored.doubts) == (unsettled.notes, (DOUBT, UNSETTLED))


async def test_notes_too_doubted_to_use_are_stored_and_never_settled_again(pool, content, caplog):
    caplog.set_level(logging.INFO, logger=LOGGER)
    notes = notes_for(content, THEME)  # four mistakes, so three left out would leave fewer than the fewest, two
    assert len(notes.mistakes) - 3 < MISTAKES[0]
    doubts = (
        doubt_on(notes, 0),
        Doubt("both-fine", notes.mistakes[1].tag, "American English allows it."),
        doubt_on(notes, 2),
    )
    ai = Fair()
    ai.push(Step.DRAFT, *[as_draft(notes)] * (1 + REVISIONS))
    ai.push(Step.AUDIT, *[audit_reply(*doubts)] * (1 + REVISIONS))
    assert await run_pilot(pool, ai, plan(), clock) == FINISHED
    stored = await stored_theme(pool)
    assert (stored.notes, stored.doubts) == (notes, (*doubts, UNSETTLED))  # stored whole, so as not to pay again
    assert await orders(pool) == []  # and no order is planned from them
    [warning] = pilot_lines(caplog, logging.WARNING)
    assert warning.startswith(f"run {RUN}, theme {THEME}: ")
    again = Fair()
    assert await run_pilot(pool, again, plan(), clock) == FINISHED
    assert again.calls == [] and await orders(pool) == []


@pytest.mark.parametrize(
    "error, result",
    [
        (AiOutOfQuota("the quota is used up"), QUOTA),
        (BudgetReached("the limit of 1 USD is reached"), BUDGET),
        (AiError("the provider is busy", retryable=True), None),  # raised
    ],
    ids=["quota", "budget", "error"],
)
@pytest.mark.parametrize("second", [True, False], ids=["second-audit", "first-audit"])
async def test_a_stop_during_the_notes_stores_nothing_of_that_theme(pool, content, error, result, second):
    drafted = grown(notes_for(content, THEME))
    revised = changed(drafted, drafted.mistakes[1].tag, wrong="She have gone there yesterday.")
    ai = Fair()
    ai.push(Step.DRAFT, as_draft(drafted, NEW_TAGS), as_draft(revised, NEW_TAGS))
    ai.push(Step.AUDIT, *([audit_reply(doubt_on(drafted, 1)), error] if second else [error]))
    if result is None:
        with pytest.raises(AiError) as raised:
            await run_pilot(pool, ai, plan(notes_only=True), clock)
        assert raised.value is error
    else:
        assert await run_pilot(pool, ai, plan(notes_only=True), clock) == result
    assert steps(ai) == ([Step.DRAFT, Step.AUDIT, Step.DRAFT, Step.AUDIT] if second else [Step.DRAFT, Step.AUDIT])
    async with pool.connection() as conn:
        after = await load_content(conn)
    assert after.themes[THEME].notes is None and after.themes[THEME].doubts == ()
    assert NEW_TAG not in after.tmap.families and after.map_version == content.map_version
    again = Fair()
    again.push(Step.DRAFT, as_draft(drafted, NEW_TAGS))
    again.push(Step.AUDIT, audit_reply())
    assert await run_pilot(pool, again, plan(notes_only=True), clock) == FINISHED
    assert steps(again) == [Step.DRAFT, Step.AUDIT]  # the theme's notes start again
    assert (await stored_theme(pool)).notes == drafted


async def test_notes_whose_audit_never_ran_are_settled_without_a_draft(pool, content):
    notes = notes_for(content, THEME)
    async with pool.connection() as conn:  # stored by a run that stopped before their audit was stored
        await set_notes(conn, THEME, notes, {}, T0)
    revised = changed(notes, notes.mistakes[1].tag, wrong="She have gone there yesterday.")
    ai = Fair()
    ai.push(Step.AUDIT, audit_reply(doubt_on(notes, 1)), audit_reply())
    ai.push(Step.DRAFT, as_draft(revised))
    assert await run_pilot(pool, ai, plan(notes_only=True), clock) == FINISHED
    assert steps(ai) == [Step.AUDIT, Step.DRAFT, Step.AUDIT]  # notes stored with no doubts at all are not audited yet
    stored = await stored_theme(pool)
    assert (stored.notes, stored.doubts) == (revised, ())
    last = Fair()
    assert await run_pilot(pool, last, plan(notes_only=True), clock) == FINISHED
    assert last.calls == []  # an audit that doubted nothing is an audit done


async def test_notes_the_map_changed_under_are_skipped_and_nothing_is_stored(pool, content, caplog):
    caplog.set_level(logging.INFO, logger=LOGGER)
    notes = notes_for(content, THEME)
    on_gone = replace(notes, mistakes=(*notes.mistakes[:-1], replace(notes.mistakes[-1], tag=GONE_TAG)))

    async def retire(step: Step) -> None:
        if step is Step.AUDIT:  # a load meanwhile takes the tag away
            async with pool.connection() as conn:
                await load_without(conn, GONE_THEME)

    ai = Watched(retire)
    ai.push(Step.DRAFT, as_draft(on_gone))
    ai.push(Step.AUDIT, audit_reply())
    assert await run_pilot(pool, ai, plan(notes_only=True), clock) == FINISHED
    assert steps(ai) == [Step.DRAFT, Step.AUDIT]
    [warning] = pilot_lines(caplog, logging.WARNING)
    assert warning.startswith(f"run {RUN}, theme {THEME}: skipped") and GONE_TAG in warning
    assert (await stored_theme(pool)).notes is None


async def test_notes_only_writes_nothing(pool, content):
    notes = notes_for(content, THEME)
    ai = Fair()
    ai.push(Step.DRAFT, as_draft(notes))
    ai.push(Step.AUDIT, audit_reply())
    assert await run_pilot(pool, ai, plan(notes_only=True), clock) == FINISHED
    assert steps(ai) == [Step.DRAFT, Step.AUDIT]
    assert await orders(pool) == []
    assert (await stored_theme(pool)).notes == notes


async def test_notes_only_settles_and_writes_nothing(pool, content):
    await given_notes(pool, NEXT_THEME, doubts=(doubt_on(notes_for(content, NEXT_THEME), 0),))
    drafted, stored_next = notes_for(content, THEME), notes_for(content, NEXT_THEME)
    revised = changed(drafted, drafted.mistakes[1].tag, wrong="She have gone there yesterday.")
    revised_next = changed(stored_next, stored_next.mistakes[0].tag, wrong="He has gone there yesterday.")
    ai = Fair()
    ai.push(Step.DRAFT, as_draft(drafted), as_draft(revised), as_draft(revised_next))
    ai.push(Step.AUDIT, audit_reply(doubt_on(drafted, 1)), audit_reply(), audit_reply())
    assert await run_pilot(pool, ai, plan(themes=(THEME, NEXT_THEME), notes_only=True), clock) == FINISHED
    # a new theme drafted and settled, then stored notes with a doubt about a mistake settled from it
    assert steps(ai) == [Step.DRAFT, Step.AUDIT, Step.DRAFT, Step.AUDIT, Step.DRAFT, Step.AUDIT]
    assert await orders(pool) == [] and await stock(pool) == []
    assert (await stored_theme(pool)).notes == revised
    assert (await stored_theme(pool, NEXT_THEME)).notes == revised_next


async def test_a_theme_whose_notes_cannot_be_drafted_is_skipped_and_the_next_one_runs(
    pool, content, monkeypatch, caplog
):
    caplog.set_level(logging.INFO, logger=LOGGER)
    info = await given_notes(pool, NEXT_THEME)
    known_orders(monkeypatch)
    notes = notes_for(content, THEME)
    faulty = as_draft(replace(notes, mistakes=notes.mistakes[: MISTAKES[0] - 1]))  # too few mistakes
    ai = Fair()
    ai.push(Step.DRAFT, faulty, faulty)
    ai.push(Step.WRITE, *drafts(info, 2))
    assert await run_pilot(pool, ai, plan(themes=(THEME, NEXT_THEME)), clock) == FINISHED
    assert steps(ai) == [Step.DRAFT, Step.DRAFT, *PASSING * 2]
    [warning] = pilot_lines(caplog, logging.WARNING)
    assert warning.startswith(f"run {RUN}, theme {THEME}: ") and f"hold {MISTAKES[0] - 1} mistakes" in warning
    assert {stored.order.theme_id for stored in await orders(pool)} == {NEXT_THEME}
    assert [row["theme_id"] for row in await stock(pool)] == [NEXT_THEME] * 2
    assert (await stored_theme(pool)).notes is None


async def test_the_second_theme_is_drafted_with_the_first_one_s_new_tag_listed(pool, content):
    notes = notes_for(content, THEME)
    grown = replace(notes, mistakes=(*notes.mistakes, replace(notes.mistakes[0], tag=NEW_TAG)))
    ai = Fair()
    ai.push(Step.DRAFT, as_draft(grown, {NEW_TAG: "tense"}), as_draft(notes_for(content, NEXT_THEME)))
    ai.push(Step.AUDIT, audit_reply(), audit_reply())
    assert await run_pilot(pool, ai, plan(themes=(THEME, NEXT_THEME), notes_only=True), clock) == FINISHED
    assert steps(ai) == [Step.DRAFT, Step.AUDIT] * 2
    first, second = [call.prompt.splitlines() for call in ai.calls if call.step is Step.DRAFT]
    listed = f"- {NEW_TAG} (family: tense), owned by"
    assert not any(line.startswith(listed) for line in first)
    assert any(line.startswith(listed) for line in second)
    assert (await stored_theme(pool, NEXT_THEME)).notes == notes_for(content, NEXT_THEME)


@pytest.mark.parametrize("doubts", [(), (DOUBT, UNSETTLED)], ids=["settled", "unsettled"])
async def test_notes_that_name_a_tag_the_map_no_longer_has_are_drafted_again(pool, content, doubts):
    notes = notes_for(content, THEME)
    stale = replace(notes, mistakes=(*notes.mistakes[:-1], replace(notes.mistakes[-1], tag=GONE_TAG)))
    async with pool.connection() as conn:
        await set_notes(conn, THEME, stale, {}, T0)
        await set_doubts(conn, THEME, doubts, T0)
        after = await load_without(conn, GONE_THEME)
    assert GONE_TAG not in after.tmap.families and after.themes[THEME].notes == stale
    fresh = notes_for(after, THEME)
    ai = Fair()
    ai.push(Step.DRAFT, as_draft(fresh))
    ai.push(Step.AUDIT, audit_reply(CARD_DOUBT))
    assert await run_pilot(pool, ai, plan(notes_only=True), clock) == FINISHED
    assert steps(ai) == [Step.DRAFT, Step.AUDIT]  # stale notes are drafted again, unsettled ones too
    stored = await stored_theme(pool)
    assert stored.notes == fresh != stale and stored.doubts == (CARD_DOUBT,)


@pytest.mark.parametrize("theme_id", ["zz-no-such-theme", GONE_THEME])
async def test_an_unknown_theme_is_refused_before_any_call(pool, theme_id):
    if theme_id == GONE_THEME:
        async with pool.connection() as conn:
            await load_without(conn, GONE_THEME)  # a retired theme is not live
    ai = Fair()
    with pytest.raises(ValueError, match=theme_id):
        await run_pilot(pool, ai, plan(themes=(THEME, theme_id)), clock)
    assert ai.calls == []
    assert await orders(pool) == [] and (await stored_theme(pool)).notes is None


@pytest.mark.parametrize(
    "changes",
    [{"per_theme": -1}, {"parallel": 0}, {"interests": ()}, {"interests": ("general", "chess")}],
    ids=["negative-count", "none-at-a-time", "no-interests", "unknown-interest"],
)
async def test_a_plan_that_cannot_be_carried_out_is_refused_before_any_call(pool, changes):
    ai = Fair()
    with pytest.raises(ValueError):
        await run_pilot(pool, ai, plan(**changes), clock)
    assert ai.calls == []


async def stopped_by_the_limit(pool: Pool, monkeypatch: pytest.MonkeyPatch) -> list[CandidateDraft]:
    """Run a plan of two orders under a limit the first order's calls reach; the drafts of the two orders."""
    info = await given_notes(pool)
    known_orders(monkeypatch)
    first, second = drafts(info, 2)
    inner = Fair()
    inner.push(Step.WRITE, first)
    limit = cost_usd(USAGE, inner.model) * len(PASSING)
    assert await run_pilot(pool, Meter(inner, limit), plan(), clock) == BUDGET
    assert steps(inner) == PASSING  # the second order's WRITE call was not made
    return [first, second]


async def test_the_budget_stops_the_run_and_keeps_what_was_paid_for(pool, monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger=LOGGER)
    await stopped_by_the_limit(pool, monkeypatch)
    done, waiting = await orders(pool)
    assert (done.status, done.attempts) == ("done", 1)
    assert (waiting.status, waiting.attempts) == ("open", 0)
    assert [row["key"] for row in await stock(pool)] == [f"ai-{RUN}-{done.id}"]
    assert any(line.startswith(f"run {RUN}, theme {THEME}: stopped") for line in pilot_lines(caplog))


async def test_an_exhausted_quota_stops_the_run_like_a_limit(pool, monkeypatch):
    info = await given_notes(pool)
    known_orders(monkeypatch)
    first, second = drafts(info, 2)
    ai = Fair()
    ai.push(Step.WRITE, first, AiOutOfQuota("the quota is used up"))
    assert await run_pilot(pool, Meter(ai), plan(), clock) == QUOTA
    assert steps(ai) == [*PASSING, Step.WRITE]
    done, waiting = await orders(pool)
    assert (done.status, waiting.status, waiting.attempts) == ("done", "open", 0)
    assert await attempts(pool, waiting.id) == []  # the failed call is no attempt
    assert len(await stock(pool)) == 1
    again = Fair()
    again.push(Step.WRITE, second)
    assert await run_pilot(pool, Meter(again), plan(), clock) == FINISHED
    assert steps(again) == PASSING
    assert [stored.status for stored in await orders(pool)] == ["done", "done"]
    assert [row["full_sentence"] for row in await stock(pool)] == [first.full_sentence, second.full_sentence]


async def test_a_second_run_continues_and_plans_nothing_again(pool, monkeypatch):
    _first, second = await stopped_by_the_limit(pool, monkeypatch)
    before = await orders(pool)

    def never(*args: Any) -> Any:
        raise AssertionError("the run's orders on the theme were planned again")

    monkeypatch.setattr(pilot, "plan_orders", never)
    ai = Fair()
    ai.push(Step.WRITE, second)
    assert await run_pilot(pool, Meter(ai), plan(per_theme=5), clock) == FINISHED
    assert steps(ai) == PASSING  # no notes drafted, and the first order not written again
    after = await orders(pool)
    assert [stored.id for stored in after] == [stored.id for stored in before] and len(after) == plan().per_theme
    assert [(stored.status, stored.attempts) for stored in after] == [("done", 1)] * 2
    assert [row["key"] for row in await stock(pool)] == [f"ai-{RUN}-{stored.id}" for stored in after]


async def test_a_stopped_run_continued_does_what_an_unstopped_one_does_on_a_fresh_database(
    pool, pg_template, monkeypatch
):
    known_orders(monkeypatch)
    stocks: list[list[dict[str, Any]]] = []
    async with fresh_pool(pg_template) as other:
        info = await given_notes(pool)
        assert await given_notes(other) == info
        first, second = drafts(info, 2)
        whole = Fair()
        whole.push(Step.WRITE, first, second)
        assert await run_pilot(pool, whole, plan(), clock) == FINISHED
        stopped, continued = Fair(), Fair()
        stopped.push(Step.WRITE, first, AiOutOfQuota("the quota is used up"))
        continued.push(Step.WRITE, second)
        assert await run_pilot(other, stopped, plan(), clock) == QUOTA
        assert await run_pilot(other, continued, plan(), clock) == FINISHED
        for each in (pool, other):
            stocks.append(
                await rows(each, "select key, body from coach.exercise where origin = 'pipeline' order by id")
            )
    said = [[(call.step, call.prompt) for call in ai.calls] for ai in (whole, stopped, continued)]
    assert said[0] == said[1][:-1] + said[2]  # the checks were shown the options as an unstopped run shows them
    assert said[1][-1] == said[2][0]  # the WRITE call the quota stopped
    assert stocks[0] == stocks[1] and len(stocks[0]) == 2  # the same keys, and the options mixed the same way


async def test_an_unfit_answer_flags_the_pilot_s_order_after_the_writer_s_call_alone(pool, monkeypatch):
    """The writer may answer unfit for any order, when the ordered mistakes cannot all be wrong in one natural
    sentence: the order ends there, with no check paid for, and the pilot closes it as flagged."""
    info = await given_notes(pool)
    known_orders(monkeypatch)
    [draft] = drafts(info, 1)
    ai = Fair()
    ai.push(Step.WRITE, draft.model_copy(update={"unfit": "No natural sentence fits."}))
    assert await run_pilot(pool, ai, plan(per_theme=1), clock) == FINISHED
    assert steps(ai) == [Step.WRITE]
    [stored] = await orders(pool)
    assert (stored.status, stored.attempts) == ("flagged", 1)
    assert [(row["faults"], row["accepted"]) for row in await attempts(pool, stored.id)] == [(["unfit"], False)]


async def test_an_open_order_whose_last_attempt_was_unfit_is_closed_and_never_resumed(pool, monkeypatch):
    """An unfit attempt is stored with its order's closing, so only an order stored before that rule can be open after
    one; such an order is closed as flagged without a call, and no writer is ever told a bare "unfit"."""
    info = await given_notes(pool)
    known_orders(monkeypatch)
    [draft] = drafts(info, 1)
    async with pool.connection() as conn:
        [stored] = await open_orders(conn, RUN, [order_for(info)], T0)
        unfit = Attempt(1, draft.model_copy(update={"unfit": "No natural sentence."}), (UNFIT,), (), USAGE, False)
        await record_attempt(conn, stored.id, unfit, T0)
    ai = Fair()
    assert await run_pilot(pool, ai, plan(per_theme=1), clock) == FINISHED
    assert ai.calls == []
    [closed] = await orders(pool)
    assert (closed.status, closed.attempts) == ("flagged", 1)
    with pytest.raises(ValueError, match="unfit"):
        lesson(order_for(info), unfit)


def test_a_pilot_run_may_not_take_a_night_s_name():
    with pytest.raises(PlanError, match="night-"):
        check_run_name("night-20261211")
    assert check_run_name("nightly-1") == "nightly-1"


@pytest.mark.parametrize("third_good, status", [(True, "done"), (False, "flagged")])
async def test_an_order_that_failed_twice_before_gets_one_more_attempt(pool, monkeypatch, third_good, status):
    info = await given_notes(pool)
    known_orders(monkeypatch)
    [draft] = drafts(info, 1)
    ai = Fair()
    ai.push(Step.WRITE, two_right(draft), two_right(draft), AiOutOfQuota("the quota is used up"))
    assert await run_pilot(pool, ai, plan(per_theme=1), clock) == QUOTA
    [stored] = await orders(pool)
    assert (stored.status, stored.attempts) == ("open", 2)
    again = Fair()
    again.push(Step.WRITE, draft if third_good else two_right(draft))
    assert await run_pilot(pool, again, plan(per_theme=1), clock) == FINISHED
    assert steps(again) == (PASSING if third_good else [Step.WRITE])
    # the third attempt is told what its last stored attempt taught, as the one the quota cut off was told
    assert written(again)[0] == written(ai)[-1]
    assert shown_draft(two_right(draft)) in written(again)[0] and "- one-right: " in written(again)[0]
    [after] = await orders(pool)
    assert (after.status, after.attempts) == (status, 3)
    assert [row["accepted"] for row in await attempts(pool, stored.id)] == [False, False, third_good]


async def test_a_flagged_order_is_closed_without_an_exercise(pool, monkeypatch):
    info = await given_notes(pool)
    known_orders(monkeypatch)
    [draft] = drafts(info, 1)
    ai = Fair()
    ai.push(Step.WRITE, two_right(draft), two_right(draft), two_right(draft))
    assert await run_pilot(pool, ai, plan(per_theme=1), clock) == FINISHED
    assert steps(ai) == [Step.WRITE] * 3
    [flagged] = await orders(pool)
    assert (flagged.status, flagged.attempts) == ("flagged", 3)
    assert await rows(pool, "select exercise_id from coach.write_order where id = %s", flagged.id) == [
        {"exercise_id": None}
    ]
    assert await stock(pool) == []


async def test_the_second_exercise_may_not_repeat_the_first(pool, monkeypatch):
    info = await given_notes(pool)
    known_orders(monkeypatch)
    first, second = drafts(info, 2)
    ai = Fair()
    ai.push(Step.WRITE, first, first, second)
    assert await run_pilot(pool, ai, plan(), clock) == FINISHED
    assert steps(ai) == [*PASSING, Step.WRITE, *PASSING]
    _done, rewritten = await orders(pool)
    assert [row["faults"] for row in await attempts(pool, rewritten.id)] == [["duplicate"], []]
    assert [row["full_sentence"] for row in await stock(pool)] == [first.full_sentence, second.full_sentence]
    assert avoided(written(ai)[1])[0] == first.full_sentence  # its writer was shown the sentence to avoid
    assert f"- In stock already: {first.full_sentence}" in written(ai)[2].splitlines()


async def test_each_writer_is_shown_the_theme_s_exercises_of_its_kind_the_newest_first(pool, monkeypatch):
    info = await given_notes(pool)
    known_orders(monkeypatch)
    first, second = drafts(info, 2)
    ai = Fair()
    ai.push(Step.WRITE, first, second)
    assert await run_pilot(pool, ai, plan(), clock) == FINISHED
    fill_gaps = await stocked_of_kind(pool, "fill_gap")
    assert [avoided(prompt) for prompt in written(ai)] == [fill_gaps, [first.full_sentence, *fill_gaps]]


async def test_a_writer_is_shown_at_most_the_newest_of_them(pool, monkeypatch):
    info = await given_notes(pool)
    known_orders(monkeypatch)
    monkeypatch.setattr(pilot, "AVOID_MOST", 2)
    first, second = drafts(info, 2)
    ai = Fair()
    ai.push(Step.WRITE, first, second)
    assert await run_pilot(pool, ai, plan(), clock) == FINISHED
    fill_gaps = await stocked_of_kind(pool, "fill_gap")
    # what this run accepted is the newest
    assert [avoided(prompt) for prompt in written(ai)] == [fill_gaps[:2], [first.full_sentence, fill_gaps[0]]]


async def test_a_sentence_another_run_stored_is_taken_too(pool, monkeypatch):
    info = await given_notes(pool)
    known_orders(monkeypatch)
    first, second = drafts(info, 2)
    earlier = Fair()
    earlier.push(Step.WRITE, first)
    assert await run_pilot(pool, earlier, plan(run="pilot-0", per_theme=1), clock) == FINISHED
    ai = Fair()
    ai.push(Step.WRITE, first, second)
    assert await run_pilot(pool, ai, plan(per_theme=1), clock) == FINISHED
    [stored] = await orders(pool)
    assert [row["faults"] for row in await attempts(pool, stored.id)] == [["duplicate"], []]
    assert [row["full_sentence"] for row in await stock(pool)] == [first.full_sentence, second.full_sentence]


async def test_an_error_keeps_what_was_recorded_and_is_raised(pool, monkeypatch):
    info = await given_notes(pool)
    known_orders(monkeypatch)
    first, second = drafts(info, 2)
    error = AiError("the provider is busy", retryable=True)
    ai = Fair()
    ai.push(Step.WRITE, first, two_right(second), error)
    with pytest.raises(AiError) as raised:
        await run_pilot(pool, ai, plan(), clock)
    assert raised.value is error
    done, waiting = await orders(pool)
    assert (done.status, waiting.status, waiting.attempts) == ("done", "open", 1)
    assert len(await stock(pool)) == 1
    again = Fair()
    again.push(Step.WRITE, second)
    assert await run_pilot(pool, again, plan(), clock) == FINISHED
    assert steps(again) == PASSING
    assert [row["number"] for row in await attempts(pool, waiting.id)] == [1, 2]
    assert [stored.status for stored in await orders(pool)] == ["done", "done"]
    assert written(again)[0] == written(ai)[-1]  # told what the attempt the error cut off was told


async def test_every_error_of_orders_side_by_side_is_seen(pool, monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger=LOGGER)
    info = await given_notes(pool)
    known_orders(monkeypatch)
    first = AiError("the provider is busy", retryable=True)
    later = RuntimeError("words of the error, which stay out of the log")
    ai = AnsweringAi(SideBySide(info, [first, later]))
    with pytest.raises(AiError) as raised:
        await run_pilot(pool, ai, plan(per_theme=4, parallel=2), clock)
    assert raised.value is first  # the first error is raised
    [warning] = pilot_lines(caplog, logging.WARNING)  # each later one is logged by its class
    assert warning.startswith(f"run {RUN}, theme {THEME}: ") and "RuntimeError" in warning
    assert "words of the error" not in caplog.text


async def test_an_order_the_notes_no_longer_serve_is_flagged_without_a_call(pool, monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger=LOGGER)
    info = await given_notes(pool)
    assert info.notes is not None and "no-third-s" not in {mistake.tag for mistake in info.notes.mistakes}
    async with pool.connection() as conn:  # planned when the notes held other mistakes
        [stale] = await open_orders(conn, RUN, [order_for(info, mistakes=("no-third-s", "be-omitted", "a-for-an"))], T0)
    ai = Fair()
    assert await run_pilot(pool, ai, plan(), clock) == FINISHED
    assert ai.calls == []
    assert await orders(pool) == [replace(stale, status="flagged")]
    [warning] = pilot_lines(caplog, logging.WARNING)
    assert warning.startswith(f"run {RUN}, theme {THEME}: order {stale.id} ") and "no-third-s" in warning


async def test_a_refusing_auditor_leaves_a_doubt_and_the_run_goes_on(pool, content, monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger=LOGGER)
    known_orders(monkeypatch)
    notes = notes_for(content, THEME)
    [draft] = drafts(info_with_notes(content, THEME), 1)
    ai = Fair()
    ai.push(Step.DRAFT, as_draft(notes))
    ai.push(Step.AUDIT, AiRefused("the model refused"))
    ai.push(Step.WRITE, draft)
    assert await run_pilot(pool, ai, plan(per_theme=1), clock) == FINISHED
    assert steps(ai) == [Step.DRAFT, Step.AUDIT, *PASSING]  # the theme's orders are written all the same
    stored = await stored_theme(pool)
    assert stored.notes == notes and stored.doubts == (AUDIT_REFUSED,)
    assert (AUDIT_REFUSED.item, AUDIT_REFUSED.where) == ("other", "audit")
    assert "refused" in AUDIT_REFUSED.why and "not audited" in AUDIT_REFUSED.why
    assert not any(dash in AUDIT_REFUSED.why for dash in ("—", "–"))
    [warning] = pilot_lines(caplog, logging.WARNING)
    assert warning.startswith(f"run {RUN}, theme {THEME}: the auditor refused")
    assert [stored.status for stored in await orders(pool)] == ["done"]
    again = Fair()
    assert await run_pilot(pool, again, plan(per_theme=1), clock) == FINISHED
    assert again.calls == []  # the refusal stands as the audit: no AUDIT call on every run


async def test_a_limit_reached_before_the_notes_stores_nothing(pool, content):
    inner = Fair()
    assert await run_pilot(pool, Meter(inner, Decimal(0)), plan(), clock) == BUDGET
    assert inner.calls == []
    assert (await stored_theme(pool)).notes is None and await orders(pool) == []


async def test_orders_run_side_by_side(pool, monkeypatch):
    info = await given_notes(pool)
    known_orders(monkeypatch)
    answers = SideBySide(info, [])
    ai = AnsweringAi(answers)
    assert await run_pilot(pool, ai, plan(per_theme=4, parallel=2), clock) == FINISHED
    assert answers.most == 2  # two orders were written at once, and never more
    assert steps(ai).count(Step.WRITE) == 4
    assert [stored.status for stored in await orders(pool)] == ["done"] * 4
    stocked = sorted(row["full_sentence"] for row in await stock(pool))
    assert stocked == sorted(draft.full_sentence for draft in drafts(info, 4))


@pytest.mark.parametrize(
    "error, result",
    [
        (AiOutOfQuota("the quota is used up"), QUOTA),
        (BudgetReached("the limit of 1 USD is reached"), BUDGET),
        (AiError("the provider is busy", retryable=True), None),  # raised
    ],
    ids=["quota", "budget", "error"],
)
async def test_a_stop_or_an_error_lets_the_orders_in_flight_finish_and_starts_none(pool, monkeypatch, error, result):
    info = await given_notes(pool)
    known_orders(monkeypatch)
    _first, second, *_rest = drafts(info, 4)
    ai = AnsweringAi(SideBySide(info, [error, second]))
    if result is None:
        with pytest.raises(AiError) as raised:
            await run_pilot(pool, ai, plan(per_theme=4, parallel=2), clock)
        assert raised.value is error
    else:
        assert await run_pilot(pool, ai, plan(per_theme=4, parallel=2), clock) == result
    assert steps(ai).count(Step.WRITE) == 2  # the third and the fourth order were not started
    after = await orders(pool)
    assert [(stored.status, stored.attempts) for stored in after] == [
        ("open", 0),
        ("done", 1),
        ("open", 0),
        ("open", 0),
    ]
    assert [row["key"] for row in await stock(pool)] == [f"ai-{RUN}-{after[1].id}"]


@pytest.mark.parametrize("first, then, result", [("quota", "budget", QUOTA), ("budget", "quota", BUDGET)])
async def test_the_first_stop_seen_names_the_result(pool, monkeypatch, first, then, result):
    stops = {"quota": AiOutOfQuota("the quota is used up"), "budget": BudgetReached("the limit is reached")}
    info = await given_notes(pool)
    known_orders(monkeypatch)
    ai = AnsweringAi(SideBySide(info, [stops[first], stops[then]]))
    assert await run_pilot(pool, ai, plan(per_theme=4, parallel=2), clock) == result
    assert [(stored.status, stored.attempts) for stored in await orders(pool)] == [("open", 0)] * 4


async def test_a_draft_another_order_took_meanwhile_is_not_stored_and_its_order_goes_on(pool, monkeypatch):
    info = await given_notes(pool)
    known_orders(monkeypatch)
    draft, _second, third = drafts(info, 3)
    ai = AnsweringAi(SideBySide(info, [draft, draft]))  # both pass every check before either is accepted
    assert await run_pilot(pool, ai, plan(parallel=2), clock) == FINISHED
    side_by_side = [step for step in PASSING for _order in range(2)]  # call for call
    assert steps(ai) == [*side_by_side, *PASSING]  # then the order that lost makes its next attempt
    done, lost = await orders(pool)
    assert (done.status, done.attempts, lost.status, lost.attempts) == ("done", 1, "done", 2)
    lost_attempts = await attempts(pool, lost.id)
    assert [(row["faults"], row["accepted"]) for row in lost_attempts] == [(["duplicate"], False), ([], True)]
    assert [row["full_sentence"] for row in await stock(pool)] == [draft.full_sentence, third.full_sentence]
    assert f"- In stock already: {draft.full_sentence}" in written(ai)[2].splitlines()  # told which one it lost
