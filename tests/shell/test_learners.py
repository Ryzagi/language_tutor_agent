import asyncio
from collections.abc import Mapping
from dataclasses import fields, is_dataclass
from datetime import UTC, datetime, time, timedelta
from typing import Any

import pytest

from coach.content.fixture import fixture_exercises, fixture_placement, fixture_themes
from coach.content.model import RuleCard, ThemeInfo
from coach.engine.codec import CODEC_VERSION
from coach.engine.levels import Level
from coach.engine.notebook import Answer, AnswerKind, Outcome, progress_of
from coach.engine.session import begin_day, new_notebook, next_request, record_answer, set_paused
from coach.engine.themes import Theme
from coach.store.content import ContentCache, ContentError, replace_content
from coach.store.learners import Learner, NewLearner, _learner, by_id_tx, count, learner_tx, mark_shown
from tests.shell.conftest import T0, make_learner


async def rows(pool, query: str, *args: Any) -> list[dict[str, Any]]:
    async with pool.connection() as conn:  # None, not (): with () psycopg reads a literal % as a placeholder
        return await (await conn.execute(query, args or None)).fetchall()


def assert_same(a: Any, b: Any) -> None:
    """Equal, and of exactly the same types all the way down: a StrEnum equals its string."""
    assert type(a) is type(b), (a, b)
    if is_dataclass(a):
        for f in fields(a):
            assert_same(getattr(a, f.name), getattr(b, f.name))
    elif isinstance(a, Mapping):
        assert a.keys() == b.keys()
        for key in a:
            assert_same(a[key], b[key])
    elif isinstance(a, (tuple, list)):
        assert len(a) == len(b)
        for x, y in zip(a, b):
            assert_same(x, y)
    else:
        assert a == b


def busy_notebook(tmap):
    """Day 2 with a tag hit, answer days, extras, a streak and yesterday's kept request with its serial."""
    nb = new_notebook(Level.B1, tmap)
    nb, first = next_request(nb, tmap)
    tag = tmap.get(first.theme_id).tags[0]
    answer = Answer(
        first.theme_id, AnswerKind.MAIN, Outcome.WRONG, chosen_tag=tag, exercise_kind="fill_gap", serial=first.serial
    )
    nb, _ = record_answer(nb, tmap, answer)
    nb, _ = next_request(nb, tmap)
    nb, _ = begin_day(nb, tmap)
    assert nb.today.late is not None and nb.tag_hits
    return nb


async def test_a_learner_has_one_field_per_column_in_order(pool):
    columns = await rows(
        pool,
        "select column_name from information_schema.columns"
        " where table_schema = 'coach' and table_name = 'learner' order by ordinal_position",
    )
    assert [f.name for f in fields(Learner)] == [c["column_name"] for c in columns]


async def test_a_column_the_code_does_not_know_leaves_the_learner_as_it_is(pool, content):
    # A migration lands minutes before the code that knows its columns, and stays when that code fails to start.
    learner = await make_learner(pool, content, declared_level=3, interests=["tech", "general"])
    (row,) = await rows(pool, "select * from coach.learner where id = %s", learner.id)
    assert_same(_learner({**row, "zz_future": "from a newer migration"}), learner)
    assert_same(_learner(row), learner)


async def test_a_column_the_learner_needs_and_the_row_lacks_still_fails(pool, content):
    learner = await make_learner(pool, content)
    (row,) = await rows(pool, "select * from coach.learner where id = %s", learner.id)
    del row["quiet"]
    with pytest.raises(KeyError, match="quiet"):
        _learner({**row, "zz_future": None})


async def test_make_learner_gives_a_learner_ready_for_the_daily_loop(pool, content, contents):
    learner = await make_learner(pool, content)
    assert (learner.tg_user_id, learner.onboarding_step, learner.zone, learner.local_time) == (
        1001,
        "done",
        "Europe/Berlin",
        time(21, 40),
    )
    assert (learner.interests, learner.day) == (("general",), 1)
    assert learner.next_boundary_at == datetime(2026, 12, 7, 20, 40, tzinfo=UTC)  # 21:40 Berlin, T0's evening
    async with learner_tx(pool, contents, 1001, T0) as tx:
        assert tx is not None and tx.learner == learner and tx.nb == new_notebook(Level.B1, content.tmap)


async def test_learner_tx_yields_none_for_a_stranger_and_creates_him_when_asked(pool, contents):
    async with learner_tx(pool, contents, 2002, T0) as tx:
        assert tx is None
    async with learner_tx(pool, contents, 2002, T0, create=NewLearner(chat_id=5002, language_code="ru")) as tx:
        assert tx is not None and tx.nb is None
        learner = tx.learner
        assert (learner.tg_user_id, learner.chat_id, learner.language_code, learner.created_at) == (
            2002,
            5002,
            "ru",
            T0,
        )
        assert (learner.onboarding_step, learner.interests, learner.day, learner.declared_level) == (
            "greeting",
            (),
            0,
            None,
        )
    later = T0 + timedelta(hours=1)
    async with learner_tx(pool, contents, 2002, later, create=NewLearner(chat_id=9, language_code=None)) as tx:
        assert tx is not None and (tx.learner.chat_id, tx.learner.created_at) == (5002, T0)  # the row is kept
    async with pool.connection() as conn:
        assert await count(conn) == 1


async def test_a_stored_notebook_comes_back_with_exactly_its_types(pool, content, contents):  # Review Focus
    nb = busy_notebook(content.tmap)
    await make_learner(pool, content, nb=nb)
    async with learner_tx(pool, contents, 1001, T0) as tx:
        assert tx is not None
        assert_same(tx.nb, nb)
        assert tx.learner.day == nb.day == 2


async def test_a_notebook_is_stored_without_the_themes_nobody_touched_and_opens_whole(pool, content, contents):
    nb = busy_notebook(content.tmap)
    learner = await make_learner(pool, content, nb=nb)  # stored whole, as the code before the short form did
    async with learner_tx(pool, contents, 1001, T0) as tx:
        tx.nb = changed = set_paused(tx.nb, True)
    [row] = await rows(pool, "select body from coach.notebook where learner_id = %s", learner.id)
    touched = {t for t, p in changed.progress.items() if p != progress_of(new_notebook(nb.level, content.tmap), t)}
    assert touched <= row["body"]["progress"].keys() < changed.progress.keys()
    async with learner_tx(pool, contents, 1001, T0) as tx:
        assert tx is not None
        assert_same(tx.nb, changed)
        assert tx._calls == []  # nothing was adopted


async def test_the_notebook_is_written_only_when_a_call_changed_it(pool, content, contents):
    learner = await make_learner(pool, content)
    async with learner_tx(pool, contents, 1001, T0 + timedelta(hours=1)):
        pass
    query = (
        "select n.updated_at, n.map_version, n.codec_version, l.day from coach.notebook n"
        " join coach.learner l on l.id = n.learner_id where l.id = %s"
    )
    assert (await rows(pool, query, learner.id))[0]["updated_at"] == T0
    async with learner_tx(pool, contents, 1001, T0 + timedelta(hours=2)) as tx:
        tx.nb, _ = begin_day(tx.nb, tx.content.tmap)
    assert await rows(pool, query, learner.id) == [
        {
            "updated_at": T0 + timedelta(hours=2),
            "map_version": content.map_version,
            "codec_version": CODEC_VERSION,
            "day": 2,
        }
    ]


async def test_only_the_changed_columns_are_written(pool, content, contents):
    learner = await make_learner(pool, content)
    async with learner_tx(pool, contents, 1001, T0) as tx:
        await tx.conn.execute(
            "update coach.learner set offer_day = 9 where id = %s", (learner.id,)
        )  # as stock code may
        tx.update(interest_cursor=4, waiting_for="custom_interest")
        assert (tx.learner.interest_cursor, tx.learner.offer_day) == (4, 0)
    assert await rows(
        pool, "select interest_cursor, waiting_for, offer_day from coach.learner where id = %s", learner.id
    ) == [{"interest_cursor": 4, "waiting_for": "custom_interest", "offer_day": 9}]


async def test_an_error_rolls_the_whole_action_back(pool, content, contents):
    learner = await make_learner(pool, content)
    with pytest.raises(RuntimeError):
        async with learner_tx(pool, contents, 1001, T0) as tx:
            tx.update(interest_cursor=4)
            tx.nb = set_paused(tx.nb, True)
            tx.call("set_paused", paused=True)
            tx.event("too_hard")
            raise RuntimeError("the flow failed")
    async with learner_tx(pool, contents, 1001, T0) as tx:
        assert tx is not None and tx.learner == learner and not tx.nb.paused
    assert await rows(pool, "select seq from coach.engine_call where learner_id = %s", learner.id) == []
    assert await rows(pool, "select id from coach.event where learner_id = %s", learner.id) == []


async def test_delete_removes_every_row_of_his_and_writes_nothing_else(pool, content, contents):  # §17
    learner = await make_learner(pool, content)
    async with learner_tx(pool, contents, 1001, T0) as tx:
        tx.update(interest_cursor=4)
        tx.nb = set_paused(tx.nb, True)
        tx.call("set_paused", paused=True)
        tx.event("too_hard")
        tx.delete()
    for table in ("learner", "notebook", "engine_call", "event"):
        column = "id" if table == "learner" else "learner_id"
        assert await rows(pool, f"select 1 from coach.{table} where {column} = %s", learner.id) == [], table


async def test_engine_calls_are_logged_in_order_with_the_map_version(pool, content, contents):
    learner = await make_learner(pool, content)
    async with learner_tx(pool, contents, 1001, T0) as tx:
        tx.call("begin_day")
        tx.call("next_request")
    later = T0 + timedelta(hours=1)
    async with learner_tx(pool, contents, 1001, later) as tx:
        tx.call("record_answer", serial=1, outcome="right", late=False)
    mv = content.map_version
    query = "select seq, at, map_version, name, args from coach.engine_call where learner_id = %s order by seq"
    assert await rows(pool, query, learner.id) == [
        {"seq": 1, "at": T0, "map_version": mv, "name": "begin_day", "args": {}},
        {"seq": 2, "at": T0, "map_version": mv, "name": "next_request", "args": {}},
        {
            "seq": 3,
            "at": later,
            "map_version": mv,
            "name": "record_answer",
            "args": {"serial": 1, "outcome": "right", "late": False},
        },
    ]


async def test_events_are_written_with_the_time_and_data(pool, content, contents):
    learner = await make_learner(pool, content)
    async with learner_tx(pool, contents, 1001, T0) as tx:
        tx.event("too_hard")
        tx.event("offer", offer="down", to="A2")
    assert await rows(pool, "select at, kind, data from coach.event where learner_id = %s order by id", learner.id) == [
        {"at": T0, "kind": "too_hard", "data": {}},
        {"at": T0, "kind": "offer", "data": {"offer": "down", "to": "A2"}},
    ]


async def test_an_older_notebook_is_adopted_once_and_a_stale_process_sees_the_new_map(pool, content):  # Review Focus
    learner = await make_learner(pool, content)
    stale = ContentCache()
    async with learner_tx(pool, stale, 1001, T0) as tx:  # this process now holds the old content
        assert tx is not None and tx.content.map_version == content.map_version
    themes, families = fixture_themes()
    card = RuleCard("A rule.", None, ("It *is* new.", "They *are* new."), None)
    new_theme = ThemeInfo(Theme("b1-new-theme", Level.B1, 8), "new theme ru", "New theme", card)
    async with pool.connection() as conn:
        await replace_content(
            conn, [*themes, new_theme], families, fixture_exercises(themes, per_theme=12), fixture_placement(themes), T0
        )
    for cache in (ContentCache(), stale, ContentCache()):  # another process adopts first; the stale one reloads
        async with learner_tx(pool, cache, 1001, T0) as tx:
            assert tx is not None and tx.content.map_version == content.map_version + 1
            assert "b1-new-theme" in tx.nb.progress
    assert await rows(
        pool, "select name, args, map_version from coach.engine_call where learner_id = %s", learner.id
    ) == [
        {"name": "adopt_map", "args": {"from_map_version": content.map_version}, "map_version": content.map_version + 1}
    ]
    stored = await rows(pool, "select map_version from coach.notebook where learner_id = %s", learner.id)
    assert stored == [{"map_version": content.map_version + 1}]


async def test_a_notebook_on_a_newer_map_is_never_adopted_down(pool, content, contents):  # Review Focus
    learner = await make_learner(pool, content)
    async with pool.connection() as conn:
        await conn.execute(
            "update coach.notebook set map_version = map_version + 1 where learner_id = %s", (learner.id,)
        )
    query = "select body, map_version from coach.notebook where learner_id = %s"
    before = await rows(pool, query, learner.id)
    with pytest.raises(ContentError):
        async with learner_tx(pool, contents, 1001, T0):
            pass
    assert await rows(pool, query, learner.id) == before


async def test_by_id_tx_opens_the_same_transaction_by_row_id(pool, content, contents):
    learner = await make_learner(pool, content)
    async with by_id_tx(pool, contents, learner.id, T0) as tx:
        assert tx is not None and tx.learner == learner
    async with by_id_tx(pool, contents, learner.id + 1, T0) as tx:
        assert tx is None


async def test_mark_shown_never_lowers_a_value(pool, content):
    learner = await make_learner(pool, content)
    await mark_shown(pool, learner.id, day_card_day=5)
    await mark_shown(pool, learner.id, day_card_day=3, offer_day=2)
    assert await rows(pool, "select day_card_day, offer_day from coach.learner where id = %s", learner.id) == [
        {"day_card_day": 5, "offer_day": 2}
    ]
    with pytest.raises(ValueError):
        await mark_shown(pool, learner.id, reminder_day=1)


async def test_two_transactions_on_one_learner_run_one_after_the_other(pool, content, contents):  # §20
    learner = await make_learner(pool, content)
    a_inside, release_a = asyncio.Event(), asyncio.Event()
    order: list[str] = []

    async def first() -> None:
        async with learner_tx(pool, contents, 1001, T0) as tx:
            order.append("a in")
            a_inside.set()
            await release_a.wait()
            tx.update(interest_cursor=tx.learner.interest_cursor + 1)
            order.append("a out")

    async def second() -> None:
        await a_inside.wait()
        async with learner_tx(pool, contents, 1001, T0) as tx:
            order.append("b in")
            tx.update(interest_cursor=tx.learner.interest_cursor + 1)

    async def referee() -> None:
        await a_inside.wait()
        try:
            for _ in range(1000):  # each poll is a database round trip; no sleeping
                if (await rows(pool, "select count(*) as n from pg_locks where not granted"))[0]["n"]:
                    order.append("b waits")
                    return
            raise AssertionError("the second transaction never waited for the learner row")
        finally:
            release_a.set()

    await asyncio.gather(first(), second(), referee())
    assert order == ["a in", "b waits", "a out", "b in"]
    assert (await rows(pool, "select interest_cursor from coach.learner where id = %s", learner.id))[0] == {
        "interest_cursor": 2
    }


async def add_strangers(pool, n: int, *, first_uid: int) -> None:
    async with pool.connection() as conn:
        await conn.execute(
            "insert into coach.learner (tg_user_id, chat_id, created_at)"
            " select g, g, %s from generate_series(%s::bigint, %s::bigint) g",
            (T0, first_uid, first_uid + n - 1),
        )


async def test_a_sign_up_past_the_limit_creates_nobody_and_an_existing_learner_is_never_refused(pool, contents):  # §21
    await add_strangers(pool, 2, first_uid=50001)
    async with learner_tx(pool, contents, 7001, T0, create=NewLearner(chat_id=7001, language_code="ru", limit=2)) as tx:
        assert tx is None
    async with pool.connection() as conn:
        assert await count(conn) == 2
    async with learner_tx(pool, contents, 50001, T0, create=NewLearner(chat_id=1, language_code=None, limit=2)) as tx:
        assert tx is not None and tx.learner.tg_user_id == 50001  # he holds a place already
    async with learner_tx(pool, contents, 7001, T0, create=NewLearner(chat_id=7001, language_code="ru", limit=3)) as tx:
        assert tx is not None
    async with pool.connection() as conn:
        assert await count(conn) == 3


async def test_two_sign_ups_racing_for_the_last_place_fill_it_once(pool, contents):  # §21
    await add_strangers(pool, 1, first_uid=50001)
    a_inside, release_a = asyncio.Event(), asyncio.Event()
    got: dict[str, bool] = {}

    async def sign_up(name: str, uid: int, before: asyncio.Event | None) -> None:
        if before is not None:
            await before.wait()
        async with learner_tx(
            pool, contents, uid, T0, create=NewLearner(chat_id=uid, language_code="ru", limit=2)
        ) as tx:
            got[name] = tx is not None
            if before is None:
                a_inside.set()
                await release_a.wait()

    async def referee() -> None:
        await a_inside.wait()
        try:
            for _ in range(1000):  # each poll is a database round trip; no sleeping
                if (await rows(pool, "select count(*) as n from pg_locks where not granted"))[0]["n"]:
                    return
            raise AssertionError("the second sign-up never waited for the first")
        finally:
            release_a.set()

    await asyncio.gather(sign_up("a", 7001, None), sign_up("b", 7002, a_inside), referee())
    assert got == {"a": True, "b": False}
    async with pool.connection() as conn:
        assert await count(conn) == 2
