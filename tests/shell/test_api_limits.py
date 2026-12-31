"""How much the phone app's interface may ask: a learner, an address and all of them together, so that nobody can use up
what the bot beside it lives on or shut the door for the others. And a request that takes its time."""

import asyncio
import logging
from datetime import timedelta
from typing import Any

import pytest

from coach.api import acts, limits
from coach.api import app as front
from coach.flow import placement
from coach.store import app_sessions
from tests.shell.conftest import T0, make_learner
from tests.shell.phone import App, Phone
from tests.shell.test_api_sessions import code_of, fetch, signed_in

UID = 1001
HOUR, DAY = timedelta(hours=1), timedelta(days=1)
SLOW = {"error": "slow"}
SAID = {"ui": "ru", "zone": "Europe/Moscow"}


def calls_of(monkeypatch: Any, owner: Any, name: str) -> list[tuple[Any, ...]]:
    """The arguments of each call of ``owner``'s function ``name`` from now on."""
    real, made = getattr(owner, name), []

    async def called(*args: Any) -> Any:
        made.append(args)
        return await real(*args)

    monkeypatch.setattr(owner, name, called)
    return made


# ---- a learner, and all of them


async def test_a_learner_s_day_has_an_end_and_it_is_his_alone(harness, monkeypatch):
    monkeypatch.setattr(limits, "A_DAY", 5)
    now = [0.0]
    app = App(harness, monotonic=lambda: now[0])
    phone, other = await signed_in(harness, app), await signed_in(harness, app, tg_user_id=1002)
    for _ in range(5):
        now[0] += 60
        await phone.get("/words/due")
    assert await phone.get("/words/due", status=429) == SLOW
    await other.get("/words/due")
    now[0] += 86_400
    await phone.get("/words/due")


async def test_the_whole_interface_has_an_end_to_its_day_and_says_so_once(harness, monkeypatch, caplog):
    monkeypatch.setattr(limits, "ALL_A_DAY", 5)
    app = App(harness)
    phones = [await signed_in(harness, app, tg_user_id=2000 + n) for n in range(3)]
    for phone in (*phones, *phones[:2]):
        await phone.get("/words/due")
    for phone in phones:
        assert await phone.get("/words/due", status=429) == SLOW
    assert await app.phone().post("/session", SAID, status=429) == SLOW
    assert await fetch(harness, "select 1 from coach.learner where tg_user_id is null") == []
    [record] = [record for record in caplog.records if record.name.startswith("coach.api")]
    assert record.levelno == logging.ERROR and "5 requests" in record.getMessage()
    await make_learner(harness.pool, harness.content)
    await harness.say(UID, "/today")
    assert harness.last(UID).buttons  # the bot goes on


# ---- an address


@pytest.mark.parametrize(
    ("peer", "passed", "address"),
    [
        ("172.18.0.1", ["203.0.113.7"], "203.0.113.7"),
        ("127.0.0.1", ["192.0.2.1, 203.0.113.7"], "203.0.113.7"),  # what he says of himself stands before it
        ("127.0.0.1", ["192.0.2.1", "203.0.113.7"], "203.0.113.7"),
        ("203.0.113.7", ["192.0.2.1"], "203.0.113.7"),  # no proxy of ours, so it is his own word
        ("fd00::5", ["2001:db8:1:2:3:4:5:6"], "2001:db8:1:2::/64"),
        ("127.0.0.1", ["::ffff:203.0.113.7"], "203.0.113.7"),
        ("127.0.0.1", [], "127.0.0.1"),
        ("127.0.0.1", ["who knows"], "127.0.0.1"),
        ("127.0.0.1", [""], "127.0.0.1"),
        (None, ["203.0.113.7"], ""),
    ],
)
def test_the_address_a_request_comes_from(peer, passed, address):
    assert limits.address_of(peer, passed) == address


async def test_an_address_without_a_session_asks_so_much_and_is_then_refused_unread(harness, monkeypatch):
    now = [0.0]
    app = App(harness, monotonic=lambda: now[0])
    learner = await signed_in(harness, app)
    found = calls_of(monkeypatch, app_sessions, "find")
    stranger = app.phone()
    stranger.token = "A" * 43
    for _ in range(limits.STRANGERS):
        assert await stranger.get("/home", status=401) == {"error": "session"}
    assert await stranger.get("/home", status=429) == SLOW
    assert await stranger.get("/hello", status=429) == SLOW
    assert await stranger.post("/session", SAID, status=429) == SLOW
    assert len(found) == limits.STRANGERS
    await learner.get("/home")
    assert (await app.phone().get("/hello"))["open"]
    now[0] += 60
    await stranger.get("/hello")


async def test_learners_at_one_address_are_not_counted_by_it(harness, monkeypatch):
    """A carrier puts thousands of phones behind one address. One who has asked too much is counted by it from then on:
    each of his requests still looks his session up."""
    monkeypatch.setattr(limits, "STRANGERS", 3)
    monkeypatch.setattr(limits, "BURST", 10)
    now = [0.0]
    app = App(harness, monotonic=lambda: now[0])
    phones = [await signed_in(harness, app, tg_user_id=2000 + n) for n in range(3)]
    for phone in phones:
        phone.address = "203.0.113.7"
    found = calls_of(monkeypatch, app_sessions, "find")
    for _ in range(10):
        for phone in phones:
            await phone.get("/words/due")
    for _ in range(5):
        assert await phones[0].get("/words/due", status=429) == SLOW
    assert len(found) == 30 + 3


async def test_a_learner_waits_for_no_crowd_of_strangers(harness, monkeypatch):
    """Fifty ask at once from one address with a token nobody has: one after the other, and he comes between them."""
    app = App(harness)
    learner = await signed_in(harness, app)
    found = calls_of(monkeypatch, app_sessions, "find")
    stranger = app.phone()
    crowd = [
        asyncio.create_task(stranger.send("GET", "/home", headers={"Authorization": f"Bearer {n:043}"}))
        for n in range(50)
    ]
    async with asyncio.timeout(10):
        while len(found) < 2:
            await asyncio.sleep(0.001)
        before = len(found)
        await learner.get("/home")
    order = [token for _, token, *_ in found]
    assert order.index(learner.token) <= before + 1
    assert {(await each).status_code for each in crowd} == {401}


# ---- the door


async def test_hello_counts_the_learners_once_a_minute(harness, monkeypatch):
    now = [0.0]
    app = App(harness, monotonic=lambda: now[0], limit=3)
    read = calls_of(monkeypatch, front, "count_in_app")
    phones = [app.phone() for _ in range(20)]
    assert all(each["open"] for each in await asyncio.gather(*(phone.get("/hello") for phone in phones)))
    now[0] += 59
    await phones[0].get("/hello")
    assert len(read) == 1
    now[0] += 2
    await phones[0].get("/hello")
    assert len(read) == 2


async def test_hello_is_closed_once_the_hour_has_had_its_new_learners(harness, monkeypatch):
    monkeypatch.setattr(front, "SIGN_UPS_AN_HOUR", 2)
    app = App(harness)
    for _ in range(2):
        assert (await app.phone().get("/hello"))["open"]
        await app.phone().sign_up()
    assert not (await app.phone().get("/hello"))["open"]
    assert await app.phone().post("/session", SAID, status=429) == SLOW
    harness.clock.advance(HOUR)
    assert (await app.phone().get("/hello"))["open"]
    await app.phone().sign_up()


async def test_one_address_brings_so_many_new_learners_a_day_and_shuts_the_door_for_itself_alone(harness):
    app = App(harness)
    one = app.phone()
    for n in range(limits.SIGN_UPS_A_DAY):
        assert (await one.get("/hello"))["open"]
        await one.sign_up()
        if n % 2:
            await one.ask("DELETE", "/me")  # makes no room for another
        one.token = None
    assert not (await one.get("/hello"))["open"]
    assert await one.post("/session", SAID, status=429) == SLOW
    assert (await app.phone().get("/hello"))["open"]
    await app.phone().sign_up()
    harness.clock.advance(DAY)
    await one.sign_up()


async def test_a_sign_up_that_brought_nobody_takes_no_place(harness, monkeypatch):
    monkeypatch.setattr(limits, "SIGN_UPS_A_DAY", 1)
    app = App(harness)
    phone = app.phone()

    async def fail(*args: Any) -> Any:
        raise RuntimeError("the inside of it")

    with monkeypatch.context() as broken:
        broken.setattr(acts, "sign_up", fail)
        for _ in range(2):
            assert await phone.post("/session", SAID, status=500) == {"error": "fault"}
    app.change(limit=0)
    assert await phone.post("/session", SAID, status=403) == {"error": "full"}
    app.change(limit=1)
    await phone.sign_up()
    phone.token = None
    assert await phone.post("/session", SAID, status=403) == {"error": "full"}
    app.change(limit=100)
    assert await phone.post("/session", SAID, status=429) == SLOW


async def test_a_start_left_behind_gives_its_place_back_after_a_day(harness):
    """Whoever only opened the app holds no place for ever; one who finished the start keeps his."""
    app = App(harness, limit=2)
    stays, leaves = app.phone(), app.phone()
    await stays.begin()
    await leaves.sign_up()
    harness.clock.advance(DAY - timedelta(minutes=1))
    assert not (await app.phone().get("/hello"))["open"]
    assert await app.phone().post("/session", SAID, status=403) == {"error": "full"}
    harness.clock.advance(timedelta(minutes=2))
    assert (await app.phone().get("/hello"))["open"]
    await app.phone().sign_up()
    assert not (await app.phone().get("/hello"))["open"]
    await leaves.put("/start/language", {"language": "en"})  # and he may still finish his


async def test_wrong_codes_run_out_for_their_address_alone(harness):
    app = App(harness)
    await make_learner(harness.pool, harness.content)
    one = app.phone()
    for _ in range(3):  # a right one takes no place
        await one.sign_up(code=await code_of(harness))
    for n in range(limits.WRONG_CODES):
        assert await one.post("/session", {**SAID, "code": f"AAAA-{n:04}"}, status=404) == {"error": "code"}
    code = await code_of(harness)
    assert await one.post("/session", {**SAID, "code": code}, status=429) == SLOW
    await app.phone().sign_up(code=code)
    harness.clock.advance(timedelta(minutes=10))
    await one.sign_up(code=await code_of(harness))


async def test_wrong_codes_of_all_addresses_together_have_an_end_too(harness, monkeypatch):
    monkeypatch.setattr(limits, "ALL_WRONG_CODES", 5)
    now = [0.0]
    app = App(harness, monotonic=lambda: now[0])
    await make_learner(harness.pool, harness.content)
    for n in range(5):
        await app.phone().post("/session", {**SAID, "code": f"AAAA-{n:04}"}, status=404)
    code = await code_of(harness)
    assert await app.phone().post("/session", {**SAID, "code": code}, status=429) == SLOW
    now[0] += limits.WRONG_CODES_SECONDS
    await app.phone().sign_up(code=code)


# ---- a request that takes its time


async def test_a_code_is_checked_against_the_moment_it_has_come(harness):
    app = App(harness)
    await make_learner(harness.pool, harness.content)

    async def slowly() -> Any:
        yield b'{"ui": "ru", "zone": "UTC", '
        harness.clock.advance(HOUR)
        code = await code_of(harness)
        harness.clock.advance(timedelta(minutes=11))
        yield f'"code": "{code}"}}'.encode()

    answer = await app.phone().send("POST", "/session", content=slowly())
    assert (answer.status_code, answer.json()) == (404, {"error": "code"})


async def test_what_he_does_is_done_at_the_moment_it_has_come(harness):
    phone = await signed_in(harness)
    question = await phone.next()

    async def slowly() -> Any:
        yield b'{"option": '
        harness.clock.advance(timedelta(minutes=5))
        yield b"0}"

    answer = await phone.send("POST", f"/questions/{question['serial']}/answer", content=slowly())
    assert answer.status_code == 200
    [row] = await fetch(harness, "select answered_at from coach.sent")
    assert row["answered_at"] == T0 + timedelta(minutes=5)


@pytest.mark.parametrize("known", [False, True])
async def test_a_body_that_does_not_come_is_given_up(harness, monkeypatch, known):
    monkeypatch.setattr(front, "_BODY_SECONDS", 0.05)
    phone = await signed_in(harness) if known else App(harness).phone()

    async def never() -> Any:
        yield b"{"
        await asyncio.Event().wait()

    async with asyncio.timeout(5):
        answer = await phone.send("POST", "/act" if known else "/session", content=never())
    assert (answer.status_code, answer.json()) == (408, {"error": "down"})
    assert answer.headers["Connection"] == "close"  # what is still to come is not waited for


# ---- what is read and written for nothing


async def test_the_test_s_questions_are_read_once_in_a_request(harness, monkeypatch):
    phone = App(harness).phone()
    await phone.sign_up()
    await phone.put("/start/language", {"language": "en"})
    await phone.put("/start/interests", {"interests": ["general"]})
    read = calls_of(monkeypatch, placement, "placement_items")
    first = (await phone.post("/test"))["test"]
    assert len(read) == 1
    assert (await phone.post("/test"))["test"] == first and len(read) == 2
    await phone.post("/test/answer", {"run": first["run"], "n": 1, "option": 0})
    assert len(read) == 3


async def test_the_app_opened_again_within_the_hour_is_one_opening(harness):
    phone = await signed_in(harness)
    opened = "select at from coach.event where kind = 'app_open' order by id"
    for minutes in (0, 1, 30, 29):
        harness.clock.advance(timedelta(minutes=minutes))
        await phone.get("/home?open=1")
        await phone.get("/home")
    assert [row["at"] for row in await fetch(harness, opened)] == [T0, T0 + HOUR]


async def test_a_finished_day_asked_about_again_leaves_nothing_behind(harness):
    phone = await signed_in(harness)
    await phone.finish_day()
    logged = "select count(*) as n from coach.engine_call"
    [before] = await fetch(harness, logged)
    for _ in range(3):
        assert (await phone.post("/next"))["question"] is None
    assert await fetch(harness, logged) == [before]


async def test_deleting_an_account_makes_room_at_once(harness):
    app = App(harness, limit=1)
    phone = app.phone()
    await phone.sign_up()
    other: Phone = app.phone()
    assert not (await other.get("/hello"))["open"]
    await phone.ask("DELETE", "/me")
    assert (await other.get("/hello"))["open"]
    await other.sign_up()
