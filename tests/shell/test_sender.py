import pytest
from aiogram import Bot
from aiogram.exceptions import TelegramRetryAfter
from aiogram.methods import AnswerCallbackQuery, EditMessageText, SendMessage

from coach.bot.sender import Sender
from coach.engine.session import next_request
from coach.flow import daily
from coach.flow.out import BLUE, RED, Button, Edit, Screen, Send, Toast
from coach.render import texts_ru
from coach.store.learners import learner_tx
from tests.shell.conftest import T0, FakeTime, RecordingSession, make_learner

CHAT = 1001
TOO_OLD = {
    "ok": False,
    "error_code": 400,
    "description": "Bad Request: query is too old and response timeout expired or query ID is invalid",
}
NOT_MODIFIED = {
    "ok": False,
    "error_code": 400,
    "description": "Bad Request: message is not modified: specified new message content and reply "
    "markup are exactly the same as a current content and reply markup of the message",
}
NOT_FOUND = {"ok": False, "error_code": 400, "description": "Bad Request: message to edit not found"}
BLOCKED = {"ok": False, "error_code": 403, "description": "Forbidden: bot was blocked by the user"}
RETRY = {
    "ok": False,
    "error_code": 429,
    "description": "Too Many Requests: retry after 7",
    "parameters": {"retry_after": 7},
}


@pytest.fixture
def fake() -> FakeTime:
    return FakeTime()


@pytest.fixture
def session() -> RecordingSession:
    return RecordingSession()


@pytest.fixture
def bot(session: RecordingSession) -> Bot:
    return Bot("123456:TEST", session=session)


@pytest.fixture
def sender(pool, fake: FakeTime) -> Sender:
    return Sender(pool, clock=lambda: T0, audio_url=None, sleep=fake.sleep, monotonic=fake.monotonic)


def screen(text: str, *data: str) -> Screen:
    return Screen(text, tuple((Button(d, d),) for d in data))


async def served(pool, contents, content) -> tuple[int, int]:
    """A learner id and the serial of today's first question, reserved and not yet sent."""
    learner = await make_learner(pool, content)
    async with learner_tx(pool, contents, learner.tg_user_id, T0) as tx:
        assert tx is not None
        got = await daily.reserve_open(tx, "next_request", lambda nb: next_request(nb, tx.content.tmap))
    assert got is not None
    return learner.id, got[1].serial


async def row(pool, sql: str, *args: object) -> dict:
    async with pool.connection() as conn:
        return await (await conn.execute(sql, args)).fetchone()


async def test_the_tap_is_answered_first_then_the_messages_in_order(bot, session, sender, fake):
    outs = [Edit(5, screen("explained", "n")), Send(screen("next")), Toast(texts_ru.TOAST_ALREADY_ANSWERED)]
    assert await sender.deliver(bot, CHAT, 0, outs, callback_query_id="q1") is True
    answer, edit, send = session.calls  # the toast rides on the answer and is not sent as a message
    assert (type(answer), answer.callback_query_id, answer.text) == (
        AnswerCallbackQuery,
        "q1",
        texts_ru.TOAST_ALREADY_ANSWERED,
    )
    assert (type(edit), edit.chat_id, edit.message_id, edit.text, edit.parse_mode) == (
        EditMessageText,
        CHAT,
        5,
        "explained",
        "HTML",
    )
    assert [[b.callback_data for b in r] for r in edit.reply_markup.inline_keyboard] == [["n"]]
    assert (type(send), send.chat_id, send.text, send.parse_mode, send.reply_markup) == (
        SendMessage,
        CHAT,
        "next",
        "HTML",
        None,
    )
    assert fake.slept == []  # two messages; answering the tap takes no token


async def test_a_link_button_opens_its_url_and_sends_no_data(bot, session, sender):
    link = "https://t.me/share/url?url=https%3A%2F%2Ft.me%2Fbot"
    rows = ((Button("Share", url=link),), (Button("Next", "n"),))
    assert await sender.deliver(bot, CHAT, 0, [Send(Screen("friends", rows))]) is True
    [send] = session.calls
    [[share], [next_]] = send.reply_markup.inline_keyboard
    assert (share.text, share.url, share.callback_data) == ("Share", link, None)
    assert (next_.text, next_.url, next_.callback_data) == ("Next", None, "n")


async def test_a_button_goes_in_its_colour_and_any_other_names_none(bot, session, sender):
    rows = ((Button("Next", "n", colour=BLUE), Button("Rule", "r:1")), (Button("Delete", "x", colour=RED),))
    assert await sender.deliver(bot, CHAT, 0, [Send(Screen("card", rows))]) is True
    sent = session.calls[0].reply_markup.model_dump(exclude_none=True)["inline_keyboard"]
    assert [[b.get("style") for b in row] for row in sent] == [["primary", None], ["danger"]]  # Telegram's names


async def test_a_silent_send_goes_without_sound_and_any_other_as_before(bot, session, sender):
    sends = [Send(Screen("joined"), silent=True), Send(Screen("nudge"))]
    assert await sender.deliver(bot, CHAT, 0, sends, background=True) is True
    assert [(c.text, c.disable_notification) for c in session.calls] == [("joined", True), ("nudge", None)]


async def test_a_query_too_old_is_swallowed_and_the_edit_still_goes(bot, session, sender):
    session.fail("answerCallbackQuery", 400, TOO_OLD)  # a redelivered tap: Telegram refuses the old query
    assert await sender.deliver(bot, CHAT, 0, [Edit(5, screen("explained"))], callback_query_id="q1") is True
    assert [type(c) for c in session.calls] == [AnswerCallbackQuery, EditMessageText]
    assert session.calls[0].text is None  # no toast: an empty answer
    assert session.calls[1].reply_markup is None  # no rows: the edit drops the old keyboard


@pytest.mark.parametrize("body", [NOT_MODIFIED, NOT_FOUND])
async def test_a_refused_edit_is_skipped_and_the_rest_still_goes(bot, session, sender, body):
    session.fail("editMessageText", 400, body)
    assert await sender.deliver(bot, CHAT, 0, [Edit(5, screen("same")), Send(screen("next"))]) is True
    assert [type(c) for c in session.calls] == [EditMessageText, SendMessage]


async def test_a_toast_without_a_tap_is_sent_as_a_message(bot, session, sender):
    assert await sender.deliver(bot, CHAT, 0, [Toast(texts_ru.TOAST_ONE_MOMENT), Toast()]) is True
    assert [(type(c), c.text) for c in session.calls] == [(SendMessage, texts_ru.TOAST_ONE_MOMENT)]


async def test_the_message_id_and_marks_are_stored_once_telegram_accepted(pool, contents, content, bot, sender):
    learner_id, serial = await served(pool, contents, content)
    outs = [
        Send(screen("question"), sent_serial=serial),
        Send(screen("card"), marks={"day_card_day": 1, "offer_day": 1}),
    ]
    assert await sender.deliver(bot, CHAT, learner_id, outs) is True
    assert await row(pool, "select message_id from coach.sent where serial = %s", serial) == {"message_id": 1}
    assert await row(pool, "select day_card_day, offer_day from coach.learner") == {"day_card_day": 1, "offer_day": 1}


async def test_a_block_marks_the_learner_once_and_stops(pool, contents, content, bot, session, sender):
    learner_id, serial = await served(pool, contents, content)
    outs = [Send(screen("question"), sent_serial=serial), Send(screen("card"), marks={"day_card_day": 1})]
    for _ in range(2):
        session.fail("sendMessage", 403, BLOCKED)
        assert await sender.deliver(bot, CHAT, learner_id, outs) is False
    assert [type(c) for c in session.calls] == [SendMessage, SendMessage]  # the card never goes
    assert await row(pool, "select message_id from coach.sent where serial = %s", serial) == {"message_id": None}
    assert await row(pool, "select day_card_day, blocked_at from coach.learner") == {
        "day_card_day": 0,
        "blocked_at": T0,
    }  # the Sender's injected clock, not the database's
    assert await row(pool, "select count(*) as n, min(at) as at from coach.event where kind = 'blocked'") == {
        "n": 1,
        "at": T0,
    }


async def test_a_429_waits_and_retries_once(pool, contents, content, bot, session, sender, fake):
    learner_id, serial = await served(pool, contents, content)
    session.fail("sendMessage", 429, RETRY)
    assert await sender.deliver(bot, CHAT, learner_id, [Send(screen("question"), sent_serial=serial)]) is True
    assert fake.slept == [7]
    assert [type(c) for c in session.calls] == [SendMessage, SendMessage]
    assert await row(pool, "select message_id from coach.sent where serial = %s", serial) == {"message_id": 1}


async def test_a_second_429_goes_on_to_the_caller(pool, contents, content, bot, session, sender, fake):
    learner_id, serial = await served(pool, contents, content)
    session.fail("sendMessage", 429, RETRY)
    session.fail("sendMessage", 429, RETRY)
    with pytest.raises(TelegramRetryAfter):
        await sender.deliver(bot, CHAT, learner_id, [Send(screen("question"), sent_serial=serial)])
    assert fake.slept == [7]
    assert await row(pool, "select message_id from coach.sent where serial = %s", serial) == {"message_id": None}


async def test_one_chat_gets_three_at_once_then_one_a_second(bot, session, sender, fake):
    outs = [Edit(5, screen("a")), Edit(6, screen("b")), Send(screen("c")), Send(screen("d")), Send(screen("e"))]
    assert await sender.deliver(bot, CHAT, 0, outs) is True
    assert sum(fake.slept) == pytest.approx(2.0)  # §20 about 1 a second per chat: a burst of 3, edits count too
    assert await sender.deliver(bot, 2002, 0, [Send(screen("f"))]) is True
    assert sum(fake.slept) == pytest.approx(2.0)  # another chat has its own bucket
    assert [c.text for c in session.calls] == ["a", "b", "c", "d", "e", "f"]


async def test_all_chats_share_25_messages_a_second(bot, session, sender, fake):
    for chat_id in range(5000, 5026):
        assert await sender.deliver(bot, chat_id, 0, [Send(screen("hi"))]) is True
    assert len(session.calls) == 26
    assert sum(fake.slept) == pytest.approx(1 / 25)  # §20 about 25 a second: the 26th waits for one token


async def test_the_outbox_leaves_replies_their_share_of_each_second(bot, session, sender, fake):
    # §20: replies ahead of notifications. Background deliveries leave 5 of the 25 tokens a second to replies.
    for chat_id in range(6000, 6020):  # 20 notifications at once: 5 tokens left
        assert await sender.deliver(bot, chat_id, 0, [Send(screen("notice"))], background=True) is True
    assert fake.slept == []
    assert await sender.deliver(bot, 7000, 0, [Send(screen("reply"))], callback_query_id="q1") is True
    assert fake.slept == []  # a reply takes a reserved token at once
    assert await sender.deliver(bot, 6020, 0, [Send(screen("notice"))], background=True) is True
    assert sum(fake.slept) == pytest.approx(2 / 25)  # 4 tokens left: the notification waits until 6 are there
