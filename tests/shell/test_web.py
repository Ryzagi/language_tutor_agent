import asyncio
import contextlib
import itertools
import json
import logging
import signal
from dataclasses import replace
from datetime import timedelta

import httpx
import pytest
from aiogram import Dispatcher
from aiogram.exceptions import TelegramNetworkError
from aiogram.methods import (
    AnswerCallbackQuery,
    DeleteWebhook,
    GetMe,
    GetUpdates,
    SendMessage,
    SetMyCommands,
    SetWebhook,
)
from aiogram.types import BotFullInfo
from psycopg.types.json import Jsonb

import coach.web.app as web_app
from coach.ai import openai_client
from coach.bot import asking
from coach.flow.out import Screen, Send
from coach.render.callbacks import Ans, Next
from coach.settings import Settings, SettingsError
from coach.store import outbox
from coach.web.app import create_app
from tests.shell.conftest import BOT_USERNAME, T0, RecordingSession, make_learner

SECRET = "s3cret_token-OK"
URL = "https://coach.example/telegram"
BOT = {"id": 123456, "is_bot": True, "first_name": "Coach", "username": BOT_USERNAME}
TOKEN = "123456:TEST"
ALLOWED = ["message", "callback_query", "my_chat_member"]


@pytest.fixture(autouse=True)
def no_background_drain(monkeypatch):
    monkeypatch.setattr(web_app, "DRAIN_EVERY_SECONDS", 3600.0)  # the tests call the drain step themselves
    monkeypatch.setattr(web_app, "DRAIN_IDLE_SECONDS", 3600.0)


def settings_for(dsn):
    return Settings(bot_token=TOKEN, database_url=dsn, webhook_url=URL, webhook_secret=SECRET)


def polling_settings_for(dsn):
    return Settings(bot_token=TOKEN, database_url=dsn)


@contextlib.asynccontextmanager
async def running(pool, clock=lambda: T0, **changes):
    """The app by webhook, started; ``changes`` to its settings."""
    session = RecordingSession()
    app = create_app(replace(settings_for(pool.conninfo), **changes), session=session, clock=clock)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        yield app, client, session


class Stops:
    """The stop action, recorded instead of ending the test process."""

    def __init__(self):
        self.count = 0

    def __call__(self):
        self.count += 1


class FakePolling:
    """Dispatcher.start_polling, replaced: a call is recorded; then it raises ``error`` when one is given, returns at
    once when ``ends`` is set, and otherwise waits until it is cancelled, as polling with nothing to fetch does."""

    def __init__(self):
        self.calls = []
        self.started = asyncio.Event()
        self.ends = False
        self.error = None

    async def start_polling(self, dp, *bots, **kwargs):
        self.calls.append((dp, bots, kwargs))
        self.started.set()
        if self.error is not None:
            raise self.error
        if not self.ends:
            await asyncio.Event().wait()  # never set: only a cancellation ends it


@pytest.fixture
def polled(monkeypatch):
    fake = FakePolling()

    async def start_polling(dp, *bots, **kwargs):
        await fake.start_polling(dp, *bots, **kwargs)

    monkeypatch.setattr(Dispatcher, "start_polling", start_polling)
    return fake


@contextlib.asynccontextmanager
async def polling(pool, polled):
    """The app in polling mode, started, with the fake polling under way."""
    session = RecordingSession()
    stops = Stops()
    app = create_app(polling_settings_for(pool.conninfo), session=session, clock=lambda: T0, stop_process=stops)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        await asyncio.wait_for(polled.started.wait(), timeout=10)  # a guard against hanging, not a wait
        yield app, client, session, stops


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
    assert [type(c) for c in session.calls].count(GetMe) == 1 and app.state.deps.bot_username == BOT_USERNAME


@pytest.mark.parametrize(
    ("missing", "variable"), [("webhook_url", "COACH_WEBHOOK_URL"), ("webhook_secret", "COACH_WEBHOOK_SECRET")]
)
async def test_a_webhook_needs_both_its_url_and_its_secret(missing, variable):
    with pytest.raises(SettingsError, match=f"^{variable} is not set"):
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
        assert (r.status_code, r.json()) == (200, {"ok": True, "content_version": content.version, "mode": "webhook"})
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


# Long polling: neither COACH_WEBHOOK_URL nor COACH_WEBHOOK_SECRET set
# getMe's answer: the bot, with every capability aiogram's BotFullInfo requires set to false
BOT_INFO = {
    **{n: False for n, f in BotFullInfo.model_fields.items() if f.is_required() and f.annotation is bool},
    **BOT,
}


class PollingSession(RecordingSession):
    """A RecordingSession that answers getMe with the bot and getUpdates as Telegram does a long poll: the first call
    gives ``updates``, every later one waits until it is cancelled. ``replied`` is set once a message is sent;
    ``closes`` counts the calls of close()."""

    def __init__(self, updates):
        super().__init__()
        self.updates = updates
        self.replied = asyncio.Event()
        self.closes = 0

    async def close(self):
        self.closes += 1

    async def make_request(self, bot, method, timeout=None):
        if isinstance(method, GetMe):
            return self.answer(bot, method, BOT_INFO)
        if isinstance(method, GetUpdates):
            if not self.updates:
                self.calls.append(method)
                await asyncio.Event().wait()  # never set: only a cancellation ends it
            updates, self.updates = self.updates, []
            return self.answer(bot, method, updates)
        result = await super().make_request(bot, method, timeout)
        if isinstance(method, SendMessage):
            self.replied.set()
        return result

    def answer(self, bot, method, result):
        self.calls.append(method)
        parsed = self.check_response(bot, method, 200, json.dumps({"ok": True, "result": result})).result
        self.results.append(parsed)
        return parsed


async def test_without_a_webhook_start_up_keeps_the_waiting_updates_and_starts_polling_once(pool, polled):
    async with polling(pool, polled) as (app, _client, session, _stops):
        startup = list(session.calls)
        [(dp, bots, kwargs)] = polled.calls
        [bot] = bots
        assert dp is app.state.dp and bot is app.state.bot
    # getMe: the bot's username; the commands for every chat, then for a Telegram in English
    assert [type(c) for c in startup] == [GetMe, DeleteWebhook, SetMyCommands, SetMyCommands]
    assert app.state.deps.bot_username == BOT_USERNAME
    assert startup[1].drop_pending_updates is False
    assert (kwargs["allowed_updates"], kwargs["handle_signals"], kwargs["close_bot_session"]) == (ALLOWED, False, False)
    assert not any(isinstance(c, SetWebhook) for c in session.calls)


@pytest.mark.parametrize("secret", [SECRET, None])
async def test_polling_mode_has_no_webhook_route_and_nothing_runs(pool, polled, secret):
    async with polling(pool, polled) as (_app, client, session, _stops):
        start = len(session.calls)
        r = await post(client, message(1, 1001, "/start"), secret=secret)
        assert (r.status_code, session.calls[start:]) == (404, [])
    async with pool.connection() as conn:
        assert (await (await conn.execute("select count(*) as n from coach.learner")).fetchone())["n"] == 0


async def test_health_names_the_polling_mode(pool, content, polled):
    async with polling(pool, polled) as (_app, client, _session, _stops):
        r = await client.get("/health")
    assert (r.status_code, r.json()) == (200, {"ok": True, "content_version": content.version, "mode": "polling"})


@pytest.mark.parametrize("mode", ["webhook", "polling"])
async def test_one_info_line_at_start_up_names_the_mode_and_nothing_secret(pool, polled, caplog, mode):
    caplog.set_level(logging.INFO, logger="coach.web.app")
    settings = settings_for(pool.conninfo) if mode == "webhook" else polling_settings_for(pool.conninfo)
    app = create_app(settings, session=RecordingSession(), clock=lambda: T0, stop_process=Stops())
    async with app.router.lifespan_context(app):
        records = [(r.levelno, r.getMessage()) for r in caplog.records if r.name == "coach.web.app"]
    [(level, line)] = records
    assert (level, mode in line) == (logging.INFO, True)
    assert not any(secret in line for secret in (TOKEN, SECRET, pool.conninfo))


async def test_polling_mode_drains_the_outbox_too(pool, content, polled):
    lr = await make_learner(pool, content, tg_user_id=1001, chat_id=1001)
    async with pool.connection() as conn:
        await outbox.enqueue(
            conn, lr.id, "notice", [Send(Screen("hello"))], learner_day=1, due_at=T0, expires_at=T0 + timedelta(days=1)
        )
    async with polling(pool, polled) as (app, _client, session, _stops):
        assert await app.state.drain_step() == 1
        assert [(c.chat_id, c.text) for c in session.calls if isinstance(c, SendMessage)] == [(1001, "hello")]


async def test_polling_shut_down_ends_the_polling_and_leaves_the_webhook_alone(pool, polled):
    async with polling(pool, polled) as (app, _client, session, stops):
        start = len(session.calls)
    task = app.state.polling_task
    assert (task.done(), task.cancelled(), stops.count) == (True, True, 0)
    assert not any(isinstance(c, (SetWebhook, DeleteWebhook)) for c in session.calls[start:])
    assert app.state.drain_task.done()


@pytest.mark.parametrize(
    "error",
    [pytest.param(None, id="returns"), pytest.param(TelegramNetworkError(GetMe(), "unreachable"), id="raises")],
)
async def test_polling_that_ends_by_itself_fails_the_health_check_and_stops_the_process(pool, polled, caplog, error):
    polled.ends, polled.error = True, error
    async with polling(pool, polled) as (app, client, _session, stops):
        await asyncio.wait_for(app.state.polling_task, timeout=10)  # a guard against hanging, not a wait
        r = await client.get("/health")
        assert (r.status_code, r.json()["ok"], stops.count) == (503, False, 1)
    assert stops.count == 1
    assert any(r.name == "coach.web.app" and r.levelno >= logging.ERROR for r in caplog.records)


async def test_real_long_polling_hands_an_update_to_a_handler_and_shuts_down_cleanly(pool, content):
    await make_learner(pool, content, tg_user_id=1001, chat_id=1001)
    session = PollingSession([message(1, 1001, "/today")])
    stops = Stops()
    app = create_app(polling_settings_for(pool.conninfo), session=session, clock=lambda: T0, stop_process=stops)
    before = asyncio.all_tasks()
    async with app.router.lifespan_context(app):
        await asyncio.wait_for(session.replied.wait(), timeout=10)  # a guard against hanging, not a wait
        loop = asyncio.get_running_loop()
        signals_taken = [s for s in (signal.SIGTERM, signal.SIGINT) if loop.remove_signal_handler(s)]
    assert signals_taken == []  # uvicorn owns the signals: aiogram installed no handler of its own
    assert session.closes == 1  # the lifespan's own close: aiogram closed nothing
    sent = [c for c in session.calls if isinstance(c, SendMessage)]
    assert {c.chat_id for c in sent} == {1001}
    assert Ans(s=1, o=0).pack() in [b.callback_data for row in sent[-1].reply_markup.inline_keyboard for b in row]
    polls = [c for c in session.calls if isinstance(c, GetUpdates)]
    assert polls and all(c.allowed_updates == ALLOWED for c in polls)
    assert (app.state.polling_task.done(), stops.count) == (True, 0)
    assert asyncio.all_tasks() == before  # nothing the app started is left pending


async def test_the_web_process_opens_the_questions_desk_only_when_it_is_on_and_closes_its_client(pool, monkeypatch):
    built, closed = [], []

    class Client:
        def __init__(self, *args, **kwargs):
            built.append(kwargs["checker_model"])

        async def aclose(self):
            closed.append(True)

    monkeypatch.setattr(openai_client, "OpenAiClient", Client)
    async with running(pool) as (app, _, _):
        assert app.state.deps.ask is None
    assert not built
    on = replace(settings_for(pool.conninfo), openai_content_key="sk-test-never-used", ask_tokens=100_000)
    app = create_app(on, session=RecordingSession(), clock=lambda: T0)
    async with app.router.lifespan_context(app):
        assert app.state.deps.ask is not None and not closed
    assert built == ["gpt-5.4-mini"] and closed == [True]


@pytest.mark.parametrize("app_limit, more", [(None, 0), (0, 1), (50, 1)])
@pytest.mark.parametrize("ask_tokens, updates", [(0, 5), (100_000, 2)])
@pytest.mark.parametrize("settings", [settings_for, polling_settings_for])
def test_the_whole_shutdown_fits_docker_s_ten_seconds(monkeypatch, settings, ask_tokens, updates, app_limit, more):
    ran = {}
    monkeypatch.setattr(web_app.uvicorn, "run", lambda app, **kwargs: ran.update(kwargs))
    webhook = settings is settings_for
    given = replace(settings("postgresql://unused"), openai_content_key="sk-test-never-used", ask_tokens=ask_tokens)
    web_app.serve(replace(given, app_limit=app_limit), 8080)
    requests = ran["timeout_graceful_shutdown"]
    assert requests == (updates if webhook else 1 + more)  # uvicorn's own default waits without end
    polling = 0 if webhook else updates + web_app.POLLING_END_SECONDS
    desk = asking.SHUTDOWN_GRACE + asking.SHUTDOWN_SETTLE + asking.SHUTDOWN_CANCEL if ask_tokens else 0
    pauses = 0.1 + 0.25  # uvicorn's before it waits, and aiogram's when the session closes
    total = requests + polling + desk + pauses + web_app.DRAIN_SHUTDOWN_SECONDS + web_app.POOL_SHUTDOWN_SECONDS
    assert total <= (8.75 if webhook else 8.75 + more)
    assert web_app.ERRORS_SHUTDOWN_SECONDS <= 0.25  # within aiogram's pause, beside which it runs


@pytest.mark.parametrize("ask_tokens, updates", [(0, 5), (100_000, 2)])
async def test_polling_and_its_end_wait_equally_long_for_the_updates_in_hand(pool, monkeypatch, ask_tokens, updates):
    waits = []

    async def start_polling(self, *bots, **kwargs):
        waits.append(kwargs["tasks_shutdown_timeout"])
        await asyncio.Event().wait()

    async def stop_polling(dp, task, updates_wait):
        waits.append(updates_wait)
        task.cancel()

    class Client:
        def __init__(self, *args, **kwargs):
            pass

    monkeypatch.setattr(openai_client, "OpenAiClient", Client)
    monkeypatch.setattr(Dispatcher, "start_polling", start_polling)
    monkeypatch.setattr(web_app, "_stop_polling", stop_polling)
    given = replace(polling_settings_for(pool.conninfo), openai_content_key="sk-test-never-used", ask_tokens=ask_tokens)
    app = create_app(given, session=RecordingSession(), clock=lambda: T0)
    async with app.router.lifespan_context(app):
        await asyncio.sleep(0)
        await asyncio.sleep(0)
    assert waits == [updates, updates]


async def test_polling_that_does_not_stop_is_left_after_its_share_of_the_shutdown(monkeypatch):
    monkeypatch.setattr(web_app, "POLLING_END_SECONDS", 0.3)

    async def stop_polling(self):
        await asyncio.Event().wait()

    monkeypatch.setattr(Dispatcher, "stop_polling", stop_polling)
    task = asyncio.create_task(asyncio.Event().wait())
    await asyncio.wait_for(web_app._stop_polling(Dispatcher(), task, 0.01), timeout=5)
    assert task.cancelled()


# ---- the phone app's interface


SIGN_UP = {"ui": "ru", "zone": "Europe/Moscow"}


async def test_without_its_setting_the_phone_app_s_interface_is_not_there(pool, content):
    async with running(pool) as (_app, client, session):
        answers = [
            await client.get("/v1/hello"),
            await client.get("/v1/home"),
            await client.post("/v1/session", json=SIGN_UP),
            await client.get("/v1/"),
        ]
        assert [r.status_code for r in answers] == [404] * 4
        await make_learner(pool, content)
        await post(client, message(1, 1001, "/app"))
        assert "<code>" not in session.calls[-1].text
    async with pool.connection() as conn:
        assert (await (await conn.execute("select count(*) as n from coach.learner")).fetchone())["n"] == 1


@pytest.mark.parametrize("app_limit", [None, 5])
async def test_no_page_tells_of_the_process_s_paths(pool, app_limit):
    async with running(pool, app_limit=app_limit) as (_app, client, _session):
        for path in ("/docs", "/redoc", "/openapi.json", "/v1/docs", "/v1/openapi.json"):
            assert (await client.get(path)).status_code == 404, path


async def test_with_its_setting_the_app_is_served_beside_the_bot(pool, content):
    seconds = itertools.count()
    settings = {"app_limit": 1, "app_min_version": "0.3.0", "audio_url": "https://audio.test"}
    async with running(pool, lambda: T0 + timedelta(seconds=next(seconds)), **settings) as (_app, client, session):
        hello = {"open": True, "bot": f"https://t.me/{BOT_USERNAME}?start=app", "min_version": "0.3.0"}
        assert (await client.get("/v1/hello")).json() == hello
        assert (await client.post("/v1/session", json=SIGN_UP)).json()["home"]["step"] == "language"
        assert (await client.get("/v1/hello")).json() == {**hello, "open": False}
        r = await client.post("/v1/session", json=SIGN_UP)
        assert (r.status_code, r.json()) == (403, {"error": "full"})
        await make_learner(pool, content)
        await post(client, message(1, 1001, "/app"))
        code = session.calls[-1].text.partition("<code>")[2].partition("</code>")[0]
        signed_in = (await client.post("/v1/session", json={**SIGN_UP, "code": code})).json()
        assert signed_in["home"]["me"]["level"] == "B1" and signed_in["home"]["min_version"] == "0.3.0"
        served = await client.post("/v1/next", headers={"Authorization": f"Bearer {signed_in['token']}"})
        assert served.json()["question"]["serial"] == 1
        await post(client, message(2, 1001, "/today"))  # the same question in the chat
        asked = [button.callback_data for row in session.calls[-1].reply_markup.inline_keyboard for button in row]
        assert Ans(s=1, o=0).pack() in asked
        assert (await client.get("/health")).status_code == 200


@pytest.mark.parametrize("hide, in_bot, in_app", [(None, False, False), ("app", False, True), ("all", True, True)])
async def test_the_names_of_games_are_hidden_where_the_setting_says(pool, hide, in_bot, in_app):
    async with running(pool, app_limit=1, hide_game_names=hide) as (app, client, _session):
        assert app.state.deps.contents.names_hidden is in_bot
        start = (await client.post("/v1/session", json=SIGN_UP)).json()["home"]["start"]
        assert ("games" in {each["id"] for each in start["interests"]}) is in_app


async def test_with_no_place_for_new_learners_only_a_code_lets_one_in(pool, content, polled):
    session, stops = RecordingSession(), Stops()
    given = replace(polling_settings_for(pool.conninfo), app_limit=0)
    app = create_app(given, session=session, clock=lambda: T0, stop_process=stops)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        assert not (await client.get("/v1/hello")).json()["open"]
        assert (await client.post("/v1/session", json=SIGN_UP)).status_code == 403
