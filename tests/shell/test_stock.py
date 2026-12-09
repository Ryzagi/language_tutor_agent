import asyncio
from dataclasses import replace
from typing import Any

import psycopg
import pytest

from coach.content.fixture import fixture_exercises, fixture_placement, fixture_themes
from coach.content.model import Content
from coach.engine.levels import Level
from coach.engine.notebook import ExerciseRequest, Outcome, Purpose, SideKind
from coach.store import stock
from coach.store.content import get_exercise, replace_content
from coach.store.learners import learner_tx
from tests.shell.conftest import T0, make_learner

TAG, FAMILY = "test-tag", "test-family"  # names no fixture exercise carries


def theme(content: Content) -> str:
    return content.tmap.at(Level.B1)[0].id


def req(theme_id: str, serial: int, purpose: Purpose = Purpose.MAIN, **fields: Any) -> ExerciseRequest:
    return ExerciseRequest(theme_id, purpose, serial=serial, **fields)


async def in_tx(pool, contents, fn, *, user: int = 1001):
    async with learner_tx(pool, contents, user, T0) as tx:
        assert tx is not None
        return await fn(tx)


async def stage(pool, theme_id: str, *specs: dict[str, Any]) -> list[int]:
    """Leaves live only the theme's first len(specs) exercises, with the given columns (default: general, fill_gap,
    no contrast, no tags, no families). Returns their ids, lowest first."""
    async with pool.connection() as conn:
        rows = await (
            await conn.execute("select id from coach.exercise where theme_id = %s order by id", (theme_id,))
        ).fetchall()
        ids = [row["id"] for row in rows][: len(specs)]
        await conn.execute("update coach.exercise set status = 'hidden' where theme_id = %s", (theme_id,))
        for exercise_id, spec in zip(ids, specs, strict=True):
            columns = {"interest": "general", "kind": "fill_gap", "contrast": False, "tags": [], "families": [], **spec}
            await conn.execute(
                "update coach.exercise set status = 'live', interest = %(interest)s, kind = %(kind)s,"
                " contrast = %(contrast)s, tags = %(tags)s::text[], families = %(families)s::text[] where id = %(id)s",
                {**columns, "id": exercise_id},
            )
    return ids


async def drain(tx, theme_id: str, **fields: Any) -> list[int]:
    """Reserves main requests, serial 1 up, until nothing fits; the exercise ids in the order served."""
    served: list[int] = []
    while (sent := await stock.reserve(tx, req(theme_id, len(served) + 1, **fields))) is not None:
        served.append(sent.exercise.id)
    return served


async def test_reserve_writes_one_sent_row(pool, content, contents):
    learner = await make_learner(pool, content)
    await make_learner(pool, content, tg_user_id=1002)
    request = req(theme(content), 4, show_rule_card=True)
    sent = await in_tx(pool, contents, lambda tx: stock.reserve(tx, request))
    assert (sent.serial, sent.exercise.theme_id, sent.purpose, sent.learner_day) == (4, theme(content), Purpose.MAIN, 1)
    assert type(sent.purpose) is Purpose and (sent.request, sent.request.serial) == (request, 4)
    assert (sent.sent_at, sent.message_id, sent.answered_at, sent.option_index) == (T0, None, None, None)
    assert (sent.outcome, sent.counter_before, sent.counter_after, sent.expired) == (None, None, None, False)
    assert await in_tx(pool, contents, lambda tx: stock.get_sent(tx, 4)) == sent
    assert await in_tx(pool, contents, lambda tx: stock.get_sent(tx, 5)) is None
    assert await in_tx(pool, contents, lambda tx: stock.get_sent(tx, 4), user=1002) is None  # his rows only
    await stock.set_message_id(pool, learner.id, 4, 555)
    assert (await in_tx(pool, contents, lambda tx: stock.get_sent(tx, 4))).message_id == 555


@pytest.mark.parametrize(
    "interests, specs, fields, order",
    [
        # his interest, then general, then any built-in interest; never a custom one
        (
            ["lol"],
            [{"interest": "medicine"}, {"interest": "general"}, {"interest": "lol"}, {"interest": "knitting"}],
            {},
            [2, 1, 0],
        ),
        # a built-in interest with nothing written for it yet (2026-12-09: Marvel Rivals, chatting) gets general first
        (["marvel_rivals"], [{"interest": "lol"}, {"interest": "general"}], {}, [1, 0]),
        (["chatting"], [{"interest": "medicine"}, {"interest": "general"}], {}, [1, 0]),
        # prefer_tag gives way first, contrast second
        (
            ["general"],
            [{"tags": [TAG]}, {"contrast": True}, {"contrast": True, "tags": [TAG]}],
            {"contrast": True, "prefer_tag": TAG},
            [2, 1, 0],
        ),
        # a request without contrast prefers an exercise without it
        (["general"], [{"contrast": True}, {}], {}, [1, 0]),
        # both preferences outrank the interest rung (§15: the interest is a soft tag)
        (
            ["lol"],
            [{"contrast": True, "tags": [TAG]}, {"interest": "lol"}],
            {"contrast": True, "prefer_tag": TAG},
            [0, 1],
        ),
        # avoid_kind is never relaxed: only the avoided kind left means nothing fits
        (["lol"], [{"interest": "lol"}, {}], {"avoid_kind": "fill_gap"}, []),
        (
            ["lol"],
            [{"interest": "lol"}, {"kind": "pick_word", "interest": "medicine"}],
            {"avoid_kind": "fill_gap"},
            [1],
        ),
    ],
)
async def test_the_ladder_and_the_soft_preferences(pool, content, contents, interests, specs, fields, order):
    """Review Focus, "the stock runs out": the order, and None once nothing fits."""
    await make_learner(pool, content, interests=interests)
    ids = await stage(pool, theme(content), *specs)
    assert await in_tx(pool, contents, lambda tx: drain(tx, theme(content), **fields)) == [ids[i] for i in order]


async def test_interests_take_turns_on_main_extra_and_one_more_only(pool, content, contents):
    await make_learner(pool, content, interests=["lol", "tech"])
    t = theme(content)
    ids = await stage(pool, t, {"interest": "tech"}, {"interest": "lol"}, {"interest": "tech"}, {"interest": "lol"})
    purposes = [Purpose.MAIN, Purpose.EXTRA, Purpose.REVIEW, Purpose.ONE_MORE, Purpose.MAIN]

    async def go(tx):
        served = []
        for serial, purpose in enumerate(purposes, 1):
            sent = await stock.reserve(tx, req(t, serial, purpose))
            served.append(sent and sent.exercise.id)
        return served, tx.learner.interest_cursor

    # lol, tech, lol again (a review does not take a turn), then lol has nothing left: any interest; then nothing
    assert await in_tx(pool, contents, go) == ([ids[1], ids[0], ids[3], ids[2], None], 3)


@pytest.mark.parametrize("then", ["answered", "expired", "left open"])
async def test_an_exercise_he_was_sent_is_never_reserved_again(pool, content, contents, then):
    """A sent row means seen."""
    await make_learner(pool, content)
    t = theme(content)
    ids = await stage(pool, t, {}, {})

    async def go(tx):
        first = await stock.reserve(tx, req(t, 1))
        if then == "answered":
            assert await stock.mark_answered(tx, 1, 0, Outcome.RIGHT, False, 0, 1)
        elif then == "expired":
            await stock.mark_expired(tx, 1)
        second = await stock.reserve(tx, req(t, 2))
        return first.exercise.id, second.exercise.id, await stock.reserve(tx, req(t, 3))

    assert await in_tx(pool, contents, go) == (ids[0], ids[1], None)


async def test_his_reports_and_hidden_exercises_are_left_out(pool, content, contents):
    learner = await make_learner(pool, content)
    other = await make_learner(pool, content, tg_user_id=1002)
    t = theme(content)
    ids = await stage(pool, t, {}, {}, {})
    async with pool.connection() as conn:
        await conn.execute(
            "insert into coach.report (learner_id, exercise_id, at) values (%s, %s, %s), (%s, %s, %s)",
            (learner.id, ids[0], T0, other.id, ids[2], T0),
        )
        await conn.execute("update coach.exercise set status = 'hidden' where id = %s", (ids[1],))
    # his own report leaves ids[0] out; another learner's report alone hides nothing from him
    assert await in_tx(pool, contents, lambda tx: drain(tx, t)) == [ids[2]]


async def test_a_focus_request_takes_a_theme_at_or_below_his_level(pool, content, contents):
    await make_learner(pool, content)  # B1
    low, high = content.tmap.at(Level.A2)[0].id, content.tmap.at(Level.B2)[0].id
    focus = ExerciseRequest("", Purpose.FOCUS, family=FAMILY, side_kind=SideKind.FOCUS, serial=1)
    await stage(pool, high, {"families": [FAMILY]})
    assert await in_tx(pool, contents, lambda tx: stock.reserve(tx, focus)) is None  # B2 is above him
    ids = await stage(pool, low, {}, {"families": [FAMILY]})
    sent = await in_tx(pool, contents, lambda tx: stock.reserve(tx, focus))
    assert (sent.exercise.id, sent.exercise.theme_id) == (ids[1], low)


async def test_an_answer_is_recorded_once(pool, content, contents):
    await make_learner(pool, content)
    await in_tx(pool, contents, lambda tx: stock.reserve(tx, req(theme(content), 1)))
    first = await in_tx(pool, contents, lambda tx: stock.mark_answered(tx, 1, 2, Outcome.WRONG, False, 3, 2))
    again = await in_tx(pool, contents, lambda tx: stock.mark_answered(tx, 1, 0, Outcome.RIGHT, False, 2, 3))
    sent = await in_tx(pool, contents, lambda tx: stock.get_sent(tx, 1))
    assert (first, again) == (True, False)
    assert (sent.answered_at, sent.option_index, sent.outcome, sent.counter_before, sent.counter_after) == (
        T0,
        2,
        Outcome.WRONG,
        3,
        2,
    )


async def test_two_taps_at_once_count_once(pool, content, contents):
    """Review Focus, "a doubled, redelivered or concurrent tap": mark_answered is true exactly once."""
    await make_learner(pool, content)
    await in_tx(pool, contents, lambda tx: stock.reserve(tx, req(theme(content), 1)))

    def tap():
        return in_tx(pool, contents, lambda tx: stock.mark_answered(tx, 1, 0, Outcome.RIGHT, False, 4, 5))

    assert sorted(await asyncio.gather(tap(), tap())) == [False, True]


async def test_an_expired_question_cannot_be_answered(pool, content, contents):
    await make_learner(pool, content)

    async def go(tx):
        await stock.reserve(tx, req(theme(content), 1))
        await stock.mark_expired(tx, 1)
        return await stock.mark_answered(tx, 1, None, Outcome.DONT_KNOW, True, None, None)

    assert await in_tx(pool, contents, go) is False


async def test_expiry_touches_only_unanswered_rows(pool, content, contents):
    await make_learner(pool, content)
    t = theme(content)

    async def go(tx):
        for serial in (1, 2):
            await stock.reserve(tx, req(t, serial))  # learner-day 1
        await stock.mark_answered(tx, 2, 0, Outcome.RIGHT, False, 0, 1)
        tx.nb = replace(tx.nb, day=2)
        for serial in (3, 4):
            await stock.reserve(tx, req(t, serial))  # learner-day 2
        await stock.expire_before(tx, 2)  # day 1's open row only
        await stock.mark_expired(tx, 2)  # answered: stays as it is
        await stock.mark_expired(tx, 4)
        return [(await stock.get_sent(tx, serial)).expired for serial in (1, 2, 3, 4)]

    assert await in_tx(pool, contents, go) == [True, False, False, True]


async def test_the_database_refuses_a_second_row_for_one_exercise(pool, content, contents):
    learner = await make_learner(pool, content)
    sent = await in_tx(pool, contents, lambda tx: stock.reserve(tx, req(theme(content), 1)))
    with pytest.raises(psycopg.errors.UniqueViolation):  # §20: "never shown twice" holds in the database itself
        async with pool.connection() as conn:
            await conn.execute(
                "insert into coach.sent (learner_id, serial, exercise_id, learner_day, purpose, request, sent_at)"
                " values (%s, 2, %s, 1, 'main', '{}', %s)",
                (learner.id, sent.exercise.id, T0),
            )


async def test_replace_content_never_changes_a_sent_exercise_in_place(pool, content, contents):
    """What he was shown stays as he saw it, so a late tap is graded against it."""
    await make_learner(pool, content)
    t = theme(content)
    sent = await in_tx(pool, contents, lambda tx: stock.reserve(tx, req(t, 1)))
    themes, families = fixture_themes()
    exercises = fixture_exercises(themes, per_theme=12)
    unsent = next(e for e in exercises if e.theme_id == t and e.key != sent.exercise.key)
    edited = [
        replace(e, sentence=e.sentence + " (edited)") if e.key in (sent.exercise.key, unsent.key) else e
        for e in exercises
    ]
    async with pool.connection() as conn:
        new = await replace_content(conn, themes, families, edited, fixture_placement(themes), T0)
        keys = [sent.exercise.key, f"{sent.exercise.key}~{new.version}", unsent.key, f"{unsent.key}~{new.version}"]
        rows = await (
            await conn.execute("select id, key, status from coach.exercise where key = any(%s)", (keys,))
        ).fetchall()
        stored = {row["key"]: (row["id"], row["status"]) for row in rows}
        unsent_now = await get_exercise(conn, stored[unsent.key][0])
    assert stored[keys[0]] == (sent.exercise.id, "hidden")
    assert stored[keys[1]][1] == "live"  # the new version, under a new key
    assert stored[keys[2]][1] == "live" and keys[3] not in stored  # never sent: changed in place
    assert unsent_now.sentence.endswith("(edited)")
    assert (await in_tx(pool, contents, lambda tx: stock.get_sent(tx, 1))).exercise == sent.exercise
    async with pool.connection() as conn:  # the same input again adds no further version
        await replace_content(conn, themes, families, edited, fixture_placement(themes), T0)
        versions = await (
            await conn.execute("select key from coach.exercise where key like %s", (sent.exercise.key + "~%",))
        ).fetchall()
    assert [row["key"] for row in versions] == [keys[1]]
