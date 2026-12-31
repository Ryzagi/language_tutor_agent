"""The paths of the interface, under /v1: who asks, what he sends, how much he may ask, and every refusal.

A request of a learner is one transaction of his. His session is looked up and his body read before it opens, so nothing
the network does keeps his row locked, and what he does is done at the moment it opens. Whatever goes wrong, the answer
is JSON with a code the app knows and no detail; the log names the path as it is written here, and never a token, a code
or a header."""

import asyncio
import logging
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Hashable, Iterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from typing import TypeVar

import psycopg
from pydantic import ValidationError
from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from coach.api import acts, bodies, views
from coach.api.acts import Answer, Refused, bad
from coach.api.limits import Buckets, Limits, address_of
from coach.api.views import Place
from coach.engine.schedule import zone_ok
from coach.store import app_sessions
from coach.store.app_sessions import Phone, Session
from coach.store.content import ContentCache
from coach.store.db import Pool
from coach.store.learners import LearnerTx, NewAppLearner, SignUpRefused, app_sign_up_tx, by_id_tx, count_in_app

log = logging.getLogger(__name__)

SIGN_UPS_AN_HOUR = 200  # of all addresses together, to spare the database: one address has a number of its own
_MOST_BYTES = 16 * 1024  # of a body
_BODY_SECONDS = 10  # and how long it may take to come: the app gives a request up after 15
_MOST_PAGE = 100_000
_BEARER = re.compile(r"Bearer ([A-Za-z0-9_-]{43})")
_PHONE = re.compile(r"(ios|android)/([0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3})")
_HEADERS = {"Cache-Control": "no-store"}
_UNREAD = (408, 413)  # refused with a part of the body still to come, which is not waited for
_B = TypeVar("_B", bound=bodies.Body)


def _slow() -> Refused:
    return Refused(429, "slow")


@dataclass(frozen=True)
class World:
    """What the interface works with: the bot's own process in production, and ``dev`` on a developer's machine."""

    pool: Pool
    contents: ContentCache
    clock: Callable[[], datetime]
    limit: int  # new learners may start in the app while fewer than that have; 0: only a code of the bot lets one in
    min_version: str  # the oldest app still served
    bot: str | None  # the link on which the bot sends its code
    audio_url: Callable[[Request], str | None]  # where the phone that asks finds the recordings
    monotonic: Callable[[], float] = time.monotonic


@dataclass(eq=False)
class Call:
    """One request, and what is known of the phone it comes from."""

    world: World
    limits: Limits
    request: Request
    phone: Phone = field(init=False)
    address: str = field(init=False)  # what a request is counted by while nobody is known to stand behind it
    session: Session = field(init=False)  # there once ``let_in`` has found it

    def __post_init__(self) -> None:
        said, client = _PHONE.fullmatch(self.request.headers.get("X-Langcher", "")), self.request.client
        self.phone = Phone(*said.groups()) if said else Phone(None, None)
        passed = self.request.headers.getlist("X-Forwarded-For")
        self.address = address_of(None if client is None else client.host, passed)

    @property
    def now(self) -> datetime:
        """The moment it is asked for, and not the one the request was opened at: a body may be long in coming, and
        others may come first."""
        return self.world.clock()

    @property
    def place(self) -> Place:
        return Place(self.world.min_version, self.world.audio_url(self.request))

    def number(self, name: str, most: int = bodies.INT) -> int:
        """A number of the path. One no column could hold names nothing, as any other that nothing of his has."""
        said = self.request.path_params[name]
        if not (said.isascii() and said.isdigit() and len(said) <= len(str(most)) and int(said) <= most):
            raise Refused(404, "gone")
        return int(said)

    def page(self) -> int:
        said = self.request.query_params.get("page", "0")
        if not (said.isascii() and said.isdigit() and len(said) <= len(str(_MOST_PAGE))):
            raise bad()
        return min(int(said), _MOST_PAGE)

    async def body(self, model: type[_B]) -> _B:
        """What he sent, read to its end and checked; an empty body is one without fields. One that does not come is
        given up, and the app sends it again as it does when the server is away."""
        length = self.request.headers.get("Content-Length", "")
        if length.isascii() and length.isdigit() and (len(length) > len(str(_MOST_BYTES)) or int(length) > _MOST_BYTES):
            raise Refused(413, "bad")
        sent = bytearray()
        try:
            async with asyncio.timeout(_BODY_SECONDS):
                async for part in self.request.stream():
                    sent += part
                    if len(sent) > _MOST_BYTES:
                        raise Refused(413, "bad")
        except TimeoutError:
            raise Refused(408, "down") from None
        try:
            return model.model_validate_json(bytes(sent) or b"{}")
        except ValidationError:
            raise bad() from None  # its text would quote what he sent

    def stranger(self) -> None:
        """Count the request by its address, before anything is read for it."""
        if not self.limits.strangers.take(self.address, self.world.monotonic()):
            raise _slow()

    @contextmanager
    def counted(self, by: Buckets, key: Hashable, counts: Callable[[Refused | None], bool]) -> Iterator[None]:
        """One of ``key``'s places in ``by``, taken at once, so that many requests at the same time are counted too, and
        given back unless ``counts`` says so of the refusal the request ended with, None when it was served. One that
        failed never counts."""
        if not by.take(key, self.world.monotonic()):
            raise _slow()
        kept = False
        try:
            yield
            kept = counts(None)
        except Refused as refused:
            kept = counts(refused)
            raise
        finally:
            if not kept:
                by.give_back(key, self.world.monotonic())

    @asynccontextmanager
    async def door(self) -> AsyncIterator[None]:
        """The connection for finding out who asks: for one request of an address at a time, and never one of those that
        learners' own requests wait for."""
        async with self.limits.lookups.of(self.address), self.limits.door:
            yield

    async def let_in(self) -> None:
        """Find the session this phone asks with, unless its learner has asked too much. Only a request that is refused
        here counts for its address."""
        token = _BEARER.fullmatch(self.request.headers.get("Authorization", ""))
        if token is None:
            raise Refused(401, "session")
        with self.counted(self.limits.strangers, self.address, lambda refused: refused is not None):
            async with self.door():
                session = await app_sessions.find(self.world.pool, token[1], self.now)
            if session is None:
                raise Refused(401, "session")
            if not self.limits.of_learner(session.learner_id, self.world.monotonic()):
                raise _slow()
        self.session = session

    async def of_his(
        self, act: Callable[[LearnerTx], Awaitable[Answer]], *, started: bool = True, course: bool = True
    ) -> Answer:
        """``act`` in the transaction of the learner who was let in, once the days he crossed are open. ``started``:
        only when he is through the start; ``course``: not while his course is away. What the bot waits to have typed it
        goes on waiting for."""
        world, session = self.world, self.session
        async with (
            self.limits.turns.of(session.learner_id),
            self.limits.connections,
            by_id_tx(world.pool, world.contents, session.learner_id, self.now) as tx,
        ):
            if tx is None:  # deleted since his session was looked up, and the session with him
                raise Refused(401, "session")
            waiting_for = tx.learner.waiting_for
            await app_sessions.seen(tx, session, self.phone)
            await acts.enter(tx)
            if started and views.step(tx) != "done":
                return Refused(409, "start")
            away = acts.course_away(tx) if course else None
            answer = await act(tx) if away is None else away
            if tx.learner.waiting_for != waiting_for:
                tx.update(waiting_for=waiting_for)
            return answer


async def _closed(call: Call) -> Refused | None:
    """Why nobody new may start in the app now; None while he may. The learners are counted once a minute at most."""
    world, kept = call.world, call.limits.in_app
    if world.limit == 0:
        return Refused(403, "full")
    counted = kept.get(world.monotonic())
    if counted is None:
        async with call.door():
            counted = kept.get(world.monotonic())  # by another who stood here first
            if counted is None:
                async with world.pool.connection() as conn:
                    counted = await count_in_app(conn, call.now)
                kept.put(counted, world.monotonic())
    learners, lately = counted
    if learners >= world.limit:
        return Refused(403, "full")
    if lately >= SIGN_UPS_AN_HOUR or not call.limits.sign_ups.has(call.address, world.monotonic()):
        return _slow()
    return None


async def _hello(call: Call) -> Answer:
    call.stranger()
    is_open = await _closed(call) is None
    return {"open": is_open, "bot": call.world.bot, "min_version": call.world.min_version}


async def _sign_in(call: Call) -> Answer:
    """A new learner, or the one the bot gave this code to."""
    call.stranger()
    said = await call.body(bodies.SignIn)
    return await (_sign_up(call, said) if said.code is None else _by_code(call, said.code))


async def _sign_up(call: Call, said: bodies.SignIn) -> Answer:
    """A new learner, who alone counts for his address: one who was not let in may come again."""
    world, limits = call.world, call.limits
    closed = await _closed(call)
    if closed is not None:
        raise closed
    with call.counted(limits.sign_ups, call.address, lambda refused: refused is None):
        if not limits.of_everybody(world.monotonic()):
            raise _slow()
        new = NewAppLearner(said.ui, said.zone if zone_ok(said.zone) else None, world.limit, SIGN_UPS_AN_HOUR)
        try:
            async with (
                limits.sign_up,
                limits.connections,
                app_sign_up_tx(world.pool, world.contents, new, call.now) as tx,
            ):
                answer = await acts.sign_up(tx, call.place, call.phone)
        except SignUpRefused as refused:
            raise (Refused(403, "full") if refused.full else _slow()) from None
        finally:
            limits.in_app.forget()
    return answer


async def _by_code(call: Call, code: str) -> Answer:
    """The learner of the bot this code was given to. A wrong one counts for its address, and with those of all."""

    def wrong(refused: Refused | None) -> bool:
        return refused is not None and refused.error == "code"

    world, limits = call.world, call.limits
    with call.counted(limits.wrong_codes, call.address, wrong), call.counted(limits.all_wrong_codes, None, wrong):
        async with call.door():
            learner_id = await app_sessions.whose(world.pool, code, call.now)
        if learner_id is None:
            raise Refused(404, "code")
        if not limits.of_learner(learner_id, world.monotonic()):
            raise _slow()
        async with (
            limits.turns.of(learner_id),
            limits.connections,
            by_id_tx(world.pool, world.contents, learner_id, call.now) as tx,
        ):
            if tx is None:
                raise Refused(404, "code")
            answer = await acts.sign_in(tx, call.place, call.phone, code)
    return answer


async def _forget(call: Call) -> Answer:
    await call.let_in()
    answer = await call.of_his(acts.forget, started=False, course=False)
    call.limits.in_app.forget()  # his place may be free now
    return answer


@dataclass(frozen=True)
class _Path:
    method: str
    path: str
    run: Callable[[Call], Awaitable[Answer]]


def _his(
    method: str,
    path: str,
    model: type[_B],
    act: Callable[[LearnerTx, Call, _B], Awaitable[Answer]],
    *,
    started: bool = True,
    course: bool = True,
) -> _Path:
    """The path of a learner who is signed in: ``act`` runs in his transaction, as ``Call.of_his`` says, with what he
    sent, a ``model``."""

    async def run(call: Call) -> Answer:
        await call.let_in()
        said = model() if method in ("GET", "DELETE") else await call.body(model)
        return await call.of_his(lambda tx: act(tx, call, said), started=started, course=course)

    return _Path(method, path, run)


_N = bodies.Nothing
_PATHS: tuple[_Path, ...] = (
    _Path("GET", "/hello", _hello),
    _Path("POST", "/session", _sign_in),
    _his("DELETE", "/session", _N, lambda tx, c, _: acts.sign_out(tx, c.session), started=False, course=False),
    _Path("DELETE", "/me", _forget),
    _his(
        "GET",
        "/home",
        _N,
        lambda tx, c, _: acts.home(tx, c.place, c.session, c.phone, opened=c.request.query_params.get("open") == "1"),
        started=False,
    ),
    _his(
        "PUT",
        "/start/language",
        bodies.Language,
        lambda tx, c, said: acts.language(tx, c.place, said.language),
        started=False,
    ),
    _his(
        "PUT",
        "/start/interests",
        bodies.Interests,
        lambda tx, c, said: acts.interests(tx, c.place, said.interests),
        started=False,
    ),
    _his("POST", "/start/level", bodies.Level, lambda tx, c, said: acts.level(tx, c.place, said.level), started=False),
    _his("POST", "/test", _N, lambda tx, _, __: acts.test(tx), started=False),
    _his(
        "POST",
        "/test/answer",
        bodies.TestAnswer,
        lambda tx, _, said: acts.test_answer(tx, said.run, said.n, said.option),
        started=False,
    ),
    _his("POST", "/test/leave", bodies.TestLeave, lambda tx, _, said: acts.test_leave(tx, said.run), started=False),
    _his("POST", "/act", bodies.Act, lambda tx, c, said: acts.act(tx, c.place, c.session, said.act)),
    _his("POST", "/next", _N, lambda tx, c, _: acts.next_question(tx, c.place)),
    _his("POST", "/more", _N, lambda tx, c, _: acts.more(tx, c.place)),
    _his("POST", "/later", _N, lambda tx, c, _: acts.later(tx, c.place)),
    _his(
        "POST",
        "/questions/{serial}/answer",
        bodies.Answer,
        lambda tx, c, said: acts.answer(tx, c.place, c.session, c.number("serial"), said),
    ),
    _his(
        "POST",
        "/questions/{serial}/cannot-listen",
        _N,
        lambda tx, c, _: acts.cannot_listen(tx, c.place, c.number("serial")),
    ),
    _his("GET", "/questions/{serial}/rule", _N, lambda tx, c, _: acts.question_rule(tx, c.number("serial"))),
    _his("POST", "/questions/{serial}/report", _N, lambda tx, c, _: acts.report(tx, c.number("serial"))),
    _his("GET", "/themes/{id}/rule", _N, lambda tx, c, _: acts.theme_rule(tx, c.request.path_params["id"])),
    _his("GET", "/plan", _N, lambda tx, _, __: views.plan(tx)),
    _his("GET", "/words", _N, lambda tx, c, _: views.words_page(tx, c.page())),
    _his("GET", "/words/due", _N, lambda tx, _, __: views.words_due(tx)),
    _his(
        "POST",
        "/words/{id}",
        bodies.Review,
        lambda tx, c, said: acts.review_word(tx, c.number("id", bodies.BIGINT), said),
    ),
    _his("PATCH", "/settings", bodies.Settings, lambda tx, _, said: acts.settings(tx, said)),
)


def build(world: Callable[[], World], limits: Limits | None = None) -> Starlette:
    """The interface, to be mounted at /v1. ``world`` is asked for with every request: what it holds is there only once
    the process has started. ``limits``: other than those everybody has."""
    limits = Limits() if limits is None else limits

    def route(path: _Path) -> Route:
        async def endpoint(request: Request) -> Response:
            try:
                answer = await path.run(Call(world(), limits, request))
            except Refused as refused:
                answer = refused
            except ClientDisconnect:  # nobody is left to answer
                answer = bad()
            except psycopg.OperationalError as exc:
                log.warning("%s /v1%s: the database is unavailable (%s)", path.method, path.path, type(exc).__name__)
                answer = Refused(503, "down")
            except Exception:
                log.exception("%s /v1%s failed", path.method, path.path)
                answer = Refused(500, "fault")
            return _response(answer)

        return Route(path.path, endpoint, methods=[path.method])

    app = Starlette(routes=[route(path) for path in _PATHS], exception_handlers={HTTPException: _unknown})
    app.router.redirect_slashes = False
    return app


def _response(answer: Answer) -> Response:
    if answer is None:
        return Response(status_code=204, headers=_HEADERS)
    if isinstance(answer, Refused):
        said = {"error": answer.error} if answer.text is None else {"error": answer.error, "text": answer.text}
        ends = {"Connection": "close"} if answer.status in _UNREAD else {}
        return JSONResponse(said, answer.status, {**_HEADERS, **ends})
    return JSONResponse(answer, headers=_HEADERS)


async def _unknown(request: Request, exc: Exception) -> Response:
    """A path, or a method of one, that is not here."""
    return _response(Refused(exc.status_code if isinstance(exc, HTTPException) else 404, "unknown"))
