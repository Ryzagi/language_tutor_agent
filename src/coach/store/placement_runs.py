"""Placement runs: one row per placement test he starts (§10), its state kept through the placement codec. At most one
of his runs is unfinished, which a unique index enforces. Every function works inside ``learner_tx``, which already
holds his row locked, so nothing here locks anything else.

An item of a run is one of the test's own questions or an exercise of the stock on one of his topics, which its id says
(``STOCK``, ``coach.store.topic_questions``). No run is deleted while he is here, for it is the only record of what it
asked him, the question he left open included: a run that is dropped or renewed ends without a level."""

from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

from psycopg.types.json import Jsonb

from coach.engine.codec import placement_from_json, placement_to_json
from coach.engine.levels import Level
from coach.engine.placement import Placement
from coach.store.content import STOCK
from coach.store.learners import LearnerTx

_CREATE = "insert into coach.placement_run (learner_id, kind, state, started_at) values (%s, %s, %s, %s) returning id"
_OPEN = (
    "select id, kind, state, open_item, started_at, finished_at, result_level from coach.placement_run"
    " where learner_id = %s and finished_at is null"
)
_ENDED = (
    "select id, kind, state, open_item, started_at, finished_at, result_level from coach.placement_run"
    " where learner_id = %s and id = %s and finished_at is not null and result_level is not null"
)
_SAVE = "update coach.placement_run set state = %s, open_item = %s where id = %s and learner_id = %s"
_FINISH = "update coach.placement_run set finished_at = %s, result_level = %s where id = %s and learner_id = %s"
_DROP = "update coach.placement_run set finished_at = %s where id = %s and learner_id = %s and finished_at is null"
_SEEN = "select state, open_item from coach.placement_run where learner_id = %s"
_RENEW = (
    "insert into coach.placement_run (learner_id, kind, state, open_item, started_at)"
    " select learner_id, kind, state, %s, started_at from coach.placement_run where id = %s and learner_id = %s"
    " returning id"
)
# The ids of the exercises his tests have asked him, as an array of a query with the parameter ``learner``.
ASKED = f"""array(
    select substr(asked.item, {len(STOCK) + 1})::bigint from coach.placement_run run
    cross join lateral (
      select answer -> 'item' ->> 'id' as item from jsonb_array_elements(run.state -> 'answers') answer
      union all select run.open_item
    ) asked
    where run.learner_id = %(learner)s and starts_with(asked.item, '{STOCK}')
  )"""


@dataclass(frozen=True)
class Run:
    id: int
    kind: str  # 'first' or 'retake'
    pl: Placement
    open_item: str | None  # the item id of the open question
    started_at: datetime
    finished_at: datetime | None
    result_level: Level | None


async def create(tx: LearnerTx, kind: str, pl: Placement) -> Run:
    """A new unfinished run of ``kind`` holding ``pl``, started now, with no question open."""
    row = await (await tx.conn.execute(_CREATE, (tx.learner.id, kind, Jsonb(placement_to_json(pl)), tx.now))).fetchone()
    assert row is not None
    return Run(row["id"], kind, pl, None, tx.now, None, None)


async def open_run(tx: LearnerTx) -> Run | None:
    """His one unfinished run, or None."""
    row = await (await tx.conn.execute(_OPEN, (tx.learner.id,))).fetchone()
    return None if row is None else _run(row)


async def ended(tx: LearnerTx, run_id: int) -> Run | None:
    """His run with this id that ended with a level, or None."""
    row = await (await tx.conn.execute(_ENDED, (tx.learner.id, run_id))).fetchone()
    return None if row is None else _run(row)


async def save(tx: LearnerTx, run_id: int, pl: Placement, open_item: str | None) -> None:
    """Store the run's placement and the item of its open question."""
    await tx.conn.execute(_SAVE, (Jsonb(placement_to_json(pl)), open_item, run_id, tx.learner.id))


async def renew(tx: LearnerTx, run: Run, open_item: str) -> Run:
    """``run`` with another question open in place of the one it had, under another id: a button under the question it
    had is then one of a run that is over, and no answer to that question counts as one to this."""
    await drop(tx, run.id)
    row = await (await tx.conn.execute(_RENEW, (open_item, run.id, tx.learner.id))).fetchone()
    assert row is not None, "only a run of his own is renewed"
    return replace(run, id=row["id"], open_item=open_item)


async def finish(tx: LearnerTx, run_id: int, level: Level) -> None:
    """End the run now with ``level``. A question he left open stays named: he has seen it."""
    await tx.conn.execute(_FINISH, (tx.now, int(level), run_id, tx.learner.id))


async def drop(tx: LearnerTx, run_id: int) -> None:
    """End the unfinished run now without a level: nothing is made of it."""
    await tx.conn.execute(_DROP, (tx.now, run_id, tx.learner.id))


async def seen_items(tx: LearnerTx) -> set[str]:
    """Every placement item he answered or was left open on, in any of his runs."""
    seen: set[str] = set()
    for row in await (await tx.conn.execute(_SEEN, (tx.learner.id,))).fetchall():
        seen.update(answer.item.id for answer in placement_from_json(row["state"]).answers)
        if row["open_item"] is not None:
            seen.add(row["open_item"])
    return seen


def _run(row: dict[str, Any]) -> Run:
    level = row["result_level"]
    return Run(
        row["id"],
        row["kind"],
        placement_from_json(row["state"]),
        row["open_item"],
        row["started_at"],
        row["finished_at"],
        None if level is None else Level(level),
    )
