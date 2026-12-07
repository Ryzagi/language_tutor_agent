import contextlib
from dataclasses import replace
from datetime import timedelta

import httpx
import pytest
from aiogram.methods import AnswerCallbackQuery, DeleteWebhook, SendMessage, SetMyCommands, SetWebhook
from psycopg.types.json import Jsonb

import coach.web.app as web_app
from coach.flow.out import Screen, Send
from coach.render.callbacks import Ans, Next
from coach.settings import Settings, SettingsError
from coach.store import outbox
from coach.web.app import create_app
from tests.shell.conftest import T0, RecordingSession, make_learner

SECRET = "s3cret_token-OK"
URL = "https://coach.example/telegram"
BOT = {"id": 123456, "is_bot": True, "first_name": "Coach"}


@pytest.fixture(autouse=True)
def no_background_drain(monkeypatch):
    monkeypatch.setattr(web_app, "DRAIN_EVERY_SECONDS", 3600.0)  # the tests call the drain step themselves


def settings_for(dsn):
    return Settings(bot_token="123456:TEST", database_url=dsn, webhook_url=URL, webhook_secret=SECRET)


@contextlib.asynccontextmanager
async def running(pool):
    session = RecordingSession()
    app = create_app(settings_for(pool.conninfo), session=session, clock=lambda: T0)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        yield app, client, session


def chat(uid):
    return {"id": uid, "type": "private"}


def user(uid):
    return {"id": uid, "is_bot": False, "first_name": "L"}


def message(update_id, uid, text):
    return {
        "update_id": update_id,
        "message": {
            "message_id": 1,
            "date": 1765090000,
            "chat": chat(uid),
            "from": user(uid),
            "text": text,
            "entities": [{"type": "bot_command", "offset": 0, "length": len(text)}],
        },
    }


def tap(update_id, uid, data):
    return {
        "update_id": update_id,
        "callback_query": {
            "id": f"q{update_id}",
            "from": user(uid),
            "chat_instance": "c",
            "data": data,
            "message": {"message_id": 1, "date": 1765090000, "chat": chat(uid), "from": BOT, "text": "?"},
        },
    }


async def post(client, body, secret=SECRET):
    headers = {} if secret is None else {"X-Telegram-Bot-Api-Secret-Token": secret}
    return await client.post("/telegram", json=body, headers=headers)


async def test_start_up_sets_the_webhook_once_and_shut_down_leaves_it(pool):
    session = RecordingSession()
    app = create_app(settings_for(pool.conninfo), session=session, clock=lambda: T0)
    async with app.router.lifespan_context(app):
        pass
    (hook,) = [c for c in session.calls if isinstance(c, SetWebhook)]
    assert (hook.url, hook.secret_token, hook.drop_pending_updates, hook.allowed_updates) == (
        URL,
        SECRET,
        False,
        ["message", "callback_query", "my_chat_member"],
    )
    assert any(isinstance(c, SetMyCommands) for c in session.calls)
    assert not any(isinstance(c, DeleteWebhook) for c in session.calls)  # §20: not removed at shutdown
    assert app.state.drain_task.done()


@pytest.mark.parametrize("missing", ["webhook_url", "webhook_secret"])
async def test_the_web_process_needs_a_webhook_url_and_secret(missing):
    with pytest.raises(SettingsError):
        create_app(replace(settings_for("postgresql://coach_owner@127.0.0.1:1/none"), **{missing: None}))


@pytest.mark.parametrize("secret", ["nope", None, SECRET + "x"])
async def test_a_wrong_or_missing_secret_is_401_and_nothing_runs(pool, secret):
    async with running(pool) as (_app, client, session):
        start = len(session.calls)
        r = await post(client, message(1, 1001, "/start"), secret=secret)
        assert (r.status_code, session.calls[start:]) == (401, [])
    async with pool.connection() as conn:
        assert (await (await conn.execute("select count(*) as n from coach.learner")).fetchone())["n"] == 0


async def test_a_good_update_is_handled_before_the_200(pool, content):
    await make_learner(pool, content, tg_user_id=1001, chat_id=1001)
    async with running(pool) as (_app, client, session):
        start = len(session.calls)
        r = await post(client, message(1, 1001, "/today"))
        sent = [c for c in session.calls[start:] if isinstance(c, SendMessage)]  # read as soon as the 200 is back
    assert r.status_code == 200
    assert {c.chat_id for c in sent} == {1001}
    assert Ans(s=1, o=0).pack() in [b.callback_data for row in sent[-1].reply_markup.inline_keyboard for b in row]


async def test_a_failing_handler_is_answered_200_and_the_tap_acknowledged(pool, content):
    lr = await make_learner(pool, content, tg_user_id=1001, chat_id=1001)
    async with pool.connection() as conn:  # a notebook the codec refuses: the handler raises CodecError
        await conn.execute("update coach.notebook set body = %s where learner_id = %s", (Jsonb({"v": 999}), lr.id))
    async with running(pool) as (_app, client, session):
        start = len(session.calls)
        r = await post(client, tap(2, 1001, Next().pack()))
        assert (r.status_code, [type(c) for c in session.calls[start:]]) == (200, [AnswerCallbackQuery])


async def test_a_database_connection_error_is_answered_500_so_telegram_redelivers(pool):
    async with running(pool) as (app, client, _):
        await app.state.deps.pool.close()  # psycopg_pool.PoolClosed is a psycopg.OperationalError
        assert (await post(client, message(1, 1001, "/today"))).status_code == 500


async def test_health_gives_the_content_version_and_503_without_the_database(pool, content):
    async with running(pool) as (app, client, _):
        r = await client.get("/health")
        assert (r.status_code, r.json()) == (200, {"ok": True, "content_version": content.version})
        await app.state.deps.pool.close()
        assert (await client.get("/health")).status_code == 503


async def test_the_drain_step_sends_a_row_the_worker_enqueued(pool, content):
    lr = await make_learner(pool, content, tg_user_id=1001, chat_id=1001)
    async with pool.connection() as conn:
        await outbox.enqueue(
            conn, lr.id, "notice", [Send(Screen("hello"))], learner_day=1, due_at=T0, expires_at=T0 + timedelta(days=1)
        )
    async with running(pool) as (app, _, session):
        assert await app.state.drain_step() == 1
        assert [(c.chat_id, c.text) for c in session.calls if isinstance(c, SendMessage)] == [(1001, "hello")]
