import uuid
from pathlib import Path

import psycopg
import pytest

from coach import devdb
from tests.shell.conftest import MIGRATIONS, admin


@pytest.fixture
def empty_dsn(pg_template):
    name = f"m_{uuid.uuid4().hex[:12]}"
    admin(pg_template, f"create database {name} owner coach_owner")
    yield pg_template.dsn(name)
    admin(pg_template, f"drop database {name} with (force)")


def test_start_on_a_running_cluster_returns_it(pg_template):
    assert devdb.start(pg_template.data_dir) == pg_template


def test_the_api_role_stubs_and_the_owner_role(pg_template):
    with psycopg.connect(pg_template.dsn(user="postgres")) as conn:
        rows = conn.execute(
            "select rolname, rolcanlogin, rolsuper, rolcreatedb from pg_roles where rolname = any(%s) order by 1",
            (["anon", "authenticated", "coach_owner", "service_role"],),
        ).fetchall()
    assert rows == [
        ("anon", False, False, False),
        ("authenticated", False, False, False),
        ("coach_owner", True, False, True),
        ("service_role", False, False, False),
    ]


def test_each_migration_is_applied_once(empty_dsn):
    files = sorted(path.name for path in MIGRATIONS.glob("*.sql"))
    assert devdb.apply_migrations(empty_dsn, MIGRATIONS) == files
    assert devdb.apply_migrations(empty_dsn, MIGRATIONS) == []
    with psycopg.connect(empty_dsn) as conn:
        rows = conn.execute("select version, name from supabase_migrations.schema_migrations order by 1").fetchall()
    assert rows == [(name[:14], name[15:-4]) for name in files]


def test_a_failing_file_is_rolled_back_with_its_record(empty_dsn, tmp_path: Path):
    (tmp_path / "20990101000000_one.sql").write_text("create table one (x int);")
    (tmp_path / "20990101000001_two.sql").write_text("create table two (x int); select 1 / 0;")
    with pytest.raises(psycopg.errors.DivisionByZero):
        devdb.apply_migrations(empty_dsn, tmp_path)
    with psycopg.connect(empty_dsn) as conn:
        exist = conn.execute("select to_regclass('one') is not null, to_regclass('two') is not null").fetchone()
    assert exist == (True, False)
    (tmp_path / "20990101000001_two.sql").write_text("create table two (x int);")
    assert devdb.apply_migrations(empty_dsn, tmp_path) == ["20990101000001_two.sql"]


def test_a_file_without_a_14_digit_version_is_refused(empty_dsn, tmp_path: Path):
    (tmp_path / "init.sql").write_text("select 1;")
    with pytest.raises(ValueError, match="init.sql"):
        devdb.apply_migrations(empty_dsn, tmp_path)
