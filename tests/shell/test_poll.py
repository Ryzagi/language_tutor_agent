import asyncio
from datetime import timedelta

import pytest
from aiogram import Dispatcher
from aiogram.methods import DeleteWebhook, GetMe, SendMessage, SetMyCommands

from coach.bot import poll
from coach.flow.out import Screen, Send
from coach.settings import Settings
from coach.store import outbox
from tests.shell.conftest import BOT_USERNAME, T0, RecordingSession, make_learner


async def test_poll_main_drops_the_webhook_registers_the_commands_and_polls(pool, monkeypatch):
    polled = []

    async def start_polling(self, *bots, **kwargs):
        polled.append((self, bots, kwargs))

    monkeypatch.setattr(Dispatcher, "start_polling", start_polling)
    session = RecordingSession()
    await poll.main(Settings(bot_token="123456:TEST", database_url=pool.conninfo), session=session, clock=lambda: T0)
    me, delete, commands, english = session.calls[:4]
    assert isinstance(me, GetMe)  # the bot's username, which invite links name
    assert isinstance(delete, DeleteWebhook) and delete.drop_pending_updates is False
    assert isinstance(commands, SetMyCommands)
    assert [c.command for c in commands.commands] == ["menu"]  # the one command the bot lists (2026-12-22)
    assert isinstance(english, SetMyCommands) and english.language_code == "en"  # described in English there
    assert [c.command for c in english.commands] == ["menu"]
    [(dp, bots, kwargs)] = polled
    assert bots[0].session is session
    assert kwargs["allowed_updates"] == ["message", "callback_query", "my_chat_member"]
    assert "callback_query" in dp.resolve_used_update_types()


async def test_poll_main_also_drains_the_outbox(pool, content, monkeypatch):
    learner = await make_learner(pool, content, tg_user_id=1001)
    async with pool.connection() as conn:
        notice = [Send(Screen("hello"))]
        await outbox.enqueue(
            conn, learner.id, "notice", notice, learner_day=1, due_at=T0, expires_at=T0 + timedelta(days=1)
        )
    drained = asyncio.Event()
    real_drain = outbox.drain_once

    async def drain_once(*args, **kwargs):
        sent = await real_drain(*args, **kwargs)
        if sent:
            drained.set()
        return sent

    async def start_polling(self, *bots, **kwargs):
        await asyncio.wait_for(drained.wait(), timeout=10)  # a guard against hanging, not a wait

    monkeypatch.setattr(outbox, "drain_once", drain_once)
    monkeypatch.setattr(poll, "DRAIN_EVERY_SECONDS", 0.0)
    monkeypatch.setattr(Dispatcher, "start_polling", start_polling)
    session = RecordingSession()
    await poll.main(Settings(bot_token="123456:TEST", database_url=pool.conninfo), session=session, clock=lambda: T0)
    assert [(c.chat_id, c.text) for c in session.calls if isinstance(c, SendMessage)] == [(1001, "hello")]


async def test_poll_main_hands_the_bot_s_username_to_the_handlers(pool, monkeypatch):
    async def start_polling(self, *bots, **kwargs):
        pass

    built = []
    real_build = poll.build_dispatcher

    def build(deps):
        built.append(deps)
        return real_build(deps)

    monkeypatch.setattr(Dispatcher, "start_polling", start_polling)
    monkeypatch.setattr(poll, "build_dispatcher", build)
    await poll.main(Settings(bot_token="123456:TEST", database_url=pool.conninfo), session=RecordingSession())
    [deps] = built
    assert deps.bot_username == BOT_USERNAME
    assert deps.seeds() != deps.seeds()  # fresh randomness for each code: a repeat is one chance in 2**64


@pytest.mark.parametrize("hide, hidden", [(None, False), ("app", False), ("all", True)])
async def test_the_names_of_games_are_hidden_in_the_bot_where_the_setting_says(pool, monkeypatch, hide, hidden):
    async def start_polling(self, *bots, **kwargs):
        pass

    built = []
    real_build = poll.build_dispatcher
    monkeypatch.setattr(Dispatcher, "start_polling", start_polling)
    monkeypatch.setattr(poll, "build_dispatcher", lambda deps: built.append(deps) or real_build(deps))
    settings = Settings(bot_token="123456:TEST", database_url=pool.conninfo, hide_game_names=hide)
    await poll.main(settings, session=RecordingSession())
    assert [deps.contents.names_hidden for deps in built] == [hidden]
