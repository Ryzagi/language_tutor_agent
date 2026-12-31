"""Reports of faulty exercises (spec §14 Reports and Quality bar)."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from aiogram.methods import AnswerCallbackQuery
from psycopg.types.json import Jsonb

from coach.content.model import Exercise
from coach.engine.codec import request_to_json
from coach.engine.levels import Level
from coach.engine.notebook import ExerciseRequest, Outcome, Purpose, progress_of, with_progress
from coach.engine.session import new_notebook
from coach.flow import daily
from coach.flow import reports as report_flow
from coach.flow.out import Toast
from coach.render import texts_ru
from coach.render.callbacks import Ans, Report
from coach.store import stock
from coach.store.learners import by_id_tx, learner_tx
from coach.store.reports import add, auto_hide
from coach.store.stock import SentExercise
from tests.shell.conftest import T0, make_learner
from tests.shell.courses import load_courses

DONT_KNOW = 9
MINUTE = timedelta(minutes=1)
BOUNDARY = datetime(2026, 12, 7, 20, 40, tzinfo=UTC)  # make_learner's first boundary: 21:40 in Berlin
STRONG, WEAK, REVIEW = ("main", 10), ("main", 9), ("review", None)  # §14: reviewing it, or its counter at 10+
GUEST: dict[str, Any] = {"tg_user_id": None, "chat_id": None}  # a learner of the phone app without Telegram


async def fetch(pool: Any, sql: str, *args: Any) -> list[dict[str, Any]]:
    async with pool.connection() as conn:
        return await (await conn.execute(sql, args)).fetchall()


async def live_ids(pool: Any, n: int) -> list[int]:
    rows = await fetch(pool, "select id from coach.exercise where status = 'live' order by id limit %s", n)
    return [row["id"] for row in rows]


async def status(pool: Any, exercise_id: int) -> str:
    [row] = await fetch(pool, "select status from coach.exercise where id = %s", exercise_id)
    return row["status"]


async def reports(pool: Any) -> list[tuple[int, int | None]]:
    rows = await fetch(pool, "select exercise_id, option_index from coach.report order by id")
    return [(row["exercise_id"], row["option_index"]) for row in rows]


def wrong(ex: Exercise) -> int:
    return next(i for i, option in enumerate(ex.options) if not option.right)


async def first_served(pool: Any, contents: Any, uid: int) -> SentExercise:
    """The question serve_next gives him first: learners made alike are served alike (ties break by lowest id)."""
    async with learner_tx(pool, contents, uid, T0) as tx:
        assert tx is not None and tx.nb is not None
        await daily.serve_next(tx, T0)
        assert tx.nb.today.open is not None
        sent = await stock.get_sent(tx, tx.nb.today.open.serial)
    assert sent is not None
    return sent


async def report_at(pool: Any, contents: Any, uid: int, exercise_id: int, at: datetime) -> str:
    async with learner_tx(pool, contents, uid, at) as tx:
        assert tx is not None
        await daily.enter(tx, at)  # crosses his learner-day boundary when it has passed
        return await add(tx, exercise_id, None)


async def sent_row(
    pool: Any,
    learner_id: int,
    exercise_id: int,
    theme_id: str,
    purpose: str,
    counter: int | None,
    outcome: str | None,
    at: datetime,
    *,
    serial: int = 1,
) -> None:
    """Another learner's row for the exercise; ``outcome`` None leaves it unanswered."""
    request = Jsonb(request_to_json(ExerciseRequest(theme_id, Purpose(purpose), serial=serial)))
    answered, late = (at, False) if outcome else (None, None)
    async with pool.connection() as conn:
        await conn.execute(
            "insert into coach.sent (learner_id, serial, exercise_id, learner_day, purpose, request, sent_at,"
            " answered_at, outcome, late, counter_before, counter_after)"
            " values (%s, %s, %s, 1, %s, %s, %s, %s, %s, %s, %s, %s)",
            (learner_id, serial, exercise_id, purpose, request, at, answered, outcome, late, counter, counter),
        )


async def test_a_repeated_report_is_again_and_takes_no_place_among_the_three(pool, content, contents):
    await make_learner(pool, content)
    x1, x2, x3, x4 = await live_ids(pool, 4)
    results = [
        await report_at(pool, contents, 1001, x, T0 + i * MINUTE) for i, x in enumerate([x1, x1, x1, x2, x3, x4])
    ]
    assert results == ["ok", "again", "again", "ok", "ok", "cap"]
    assert await reports(pool) == [(x1, None), (x2, None), (x3, None)]


async def test_three_reports_take_effect_per_learner_day_not_per_calendar_day(pool, content, contents):
    await make_learner(pool, content)
    steps = [
        (T0, "ok"),
        (T0 + MINUTE, "ok"),
        (T0 + 2 * MINUTE, "ok"),
        (BOUNDARY - 10 * MINUTE, "cap"),  # still learner-day 1
        (BOUNDARY + 10 * MINUTE, "ok"),  # learner-day 2 began at 21:40 in Berlin, on the same calendar day
        (BOUNDARY + 20 * MINUTE, "ok"),
        (BOUNDARY + 30 * MINUTE, "ok"),
        (T0 + timedelta(hours=20), "cap"),  # 03:00 on 8 December in Berlin: still learner-day 2
    ]
    ids = await live_ids(pool, len(steps))
    for exercise_id, (at, expected) in zip(ids, steps, strict=True):
        assert await report_at(pool, contents, 1001, exercise_id, at) == expected
    [learner] = await fetch(pool, "select reports_day, reports_count from coach.learner where tg_user_id = 1001")
    assert (learner["reports_day"], learner["reports_count"]) == (2, 3)
    assert len(await reports(pool)) == 6


async def test_a_report_hides_the_exercise_from_the_reporter_only(pool, content, contents):
    for uid in (1001, 1002, 1003):
        await make_learner(pool, content, tg_user_id=uid)
    x = (await first_served(pool, contents, 1001)).exercise.id
    assert await report_at(pool, contents, 1002, x, T0) == "ok"
    assert (await first_served(pool, contents, 1002)).exercise.id != x
    assert (await first_served(pool, contents, 1003)).exercise.id == x
    assert await status(pool, x) == "live"


async def test_a_second_learners_report_hides_it_for_everyone(pool, content, contents):
    for uid in (1001, 1002, 1003):
        await make_learner(pool, content, tg_user_id=uid)
    x = (await first_served(pool, contents, 1001)).exercise.id
    assert await report_at(pool, contents, 1001, x, T0) == "ok"
    assert await status(pool, x) == "live"
    assert (await first_served(pool, contents, 1002)).exercise.id == x
    assert await report_at(pool, contents, 1002, x, T0) == "ok"
    assert await status(pool, x) == "hidden"
    assert (await first_served(pool, contents, 1003)).exercise.id != x


async def guest_reports(pool: Any, content: Any, contents: Any, exercise_id: int) -> None:
    """Somebody new reports it from the phone app, and is sent something else from then on."""
    guest = await make_learner(pool, content, **GUEST)
    async with by_id_tx(pool, contents, guest.id, T0) as tx:
        assert await add(tx, exercise_id, None) == "ok"
        await daily.serve_next(tx, T0)
        assert (await stock.get_sent(tx, 1)).exercise.id != exercise_id


async def test_reports_without_telegram_behind_them_hide_it_from_the_reporters_alone(pool, content, contents):
    """Anybody can make as many learners in the phone app as he likes, so they decide nothing for the others."""
    for uid in (1001, 1002, 1003):
        await make_learner(pool, content, tg_user_id=uid)
    x = (await first_served(pool, contents, 1001)).exercise.id
    for _ in range(3):
        await guest_reports(pool, content, contents, x)
    assert await status(pool, x) == "live"
    assert await report_at(pool, contents, 1001, x, T0) == "ok"
    assert await status(pool, x) == "live"  # one learner of the bot, and three nobody knows
    assert (await first_served(pool, contents, 1002)).exercise.id == x
    assert await report_at(pool, contents, 1002, x, T0) == "ok"
    assert await status(pool, x) == "hidden"
    async with pool.connection() as conn:  # looked at by hand and found right
        await conn.execute("update coach.exercise set status = 'live' where id = %s", (x,))
    await guest_reports(pool, content, contents, x)
    assert await status(pool, x) == "live"


async def test_a_course_that_comes_back_leaves_out_only_what_learners_of_the_bot_reported(pool, content, contents):
    await load_courses(pool, T0, "es")
    x, y, _ = [row["id"] for row in await fetch(pool, "select id from coach.exercise where lang = 'es' limit 3")]
    guest = await make_learner(pool, content, **GUEST)
    async with by_id_tx(pool, contents, guest.id, T0) as tx:
        assert await add(tx, x, None) == "ok"
    await make_learner(pool, content)
    assert await report_at(pool, contents, 1001, y, T0) == "ok"
    await load_courses(pool, T0)
    assert (await status(pool, x), await status(pool, y)) == ("hidden", "hidden")
    await load_courses(pool, T0, "es")
    left = await fetch(pool, "select id from coach.exercise where lang = 'es' and status = 'hidden'")
    assert [row["id"] for row in left] == [y]


async def test_a_report_over_the_cap_does_not_count_toward_hiding(pool, content, contents):
    for uid in (1001, 1002):
        await make_learner(pool, content, tg_user_id=uid)
    x, *others = await live_ids(pool, 4)
    assert await report_at(pool, contents, 1001, x, T0) == "ok"
    for i, other in enumerate(others):
        assert await report_at(pool, contents, 1002, other, T0 + i * MINUTE) == "ok"
    assert await report_at(pool, contents, 1002, x, T0 + 5 * MINUTE) == "cap"
    assert await status(pool, x) == "live"


@pytest.mark.parametrize(
    "answers, expected",
    [
        ([(STRONG, "wrong")] * 3, "hidden"),
        ([(STRONG, "wrong"), (STRONG, "dont_know"), (STRONG, "right"), (STRONG, "wrong")], "hidden"),  # §9
        ([(STRONG, "right")] * 3 + [(STRONG, "wrong")] * 4, "live"),  # only the first 5 strong answers count
        ([(WEAK, "wrong")] * 5, "live"),  # a counter of 9 is not strong
        ([(REVIEW, "wrong")] * 3, "hidden"),  # a review is strong at any counter
        ([(WEAK, "right")] * 3 + [(STRONG, "wrong")] * 3, "hidden"),  # weak answers take no place among the 5
        ([(STRONG, "wrong")] * 2 + [(STRONG, None)], "live"),  # an unanswered question is no answer
    ],
)
async def test_auto_hide_reads_the_first_five_strong_answers(pool, content, contents, answers, expected):
    [x] = await fetch(pool, "select id, theme_id from coach.exercise where status = 'live' order by id limit 1")
    for i, ((purpose, counter), outcome) in enumerate(answers):
        learner = await make_learner(pool, content, tg_user_id=3000 + i)
        await sent_row(pool, learner.id, x["id"], x["theme_id"], purpose, counter, outcome, T0 + i * MINUTE)
    async with learner_tx(pool, contents, 3000, T0 + timedelta(hours=1)) as tx:
        assert tx is not None
        await auto_hide(tx, x["id"])
    assert await status(pool, x["id"]) == expected


@pytest.mark.parametrize("first, expected", [("wrong", "hidden"), (None, "hidden"), ("right", "live")])
async def test_auto_hide_reads_each_learners_first_answer_alone(pool, content, contents, first, expected):
    """An exercise he missed is sent to him again: his next misses are no new sign that the exercise is wrong."""
    [x] = await fetch(pool, "select id, theme_id from coach.exercise where status = 'live' order by id limit 1")
    args = x["id"], x["theme_id"], "main", 12
    for uid in (3000, 3001):
        one = await make_learner(pool, content, tg_user_id=uid)
        for serial in range(1, 5):
            await sent_row(pool, one.id, *args, "wrong", T0 + serial * MINUTE, serial=serial)
    async with learner_tx(pool, contents, 3000, T0 + timedelta(hours=1)) as tx:
        await auto_hide(tx, x["id"])
    assert await status(pool, x["id"]) == "live"  # eight misses, of two learners
    third = await make_learner(pool, content, tg_user_id=3002)
    await sent_row(pool, third.id, *args, first, T0 + 6 * MINUTE)  # None: he never answered the first one
    await sent_row(pool, third.id, *args, "wrong", T0 + 7 * MINUTE, serial=2)
    async with learner_tx(pool, contents, 3000, T0 + timedelta(hours=1)) as tx:
        await auto_hide(tx, x["id"])
    assert await status(pool, x["id"]) == expected


async def test_auto_hide_reads_no_answer_of_a_learner_without_telegram(pool, content, contents):
    """His misses hide nothing, and his right answers take no place among the five."""
    x, y, z = await fetch(pool, "select id, theme_id from coach.exercise where status = 'live' order by id limit 3")
    outcomes = {x["id"]: ["wrong"] * 6, y["id"]: ["right"] * 6 + ["wrong"] * 3, z["id"]: ["wrong"] * 3}
    learners = [await make_learner(pool, content, **GUEST) for _ in range(6)]
    learners += [await make_learner(pool, content, tg_user_id=3000 + i) for i in range(3)]
    for serial, each in enumerate((x, y, z), start=1):
        those = learners if each is not z else learners[6:]
        for i, (one, outcome) in enumerate(zip(those, outcomes[each["id"]])):
            at = T0 + i * MINUTE
            await sent_row(pool, one.id, each["id"], each["theme_id"], "main", 12, outcome, at, serial=serial)
    for exercise_id in outcomes:
        async with learner_tx(pool, contents, 3000, T0 + timedelta(hours=1)) as tx:
            await auto_hide(tx, exercise_id)
    assert [await status(pool, exercise_id) for exercise_id in outcomes] == ["live", "hidden", "hidden"]
    async with pool.connection() as conn:  # looked at by hand and found right
        await conn.execute("update coach.exercise set status = 'live' where id = %s", (z["id"],))
    async with by_id_tx(pool, contents, learners[0].id, T0 + timedelta(hours=1)) as tx:
        await auto_hide(tx, z["id"])
    assert await status(pool, z["id"]) == "live"


@pytest.mark.parametrize("counter, expected", [(9, "live"), (10, "hidden")])
async def test_an_answer_runs_auto_hide_with_his_counter_before_it(pool, content, contents, counter, expected):
    nb = new_notebook(Level.B1, content.tmap)
    assert nb.first_theme is not None
    await make_learner(pool, content, nb=with_progress(nb, replace(progress_of(nb, nb.first_theme), counter=counter)))
    sent = await first_served(pool, contents, 1001)
    ex = sent.exercise
    for i, uid in enumerate((2001, 2002)):  # two strong misses already
        other = await make_learner(pool, content, tg_user_id=uid)
        await sent_row(pool, other.id, ex.id, ex.theme_id, "main", 12, "wrong", T0 - (2 - i) * MINUTE)
    async with learner_tx(pool, contents, 1001, T0 + MINUTE) as tx:
        assert tx is not None
        await daily.answer(tx, T0 + MINUTE, sent.serial, wrong(sent.exercise), 1)
    assert await status(pool, sent.exercise.id) == expected


async def test_a_report_answers_with_a_toast_and_the_answer_still_counts(pool, content, contents):
    await make_learner(pool, content)
    sent = await first_served(pool, contents, 1001)
    at = T0 + MINUTE
    async with learner_tx(pool, contents, 1001, at) as tx:
        assert tx is not None
        await daily.answer(tx, at, sent.serial, DONT_KNOW, 1)
    async with learner_tx(pool, contents, 1001, at) as tx:
        assert tx is not None and tx.nb is not None
        assert await report_flow.report(tx, at, sent.serial) == [Toast(texts_ru.TOAST_REPORT_TAKEN)]
        assert await report_flow.report(tx, at, sent.serial) == [Toast(texts_ru.TOAST_REPORT_AGAIN)]
        kept = await stock.get_sent(tx, sent.serial)
        assert tx.nb.today.answered == 1  # the question still counts (§14)
    assert kept is not None and kept.outcome is Outcome.DONT_KNOW and kept.answered_at is not None
    assert await reports(pool) == [(sent.exercise.id, None)]
    events = await fetch(pool, "select data ->> 'result' as result from coach.event where kind = 'report' order by id")
    assert [e["result"] for e in events] == ["ok", "again"]


@pytest.mark.parametrize("which", ["unknown", "unanswered"])
async def test_a_report_of_a_question_he_has_not_answered_is_an_old_button(pool, content, contents, which):
    await make_learner(pool, content)
    sent = await first_served(pool, contents, 1001)
    serial = sent.serial + 100 if which == "unknown" else sent.serial
    async with learner_tx(pool, contents, 1001, T0) as tx:
        assert tx is not None
        assert await report_flow.report(tx, T0, serial) == [Toast(texts_ru.TOAST_OLD_BUTTON)]
    assert await reports(pool) == []


async def test_the_report_button_reports_the_question_he_answered(harness):
    await make_learner(harness.pool, harness.content)
    await harness.say(1001, "/today")
    question = harness.last(1001)
    serial = next(Ans.unpack(b).s for b in question.buttons if b.startswith("a:"))
    await harness.tap(1001, Ans(s=serial, o=DONT_KNOW).pack(), message_id=question.message_id)
    calls = await harness.tap(1001, Report(s=serial).pack(), message_id=question.message_id)
    assert [m.text for m in calls if isinstance(m, AnswerCallbackQuery)] == [texts_ru.TOAST_REPORT_TAKEN]
    assert [option for _, option in await reports(harness.pool)] == [None]  # his "I don't know"


def test_the_report_toasts_fit_a_callback_answer():
    for text in (texts_ru.TOAST_REPORT_TAKEN, texts_ru.TOAST_REPORT_AGAIN, texts_ru.TOAST_REPORT_CAP):
        assert 0 < len(text) <= 200  # answerCallbackQuery's limit
