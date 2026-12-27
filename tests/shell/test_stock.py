import asyncio
from collections import Counter
from dataclasses import replace
from typing import Any

import pytest

from coach.content.fixture import fixture_exercises, fixture_placement, fixture_themes
from coach.content.model import Content
from coach.content.topics import topic_key
from coach.engine.levels import Level
from coach.engine.notebook import ExerciseRequest, Notebook, Outcome, Purpose, SideKind
from coach.engine.session import new_notebook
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
    no contrast, no tags, no families, no recording: ``sound``). Returns their ids, lowest first."""
    async with pool.connection() as conn:
        rows = await (
            await conn.execute("select id from coach.exercise where theme_id = %s order by id", (theme_id,))
        ).fetchall()
        ids = [row["id"] for row in rows][: len(specs)]
        await conn.execute("update coach.exercise set status = 'hidden' where theme_id = %s", (theme_id,))
        for exercise_id, spec in zip(ids, specs, strict=True):
            columns = {"interest": "general", "kind": "fill_gap", "contrast": False, "tags": [], "families": []}
            columns |= {"sound": False, **spec}
            await conn.execute(
                "update coach.exercise set status = 'live', interest = %(interest)s, kind = %(kind)s,"
                " contrast = %(contrast)s, tags = %(tags)s::text[], families = %(families)s::text[],"
                " body = case when %(sound)s then body || '{\"audio\": \"en/x.ogg\"}' else body - 'audio' end"
                " where id = %(id)s",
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


SOUND = {"sound": True}


@pytest.mark.parametrize(
    "columns, specs, fields, order",
    [
        # one with a recording comes before one without, also when only the latter is of his interest
        ({"interests": ["lol"]}, [{"interest": "lol"}, SOUND], {}, [1, 0]),
        # among those with one, and then among those without, the interest decides as it always did
        (
            {"interests": ["lol"]},
            [{}, {"interest": "lol"}, SOUND, {"interest": "lol", **SOUND}],
            {},
            [3, 2, 1, 0],
        ),
        # what the request asks for still comes first
        ({"interests": ["lol"]}, [SOUND, {"contrast": True}], {"contrast": True}, [1, 0]),
        ({"interests": ["lol"]}, [SOUND, {"tags": [TAG]}], {"prefer_tag": TAG}, [1, 0]),
        # a learner who turned the recordings off is served by his interests alone
        ({"interests": ["lol"], "sound": False}, [SOUND, {"interest": "lol"}], {}, [1, 0]),
        # his own topic's exercises are written at night and have no recordings: they do not wait for the others
        (
            {"interests": ["custom"], "custom_interest": "Dota 2"},
            [{}, SOUND, {"interest": topic_key("Dota 2")}],
            {},
            [2, 1, 0],
        ),
    ],
)
async def test_an_exercise_with_a_recording_comes_first(pool, content, contents, columns, specs, fields, order):
    """Founder, 2026-12-27: listening everywhere, so exercises not recorded yet wait until the others are used up."""
    await make_learner(pool, content, **columns)
    ids = await stage(pool, theme(content), *specs)
    assert await in_tx(pool, contents, lambda tx: drain(tx, theme(content), **fields)) == [ids[i] for i in order]


async def test_a_new_exercise_without_a_recording_comes_before_a_repeat_with_one(pool, content, contents):
    await make_learner(pool, content, interests=["lol"])
    t = theme(content)
    heard, silent = await stage(pool, t, SOUND, {})

    async def go(tx):
        first = await stock.reserve(tx, req(t, 1))
        await stock.mark_answered(tx, 1, 0, Outcome.WRONG, False, 0, 0)
        tx.nb = replace(tx.nb, day=tx.nb.day + 10)  # the one he missed may come back by now
        return [first.exercise.id] + [(await stock.reserve(tx, req(t, n))).exercise.id for n in (2, 3)]

    assert await in_tx(pool, contents, go) == [heard, silent, heard]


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
async def test_an_exercise_he_was_sent_is_not_reserved_again_that_day(pool, content, contents, then):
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


async def answer_day(tx, day: int, theme_id: str, outcomes: str) -> list[int]:
    """Reserves a main question on ``day`` for each of ``outcomes`` and answers it: r right, w wrong, d "I don't
    know", - left unanswered until it expired. The ids of the exercises, None for a question nothing fits."""
    tx.nb = replace(tx.nb, day=day)
    ids = []
    for letter in outcomes:
        serial = tx.nb.serial + 1
        tx.nb = replace(tx.nb, serial=serial)
        sent = await stock.reserve(tx, req(theme_id, serial))
        ids.append(sent and sent.exercise.id)
        if sent is not None and letter == "-":
            await stock.mark_expired(tx, serial)
        elif sent is not None:
            outcome = {"r": Outcome.RIGHT, "w": Outcome.WRONG, "d": Outcome.DONT_KNOW}[letter]
            await stock.mark_answered(tx, serial, 0, outcome, False, 0, 0)
    return ids


async def test_what_he_missed_comes_back_once_the_theme_has_nothing_new_and_then_the_rest(pool, content, contents):
    await make_learner(pool, content)
    t = theme(content)
    ids = await stage(pool, t, *[{}] * 6)

    async def go(tx):
        assert await answer_day(tx, 1, t, "rwd") == ids[:3]
        assert await answer_day(tx, 4, t, "-r") == ids[3:5]  # three days later a new one still comes first
        assert await answer_day(tx, 5, t, "rrw") == [ids[5], ids[1], ids[2]]  # then what he missed, the oldest first
        assert await answer_day(tx, 6, t, "r") == [None]  # day 4's miss is 2 days old, day 1's right answer 5
        assert await answer_day(tx, 7, t, "rr") == [ids[3], None]
        assert await answer_day(tx, 8, t, "rrr") == [ids[2], ids[0], None]  # missed again on day 5; right on day 1
        assert await answer_day(tx, 30, t, "rrrrrrr") == [ids[4], ids[1], ids[5], ids[3], ids[0], ids[2], None]

    await in_tx(pool, contents, go)


@pytest.mark.parametrize("purpose", Purpose)
async def test_only_practice_and_reviews_take_a_repeat(pool, content, contents, purpose):
    """A check, a test-out or a level-up check asks what he knows: an exercise he saw explained tells nothing of it."""
    await make_learner(pool, content)
    t = theme(content)
    ids = await stage(pool, t, {"families": [FAMILY]})

    async def go(tx):
        await answer_day(tx, 1, t, "w")
        tx.nb = replace(tx.nb, day=40)
        focus = {"family": FAMILY} if purpose is Purpose.FOCUS else {}
        return await stock.reserve(tx, req(t, 2, purpose, **focus))

    sent = await in_tx(pool, contents, go)
    if purpose in {Purpose.MAIN, Purpose.EXTRA, Purpose.ONE_MORE, Purpose.REVIEW}:
        assert (sent.exercise.id, sent.repeated, sent.serial) == (ids[0], True, 2)
    else:
        assert sent is None


async def test_a_repeat_keeps_to_the_request_and_to_what_he_may_be_sent(pool, content, contents):
    learner = await make_learner(pool, content)
    t = theme(content)
    ids = await stage(pool, t, {}, {"kind": "pick_word"}, {}, {})
    await in_tx(pool, contents, lambda tx: answer_day(tx, 1, t, "wwww"))
    async with pool.connection() as conn:
        await conn.execute(
            "insert into coach.report (learner_id, exercise_id, at) values (%s, %s, %s)", (learner.id, ids[2], T0)
        )
        await conn.execute("update coach.exercise set status = 'hidden' where id = %s", (ids[3],))

    async def go(tx):
        tx.nb = replace(tx.nb, day=9)
        extra = await stock.reserve(tx, req(t, 5, Purpose.EXTRA, avoid_kind="fill_gap"))
        none = await stock.reserve(tx, req(t, 6, Purpose.EXTRA, avoid_kind="fill_gap"))
        tx.nb = replace(tx.nb, serial=6)
        return extra.exercise.id, none, await answer_day(tx, 9, t, "rr")

    assert await in_tx(pool, contents, go) == (ids[1], None, [ids[0], None])  # not the reported, not the hidden one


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


DOTA, CHESS = "Dota 2", "Chess"  # two own topics: Dota 2's exercises are staged, Chess has none
DOTA_KEY, CHESS_KEY = topic_key(DOTA), topic_key(CHESS)


@pytest.mark.parametrize(
    "interests, custom, specs, order",
    [
        # on his own topic's turn: his topic's exercises, then general, then any built-in interest
        (["custom"], DOTA, [{"interest": "lol"}, {"interest": "general"}, {"interest": DOTA_KEY}], [2, 1, 0]),
        # the soft preferences still come first, then the rung (a contrast request here)
        (["custom"], DOTA, [{"interest": DOTA_KEY}, {"contrast": True}], [1, 0]),
        # the same topic typed another way is the same topic, so its learner is served its exercises
        (["custom"], " dota  2 ", [{"interest": "general"}, {"interest": DOTA_KEY}], [1, 0]),
        # another learner's topic is never served, even when nothing else is left
        (["custom"], CHESS, [{"interest": DOTA_KEY}, {"interest": "general"}], [1]),
        (["custom"], CHESS, [{"interest": DOTA_KEY}], []),
        # a learner without a topic, or whose topic is not among his interests, never gets one
        (["general"], None, [{"interest": DOTA_KEY}, {"interest": "lol"}], [1]),
        (["lol"], DOTA, [{"interest": DOTA_KEY}], []),
        # a topic with no key (nothing left of it once normalised) is served as general
        (["custom"], "!!!", [{"interest": "lol"}, {"interest": "general"}, {"interest": DOTA_KEY}], [1, 0]),
    ],
)
async def test_an_own_topic_s_exercises_go_only_to_its_learners_on_its_turn(
    pool, content, contents, interests, custom, specs, order
):
    await make_learner(pool, content, interests=interests, custom_interest=custom)
    ids = await stage(pool, theme(content), *specs)
    fields = {"contrast": True} if any(spec.get("contrast") for spec in specs) else {}
    assert await in_tx(pool, contents, lambda tx: drain(tx, theme(content), **fields)) == [ids[i] for i in order]


async def test_on_a_built_in_turn_his_topic_s_exercises_wait_for_its_own_turn(pool, content, contents):
    await make_learner(pool, content, interests=["lol", "custom"], custom_interest=DOTA)
    t = theme(content)
    [topic] = await stage(pool, t, {"interest": DOTA_KEY})

    async def go(tx):
        served = [await stock.reserve(tx, req(t, 1)), await stock.reserve(tx, req(t, 2, Purpose.REVIEW))]
        cursor = tx.learner.interest_cursor  # nothing served, so the turn stays the lol turn
        tx.update(interest_cursor=1)  # his own topic's turn
        served.append(await stock.reserve(tx, req(t, 3, Purpose.REVIEW)))
        return [sent and sent.exercise.id for sent in served], cursor

    assert await in_tx(pool, contents, go) == ([None, None, topic], 0)


async def test_after_he_changes_his_topic_the_old_topic_s_exercises_stop(pool, content, contents):
    learner = await make_learner(pool, content, interests=["custom"], custom_interest=DOTA)
    t = theme(content)
    ids = await stage(pool, t, {"interest": DOTA_KEY}, {"interest": DOTA_KEY}, {"interest": CHESS_KEY})
    first = await in_tx(pool, contents, lambda tx: stock.reserve(tx, req(t, 1)))
    async with pool.connection() as conn:
        await conn.execute("update coach.learner set custom_interest = %s where id = %s", (CHESS, learner.id))

    async def rest(tx):
        return [sent and sent.exercise.id for sent in [await stock.reserve(tx, req(t, n)) for n in (2, 3)]]

    assert first.exercise.id == ids[0]
    assert await in_tx(pool, contents, rest) == [ids[2], None]  # the second Dota 2 exercise is no longer his


SWEEP = [  # the stock of one theme: every built-in rung, an unknown interest, Dota 2's exercises, the preferences
    {"interest": "general"},
    {"interest": DOTA_KEY},
    {"interest": "lol", "contrast": True},
    {"interest": "tech", "tags": [TAG]},
    {"interest": "medicine", "kind": "pick_word"},
    {"interest": DOTA_KEY, "contrast": True, "tags": [TAG]},
    {"interest": "knitting"},
    {"interest": "general", "contrast": True, "families": [FAMILY]},
    {"interest": "chatting", "kind": "pick_word", "families": [FAMILY]},
    {"interest": "lol"},
    {"interest": DOTA_KEY, "kind": "pick_word"},
    {"interest": "interviews", "tags": [TAG], "families": [FAMILY]},
]
DOTA_IN_SWEEP = (1, 5, 10)


def sweep_requests(theme_id: str) -> list[ExerciseRequest]:
    shapes: list[dict[str, Any]] = [
        {"purpose": Purpose.MAIN},
        {"purpose": Purpose.EXTRA, "avoid_kind": "fill_gap"},
        {"purpose": Purpose.REVIEW, "contrast": True},
        {"purpose": Purpose.ONE_MORE, "prefer_tag": TAG},
        {"purpose": Purpose.SPOT_CHECK},
        {"purpose": Purpose.MAIN, "contrast": True, "prefer_tag": TAG},
        {"purpose": Purpose.FOCUS, "family": FAMILY, "side_kind": SideKind.FOCUS},
    ]
    return [
        ExerciseRequest("" if shape["purpose"] is Purpose.FOCUS else theme_id, serial=n, **shape)
        for n, shape in enumerate(shapes * 3, 1)
    ]


async def staged_sweep(pool, content: Content) -> list[int]:
    """The sweep's stock on the B1 theme, and an A2 theme whose live exercises all carry FAMILY, for the focus
    requests."""
    ids = await stage(pool, theme(content), *SWEEP)
    async with pool.connection() as conn:
        await conn.execute(
            "update coach.exercise set families = %s::text[] where theme_id = %s and status = 'live'",
            ([FAMILY], content.tmap.at(Level.A2)[0].id),
        )
    return ids


@pytest.mark.parametrize(
    "interests, custom, cursor",
    [
        ([], None, 0),
        (["general"], None, 0),
        (["lol", "tech"], None, 1),
        (["marvel_rivals", "medicine", "chatting"], None, 2),
        (["lol", "overwatch", "marvel_rivals", "interviews"], None, 0),
        (["general", "custom"], None, 0),  # "custom" among his interests but no text: general, as before
        (["tech", "custom"], CHESS, 0),  # a topic with nothing written for it: as before
        (["custom"], CHESS, 3),
        (["lol", "knitting"], None, 1),  # an interest the coach does not know: general, as before
    ],
)
async def test_a_topic_s_exercises_change_nothing_for_a_learner_who_does_not_have_it(
    pool, content, contents, interests, custom, cursor
):
    """Request after request, a learner without a topic or whose topic has no exercise is served the same from a stock
    that holds Dota 2's exercises as from one that does not."""
    who = {"interests": interests, "custom_interest": custom, "interest_cursor": cursor}
    await make_learner(pool, content, **who)
    await make_learner(pool, content, tg_user_id=1002, **who)
    ids = await staged_sweep(pool, content)
    dota = [ids[i] for i in DOTA_IN_SWEEP]

    async def go(tx):
        sent = [await stock.reserve(tx, request) for request in sweep_requests(theme(content))]
        return [one and one.exercise.id for one in sent]

    served = await in_tx(pool, contents, go)
    async with pool.connection() as conn:
        await conn.execute("update coach.exercise set status = 'hidden' where id = any(%s)", (dota,))
    assert served == await in_tx(pool, contents, go, user=1002)
    assert set(served).isdisjoint(dota)
    assert len(set(served) & set(ids)) >= 6 and None in served  # the stock, then nothing fits


async def test_his_own_topic_s_exercises_are_served_on_its_turns_alone(pool, content, contents):
    await make_learner(pool, content, interests=["lol", "custom"], custom_interest=DOTA)
    ids = await staged_sweep(pool, content)

    async def go(tx):
        served = []
        for request in sweep_requests(theme(content)):
            own_turn = tx.learner.interests[tx.learner.interest_cursor % 2] == "custom"
            sent = await stock.reserve(tx, request)
            served.append((own_turn, sent and sent.exercise.id))
        return served

    served = await in_tx(pool, contents, go)
    dota = {ids[i] for i in DOTA_IN_SWEEP}
    assert dota <= {now for own_turn, now in served if own_turn}
    assert dota.isdisjoint(now for own_turn, now in served if not own_turn)


def second_day(content: Content) -> Notebook:
    """A B1 notebook on day 2: on day 1 his interests come first instead of being spread."""
    return replace(new_notebook(Level.B1, content.tmap), day=2)


async def test_a_few_exercises_of_his_interest_are_spread_over_the_theme(pool, content, contents):
    await make_learner(pool, content, interests=["lol"], nb=second_day(content))
    t = theme(content)
    await stage(pool, t, *[{"interest": "lol"}] * 2, {"interest": "tech"}, *[{}] * 9)
    served = await in_tx(pool, contents, lambda tx: serve_interests(tx, t, 12))
    assert [n for n, interest in enumerate(served, 1) if interest == "lol"] == [1, 9]
    assert served[-1] == "tech"  # an interest he did not pick only once the rest are gone


@pytest.mark.parametrize("began", [1, 40], ids=["new to the bot", "a language added later"])
async def test_on_his_first_day_his_interests_come_first(pool, content, contents, began):
    """What a newcomer sees first is what he picked; from the next day the rest are spread as in any theme."""
    nb = new_notebook(Level.B1, content.tmap, day=began)
    await make_learner(pool, content, interests=["lol", "tech"], nb=nb)
    t = theme(content)
    await stage(pool, t, *[{}] * 8, *[{"interest": "lol"}] * 2, *[{"interest": "tech"}] * 2)

    async def go(tx, day, serials):
        tx.nb = replace(tx.nb, day=day)
        return [(await stock.reserve(tx, req(t, serial))).exercise.interest for serial in serials]

    assert await in_tx(pool, contents, lambda tx: go(tx, began, range(1, 4))) == ["lol", "tech", "lol"]
    later = await in_tx(pool, contents, lambda tx: go(tx, began + 1, range(4, 13)))
    assert later.count("tech") == 1 and later[0] == "general"


async def test_with_enough_of_his_interests_most_exercises_are_one(pool, content, contents):
    await make_learner(pool, content, interests=["lol", "overwatch"], nb=second_day(content))
    t = theme(content)
    await stage(pool, t, *[{}] * 4, *[{"interest": "lol"}] * 5, *[{"interest": "overwatch"}] * 3)
    served = await in_tx(pool, contents, lambda tx: serve_interests(tx, t, 12))
    assert Counter(served[:10]) == {"lol": 3, "overwatch": 3, "general": 4}
    # 8 exercises over the 15 answers that pass a theme: every other one, or two in a row
    assert "general general" not in " ".join(served)


async def serve_interests(tx, theme_id, count):
    served = []
    for serial in range(1, count + 1):
        sent = await stock.reserve(tx, req(theme_id, serial))
        served.append(sent.exercise.interest)
    return served
