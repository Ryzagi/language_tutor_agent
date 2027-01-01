"""The interface alone on a developer's machine: which databases it takes, and the three things it adds, none of which
the bot's process has."""

import subprocess
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from coach.api import dev
from tests.shell.conftest import make_learner
from tests.shell.phone import Phone
from tests.shell.test_build import practised
from tests.shell.test_listen import PATH, recorded

UID = 1001
NAME = PATH.removeprefix("en/")
HERE = "postgresql://someone:secret@127.0.0.1:5999/coach"


@asynccontextmanager
async def served(pool: Any, host: str = "app.test", **options: Any) -> AsyncIterator[httpx.AsyncClient]:
    app = dev.create_app(pool.conninfo, **{"limit": 10, **options})
    transport = httpx.ASGITransport(app=app)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport, base_url=f"http://{host}") as client,
    ):
        yield client


@pytest.mark.parametrize("dsn", [HERE, "postgresql://localhost/coach", "host=localhost dbname=coach"])
def test_a_database_of_this_machine_is_taken(dsn):
    assert dev.refusal(dsn, {}) is None


@pytest.mark.parametrize(
    ("dsn", "env"),
    [
        ("", {}),
        ("not a connection string", {}),
        ("postgresql:///coach", {}),
        ("postgresql://someone:secret@db.example.com:5432/coach", {}),
        ("postgresql://someone:secret@127.0.0.1,db.example.com/coach", {}),
        ("postgresql://someone:secret@127.0.0.1.example.com/coach", {}),
        ("postgresql://someone:secret@127.0.0.1/coach?hostaddr=203.0.113.9", {}),
        ("postgresql://someone:secret@127.0.0.1/coach?service=live", {}),
        (HERE, {"PGHOSTADDR": "203.0.113.9"}),
        (HERE, {"PGSERVICE": "live"}),
    ],
)
def test_any_other_database_is_refused_without_a_word_of_it(dsn, env, capsys, monkeypatch):
    monkeypatch.setattr(dev.uvicorn, "run", lambda *args, **kwargs: pytest.fail("it started"))
    assert dev._main([], {**env, "COACH_DATABASE_URL": dsn}) == 2
    said = capsys.readouterr().err
    assert "COACH_DATABASE_URL" in said and "secret" not in said and "example" not in said and "203" not in said


def test_it_takes_its_address_from_the_process_alone(capsys, monkeypatch):
    monkeypatch.setattr(dev.uvicorn, "run", lambda *args, **kwargs: pytest.fail("it started"))
    assert dev._main([], {}) == 2 and "COACH_DATABASE_URL" in capsys.readouterr().err


def test_it_listens_to_this_machine_unless_told_otherwise(tmp_path, capsys, monkeypatch):
    started: list[dict[str, Any]] = []
    monkeypatch.setattr(dev.uvicorn, "run", lambda app, **options: started.append(options))
    env = {"COACH_DATABASE_URL": HERE}
    assert dev._main(["--port", "9001", "--recordings", str(tmp_path), "--limit", "0"], env) == 0
    assert dev._main(["--host", "0.0.0.0"], env) == 0
    assert started == [{"host": "127.0.0.1", "port": 9001}, {"host": "0.0.0.0", "port": 8787}]
    assert dev._main(["--recordings", str(tmp_path / "absent")], env) == 2
    assert "is no folder" in capsys.readouterr().err and len(started) == 2


@pytest.mark.parametrize("argv, hidden", [([], False), (["--hide-names"], True)])
def test_it_hides_the_names_of_games_only_when_told_to(monkeypatch, argv, hidden):
    """The pictures for the stores are taken with a server that does."""
    made: list[dict[str, Any]] = []
    monkeypatch.setattr(dev, "create_app", lambda dsn, **options: made.append(options))
    monkeypatch.setattr(dev.uvicorn, "run", lambda app, **options: None)
    assert dev._main(argv, {"COACH_DATABASE_URL": HERE}) == 0
    assert [options["names_hidden"] for options in made] == [hidden]


class AtNoon(datetime):
    """In Moscow, where the phone is. How many days two of them open depends on the hour he starts at: his first one
    lasts from 6 to 30 hours."""

    @classmethod
    def now(cls, tz: Any = None) -> datetime:
        return datetime(2026, 12, 7, 9, tzinfo=UTC)


async def test_a_new_learner_starts_there_and_its_clock_moves_on(pool, monkeypatch):
    monkeypatch.setattr(dev, "datetime", AtNoon)
    async with served(pool) as client:
        phone = Phone(client)
        assert await phone.get("/hello") == {"open": True, "bot": None, "min_version": "0.1.0"}
        await phone.begin("B1")
        await phone.finish_day()
        assert (await phone.get("/home"))["today"]["day"] == 1
        moved = await client.post("/dev/clock", json={"days": 2})
        assert moved.status_code == 200 and moved.json().keys() == {"now"}
        assert (await phone.get("/home"))["today"]["day"] == 3
        for said in ({"days": 0}, {"days": -1}, {"days": "1"}, {}, {"days": 367}):
            assert (await client.post("/dev/clock", json=said)).status_code == 400
        assert (await phone.get("/home"))["today"]["day"] == 3


@pytest.mark.parametrize("hidden", [False, True])
async def test_it_hides_the_names_of_games_when_asked_to(pool, hidden):
    async with served(pool, names_hidden=hidden) as client:
        start = (await Phone(client).sign_up())["start"]
        assert any(each["game"] for each in start["interests"]) is not hidden


async def test_it_gives_the_code_the_bot_would(pool, content):
    await make_learner(pool, content)
    async with served(pool, limit=0) as client:
        given = (await client.post("/dev/code", json={"tg_user_id": UID})).json()
        home = await Phone(client).sign_up(code=given["code"])
        assert home["step"] == "done" and not home["me"]["guest"]
        assert (await client.post("/dev/code", json={"tg_user_id": 5})).status_code == 404
        assert (await client.post("/dev/code", json={"tg_user_id": "5"})).status_code == 400
        assert not (await Phone(client).get("/hello"))["open"]


async def test_the_recordings_are_fetched_where_the_phone_reached_it(pool, content, tmp_path):
    (tmp_path / NAME).write_bytes(b"ogg of it")
    (tmp_path / NAME.replace(".ogg", ".m4a")).write_bytes(b"m4a of it")
    (tmp_path / "notes.txt").write_text("mine")
    await recorded(pool, content)
    await make_learner(pool, content, nb=practised(content), now=datetime.now(UTC))
    async with served(pool, "10.0.2.2:8787", recordings=tmp_path) as client:
        phone = Phone(client)
        code = (await client.post("/dev/code", json={"tg_user_id": UID})).json()["code"]
        await phone.sign_up(code=code)
        question = await phone.next()
        answered = await phone.post(f"/questions/{question['serial']}/answer", {"dont_know": True})
        assert answered["sound"] == f"http://10.0.2.2:8787/recordings/{PATH}"
        fetched = await client.get(answered["sound"])
        assert (fetched.content, fetched.headers["content-type"]) == (b"ogg of it", "audio/ogg")
        fetched = await client.get(answered["sound"].replace(".ogg", ".m4a"), headers={"Range": "bytes=0-2"})
        assert (fetched.status_code, fetched.content, fetched.headers["content-type"]) == (206, b"m4a", "audio/mp4")
        for name in ("absent.ogg", "notes.txt", "..%2Fnotes.txt", "%2e%2e", "a.ogg.txt"):
            assert (await client.get(f"/recordings/en/{name}")).status_code == 404, name


async def test_without_a_folder_no_question_is_one_to_hear(pool, content):
    await recorded(pool, content)
    await make_learner(pool, content, nb=practised(content), now=datetime.now(UTC))
    async with served(pool) as client:
        phone = Phone(client)
        await phone.sign_up(code=(await client.post("/dev/code", json={"tg_user_id": UID})).json()["code"])
        for _ in range(3):
            question = await phone.next()
            assert question["kind"] == "build" and question["sound"] is None and question["sentence"]
            assert (await phone.post(f"/questions/{question['serial']}/answer", {"dont_know": True}))["sound"] is None
        assert (await client.get(f"/recordings/{PATH}")).status_code == 404


def test_the_bot_s_process_does_not_load_it():
    script = "import sys, coach.web.app; print([name for name in sys.modules if name.startswith('coach.api')])"
    root = Path(__file__).resolve().parents[2]
    run = subprocess.run(
        [sys.executable, "-c", script], cwd=root, env={"PYTHONPATH": "src"}, capture_output=True, text=True, check=True
    )
    assert "coach.api.app" in run.stdout and "coach.api.dev" not in run.stdout
