from dataclasses import replace
from typing import Any

import pytest

from coach.content.model import Content, Exercise, ExerciseKind, Option, PlacementQuestion, ThemeInfo
from coach.engine.levels import Level
from coach.engine.placement import PlacementItem
from coach.engine.themes import MapError, Risk, Theme
from coach.store.content import (
    ContentCache,
    ContentError,
    get_exercise,
    load_content,
    placement_pool,
    replace_content,
)
from tests.shell.conftest import T0

FAMILIES = {"t-be-omitted": "be", "t-no-article": "articles", "t-past-form": "tense"}


def info(theme_id: str, level: Level, order: int, **fields: Any) -> ThemeInfo:
    return ThemeInfo(Theme(theme_id, level, order, **fields), f"{theme_id} ru", f"{theme_id} en", f"Rule {theme_id}.")


def themes() -> list[ThemeInfo]:
    return [
        info("t-a1-be", Level.A1, 1, risk=Risk.HIGH, tags=("t-be-omitted",)),
        info("t-a1-articles", Level.A1, 2, tags=("t-no-article",)),
        info("t-a2-past", Level.A2, 1, prerequisites=("t-a1-be",), risk=Risk.LOW, tags=("t-past-form",)),
    ]


def option(text: str, tag: str | None = None) -> Option:
    return Option(text, tag is None, tag, f"ru: {text}", f"en: {text}")


def exercise(theme_id: str, tag: str) -> Exercise:
    options = (option("is"), option("are", tag), option("be", tag))
    return Exercise(
        0,
        f"{theme_id}-01",
        theme_id,
        ExerciseKind.FILL_GAP,
        "general",
        False,
        "It ___ fine.",
        "It is fine.",
        options,
        None,
        None,
        None,
    )


def exercises() -> list[Exercise]:
    return [
        exercise("t-a1-be", "t-be-omitted"),
        exercise("t-a1-articles", "t-no-article"),
        exercise("t-a2-past", "t-past-form"),
    ]


def placement() -> list[PlacementQuestion]:
    options = (option("is"), option("are", "t-be-omitted"), option("be", "t-be-omitted"), option("am", "t-be-omitted"))
    return [PlacementQuestion(PlacementItem("pl-t-a1-be-1", "t-a1-be", Level.A1), "He ___ here.", options, False)]


async def load(pool, ts=None, fs=None, xs=None, ps=None) -> Content:
    async with pool.connection() as conn:
        return await replace_content(
            conn,
            themes() if ts is None else ts,
            FAMILIES if fs is None else fs,
            exercises() if xs is None else xs,
            placement() if ps is None else ps,
            T0,
        )


async def fetch(pool, query: str, *args: Any) -> list[dict[str, Any]]:
    async with pool.connection() as conn:  # None, not (): with () psycopg reads a literal % as a placeholder
        return await (await conn.execute(query, args or None)).fetchall()


async def exercise_id(pool, key: str) -> int:
    return (await fetch(pool, "select id from coach.exercise where key = %s", key))[0]["id"]


def retheme(index: int, **fields: Any):
    def change(ts, fs):
        ts[index] = replace(ts[index], theme=replace(ts[index].theme, **fields))
        return ts, fs

    return change


MAP_CHANGES = {
    "theme added": lambda ts, fs: ([*ts, info("t-a2-more", Level.A2, 2)], fs),
    "order": retheme(1, order=5),
    "prerequisites": retheme(2, prerequisites=("t-a1-be", "t-a1-articles")),
    "risk": retheme(0, risk=Risk.LOW),
    "tags": lambda ts, fs: retheme(0, tags=("t-be-extra", "t-be-omitted"))(ts, {**fs, "t-be-extra": "be"}),
    "family": lambda ts, fs: (ts, {**fs, "t-past-form": "verbs"}),
}
OTHER_CHANGES = {
    "nothing": lambda ts, xs: (ts, xs),
    "titles": lambda ts, xs: ([replace(ts[0], title_ru="new ru", title_en="new en"), *ts[1:]], xs),
    "rule card": lambda ts, xs: ([replace(ts[0], rule_card_ru="A new card."), *ts[1:]], xs),
    "exercise text": lambda ts, xs: (ts, [replace(xs[0], sentence="She ___ ok.", full_sentence="She is ok."), *xs[1:]]),
    "exercise dropped": lambda ts, xs: (ts, xs[1:]),
}


async def test_a_load_comes_back_as_it_went_in(pool):
    content = await load(pool)
    assert dict(content.tmap.themes) == {t.theme.id: t.theme for t in themes()}
    assert dict(content.tmap.families) == FAMILIES
    assert all(content.themes[t.theme.id] == t for t in themes())
    assert (content.title("t-a1-be"), content.title("t-a1-be", "en")) == ("t-a1-be ru", "t-a1-be en")
    ex_id = await exercise_id(pool, "t-a1-be-01")
    async with pool.connection() as conn:
        assert await load_content(conn) == content
        assert await get_exercise(conn, ex_id) == replace(exercises()[0], id=ex_id)
        assert await placement_pool(conn) == placement()
        with pytest.raises(KeyError):
            await get_exercise(conn, -1)


@pytest.mark.parametrize("change", MAP_CHANGES.values(), ids=list(MAP_CHANGES))
async def test_a_map_change_raises_both_versions_and_keeps_a_snapshot(pool, change):
    first = await load(pool)
    ts, fs = change(themes(), dict(FAMILIES))
    second = await load(pool, ts, fs)
    assert (second.version, second.map_version) == (first.version + 1, first.map_version + 1)
    snapshots = await fetch(pool, "select map_version from coach.map_snapshot order by map_version")
    assert [s["map_version"] for s in snapshots][-2:] == [first.map_version, second.map_version]


@pytest.mark.parametrize("change", OTHER_CHANGES.values(), ids=list(OTHER_CHANGES))
async def test_any_other_load_raises_only_the_version(pool, change):
    first = await load(pool)
    ts, xs = change(themes(), exercises())
    second = await load(pool, ts, xs=xs)
    assert (second.version, second.map_version) == (first.version + 1, first.map_version)


async def test_two_themes_of_one_level_can_swap_places(pool):  # unique (level, ord) is checked at commit
    await load(pool)
    ts = themes()
    ts[0] = replace(ts[0], theme=replace(ts[0].theme, order=2))
    ts[1] = replace(ts[1], theme=replace(ts[1].theme, order=1))
    content = await load(pool, ts)
    assert [t.id for t in content.tmap.at(Level.A1)] == ["t-a1-articles", "t-a1-be"]


async def test_a_stored_theme_never_changes_level(pool):  # adopt_map cannot re-level a theme (Task 3)
    first = await load(pool)
    ts = themes()
    ts[1] = replace(ts[1], theme=replace(ts[1].theme, level=Level.A2, order=2))
    with pytest.raises(ContentError, match="t-a1-articles"):
        await load(pool, ts)
    async with pool.connection() as conn:
        assert (await load_content(conn)).version == first.version


async def test_a_broken_map_writes_nothing(pool):
    first = await load(pool)
    ts = themes()
    ts[2] = replace(ts[2], theme=replace(ts[2].theme, prerequisites=("t-nowhere",)))
    with pytest.raises(MapError):
        await load(pool, ts)
    async with pool.connection() as conn:
        assert (await load_content(conn)).version == first.version


@pytest.mark.parametrize("bad_id", ["t-a2:past", "t-a2-" + "x" * 36])  # a ':'; 41 bytes
async def test_a_theme_id_that_cannot_ride_in_callback_data_is_refused(pool, bad_id):  # Task 14
    first = await load(pool)
    ts = themes()
    ts[2] = replace(ts[2], theme=replace(ts[2].theme, id=bad_id))
    xs = [replace(x, theme_id=bad_id) if x.theme_id == "t-a2-past" else x for x in exercises()]
    with pytest.raises(ContentError, match="callback data"):
        await load(pool, ts, xs=xs)
    async with pool.connection() as conn:
        assert (await load_content(conn)).version == first.version


async def test_content_on_a_theme_left_out_is_refused(pool):
    ts = [themes()[0], themes()[2]]  # t-a1-articles left out
    xs = [x for x in exercises() if x.theme_id != "t-a1-articles"]
    stray = replace(placement()[0], item=PlacementItem("pl-stray", "t-a1-articles", Level.A1))
    with pytest.raises(ContentError, match="t-a1-articles"):
        await load(pool, ts, xs=exercises())
    with pytest.raises(ContentError, match="t-a1-articles"):
        await load(pool, ts, xs=xs, ps=[*placement(), stray])


async def test_a_theme_left_out_is_retired_and_its_rows_kept(pool):  # Review Focus: the map loses a theme
    first = await load(pool)
    content = await load(pool, themes()[:2], xs=exercises()[:2])
    assert content.map_version == first.map_version + 1
    assert "t-a2-past" not in content.tmap.themes
    assert content.themes["t-a2-past"].retired and content.title("t-a2-past") == "t-a2-past ru"
    assert await fetch(pool, "select ord, retired from coach.theme where id = 't-a2-past'") == [
        {"ord": None, "retired": True}
    ]
    assert await fetch(pool, "select status from coach.exercise where theme_id = 't-a2-past'") == [{"status": "hidden"}]
    assert await fetch(pool, "select tag from coach.tag where theme_id = 't-a2-past'") == []


async def test_a_changed_exercise_is_updated_in_place_and_a_dropped_one_hidden(pool):  # neither has a sent row
    await load(pool)
    old_id = await exercise_id(pool, "t-a1-be-01")
    changed = replace(exercises()[0], sentence="She ___ fine.", full_sentence="She is fine.")
    await load(pool, xs=[changed, exercises()[2]])
    rows = await fetch(pool, "select key, status from coach.exercise where key like 't-a1-%' order by key")
    assert rows == [{"key": "t-a1-articles-01", "status": "hidden"}, {"key": "t-a1-be-01", "status": "live"}]
    async with pool.connection() as conn:
        assert await get_exercise(conn, old_id) == replace(changed, id=old_id)


async def test_the_cache_reloads_only_when_the_content_moved(pool):  # Review Focus: content reloaded mid-use
    await load(pool)
    cache = ContentCache()
    async with pool.connection() as conn:
        first = await cache.get(conn)
        assert await cache.get(conn) is first
    await load(pool, [replace(themes()[0], title_ru="renamed"), *themes()[1:]])
    async with pool.connection() as conn:
        second = await cache.get(conn)
    assert second.version == first.version + 1 and second.title("t-a1-be") == "renamed"
