"""Shell test fixtures: one temporary Postgres cluster per run, a template database holding the schema, and a fresh
database cloned from it for every test, reached as the owner role, which is no superuser."""

import asyncio
import uuid
from collections.abc import AsyncIterator, Coroutine, Iterator
from datetime import UTC, datetime, time
from pathlib import Path
from typing import Any, TypeVar

import psycopg
import pytest
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from coach import devdb
from coach.content.fixture import fixture_exercises, fixture_placement, fixture_themes
from coach.content.model import Content
from coach.engine.codec import CODEC_VERSION, notebook_to_json
from coach.engine.levels import Level
from coach.engine.notebook import Notebook
from coach.engine.schedule import next_notification
from coach.engine.session import new_notebook
from coach.store.content import ContentCache, load_content, replace_content
from coach.store.db import Pool, open_pool
from coach.store.learners import Learner, by_id_tx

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
