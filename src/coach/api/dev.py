"""The interface alone, for trying the app on this machine: ``python -m coach.api.dev --port 8787``, on the database of
COACH_DATABASE_URL and without Telegram. No other module imports this one, so what it adds is not in the bot's process.

It works on a database of this machine only and takes no setting from ``.env``, where the live one stands. This machine
alone reaches it, its emulators and simulators too; with ``--host 0.0.0.0`` a phone in the same network does. It has a
clock of its own, which ``POST /dev/clock`` moves forward to the next days, and ``POST /dev/code`` gives a learner of the
bot his code, as the bot would.

With ``--recordings`` it serves the recordings of a folder under /recordings/<language>/, all of them together in the
folder as ``<name>.ogg``, or ``<name>.m4a`` for a phone that asks for that. Their addresses begin with the host the
request came to: an emulator, a simulator and a phone each call this machine by another name."""

import argparse
import os
import re
import sys
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, TypeVar

import psycopg
import uvicorn
from psycopg.conninfo import conninfo_to_dict
from pydantic import Field, ValidationError
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Mount, Route

from coach.api import bodies, privacy
from coach.api.app import World, build
from coach.api.limits import without_end
from coach.settings import Settings
from coach.store import app_sessions
from coach.store.content import ContentCache
from coach.store.db import open_pool
from coach.store.learners import learner_tx

_LOCAL = ("127.0.0.1", "localhost")
_ELSEWHERE = ("PGHOSTADDR", "PGSERVICE")  # what would lead a local address to another machine
_NAME = re.compile(r"[A-Za-z0-9_-]+\.(ogg|m4a)")
_TYPES = {"ogg": "audio/ogg", "m4a": "audio/mp4"}
_B = TypeVar("_B", bound=bodies.Body)


class _Code(bodies.Body):
    tg_user_id: Annotated[int, Field(ge=1, le=bodies.BIGINT)]


class _Days(bodies.Body):
    days: Annotated[int, Field(ge=1, le=366)]


class _Clock:
    """The time now, and the days it was moved forward by."""

    def __init__(self) -> None:
        self.ahead = timedelta()

    def __call__(self) -> datetime:
        return datetime.now(UTC) + self.ahead


def refusal(dsn: str, env: Mapping[str, str]) -> str | None:
    """Why ``dsn`` is not a database of this machine; None when it is one. It never quotes it."""
    try:
        given = conninfo_to_dict(dsn)
    except psycopg.ProgrammingError:
        return "COACH_DATABASE_URL is not a connection string psycopg can read"
    if given.get("host") not in _LOCAL or {"hostaddr", "service"} & given.keys() or set(_ELSEWHERE) & env.keys():
        return f"COACH_DATABASE_URL must name a database of this machine, on {' or '.join(_LOCAL)}"
    return None


def create_app(dsn: str, *, limit: int, recordings: Path | None = None, names_hidden: bool = False) -> Starlette:
    clock = _Clock()

    def audio_url(request: Request) -> str | None:
        return None if recordings is None else f"{request.url.scheme}://{request.url.netloc}/recordings"

    @asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncIterator[None]:
        pool = await open_pool(dsn)
        app.state.world = World(
            pool, ContentCache(names_hidden), clock, limit, Settings.app_min_version, None, audio_url
        )
        try:
            yield
        finally:
            await pool.close()

    async def code(request: Request) -> Response:
        """The code the bot would send the learner with this Telegram user id."""
        said, world = await _body(request, _Code), request.app.state.world
        if said is None:
            return JSONResponse({"error": "bad"}, 400)
        async with learner_tx(world.pool, world.contents, said.tg_user_id, clock()) as tx:
            if tx is None:
                return JSONResponse({"error": "unknown"}, 404)
            return JSONResponse({"code": await app_sessions.new_code(tx)})

    async def move(request: Request) -> Response:
        said = await _body(request, _Days)
        if said is None:
            return JSONResponse({"error": "bad"}, 400)
        clock.ahead += timedelta(days=said.days)
        return JSONResponse({"now": clock().isoformat()})

    async def recording(request: Request) -> Response:
        name = request.path_params["name"]
        kind = _NAME.fullmatch(name)
        path = None if kind is None or recordings is None else recordings / name
        if kind is None or path is None or not path.is_file():
            return JSONResponse({"error": "unknown"}, 404)
        return FileResponse(path, media_type=_TYPES[kind[1]])

    app = Starlette(
        routes=[
            Mount("/v1", build(lambda: app.state.world, without_end())),
            Route(privacy.PATH, privacy.endpoint("someone@example.com")),
            Route("/dev/code", code, methods=["POST"]),
            Route("/dev/clock", move, methods=["POST"]),
            Route("/recordings/{lang}/{name}", recording),
        ],
        lifespan=lifespan,
    )
    return app


async def _body(request: Request, model: type[_B]) -> _B | None:
    try:
        return model.model_validate_json(await request.body())
    except ValidationError:
        return None


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m coach.api.dev", description="The phone app's interface alone.")
    parser.add_argument("--port", type=int, default=8787, help="the port it listens on (default %(default)s)")
    parser.add_argument("--host", default="127.0.0.1", help="0.0.0.0 for a phone in this network (default %(default)s)")
    parser.add_argument("--recordings", type=Path, metavar="DIR", help="a folder of recordings to serve")
    parser.add_argument(
        "--limit", type=int, default=1000, help="how many learners may start in the app (default %(default)s)"
    )
    parser.add_argument("--hide-names", action="store_true", help="hide the names of games, as COACH_HIDE_GAME_NAMES")
    return parser


def _main(argv: list[str], env: Mapping[str, str]) -> int:
    args = _parser().parse_args(argv)
    dsn = env.get("COACH_DATABASE_URL", "")
    why_not = refusal(dsn, env)
    if why_not is not None:
        print(why_not, file=sys.stderr)
        return 2
    if args.recordings is not None and not args.recordings.is_dir():
        print(f"{args.recordings} is no folder", file=sys.stderr)
        return 2
    app = create_app(dsn, limit=args.limit, recordings=args.recordings, names_hidden=args.hide_names)
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:], os.environ))
