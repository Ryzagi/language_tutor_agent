"""A phone with the app: it asks the interface as the app does, on the clock and the database of the harness's bot. The
status of every answer is checked, and its keys and values against ``SHAPES``, the contract of
``app/src/api/types.ts`` in one table."""

import itertools
import re
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from typing import Any

import httpx
from starlette.applications import Starlette
from starlette.routing import Mount

from coach.api.app import World, build
from coach.store import app_sessions
from coach.store.learners import by_id_tx
from tests.shell.conftest import AUDIO_URL, BOT_USERNAME, T0, Harness


@dataclass(frozen=True)
class Null:
    """What may be null too."""

    of: Any


class Rich:
    """Text with the markup of the contract, which no other text has."""


TAG = re.compile(r"</?(b|i|u|code|blockquote|tg-spoiler)>|<blockquote expandable>")
ENTITY = re.compile(r"&(lt|gt|amp|quot);")
UI = {"ru", "en"}
PLACE = {"n": int, "of": int}
INTEREST = {"id": str, "label": str, "game": bool}
# By the name a shape has in the contract, each key it has, no more and no fewer, with what stands there: a type, a set
# of values, a list of one of these, another shape by its name or as it is written, and ``Null`` for one that may be null.
SHAPES: dict[str, dict[str, Any]] = {
    "Hello": {"open": bool, "bot": Null(str), "min_version": str},
    "SessionResponse": {"token": str, "home": "Home"},
    "Start": {
        "languages": [{"code": str, "name": str, "ready": bool}],
        "language": Null(str),
        "interests": [INTEREST],
        "picked": [str],
        "levels": [{"code": str, "label": str}],
        "test": int,
    },
    "Test": {
        "run": int,
        "n": int,
        "of": int,
        "sentence": str,
        "reading": Null(str),
        "reading_open": bool,
        "options": ["Option"],
    },
    "TestResponse": {"test": Null("Test"), "result": Null({"level": str, "text": Rich})},
    "Home": {
        "step": {"language", "interests", "level", "test", "done"},
        "start": Null("Start"),
        "me": Null("Me"),
        "today": Null("Today"),
        "learning": ["ThemeBar"],
        "words_due": int,
        "cards": ["Card"],
        "min_version": str,
    },
    "Me": {
        "guest": bool,
        "ui": UI,
        "explain": UI,
        "course": str,
        "course_name": str,
        "level": str,
        "interests": [str],
        "interests_offered": [INTEREST],
        "questions": int,
        "questions_next": Null(int),
        "time": str,
        "zone": str,
        "sound": bool,
        "paused": bool,
        "levels": [{"label": str, "act": str}],
    },
    "Today": {
        "day": int,
        "total": int,
        "done": int,
        "finished": bool,
        "extras": int,
        "more": bool,
        "answered": int,
        "right": int,
        "line": Null(Rich),
        "next_at": str,
        "streak": int,
        "record": int,
        "freezes": int,
        "settings_due": bool,
        "hard": Null(str),
        "easy": Null(str),
    },
    "ThemeRef": {"id": str, "title": str},
    "ThemeBar": {"id": str, "title": str, "counter": int, "top": int},
    "Card": {"text": Rich, "buttons": [{"label": str, "act": str, "main": bool}]},
    "ActResponse": {
        "toast": Null(str),
        "cards": ["Card"],
        "question": Null("Question"),
        "test": Null("Test"),
        "me": "Me",
        "today": "Today",
    },
    "Option": {"text": str, "reading": Null(str)},
    "Question": {
        "serial": int,
        "purpose": {"main", "extra", "one_more", "review", "check", "test_out", "level_check"},
        "kind": {"fill_gap", "pick_word", "pick_sentence", "pick_reply", "pick_meaning", "build"},
        "lang": str,
        "sentence": str,
        "cue": Null({"lead": str, "say": str}),
        "reading": Null(str),
        "reading_open": bool,
        "translation": Null(str),
        "options": ["Option"],
        "tiles": [str],
        "fewest": int,
        "spare": bool,
        "sound": Null(str),
        "repeated": bool,
        "rule": bool,
        "card": Null("RuleCard"),
        "run": Null(PLACE),
        "note": Null(Rich),
    },
    "NextResponse": {"question": Null("Question"), "today": "Today", "cards": ["Card"], "toast": Null(str)},
    "Reported": {"toast": str},
    "Answered": {
        "serial": int,
        "outcome": {"right", "wrong", "dont_know"},
        "again": bool,
        "theme": {"id": str, "title": str, "term": Null(str)},
        "full": {"before": str, "filled": Null(str), "after": str},
        "full_reading": Null(str),
        "why": str,
        "mine": Null({"text": str, "reading": Null(str), "why": Null(str)}),
        "others": [{"text": str, "reading": Null(str), "why": str}],
        "also": Null(str),
        "meaning": Null(str),
        "heard_miss": bool,
        "gloss": Null({"word": str, "translation": str}),
        "sound": Null(str),
        "counter": Null({"before": int, "after": int, "top": int, "days_left": Null(int)}),
        "run": Null({**PLACE, "over": bool}),
        "extras": bool,
        "cards": ["Card"],
        "today": "Today",
    },
    "RuleCard": {
        "theme": str,
        "title": str,
        "summary": str,
        "forms": [str],
        "inline": bool,
        "examples": [str],
        "trap": Null(str),
    },
    "Plan": {
        "level": str,
        "passed": int,
        "total": int,
        "active": ["ThemeBar"],
        "paused": ["ThemeBar"],
        "gaps": ["ThemeRef"],
        "themes": ["ThemeCell"],
        "stats": {"answers": int, "right": int, "mistakes": [{"title": str, "hits": int}]},
    },
    "ThemeCell": {
        "id": str,
        "title": str,
        "state": {"passed", "known", "active", "paused", "next", "ahead"},
        "test_out": Null(str),
    },
    "Words": {"total": int, "due": int, "pages": int, "words": ["Word"]},
    "WordsDue": {"words": ["Word"]},
    "Word": {
        "id": int,
        "word": str,
        "translation": str,
        "learned": bool,
        "stage": int,
        "stages": int,
        "due_day": int,
        "example": Null(str),
    },
    "Reviewed": {"due": int},
    "SettingsResponse": {"me": "Me", "today": "Today", "toast": Null(str)},
}
# Every path of the contract under /v1 with the shape of its answer; None: 204, without a body.
PATHS: dict[tuple[str, str], str | None] = {
    ("GET", "/hello"): "Hello",
    ("POST", "/session"): "SessionResponse",
    ("DELETE", "/session"): None,
    ("DELETE", "/me"): None,
    ("GET", "/home"): "Home",
    ("PUT", "/start/language"): "Home",
    ("PUT", "/start/interests"): "Home",
    ("POST", "/start/level"): "Home",
    ("POST", "/test"): "TestResponse",
    ("POST", "/test/answer"): "TestResponse",
    ("POST", "/test/leave"): "TestResponse",
    ("POST", "/act"): "ActResponse",
    ("POST", "/next"): "NextResponse",
    ("POST", "/more"): "NextResponse",
    ("POST", "/later"): "NextResponse",
    ("POST", "/questions/{serial}/answer"): "Answered",
    ("POST", "/questions/{serial}/cannot-listen"): "NextResponse",
    ("GET", "/questions/{serial}/rule"): "RuleCard",
    ("POST", "/questions/{serial}/report"): "Reported",
    ("GET", "/plan"): "Plan",
    ("GET", "/themes/{id}/rule"): "RuleCard",
    ("GET", "/words"): "Words",
    ("GET", "/words/due"): "WordsDue",
    ("POST", "/words/{id}"): "Reviewed",
    ("PATCH", "/settings"): "SettingsResponse",
}


def fits(value: Any, shape: Any, at: str = "") -> None:
    """Fail, naming the place, unless ``value`` is what ``shape`` says."""
    if isinstance(shape, Null):
        if value is not None:
            fits(value, shape.of, at)
    elif isinstance(shape, str):
        fits(value, SHAPES[shape], f"{at}({shape})")
    elif isinstance(shape, dict):
        assert isinstance(value, dict) and value.keys() == shape.keys(), f"{at}: {value!r}"
        for key, inner in shape.items():
            fits(value[key], inner, f"{at}.{key}")
    elif isinstance(shape, list):
        assert isinstance(value, list), f"{at}: {value!r}"
        for n, item in enumerate(value):
            fits(item, shape[0], f"{at}[{n}]")
    elif isinstance(shape, set):
        assert value in shape, f"{at}: {value!r}"
    elif shape is Rich:
        assert type(value) is str and not re.search("[<>]|&(?!amp;|lt;|gt;|quot;)", TAG.sub("", value)), (
            f"{at}: {value!r}"
        )
    else:
        assert type(value) is shape, f"{at}: {value!r}"
        assert shape is not str or not (TAG.search(value) or ENTITY.search(value) or "&#" in value), f"{at}: {value!r}"


def bare(text: str) -> str:
    """A text of the bot as the app shows it on one line: without its tags."""
    return re.sub("<[^>]*>", "", text)


def path_of(method: str, path: str) -> tuple[str, str]:
    """The path of ``PATHS`` that ``path`` is one of: itself without its query, or the one with a name in its place."""
    asked = path.partition("?")[0]
    if (method, asked) in PATHS:
        return method, asked
    for known, pattern in PATHS:
        if known == method and re.fullmatch(re.sub(r"{\w+}", "[^/]+", pattern), asked):
            return known, pattern
    raise AssertionError(f"{method} {path} is not a path of the contract")


@dataclass(eq=False)
class Phone:
    client: httpx.AsyncClient
    token: str | None = None
    name: str | None = "ios/0.1.0"
    address: str | None = None  # where it asks from, as the proxy in front of the bot passes it on
    asked: set[tuple[str, str]] = field(default_factory=set)  # the paths of the contract it has had an answer from

    async def ask(self, method: str, path: str, said: Any = None, *, status: int | None = None) -> Any:
        """The answer to a request, or its refusal when ``status`` is that of one."""
        answer = await self.send(method, path, said)
        kind = PATHS[path_of(method, path)]
        expected = status if status is not None else 204 if kind is None else 200
        assert answer.status_code == expected, f"{method} {path}: {answer.status_code} {answer.text}"
        if expected == 204:
            assert answer.content == b""
            body = None
        else:
            body = answer.json()
            if expected == 200:
                fits(body, kind, path)
            else:
                assert body.keys() in ({"error"}, {"error", "text"}) and all(type(v) is str for v in body.values())
        if expected in (200, 204):
            self.asked.add(path_of(method, path))
        return body

    async def send(self, method: str, path: str, said: Any = None, **options: Any) -> httpx.Response:
        """The bare answer. As the app does, a POST without fields sends an empty object."""
        headers = {} if self.token is None else {"Authorization": f"Bearer {self.token}"}
        if self.name is not None:
            headers["X-Langcher"] = self.name
        if self.address is not None:
            headers["X-Forwarded-For"] = self.address
        if "content" not in options and method not in ("GET", "DELETE"):
            options["json"] = {} if said is None else said
        answer = await self.client.request(
            method, f"/v1{path}", headers={**headers, **options.pop("headers", {})}, **options
        )
        assert answer.headers["Cache-Control"] == "no-store"
        return answer

    async def get(self, path: str, **expected: Any) -> Any:
        return await self.ask("GET", path, **expected)

    async def post(self, path: str, said: Any = None, **expected: Any) -> Any:
        return await self.ask("POST", path, said, **expected)

    async def put(self, path: str, said: Any, **expected: Any) -> Any:
        return await self.ask("PUT", path, said, **expected)

    async def patch(self, said: Any, **expected: Any) -> Any:
        return await self.ask("PATCH", "/settings", said, **expected)

    async def sign_up(self, *, ui: str = "ru", zone: str = "Europe/Moscow", **more: Any) -> Any:
        """A session of its own, of a new learner or with a ``code`` of the bot; the home that came with it."""
        given = await self.post("/session", {"ui": ui, "zone": zone, **more})
        self.token = given["token"]
        return given["home"]

    async def begin(self, level: str = "zero", *, interests: tuple[str, ...] = ("general",)) -> Any:
        """The start gone through at once; the home behind it."""
        await self.sign_up()
        await self.put("/start/language", {"language": "en"})
        await self.put("/start/interests", {"interests": list(interests)})
        return await self.post("/start/level", {"level": level})

    async def answer(self, question: Any, option: int | None = 0, **expected: Any) -> Any:
        """His answer to a question; the fixture's right option is its first, and None is "I don't know"."""
        said = {"dont_know": True} if option is None else {"option": option}
        return await self.post(f"/questions/{question['serial']}/answer", said, **expected)

    async def next(self) -> Any:
        """The question he is asked now."""
        question = (await self.post("/next"))["question"]
        assert question is not None, "a question was expected"
        return question

    async def finish_day(self, option: int | None = 0) -> Any:
        """Every question of today's set answered with ``option``, and the extras on the way; his last answer."""
        answered = None
        while (question := (await self.post("/next"))["question"]) is not None:
            answered = await self.answer(question, option)
        return answered


class App:
    """The interface beside the harness's bot, and phones to ask it with, each from an address of its own."""

    def __init__(self, harness: Harness, **changes: Any) -> None:
        self.harness = harness
        ticks: Iterator[int] = itertools.count()
        self._addresses: Iterator[str] = (f"2001:db8:{n:x}::1" for n in itertools.count(1))
        self.world = World(
            pool=harness.pool,
            contents=harness.contents,
            clock=harness.clock,
            limit=100,
            min_version="0.1.0",
            bot=f"https://t.me/{BOT_USERNAME}?start=app",
            audio_url=lambda request: AUDIO_URL,
            # the harness's clock, and a second between two requests: nobody asks too fast
            monotonic=lambda: (harness.clock() - T0).total_seconds() + next(ticks),
        )
        self.change(**changes)
        asgi = Starlette(routes=[Mount("/v1", build(lambda: self.world))])
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=asgi), base_url="http://app.test")

    def change(self, **changes: Any) -> None:
        self.world = replace(self.world, **changes)

    def phone(self, name: str | None = "ios/0.1.0") -> Phone:
        return Phone(self.client, name=name, address=next(self._addresses))

    async def phone_of(self, learner_id: int) -> Phone:
        """A phone he is signed in on already."""
        async with by_id_tx(self.world.pool, self.world.contents, learner_id, self.world.clock()) as tx:
            assert tx is not None
            token = await app_sessions.open_session(tx, app_sessions.Phone("ios", "0.1.0"))
        return replace(self.phone(), token=token)
