"""Friends (2026-12-10): the friendships, each stored as two rows, one each way; the invite codes; and where a learner
stands for the weekly board. Nothing here reads a level, a theme or an answer: a friend is a name, a streak and the
days he completed."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

import psycopg

from coach.store.db import Conn

_CODE_OWNER = "select id, name, day from coach.learner where invite_code = %s"
_SET_CODE = "update coach.learner set invite_code = %s where id = %s"
_BEFRIEND = (
    "insert into coach.friend (learner_id, friend_id, since) values (%(a)s, %(b)s, %(at)s), (%(b)s, %(a)s, %(at)s)"
    " on conflict do nothing"
)
_FRIEND_IDS = "select friend_id from coach.friend where learner_id = %s order by friend_id"
_STANDINGS = """
select l.id as learner_id, l.name, l.day, l.next_boundary_at,
       coalesce((n.body #>> '{streak,current}')::int, 0) as streak,
       (select max((e.data ->> 'day')::int) from coach.event e
         where e.learner_id = l.id and e.kind = 'day_completed') as last_completed,
       (select count(distinct e.data ->> 'day') from coach.event e
         where e.learner_id = l.id and e.kind = 'day_completed' and e.at >= %(since)s) as days_since
  from coach.learner l
  left join coach.notebook n on n.learner_id = l.id
 where l.id = any(%(ids)s)
 order by l.id
"""


@dataclass(frozen=True)
class CodeOwner:
    """The learner an invite code belongs to."""

    id: int
    name: str | None
    day: int


@dataclass(frozen=True)
class Standing:
    """Where a learner stands, as his rows hold it: his name, his current learner-day and when it ends, the streak his
    notebook holds (the days closed so far: his current day is not among them yet), the last learner-day he completed,
    and how many learner-days he completed since the moment asked about."""

    learner_id: int
    name: str | None
    day: int  # 0 before he has a notebook
    next_boundary_at: datetime | None  # when his current day ends; None before he picked his time
    streak: int  # 0 without a notebook
    last_completed: int | None
    days_since: int

    @property
    def day_completed(self) -> bool:
        """His current learner-day, as stored, is completed: its closing will grow his streak."""
        return self.last_completed is not None and self.last_completed == self.day

    def done_today(self, now: datetime) -> bool:
        """His current day is completed and still running at ``now``."""
        return self.day_completed and self.next_boundary_at is not None and now < self.next_boundary_at


async def code_owner(conn: Conn, code: str) -> CodeOwner | None:
    """The learner whose invite code is ``code``, or None."""
    row = await (await conn.execute(_CODE_OWNER, (code,))).fetchone()
    return None if row is None else CodeOwner(row["id"], row["name"], row["day"])


async def claim_code(conn: Conn, learner_id: int, code: str) -> bool:
    """Give the learner ``code`` as his invite code; False, with nothing changed, when another learner holds it."""
    try:
        async with conn.transaction():  # a savepoint: a code taken already rolls back this update alone
            await conn.execute(_SET_CODE, (code, learner_id))
    except psycopg.errors.UniqueViolation:
        return False
    return True


async def befriend(conn: Conn, a: int, b: int, at: datetime) -> bool:
    """Make ``a`` and ``b`` friends since ``at``, one row each way; False, with nothing changed, when they are already."""
    cursor = await conn.execute(_BEFRIEND, {"a": a, "b": b, "at": at})
    return cursor.rowcount > 0


async def friend_ids(conn: Conn, learner_id: int) -> list[int]:
    """The ids of his friends, in id order."""
    return [row["friend_id"] for row in await (await conn.execute(_FRIEND_IDS, (learner_id,))).fetchall()]


async def standings(conn: Conn, learner_ids: Sequence[int], since: datetime) -> list[Standing]:
    """Where each of these learners stands, in id order, counting the learner-days each completed since ``since``; an
    id with no learner is left out. A learner-day logged complete twice counts once."""
    rows = await (await conn.execute(_STANDINGS, {"ids": list(learner_ids), "since": since})).fetchall()
    return [Standing(**row) for row in rows]
