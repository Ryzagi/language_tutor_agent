"""Who may use the phone app and how much: sessions, the bot's one-time codes, the limits, and what goes wrong said in
the app's own words and in nothing else."""

import asyncio
import hashlib
import json
import logging
import re
from datetime import timedelta
from typing import Any

import pytest

from coach.api import acts, limits, views
from coach.api import app as front
from coach.render import texts_ru
from coach.store import app_sessions
from coach.store.learners import by_id_tx, learner_tx
from tests.shell.conftest import BOT_USERNAME, T0, make_learner
from tests.shell.courses import load_courses
from tests.shell.phone import App, Phone, bare

UID = 1001
DAY = timedelta(days=1)
AWAY = bare(texts_ru.COURSE_AWAY.format(language="испанского"))


async def fetch(harness: Any, query: str, *params: Any) -> list[Any]:
    async with harness.pool.connection() as conn:
        return await (await conn.execute(query, params)).fetchall()


async def execute(harness: Any, query: str, *params: Any) -> None:
    async with harness.pool.connection() as conn:
        await conn.execute(query, params)


async def code_of(harness: Any, tg_user_id: int = UID) -> str:
    async with learner_tx(harness.pool, harness.contents, tg_user_id, harness.clock()) as tx:
        return await app_sessions.new_code(tx)


async def signed_in(harness: Any, app: App | None = None, **columns: Any) -> Phone:
    learner = await make_learner(harness.pool, harness.content, **columns)
    return await (app or App(harness)).phone_of(learner.id)


# ---- sessions


@pytest.mark.parametrize(
    "sent",
    [
        {},
        {"Authorization": "Bearer "},
        {"Authorization": "Bearer " + "A" * 43},
        {"Authorization": "Bearer " + "A" * 5000},
        {"Authorization": "Basic " + "A" * 43},
        {"Authorization": "Bearer ' or true --"},
        {"Authorization": b"Bearer " + "ы".encode() * 20},
        {"Cookie": "token=" + "A" * 43},
    ],
)
async def test_nobody_is_let_in_without_his_token(harness, sent):
    await signed_in(harness)
    phone = App(harness).phone()
    for method, path in (("GET", "/home"), ("POST", "/next"), ("DELETE", "/session"), ("DELETE", "/me")):
        answer = await phone.send(method, path, headers=sent)
        assert (answer.status_code, answer.json()) == (401, {"error": "session"})
    assert len(await fetch(harness, "select 1 from coach.learner")) == 1


async def test_only_the_hash_of_a_token_is_stored(harness):
    phone = App(harness).phone("android/1.12.3")
    await phone.sign_up()
    [row] = await fetch(harness, "select * from coach.app_session")
    assert row["token_hash"] == hashlib.sha256(phone.token.encode()).digest() and len(phone.token) == 43
    assert (row["device"], row["version"], row["created_at"], row["used_at"]) == ("android", "1.12.3", T0, T0)


async def test_the_use_of_a_session_is_written_once_a_day_and_with_a_new_version(harness):
    async def seen() -> tuple[Any, ...]:
        [row] = await fetch(harness, "select used_at, device, version from coach.app_session")
        return tuple(row.values())

    phone = await signed_in(harness)
    harness.clock.advance(timedelta(hours=23))
    await phone.get("/plan")
    assert await seen() == (T0, "ios", "0.1.0")
    harness.clock.advance(timedelta(hours=1))
    await phone.get("/plan")
    assert await seen() == (T0 + DAY, "ios", "0.1.0")
    harness.clock.advance(timedelta(minutes=1))
    phone.name = "ios/0.2.0"
    await phone.get("/plan")
    assert await seen() == (T0 + DAY + timedelta(minutes=1), "ios", "0.2.0")


@pytest.mark.parametrize("name", [None, "", "web/0.1.0", "ios/1", "ios/0.1.0-beta", "ios/0.1.0 x", "ios/" + "9" * 99])
async def test_a_phone_that_does_not_name_itself_is_served_too(harness, name):
    phone = App(harness).phone(name)
    await phone.sign_up()
    await phone.get("/home?open=1")
    [row] = await fetch(harness, "select device, version from coach.app_session")
    assert (row["device"], row["version"]) == (None, None)
    [event] = await fetch(harness, "select data from coach.event where kind = 'app_open'")
    assert event["data"] == {"device": None, "version": None}


async def test_signing_out_ends_this_phone_s_session_alone(harness):
    app = App(harness)
    phone = await signed_in(harness, app)
    [learner] = await fetch(harness, "select id from coach.learner")
    other = await app.phone_of(learner["id"])
    await phone.ask("DELETE", "/session")
    assert await phone.get("/home", status=401) == {"error": "session"}
    assert await phone.ask("DELETE", "/session", status=401) == {"error": "session"}
    assert (await other.get("/home"))["step"] == "done"


async def test_a_session_nothing_was_asked_with_for_half_a_year_is_gone(harness):
    app = App(harness)
    phone, guest = await signed_in(harness, app), app.phone()
    await guest.sign_up()
    harness.clock.advance(179 * DAY)
    assert (await phone.get("/home"))["step"] == "done"  # that was a use of it
    harness.clock.advance(179 * DAY)
    await phone.get("/home")
    harness.clock.advance(180 * DAY)
    assert await phone.get("/home", status=401) == {"error": "session"}
    [left] = await fetch(harness, "select learner_id from coach.app_session")
    assert (await guest.get("/home"))["step"] == "language"  # nothing else would bring him back to what is his
    assert (
        left["learner_id"] == (await fetch(harness, "select id from coach.learner where tg_user_id is null"))[0]["id"]
    )


async def test_he_may_sign_out_and_delete_himself_before_the_start_is_done(harness):
    app = App(harness)
    leaving, deleted = app.phone(), app.phone()
    await leaving.sign_up()
    await leaving.ask("DELETE", "/session")
    await deleted.sign_up()
    await deleted.ask("DELETE", "/me")
    assert len(await fetch(harness, "select 1 from coach.learner")) == 1


async def test_deleting_him_deletes_everything_of_his(harness):
    app = App(harness)
    phone = await signed_in(harness, app)
    await phone.answer(await phone.next())
    code = await code_of(harness)
    await phone.ask("DELETE", "/me")
    for table in ("learner", "notebook", "sent", "engine_call", "app_session", "login_code"):
        assert await fetch(harness, f"select 1 from coach.{table}") == [], table
    [event] = await fetch(harness, "select kind, learner_id, data from coach.event")
    assert tuple(event.values()) == ("account_deleted", None, {})
    assert await phone.ask("DELETE", "/me", status=401) == {"error": "session"}
    said = {"ui": "ru", "zone": "Europe/Moscow", "code": code}
    assert await app.phone().post("/session", said, status=404) == {"error": "code"}


# ---- the bot's codes


async def test_a_code_lets_one_phone_in_once(harness):
    app = App(harness)
    learner = await make_learner(harness.pool, harness.content, language_code="en")
    code = await code_of(harness)
    assert re.fullmatch("[ACDEFGHJKMNPQRTUVWXY34679]{4}-[ACDEFGHJKMNPQRTUVWXY34679]{4}", code)
    [row] = await fetch(harness, "select * from coach.login_code")
    assert tuple(row.values()) == (
        hashlib.sha256(code.replace("-", "").encode()).digest(),
        learner.id,
        T0 + timedelta(minutes=10),
    )
    phone = app.phone()
    home = await phone.sign_up(ui="ru", zone="Asia/Tokyo", code=code)
    assert (home["step"], home["me"]["ui"], home["me"]["zone"], home["me"]["guest"]) == (
        "done",
        "en",
        "Europe/Berlin",
        False,
    )
    assert await fetch(harness, "select * from coach.login_code") == []
    assert await fetch(harness, "select kind from coach.event") == [{"kind": "app_linked"}]
    said = {"ui": "ru", "zone": "Asia/Tokyo", "code": code}
    assert await app.phone().post("/session", said, status=404) == {"error": "code"}
    assert len(await fetch(harness, "select 1 from coach.learner")) == 1
    assert (await phone.get("/home"))["me"]["level"] == "B1"


@pytest.mark.parametrize(
    "typed",
    [str, str.lower, lambda c: c.replace("-", ""), lambda c: f" {c.replace('-', ' – ')} ", lambda c: " ".join(c)],
)
async def test_a_code_is_taken_as_he_types_it(harness, typed):
    await make_learner(harness.pool, harness.content)
    await App(harness).phone().sign_up(code=typed(await code_of(harness)))


async def test_a_code_runs_out_after_ten_minutes_and_gives_way_to_a_newer_one(harness):
    app = App(harness)
    await make_learner(harness.pool, harness.content)
    said = {"ui": "ru", "zone": "Europe/Moscow"}
    first = await code_of(harness)
    second = await code_of(harness)
    assert first != second and len(await fetch(harness, "select 1 from coach.login_code")) == 1
    assert await app.phone().post("/session", {**said, "code": first}, status=404) == {"error": "code"}
    harness.clock.advance(timedelta(minutes=10))
    assert await app.phone().post("/session", {**said, "code": second}, status=404) == {"error": "code"}
    third = await code_of(harness)
    harness.clock.advance(timedelta(minutes=9, seconds=59))
    await app.phone().sign_up(code=third)


async def test_two_phones_with_one_code_let_one_in(harness):
    app = App(harness)
    await make_learner(harness.pool, harness.content)
    said = {"ui": "ru", "zone": "Europe/Moscow", "code": await code_of(harness)}
    answers = await asyncio.gather(*(app.phone().send("POST", "/session", said) for _ in range(5)))
    assert sorted(answer.status_code for answer in answers) == [200, 404, 404, 404, 404]
    assert len(await fetch(harness, "select 1 from coach.app_session")) == 1


async def test_a_code_works_while_no_new_learner_may_come_in(harness):
    app = App(harness, limit=0)
    await make_learner(harness.pool, harness.content)
    assert await app.phone().get("/hello") == {
        "open": False,
        "bot": f"https://t.me/{BOT_USERNAME}?start=app",
        "min_version": "0.1.0",
    }
    await app.phone().sign_up(code=await code_of(harness))
    said = {"ui": "ru", "zone": "Europe/Moscow"}
    assert await app.phone().post("/session", said, status=403) == {"error": "full"}
    assert await app.phone().post("/session", {**said, "code": ""}, status=404) == {"error": "code"}


async def test_a_code_is_not_spent_while_his_course_is_away(harness):
    whole = await load_courses(harness.pool, T0, "es")
    await make_learner(harness.pool, whole, lang="es")
    await load_courses(harness.pool, T0)
    app, code = App(harness), await code_of(harness)
    refused = await app.phone().post("/session", {"ui": "ru", "zone": "UTC", "code": code}, status=503)
    assert refused == {"error": "away", "text": AWAY}
    assert await fetch(harness, "select 1 from coach.app_session") == []
    await load_courses(harness.pool, T0, "es")
    await app.phone().sign_up(code=code)


# ---- how many, and how much


async def test_new_learners_come_in_while_there_is_a_place(harness):
    app = App(harness, limit=2)
    await make_learner(harness.pool, harness.content)  # one of the bot takes no place in the app
    phones = [app.phone(), app.phone()]
    for phone in phones:
        assert (await phone.get("/hello"))["open"]
        await phone.sign_up()
    assert not (await phones[0].get("/hello"))["open"]
    said = {"ui": "ru", "zone": "Europe/Moscow"}
    assert await app.phone().post("/session", said, status=403) == {"error": "full"}
    await phones[0].ask("DELETE", "/me")
    assert (await phones[1].get("/hello"))["open"]
    await app.phone().sign_up()


async def test_so_many_new_learners_an_hour(harness, monkeypatch):
    monkeypatch.setattr(front, "SIGN_UPS_AN_HOUR", 12)
    app = App(harness, limit=1000)
    for n in range(12):
        phone = app.phone()
        await phone.sign_up()
        if n % 4 == 0:
            await phone.ask("DELETE", "/me")  # to delete himself makes no room for another within the hour
        harness.clock.advance(timedelta(minutes=1))
    said = {"ui": "ru", "zone": "Europe/Moscow"}
    assert await app.phone().post("/session", said, status=429) == {"error": "slow"}
    harness.clock.set(T0 + timedelta(hours=1))
    await app.phone().sign_up()  # the first of them came an hour ago
    assert await app.phone().post("/session", said, status=429) == {"error": "slow"}


async def test_new_learners_at_the_same_moment_do_not_pass_the_limit(harness):
    app = App(harness, limit=3)
    said = {"ui": "ru", "zone": "Europe/Moscow"}
    answers = await asyncio.gather(*(app.phone().send("POST", "/session", said) for _ in range(8)))
    assert sorted(answer.status_code for answer in answers) == [200] * 3 + [403] * 5


async def test_a_learner_who_asks_too_much_waits_and_nobody_else(harness):
    now = [100.0]
    app = App(harness, monotonic=lambda: now[0])
    phone = await signed_in(harness, app)
    other = await signed_in(harness, app, tg_user_id=1002)
    for _ in range(limits.BURST):
        await phone.get("/words/due")
    assert await phone.get("/words/due", status=429) == {"error": "slow"}
    assert await phone.post("/next", status=429) == {"error": "slow"}
    await other.get("/words/due")
    now[0] += 2
    await phone.get("/words/due")
    await phone.get("/words/due")
    await phone.get("/words/due", status=429)


def test_a_bucket_empties_fills_up_and_is_forgotten_once_it_is_full():
    buckets = limits.Buckets(2, 0.1)
    assert [buckets.take(1, 0.0) for _ in range(3)] == [True, True, False]
    assert buckets.has(2, 0.0) and not buckets.has(1, 9.0) and buckets.has(1, 10.0)
    assert buckets.take(1, 10.0) and not buckets.take(1, 10.0)
    buckets.give_back(1, 10.0)
    assert buckets.take(1, 10.0) and not buckets.has(1, 10.0)
    for _ in range(5):
        buckets.give_back(2, 10.0)  # never more than it holds
    assert [buckets.take(2, 10.0) for _ in range(3)] == [True, True, False]
    assert buckets.take(3, 55.0) and buckets._left.keys() == {1, 2, 3}
    assert buckets.take(4, 60.0) and buckets._left.keys() == {3, 4}


# ---- what is sent


async def test_a_body_that_is_too_long_is_refused_before_it_is_read(harness):
    phone = await signed_in(harness)

    async def parts(size: int) -> Any:
        for _ in range(size):
            yield b" " * 1024

    for content in (b" " * (16 * 1024 + 1), parts(17)):
        answer = await phone.send("POST", "/act", content=content)
        assert (answer.status_code, answer.json()) == (413, {"error": "bad"})
    told = await phone.send("POST", "/act", content=b"{}", headers={"Content-Length": "9" * 30})
    assert told.status_code == 413
    for content in (b" " * 16 * 1024, parts(16)):
        answer = await phone.send("POST", "/act", content=content)
        assert (answer.status_code, answer.json()) == (400, {"error": "bad"})


@pytest.mark.parametrize(
    "sent", [b"", b"null", b"[]", b"{", b'"h"', b'{"act": "h", "more": 1}', b'{"act": "\xff"}', b'{"act": "\\ud800"}']
)
async def test_a_body_that_is_not_the_contract_s_is_refused(harness, sent):
    phone = await signed_in(harness)
    answer = await phone.send("POST", "/act", content=sent)
    assert (answer.status_code, answer.json()) == (400, {"error": "bad"})


@pytest.mark.parametrize("said", [{"ui": "de", "zone": "UTC"}, {"ui": "ru"}, {"ui": "ru", "zone": "UTC", "code": None}])
async def test_a_sign_up_without_what_it_needs_is_refused(harness, said):
    assert await App(harness).phone().post("/session", said, status=400) == {"error": "bad"}
    assert await fetch(harness, "select 1 from coach.learner") == []


async def test_a_path_that_is_not_there_and_a_method_that_is_not_its_own(harness):
    phone = await signed_in(harness)
    for method, path, status in (
        ("GET", "/", 404),
        ("GET", "/nothing", 404),
        ("GET", "/home/", 404),
        ("GET", "/docs", 404),
        ("GET", "/openapi.json", 404),
        ("GET", "/next", 405),
        ("PUT", "/settings", 405),
    ):
        answer = await phone.send(method, path)
        assert (answer.status_code, answer.json()) == (status, {"error": "unknown"}), path


# ---- what goes wrong


async def test_the_database_away_is_said_so(harness, caplog):
    phone = await signed_in(harness)
    await harness.pool.close()
    said = {"ui": "ru", "zone": "Europe/Moscow"}
    assert await phone.get("/home", status=503) == {"error": "down"}
    assert await phone.post("/session", said, status=503) == {"error": "down"}
    assert await phone.get("/hello", status=503) == {"error": "down"}
    lines = [record.getMessage() for record in caplog.records if record.name == "coach.api.app"]
    assert lines[0] == "GET /v1/home: the database is unavailable (PoolClosed)" and len(lines) == 3


async def test_a_failure_is_logged_with_its_path_and_told_without_details(harness, caplog, monkeypatch):
    phone = await signed_in(harness)
    question = await phone.next()

    async def fail(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("the inside of it")

    monkeypatch.setattr(views, "answered", fail)
    assert await phone.answer(question, status=500) == {"error": "fault"}
    [record] = [record for record in caplog.records if record.name == "coach.api.app"]
    assert record.getMessage() == "POST /v1/questions/{serial}/answer failed" and record.exc_info is not None
    [row] = await fetch(harness, "select answered_at from coach.sent")
    assert row["answered_at"] is None  # nothing of it was kept
    monkeypatch.undo()
    assert not (await phone.answer(question))["again"]


async def test_no_token_and_no_code_is_ever_logged(harness, caplog, monkeypatch):
    caplog.set_level(logging.DEBUG)
    app = App(harness)
    await make_learner(harness.pool, harness.content)
    code = await code_of(harness)
    phone = app.phone()
    await phone.sign_up(code=code)
    said = {"ui": "ru", "zone": "Europe/Moscow", "code": code}
    await phone.post("/session", said, status=404)
    await phone.post("/session", {**said, "ui": code}, status=400)
    await phone.post("/act", {"act": phone.token}, status=400)

    async def fail(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("the inside of it")

    monkeypatch.setattr(acts, "sign_in", fail)
    monkeypatch.setattr(views, "plan", fail)
    await phone.get("/plan", status=500)
    await phone.post("/session", {**said, "code": await code_of(harness)}, status=500)
    logged = caplog.text + "".join(str(record.exc_text) for record in caplog.records)
    assert "the inside of it" in logged
    assert code not in logged and code.replace("-", "") not in logged and phone.token not in logged


async def test_while_his_course_is_updated_he_is_told_so_and_nothing_else(harness):
    whole = await load_courses(harness.pool, T0, "es")
    learner = await make_learner(harness.pool, whole, lang="es")
    phone = await App(harness).phone_of(learner.id)
    await load_courses(harness.pool, T0)
    for method, path, said in (
        ("GET", "/home", None),
        ("POST", "/next", {}),
        ("GET", "/plan", None),
        ("GET", "/words", None),
        ("PATCH", "/settings", {"sound": False}),
        ("PUT", "/start/language", {"language": "en"}),
        ("POST", "/test", {}),
    ):
        assert await phone.ask(method, path, said, status=503) == {"error": "away", "text": AWAY}
    await phone.ask("DELETE", "/session")


# ---- what it leaves alone, and what it opens


async def test_one_who_had_gone_quiet_is_back_and_what_is_telegram_s_stays(harness):
    columns = {"quiet": True, "blocked_at": T0, "waiting_for": "time"}
    phone = await signed_in(harness, **columns)
    harness.clock.advance(20 * DAY)
    assert (await phone.get("/home"))["today"]["day"] == 21
    question = await phone.next()
    await phone.answer(question)
    await phone.post("/act", {"act": "pf:lvl:A2"})
    await phone.patch({"questions": 5, "time": "08:00", "zone": "Europe/Riga"})
    [row] = await fetch(harness, "select quiet, blocked_at, waiting_for from coach.learner")
    assert (row["quiet"], row["blocked_at"], row["waiting_for"]) == (False, T0, "time")
    assert await fetch(harness, "select data from coach.event where kind = 'returned'") == [{"data": {"days": 20}}]
    assert await fetch(harness, "select 1 from coach.outbox") == []  # and nothing is said of it in the chat


async def test_the_app_never_takes_the_connections_the_bot_needs(harness):
    """Six learners' rows are held, as if their other requests took long: the app waits for them on three connections at
    most, finds out who asks on one more, whoever that is, and the bot answers a seventh at once."""
    app = App(harness)
    phones = [await signed_in(harness, app, tg_user_id=2000 + n) for n in range(6)]
    await make_learner(harness.pool, harness.content, tg_user_id=UID)

    def used() -> int:
        stats = harness.pool.get_stats()
        return stats["pool_size"] - stats["pool_available"]

    async with harness.pool.connection() as conn, conn.transaction():
        await conn.execute("select 1 from coach.learner where tg_user_id >= 2000 for update")
        asked = [asyncio.create_task(phone.get("/words/due")) for phone in phones for _ in range(3)]
        async with asyncio.timeout(10):
            steady = 0
            while steady < 20:  # until all of them have been looked up, one after the other
                await asyncio.sleep(0.01)
                assert used() <= 2 + limits.CONNECTIONS
                steady = steady + 1 if used() == 1 + limits.CONNECTIONS else 0
            nobody = [app.phone().send("GET", "/home", headers={"Authorization": f"Bearer {n:043}"}) for n in range(40)]
            crowd = asyncio.gather(*nobody)
            while not crowd.done():
                assert used() <= 2 + limits.CONNECTIONS
                await asyncio.sleep(0.001)
            assert {answer.status_code for answer in crowd.result()} == {401}
            await harness.say(UID, "/today")
        assert harness.chat(UID) and not any(task.done() for task in asked)
    await asyncio.gather(*asked)


async def test_one_learner_s_requests_go_one_after_the_other(harness):
    phone = await signed_in(harness)
    answers = await asyncio.gather(*(phone.send("POST", "/next") for _ in range(6)))
    assert len({json.dumps(answer.json()["question"], sort_keys=True) for answer in answers}) == 1
    [sent] = await fetch(harness, "select serial from coach.sent")
    said = {"option": 0}
    path = f"/questions/{sent['serial']}/answer"
    answers = await asyncio.gather(*(phone.send("POST", path, said) for _ in range(6)))
    assert len({json.dumps(answer.json(), sort_keys=True) for answer in answers}) == 1
    calls = await fetch(harness, "select 1 from coach.engine_call where name = 'record_answer'")
    assert len(calls) == 1
    async with by_id_tx(harness.pool, harness.contents, 1, harness.clock()) as tx:
        assert tx.nb.today.answered == 1
