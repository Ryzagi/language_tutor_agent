import asyncio
from dataclasses import replace
from datetime import UTC, datetime, time, timedelta

import pytest

import coach.worker.main as worker_main
import coach.worker.tick as tick_module
from coach.content.topics import normalise_topic, quoted_text, topic_key
from coach.engine.levels import Level
from coach.engine.notebook import Streak
from coach.engine.session import new_notebook, next_request, set_paused
from coach.flow import daily, days
from coach.flow.out import BLUE, Button, Screen, Send, sends_from_json
from coach.pipeline import night
from coach.render import texts_ru
from coach.render.callbacks import Ans, Menu, Misc
from coach.render.exercise import rule_card_screen
from coach.settings import Settings
from coach.store.learners import learner_tx
from coach.worker.main import run
from coach.worker.tick import TickStats, tick
from tests.shell.conftest import T0, make_learner

SEC, MIN, HOUR, DAY = timedelta(seconds=1), timedelta(minutes=1), timedelta(hours=1), timedelta(days=1)
B1 = datetime(2026, 12, 7, 20, 40, tzinfo=UTC)  # make_learner's first boundary: 21:40 in Berlin
NOTHING = TickStats(advanced=0, questions=0, notices=0, reminders=0, followups=0, quieted=0)


def utc(*args):
    return datetime(*args, tzinfo=UTC)


async def queued(pool, learner_id):
    """His outbox rows in id order, each with its payload decoded as "sends"."""
    async with pool.connection() as conn:
        got = await (
            await conn.execute("select * from coach.outbox where learner_id = %s order by id", (learner_id,))
        ).fetchall()
    return [{**r, "sends": sends_from_json(r["payload"])} for r in got]


async def learner_row(pool, learner_id):
    async with pool.connection() as conn:
        return await (await conn.execute("select * from coach.learner where id = %s", (learner_id,))).fetchone()


def one_answered(content):
    """A day-1 notebook with one of its 3 planned questions answered: 2 left."""
    nb = new_notebook(Level.B1, content.tmap)
    return replace(nb, today=replace(nb.today, served_main=1, answered=1))


async def test_the_boundary_brings_the_days_first_question_under_its_rule_card(pool, content, contents):
    lr = await make_learner(pool, content, notified_day=1)
    assert await tick(pool, contents, B1) == replace(NOTHING, advanced=1, questions=1)
    (row,) = await queued(pool, lr.id)
    card, question = row["sends"]
    async with pool.connection() as conn:
        theme = await (
            await conn.execute(
                "select e.theme_id from coach.sent s join coach.exercise e on e.id = s.exercise_id"
                " where s.learner_id = %s and s.serial = %s",
                (lr.id, row["serial"]),
            )
        ).fetchone()
    assert (card.screen, card.sent_serial) == (rule_card_screen(content.themes[theme["theme_id"]]), None)
    assert question.sent_serial == row["serial"]
    assert (row["kind"], row["learner_day"], row["due_at"], row["expires_at"]) == ("question", 2, B1, B1 + DAY)
    after = await learner_row(pool, lr.id)
    assert (after["day"], after["notified_day"], after["notified_at"]) == (2, 2, B1)


REJECTED_TOPIC = "Казино & покер"


async def store_topic(pool, text, verdict):
    """The own topic ``text`` as the night stores it once screened with ``verdict`` (None: not screened yet)."""
    async with pool.connection() as conn:
        await conn.execute(
            "insert into coach.topic (key, norm, text, verdict, created_at) values (%s, %s, %s, %s, %s)",
            (topic_key(text), normalise_topic(text), quoted_text(text), verdict, T0),
        )


async def notices_told(pool, learner_id):
    async with pool.connection() as conn:
        rows = await (
            await conn.execute(
                "select topic_key, at from coach.topic_notice where learner_id = %s order by topic_key", (learner_id,)
            )
        ).fetchall()
    return [(row["topic_key"], row["at"]) for row in rows]


async def test_a_rejected_topic_is_told_once_after_the_days_question(pool, content, contents):
    lr = await make_learner(
        pool, content, notified_day=1, interests=["general", "custom"], custom_interest=" казино  &  ПОКЕР "
    )
    await store_topic(pool, REJECTED_TOPIC, "rejected")  # the same topic: his own spelling differs
    assert await tick(pool, contents, B1) == replace(NOTHING, advanced=1, questions=1, notices=1)
    assert await tick(pool, contents, B1 + DAY) == replace(NOTHING, advanced=1, questions=1)  # the next day: none
    question, notice, again = await queued(pool, lr.id)
    assert (question["kind"], notice["kind"], again["kind"]) == ("question", "notice", "question")
    # in his own spelling, as a prompt would quote it and HTML-escaped; not that of whoever typed the topic first
    assert list(notice["sends"]) == [Send(Screen(texts_ru.TOPIC_REJECTED.format(topic="казино &amp; ПОКЕР")))]
    assert (notice["learner_day"], notice["due_at"], notice["expires_at"]) == (2, B1, B1 + DAY)
    assert await notices_told(pool, lr.id) == [(topic_key(REJECTED_TOPIC), B1)]


async def test_a_failure_of_the_rejection_notice_never_takes_his_question_with_it(
    pool, content, contents, monkeypatch, caplog
):
    lr = await make_learner(pool, content, notified_day=1, interests=["custom"], custom_interest=REJECTED_TOPIC)
    await store_topic(pool, REJECTED_TOPIC, "rejected")

    async def broken(tx):
        await tx.conn.execute("select 1 / 0")  # fails inside the learner's transaction

    monkeypatch.setattr(tick_module, "untold_rejection", broken)
    assert await tick(pool, contents, B1) == replace(NOTHING, advanced=1, questions=1)
    assert [row["kind"] for row in await queued(pool, lr.id)] == ["question"]  # committed, without the notice
    assert "could not be read, DivisionByZero" in caplog.text


@pytest.mark.parametrize("verdict", ["ok", None, "no row"])
async def test_a_topic_that_is_not_rejected_brings_no_notice(pool, content, contents, verdict):
    lr = await make_learner(pool, content, notified_day=1, interests=["custom"], custom_interest=REJECTED_TOPIC)
    if verdict != "no row":
        await store_topic(pool, REJECTED_TOPIC, verdict)
    assert await tick(pool, contents, B1) == replace(NOTHING, advanced=1, questions=1)
    assert [row["kind"] for row in await queued(pool, lr.id)] == ["question"]
    assert await notices_told(pool, lr.id) == []


async def test_a_rejected_topic_he_no_longer_has_among_his_interests_brings_no_notice(pool, content, contents):
    lr = await make_learner(pool, content, notified_day=1, interests=["general"], custom_interest=REJECTED_TOPIC)
    await store_topic(pool, REJECTED_TOPIC, "rejected")
    assert await tick(pool, contents, B1) == replace(NOTHING, advanced=1, questions=1)
    assert await notices_told(pool, lr.id) == []


async def test_his_own_tap_after_the_boundary_gets_there_first(pool, content, contents):
    lr = await make_learner(pool, content, notified_day=1)
    at = B1 + 5 * SEC
    async with learner_tx(pool, contents, lr.tg_user_id, at) as tx:  # what the "Next" handler does
        outs = await daily.enter(tx, at) + await daily.serve_next(tx, at)
    assert len([o for o in outs if isinstance(o, Send) and o.sent_serial is not None]) == 1
    assert await tick(pool, contents, B1 + 20 * SEC) == NOTHING
    assert await queued(pool, lr.id) == []


async def test_two_ticks_at_once_send_one_question(pool, content, contents):
    lr = await make_learner(pool, content, notified_day=1)
    a, b = await asyncio.gather(tick(pool, contents, B1), tick(pool, contents, B1))
    assert (a.advanced + b.advanced, a.questions + b.questions) == (1, 1)
    assert [r["kind"] for r in await queued(pool, lr.id)] == ["question"]
    assert (await learner_row(pool, lr.id))["day"] == 2  # one begin_day, not two


async def test_a_time_change_an_hour_before_the_boundary_keeps_tonights_question(pool, content, contents):
    lr = await make_learner(pool, content, notified_day=1)
    async with learner_tx(pool, contents, lr.tg_user_id, B1 - HOUR) as tx:
        await days.reschedule(tx, time(8, 0), "Europe/Berlin", B1 - HOUR)
    assert (await tick(pool, contents, B1)).questions == 1
    after = await learner_row(pool, lr.id)
    # the next boundary is the first 08:00 at least 12 hours after tonight's: 9 December 08:00 Berlin
    assert (after["local_time"], after["next_boundary_at"]) == (time(8, 0), utc(2026, 12, 9, 7, 0))


async def test_silence_brings_one_notice_at_three_missed_days_and_quiet_from_seven(pool, content, contents):
    lr = await make_learner(pool, content, notified_day=1)
    stats = []
    for n in range(8):  # the boundaries of 7 to 14 December; every tick runs twice
        stats.append(await tick(pool, contents, B1 + n * DAY))
        await tick(pool, contents, B1 + n * DAY + 20 * SEC)
    assert [(s.questions, s.notices, s.quieted) for s in stats] == [
        (1, 0, 0),
        (1, 0, 0),
        (1, 1, 0),
        (1, 0, 0),
        (1, 0, 0),
        (1, 0, 0),
        (0, 0, 1),
        (0, 0, 0),
    ]
    rows = await queued(pool, lr.id)
    assert [r["kind"] for r in rows] == ["question"] * 3 + ["notice"] + ["question"] * 3
    buttons = tuple(
        (Button(text, Misc(k="missed", v=v).pack()),)
        for text, v in (
            (texts_ru.MISSED_PAUSE, "pause"),
            (texts_ru.MISSED_TIME, "time"),
            (texts_ru.MISSED_FEWER, "fewer"),
        )
    )
    assert rows[3]["sends"] == (Send(Screen(texts_ru.MISSED_NOTICE, rows=buttons)),)
    after = await learner_row(pool, lr.id)
    assert (after["quiet"], after["day"], after["missed_notice_day"], after["next_boundary_at"]) == (
        True,
        8,
        4,
        B1 + 7 * DAY,
    )  # quiet: no longer advanced until he comes back


async def test_one_who_acts_before_the_tick_on_the_day_he_would_go_quiet_is_asked(pool, content, contents):
    """His own action opened that day, so he is there: the silence is over, whatever his missed days say."""
    lr = await make_learner(pool, content, notified_day=1)
    for n in range(6):
        await tick(pool, contents, B1 + n * DAY)
    at = B1 + 6 * DAY + 5 * SEC
    async with learner_tx(pool, contents, lr.tg_user_id, at) as tx:  # what /plan does
        assert await daily.enter(tx, at) == [] and tx.nb.missed_days == 7
    assert await tick(pool, contents, B1 + 6 * DAY + 20 * SEC) == replace(NOTHING, questions=1)
    assert not (await learner_row(pool, lr.id))["quiet"]
    assert await tick(pool, contents, B1 + 7 * DAY) == replace(NOTHING, advanced=1, quieted=1)  # silent again


async def test_the_notice_still_comes_when_the_worker_slept_through_the_third_boundary(pool, content, contents):
    lr = await make_learner(pool, content, notified_day=1)
    await tick(pool, contents, B1 + 4 * DAY + MIN)  # five boundaries at once: 5 missed days
    await tick(pool, contents, B1 + 5 * DAY)  # 6 missed days: no second notice
    assert [r["kind"] for r in await queued(pool, lr.id)] == ["question", "notice", "question"]


async def test_nothing_while_paused_blocked_or_mid_onboarding(pool, content, contents):
    paused = await make_learner(
        pool, content, tg_user_id=1001, notified_day=1, nb=set_paused(new_notebook(Level.B1, content.tmap), True)
    )
    blocked = await make_learner(pool, content, tg_user_id=1002, notified_day=1, blocked_at=T0)
    onboarding = await make_learner(
        pool, content, tg_user_id=1003, onboarding_step="questions", next_boundary_at=B1 - HOUR
    )
    assert await tick(pool, contents, B1) == replace(NOTHING, advanced=1)
    assert await tick(pool, contents, B1 + MIN) == NOTHING
    for lr in (paused, blocked, onboarding):
        assert await queued(pool, lr.id) == []
    p, b, o = [await learner_row(pool, lr.id) for lr in (paused, blocked, onboarding)]
    assert (p["day"], p["notified_day"], p["notified_at"]) == (2, 2, None)
    assert (b["day"], b["next_boundary_at"], o["day"]) == (1, B1, 1)  # advanced only when he comes back


async def test_a_question_already_open_is_left_alone(pool, content, contents):
    nb, _ = next_request(new_notebook(Level.B1, content.tmap), content.tmap)
    lr = await make_learner(pool, content, nb=nb)  # notified_day 0 < day 1, boundary tonight
    assert (await tick(pool, contents, T0)).questions == 0
    assert await queued(pool, lr.id) == []
    assert (await learner_row(pool, lr.id))["notified_day"] == 1


async def test_a_day_with_nothing_to_serve_brings_the_day_card(pool, content, contents):
    # §15: a missing exercise never breaks a streak; he still sees the day is done and when the next question comes
    # (the stock runs out: the day card still appears)
    nb = new_notebook(Level.B1, content.tmap)
    lr = await make_learner(
        pool, content, notified_day=1, nb=replace(nb, today=replace(nb.today, served_main=3, answered=3))
    )
    async with pool.connection() as conn:
        await conn.execute("update coach.exercise set status = 'hidden'")
    stats = await tick(pool, contents, B1)
    assert (stats.questions, stats.notices) == (0, 1)
    (row,) = await queued(pool, lr.id)
    (card,) = row["sends"]
    assert (row["kind"], row["learner_day"], card.marks) == ("notice", 2, {"day_card_day": 2})
    assert texts_ru.DAY_CARD_DONE.format(done=0) in card.screen.text.split("\n")
    assert await tick(pool, contents, B1 + 20 * SEC) == NOTHING


async def test_the_workers_first_question_carries_the_broken_streak_line(pool, content, contents):
    plain = await make_learner(pool, content, tg_user_id=1001, notified_day=1)
    broken = await make_learner(
        pool,
        content,
        tg_user_id=1002,
        notified_day=1,
        nb=replace(new_notebook(Level.B1, content.tmap), streak=Streak(current=5, longest=5)),
    )  # no freeze: day 1 breaks it
    await tick(pool, contents, B1)
    (p,), (b,) = await queued(pool, plain.id), await queued(pool, broken.id)
    plain_text, broken_text = p["sends"][0].screen.text, b["sends"][0].screen.text
    assert plain_text in broken_text and plain_text != broken_text
    assert (await learner_row(pool, broken.id))["streak_note"] is None


REMINDER_CASES = [  # local time, next boundary, day's question produced at, tick at, reminders
    (time(21, 40), B1, T0, utc(2026, 12, 7, 16, 39, 59), 0),
    (time(21, 40), B1, T0, utc(2026, 12, 7, 16, 40), 1),  # 17:40 Berlin, 4 hours before 21:40
    (time(21, 40), B1, utc(2026, 12, 7, 12, 40), utc(2026, 12, 7, 16, 40), 1),  # exactly 4 hours after the question
    (time(21, 40), B1, utc(2026, 12, 7, 13, 0), utc(2026, 12, 7, 18, 0), 0),  # under 4 hours after it: none that day
    (time(8, 0), utc(2026, 12, 8, 7, 0), utc(2026, 12, 7, 7, 0), utc(2026, 12, 7, 19, 59), 0),
    (time(8, 0), utc(2026, 12, 8, 7, 0), utc(2026, 12, 7, 7, 0), utc(2026, 12, 7, 20, 0), 1),  # 04:00 is night: 21:00
    (time(8, 0), utc(2026, 12, 8, 7, 0), utc(2026, 12, 7, 7, 0), utc(2026, 12, 7, 21, 0), 0),  # first tick at 22:00
    (time(8, 0), utc(2026, 12, 8, 7, 0), utc(2026, 12, 7, 7, 0), utc(2026, 12, 8, 3, 0), 0),  # 04:00 itself
    (time(2, 0), utc(2026, 12, 8, 1, 0), utc(2026, 12, 7, 1, 0), utc(2026, 12, 7, 20, 0), 1),  # 22:00 is night
    (time(12, 0), utc(2026, 12, 8, 11, 0), utc(2026, 12, 7, 11, 0), utc(2026, 12, 7, 20, 0), 0),  # 08:00 is not
    (time(12, 0), utc(2026, 12, 8, 11, 0), utc(2026, 12, 7, 11, 0), utc(2026, 12, 8, 7, 0), 1),
]


@pytest.mark.parametrize("local, boundary, notified_at, at, count", REMINDER_CASES)
async def test_the_reminder_instant(pool, content, contents, local, boundary, notified_at, at, count):
    lr = await make_learner(
        pool,
        content,
        nb=one_answered(content),
        local_time=local,
        next_boundary_at=boundary,
        notified_day=1,
        notified_at=notified_at,
    )
    assert (await tick(pool, contents, at)).reminders == count
    rows = await queued(pool, lr.id)
    today = Button(texts_ru.MENU_BUTTON_TODAY, Menu(k="today").pack(), colour=BLUE)  # one tap to the question
    assert [(r["kind"], r["sends"]) for r in rows] == [
        ("reminder", (Send(Screen(texts_ru.REMINDER.format(left=2), ((today,),))),))
    ] * count


async def test_one_reminder_per_learner_day(pool, content, contents):
    lr = await make_learner(pool, content, nb=one_answered(content), notified_day=1, notified_at=T0)
    await tick(pool, contents, utc(2026, 12, 7, 16, 40))
    await tick(pool, contents, utc(2026, 12, 7, 17, 40))
    (row,) = await queued(pool, lr.id)
    assert (row["due_at"], row["expires_at"], row["learner_day"]) == (utc(2026, 12, 7, 16, 40), B1, 1)
    assert (await learner_row(pool, lr.id))["reminder_day"] == 1


@pytest.mark.parametrize("case", ["paused", "set finished", "no question today"])
async def test_no_reminder_while_paused_after_the_set_or_without_todays_question(pool, content, contents, case):
    nb = one_answered(content)
    nb = {
        "paused": set_paused(nb, True),
        "set finished": replace(nb, today=replace(nb.today, served_main=3, answered=3)),
    }.get(case, nb)
    await make_learner(pool, content, nb=nb, notified_day=1, notified_at=None if case == "no question today" else T0)
    assert (await tick(pool, contents, utc(2026, 12, 7, 16, 40))).reminders == 0


@pytest.fixture
def opened(monkeypatch):
    """The ids of the learners a tick opened, notebook and all, in order."""
    ids: list[int] = []
    real = tick_module.by_id_tx

    def counting(pool, contents, learner_id, now):
        ids.append(learner_id)
        return real(pool, contents, learner_id, now)

    monkeypatch.setattr(tick_module, "by_id_tx", counting)
    return ids


NOT_DUE_CASES = [  # local time, next boundary, day's question produced at, tick at
    (time(21, 40), B1, T0, utc(2026, 12, 7, 16, 39, 59)),  # a second before his instant
    (time(21, 40), B1, utc(2026, 12, 7, 13, 0), utc(2026, 12, 7, 18, 0)),  # no reminder that day
    (time(8, 0), utc(2026, 12, 8, 7, 0), utc(2026, 12, 7, 7, 0), utc(2026, 12, 7, 21, 0)),  # his instant is past: night
]


@pytest.mark.parametrize("local, boundary, notified_at, at", NOT_DUE_CASES)
async def test_a_learner_whose_reminder_is_not_due_is_not_opened(
    pool, content, contents, opened, local, boundary, notified_at, at
):
    # his notebook is large and a tick comes every 20 seconds: the wait for his instant must not read it
    await make_learner(
        pool,
        content,
        nb=one_answered(content),
        local_time=local,
        next_boundary_at=boundary,
        notified_day=1,
        notified_at=notified_at,
    )
    assert (await tick(pool, contents, at)).reminders == 0
    assert opened == []


@pytest.mark.parametrize("case", ["reminded", "paused", "set finished"])
async def test_a_learner_is_opened_for_his_reminder_once_a_day(pool, content, contents, opened, case):
    nb = one_answered(content)
    nb = {
        "paused": set_paused(nb, True),
        "set finished": replace(nb, today=replace(nb.today, served_main=3, answered=3)),
    }.get(case, nb)
    lr = await make_learner(pool, content, nb=nb, notified_day=1, notified_at=T0)
    counts = [(await tick(pool, contents, utc(2026, 12, 7, 16, 40) + k * MIN)).reminders for k in range(3)]
    assert counts == [int(case == "reminded"), 0, 0]
    assert opened == [lr.id]  # at his instant, reminded or not, and never again that day
    assert (await learner_row(pool, lr.id))["reminder_day"] == 1


async def test_a_learner_whose_row_cannot_be_read_does_not_stop_the_others(pool, content, contents, opened, caplog):
    # a zone this machine no longer knows: whether he is due cannot be told, and that is his fault alone
    nb = one_answered(content)
    lost = await make_learner(
        pool, content, nb=nb, zone="Nowhere/Lost", next_boundary_at=B1, notified_day=1, notified_at=T0
    )
    lr = await make_learner(pool, content, tg_user_id=1002, nb=nb, notified_day=1, notified_at=T0)
    assert (await tick(pool, contents, utc(2026, 12, 7, 16, 40))).reminders == 1
    assert opened == [lr.id]
    assert f"learner {lost.id} is due" in caplog.text


@pytest.mark.parametrize("step", ["greeting", "placement", "time"])
async def test_one_followup_24_hours_after_he_left_the_start_flow(pool, content, contents, step):
    lr = await make_learner(pool, content, onboarding_step=step, onboarding_at=T0, next_boundary_at=None)
    assert [(await tick(pool, contents, at)).followups for at in (T0 + DAY - SEC, T0 + DAY, T0 + 3 * DAY)] == [0, 1, 0]
    (row,) = await queued(pool, lr.id)
    button = Button(texts_ru.FOLLOWUP_CONTINUE, Misc(k="cont", v="1").pack(), colour=BLUE)
    assert (row["kind"], row["sends"], row["expires_at"]) == (
        "notice",
        (Send(Screen(texts_ru.FOLLOWUP, rows=((button,),))),),
        T0 + 2 * DAY,
    )
    assert (await learner_row(pool, lr.id))["followup_sent"] is True


@pytest.mark.parametrize("step", ["questions", "zone", "time"])
async def test_a_learner_in_the_setup_gets_the_followup_and_nothing_else(pool, content, contents, step):
    # he has his notebook from the level step on, but no time yet: no day's question, reminder or missed-days notice
    zone = "Europe/Berlin" if step == "time" else None
    lr = await make_learner(
        pool, content, onboarding_step=step, onboarding_at=T0, zone=zone, local_time=None, next_boundary_at=None
    )
    assert [await tick(pool, contents, at) for at in (T0 + DAY, T0 + 4 * DAY, T0 + 8 * DAY)] == [
        replace(NOTHING, followups=1),
        NOTHING,
        NOTHING,
    ]
    (row,) = await queued(pool, lr.id)
    assert (row["kind"], row["sends"][0].screen.text) == ("notice", texts_ru.FOLLOWUP)
    assert (await learner_row(pool, lr.id))["day"] == 1


async def test_no_followup_once_the_start_flow_is_done_or_when_he_blocked_the_bot(pool, content, contents):
    await make_learner(pool, content, tg_user_id=1001, onboarding_at=T0, next_boundary_at=None)
    await make_learner(pool, content, tg_user_id=1002, onboarding_step="zone", onboarding_at=T0, blocked_at=T0)
    assert (await tick(pool, contents, T0 + 2 * DAY)).followups == 0


async def test_one_learners_error_does_not_stop_the_tick(pool, content, contents):
    await make_learner(pool, content, tg_user_id=1001, zone="Mars/Olympus", next_boundary_at=B1, notified_day=1)
    good = await make_learner(pool, content, tg_user_id=1002, notified_day=1)
    assert (await tick(pool, contents, B1)).questions == 1
    assert [r["kind"] for r in await queued(pool, good.id)] == ["question"]


async def test_run_ticks_every_20_seconds_until_told_to_stop(pool, content):
    lr = await make_learner(pool, content, notified_day=1)
    slept = []

    async def sleep(seconds):
        slept.append(seconds)

    await run(Settings(bot_token="123456:TEST", database_url=pool.conninfo), clock=lambda: B1, sleep=sleep, ticks=3)
    assert slept == [20, 20]
    assert [r["kind"] for r in await queued(pool, lr.id)] == ["question"]


async def test_run_goes_on_after_a_tick_that_failed(pool, monkeypatch):
    seen = []

    async def flaky(pool_, contents, now):
        seen.append(now)
        if len(seen) == 1:
            raise RuntimeError("boom")
        return NOTHING

    async def sleep(seconds):
        pass

    monkeypatch.setattr(worker_main, "tick", flaky)
    await run(Settings(bot_token="123456:TEST", database_url=pool.conninfo), clock=lambda: B1, sleep=sleep, ticks=2)
    assert seen == [B1, B1]


@pytest.mark.parametrize("hide, hidden", [(None, False), ("app", False), ("all", True)])
async def test_the_worker_hides_the_names_of_games_as_the_bot_does(pool, monkeypatch, hide, hidden):
    seen = []

    async def ticked(pool_, contents, now):
        seen.append(contents.names_hidden)
        return NOTHING

    monkeypatch.setattr(worker_main, "tick", ticked)
    settings = Settings(bot_token="123456:TEST", database_url=pool.conninfo, hide_game_names=hide)
    await run(settings, clock=lambda: B1, sleep=no_sleep, ticks=1)
    assert seen == [hidden]


# The night's writing, started from the worker

NIGHT = utc(2026, 12, 11, 0, 10)  # 00:10 UTC


async def no_sleep(seconds):
    pass


@pytest.mark.parametrize(
    "changes",
    [{}, {"openai_content_key": "sk-test-never-used"}, {"night_tokens": 250_000}],
    ids=["nothing-set", "no-tokens", "no-key"],
)
async def test_with_the_night_off_the_worker_builds_no_client_and_reads_and_writes_nothing_of_it(pool, changes):
    settings = Settings(bot_token="123456:TEST", database_url=pool.conninfo, **changes)
    times = iter([NIGHT, NIGHT + MIN, NIGHT + HOUR, NIGHT + HOUR])
    await run(settings, clock=lambda: next(times), sleep=no_sleep, ticks=2)
    # night.OpenAiClient fails the test if it is built (conftest.py); and the night stored nothing
    async with pool.connection() as conn:
        for table in ("night_run", "topic", "write_order", "ai_spend"):
            assert await (await conn.execute(f"select count(*) as n from coach.{table}")).fetchone() == {"n": 0}


class FakeStarter:
    """Stands in for the night's starter: records each poke and its closing."""

    def __init__(self) -> None:
        self.pokes: list[datetime] = []
        self.closed = False

    def poke(self, now):
        self.pokes.append(now)

    async def aclose(self):
        self.closed = True


async def test_the_worker_pokes_the_night_after_every_tick_and_closes_it(pool):
    starter = FakeStarter()
    made = []

    def factory(settings, pool_, clock):
        made.append((settings, clock))
        return starter

    times = iter([B1, B1 + MIN, B1 + 2 * MIN, B1 + 3 * MIN])
    settings = Settings(bot_token="123456:TEST", database_url=pool.conninfo)
    await run(settings, clock=lambda: next(times), sleep=no_sleep, ticks=2, night=factory)
    assert starter.pokes == [B1 + MIN, B1 + 3 * MIN] and starter.closed  # each tick at its own instant, then a poke
    assert [each for each, _ in made] == [settings]


async def test_the_worker_starts_the_night_once_at_or_after_00_10_and_a_failed_night_stops_no_tick(
    pool, monkeypatch, caplog
):
    started = []

    async def failing(pool_, ai, writer, checker, clock, *, seed=1):
        started.append(clock())
        raise RuntimeError("sk-proj-SECRET")

    def factory(settings, pool_, clock):
        return night.NightStarter(pool_, lambda: "ai", 1, 1, clock, job=failing)

    ticked = []

    async def counted(pool_, contents, now):
        ticked.append(now)
        await asyncio.sleep(0)  # the night started after the last tick has its turn before the next
        return NOTHING

    monkeypatch.setattr(worker_main, "tick", counted)
    now = [NIGHT - 2 * MIN]

    def clock():
        return now[0]

    async def sleep(seconds):
        now[0] += MIN
        await asyncio.sleep(0)

    settings = Settings(bot_token="123456:TEST", database_url=pool.conninfo)
    await run(settings, clock=clock, sleep=sleep, ticks=6, night=factory)
    assert len(ticked) == 6  # every tick ran, before and after the failed night, from 00:08 to 00:13
    # started once, by the poke at 00:10 (its job reads the clock once the worker has slept), not again within the
    # retry's five minutes
    assert len(started) == 1 and NIGHT <= started[0] < NIGHT + night.RETRY
    assert "the night's job failed, RuntimeError" in caplog.text and "SECRET" not in caplog.text


async def test_the_harness_ticks_at_its_clock(harness):
    await make_learner(harness.pool, harness.content, tg_user_id=1001, chat_id=1001)  # notified_day 0: day 1 is due
    assert (await harness.tick()).questions == 1
    assert await harness.drain() == 1
    assert Ans(s=1, o=0).pack() in harness.last(1001).buttons
