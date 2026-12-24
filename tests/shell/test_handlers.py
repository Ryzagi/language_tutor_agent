import asyncio
from datetime import timedelta

import pytest
from aiogram.exceptions import TelegramServerError
from aiogram.methods import AnswerCallbackQuery, EditMessageText, SendMessage

from coach.flow import daily
from coach.flow.days import Catchup
from coach.flow.out import Toast
from coach.render import texts_ru
from coach.render.callbacks import Ans, Later, Next, Rule
from coach.store.learners import NewLearner, learner_tx
from tests.shell.conftest import T0, make_learner

UID = 1001


async def one(pool, sql: str, *args: object) -> object:
    async with pool.connection() as conn:
        row = await (await conn.execute(sql, args)).fetchone()
    return next(iter(row.values()))


async def kinds(pool) -> list[str]:
    async with pool.connection() as conn:
        rows = await (
            await conn.execute(
                "select kind from coach.event where kind in ('blocked', 'unblocked', 'returned') order by id"
            )
        ).fetchall()
    return [r["kind"] for r in rows]


def said(calls) -> list[tuple[type, str | None]]:
    return [(type(c), c.text) for c in calls]


async def test_a_tap_from_a_stranger_gets_press_start(harness):
    calls = await harness.tap(2002, Next().pack(), message_id=3)
    assert said(calls) == [(AnswerCallbackQuery, texts_ru.TOAST_PRESS_START)]
    assert await one(harness.pool, "select count(*) from coach.learner") == 0


async def test_a_message_from_a_stranger_gets_press_start(harness):
    assert said(await harness.say(2002, "/today")) == [(SendMessage, texts_ru.REPLY_PRESS_START)]


@pytest.mark.parametrize("data", [Next().pack(), Later().pack()])
async def test_next_or_later_with_no_notebook_is_an_old_button(harness, data):
    # a row with no notebook: he deleted his data, pressed /start, then tapped an old message
    async with learner_tx(harness.pool, harness.contents, UID, T0, create=NewLearner(chat_id=UID, language_code="ru")):
        pass
    calls = await harness.tap(UID, data, message_id=3)
    assert said(calls) == [(AnswerCallbackQuery, texts_ru.TOAST_OLD_BUTTON)]


@pytest.mark.parametrize("data", ["zz:1", "a:x:1", "a:1"])  # unknown prefix; Ans that does not parse
async def test_an_unknown_or_malformed_tap_gets_the_old_button_toast(harness, data):
    await make_learner(harness.pool, harness.content)
    calls = await harness.tap(UID, data, message_id=3)
    assert said(calls) == [(AnswerCallbackQuery, texts_ru.TOAST_OLD_BUTTON)]


@pytest.mark.parametrize(
    "data, flow, args",
    [
        (Ans(s=4, o=2).pack(), "answer", (4, 2, 77)),
        (Next().pack(), "serve_next", ()),
        (Later().pack(), "later", ()),
        (Rule(s=4).pack(), "rule", (4,)),
    ],
)
async def test_each_button_reaches_its_flow_after_enter(harness, monkeypatch, data, flow, args):
    await make_learner(harness.pool, harness.content)
    seen = []

    async def stub(tx, now, *rest, **kwargs):
        seen.append((tx.catchup, now, rest, kwargs.get("resend", False)))
        return [Toast(texts_ru.TOAST_ONE_MOMENT)]

    monkeypatch.setattr(daily, flow, stub)
    calls = await harness.tap(UID, data, message_id=77)
    assert seen == [(Catchup(days=0, was_quiet=False), T0, args, False)]  # enter ran first, in the same transaction
    assert said(calls) == [(AnswerCallbackQuery, texts_ru.TOAST_ONE_MOMENT)]


async def test_today_serves_with_resend(harness, monkeypatch):
    await make_learner(harness.pool, harness.content)
    seen = []

    async def stub(tx, now, *rest, **kwargs):
        seen.append((tx.catchup, now, rest, kwargs.get("resend", False)))
        return [Toast(texts_ru.TOAST_ONE_MOMENT)]

    monkeypatch.setattr(daily, "serve_next", stub)
    calls = await harness.say(UID, "/today")
    assert seen == [(Catchup(days=0, was_quiet=False), T0, (), True)]
    assert said(calls) == [(SendMessage, texts_ru.TOAST_ONE_MOMENT)]  # no tap: the toast goes as a message


@pytest.mark.parametrize("text", ["how do I say this?", "/nosuchcommand"])
async def test_typed_text_gets_the_use_buttons_reply(harness, text):
    await make_learner(harness.pool, harness.content)
    assert said(await harness.say(UID, text)) == [(SendMessage, texts_ru.REPLY_USE_BUTTONS)]


async def test_only_private_chats_are_served(harness):
    await make_learner(harness.pool, harness.content)
    group = {"id": -100123, "type": "group", "title": "Study group"}
    user = {"id": UID, "is_bot": False, "first_name": "Learner"}
    message = {
        "message_id": 9,
        "date": int(T0.timestamp()),
        "chat": group,
        "from": user,
        "text": "/today",
        "entities": [{"type": "bot_command", "offset": 0, "length": 6}],
    }
    assert await harness.feed({"message": message}) == []
    query = {"id": "g1", "from": user, "chat_instance": "g", "data": Next().pack(), "message": message}
    assert said(await harness.feed({"callback_query": query})) == [(AnswerCallbackQuery, texts_ru.TOAST_OLD_BUTTON)]


async def test_a_failing_handler_rolls_back_and_still_answers_the_tap(harness, monkeypatch):
    await make_learner(harness.pool, harness.content)

    async def broken(*args: object, **kwargs: object) -> list[Toast]:
        raise RuntimeError("flow failed")

    monkeypatch.setattr(daily, "answer", broken)
    harness.clock.advance(timedelta(days=1))  # enter crosses a boundary before the flow fails
    with pytest.raises(RuntimeError):
        await harness.tap(UID, Ans(s=1, o=0).pack(), message_id=7)
    assert said(harness.calls) == [(AnswerCallbackQuery, None)]  # answered, empty
    assert await one(harness.pool, "select day from coach.learner") == 1  # the transaction rolled back


async def test_two_taps_on_one_question_count_once(harness):
    # Review Focus "A doubled, redelivered or concurrent tap": two devices tap the same option at once.
    await make_learner(harness.pool, harness.content)
    await harness.say(UID, "/today")
    question = harness.last(UID)
    data = Ans(s=1, o=0).pack()
    assert data in question.buttons
    await asyncio.gather(*(harness.tap(UID, data, message_id=question.message_id) for _ in range(2)))
    answers = [c.text for c in harness.calls if isinstance(c, AnswerCallbackQuery)]
    assert sorted(answers, key=str) == sorted([None, texts_ru.TOAST_ALREADY_ANSWERED], key=str)
    edits = [c for c in harness.calls if isinstance(c, EditMessageText)]
    assert [e.message_id for e in edits] == [question.message_id] * 2  # both screens show the explanation
    assert await one(harness.pool, "select count(*) from coach.engine_call where name = 'record_answer'") == 1
    assert await one(harness.pool, "select count(*) from coach.sent where answered_at is not null") == 1


async def test_block_and_unblock_change_the_row_and_send_nothing(harness):
    # Review Focus "Silence, pause, block and return": my_chat_member never enters the day.
    await make_learner(harness.pool, harness.content)
    harness.clock.advance(timedelta(days=2))  # two boundaries are due; my_chat_member must not cross them
    assert await harness.member(UID, "kicked") == []
    assert await harness.member(UID, "kicked") == []  # redelivered
    assert await one(harness.pool, "select blocked_at from coach.learner") == harness.clock()
    assert await harness.member(UID, "member") == []
    assert await one(harness.pool, "select blocked_at from coach.learner") == harness.clock()  # enter clears it
    assert await kinds(harness.pool) == ["blocked", "unblocked"]
    assert await one(harness.pool, "select day from coach.learner") == 1
    assert await one(harness.pool, "select count(*) from coach.engine_call where name = 'begin_day'") == 0


async def test_the_first_message_after_unblocking_brings_welcome_back_and_one_question(harness):
    # Review Focus "Silence, pause, block and return": one welcome back and today's question once.
    await make_learner(harness.pool, harness.content)
    await harness.member(UID, "kicked")
    harness.clock.advance(timedelta(days=3))  # 21:40 Berlin on 7, 8 and 9 December pass: learner-day 4
    await harness.member(UID, "member")
    await harness.say(UID, "/today")
    shown = harness.chat(UID)
    questions = [s for s in shown if any(b.startswith("a:") for b in s.buttons)]
    assert len(shown) == 3 and questions == [shown[-1]]  # welcome back, his first theme's rule card, the question
    assert await one(harness.pool, "select learner_day from coach.sent") == 4
    assert await one(harness.pool, "select blocked_at from coach.learner") is None
    assert await kinds(harness.pool) == ["blocked", "unblocked", "returned"]


async def test_an_answer_committed_before_telegram_failed_counts_and_a_redelivery_shows_it(harness):
    # §20: work that touches only the database finishes before Telegram is answered; if sending then fails, Telegram
    # redelivers and the conditional update absorbs the repeat (Review Focus "state survives")
    await make_learner(harness.pool, harness.content)
    await harness.say(UID, "/today")
    question = harness.last(UID)
    data = next(b for b in question.buttons if b.startswith("a:"))
    harness.fail("editMessageText", 500, {"ok": False, "error_code": 500, "description": "Internal Server Error"})
    with pytest.raises(TelegramServerError):
        await harness.tap(UID, data, message_id=question.message_id)
    assert await one(harness.pool, "select count(*) from coach.sent where answered_at is not null") == 1
    calls = await harness.tap(UID, data, message_id=question.message_id)  # the redelivered update
    assert [type(c) for c in calls] == [AnswerCallbackQuery, EditMessageText]
    assert calls[0].text == texts_ru.TOAST_ALREADY_ANSWERED
    assert await one(harness.pool, "select count(*) from coach.engine_call where name = 'record_answer'") == 1
