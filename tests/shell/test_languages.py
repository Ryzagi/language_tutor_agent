"""One stored content of several languages, and each learner on his own language's map."""

from dataclasses import replace
from datetime import timedelta

import pytest

from coach.content.languages import LANGUAGES, ORDERS
from coach.engine.adopt import thin
from coach.engine.codec import notebook_from_json
from coach.engine.levels import Level
from coach.engine.session import begin_day, new_notebook
from coach.store.content import ContentError, get_exercise, load_content, placement_pool, replace_content
from coach.store.learners import learner_tx
from tests.shell.conftest import T0, make_learner
from tests.shell.courses import course_exercises, course_families, course_placement, course_themes, load_courses

UID = 1001


async def rows(pool, query, *args):
    async with pool.connection() as conn:
        return await (await conn.execute(query, args or None)).fetchall()


def test_each_language_has_a_range_of_orders_of_its_own():
    assert {code: language.order_base for code, language in LANGUAGES.items()} == {"en": 0, "es": 1000, "zh": 2000}
    assert ORDERS == 1000 and all(code == language.code for code, language in LANGUAGES.items())


async def test_a_load_of_three_languages_comes_back_each_with_its_own_map(pool, content):
    assert content.taught == ("en",) and content.of("en").tmap == content.tmap
    whole = await load_courses(pool, T0, "es", "zh")
    assert whole.taught == ("en", "es", "zh")
    english, spanish, chinese = (whole.of(lang) for lang in ("en", "es", "zh"))
    assert english.tmap == content.tmap  # his map is the very one he had
    assert set(spanish.tmap.themes) == {"es-a0-t1", "es-a0-t2", "es-a1-t1", "es-a1-t2"}
    assert set(spanish.tmap.families) == {tag for i in course_themes("es") for tag in i.theme.tags}
    assert all(theme_id.startswith("zh-") for theme_id in chinese.tmap.themes) and len(chinese.tmap.themes) == 4
    assert len(whole.tmap.themes) == len(content.tmap.themes) + 8
    some = next(iter(content.tmap.themes))
    assert spanish.title(some) == content.title(some)  # titles of every language stay
    assert spanish.of("en").tmap == content.tmap  # and from one language's content another's
    assert not whole.of("fr").tmap.themes and whole.of("fr").taught == whole.taught
    assert (spanish.version, spanish.map_version) == (whole.version, whole.map_version)
    async with pool.connection() as conn:
        assert await load_content(conn) == whole


async def test_the_language_is_written_on_themes_exercises_and_placement_questions(pool):
    await load_courses(pool, T0, "es", "zh")
    for table, column in (("theme", "id"), ("exercise", "theme_id"), ("placement_item", "theme_id")):
        found = await rows(pool, f"select distinct lang, split_part({column}, '-', 1) as head from coach.{table}")
        langs = {(r["lang"], r["head"]) for r in found}
        assert {pair for pair in langs if pair[0] != "en"} == {("es", "es"), ("zh", "zh")}, table
        assert not {head for lang, head in langs if lang == "en"} & {"es", "zh"}, table


async def test_the_placement_pool_of_a_language_holds_its_questions_only(pool):
    await load_courses(pool, T0, "es", "zh")
    async with pool.connection() as conn:
        every = await placement_pool(conn)
        for lang in ("en", "es", "zh"):
            own = await placement_pool(conn, lang)
            assert own and {q.item.theme_id.split("-")[0] == lang for q in own} == ({True} if lang != "en" else {False})
            every = [q for q in every if q not in own]
    assert every == []


async def test_readings_are_stored_and_a_body_without_them_has_no_such_key(pool):
    await load_courses(pool, T0, "es", "zh")
    [chinese] = await rows(pool, "select id, body from coach.exercise where key = 'demo-zh-a0-t1-01'")
    [question] = await rows(pool, "select body from coach.placement_item where id = 'pl-zh-a0-t1-1'")
    assert (chinese["body"]["reading"], chinese["body"]["full_reading"]) == ("dú ___ 1.", "dú zì1 1.")
    assert question["body"]["reading"] == "dú ___ 1?"
    assert all("reading" in option for option in chinese["body"]["options"])
    async with pool.connection() as conn:
        stored = await get_exercise(conn, chinese["id"])
        assert replace(stored, id=0) == course_exercises(course_themes("zh"), 1)[0]
        assert await placement_pool(conn, "zh") == course_placement(course_themes("zh"))
    without = await rows(
        pool,
        "select count(*) as n from coach.exercise where lang <> 'zh'"
        " and (body::text like '%%\"reading\"%%' or body::text like '%%\"full_reading\"%%')",
    )
    assert without == [{"n": 0}]


async def test_a_load_of_the_same_content_again_writes_no_new_version_of_an_exercise(pool):
    await load_courses(pool, T0, "es", "zh")
    before = await rows(pool, "select id, key, status from coach.exercise order by id")
    first = (await rows(pool, "select version, map_version from coach.content_meta"))[0]
    again = await load_courses(pool, T0, "es", "zh")
    assert await rows(pool, "select id, key, status from coach.exercise order by id") == before
    assert (again.version, again.map_version) == (first["version"] + 1, first["map_version"])


async def refused(pool, themes, match):
    async with pool.connection() as conn:
        version = (await load_content(conn)).version
        with pytest.raises(ContentError, match=match):
            await replace_content(conn, themes, course_families(themes), [], [], T0)
        assert (await load_content(conn)).version == version


async def test_a_stored_theme_never_changes_its_language(pool):
    await load_courses(pool, T0, "es")
    await refused(pool, [replace(i, lang="zh") for i in course_themes("es")], "es-a0-t1")


async def test_a_theme_never_stands_on_a_theme_of_another_language(pool):
    spanish, chinese = course_themes("es"), course_themes("zh")
    mixed = replace(chinese[0], theme=replace(chinese[0].theme, prerequisites=("es-a0-t1",)))
    await refused(pool, [*spanish, mixed, *chinese[1:]], "zh-a0-t1.*es-a0-t1")


async def notebook(pool):
    [row] = await rows(
        pool,
        "select n.body, n.map_version from coach.notebook n join coach.learner l on l.id = n.learner_id"
        " where l.tg_user_id = %s",
        UID,
    )
    return notebook_from_json(row["body"]), row["map_version"]


async def test_an_english_notebook_comes_through_a_load_of_two_more_languages_unchanged(pool, content, contents):
    nb = begin_day(new_notebook(Level.B1, content.tmap), content.tmap)[0]
    await make_learner(pool, content, tg_user_id=UID, nb=nb)
    whole = await load_courses(pool, T0, "es", "zh")
    async with learner_tx(pool, contents, UID, T0 + timedelta(minutes=1)) as tx:
        assert tx.content.tmap == content.tmap and tx.content.map_version == whole.map_version
        assert tx.nb == nb
    assert await notebook(pool) == (thin(nb, content.tmap), whole.map_version)


async def test_a_spanish_learner_keeps_a_notebook_of_spanish_themes(pool, contents):
    first = await load_courses(pool, T0, "es")
    nb = new_notebook(Level.A0, first.of("es").tmap)
    await make_learner(pool, first, tg_user_id=UID, nb=nb, lang="es")
    later = await load_courses(pool, T0, "es", "zh")
    async with learner_tx(pool, contents, UID, T0) as tx:
        assert set(tx.content.tmap.themes) == set(tx.nb.progress) == {i.theme.id for i in course_themes("es")}
    assert await notebook(pool) == (thin(nb, later.of("es").tmap), later.map_version)
