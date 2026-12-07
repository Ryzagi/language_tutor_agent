"""Shell test fixtures: one temporary Postgres cluster per run, a template database holding the schema, and a fresh
database cloned from it for every test, reached as the owner role, which is no superuser."""

import asyncio
import uuid
from collections.abc import AsyncIterator, Coroutine, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypeVar

import psycopg
import pytest
from psycopg.rows import dict_row

from coach import devdb
from coach.content.fixture import fixture_exercises, fixture_placement, fixture_themes
from coach.content.model import Content
from coach.store.content import ContentCache, load_content, replace_content
from coach.store.db import Pool, open_pool

T0 = datetime(2026, 12, 7, 6, 0, tzinfo=UTC)  # 07:00 in Berlin
MIGRATIONS = Path(__file__).resolve().parents[2] / "supabase" / "migrations"
TEMPLATE = "coach_template"
FIXTURE_PER_THEME = 12
R = TypeVar("R")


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
