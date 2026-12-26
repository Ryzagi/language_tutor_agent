"""A deploy applies its migration about a minute before the new code starts, so the old processes run on the new
schema with their open connections. psycopg prepares a query on a connection once it ran there ``prepare_threshold``
times, and Postgres refuses a prepared plan whose result columns changed ("cached plan must not change result type"):
a query that reads its columns through a star fails, on that connection, as soon as a column is added. So every query
names its columns."""

import ast
import itertools
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import TypeVar

import pytest

from coach.engine.levels import Level
from coach.engine.notebook import ExerciseRequest, Purpose
from coach.flow.out import Screen, Send
from coach.store import outbox, stock
from coach.store.content import ContentCache
from coach.store.db import Pool, open_pool
from coach.store.learners import by_id_tx, learner_tx
from tests.shell.conftest import T0, make_learner

R = TypeVar("R")
SRC = Path(__file__).resolve().parents[2] / "src" / "coach"
# A projection of every column: select *, returning *, or alias.* (count(*) is none of them).
STAR = re.compile(r"\bselect\s+(?:all\s+|distinct\s+)?\*|\breturning\s+\*|\b[a-z_][a-z0-9_]*\.\*", re.IGNORECASE)


@pytest.fixture
async def one(pool: Pool) -> AsyncIterator[Pool]:
    """A pool of one connection on the test's database: every call through it runs on that same connection."""
    opened = await open_pool(pool.conninfo, min_size=1, max_size=1)
    try:
        yield opened
    finally:
        await opened.close()


async def prepared(one: Pool, run: Callable[[], Awaitable[R]], statement: str) -> R:
    """Runs ``run`` until psycopg has prepared the query holding ``statement`` on the one connection; its last result."""
    async with one.connection() as conn:
        threshold = conn.prepare_threshold
    assert threshold is not None, "psycopg prepares nothing on this connection, so the test would prove nothing"
    for _ in range(threshold + 1):  # prepared on the run after the threshold-th
        result = await run()
    async with one.connection() as conn:
        rows = await (await conn.execute("select statement from pg_prepared_statements")).fetchall()
    assert any(statement in row["statement"] for row in rows), [row["statement"] for row in rows]
    return result


async def add_column(pool: Pool, table: str) -> None:
    """A migration's new column, added from another connection, as the deploy does: an ALTER on the prepared
    connection itself would make psycopg drop its prepared statements."""
    async with pool.connection() as conn:
        await conn.execute(f"alter table {table} add column zz_future text")


async def test_the_learner_by_id_reads_on_after_a_column_is_added(pool, one, content):
    learner = await make_learner(pool, content)
    contents = ContentCache()

    async def read():
        async with by_id_tx(one, contents, learner.id, T0) as tx:
            assert tx is not None
            return tx.learner

    assert await prepared(one, read, "from coach.learner where id = $1") == learner
    await add_column(pool, "coach.learner")
    assert await read() == learner


async def test_the_learner_by_telegram_user_reads_on_after_a_column_is_added(pool, one, content):
    learner = await make_learner(pool, content)
    contents = ContentCache()

    async def read():
        async with learner_tx(one, contents, learner.tg_user_id, T0) as tx:
            assert tx is not None
            return tx.learner

    assert await prepared(one, read, "from coach.learner where tg_user_id = $1") == learner
    await add_column(pool, "coach.learner")
    assert await read() == learner


async def test_the_outbox_claim_reads_on_after_a_column_is_added(pool, one, content):
    learner = await make_learner(pool, content)
    async with pool.connection() as conn:
        await outbox.enqueue(
            conn, learner.id, "notice", [Send(Screen("x"))], learner_day=1, due_at=T0, expires_at=T0 + timedelta(days=1)
        )
    claims = (T0 + timedelta(minutes=3 * n) for n in itertools.count())  # a claim older than two minutes lapses

    async def claim():
        (row,) = await outbox.claim(one, next(claims))
        return row

    before = await prepared(one, claim, "with claimed as")
    await add_column(pool, "coach.outbox")
    assert await claim() == replace(before, attempts=before.attempts + 1)


async def test_a_sent_row_reads_on_after_a_column_is_added(pool, one, content, contents):
    learner = await make_learner(pool, content)
    async with learner_tx(pool, contents, learner.tg_user_id, T0) as tx:
        assert tx is not None
        sent = await stock.reserve(tx, ExerciseRequest(content.tmap.at(Level.B1)[0].id, Purpose.MAIN, serial=1))
    assert sent is not None

    async def read():
        async with by_id_tx(one, ContentCache(), learner.id, T0) as tx:
            assert tx is not None
            return await stock.get_sent(tx, 1)

    assert await prepared(one, read, "from coach.sent s where learner_id = $1 and serial = $2") == sent
    await add_column(pool, "coach.sent")
    assert await read() == sent


def stars(source: str) -> list[tuple[int, str]]:
    """Each star projection in a string of this module source, docstrings aside, with its line, in line order."""
    tree = ast.parse(source)
    docstrings = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
        and node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
    }
    found = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Constant) and isinstance(node.value, str)) or id(node) in docstrings:
            continue
        matches = [m.group() for m in STAR.finditer(node.value)]
        # The same stars in the source text give their lines within a string over several lines; when the source
        # spells one differently (an escape, a split literal), the string's first line stands for all.
        segment = ast.get_source_segment(source, node) or ""
        spelled = list(STAR.finditer(segment))
        if len(spelled) == len(matches):
            found += [(node.lineno + segment[: m.start()].count("\n"), star) for m, star in zip(spelled, matches)]
        else:
            found += [(node.lineno, star) for star in matches]
    return sorted(found)


def test_the_star_finder_finds_each_kind_of_star_and_no_count():
    source = '''
"""A docstring may say select *."""
ONE = "select * from coach.sent"
TWO = (
    "update coach.outbox o set attempts = 1"
    " returning o.*"
)
THREE = """
with x as (select 1)
select x.*, count(*) from x
"""
FOUR = "insert into coach.event (kind) values (%s) RETURNING *"
FIVE = "select count(*) as n from coach.learner"
'''
    assert list(stars(source)) == [(3, "select *"), (6, "o.*"), (10, "x.*"), (12, "RETURNING *")]


def test_no_query_in_the_code_reads_its_columns_through_a_star():
    found = [
        f"{path.relative_to(SRC.parents[1])}:{line}: {star}"
        for path in sorted(SRC.rglob("*.py"))
        for line, star in stars(path.read_text(encoding="utf-8"))
    ]
    assert not found, "name the columns instead (see tests/shell/test_named_columns.py):\n" + "\n".join(found)
