"""Delete my data (spec §17) and the closed beta (§21)."""

from dataclasses import replace
from datetime import timedelta
from typing import Any

from aiogram.methods import AnswerCallbackQuery
from psycopg.types.json import Jsonb

from coach.engine import placement
from coach.engine.codec import placement_to_json
from coach.flow import account
from coach.flow.out import Screen, Send
from coach.render import texts_ru
from coach.render.callbacks import Ans, Misc, Report
from coach.settings import Settings
from coach.store import outbox
from tests.shell.conftest import T0, make_learner

ASK, YES, NO = (Misc(k="del", v=v).pack() for v in ("ask", "yes", "no"))
HOUR = timedelta(hours=1)
TABLES = ("notebook", "engine_call", "event", "sent", "report", "placement_run", "outbox")  # every table with his id


async def fetch(pool: Any, sql: str, *args: Any) -> list[dict[str, Any]]:
    async with pool.connection() as conn:
        return await (await conn.execute(sql, args)).fetchall()


async def rows_of(pool: Any, learner_id: int) -> dict[str, int]:
    return {
        table: (await fetch(pool, f"select count(*) as n from coach.{table} where learner_id = %s", learner_id))[0]["n"]
        for table in TABLES
    }


async def learner_ids(pool: Any, uid: int) -> list[int]:
    return [row["id"] for row in await fetch(pool, "select id from coach.learner where tg_user_id = %s", uid)]


async def add_learners(pool: Any, n: int, *, first_uid: int) -> None:
    async with pool.connection() as conn:
        await conn.execute(
            "insert into coach.learner (tg_user_id, chat_id, created_at)"
            " select g, g, %s from generate_series(%s::bigint, %s::bigint) g",
            (T0, first_uid, first_uid + n - 1),
        )


def toasts(calls: list[Any]) -> list[str | None]:
    return [m.text for m in calls if isinstance(m, AnswerCallbackQuery)]


async def test_ask_shows_yes_and_no_and_no_keeps_everything(harness):
    learner = await make_learner(harness.pool, harness.content)
    await harness.say(1001, "/profile")
    menu = harness.last(1001)
    assert ASK in menu.buttons  # the profile's "delete my data" (§17, Task 26)
    await harness.tap(1001, ASK, message_id=menu.message_id)
    confirm = harness.last(1001)
    assert (confirm.text, confirm.buttons) == (texts_ru.DELETE_CONFIRM, [YES, NO])
    assert "7" in texts_ru.DELETE_CONFIRM  # backups and logs keep his data up to 7 more days (§17)
    assert toasts(await harness.tap(1001, NO, message_id=confirm.message_id)) == [texts_ru.TOAST_DELETE_KEPT]
    assert (await rows_of(harness.pool, learner.id))["notebook"] == 1


async def test_yes_deletes_all_his_rows_even_when_the_tap_crosses_a_day_boundary(harness):
    learner = await make_learner(harness.pool, harness.content)
    await harness.say(1001, "/today")
    question = harness.last(1001)
    serial = next(Ans.unpack(b).s for b in question.buttons if b.startswith("a:"))
    await harness.tap(1001, Ans(s=serial, o=9).pack(), message_id=question.message_id)
    await harness.tap(1001, Report(s=serial).pack(), message_id=question.message_id)
    async with harness.pool.connection() as conn:
        notice = [Send(Screen("notice"))]
        await outbox.enqueue(
            conn, learner.id, "notice", notice, learner_day=1, due_at=T0 + HOUR, expires_at=T0 + 24 * HOUR
        )
        await conn.execute(
            "insert into coach.placement_run (learner_id, kind, state, started_at, finished_at, result_level)"
            " values (%s, 'first', %s, %s, %s, 3)",
            (learner.id, Jsonb(placement_to_json(placement.start())), T0, T0),
        )
        # The boundary has passed: the tap runs begin_day and logs it before it deletes.
        await conn.execute("update coach.learner set next_boundary_at = %s where id = %s", (T0 - HOUR, learner.id))
    assert all(n > 0 for n in (await rows_of(harness.pool, learner.id)).values())
    calls = await harness.tap(1001, YES, message_id=question.message_id)
    assert len(toasts(calls)) == 1
    assert harness.last(1001).text == texts_ru.DELETE_DONE
    assert await rows_of(harness.pool, learner.id) == dict.fromkeys(TABLES, 0)
    assert await learner_ids(harness.pool, 1001) == []
    assert [r["first_answers"] for r in await fetch(harness.pool, "select first_answers from coach.theme_total")] == [1]
    await harness.say(1001, "/start")  # a new learner, from the greeting
    [new_id] = await learner_ids(harness.pool, 1001)
    assert new_id != learner.id and (await rows_of(harness.pool, new_id))["notebook"] == 0
    assert harness.last(1001).buttons and all(b.startswith("o:") for b in harness.last(1001).buttons)


async def test_beta_full_compares_the_learner_count_with_the_limit(pool):
    settings = Settings(bot_token="123456:TEST", database_url="postgresql://127.0.0.1:5432/coach")
    await add_learners(pool, 199, first_uid=50001)
    async with pool.connection() as conn:
        assert not await account.beta_full(conn, settings)  # the default limit is 200
    await add_learners(pool, 1, first_uid=60001)
    async with pool.connection() as conn:
        assert await account.beta_full(conn, settings)
        assert not await account.beta_full(conn, replace(settings, beta_limit=201))


async def test_start_refuses_the_201st_learner_and_never_an_existing_one(harness):
    await add_learners(harness.pool, 200, first_uid=50001)
    await harness.say(9999, "/start")
    assert harness.last(9999).text == texts_ru.REPLY_BETA_FULL
    assert await learner_ids(harness.pool, 9999) == []
    await harness.say(50001, "/start")  # he exists: his onboarding step again, never the refusal
    assert harness.last(50001).text != texts_ru.REPLY_BETA_FULL
    async with harness.pool.connection() as conn:
        await conn.execute("delete from coach.learner where tg_user_id = 50200")
    await harness.say(9999, "/start")  # a deletion frees a place
    assert len(await learner_ids(harness.pool, 9999)) == 1
