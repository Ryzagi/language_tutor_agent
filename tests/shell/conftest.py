"""Shell test fixtures: one temporary Postgres cluster per run, a template database holding the schema, and a fresh
database cloned from it for every test, reached as the owner role, which is no superuser."""

import asyncio
import itertools
import json
import uuid
from collections.abc import AsyncGenerator, AsyncIterator, Coroutine, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from typing import Any, Literal, TypeVar

import psycopg
import pytest
from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.exceptions import TelegramAPIError
from aiogram.methods import (
    EditMessageMedia,
    EditMessageText,
    GetMe,
    SendAnimation,
    SendMessage,
    SendVoice,
    TelegramMethod,
)
from aiogram.types import BotFullInfo, InputMediaAnimation, Message, Update
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

import coach.worker.tick
from coach import devdb
from coach.ai import openai_client
from coach.bot.app import Deps, build_dispatcher
from coach.bot.sender import Sender
from coach.content import packs
from coach.content.fixture import fixture_exercises, fixture_placement, fixture_themes
from coach.content.model import Content
from coach.engine.codec import CODEC_VERSION, notebook_to_json
from coach.engine.levels import Level
from coach.engine.notebook import Notebook
from coach.engine.schedule import next_notification
from coach.engine.session import new_notebook
from coach.pipeline import night
from coach.settings import Settings
from coach.store import outbox
from coach.store.content import ContentCache, load_content, replace_content
from coach.store.db import Pool, open_pool
from coach.store.learners import Learner, by_id_tx
from coach.worker import posthog
from coach.worker.tick import TickStats

T0 = datetime(2026, 12, 7, 6, 0, tzinfo=UTC)  # 07:00 in Berlin
MIGRATIONS = Path(__file__).resolve().parents[2] / "supabase" / "migrations"
TEMPLATE = "coach_template"
FIXTURE_PER_THEME = 12
R = TypeVar("R")


@pytest.fixture(autouse=True)
def no_real_night_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The worker's night builds its OpenAI client through ``night.OpenAiClient``: in every shell test, building it
    raises and fails the test, even when the night catches what it raised, and the night's command has no ``.env`` to
    read, whatever the settings say."""
    built: list[str] = []

    def no_real_client(*args: Any, **kwargs: Any) -> Any:
        built.append("OpenAiClient")
        raise AssertionError("a test built the real OpenAI client")

    monkeypatch.setattr(night, "OpenAiClient", no_real_client)
    monkeypatch.setattr(openai_client, "OpenAiClient", no_real_client)  # what ``asking.open_desk`` builds
    monkeypatch.setattr(night, "ENV_FILE", tmp_path / "absent" / ".env")
    yield
    assert not built, "a test built the real OpenAI client"


@pytest.fixture(autouse=True)
def no_real_posthog_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The worker builds its HTTP client for PostHog through ``posthog.open_client``: in every shell test, building it
    fails the test, whatever the settings say."""
    built: list[str] = []

    def no_real_client() -> Any:
        built.append("open_client")
        raise AssertionError("a test built the real client for PostHog")

    monkeypatch.setattr(posthog, "open_client", no_real_client)
    yield
    assert not built, "a test built the real client for PostHog"


@pytest.fixture
def packs_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An empty folder of packs, in place of the bot's own."""
    root = tmp_path / "packs"
    root.mkdir()
    monkeypatch.setattr(packs, "PACKS", root)
    return root


def admin(cluster: devdb.Cluster, statement: str) -> None:
    """Run ``statement`` as the superuser outside a transaction, as create and drop database need."""
    with psycopg.connect(cluster.dsn(user="postgres"), autocommit=True) as conn:
        conn.execute(statement)


def run(coro: Coroutine[Any, Any, R]) -> R:
    """Run ``coro`` on a private loop; asyncio.run would unset the loop pytest-asyncio has set."""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


async def _load_fixture(dsn: str) -> Content:
    themes, families = fixture_themes()
    exercises = fixture_exercises(themes, per_theme=FIXTURE_PER_THEME)
    async with await psycopg.AsyncConnection.connect(dsn, row_factory=dict_row) as conn:
        return await replace_content(conn, themes, families, exercises, fixture_placement(themes), T0)


async def _read_content(dsn: str) -> Content:
    async with await psycopg.AsyncConnection.connect(dsn, row_factory=dict_row) as conn:
        return await load_content(conn)


@pytest.fixture(scope="session")
def pg_template(tmp_path_factory: pytest.TempPathFactory) -> Iterator[devdb.Cluster]:
    cluster = devdb.start(tmp_path_factory.mktemp("pg") / "data")
    try:
        admin(cluster, f"create database {TEMPLATE} owner coach_owner")
        # As on Supabase, new tables and sequences are granted to the API roles; each migration must revoke them.
        with psycopg.connect(cluster.dsn(TEMPLATE), autocommit=True) as conn:
            for kind in ("tables", "sequences"):
                conn.execute(f"alter default privileges grant all on {kind} to anon, authenticated, service_role")
        devdb.apply_migrations(cluster.dsn(TEMPLATE), MIGRATIONS)
        run(_load_fixture(cluster.dsn(TEMPLATE)))  # every cloned database holds the fixture
        yield cluster
    finally:
        devdb.stop(cluster)


@pytest.fixture(scope="session")
def content(pg_template: devdb.Cluster) -> Content:
    return run(_read_content(pg_template.dsn(TEMPLATE)))  # the connection is closed before any clone


@pytest.fixture
def contents() -> ContentCache:
    return ContentCache()


@pytest.fixture
async def pool(pg_template: devdb.Cluster) -> AsyncIterator[Pool]:
    name = f"t_{uuid.uuid4().hex[:12]}"
    admin(pg_template, f"create database {name} template {TEMPLATE} owner coach_owner")
    opened = await open_pool(pg_template.dsn(name))
    try:
        yield opened
    finally:
        await opened.close()
        admin(pg_template, f"drop database {name} with (force)")


async def make_learner(
    pool: Pool,
    content: Content,
    *,
    tg_user_id: int = 1001,
    nb: Notebook | None = None,
    now: datetime = T0,
    **columns: Any,
) -> Learner:
    """A learner who has finished onboarding, with a notebook, written straight to the database."""
    nb = nb if nb is not None else new_notebook(Level.B1, content.tmap)
    values: dict[str, Any] = {
        "tg_user_id": tg_user_id,
        "chat_id": tg_user_id,
        "created_at": now,
        "onboarding_step": "done",
        "zone": "Europe/Berlin",
        "local_time": time(21, 40),
        "interests": ["general"],
        "day": nb.day,
        **columns,
    }
    if "next_boundary_at" not in values:
        values["next_boundary_at"] = next_notification(values["local_time"], values["zone"], now)
    args = [Jsonb(v) if isinstance(v, dict) else list(v) if isinstance(v, tuple) else v for v in values.values()]
    insert = sql.SQL("insert into coach.learner ({}) values ({}) returning id").format(
        sql.SQL(", ").join(map(sql.Identifier, values)), sql.SQL(", ").join([sql.Placeholder()] * len(values))
    )
    async with pool.connection() as conn:
        learner_id = (await (await conn.execute(insert, args)).fetchone())["id"]
        await conn.execute(
            "insert into coach.notebook (learner_id, body, codec_version, map_version, updated_at)"
            " values (%s, %s, %s, %s, %s)",
            (learner_id, Jsonb(notebook_to_json(nb)), CODEC_VERSION, content.map_version, now),
        )
    async with by_id_tx(pool, ContentCache(), learner_id, now) as tx:
        assert tx is not None
        return tx.learner


BOT_USERNAME = "CoachTestBot"  # the bot's username in every test: no test asks Telegram for it
# getMe's answer: the bot, with every capability aiogram's BotFullInfo requires set to false
BOT_INFO = {
    **{n: False for n, f in BotFullInfo.model_fields.items() if f.is_required() and f.annotation is bool},
    "id": 123456,
    "is_bot": True,
    "first_name": "Coach",
    "username": BOT_USERNAME,
}


AUDIO_URL = "https://audio.test/recordings"  # where the harness's bot has its recordings


# Task 19
class RecordingSession(BaseSession):
    """A fake Bot API behind aiogram's real response parsing and error mapping. Records every call; sendMessage
    answers a Message whose id counts up from 1 and carries the chat and text, sendVoice one with a voice whose file id is
    "copy " and what was sent, or the file id sent, sendAnimation and editMessageMedia one with an animation whose file id
    is "film " and the file's name, or the file id sent; getMe answers the bot with its username;
    every other method answers True. fail() queues an error for the next call of one method."""

    def __init__(self) -> None:
        super().__init__()
        self.calls: list[TelegramMethod[Any]] = []
        self.results: list[Any] = []  # parallel to calls; None for a call that failed
        self._errors: dict[str, list[tuple[int, dict[str, Any]]]] = {}
        self._message_id = 0

    def fail(self, api_method: str, status: int, body: dict[str, Any]) -> None:
        self._errors.setdefault(api_method, []).append((status, body))

    async def make_request(self, bot: Bot, method: TelegramMethod[Any], timeout: int | None = None) -> Any:
        self.calls.append(method)
        queued = self._errors.get(method.__api_method__)
        if queued:
            status, body = queued.pop(0)
        elif isinstance(method, SendMessage):
            self._message_id += 1
            message = {
                "message_id": self._message_id,
                "date": 1796623200,
                "chat": {"id": method.chat_id, "type": "private"},
                "text": method.text,
            }
            status, body = 200, {"ok": True, "result": message}
        elif isinstance(method, SendVoice):
            self._message_id += 1
            sent = str(method.voice)
            voice = {"file_id": f"copy {sent}" if sent.startswith("https:") else sent, "file_unique_id": "u"}
            message = {
                "message_id": self._message_id,
                "date": 1796623200,
                "chat": {"id": method.chat_id, "type": "private"},
                "voice": voice | {"duration": 3},
            }
            status, body = 200, {"ok": True, "result": message}
        elif isinstance(method, SendAnimation | EditMessageMedia):
            if isinstance(method, SendAnimation):
                self._message_id += 1
                message_id, film, caption = self._message_id, method.animation, method.caption
            else:
                assert isinstance(method.media, InputMediaAnimation) and method.message_id is not None
                message_id, film, caption = method.message_id, method.media.media, method.media.caption
            file_id = film if isinstance(film, str) else f"film {film.filename}"
            animation = {"file_id": file_id, "file_unique_id": "u", "width": 1280, "height": 720, "duration": 12}
            message = {
                "message_id": message_id,
                "date": 1796623200,
                "chat": {"id": method.chat_id, "type": "private"},
                "caption": caption,
                "animation": animation,
            }
            status, body = 200, {"ok": True, "result": message}
        elif isinstance(method, GetMe):
            status, body = 200, {"ok": True, "result": BOT_INFO}
        else:
            status, body = 200, {"ok": True, "result": True}
        try:
            result = self.check_response(bot, method, status, json.dumps(body)).result
        except TelegramAPIError:
            self.results.append(None)
            raise
        self.results.append(result)
        return result

    async def stream_content(
        self,
        url: str,
        headers: dict[str, Any] | None = None,
        timeout: int = 30,
        chunk_size: int = 65536,
        raise_for_status: bool = True,
    ) -> AsyncGenerator[bytes, None]:
        yield b""

    async def close(self) -> None:
        pass


class FakeTime:
    """The Sender's sleep and monotonic: a sleep is recorded and moves the fake clock, so no test waits."""

    def __init__(self) -> None:
        self.now = 0.0
        self.slept: list[float] = []

    def monotonic(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


# Task 20
TOKEN = "123456:TEST"
BOT_USER = {"id": 123456, "is_bot": True, "first_name": "Coach"}


@dataclass
class Shown:
    message_id: int
    text: str
    buttons: list[str]  # callback data of its buttons, row by row
    labels: list[str] = field(default_factory=list)  # the text of its buttons, in the same order


class Clock:
    """The harness clock: calling it gives the instant."""

    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def set(self, now: datetime) -> None:
        self.now = now

    def advance(self, delta: timedelta) -> None:
        self.now += delta


def _chat(user_id: int) -> dict[str, Any]:
    return {"id": user_id, "type": "private"}


def _user(user_id: int, first_name: str = "Learner", language_code: str | None = "ru") -> dict[str, Any]:
    """A Telegram user; a client that gives no language code (``None``) sends none."""
    user = {"id": user_id, "is_bot": False, "first_name": first_name, "language_code": language_code}
    return {key: value for key, value in user.items() if value is not None}


def _buttons(markup: Any) -> list[str]:
    """The callback data of each button, row by row; a link button's URL in its place."""
    if markup is None:
        return []
    return [b.url if b.callback_data is None else b.callback_data for row in markup.inline_keyboard for b in row]


def _labels(markup: Any) -> list[str]:
    """The text of each button, row by row."""
    if markup is None:
        return []
    return [b.text for row in markup.inline_keyboard for b in row]


class Harness:
    """The real dispatcher, handlers and Sender over a RecordingSession, with a settable clock and fake sleep. Its bot
    is named ``BOT_USERNAME``, and its seeds count up from 1."""

    def __init__(self, pool: AsyncConnectionPool, contents: ContentCache, content: Content) -> None:
        self.pool, self.contents, self.content = pool, contents, content
        self.session = RecordingSession()
        self.bot = Bot(TOKEN, session=self.session)
        self.time = FakeTime()
        self.clock = Clock(T0)
        sender = Sender(
            pool, clock=self.clock, audio_url=AUDIO_URL, sleep=self.time.sleep, monotonic=self.time.monotonic
        )
        settings = Settings(bot_token=TOKEN, database_url="postgresql://unused")
        self.deps = Deps(
            pool=pool,
            contents=contents,
            sender=sender,
            clock=self.clock,
            settings=settings,
            bot_username=BOT_USERNAME,
            seeds=itertools.count(1).__next__,
        )
        self.dp = build_dispatcher(self.deps)
        self._update_id = 0
        self._own_message_id = 1_000_000  # his own messages, numbered apart from the bot's

    @property
    def calls(self) -> list[TelegramMethod[Any]]:
        return self.session.calls

    async def feed(self, payload: dict[str, Any]) -> list[TelegramMethod[Any]]:
        """One update through the dispatcher; the calls made meanwhile, in order."""
        self._update_id += 1
        start = len(self.session.calls)
        update = Update.model_validate({"update_id": self._update_id, **payload}, context={"bot": self.bot})
        await self.dp.feed_update(self.bot, update)
        return self.session.calls[start:]

    async def say(
        self, user_id: int, text: str, *, first_name: str = "Learner", language_code: str | None = "ru"
    ) -> list[TelegramMethod[Any]]:
        """A message of his, from a Telegram client in ``language_code``."""
        self._own_message_id += 1
        message: dict[str, Any] = {
            "message_id": self._own_message_id,
            "date": self._date(),
            "chat": _chat(user_id),
            "from": _user(user_id, first_name, language_code),
            "text": text,
        }
        if text.startswith("/"):
            message["entities"] = [{"type": "bot_command", "offset": 0, "length": len(text.split()[0])}]
        return await self.feed({"message": message})

    async def tap(
        self,
        user_id: int,
        data: str,
        *,
        message_id: int,
        first_name: str = "Learner",
        language_code: str | None = "ru",
    ) -> list[TelegramMethod[Any]]:
        """His tap on a button of the message ``message_id``, from a Telegram client in ``language_code``."""
        texts = {s.message_id: s.text for s in self.chat(user_id)}
        message = {
            "message_id": message_id,
            "date": self._date(),
            "chat": _chat(user_id),
            "from": BOT_USER,
            "text": texts.get(message_id, "?"),
        }
        query = {
            "id": f"q{self._update_id + 1}",
            "from": _user(user_id, first_name, language_code),
            "chat_instance": f"c{user_id}",
            "data": data,
            "message": message,
        }
        return await self.feed({"callback_query": query})

    async def member(self, user_id: int, status: Literal["kicked", "member"]) -> list[TelegramMethod[Any]]:
        kicked = {"status": "kicked", "user": BOT_USER, "until_date": 0}
        member = {"status": "member", "user": BOT_USER}
        old, new = (member, kicked) if status == "kicked" else (kicked, member)
        change = {
            "chat": _chat(user_id),
            "from": _user(user_id),
            "date": self._date(),
            "old_chat_member": old,
            "new_chat_member": new,
        }
        return await self.feed({"my_chat_member": change})

    def chat(self, user_id: int) -> list[Shown]:
        """The bot's messages in his chat, in order, with every accepted edit applied."""
        shown: dict[int, Shown] = {}
        for method, result in zip(self.session.calls, self.session.results):
            if isinstance(method, SendMessage) and method.chat_id == user_id and isinstance(result, Message):
                markup = method.reply_markup
                shown[result.message_id] = Shown(result.message_id, method.text, _buttons(markup), _labels(markup))
            elif isinstance(method, SendAnimation | EditMessageMedia) and method.chat_id == user_id:
                if isinstance(result, Message):
                    markup = method.reply_markup
                    text = result.caption or ""
                    shown[result.message_id] = Shown(result.message_id, text, _buttons(markup), _labels(markup))
            elif (
                isinstance(method, EditMessageText)
                and method.chat_id == user_id
                and result is not None
                and method.message_id in shown
            ):
                markup = method.reply_markup
                shown[method.message_id] = Shown(
                    method.message_id, method.text or "", _buttons(markup), _labels(markup)
                )
        return list(shown.values())

    def last(self, user_id: int) -> Shown:
        return self.chat(user_id)[-1]

    def fail(self, api_method: str, status: int, body: dict[str, Any]) -> None:
        self.session.fail(api_method, status, body)

    async def drain(self) -> int:
        """Every row due at the harness clock: drain_once takes at most one row per learner a pass."""
        sent = 0
        while n := await outbox.drain_once(self.pool, self.bot, self.deps.sender, self.clock()):
            sent += n
        return sent

    async def tick(self) -> TickStats:
        """One worker tick at the harness clock."""
        return await coach.worker.tick.tick(self.pool, self.deps.contents, self.clock())

    def _date(self) -> int:
        return int(self.clock().timestamp())


@pytest.fixture
async def harness(pool: AsyncConnectionPool, contents: ContentCache, content: Content) -> Harness:
    return Harness(pool, contents, content)
