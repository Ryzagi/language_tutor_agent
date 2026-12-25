"""The events forwarded to PostHog: what an event tells, the request, and what is sent, marked, retried and put off."""

import ast
import asyncio
import json
import re
from collections import Counter
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from uuid import UUID

import httpx2
import pytest
from psycopg.types.json import Jsonb

import coach.worker.main as worker_main
from coach.engine.levels import Level
from coach.engine.session import new_notebook
from coach.render import texts_en, texts_ru
from coach.render.callbacks import Ans, Misc, TestOut, Wd
from coach.settings import Settings
from coach.store import forward
from coach.store.taps import TAP
from coach.worker import posthog
from coach.worker.posthog_events import PROPERTIES, event_uuid
from coach.worker.tick import TickStats
from tests.shell.conftest import T0, TOKEN, Clock, make_learner

SRC = Path(__file__).resolve().parents[2] / "src" / "coach"
KEY, HOST = "phc_TESTtoken", "https://posthog.test"
SEC, MIN, HOUR, DAY = timedelta(seconds=1), timedelta(minutes=1), timedelta(hours=1), timedelta(days=1)


class FakePostHog:
    """PostHog behind httpx2's own client. It takes every event unless told otherwise: ``answers`` holds, for the next
    requests, a response, an error to raise, or the results of events by their place in the batch."""

    def __init__(self) -> None:
        self.requests: list[httpx2.Request] = []
        self.answers: list[httpx2.Response | Exception | dict[int, dict]] = []
        self.http = httpx2.AsyncClient(transport=httpx2.MockTransport(self._handle))

    def _handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        answer = self.answers.pop(0) if self.answers else {}
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, httpx2.Response):
            return answer
        batch = json.loads(request.content)["batch"]
        results = {each["uuid"]: answer.get(place, {"result": "ok"}) for place, each in enumerate(batch)}
        return httpx2.Response(200, json={"results": results})

    def batch(self, n: int = -1) -> list[dict]:
        return json.loads(self.requests[n].content)["batch"]


@pytest.fixture
def fake():
    return FakePostHog()


@pytest.fixture
def clock():
    return Clock(T0)


@pytest.fixture
def sender(pool, fake, clock):
    return posthog.Forwarder(pool, fake.http, KEY, HOST, clock, jitter=lambda: 0.0)


async def fetch(pool, query, *args):
    async with pool.connection() as conn:
        return await (await conn.execute(query, args or None)).fetchall()


async def add(pool, learner_id, kind="too_hard", at=T0, **data):
    query = "insert into coach.event (learner_id, at, kind, data) values (%s, %s, %s, %s) returning id"
    return (await fetch(pool, query, learner_id, at, kind, Jsonb(data)))[0]["id"]


async def add_many(pool, learner_id, count):
    query = "insert into coach.event (learner_id, at, kind) select %s, %s, 'too_hard' from generate_series(1, %s)"
    async with pool.connection() as conn:
        await conn.execute(query, (learner_id, T0, count))


async def waiting(pool):
    rows = await fetch(
        pool, "select id from coach.event where forwarded_at is null and learner_id is not null order by id"
    )
    return [row["id"] for row in rows]


def kinds(batch):
    return [each["event"] for each in batch]


# The request


async def test_the_request_is_exactly_the_documented_one(pool, content, fake, sender, clock):
    learner = await make_learner(
        pool,
        content,
        language_code="en-GB",
        interests=["custom", "tech", "general"],
        custom_interest="My secret hobby",
        nb=new_notebook(Level.B1, content.tmap),
    )
    at = datetime(2026, 12, 6, 23, 59, 59, 123456, tzinfo=UTC)
    first = await add(pool, learner.id, "tap", at, b="menu.plan")
    await add(pool, None, "founder_report", week="2026-W50")
    second = await add(pool, learner.id, "friend_added", friend_id=99887766, invited=True)
    third = await add(pool, learner.id, "nobody_listed_this", secret="x")
    clock.advance(DAY)
    await sender.run(clock())
    (request,) = fake.requests
    assert (request.method, str(request.url)) == ("POST", f"{HOST}/i/v1/analytics/events")
    headers = request.headers
    assert UUID(headers["PostHog-Request-Id"]).version == 4
    assert {
        name: headers[name]
        for name in (
            *("Authorization", "Content-Type", "User-Agent", "PostHog-Sdk-Info", "PostHog-Attempt"),
            "PostHog-Request-Timestamp",
        )
    } == {
        "Authorization": f"Bearer {KEY}",
        "Content-Type": "application/json",
        "User-Agent": "pocket-coach/1.0",
        "PostHog-Sdk-Info": "pocket-coach/1.0",
        "PostHog-Attempt": "1",
        "PostHog-Request-Timestamp": "2026-12-08T06:00:00.000000Z",
    }
    always = {
        "$geoip_disable": True,
        "$set": {
            "interface_language": "en",
            "explanation_language": "ru",
            "interests": ["general", "tech"],
            "own_topic": True,
            "internal": False,
            "level": "B1",
            "questions_per_day": 3,
        },
    }

    def expected(row_id, when, stamp, kind, **properties):
        return {
            "event": kind,
            "uuid": str(event_uuid(row_id, when)),
            "distinct_id": str(learner.analytics_id),
            "timestamp": stamp,
            "options": {"disable_skew_correction": True},
            "properties": {**properties, **always},
        }

    assert json.loads(request.content) == {
        "created_at": "2026-12-08T06:00:00.000000Z",
        "batch": [
            expected(first, at, "2026-12-06T23:59:59.123456Z", "tap", b="menu.plan"),
            expected(second, T0, "2026-12-07T06:00:00.000000Z", "friend_added", invited=True),
            expected(third, T0, "2026-12-07T06:00:00.000000Z", "nobody_listed_this"),
        ],
    }
    assert await waiting(pool) == []
    marks = await fetch(pool, "select learner_id, forwarded_at from coach.event order by id")
    assert [row["forwarded_at"] for row in marks] == [clock(), None, clock(), clock()]  # the marker of no learner stays


async def test_no_id_and_nothing_typed_is_anywhere_in_a_request(pool, content, fake, sender):
    ids = {"tg_user_id": 7315550001, "chat_id": 7315550002}
    async with pool.connection() as conn:
        await conn.execute("alter table coach.learner alter column id restart with 7315550003")
    learner = await make_learner(
        pool,
        content,
        **ids,
        name="Anatoly",
        invite_code="INVITEcode9",
        zone="Asia/Vladivostok",
        custom_interest="sekretnaya tema",
        interests=["custom", "typed interest"],
        language_code="pt-br",
        local_time=time(7, 35),
    )
    assert learner.id == 7315550003
    planted = {"friend_id": 7315550004, "friend_ids": [7315550005], "inviter_id": 7315550006, "serial": 7315550007}
    typed = {"text": "sekretnaya tema", "name": "Anatoly", "zone": "Asia/Vladivostok", "code": "INVITEcode9"}
    for kind, listed in PROPERTIES.items():  # each listed property holding something typed, beside the planted ones
        data = {**dict.fromkeys(listed, "sekretnaya tema"), **planted, **typed}
        await fetch(
            pool,
            "insert into coach.event (learner_id, at, kind, data) values (%s, %s, %s, %s) returning id",
            *(learner.id, T0, kind, Jsonb(data)),
        )
    await sender.run(T0)
    sent = fake.requests[0].content.decode() + repr(fake.requests[0].headers)
    assert kinds(fake.batch()) == list(PROPERTIES)
    for secret in ("731555", "Anatoly", "INVITEcode9", "Vladivostok", "sekretnaya", "typed interest", "pt-br", "07:35"):
        assert secret not in sent, secret


async def test_a_learner_without_a_notebook_is_sent_without_a_level(pool, content, fake, sender):
    learner = await make_learner(pool, content, onboarding_step="level", interests=[])
    async with pool.connection() as conn:
        await conn.execute("delete from coach.notebook")
    await add(pool, learner.id, "signup", language_code="de")
    await sender.run(T0)
    assert fake.batch()[0]["properties"] == {
        "$geoip_disable": True,
        "$set": {
            "interface_language": "ru",
            "explanation_language": "ru",
            "interests": [],
            "own_topic": False,
            "internal": False,
        },
    }


def test_the_uuid_is_the_rows_own_at_every_attempt():
    first = event_uuid(1, T0)
    assert first == event_uuid(1, T0) and first.version == 7 and first.variant == "specified in RFC 4122"
    assert first.int >> 80 == int(T0.timestamp() * 1000)
    assert len({event_uuid(n, T0) for n in range(5000)}) == 5000


async def test_forged_button_data_reaches_no_request(harness, fake):
    """Data no button of the bot carries, as a changed Telegram client may send it, through the real dispatcher."""
    learner = await make_learner(harness.pool, harness.content)
    async with harness.pool.connection() as conn:
        insert = (
            "insert into coach.word (learner_id, word, translation, added_at, due_day)"
            " values (%s, 'tank', 'танк', %s, 1) returning id"
        )
        word = (await (await conn.execute(insert, (learner.id, T0))).fetchone())["id"]
    phone, name = "79161234567", "Ivan_Petrov"
    for data in (f"t:{phone}:0", f"t:{name}:0", f"t:{phone}:1", f"p:{name}:1", f"pf:rep:{name}", f"pf:lvl:{name}"):
        await harness.tap(1001, data, message_id=1)
    for data in (f"o:language:{name}", f"mn:lang-{name}", f"x:{name}:{phone}", f"q:{name}:1", f"zz:{phone}", phone):
        await harness.tap(1001, data, message_id=1)
    await harness.tap(1001, Wd(k="know", w=word, d=1, i=int(phone), n=1, y=int(phone)).pack(), message_id=1)
    await harness.say(1001, f"/start {name}")
    await harness.say(1001, f"/start ref_{name}")
    await harness.say(1001, f"/{name}")
    offers = await fetch(harness.pool, "select data from coach.event where kind = 'offer_answer'")
    assert offers == []  # nothing is recorded for a theme there is not
    theme = harness.content.tmap.at(Level.B1)[1].id
    await harness.tap(1001, TestOut(th=theme, v=0).pack(), message_id=1)
    await posthog.Forwarder(harness.pool, fake.http, KEY, HOST, harness.clock).run(T0)
    body = "".join(request.content.decode() for request in fake.requests)
    assert phone not in body and name not in body
    sent = {each["event"]: each["properties"] for each in fake.batch()}
    assert "words_review" in sent and "known" not in sent["words_review"] and "reviewed" not in sent["words_review"]
    assert (sent["offer_answer"]["theme_id"], sent["offer_answer"]["accept"]) == (theme, False)


async def test_a_stored_theme_id_that_is_no_theme_is_left_out_and_the_event_goes(pool, content, fake, sender):
    learner = await make_learner(pool, content)
    known, retired = (theme.id for theme in content.tmap.at(Level.B1)[:2])
    async with pool.connection() as conn:
        await conn.execute("update coach.theme set retired = true, ord = null where id = %s", (retired,))
    carrying = sorted(kind for kind, names in PROPERTIES.items() if "theme_id" in names)
    assert carrying == ["answer", "offer", "offer_answer", "pass_choice", "theme_passed"]
    for kind in carrying:
        for theme_id in (known, retired, "Ivan_Petrov", 5):
            await add(pool, learner.id, kind, theme_id=theme_id)
    await sender.run(T0)
    assert [(each["event"], each["properties"].get("theme_id", "left out")) for each in fake.batch()] == [
        (kind, told) for kind in carrying for told in (known, retired, "left out", "left out")
    ]
    assert await waiting(pool) == []


async def test_the_theme_ids_are_read_once_a_run_and_not_when_nothing_waits(pool, content, sender, monkeypatch):
    learner = await make_learner(pool, content)
    real, reads = forward.theme_ids, []

    async def counted(pool_):
        reads.append(1)
        return await real(pool_)

    monkeypatch.setattr(forward, "theme_ids", counted)
    await sender.run(T0)
    assert reads == []
    await add_many(pool, learner.id, 500)
    await sender.run(T0)
    assert len(reads) == 1 and await waiting(pool) == []


# Every event the code records

WITHHELD = {  # recorded, and kept in the database on purpose
    ("ask", "serial"),
    ("friend_added", "friend_id"),
    ("friend_removed", "friend_id"),
    ("friends_nudged", "friend_ids"),
    ("gloss_served", "exercise_id"),
    ("gloss_served", "gloss"),
    ("invite_rewarded", "inviter_id"),
    ("placement_finished", "run_id"),
    ("report", "exercise_id"),
    ("report", "serial"),
    ("server_error", "skipped"),
    ("signup", "language_code"),
}
NEVER = re.compile(r"(^|_)(id|ids|serial|code|name|chat|zone|time|text|topic|gloss|question|option|word)$")


def recorded() -> set[tuple[str, str | None]]:
    """Each kind the code gives to ``.event(...)`` with each key of its data, and with None for the kind itself."""
    found: set[tuple[str, str | None]] = set()
    for path in SRC.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "event"):
                continue
            kind = node.args[0]
            name = TAP if isinstance(kind, ast.Name) and kind.id == "TAP" else getattr(kind, "value", None)
            assert isinstance(name, str), f"{path}:{node.lineno}: the kind is not written out"
            assert all(key.arg for key in node.keywords), f"{path}:{node.lineno}: the keys are not written out"
            found |= {(name, None), *((name, key.arg) for key in node.keywords)}
    return found


def test_every_kind_and_every_property_the_code_records_is_decided():
    # Six statements write events in SQL instead: "blocked" with "by", "delivered" with "what", a tap on an old
    # button, and without a learner the founder's marker and "server_error". A new one has to be looked at here.
    raw = sorted(
        path.name for path in SRC.rglob("*.py") if "insert into coach.event" in path.read_text(encoding="utf-8")
    )
    # learners.py: the writer behind tx.event, and "account_deleted", which has no data
    # announce.py: an admin's announcement, without a learner and not in SERVER_EVENTS, so it never leaves the database
    assert raw == ["announce.py", "learners.py", "numbers.py", "outbox.py", "sender.py", "server_errors.py", "taps.py"]
    found = recorded() | {("blocked", "by"), ("delivered", None), ("delivered", "what"), ("account_deleted", None)}
    found |= {("server_error", key) for key in (None, "logger", "func", "line", "type", "skipped")}
    assert {kind for kind, _ in found} == set(PROPERTIES)
    listed = {(kind, name) for kind, names in PROPERTIES.items() for name in names}
    assert {(kind, key) for kind, key in found if key is not None} == listed | WITHHELD
    assert not listed & WITHHELD


def test_no_listed_property_is_one_that_could_name_anybody():
    names = {name for listed in PROPERTIES.values() for name in listed}
    assert {name for name in names if NEVER.search(name)} == {"theme_id", "on_topic"}  # true or false


# Which events, and when


async def test_an_event_committed_late_with_a_smaller_id_is_still_sent(pool, content, fake, sender):
    learner = await make_learner(pool, content)
    async with pool.connection() as conn, conn.transaction():
        insert = "insert into coach.event (learner_id, at, kind) values (%s, %s, 'too_easy') returning id"
        slow = (await (await conn.execute(insert, (learner.id, T0))).fetchone())["id"]
        fast = await add(pool, learner.id)
        assert slow < fast
        await sender.run(T0)
        assert kinds(fake.batch()) == ["too_hard"]
    await sender.run(T0)
    assert kinds(fake.batch()) == ["too_easy"] and len(fake.requests) == 2
    await sender.run(T0)
    assert len(fake.requests) == 2 and await waiting(pool) == []


async def test_1500_waiting_events_take_two_loops_and_go_once_in_order(pool, content, fake, sender):
    learner = await make_learner(pool, content)
    await add_many(pool, learner.id, 1500)
    ids = await waiting(pool)
    await sender.run(T0)
    assert [len(fake.batch(n)) for n in range(len(fake.requests))] == [200] * 5
    assert await waiting(pool) == ids[1000:]
    await sender.run(T0)
    assert [len(fake.batch(n)) for n in range(5, len(fake.requests))] == [200, 200, 100]
    sent = [each["uuid"] for n in range(len(fake.requests)) for each in fake.batch(n)]
    assert sent == [str(event_uuid(each, T0)) for each in ids]
    assert len({request.headers["PostHog-Request-Id"] for request in fake.requests}) == 8


async def test_a_slow_run_starts_no_further_request(pool, content, fake, clock):
    learner = await make_learner(pool, content)
    await add_many(pool, learner.id, 1000)
    seconds = iter([0.0, 0.0, 9.0, 18.0])
    slow = posthog.Forwarder(pool, fake.http, KEY, HOST, clock, monotonic=lambda: next(seconds))
    await slow.run(T0)
    assert len(fake.requests) == 2


async def test_a_learner_deleted_between_two_loops_is_never_sent(pool, content, fake, sender, clock):
    stays = await make_learner(pool, content)
    goes = await make_learner(pool, content, tg_user_id=1002)
    for learner in (goes, stays):
        await add(pool, learner.id)
    fake.answers = [httpx2.Response(503)]
    await sender.run(clock())
    async with pool.connection() as conn:
        await conn.execute("delete from coach.learner where id = %s", (goes.id,))
    clock.advance(MIN)
    await sender.run(clock())
    assert [each["distinct_id"] for each in fake.batch()] == [str(stays.analytics_id)]
    assert await waiting(pool) == []


async def test_marking_waits_for_no_one_who_holds_an_event(pool, content, fake, sender):
    learner = await make_learner(pool, content)
    held, free = await add(pool, learner.id), await add(pool, learner.id)
    async with pool.connection() as conn, conn.transaction():
        await conn.execute("select id from coach.event where id = %s for update", (held,))
        await asyncio.wait_for(forward.mark(pool, [held, free], T0), 10)
    assert await waiting(pool) == [held]


# The events of the server, and the founder


async def test_a_server_event_goes_without_a_person_and_an_unlisted_one_never(pool, content, fake, sender, clock):
    learner = await make_learner(pool, content)
    ids = [
        await add(pool, None, "server_error", logger="a.b", func="run", line=7, type="ValueError", skipped=3, text="x"),
        await add(pool, learner.id),
        await add(pool, None, "account_deleted"),
    ]
    await add(pool, None, "founder_report", week="2026-W50")
    await add(pool, None, "tap", b="next")  # a learner's kind, but nobody's
    await sender.run(clock())
    first, his, third = fake.batch()
    assert first == {
        "event": "server_error",
        "uuid": str(event_uuid(ids[0], T0)),
        "distinct_id": "server",
        "timestamp": "2026-12-07T06:00:00.000000Z",
        "options": {"disable_skew_correction": True, "process_person_profile": False},
        "properties": {
            "logger": "a.b",
            "func": "run",
            "line": 7,
            "type": "ValueError",
            "$geoip_disable": True,
            "$process_person_profile": False,
        },
    }
    assert his["distinct_id"] == str(learner.analytics_id) and "$set" in his["properties"]
    assert third["event"] == "account_deleted"
    assert third["properties"] == {"$geoip_disable": True, "$process_person_profile": False}
    await sender.run(clock())
    assert len(fake.requests) == 1
    rows = await fetch(pool, "select kind from coach.event where forwarded_at is null order by id")
    assert [row["kind"] for row in rows] == ["founder_report", "tap"]
    async with pool.connection() as conn:
        assert (await forward.counts(conn, T0 + SEC, 7 * DAY)).waiting == 0


@pytest.mark.parametrize("server_first", [True, False])
async def test_neither_kind_holds_back_the_other(pool, content, fake, sender, server_first):
    learner = await make_learner(pool, content)
    for who in (None, learner.id) if server_first else (learner.id, None):
        async with pool.connection() as conn:
            await conn.execute(
                "insert into coach.event (learner_id, at, kind) select %s, %s, 'server_error'"
                " from generate_series(1, 700)",
                (who, T0),
            )
    await sender.run(T0)
    sent = Counter(each["distinct_id"] == "server" for n in range(5) for each in fake.batch(n))
    assert sent == {server_first: 700, not server_first: 300}
    await sender.run(T0)
    assert await fetch(pool, "select id from coach.event where forwarded_at is null") == []


async def test_a_failed_request_with_a_server_event_goes_again_under_the_same_uuid(pool, fake, sender, clock):
    await add(pool, None, "account_deleted")
    fake.answers = [httpx2.Response(503)]
    await sender.run(clock())
    clock.advance(MIN)
    await sender.run(clock())
    assert fake.batch(0) == fake.batch(1) and len(fake.requests) == 2


async def test_what_posthog_does_with_server_events_makes_no_new_ones_for_ever(pool, content, fake, sender, caplog):
    await add(pool, None, "server_error")
    fake.answers = [{0: {"result": "drop", "details": "events_over_quota"}}]
    await sender.run(T0)
    assert [r.levelname for r in caplog.records if "PostHog dropped" in r.message] == ["WARNING"]
    learner = await make_learner(pool, content)
    await add(pool, learner.id)
    fake.answers = [{0: {"result": "retry"}}]  # his event is stuck, and each try logs an error, a new event itself
    await sender.run(T0)
    await add(pool, None, "server_error")
    for _ in range(3):
        sender._clock.set(sender._not_before)
        fake.answers = [{0: {"result": "retry"}}, {}]
        await sender.run(sender._clock())
        await add(pool, None, "server_error")
    assert sender._failures == 4 and sender._not_before - sender._clock() == 8 * MIN


@pytest.mark.parametrize("admin, internal", [(7315550002, [True, False]), (None, [False, False])])
async def test_only_the_founders_own_account_is_internal(pool, content, fake, monkeypatch, admin, internal):
    monkeypatch.setattr(posthog, "open_client", lambda: fake.http)
    founder = await make_learner(pool, content, tg_user_id=7315550001, chat_id=7315550002)
    other = await make_learner(pool, content, tg_user_id=7315550002, chat_id=7315550003)  # his user id is no match
    for learner in (founder, other):
        await add(pool, learner.id)
    settings = Settings(
        bot_token=TOKEN, database_url=pool.conninfo, posthog_key=KEY, posthog_host=HOST, admin_chat_id=admin
    )
    await posthog.forwarder(settings, pool, lambda: T0).run(T0)
    assert [each["properties"]["$set"]["internal"] for each in fake.batch()] == internal
    assert "731555" not in fake.requests[0].content.decode()


# Failures


@pytest.mark.parametrize(
    "failure",
    [
        httpx2.Response(500),
        httpx2.Response(503, text="<html>a proxy</html>"),
        httpx2.Response(404),
        httpx2.Response(302, headers={"Location": "https://elsewhere.test/"}),
        httpx2.Response(200, json={"status": "Ok"}),
        httpx2.Response(200, text=""),
        httpx2.ConnectError("refused"),
        httpx2.ReadTimeout("slow"),
        RuntimeError(f"it quotes {KEY}"),
    ],
    ids=lambda failure: f"{type(failure).__name__}-{getattr(failure, 'status_code', '')}",
)
async def test_a_failed_request_marks_nothing_and_goes_again_with_the_same_ids(
    pool, content, fake, sender, clock, caplog, failure
):
    learner = await make_learner(pool, content)
    ids = [await add(pool, learner.id), await add(pool, learner.id)]
    fake.answers = [failure]
    await sender.run(clock())
    assert await waiting(pool) == ids and "events were not forwarded to PostHog" in caplog.text
    clock.advance(MIN - SEC)
    await sender.run(clock())
    assert len(fake.requests) == 1  # put off by a minute
    clock.advance(SEC)
    await sender.run(clock())
    first, second = fake.requests
    assert [each["uuid"] for each in fake.batch(0)] == [each["uuid"] for each in fake.batch(1)]
    assert first.headers["PostHog-Request-Id"] == second.headers["PostHog-Request-Id"]
    assert [each.headers["PostHog-Attempt"] for each in (first, second)] == ["1", "2"]
    assert second.headers["PostHog-Request-Timestamp"] == "2026-12-07T06:01:00.000000Z"
    assert await waiting(pool) == [] and KEY not in caplog.text


async def test_an_answer_that_never_ends_is_cut_off(pool, content, clock, monkeypatch):
    learner = await make_learner(pool, content)
    ids = [await add(pool, learner.id)]

    async def hang(request):
        await asyncio.sleep(3600)

    monkeypatch.setattr(posthog, "TIMEOUT_SECONDS", 0.05)
    http = httpx2.AsyncClient(transport=httpx2.MockTransport(hang))
    await asyncio.wait_for(posthog.Forwarder(pool, http, KEY, HOST, clock).run(T0), 10)
    assert await waiting(pool) == ids


async def test_the_wait_doubles_up_to_an_hour_and_starts_over_after_a_success(pool, content, fake, sender, clock):
    learner = await make_learner(pool, content)
    await add(pool, learner.id)
    fake.answers = [httpx2.Response(500)] * 8
    waits = []
    for _ in range(8):
        await sender.run(clock())
        waits.append(sender._not_before - clock())
        clock.set(sender._not_before)
    assert waits == [n * MIN for n in (1, 2, 4, 8, 16, 32, 60, 60)]
    await sender.run(clock())
    assert await waiting(pool) == []
    await add(pool, learner.id)
    fake.answers = [httpx2.Response(500)]
    await sender.run(clock())
    assert sender._not_before - clock() == MIN


@pytest.mark.parametrize(
    "value, wait",
    [("300", 5 * MIN), ("5", MIN), ("Mon, 07 Dec 2026 06:10:00 GMT", 10 * MIN), ("soon", MIN), ("9" * 30, DAY)],
)
async def test_a_retry_after_is_waited_for(pool, content, fake, sender, clock, value, wait):
    learner = await make_learner(pool, content)
    await add(pool, learner.id)
    fake.answers = [httpx2.Response(429, headers={"Retry-After": value})]
    await sender.run(clock())
    assert sender._not_before - clock() == wait


@pytest.mark.parametrize("status", [400, 401, 402, 413, 415])
async def test_a_status_no_retry_can_cure_sleeps_for_an_hour(pool, content, fake, sender, clock, caplog, status):
    learner = await make_learner(pool, content)
    ids = [await add(pool, learner.id)]
    fake.answers = [httpx2.Response(status, json={"error": "invalid_api_token", "error_description": "secret words"})]
    await sender.run(clock())
    assert f"status {status} invalid_api_token" in caplog.text and "secret words" not in caplog.text
    clock.advance(HOUR - SEC)
    await sender.run(clock())
    assert len(fake.requests) == 1 and await waiting(pool) == ids
    clock.advance(SEC)
    await sender.run(clock())
    assert len(fake.requests) == 2 and await waiting(pool) == []


async def test_the_results_event_by_event(pool, content, fake, sender, clock, caplog):
    learner = await make_learner(pool, content)
    ids = [await add(pool, learner.id) for _ in range(6)]
    fake.answers = [
        {
            1: {"result": "warning", "details": "person_processing_disabled"},
            2: {"result": "drop", "details": "events_over_quota"},
            3: {"result": "retry", "details": "not_persisted"},
            4: {"result": "something new"},  # to be treated as stored
            5: None,  # no result for it
        }
    ]
    await sender.run(clock())
    assert await waiting(pool) == [ids[3], ids[5]]
    assert "PostHog dropped 1 of 6 events: events_over_quota 1" in caplog.text
    assert "PostHog warned about 1 of 6 events: person_processing_disabled 1" in caplog.text
    late = await add(pool, learner.id)
    clock.advance(MIN)
    await sender.run(clock())
    uuids = [[each["uuid"] for each in fake.batch(n)] for n in (1, 2)]
    assert uuids == [[str(event_uuid(each, T0)) for each in some] for some in ((ids[3], ids[5]), (late,))]
    first, again, new = [
        (request.headers["PostHog-Request-Id"], request.headers["PostHog-Attempt"]) for request in fake.requests
    ]
    assert again == (first[0], "2") and new[1] == "1" and new[0] != first[0]
    assert await waiting(pool) == []


async def test_an_event_posthog_never_takes_does_not_hold_back_the_others(pool, content, fake, sender, clock):
    learner = await make_learner(pool, content)
    stuck = await add(pool, learner.id)
    retry = {0: {"result": "retry"}}
    fake.answers = [retry]
    await sender.run(clock())
    for _ in range(3):
        await add(pool, learner.id)
        fake.answers = [retry, {}]
        clock.advance(MIN)
        await sender.run(clock())
        assert await waiting(pool) == [stuck]


# In the worker


async def test_off_by_default_nothing_is_built_read_or_sent(pool, content, monkeypatch, caplog):
    learner = await make_learner(pool, content)
    ids = [await add(pool, learner.id)]

    async def never(*args, **kwargs):
        raise AssertionError("the waiting events were read")

    monkeypatch.setattr(forward, "_read", never)
    caplog.set_level("INFO")
    await worker_main.run(
        Settings(bot_token=TOKEN, database_url=pool.conninfo), clock=lambda: T0, sleep=asyncio.sleep, ticks=1
    )  # conftest.py fails the test when the client is built
    assert "forwarding events to PostHog is off: COACH_POSTHOG_KEY is not set" in caplog.text
    assert set(ids) <= set(await waiting(pool))


async def test_the_worker_forwards_after_each_tick_whatever_happens_and_closes_the_client(
    pool, content, fake, monkeypatch, caplog
):
    learner = await make_learner(pool, content)
    order = []

    async def tick(pool_, contents, now):
        order.append("tick")
        await add(pool, learner.id)
        if len(order) == 1:
            raise RuntimeError("boom")
        return TickStats(0, 0, 0, 0, 0, 0)

    async def no_sleep(seconds):
        order.append(len(fake.requests))

    monkeypatch.setattr(worker_main, "tick", tick)
    monkeypatch.setattr(posthog, "open_client", lambda: fake.http)
    fake.answers = [httpx2.Response(500)]
    caplog.set_level("INFO")
    settings = Settings(bot_token=TOKEN, database_url=pool.conninfo, posthog_key=KEY, posthog_host=HOST + "/")
    times = iter(T0 + n * MIN for n in range(100))
    await worker_main.run(settings, clock=lambda: next(times), sleep=no_sleep, ticks=5)
    assert order.count("tick") == 5 and await waiting(pool) == []
    assert str(fake.requests[0].url) == f"{HOST}/i/v1/analytics/events"
    assert f"forwarding events to PostHog is on, to {HOST}" in caplog.text and KEY not in caplog.text
    assert fake.http.is_closed


# The learner's side


async def test_an_answer_is_one_event_and_the_help_and_the_deletion_keep_their_word(harness):
    learner = await make_learner(harness.pool, harness.content)
    await harness.say(1001, "/today")
    question = harness.last(1001)
    serial = next(Ans.unpack(b).s for b in question.buttons if b.startswith("a:"))
    for _ in range(2):  # the same tap again is no second answer
        await harness.tap(1001, Ans(s=serial, o=9).pack(), message_id=question.message_id)
    (row,) = await fetch(harness.pool, "select learner_id, at, data from coach.event where kind = 'answer'")
    (sent,) = await fetch(
        harness.pool,
        "select e.theme_id, e.body ->> 'kind' as kind, s.purpose from coach.sent s"
        " join coach.exercise e on e.id = s.exercise_id where s.answered_at is not null",
    )
    assert set(row["data"]) == {"outcome", "level", "theme_id", "kind", "purpose"} == set(PROPERTIES["answer"])
    assert (row["learner_id"], row["at"]) == (learner.id, harness.clock())
    assert (row["data"]["outcome"], row["data"]["level"]) == ("dont_know", "B1")
    assert (row["data"]["theme_id"], row["data"]["purpose"]) == (sent["theme_id"], sent["purpose"])

    await harness.tap(1001, Misc(k="del", v="yes").pack(), message_id=question.message_id)
    assert await fetch(harness.pool, "select id from coach.learner") == []  # the row with his analytics_id
    left = await fetch(harness.pool, "select learner_id, kind, data from coach.event")  # none of those that waited
    assert left == [{"learner_id": None, "kind": "account_deleted", "data": {}}]
    await harness.say(1001, "/start")
    (new,) = await fetch(harness.pool, "select analytics_id from coach.learner")
    assert new["analytics_id"] != learner.analytics_id


def test_the_help_and_the_deletion_say_what_posthog_gets_and_keeps():
    assert (
        "<i>Чтобы бот становился лучше, твои нажатия кнопок, ответы и настройки (уровень, интересы, языки) записываются"
        " в сервис аналитики PostHog под случайным номером: без имени, без аккаунта в Telegram и без того, что ты"
        " пишешь. Туда же записывается, какие сообщения бот тебе прислал (вопрос, напоминание или уведомление), но не их"
        " текст.</i>\n\n"
    ) in texts_ru.HELP
    assert (
        "<i>To make the bot better, your button taps, answers and settings (level, interests, languages) are recorded in"
        " the analytics service PostHog under a random number: without your name, your Telegram account or anything you"
        " type. The kinds of messages the bot sent you (a question, a reminder or a notice) are recorded there too, but"
        " not their text.</i>\n\n"
    ) in texts_en.HELP
    assert texts_ru.DELETE_CONFIRM.endswith(
        "не указывают. Записи о нажатиях и ответах, которые уже ушли в сервис аналитики PostHog, останутся там под"
        " случайным номером, который больше не ведёт к тебе."
    )
    assert texts_en.DELETE_CONFIRM.endswith(
        "point to you. Records of your taps and answers that were already sent to the analytics service PostHog stay"
        " there under a random number that no longer leads to you."
    )
    for text in (texts_ru.HELP, texts_en.HELP):
        assert len(text) < 4096
    for text in (texts_en.HELP, texts_en.DELETE_CONFIRM):
        assert "—" not in text and "–" not in text


async def test_the_migrations_indexes(pool):
    rows = await fetch(pool, "select indexdef from pg_indexes where schemaname = 'coach' and tablename = 'event'")
    defs = " ".join(row["indexdef"] for row in rows)
    assert "event_learner ON coach.event USING btree (learner_id)" in defs
    assert "WHERE ((forwarded_at IS NULL) AND (learner_id IS NOT NULL))" in defs
    assert "WHERE ((forwarded_at IS NULL) AND (learner_id IS NULL))" in defs


def test_the_server_events_migration_only_adds_an_index():
    (path,) = (SRC.parents[1] / "supabase" / "migrations").glob("*_coach_server_events.sql")
    assert path.name == "20261223102000_coach_server_events.sql"
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line and not line.startswith("--")]
    assert [line.split()[0] for line in lines] == ["create", "revoke", "revoke"] and "create index" in lines[0]
