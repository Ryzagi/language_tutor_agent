"""Shell test fixtures: one temporary Postgres cluster per run, a template database holding the schema, and a fresh
database cloned from it for every test, reached as the owner role, which is no superuser."""

import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from pathlib import Path

import psycopg
import pytest

from coach import devdb
from coach.store.db import Pool, open_pool

T0 = datetime(2026, 12, 7, 6, 0, tzinfo=UTC)  # 07:00 in Berlin
MIGRATIONS = Path(__file__).resolve().parents[2] / "supabase" / "migrations"
TEMPLATE = "coach_template"


def admin(cluster: devdb.Cluster, statement: str) -> None:
    """Run ``statement`` as the superuser outside a transaction, as create and drop database need."""
    with psycopg.connect(cluster.dsn(user="postgres"), autocommit=True) as conn:
        conn.execute(statement)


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
        yield cluster
    finally:
        devdb.stop(cluster)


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
