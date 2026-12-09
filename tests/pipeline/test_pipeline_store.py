"""The pipeline's memory in the database: the orders of a run and the attempts at them, what every AI call cost and the
re-checks of stored exercises; and the exercises it wrote, which join the stock and which a content load leaves
alone."""

import uuid
from collections.abc import Iterator
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import psycopg
import pytest
from psycopg.types.json import Jsonb

from coach import devdb
from coach.ai.api import Step, Usage
from coach.ai.meter import Spend
from coach.ai.prices import cost_usd
from coach.content.fixture import fixture_exercises, fixture_placement, fixture_themes
from coach.content.model import Content, Exercise, ExerciseKind, ThemeInfo
from coach.engine.levels import Level
from coach.engine.notebook import ExerciseRequest, Purpose
from coach.engine.session import new_notebook
from coach.pipeline.candidate import to_exercise
from coach.pipeline.checks import Verdict
from coach.pipeline.run import Attempt
from coach.pipeline.writer import REFUSED
from coach.store import stock
from coach.store.content import ContentError, get_exercise, load_content, replace_content
from coach.store.db import Conn
from coach.store.learners import learner_tx
from coach.store.pipeline import (
    OWN_STEPS,
    Stocked,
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
from tests.pipeline.samples import draft_for, info_with_notes, order_for
from tests.shell.conftest import FIXTURE_PER_THEME, MIGRATIONS, T0, admin, make_learner

PIPELINE_MIGRATION = "20261209101000_coach_pipeline.sql"
THEME = "b1-present-perfect"  # B1: an order has four options
OTHER_THEME = "a2-past-simple"
LAST_THEME = "c2-subjunctive"  # the last theme of the map, and no theme's prerequisite
RUN = "run-1"
UID = 1001
DRAINED_FROM = 1001  # the serials the test reserves under, far above those his first day's questions get

Fixture = tuple[list[ThemeInfo], dict[str, str]]


def written(content: Content, theme_id: str = THEME, key: str = "w-1", seed: int = 3) -> Exercise:
    """An exercise the pipeline wrote on ``theme_id`` and accepted, its options mixed by ``seed``."""
    info = info_with_notes(content, theme_id)
    order = order_for(info)
    return to_exercise(order, draft_for(order, info), info, key, seed)


def fixture_without(theme_id: str) -> Fixture:
    themes, families = fixture_themes()
    return [info for info in themes if info.theme.id != theme_id], families


async def fixture_load(conn: Conn, fixture: Fixture | None = None, per_theme: int = FIXTURE_PER_THEME) -> Content:
    """Load the fixture content again, or the changed fixture given."""
    themes, families = fixture_themes() if fixture is None else fixture
    exercises = fixture_exercises(themes, per_theme=per_theme)
    return await replace_content(conn, themes, families, exercises, fixture_placement(themes), T0)


async def rows(conn: Conn, query: str, *args: Any) -> list[dict[str, Any]]:
    return await (await conn.execute(query, args or None)).fetchall()


@pytest.fixture
def before_pipeline(pg_template: devdb.Cluster, tmp_path: Path) -> Iterator[str]:
    """A database with the migrations before this one applied, as the live database has them; its dsn."""
    name = f"m_{uuid.uuid4().hex[:12]}"
    admin(pg_template, f"create database {name} owner coach_owner")
    earlier = tmp_path / "migrations"
    earlier.mkdir()
    for path in MIGRATIONS.glob("*.sql"):
        if path.name < PIPELINE_MIGRATION:
            (earlier / path.name).write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    devdb.apply_migrations(pg_template.dsn(name), earlier)
    yield pg_template.dsn(name)
    admin(pg_template, f"drop database {name} with (force)")


def test_the_migration_makes_every_stored_exercise_a_load_s_and_rewrites_no_row(before_pipeline):
    card = {"summary": "Rule.", "pattern": None, "examples": ["It *is*.", "We *are*."], "trap": None}
    with psycopg.connect(before_pipeline) as conn:
        conn.execute(
            "insert into coach.theme (id, level, ord, risk, title_ru, title_en, rule_card_ru)"
            " values ('t-a1-be', 1, 1, 'high', 'be ru', 'be en', %s)",
            (Jsonb(card),),
        )
        conn.execute(
            "insert into coach.exercise (key, theme_id, kind, interest, body)"
            " values ('t-a1-be-01', 't-a1-be', 'fill_gap', 'general', '{}'), ('t-a1-be-01~2', 't-a1-be', 'fill_gap',"
            " 'general', '{}')"
        )
        file_before = conn.execute("select pg_relation_filenode('coach.exercise')").fetchone()
    later = sorted(path.name for path in MIGRATIONS.glob("*.sql") if path.name > PIPELINE_MIGRATION)
    assert devdb.apply_migrations(before_pipeline, MIGRATIONS) == [PIPELINE_MIGRATION, *later]
    with psycopg.connect(before_pipeline) as conn:
        file_after = conn.execute("select pg_relation_filenode('coach.exercise')").fetchone()
        origins = conn.execute("select key, origin from coach.exercise order by key").fetchall()
    assert file_after == file_before  # the table was not rewritten
    assert origins == [("t-a1-be-01", "load"), ("t-a1-be-01~2", "load")]


async def test_orders_are_opened_and_read_back_in_order(pool, content):
    info = info_with_notes(content, THEME)
    orders = [order_for(info), order_for(info, ExerciseKind.PICK_REPLY, interest="tech", contrast=True)]
    other = order_for(info_with_notes(content, OTHER_THEME))
    async with pool.connection() as conn:
        opened = await open_orders(conn, RUN, [orders[0], other, orders[1]], T0)
        await open_orders(conn, "run-2", [orders[0]], T0 + timedelta(hours=1))
        again = await run_orders(conn, RUN)
        on_theme = await run_orders(conn, RUN, THEME)
        assert await open_orders(conn, "run-3", [], T0) == []
        none = await run_orders(conn, "run-3")
        created = await rows(conn, "select created_at from coach.write_order where run = %s", RUN)
    assert [stored.order for stored in opened] == [orders[0], other, orders[1]]
    assert [(stored.status, stored.attempts) for stored in opened] == [("open", 0)] * 3
    assert [stored.id for stored in opened] == sorted(stored.id for stored in opened)
    assert again == opened
    assert on_theme == [opened[0], opened[2]]
    assert none == []
    assert created == [{"created_at": T0}] * 3


async def test_an_attempt_is_recorded_with_its_draft_faults_and_verdicts(pool, content):
    info = info_with_notes(content, THEME)
    order = order_for(info)
    draft = draft_for(order, info)
    verdicts = (Verdict("solve", True, "", Usage(900, 40)), Verdict("pairwise", False, "both fit «here»", Usage(50, 5)))
    failed = Attempt(1, draft, (), verdicts, Usage(950, 45), False)
    refused = Attempt(2, None, (REFUSED,), (), Usage(), False)
    later = T0 + timedelta(minutes=1)
    async with pool.connection() as conn:
        [stored] = await open_orders(conn, RUN, [order], T0)
        await record_attempt(conn, stored.id, failed, T0)
        after_one = await run_orders(conn, RUN)
        await record_attempt(conn, stored.id, refused, later)
        after_two = await run_orders(conn, RUN)
        attempts = await rows(
            conn,
            "select number, draft, faults, verdicts, accepted, at from coach.write_attempt where order_id = %s"
            " order by number",
            stored.id,
        )
    assert [s.attempts for s in after_one] == [1] and [s.attempts for s in after_two] == [2]
    assert after_two[0].status == "open"
    assert attempts == [
        {
            "number": 1,
            "draft": draft.model_dump(mode="json"),
            "faults": [],
            "verdicts": [
                {"check": "solve", "passed": True, "detail": ""},
                {"check": "pairwise", "passed": False, "detail": "both fit «here»"},
            ],
            "accepted": False,
            "at": T0,
        },
        {"number": 2, "draft": None, "faults": [REFUSED], "verdicts": [], "accepted": False, "at": later},
    ]
    assert type(draft).model_validate(attempts[0]["draft"]) == draft


async def test_the_same_attempt_number_twice_is_refused(pool, content):
    info = info_with_notes(content, THEME)
    order = order_for(info)
    attempt = Attempt(1, draft_for(order, info), ("too-long",), (), Usage(), False)
    async with pool.connection() as conn:
        [stored] = await open_orders(conn, RUN, [order], T0)
        await record_attempt(conn, stored.id, attempt, T0)
    with pytest.raises(psycopg.errors.UniqueViolation):
        async with pool.connection() as conn:
            await record_attempt(conn, stored.id, replace(attempt, faults=()), T0)
    async with pool.connection() as conn:
        assert [s.attempts for s in await run_orders(conn, RUN)] == [1]


async def test_an_order_closes_as_done_with_its_exercise_or_as_flagged_without(pool, content):
    order = order_for(info_with_notes(content, THEME))
    async with pool.connection() as conn:
        done, flagged, still_open = await open_orders(conn, RUN, [order, order, order], T0)
        exercise_id = await add_exercise(conn, written(content), content.tmap.families)
        await close_order(conn, done.id, exercise_id)
        await close_order(conn, flagged.id, None)
        closed = await run_orders(conn, RUN)
        links = await rows(conn, "select exercise_id from coach.write_order order by id")
        with pytest.raises(ValueError, match=f"order {done.id} is not open"):
            await close_order(conn, done.id, None)  # a closed order stays as it closed
        with pytest.raises(ValueError, match="is not open"):
            await close_order(conn, -1, None)
        again = await run_orders(conn, RUN)
    assert [stored.status for stored in closed] == ["done", "flagged", "open"]
    assert links == [{"exercise_id": exercise_id}, {"exercise_id": None}, {"exercise_id": None}]
    assert again == closed and still_open.status == "open"


async def test_a_stored_exercise_is_live_and_served_to_a_learner(harness, content):
    learner = await make_learner(harness.pool, content, tg_user_id=UID)
    theme_id = new_notebook(Level.B1, content.tmap).first_theme  # alone in his first week: his first question's
    assert theme_id is not None
    async with learner_tx(harness.pool, harness.contents, UID, T0) as tx:
        assert tx is not None
        drained: list[int] = []
        while sent := await stock.reserve(
            tx, ExerciseRequest(theme_id, Purpose.REVIEW, serial=DRAINED_FROM + len(drained))
        ):
            drained.append(sent.exercise.id)
    assert len(drained) == FIXTURE_PER_THEME  # he has been sent every exercise of the theme
    exercise = written(content, theme_id)
    async with harness.pool.connection() as conn:
        exercise_id = await add_exercise(conn, exercise, content.tmap.families)
    await harness.say(UID, "/today")
    questions = [shown for shown in harness.chat(UID) if any(data.startswith("a:") for data in shown.buttons)]
    async with harness.pool.connection() as conn:
        served = await rows(
            conn, "select exercise_id from coach.sent where learner_id = %s and serial < %s", learner.id, DRAINED_FROM
        )
    assert len(questions) == 1
    assert served == [{"exercise_id": exercise_id}]


async def test_a_stored_exercise_keeps_its_option_order(pool, content):
    exercise = written(content, seed=3)
    order = order_for(info_with_notes(content, THEME))
    as_written = draft_for(order, info_with_notes(content, THEME)).options
    assert [option.text for option in exercise.options] != [option.text for option in as_written]  # mixed
    async with pool.connection() as conn:
        exercise_id = await add_exercise(conn, exercise, content.tmap.families)
        stored = await get_exercise(conn, exercise_id)
        columns = await rows(
            conn, "select origin, status, lang, tags, families from coach.exercise where id = %s", exercise_id
        )
        after = await load_content(conn)
    assert stored.options == exercise.options
    assert stored == replace(exercise, id=exercise_id)
    tags = sorted(order.mistakes)
    families = sorted({content.tmap.families[tag] for tag in tags})
    assert columns == [{"origin": "pipeline", "status": "live", "lang": "en", "tags": tags, "families": families}]
    assert (after.version, after.map_version) == (content.version, content.map_version)  # no new content version


async def test_a_content_load_leaves_the_pipeline_s_exercises_alone(pool, content):
    exercise = written(content)
    loads = "select id, key, status, body from coach.exercise where origin = 'load' order by id"
    async with pool.connection() as conn:
        before = await rows(conn, loads)
        exercise_id = await add_exercise(conn, exercise, content.tmap.families)
        stored = await rows(conn, "select id, key, status, origin, body from coach.exercise where origin = 'pipeline'")
        reloaded = await fixture_load(conn)
        kept = await rows(conn, "select id, key, status, origin, body from coach.exercise where origin = 'pipeline'")
        after = await rows(conn, loads)
        again = await get_exercise(conn, exercise_id)
    assert reloaded.version == content.version + 1
    assert stored[0]["status"] == "live" and kept == stored
    assert again == replace(exercise, id=exercise_id)
    assert after == before  # the fixture's own exercises are neither duplicated nor hidden
    assert all(row["status"] == "live" for row in after)


async def test_a_theme_a_load_retires_keeps_the_pipeline_s_exercises_for_its_return(pool, content):
    exercise = written(content, LAST_THEME)
    statuses = (
        "select origin, array_agg(distinct status order by status) as statuses from coach.exercise"
        " where theme_id = %s group by origin order by origin"
    )
    async with pool.connection() as conn:
        exercise_id = await add_exercise(conn, exercise, content.tmap.families)
        retired = await fixture_load(conn, fixture_without(LAST_THEME))
        while_retired = await rows(conn, statuses, LAST_THEME)
        returned = await fixture_load(conn)
        after = await rows(conn, statuses, LAST_THEME)
        again = await get_exercise(conn, exercise_id)
    assert LAST_THEME not in retired.tmap.themes  # the map no longer serves the theme, whatever its exercises' origin
    assert while_retired == [{"origin": "load", "statuses": ["hidden"]}, {"origin": "pipeline", "statuses": ["live"]}]
    assert LAST_THEME in returned.tmap.themes
    assert after == [{"origin": "load", "statuses": ["live"]}, {"origin": "pipeline", "statuses": ["live"]}]
    assert again == replace(exercise, id=exercise_id)


async def test_a_load_that_names_a_key_the_pipeline_holds_is_refused_and_writes_nothing(pool, content):
    taken = written(content, key=f"{THEME}-{FIXTURE_PER_THEME + 1:02d}")  # the next fixture exercise's key
    everything = "select id, key, status, origin, body from coach.exercise order by id"
    async with pool.connection() as conn:
        await add_exercise(conn, taken, content.tmap.families)
        before, rows_before = await load_content(conn), await rows(conn, everything)
        with pytest.raises(ContentError, match=f"'{taken.key}' of theme '{THEME}'"):
            await fixture_load(conn, per_theme=FIXTURE_PER_THEME + 1)
        assert await load_content(conn) == before
        assert await rows(conn, everything) == rows_before


async def test_the_stocked_exercises_are_the_theme_s_exercises_as_written_the_newest_first(pool, content):
    exercise = replace(written(content), full_sentence="  She  WALKS to work\tevery day!  ")
    reply = replace(
        written(content, key="w-3"), kind=ExerciseKind.PICK_REPLY, sentence="Do you walk?", full_sentence="Yes, I do."
    )
    themes, _ = fixture_themes()
    fixture = [e for e in fixture_exercises(themes, per_theme=FIXTURE_PER_THEME) if e.theme_id == THEME]
    async with pool.connection() as conn:
        exercise_id = await add_exercise(conn, exercise, content.tmap.families)
        await add_exercise(conn, written(content, OTHER_THEME, key="w-2"), content.tmap.families)
        await add_exercise(conn, reply, content.tmap.families)
        await conn.execute(
            "update coach.exercise set status = 'hidden' where key = %s or id = %s", (fixture[0].key, exercise_id)
        )
        taken = await stocked_exercises(conn, THEME)
        none = await stocked_exercises(conn, "zz-no-such-theme")
    newest_first = [reply, exercise, *reversed(fixture)]  # hidden ones too, and not normalised
    assert taken == [Stocked(e.kind, e.sentence, e.full_sentence) for e in newest_first]
    assert taken[1].full_sentence == "  She  WALKS to work\tevery day!  "
    assert none == []


async def test_an_order_s_last_attempt_comes_back_as_it_was_stored(pool, content):
    info = info_with_notes(content, THEME)
    order = order_for(info)
    draft = draft_for(order, info)
    verdicts = (Verdict("solve", True, "", Usage(900, 40)), Verdict("pairwise", False, "both fit «here»", Usage(50, 5)))
    attempts = [
        Attempt(1, None, (REFUSED,), (), Usage(70, 0), False),
        Attempt(2, draft, (), verdicts, Usage(950, 45), False),
        Attempt(3, draft, ("tags", "duplicate"), (), Usage(10, 5), False),
    ]
    async with pool.connection() as conn:
        first, second = await open_orders(conn, RUN, [order, order], T0)
        none = await last_attempt(conn, first.id)
        lasts = []
        for attempt in attempts:
            await record_attempt(conn, first.id, attempt, T0)
            lasts.append(await last_attempt(conn, first.id))
        await record_attempt(conn, second.id, replace(attempts[0], number=1), T0)  # another order's attempt
        assert await last_attempt(conn, first.id) == lasts[-1]
    assert none is None
    unbilled = tuple(replace(verdict, usage=Usage()) for verdict in verdicts)  # usage is not stored
    assert lasts == [
        Attempt(1, None, (REFUSED,), (), Usage(), False),
        Attempt(2, draft, (), unbilled, Usage(), False),
        Attempt(3, draft, ("tags", "duplicate"), (), Usage(), False),
    ]


async def test_spend_and_rechecks_are_recorded(pool, content):
    write = Spend(Step.WRITE, "gpt-5.4", Usage(1200, 300, 1000), cost_usd(Usage(1200, 300, 1000), "gpt-5.4"))
    tiny = Spend(Step.SOLVE, "gpt-5.4-mini", Usage(3, 0, 0), cost_usd(Usage(3, 0, 0), "gpt-5.4-mini"))
    assert (write.cost, tiny.cost) == (Decimal("0.0075"), Decimal("0.00000225"))
    async with pool.connection() as conn:
        exercise_id = await add_exercise(conn, written(content), content.tmap.families)
        await record_spend(conn, RUN, write, T0)
        await record_spend(conn, RUN, tiny, T0 + timedelta(seconds=1))
        await record_recheck(conn, exercise_id, "gpt-5.4-mini", "solve", False, "picked option 2 «here»", T0)
        spent = await rows(
            conn,
            "select run, step, model, input_tokens, cached_tokens, output_tokens, cost_usd, at from coach.ai_spend"
            " order by id",
        )
        rechecks = await rows(conn, "select exercise_id, model, kind, passed, detail, at from coach.recheck")
    assert spent == [
        {
            "run": RUN,
            "step": "write",
            "model": "gpt-5.4",
            "input_tokens": 1200,
            "cached_tokens": 1000,
            "output_tokens": 300,
            "cost_usd": Decimal("0.007500"),
            "at": T0,
        },
        {
            "run": RUN,
            "step": "solve",
            "model": "gpt-5.4-mini",
            "input_tokens": 3,
            "cached_tokens": 0,
            "output_tokens": 0,
            "cost_usd": Decimal("0.000003"),  # rounded up to the micro-dollar: never less than was measured
            "at": T0 + timedelta(seconds=1),
        },
    ]
    assert rechecks == [
        {
            "exercise_id": exercise_id,
            "model": "gpt-5.4-mini",
            "kind": "solve",
            "passed": False,
            "detail": "picked option 2 «here»",
            "at": T0,
        }
    ]


async def test_the_exercises_a_run_accepted_await_a_recheck_until_the_model_made_one(pool, content):
    order = order_for(info_with_notes(content, THEME))
    mini = "gpt-5.4-mini"
    async with pool.connection() as conn:
        done, flagged, _open, later = await open_orders(conn, RUN, [order] * 4, T0)
        [elsewhere] = await open_orders(conn, "run-2", [order], T0)
        accepted = []
        for stored, key in [(done, "w-1"), (later, "w-2"), (elsewhere, "w-3")]:
            exercise_id = await add_exercise(conn, written(content, key=key), content.tmap.families)
            await close_order(conn, stored.id, exercise_id)
            accepted.append(exercise_id)
        await close_order(conn, flagged.id, None)
        first, second, other_run = accepted
        before = await awaiting_recheck(conn, RUN, mini, "solve")
        await record_recheck(conn, first, mini, "solve", False, REFUSED, T0)
        await record_recheck(conn, second, "gpt-5.4", "solve", True, "", T0)  # another model
        await record_recheck(conn, second, mini, "explain", True, "", T0)  # another kind
        after = await awaiting_recheck(conn, RUN, mini, "solve")
        by_another = await awaiting_recheck(conn, RUN, "gpt-5.4", "solve")
        none = await awaiting_recheck(conn, "run-3", mini, "solve")
    assert before == [first, second] and first < second  # the done orders' exercises, in id order
    assert other_run not in before
    assert after == [second]  # a failed re-check is a re-check made
    assert by_another == [first]
    assert none == []


async def test_the_models_of_a_run_s_spend_are_found_by_step(pool):
    calls = [(RUN, Step.WRITE, "gpt-5.4"), (RUN, Step.SOLVE, "gpt-5.4-mini"), ("run-2", Step.PAIRWISE, "gpt-5.4-mini")]
    async with pool.connection() as conn:
        for run, step, model in calls:
            await record_spend(conn, run, Spend(step, model, Usage(10, 1), cost_usd(Usage(10, 1), model)), T0)
        own = await spend_models(conn, RUN, OWN_STEPS)
        solving = await spend_models(conn, RUN, {Step.SOLVE})
        none = await spend_models(conn, RUN, ())
    assert OWN_STEPS == set(Step) - {Step.SOLVE}
    assert own == {"gpt-5.4"}  # another run's pairwise check is not this run's
    assert solving == {"gpt-5.4-mini"}
    assert none == set()


async def test_a_key_with_the_version_mark_is_refused(pool, content):
    async with pool.connection() as conn:
        with pytest.raises(ContentError, match="'w~1'"):
            await add_exercise(conn, written(content, key="w~1"), content.tmap.families)
        assert await rows(conn, "select id from coach.exercise where origin = 'pipeline'") == []


async def test_a_tag_the_map_does_not_hold_is_refused(pool, content):
    exercise = written(content)
    wrong = next(n for n, option in enumerate(exercise.options) if not option.right)
    options = list(exercise.options)
    options[wrong] = replace(options[wrong], tag="no-such-tag")
    async with pool.connection() as conn:
        with pytest.raises(ContentError, match=f"theme '{THEME}' has the tag 'no-such-tag'"):
            await add_exercise(conn, replace(exercise, options=tuple(options)), content.tmap.families)
        assert await rows(conn, "select id from coach.exercise where origin = 'pipeline'") == []
