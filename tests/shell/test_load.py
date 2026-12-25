import os
import subprocess
import sys
from pathlib import Path

from coach.store.content import load_content
from tests.shell.conftest import T0
from tests.shell.courses import load_courses

SRC = Path(__file__).resolve().parents[2] / "src"


def run_loader(cwd: Path, *more: str, **env: str) -> subprocess.CompletedProcess[str]:
    """The loader as a developer runs it, from a folder with no .env, given only these variables."""
    return subprocess.run(
        [sys.executable, "-m", "coach.content.load", "--fixture", "--per-theme", "3", *more],
        cwd=cwd,
        env={"PATH": os.environ["PATH"], "PYTHONPATH": str(SRC), **env},
        capture_output=True,
        text=True,
        check=False,
    )


async def test_the_loader_writes_the_fixture_to_the_database_it_is_given(pool, content, tmp_path):
    done = run_loader(tmp_path, COACH_DATABASE_URL=pool.conninfo)
    assert done.returncode == 0, done.stderr
    async with pool.connection() as conn:
        loaded = await load_content(conn)
        live = await (await conn.execute("select count(*) as n from coach.exercise where status = 'live'")).fetchone()
    assert (loaded.version, loaded.map_version, live["n"]) == (content.version + 1, content.map_version, 26 * 3)


def test_the_loader_names_the_missing_database_url(tmp_path):
    done = run_loader(tmp_path)
    assert done.returncode == 1 and "COACH_DATABASE_URL" in done.stderr


def test_the_loader_refuses_a_remote_database_unless_told(tmp_path):
    done = run_loader(tmp_path, COACH_DATABASE_URL="postgresql://u@db.example.invalid:5432/postgres")
    assert done.returncode == 2 and "--allow-remote" in done.stderr  # refused before any connection


def test_the_loader_never_prints_a_malformed_database_url(tmp_path):
    done = run_loader(tmp_path, COACH_DATABASE_URL="postgresql://u:s3cret@[db.example.invalid/postgres")
    assert done.returncode == 1 and "COACH_DATABASE_URL" in done.stderr
    assert "s3cret" not in done.stderr + done.stdout


async def test_the_loader_leaves_out_a_language_only_when_it_is_named(pool, tmp_path):
    whole = await load_courses(pool, T0, "es", "zh")
    done = run_loader(tmp_path, "--drop-language", "zh", COACH_DATABASE_URL=pool.conninfo)
    assert done.returncode == 1 and "--drop-language es" in done.stderr and "nothing was written" in done.stderr
    async with pool.connection() as conn:
        assert (await load_content(conn)).version == whole.version
    both = ("--drop-language", "zh", "--drop-language", "es")
    done = run_loader(tmp_path, *both, COACH_DATABASE_URL=pool.conninfo)
    assert done.returncode == 0, done.stderr
    async with pool.connection() as conn:
        assert (await load_content(conn)).taught == ("en",)
    done = run_loader(tmp_path, "--drop-language", "xx", COACH_DATABASE_URL=pool.conninfo)
    assert done.returncode == 2 and "xx" in done.stderr
