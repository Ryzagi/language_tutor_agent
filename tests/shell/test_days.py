import asyncio
from dataclasses import replace
from datetime import UTC, datetime, time, timedelta

import pytest

from coach.engine.levels import Level
from coach.engine.notebook import ExerciseRequest, LevelCounters, Outcome, Purpose, Streak
from coach.engine.schedule import next_notification
from coach.engine.session import new_notebook
from coach.flow import days
from coach.flow.days import Catchup, first_boundary, next_boundary
from coach.store import stock
from coach.store.learners import learner_tx
from tests.shell.conftest import T0, make_learner

BERLIN = "Europe/Berlin"


def utc(*args: int) -> datetime:
    return datetime(*args, tzinfo=UTC)


TONIGHT = utc(2026, 12, 7, 20, 40)  # make_learner's first boundary: 21:40 Berlin


async def in_tx(pool, contents, now, fn):
    async with learner_tx(pool, contents, 1001, now) as tx:
        assert tx is not None
        return await fn(tx)


async def advance(pool, contents, now):
    return await in_tx(pool, contents, now, lambda tx: days.advance(tx, now))


async def read(pool, contents):
    async with learner_tx(pool, contents, 1001, T0) as tx:
        assert tx is not None
        return tx.learner, tx.nb


async def begin_days(pool, learner_id: int) -> int:
    async with pool.connection() as conn:
        row = await (
            await conn.execute(
                "select count(*) as n from coach.engine_call where learner_id = %s and name = 'begin_day'",
                (learner_id,),
            )
        ).fetchone()
    return row["n"]


@pytest.mark.parametrize(
    "after, expected",
    [
        (T0, TONIGHT),  # 07:00 Berlin: tonight, 14 h 40 min away
        (utc(2026, 12, 7, 8, 41), TONIGHT),  # 09:41: tonight, under 12 h away
        (utc(2026, 12, 7, 14, 40), TONIGHT),  # 15:40: exactly 6 h counts
        (utc(2026, 12, 7, 14, 41), utc(2026, 12, 8, 20, 40)),  # 15:41: tomorrow, so day 1 lasts 6 to 30 h
        (TONIGHT, utc(2026, 12, 8, 20, 40)),  # at his time itself: the same time tomorrow
    ],
)
def test_the_first_boundary_is_at_least_6_hours_away(after, expected):
    assert first_boundary(time(21, 40), BERLIN, after) == expected


def test_a_learner_who_signs_up_at_night_is_asked_again_the_same_day():
    """She finished the setup at 02:06 in Yerevan and chose 12:30: under a 12-hour minimum her next question came
    34 hours later, the day after (2026-12-23)."""
    done = utc(2026, 12, 23, 22, 6)
    assert first_boundary(time(12, 30), "Asia/Yerevan", done) == utc(2026, 12, 24, 8, 30)  # 10 h 24 min on


@pytest.mark.parametrize(
    "local, expected",
    [
        (time(21, 40), utc(2026, 12, 8, 20, 40)),  # a steady time: the next evening
        (time(9, 40), utc(2026, 12, 8, 8, 40)),  # a new time exactly 12 h on counts
        (time(9, 39), utc(2026, 12, 9, 8, 39)),  # one under 12 h on waits a day: no day of a few night hours
        (time(4, 0), utc(2026, 12, 9, 3, 0)),  # 6 h 20 min on is enough for day 1 only
    ],
)
def test_the_next_boundary_is_at_least_12_hours_after_the_one_before(local, expected):
    assert next_boundary(local, BERLIN, TONIGHT) == expected


@pytest.mark.parametrize(
    "local, after, expected",
    [
        (time(21, 40), utc(2026, 3, 28, 20, 40), utc(2026, 3, 29, 19, 40)),  # a 23-hour day
        (time(21, 40), utc(2026, 10, 24, 19, 40), utc(2026, 10, 25, 20, 40)),  # a 25-hour day
        (time(2, 30), utc(2026, 3, 28, 12, 0), utc(2026, 3, 29, 1, 30)),  # 02:30 does not exist: 03:30 CEST
        (time(2, 30), utc(2026, 3, 29, 1, 30), utc(2026, 3, 30, 0, 30)),
        (time(2, 30), utc(2026, 10, 24, 12, 0), utc(2026, 10, 25, 0, 30)),  # the first of the two 02:30s
        (time(2, 30), utc(2026, 10, 25, 0, 30), utc(2026, 10, 26, 1, 30)),  # the repeated hour fires once
    ],
)
def test_a_boundary_across_the_clock_changes(local, after, expected):
    assert next_boundary(local, BERLIN, after) == expected
    assert first_boundary(local, BERLIN, after) == expected


@pytest.mark.parametrize(
    "local, zone", [(time(21, 40), BERLIN), (time(2, 30), BERLIN), (time(1, 30), "America/New_York")]
)
def test_a_steady_schedule_steps_like_next_notification(local, zone):
    boundary = next_notification(local, zone, utc(2026, 1, 1))
    for _ in range(730):  # two years, four clock changes
        assert next_boundary(local, zone, boundary) == next_notification(local, zone, boundary)
        boundary = next_notification(local, zone, boundary)


@pytest.mark.parametrize("missing", ["time", "notebook"])
async def test_nothing_advances_before_onboarding_sets_the_time(pool, content, contents, missing):
    if missing == "time":
        learner = await make_learner(
            pool, content, onboarding_step="questions", zone=None, local_time=None, next_boundary_at=None
        )
    else:  # a row with no notebook yet: its boundary is ignored
        learner = await make_learner(pool, content, onboarding_step="level")
        async with pool.connection() as conn:
            await conn.execute("delete from coach.notebook where learner_id = %s", (learner.id,))
    assert await advance(pool, contents, TONIGHT + timedelta(days=5)) == Catchup(days=0, was_quiet=False)
    after, nb = await read(pool, contents)
    assert after.next_boundary_at == learner.next_boundary_at
    assert (nb.day if nb is not None else None) == (1 if missing == "time" else None)
    assert await begin_days(pool, learner.id) == 0


@pytest.mark.parametrize(
    "now, crossed, day, boundary",
    [(TONIGHT - timedelta(seconds=1), 0, 1, TONIGHT), (TONIGHT, 1, 2, utc(2026, 12, 8, 20, 40))],
)
async def test_the_boundary_instant_opens_the_next_day(pool, content, contents, now, crossed, day, boundary):
    learner = await make_learner(pool, content)

    async def go(tx):
        result = await days.advance(tx, now)
        assert tx.catchup == result
        return result

    assert await in_tx(pool, contents, now, go) == Catchup(days=crossed, was_quiet=False)
    after, nb = await read(pool, contents)
    assert (nb.day, after.next_boundary_at, after.streak_note) == (day, boundary, None)
    assert await begin_days(pool, learner.id) == crossed


async def test_two_actions_at_the_boundary_open_the_day_once(pool, content, contents):
    """Review Focus, "the day boundary": the worker and his own tap both reach it."""
    learner = await make_learner(pool, content)
    results = await asyncio.gather(advance(pool, contents, TONIGHT), advance(pool, contents, TONIGHT))
    assert sorted(c.days for c in results) == [0, 1]
    assert (await read(pool, contents))[1].day == 2
    assert await begin_days(pool, learner.id) == 1


async def test_forty_silent_days_cross_forty_boundaries_and_leave_one_note(pool, content, contents):
    """Review Focus, "silence": 40 begin_day calls and one streak line for his return; going quiet is the worker's."""
    nb = replace(new_notebook(Level.B1, content.tmap), streak=Streak(current=5, longest=5, freezes=2))
    learner = await make_learner(pool, content, nb=nb)
    now = utc(2027, 1, 15, 21, 0)  # the 40th boundary, 21:40 Berlin on 15 January, has passed
    assert await advance(pool, contents, now) == Catchup(days=40, was_quiet=False)
    after, nb = await read(pool, contents)
    assert (nb.day, nb.missed_days, after.next_boundary_at) == (41, 40, utc(2027, 1, 16, 20, 40))
    # a freeze, a freeze, then broken on the third day: only the latest is noted
    assert after.streak_note == {"broken": True, "freeze_used": False, "longest": 5}
    assert (after.quiet, after.blocked_at) == (False, None)
    assert await begin_days(pool, learner.id) == 40


@pytest.mark.parametrize(
    "streak, now, note",
    [
        (Streak(current=5, longest=5, freezes=2), TONIGHT, {"broken": False, "freeze_used": True, "longest": 5}),
        (Streak(), TONIGHT + timedelta(days=2), None),  # no streak to lose: nothing to say
    ],
)
async def test_a_used_freeze_is_noted_and_an_empty_streak_is_not(pool, content, contents, streak, now, note):
    await make_learner(pool, content, nb=replace(new_notebook(Level.B1, content.tmap), streak=streak))
    await advance(pool, contents, now)
    assert (await read(pool, contents))[0].streak_note == note


async def test_a_catch_up_with_no_streak_change_keeps_the_unshown_note(pool, content, contents):
    nb = replace(new_notebook(Level.B1, content.tmap), streak=Streak(current=3, longest=4, freezes=0))
    await make_learner(pool, content, nb=nb)
    await advance(pool, contents, TONIGHT)  # day 1 missed with no freeze: broken
    await advance(pool, contents, TONIGHT + timedelta(days=1))  # 0 stays 0: no change
    assert (await read(pool, contents))[0].streak_note == {"broken": True, "freeze_used": False, "longest": 4}


async def test_an_offer_begin_day_brings_stands_and_is_logged_once(pool, content, contents):
    """§19 counts level-change offers; one that begin_day brings is shown later with the day card (Task 18)."""
    nb = replace(new_notebook(Level.B1, content.tmap), day=7, counters=LevelCounters(down=11))  # 3 a day: line 11
    learner = await make_learner(pool, content, nb=nb)
    await advance(pool, contents, TONIGHT)
    assert (await read(pool, contents))[1].move_down_offered
    query = "select data from coach.event where learner_id = %s and kind = 'offer'"
    async with pool.connection() as conn:
        rows = await (await conn.execute(query, (learner.id,))).fetchall()
    assert [row["data"] for row in rows] == [{"offer": "down", "to": "A2"}]


async def test_yesterdays_questions_stay_open_and_older_ones_expire(pool, content, contents):
    await make_learner(pool, content)
    theme = content.tmap.at(Level.B1)[0].id

    async def serve(tx):
        for serial in (1, 2):
            await stock.reserve(tx, ExerciseRequest(theme, Purpose.MAIN, serial=serial))
        await stock.mark_answered(tx, 2, 0, Outcome.RIGHT, False, 0, 1)

    async def flags(tx):
        return [(await stock.get_sent(tx, serial)).expired for serial in (1, 2)]

    await in_tx(pool, contents, T0, serve)
    await advance(pool, contents, TONIGHT)  # day 2: day 1 is yesterday, a late answer may still come
    assert await in_tx(pool, contents, TONIGHT, flags) == [False, False]
    await advance(pool, contents, TONIGHT + timedelta(days=1))  # day 3
    assert await in_tx(pool, contents, TONIGHT, flags) == [True, False]  # open and older than yesterday


@pytest.mark.parametrize("quiet, blocked, was_quiet", [(True, False, True), (False, True, True), (False, False, False)])
async def test_advance_reports_quiet_and_blocked_but_never_writes_them(
    pool, content, contents, quiet, blocked, was_quiet
):
    blocked_at = T0 if blocked else None
    await make_learner(pool, content, quiet=quiet, blocked_at=blocked_at)
    assert await advance(pool, contents, TONIGHT + timedelta(days=1)) == Catchup(days=2, was_quiet=was_quiet)
    learner, nb = await read(pool, contents)
    assert (learner.quiet, learner.blocked_at, nb.day) == (quiet, blocked_at, 3)


@pytest.mark.parametrize(
    "now, first",
    [
        (T0, TONIGHT),
        (utc(2026, 12, 7, 9, 0), TONIGHT),  # at 10:00 Berlin tonight is 11 h 40 min away: enough for day 1
        (utc(2026, 12, 7, 15, 0), utc(2026, 12, 8, 20, 40)),  # at 16:00 tonight is under 6 h away
    ],
)
async def test_reschedule_sets_the_first_boundary_during_onboarding(pool, content, contents, now, first):
    await make_learner(pool, content, onboarding_step="time", zone=None, local_time=None, next_boundary_at=None)
    await in_tx(pool, contents, now, lambda tx: days.reschedule(tx, time(21, 40), BERLIN, now))
    learner, _ = await read(pool, contents)
    assert (learner.zone, learner.local_time, learner.next_boundary_at) == (BERLIN, time(21, 40), first)


@pytest.mark.parametrize(
    "local, zone, after_tonight",
    [
        (time(8, 0), BERLIN, utc(2026, 12, 9, 7, 0)),  # 08:00 on the 8th is only 10 h 20 min after tonight
        (time(23, 0), BERLIN, utc(2026, 12, 8, 22, 0)),
        (time(21, 40), "Europe/Moscow", utc(2026, 12, 8, 18, 40)),
    ],
)
async def test_a_time_change_an_hour_before_the_boundary_keeps_tonights(
    pool, content, contents, local, zone, after_tonight
):
    """Review Focus, "the day boundary": a time change never cancels tonight's notification."""
    await make_learner(pool, content)
    change = TONIGHT - timedelta(hours=1)
    await in_tx(pool, contents, change, lambda tx: days.reschedule(tx, local, zone, change))
    learner, _ = await read(pool, contents)
    assert (learner.local_time, learner.zone, learner.next_boundary_at) == (local, zone, TONIGHT)
    await advance(pool, contents, TONIGHT)
    learner, nb = await read(pool, contents)
    assert (nb.day, learner.next_boundary_at) == (2, after_tonight)


async def test_reschedule_refuses_an_unknown_zone(pool, content, contents):
    await make_learner(pool, content)
    with pytest.raises(ValueError):
        await in_tx(pool, contents, T0, lambda tx: days.reschedule(tx, time(21, 40), "Mars/Olympus", T0))
