import asyncio
from dataclasses import dataclass
from datetime import timedelta

import psycopg
import pytest
from aiogram import Bot
from aiogram.methods import SendMessage

from coach.bot.sender import Sender
from coach.engine.notebook import Outcome
from coach.engine.session import next_request
from coach.flow import daily
from coach.flow.out import Screen, Send, Toast
from coach.render import texts_ru
from coach.store import outbox, stock
from coach.store.learners import learner_tx
from coach.store.outbox import OutboxRow
from tests.shell.conftest import T0, RecordingSession, make_learner

SEC, MIN, HOUR = timedelta(seconds=1), timedelta(minutes=1), timedelta(hours=1)
FORBIDDEN = {"ok": False, "error_code": 403, "description": "Forbidden: bot was blocked by the user"}
REFUSED = {"ok": False, "error_code": 400, "description": "Bad Request: chat not found"}
SERVER_ERROR = {"ok": False, "error_code": 500, "description": "Internal Server Error"}


@dataclass
class Telegram:
    session: RecordingSession
    bot: Bot
    sender: Sender

    def texts(self):
        return [(c.chat_id, c.text) for c in self.session.calls if isinstance(c, SendMessage)]


@pytest.fixture
def tg(pool):
    session, clock = RecordingSession(), [0.0]

    async def sleep(seconds):
        clock[0] += seconds

    sender = Sender(pool, clock=lambda: T0, audio_url=None, sleep=sleep, monotonic=lambda: clock[0])
    return Telegram(session, Bot("123456:TEST", session=session), sender)


async def learners(pool, content, n):
    return [await make_learner(pool, content, tg_user_id=1001 + i) for i in range(n)]


async def put(pool, learner_id, kind, *sends, serial=None, due_at=T0, expires_at=T0 + HOUR):
    async with pool.connection() as conn:
        await outbox.enqueue(
            conn, learner_id, kind, sends, learner_day=1, due_at=due_at, expires_at=expires_at, serial=serial
        )
        return (await (await conn.execute("select max(id) as id from coach.outbox")).fetchone())["id"]


async def row(pool, row_id):
    async with pool.connection() as conn:
        return await (await conn.execute("select * from coach.outbox where id = %s", (row_id,))).fetchone()


async def served(pool, contents, tg_user_id):
    """The serial of a question reserved for him at T0: a sent row with no message id."""
    async with learner_tx(pool, contents, tg_user_id, T0) as tx:
        _, sent = await daily.reserve_open(tx, "next_request", lambda nb: next_request(nb, tx.content.tmap))
    return sent.serial


@pytest.mark.parametrize("kind, priority", [("question", 1), ("notice", 2), ("reminder", 3)])
async def test_the_priority_comes_from_the_kind(pool, content, kind, priority):
    (lr,) = await learners(pool, content, 1)
    assert (await row(pool, await put(pool, lr.id, kind, Send(Screen("x")))))["priority"] == priority


async def test_an_unknown_kind_is_refused(pool, content):
    (lr,) = await learners(pool, content, 1)
    with pytest.raises(ValueError):
        await put(pool, lr.id, "chat", Send(Screen("x")))


async def test_claim_takes_due_rows_by_priority_then_due_time(pool, content):
    a, b, c, d, e = await learners(pool, content, 5)
    await put(pool, a.id, "reminder", Send(Screen("a")), due_at=T0 - 10 * MIN)
    await put(pool, b.id, "notice", Send(Screen("b")), due_at=T0 - 5 * MIN)
    await put(pool, c.id, "question", Send(Screen("c")), due_at=T0)
    rd = await put(pool, d.id, "question", Send(Screen("d"), sent_serial=4), serial=4, due_at=T0 - MIN)
    await put(pool, e.id, "question", Send(Screen("e")), due_at=T0 + SEC)  # not due yet
    rows = await outbox.claim(pool, T0)
    assert [r.learner_id for r in rows] == [d.id, c.id, b.id, a.id]
    assert rows[0] == OutboxRow(
        id=rd,
        learner_id=d.id,
        chat_id=d.chat_id,
        kind="question",
        sends=(Send(Screen("d"), sent_serial=4),),
        serial=4,
        attempts=1,
    )
    assert (await row(pool, rd))["claimed_at"] == T0


async def test_his_later_row_waits_until_his_earlier_row_is_sent(pool, content):
    (lr,) = await learners(pool, content, 1)
    first = await put(pool, lr.id, "notice", Send(Screen("1")))
    second = await put(pool, lr.id, "question", Send(Screen("2")))  # a higher priority never overtakes his older row
    assert [r.id for r in await outbox.claim(pool, T0)] == [first]
    await outbox.done(pool, first, T0)
    assert [r.id for r in await outbox.claim(pool, T0)] == [second]


async def test_a_row_that_must_not_go_never_holds_back_his_newer_row(pool, content):
    (lr,) = await learners(pool, content, 1)
    stale = await put(pool, lr.id, "reminder", Send(Screen("r")), due_at=T0 - HOUR, expires_at=T0)  # yesterday's
    question = await put(pool, lr.id, "question", Send(Screen("q")))
    assert [r.id for r in await outbox.claim(pool, T0)] == [question]
    got = await row(pool, stale)
    assert (got["sent_at"], got["last_error"]) == (T0, "dropped")


async def test_concurrent_claims_take_disjoint_rows(pool, content):
    ids = {await put(pool, lr.id, "question", Send(Screen("q"))) for lr in await learners(pool, content, 6)}
    a, b = await asyncio.gather(outbox.claim(pool, T0, limit=4), outbox.claim(pool, T0, limit=4))
    got_a, got_b = {r.id for r in a}, {r.id for r in b}
    assert (got_a | got_b, got_a & got_b, len(a) + len(b)) == (ids, set(), 6)


async def test_a_row_locked_elsewhere_is_skipped_not_waited_for(pool, content):
    a, b = await learners(pool, content, 2)
    ra = await put(pool, a.id, "question", Send(Screen("a")))
    rb = await put(pool, b.id, "question", Send(Screen("b")))
    async with pool.connection() as conn, conn.transaction():
        await conn.execute("select id from coach.outbox where id = %s for update", (ra,))
        rows = await asyncio.wait_for(outbox.claim(pool, T0), timeout=10)  # a guard against hanging, not a wait
    assert [r.id for r in rows] == [rb]


@pytest.mark.parametrize("later, again", [(MIN, False), (2 * MIN, False), (2 * MIN + SEC, True)])
async def test_a_claimed_row_not_sent_comes_back_after_two_minutes(pool, content, later, again):
    (lr,) = await learners(pool, content, 1)
    rid = await put(pool, lr.id, "question", Send(Screen("q")))
    await outbox.claim(pool, T0)
    assert [(r.id, r.attempts) for r in await outbox.claim(pool, T0 + later)] == ([(rid, 2)] if again else [])


async def test_failed_keeps_the_error_and_the_row_waits_its_two_minutes(pool, content):
    (lr,) = await learners(pool, content, 1)
    rid = await put(pool, lr.id, "question", Send(Screen("q")))
    await outbox.claim(pool, T0)
    await outbox.failed(pool, rid, "TelegramServerError: 500")
    assert await outbox.claim(pool, T0 + MIN) == []
    assert [r.id for r in await outbox.claim(pool, T0 + 2 * MIN + SEC)] == [rid]
    assert (await row(pool, rid))["last_error"] == "TelegramServerError: 500"


async def test_rows_that_must_not_go_are_closed_as_dropped(pool, content, contents):
    old, answered, expired, live = await learners(pool, content, 4)
    blocked = await make_learner(pool, content, tg_user_id=1009, blocked_at=T0 - MIN)
    s_answered, s_expired, s_live = [await served(pool, contents, lr.tg_user_id) for lr in (answered, expired, live)]
    async with learner_tx(pool, contents, answered.tg_user_id, T0) as tx:
        assert await stock.mark_answered(tx, s_answered, 0, Outcome.RIGHT, False, None, None)
    async with learner_tx(pool, contents, expired.tg_user_id, T0) as tx:
        await stock.mark_expired(tx, s_expired)
    dropped = [
        await put(pool, old.id, "notice", Send(Screen("x")), expires_at=T0),  # expires at this very instant
        await put(pool, blocked.id, "reminder", Send(Screen("x"))),
        await put(pool, answered.id, "question", Send(Screen("x"), sent_serial=s_answered), serial=s_answered),
        await put(pool, expired.id, "question", Send(Screen("x"), sent_serial=s_expired), serial=s_expired),
    ]
    kept = await put(pool, live.id, "question", Send(Screen("q"), sent_serial=s_live), serial=s_live)
    assert [r.id for r in await outbox.claim(pool, T0)] == [kept]
    for rid in dropped:
        got = await row(pool, rid)
        assert (got["sent_at"], got["last_error"]) == (T0, "dropped")


async def test_pending_serial_sees_his_unsent_rows_only(pool, content, contents):
    a, b = await learners(pool, content, 2)
    rid = await put(pool, a.id, "question", Send(Screen("q"), sent_serial=7), serial=7)
    await put(pool, b.id, "question", Send(Screen("q"), sent_serial=8), serial=8)
    async with learner_tx(pool, contents, a.tg_user_id, T0) as tx:
        assert (await outbox.pending_serial(tx, 7), await outbox.pending_serial(tx, 8)) == (True, False)
    await outbox.done(pool, rid, T0)
    async with learner_tx(pool, contents, a.tg_user_id, T0) as tx:
        assert await outbox.pending_serial(tx, 7) is False


@pytest.mark.parametrize("resend", [False, True])
async def test_next_on_a_question_still_in_the_outbox_is_one_moment(pool, content, contents, resend):
    (lr,) = await learners(pool, content, 1)
    serial = await served(pool, contents, lr.tg_user_id)
    await put(pool, lr.id, "question", Send(Screen("q"), sent_serial=serial), serial=serial)
    now = T0 + 5 * MIN  # over 30 s old and no message id: without the outbox check it would go a second time
    async with learner_tx(pool, contents, lr.tg_user_id, now) as tx:
        assert await daily.serve_next(tx, now, resend=resend) == [Toast(texts_ru.TOAST_ONE_MOMENT)]


async def test_next_sends_the_question_again_once_its_outbox_row_is_closed(pool, content, contents):
    (lr,) = await learners(pool, content, 1)
    serial = await served(pool, contents, lr.tg_user_id)
    rid = await put(pool, lr.id, "question", Send(Screen("q"), sent_serial=serial), serial=serial)
    await outbox.done(pool, rid, T0)
    now = T0 + 5 * MIN
    async with learner_tx(pool, contents, lr.tg_user_id, now) as tx:
        outs = await daily.serve_next(tx, now)
    assert serial in [o.sent_serial for o in outs if isinstance(o, Send)]


async def test_drain_sends_a_rows_messages_in_order_and_records_them(pool, content, contents, tg):
    (lr,) = await learners(pool, content, 1)
    serial = await served(pool, contents, lr.tg_user_id)
    rid = await put(
        pool,
        lr.id,
        "question",
        Send(Screen("card")),
        Send(Screen("question"), sent_serial=serial),
        Send(Screen("offer"), marks={"offer_day": 1}),
        serial=serial,
    )
    assert await outbox.drain_once(pool, tg.bot, tg.sender, T0) == 1
    assert tg.texts() == [(lr.chat_id, "card"), (lr.chat_id, "question"), (lr.chat_id, "offer")]
    async with pool.connection() as conn:
        sent = await (
            await conn.execute(
                "select message_id from coach.sent where learner_id = %s and serial = %s", (lr.id, serial)
            )
        ).fetchone()
        learner = await (await conn.execute("select offer_day from coach.learner where id = %s", (lr.id,))).fetchone()
    assert (sent["message_id"], learner["offer_day"], (await row(pool, rid))["sent_at"]) == (2, 1, T0)
    assert await outbox.drain_once(pool, tg.bot, tg.sender, T0 + 3 * MIN) == 0


async def test_a_failed_row_holds_back_that_learners_later_rows(pool, content, tg):
    a, b = await learners(pool, content, 2)
    first = await put(pool, a.id, "question", Send(Screen("a1")), due_at=T0 - MIN)
    await put(pool, a.id, "notice", Send(Screen("a2")), due_at=T0 - MIN)
    await put(pool, b.id, "question", Send(Screen("b1")))
    tg.session.fail("sendMessage", 500, SERVER_ERROR)
    assert await outbox.drain_once(pool, tg.bot, tg.sender, T0) == 1  # a1 fails, b1 goes
    assert (await row(pool, first))["last_error"] is not None
    assert await outbox.drain_once(pool, tg.bot, tg.sender, T0 + MIN) == 0  # a1 waits, a2 waits behind it
    assert await outbox.drain_once(pool, tg.bot, tg.sender, T0 + 2 * MIN + SEC) == 1
    assert await outbox.drain_once(pool, tg.bot, tg.sender, T0 + 2 * MIN + 2 * SEC) == 1
    assert [text for _, text in tg.texts()] == ["a1", "b1", "a1", "a2"]


async def test_a_learner_who_blocked_the_bot_is_not_sent_the_row_again(pool, content, tg):
    (lr,) = await learners(pool, content, 1)
    rid = await put(pool, lr.id, "question", Send(Screen("q")))
    tg.session.fail("sendMessage", 403, FORBIDDEN)
    assert await outbox.drain_once(pool, tg.bot, tg.sender, T0) == 0
    assert await outbox.drain_once(pool, tg.bot, tg.sender, T0 + 3 * MIN) == 0
    got = await row(pool, rid)
    assert (got["sent_at"], got["last_error"], len(tg.texts())) == (T0 + 3 * MIN, "dropped", 1)


async def test_the_drain_delivers_in_the_background(pool, content, tg, monkeypatch):
    # §20: replies ahead of notifications (Task 19's background deliveries leave part of each second to replies)
    (lr,) = await learners(pool, content, 1)
    await put(pool, lr.id, "notice", Send(Screen("n")))
    seen = []
    deliver = tg.sender.deliver_counting

    async def spy(*args, **kwargs):
        seen.append(kwargs.get("background", False))
        return await deliver(*args, **kwargs)

    monkeypatch.setattr(tg.sender, "deliver_counting", spy)
    assert await outbox.drain_once(pool, tg.bot, tg.sender, T0) == 1
    assert seen == [True]


async def test_the_harness_drains_at_its_clock(harness):
    lr = await make_learner(harness.pool, harness.content, tg_user_id=1001, chat_id=1001)
    await put(harness.pool, lr.id, "notice", Send(Screen("hello")))
    assert await harness.drain() == 1
    assert harness.last(1001).text == "hello"


async def delivered(pool):
    async with pool.connection() as conn:
        query = "select learner_id, at, data from coach.event where kind = 'delivered' order by id"
        rows = await (await conn.execute(query)).fetchall()
    return [(r["learner_id"], r["at"], r["data"]) for r in rows]


async def test_each_delivered_row_is_one_event_of_its_learner(pool, content, tg):
    a, b, c = await learners(pool, content, 3)
    first = await put(pool, a.id, "question", Send(Screen("1")), Send(Screen("2")))
    await put(pool, b.id, "notice", Send(Screen("3")))
    await put(pool, c.id, "reminder", Send(Screen("4")))
    assert await outbox.drain_once(pool, tg.bot, tg.sender, T0) == 3
    told = [(a.id, T0, {"what": "question"}), (b.id, T0, {"what": "notice"}), (c.id, T0, {"what": "reminder"})]
    assert await delivered(pool) == told
    await outbox.done(pool, first, T0 + MIN)  # closed again, as after a delivery that took over two minutes
    assert await delivered(pool) == told and (await row(pool, first))["sent_at"] == T0


async def test_a_dropped_a_failed_and_a_blocked_row_are_no_event(pool, content, tg):
    a, b, c = await learners(pool, content, 3)
    late = await put(pool, a.id, "notice", Send(Screen("late")), expires_at=T0)
    await put(pool, b.id, "question", Send(Screen("fails")))
    await put(pool, c.id, "notice", Send(Screen("blocked")))
    tg.session.fail("sendMessage", 500, SERVER_ERROR)
    tg.session.fail("sendMessage", 403, FORBIDDEN)
    assert await outbox.drain_once(pool, tg.bot, tg.sender, T0) == 0
    assert (await row(pool, late))["last_error"] == "dropped" and await delivered(pool) == []
    assert await outbox.drain_once(pool, tg.bot, tg.sender, T0 + 3 * MIN) == 1  # the failed one goes, late but once
    assert await delivered(pool) == [(b.id, T0 + 3 * MIN, {"what": "question"})]


@pytest.mark.parametrize("texts, events", [(["1"], 0), (["1", "2"], 1)])
async def test_a_row_is_an_event_only_when_telegram_took_a_message_of_it(pool, content, tg, texts, events):
    (lr,) = await learners(pool, content, 1)
    rid = await put(pool, lr.id, "notice", *(Send(Screen(text)) for text in texts))
    tg.session.fail("sendMessage", 400, REFUSED)  # the first message
    assert await outbox.drain_once(pool, tg.bot, tg.sender, T0) == 1
    got = await row(pool, rid)
    assert (got["sent_at"], got["last_error"]) == (T0, None)
    assert await delivered(pool) == [(lr.id, T0, {"what": "notice"})] * events
    assert await outbox.drain_once(pool, tg.bot, tg.sender, T0 + 3 * MIN) == 0
    assert len(tg.texts()) == len(texts)  # none was tried again


@pytest.mark.parametrize("deleted", [True, False])
async def test_closing_a_row_waits_for_his_deletion_holding_nothing_it_needs(pool, content, deleted):
    (lr,) = await learners(pool, content, 1)
    rid = await put(pool, lr.id, "notice", Send(Screen("x")))
    async with pool.connection() as conn, conn.transaction() as tx:
        await conn.execute("select id from coach.learner where id = %s for update", (lr.id,))
        closing = asyncio.create_task(outbox.done(pool, rid, T0))
        for _ in range(1000):  # each poll is a database round trip; no sleeping
            async with pool.connection() as other:
                query = "select count(*) as n from pg_locks where not granted"
                if (await (await other.execute(query)).fetchone())["n"]:
                    break
        else:
            raise AssertionError("closing never waited for the learner's row")
        await conn.execute("set local lock_timeout = '2s'")
        await conn.execute("delete from coach.learner where id = %s", (lr.id,))  # its cascade needs the outbox row
        if not deleted:
            raise psycopg.Rollback(tx)
    await asyncio.wait_for(closing, 10)
    assert await delivered(pool) == ([] if deleted else [(lr.id, T0, {"what": "notice"})])


async def test_the_drain_waits_longer_after_a_pass_that_sent_nothing():
    # the queue is empty most of the day and every pass asks the database: an empty pass is followed by the long wait
    passes = iter([0, 2, 1, RuntimeError("the database is away"), 0])
    waits: list[float] = []

    async def step() -> int:
        got = next(passes)
        if isinstance(got, Exception):
            raise got
        return got

    async def sleep(seconds: float) -> None:
        waits.append(seconds)
        if len(waits) == 6:
            raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await outbox.drain_forever(step, lambda: (1.0, 5.0), sleep=sleep)
    # the first pass soon after the start, then by what the pass before it sent; a pass that failed counts as empty
    assert waits == [1.0, 5.0, 1.0, 1.0, 5.0, 5.0]
