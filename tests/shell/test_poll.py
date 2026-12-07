from aiogram import Dispatcher
from aiogram.methods import DeleteWebhook, SetMyCommands

from coach.bot import poll
from coach.settings import Settings
from tests.shell.conftest import T0, RecordingSession


async def test_poll_main_drops_the_webhook_registers_the_commands_and_polls(pool, monkeypatch):
    polled = []

    async def start_polling(self, *bots, **kwargs):
        polled.append((self, bots, kwargs))

    monkeypatch.setattr(Dispatcher, "start_polling", start_polling)
    session = RecordingSession()
    await poll.main(Settings(bot_token="123456:TEST", database_url=pool.conninfo), session=session, clock=lambda: T0)
    delete, commands = session.calls[:2]
    assert isinstance(delete, DeleteWebhook) and delete.drop_pending_updates is False
    assert isinstance(commands, SetMyCommands)
    assert [c.command for c in commands.commands] == ["start", "today", "plan", "stats", "profile", "help"]  # §17
    [(dp, bots, kwargs)] = polled
    assert bots[0].session is session
    assert kwargs["allowed_updates"] == ["message", "callback_query", "my_chat_member"]
    assert "callback_query" in dp.resolve_used_update_types()
