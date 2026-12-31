"""The outbox (§20): the worker enqueues a learner's notifications inside his transaction, and the web process drains
them through its one Sender. A pass takes at most one row per learner, his oldest unsent one, so his rows go out
strictly in order; a row claimed and not closed comes back after two minutes. A row that must not go any more (past
its expiry, its learner blocked, or a question answered or expired meanwhile) is closed as dropped, and so is a row of a
learner without a chat, should one ever be queued."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any

from psycopg.types.json import Jsonb

from coach.flow.out import Send, sends_from_json, sends_to_json
from coach.store.db import Conn, Pool
from coach.store.learners import LearnerTx

if TYPE_CHECKING:
    from aiogram import Bot

    from coach.bot.sender import Sender

log = logging.getLogger(__name__)

PRIORITY: Mapping[str, int] = {"question": 1, "notice": 2, "reminder": 3, "announcement": 4}

_INSERT = (
    "insert into coach.outbox"
    " (learner_id, kind, priority, payload, learner_day, serial, due_at, expires_at, about_learner)"
    " values (%s, %s, %s, %s, %s, %s, %s, %s, %s)"
)
_DROP = """
update coach.outbox o
   set sent_at = %(now)s, last_error = 'dropped'
 where o.id in (
         select d.id
           from coach.outbox d
           join coach.learner l on l.id = d.learner_id
           left join coach.sent s on s.learner_id = d.learner_id and s.serial = d.serial
          where d.sent_at is null and d.due_at <= %(now)s
            and (d.expires_at <= %(now)s or l.blocked_at is not null or l.chat_id is null
                 or (d.kind = 'question' and (s.answered_at is not null or coalesce(s.expired, false))))
            for update of d skip locked)
"""
_CLAIM = """
with claimed as (
    update coach.outbox o
       set claimed_at = %(now)s, attempts = o.attempts + 1
     where o.id in (
             select c.id
               from coach.outbox c
              where c.sent_at is null
                and c.due_at <= %(now)s
                and (c.claimed_at is null or c.claimed_at < %(now)s - interval '2 minutes')
                and not exists (select 1 from coach.outbox e
                                 where e.learner_id = c.learner_id and e.sent_at is null and e.id < c.id)
              order by c.priority, c.due_at, c.id
              limit %(limit)s
                for update skip locked)
    returning o.id, o.learner_id, o.kind, o.priority, o.payload, o.serial, o.due_at, o.expires_at, o.attempts
)
select claimed.id, claimed.learner_id, claimed.kind, claimed.payload, claimed.serial, claimed.expires_at,
       claimed.attempts, l.chat_id, l.blocked_at is not null as blocked,
       coalesce(s.answered_at is not null or s.expired, false) as closed
  from claimed
  join coach.learner l on l.id = claimed.learner_id
  left join coach.sent s on s.learner_id = claimed.learner_id and s.serial = claimed.serial
 order by claimed.priority, claimed.due_at, claimed.id
"""
_DROP_CLAIMED = "update coach.outbox set sent_at = %(now)s, last_error = 'dropped' where id = any(%(ids)s)"
_CLOSE = "update coach.outbox set sent_at = %(now)s where id = %(id)s"
# The row closed and its learner's event in one statement: one event for a row, however often it is closed. His row is
# locked first, as the event's foreign key would do last: a deletion of his data, which goes from his row to the outbox,
# then waits for this or is waited for, and the two never meet in a deadlock. (The count makes the update read ``who``.)
_DONE = """
with who as materialized (
  select l.id from coach.learner l
   where l.id = (select learner_id from coach.outbox where id = %(id)s)
     for key share
), closed as (
  update coach.outbox set sent_at = %(now)s
   where id = %(id)s and sent_at is null and (select count(*) from who) > 0
  returning learner_id, kind
)
insert into coach.event (learner_id, at, kind, data)
select learner_id, %(now)s, 'delivered', jsonb_build_object('what', kind) from closed
"""
_FAILED = "update coach.outbox set last_error = %s where id = %s"
_WITHDRAW = (
    "update coach.outbox set sent_at = %s, last_error = 'dropped'"
    " where learner_id = %s and kind in ('question', 'reminder') and sent_at is null"
)
_PENDING = (
    "select exists (select 1 from coach.outbox where learner_id = %s and serial = %s and sent_at is null) as pending"
)


@dataclass(frozen=True)
class OutboxRow:
    id: int
    learner_id: int
    chat_id: int
    kind: str
    sends: tuple[Send, ...]
    serial: int | None
    attempts: int


async def enqueue(
    conn: Conn,
    learner_id: int,
    kind: str,
    sends: Sequence[Send],
    *,
    learner_day: int,
    due_at: datetime,
    expires_at: datetime,
    serial: int | None = None,
    about: int | None = None,
) -> None:
    """Queue ``sends`` for him as one row of ``kind``; it commits with the caller's transaction. ``about`` is the other
    learner the row names, if any: deleting that learner deletes the row, sent or not. An unknown kind: ValueError."""
    if kind not in PRIORITY:
        raise ValueError(f"an outbox row is one of {', '.join(PRIORITY)}, not {kind!r}")
    payload = Jsonb(sends_to_json(sends))
    params = (learner_id, kind, PRIORITY[kind], payload, learner_day, serial, due_at, expires_at, about)
    await conn.execute(_INSERT, params)


async def withdraw_questions(tx: LearnerTx) -> None:
    """Close his questions and reminders still waiting as dropped: they are of a language he has just left."""
    await tx.conn.execute(_WITHDRAW, (tx.now, tx.learner.id))


async def claim(pool: Pool, now: datetime, limit: int = 25) -> list[OutboxRow]:
    """Up to ``limit`` due rows, by priority, due time and id, each the oldest unsent row of its learner, skipping rows
    another claim holds. Rows that must not go are closed as dropped before the claim selects, so none holds back his
    newer row; a claimed row that turned so meanwhile is closed too and left out. Commits before returning."""
    async with pool.connection() as conn, conn.transaction():
        await conn.execute(_DROP, {"now": now})
        rows = await (await conn.execute(_CLAIM, {"now": now, "limit": limit})).fetchall()
        dropped = [r["id"] for r in rows if _must_not_go(r, now)]
        if dropped:
            await conn.execute(_DROP_CLAIMED, {"now": now, "ids": dropped})
    return [_outbox_row(r) for r in rows if r["id"] not in dropped]


async def done(pool: Pool, row_id: int, now: datetime, *, arrived: bool = True) -> None:
    """Close the row as sent, with the ``delivered`` event of its learner; a row closed already brings no second one.
    ``arrived`` False: Telegram refused every message of the row, so it is closed without the event."""
    async with pool.connection() as conn:
        await conn.execute(_DONE if arrived else _CLOSE, {"now": now, "id": row_id})


async def failed(pool: Pool, row_id: int, error: str) -> None:
    """Keep the error; the row stays claimed, so it is tried again once its two minutes are over."""
    async with pool.connection() as conn:
        await conn.execute(_FAILED, (error, row_id))


async def pending_serial(tx: LearnerTx, serial: int) -> bool:
    """He has an unsent row for the question with this serial."""
    row = await (await tx.conn.execute(_PENDING, (tx.learner.id, serial))).fetchone()
    assert row is not None
    return bool(row["pending"])


async def drain_once(pool: Pool, bot: Bot, sender: Sender, now: datetime, limit: int = 25) -> int:
    """One pass: claim the due rows and deliver each in the background; the number of rows sent. A row whose learner
    blocked the bot is failed, and the next claim drops it; a row whose delivery raised is failed and logged, and his
    later rows wait behind it."""
    sent = 0
    for row in await claim(pool, now, limit):
        try:
            accepted = await sender.deliver_counting(bot, row.chat_id, row.learner_id, row.sends, background=True)
        except Exception as exc:
            log.exception("outbox row %s not sent", row.id)
            await failed(pool, row.id, f"{type(exc).__name__}: {exc}")
            continue
        if accepted is not None:
            await done(pool, row.id, now, arrived=accepted > 0)
            sent += 1
        else:
            await failed(pool, row.id, "blocked")
    return sent


async def drain_forever(
    step: Callable[[], Awaitable[int]],
    waits: Callable[[], tuple[float, float]],
    *,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """Pass after pass, for ever: ``step`` is one pass and gives the number of rows it sent. ``waits`` gives, read
    before every pass, the seconds to wait after a pass that sent something and after one that sent nothing: the queue
    is empty most of the day and every pass asks the database, so the second is the longer. The first pass comes after
    the short wait; a pass that raised is logged and counts as one that sent nothing."""
    sent = 1
    while True:
        busy, idle = waits()
        await sleep(busy if sent else idle)
        try:
            sent = await step()
        except Exception:
            sent = 0
            log.exception("outbox drain failed")


def _must_not_go(row: Mapping[str, Any], now: datetime) -> bool:
    """A claimed row that turned undeliverable before the claim: expired, its learner blocked, or a question closed; or
    one that never was deliverable, since its learner has no chat."""
    undeliverable = row["blocked"] or row["chat_id"] is None
    return bool(row["expires_at"] <= now or undeliverable or (row["kind"] == "question" and row["closed"]))


def _outbox_row(row: Mapping[str, Any]) -> OutboxRow:
    """A claimed row as the drain sends it, from the columns the claim names."""
    return OutboxRow(
        id=row["id"],
        learner_id=row["learner_id"],
        chat_id=row["chat_id"],
        kind=row["kind"],
        sends=sends_from_json(row["payload"]),
        serial=row["serial"],
        attempts=row["attempts"],
    )
