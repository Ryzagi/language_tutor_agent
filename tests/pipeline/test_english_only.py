"""The pipeline, its calibration and the notes store work on the English course alone, beside others in the database."""

from datetime import timedelta

import pytest

from coach.content.notes_load import NotesFileError, load_notes, parse_notes_file
from coach.engine.levels import Level
from coach.engine.session import new_notebook
from coach.pipeline.night import _writable_themes
from coach.pipeline.pilot import PlanError, run_pilot
from coach.store.calibrate import stock_rows
from coach.store.content import load_content, load_course
from coach.store.notes import set_notes, usable_tags
from coach.store.topics import CUSTOM, eligible
from tests.pipeline.fake_ai import ScriptedAi
from tests.pipeline.samples import notes_for
from tests.pipeline.test_notes_load import EXPECTED_LINES, entry, mistake, notes_file
from tests.pipeline.test_pilot_run import plan
from tests.shell.conftest import T0, make_learner
from tests.shell.courses import load_courses

SPANISH = "es-a0-t1"


async def test_the_course_of_a_language_is_the_content_with_its_map(pool, content):
    whole = await load_courses(pool, T0, "es")
    async with pool.connection() as conn:
        assert await load_course(conn, "en") == whole.of("en") and whole.of("en").tmap == content.tmap


async def test_the_night_writes_for_english_learners_only(pool):
    whole = await load_courses(pool, T0, "es")
    for tg_user_id, lang in ((1, "en"), (2, "es")):
        await make_learner(
            pool,
            whole,
            tg_user_id=tg_user_id,
            lang=lang,
            nb=new_notebook(Level.A0, whole.of(lang).tmap),
            interests=["general", CUSTOM],
            custom_interest="dota 2",
        )
    async with pool.connection() as conn:
        [exercise] = await (await conn.execute("select id from coach.exercise order by id limit 1")).fetchall()
        await conn.execute(
            "insert into coach.sent (learner_id, serial, exercise_id, learner_day, purpose, request, sent_at,"
            " answered_at) select id, 1, %s, 1, 'new', '{}', %s, %s from coach.learner",
            (exercise["id"], T0, T0),
        )
        found = await eligible(conn, T0 - timedelta(days=1))
    assert [learner.lang for learner in found] == ["en"]


async def test_the_pilot_refuses_a_theme_of_another_language_before_any_call(pool):
    await load_courses(pool, T0, "es")
    ai = ScriptedAi()
    with pytest.raises(PlanError, match=SPANISH):
        await run_pilot(pool, ai, plan(themes=(SPANISH,)), lambda: T0)
    assert not ai.calls


async def test_the_night_deals_no_order_on_a_theme_of_another_language(pool):
    whole = await load_courses(pool, T0, "es")
    async with pool.connection() as conn:
        await set_notes(conn, SPANISH, notes_for(whole.of("es"), SPANISH), {}, T0)
        assert SPANISH in _writable_themes(await load_content(conn))  # its notes would do
        assert SPANISH not in _writable_themes(await load_course(conn, "en"))


async def test_the_calibration_reads_the_english_stock_only(pool):
    async with pool.connection() as conn:
        before = await stock_rows(conn)
    await load_courses(pool, T0, "es")
    async with pool.connection() as conn:
        assert [row.key for row in await stock_rows(conn)] == [row.key for row in before]


async def test_a_notes_file_is_loaded_beside_other_languages_and_may_not_name_their_themes(pool):
    whole = await load_courses(pool, T0, "es")
    async with pool.connection() as conn:
        course = await load_course(conn, "en")
        lines = await load_notes(conn, parse_notes_file(notes_file(), course), T0, dry_run=False)
        assert lines == EXPECTED_LINES
        stranger = [entry(SPANISH, mistake("es-a0-t1-a", "literal"), mistake("es-a0-t1-b", "literal"))]
        with pytest.raises(NotesFileError, match=f"{SPANISH}.*language"):
            parse_notes_file(stranger, whole.of("en"))
        after = await load_course(conn, "en")
    assert not any(tag.startswith("es-") for tag in usable_tags(after, "c2-subjunctive"))
