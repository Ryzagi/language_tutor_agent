"""/notify: the preview an admin gets, the one sending his tap starts, and that nobody else can start it."""

import asyncio
from dataclasses import replace
from datetime import timedelta

import pytest
from aiogram.methods import EditMessageText, SendMessage

from coach.bot import announcing
from coach.bot.app import build_dispatcher
from coach.render import texts_ru
from coach.render.callbacks import Announce
from coach.settings import Settings, SettingsError
from coach.store import announce, forward, outbox
from tests.shell.conftest import T0, make_learner

ADMIN, OTHER_ADMIN, LEARNER = 501, 502, 1001
SEND, CANCEL = Announce(k="send").pack(), Announce(k="no").pack()


@pytest.fixture
def h(harness):
    harness.deps.settings = replace(harness.deps.settings, admin_ids=(ADMIN, OTHER_ADMIN))
    harness.dp = build_dispatcher(harness.deps)
    return harness


async def rows(pool):
    async with pool.connection() as conn:
        found = await conn.execute(
            "select l.tg_user_id as who, o.kind, o.payload, o.sent_at, o.last_error"
            " from coach.outbox o join coach.learner l on l.id = o.learner_id order by l.tg_user_id"
        )
        return await found.fetchall()


def sent(calls):
    return [(c.chat_id, c.text) for c in calls if isinstance(c, SendMessage)]


@pytest.mark.parametrize("admin", [ADMIN, OTHER_ADMIN])
async def test_an_admin_sees_a_preview_and_nothing_is_queued(h, content, admin):
    await make_learner(h.pool, content, tg_user_id=LEARNER)
    await make_learner(h.pool, content, tg_user_id=1002, blocked_at=T0)
    (call,) = await h.say(admin, "/notify New topic: Travel.\nTry <it> & see")
    assert call.text == "New topic: Travel.\nTry &lt;it&gt; &amp; see"
    assert h.last(admin).buttons == [SEND, CANCEL]
    assert h.last(admin).labels == [announcing.SEND.format(n=1), announcing.CANCEL]  # the blocked one is not counted
    assert await rows(h.pool) == []


async def test_the_tap_sends_it_once_to_everyone_who_has_not_blocked_the_bot(h, content):
    for who, columns in ((LEARNER, {}), (1002, {"quiet": True}), (1003, {"onboarding_step": "level"})):
        await make_learner(h.pool, content, tg_user_id=who, **columns)
    await make_learner(h.pool, content, tg_user_id=1004, blocked_at=T0)
    await h.say(ADMIN, "/notify Hello!")
    preview = h.last(ADMIN).message_id
    calls = await h.tap(ADMIN, SEND, message_id=preview)
    (edit,) = [c for c in calls if isinstance(c, EditMessageText)]
    assert edit.text == "Hello!" and edit.reply_markup is None
    assert sent(calls) == [(ADMIN, announcing.QUEUED.format(n=3))]
    again = await h.tap(ADMIN, SEND, message_id=preview)
    assert sent(again) == [] and again[0].text == announcing.ALREADY
    assert [(r["who"], r["kind"]) for r in await rows(h.pool)] == [(w, announce.KIND) for w in (LEARNER, 1002, 1003)]
    start = len(h.calls)
    assert await outbox.drain_once(h.pool, h.bot, h.deps.sender, T0) == 3
    assert sorted(sent(h.calls[start:])) == [(LEARNER, "Hello!"), (1002, "Hello!"), (1003, "Hello!")]


async def test_two_taps_at_once_queue_it_once(pool, content):
    await make_learner(pool, content, tg_user_id=LEARNER)
    got = await asyncio.gather(*(announce.queue(pool, "Hi", T0, chat=ADMIN, message=7) for _ in range(4)))
    assert sorted(got, key=str) == [1, None, None, None]
    assert await announce.queue(pool, "Hi", T0, chat=ADMIN, message=8) == 1  # another preview is another announcement
    assert len(await rows(pool)) == 2


async def test_posthog_is_told_nothing_of_the_announcement_itself(pool, content):
    await make_learner(pool, content, tg_user_id=LEARNER)
    await announce.queue(pool, "Hi", T0, chat=ADMIN, message=7)
    assert await forward.waiting(pool, 10) == []


async def test_a_row_not_sent_within_a_day_is_dropped(pool, content):
    await make_learner(pool, content, tg_user_id=LEARNER)
    await announce.queue(pool, "Hi", T0, chat=ADMIN, message=7)
    assert await outbox.claim(pool, T0 + timedelta(hours=24)) == []
    assert [r["last_error"] for r in await rows(pool)] == ["dropped"]


async def test_cancel_sends_nothing(h, content):
    await make_learner(h.pool, content, tg_user_id=LEARNER)
    await h.say(ADMIN, "/notify Hello!")
    calls = await h.tap(ADMIN, CANCEL, message_id=h.last(ADMIN).message_id)
    (edit,) = [c for c in calls if isinstance(c, EditMessageText)]
    assert edit.text == announcing.CANCELLED and edit.reply_markup is None
    assert await rows(h.pool) == []


async def test_anyone_else_can_neither_ask_for_it_nor_send_it(h, content):
    await make_learner(h.pool, content, tg_user_id=LEARNER)
    await h.say(LEARNER, "/notify Hello!")
    assert SEND not in h.last(LEARNER).buttons and h.last(LEARNER).text != "Hello!"
    calls = await h.tap(LEARNER, SEND, message_id=h.last(LEARNER).message_id)
    assert calls[0].text == texts_ru.TOAST_OLD_BUTTON
    assert await rows(h.pool) == []


async def test_without_admins_the_command_does_not_exist(harness, content):
    await make_learner(harness.pool, content, tg_user_id=ADMIN)
    await harness.say(ADMIN, "/notify Hello!")
    assert SEND not in harness.last(ADMIN).buttons


@pytest.mark.parametrize("typed", ["/notify", "/notify   ", "/notify\n"])
async def test_the_command_alone_says_how_to_use_it(h, typed):
    (call,) = await h.say(ADMIN, typed)
    assert call.text == announcing.USAGE


async def test_a_text_too_long_is_refused_and_not_cut(h):
    (call,) = await h.say(ADMIN, "/notify " + "&" * 1000)  # each & is five characters of HTML
    assert call.text == announcing.TOO_LONG


async def test_a_text_telegram_refuses_is_told_to_the_admin(h):
    h.session.fail("sendMessage", 400, {"ok": False, "error_code": 400, "description": "Bad Request: can't parse"})
    calls = await h.say(ADMIN, "/notify Hello!")
    assert calls[-1].text == announcing.REFUSED


async def test_the_formatting_he_typed_is_kept(h):
    text = "/notify New topic\nmore here"
    message = {
        "message_id": 9,
        "date": int(T0.timestamp()),
        "chat": {"id": ADMIN, "type": "private"},
        "from": {"id": ADMIN, "is_bot": False, "first_name": "A"},
        "text": text,
        "entities": [
            {"type": "bot_command", "offset": 0, "length": 7},
            {"type": "bold", "offset": 8, "length": 9},
            {"type": "text_link", "offset": 23, "length": 4, "url": "https://example.com"},
        ],
    }
    (call,) = await h.feed({"message": message})
    assert call.text == '<b>New topic</b>\nmore <a href="https://example.com">here</a>'
    message["entities"] = [{"type": "bold", "offset": 0, "length": len(text)}]  # it takes in the command too
    message["entities"].append({"type": "bot_command", "offset": 0, "length": 7})
    (call,) = await h.feed({"message": message})
    assert call.text == "New topic\nmore here"


def test_the_admins_are_read_from_the_settings():
    env = {"COACH_BOT_TOKEN": "t", "COACH_DATABASE_URL": "postgresql://x@localhost:5432/x"}
    assert Settings.from_env(env).admin_ids == ()
    assert Settings.from_env({**env, "COACH_ADMIN_IDS": "11, 22,"}).admin_ids == (11, 22)
    with pytest.raises(SettingsError, match="COACH_ADMIN_IDS"):
        Settings.from_env({**env, "COACH_ADMIN_IDS": "11;x"})
