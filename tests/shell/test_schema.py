import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from psycopg.conninfo import make_conninfo

from coach.store.schema import POLL_EVERY_SECONDS, missing_versions, recorded_versions, shipped_versions
from tests.shell.conftest import MIGRATIONS

SRC = Path(__file__).resolve().parents[2] / "src"
SHIPPED = sorted(path.name[:14] for path in MIGRATIONS.glob("*.sql"))
NEWEST = SHIPPED[-1]
SECRET = "s3cret-pw-never-shown"


@pytest.fixture
def image_dir(tmp_path: Path) -> Path:
    """A working directory laid out as the image's: the migrations in supabase/migrations, and no .env."""
    shutil.copytree(MIGRATIONS, tmp_path / "supabase" / "migrations")
    return tmp_path


def run_check(cwd: Path, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
    """The check as the deploy runs it, from ``cwd``, given only these variables."""
    return subprocess.run(
        [sys.executable, "-m", "coach.store.schema", *args],
        cwd=cwd,
        env={"PATH": os.environ["PATH"], "PYTHONPATH": str(SRC), **env},
        capture_output=True,
        text=True,
        check=False,
    )


async def forget(pool, version: str) -> None:
    async with pool.connection() as conn:
        await conn.execute("delete from supabase_migrations.schema_migrations where version = %s", (version,))


async def record(pool, version: str) -> None:
    async with pool.connection() as conn:
        await conn.execute(
            "insert into supabase_migrations.schema_migrations (version, name) values (%s, 'late')", (version,)
        )


def test_the_shipped_versions_are_the_migration_files_oldest_first(tmp_path: Path):
    for name in ("20990101000002_b.sql", "20990101000001_a.sql", "notes.sql", "20990101000003_c.txt"):
        (tmp_path / name).write_text("select 1;")
    assert shipped_versions(tmp_path) == ["20990101000001", "20990101000002"]
    assert shipped_versions(MIGRATIONS) == SHIPPED


async def test_the_database_has_recorded_every_shipped_migration(pool):
    async with pool.connection() as conn:
        assert SHIPPED and set(SHIPPED) <= await recorded_versions(conn)


def test_every_shipped_migration_recorded_exits_0_without_printing_the_connection_string(pool, image_dir):
    dsn = make_conninfo(pool.conninfo, password=SECRET)  # the test cluster trusts local connections
    done = run_check(image_dir, COACH_DATABASE_URL=dsn)
    assert done.returncode == 0, done.stderr
    assert NEWEST in done.stdout
    assert SECRET not in done.stdout + done.stderr and dsn not in done.stdout + done.stderr


async def test_a_missing_migration_exits_1_naming_it_and_the_github_connection(pool, image_dir):
    await forget(pool, NEWEST)
    dsn = make_conninfo(pool.conninfo, password=SECRET)
    done = run_check(image_dir, "--wait", "0", COACH_DATABASE_URL=dsn)
    assert done.returncode == 1
    assert NEWEST in done.stderr and SHIPPED[0] not in done.stderr
    assert "GitHub" in done.stderr and "master" in done.stderr
    assert SECRET not in done.stdout + done.stderr and dsn not in done.stdout + done.stderr


async def test_the_wait_ends_when_the_migration_is_recorded_meanwhile(pool):
    await forget(pool, NEWEST)
    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)
        if len(slept) == 2:
            await record(pool, NEWEST)  # Supabase applies it while the deploy waits

    async with pool.connection() as conn:
        assert await missing_versions(conn, SHIPPED, wait=300, sleep=sleep) == []
    assert slept == [POLL_EVERY_SECONDS, POLL_EVERY_SECONDS]


async def test_the_wait_gives_up_after_the_given_seconds(pool):
    await forget(pool, NEWEST)
    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)

    async with pool.connection() as conn:
        assert await missing_versions(conn, SHIPPED, wait=0, sleep=sleep) == [NEWEST]
        assert slept == []  # no wait asked: one look only
        assert await missing_versions(conn, SHIPPED, wait=2 * POLL_EVERY_SECONDS + 2, sleep=sleep) == [NEWEST]
    assert slept == [POLL_EVERY_SECONDS, POLL_EVERY_SECONDS, 2]


async def test_a_database_without_the_migrations_table_has_recorded_none(pool):
    async with pool.connection() as conn:
        await conn.execute("drop schema supabase_migrations cascade")
        assert await recorded_versions(conn) == set()
        assert await missing_versions(conn, SHIPPED, wait=0, sleep=pytest.fail) == SHIPPED


@pytest.mark.parametrize(
    "dsn",
    [
        f"postgresql://coach_owner:{SECRET}@127.0.0.1:1/coach",  # nothing listens there
        f"postgresql://coach_owner:{SECRET}@[127.0.0.1/coach",  # psycopg's parse error would quote it whole
    ],
    ids=["unreachable", "malformed"],
)
def test_a_database_it_cannot_read_exits_2_without_printing_the_connection_string(image_dir, dsn):
    done = run_check(image_dir, COACH_DATABASE_URL=dsn)
    assert done.returncode == 2
    assert SECRET not in done.stdout + done.stderr and dsn not in done.stdout + done.stderr


def test_without_a_database_url_or_migration_files_it_cannot_check(pool, image_dir, tmp_path_factory):
    unset = run_check(image_dir)
    assert unset.returncode == 2 and "COACH_DATABASE_URL" in unset.stderr
    no_files = run_check(tmp_path_factory.mktemp("empty"), COACH_DATABASE_URL=pool.conninfo)
    assert no_files.returncode == 2 and "supabase/migrations" in no_files.stderr
