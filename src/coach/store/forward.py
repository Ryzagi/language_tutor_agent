"""The learners' events on their way to PostHog (``coach.worker.posthog``): which wait, and the mark of those it took.

An event waits while its ``forwarded_at`` is null, whatever its id, so one committed after an event with a larger id was
sent is still found. Nothing here reads a learner's Telegram ids, name, time zone or own topic: of the topic only
whether there is one."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from coach.store.db import Conn, Pool
from coach.store.topics import CUSTOM

# The person columns of the batch's learners are read once each, however many events each has in it.
_WAITING = """
with batch as materialized (
  select id, learner_id, at, kind, data
  from coach.event
  where forwarded_at is null and learner_id is not null and {which}
  order by id
  limit %(limit)s
), person as materialized (
  select l.id, l.analytics_id, l.language_code, l.explain_lang, l.interests,
    %(custom)s = any(l.interests) and l.custom_interest is not null as own_topic,
    (n.body ->> 'level')::int as level,
    coalesce(n.body ->> 'pending_questions_per_day', n.body ->> 'questions_per_day')::int as per_day
  from coach.learner l
  left join coach.notebook n on n.learner_id = l.id
  where l.id in (select learner_id from batch)
)
select b.id, b.at, b.kind, b.data,
  p.analytics_id, p.language_code, p.explain_lang, p.interests, p.own_topic, p.level, p.per_day
from batch b
join person p on p.id = b.learner_id
order by b.id
"""
_FRESH = _WAITING.format(which="id <> all(%(ids)s::bigint[])")
_THESE = _WAITING.format(which="id = any(%(ids)s::bigint[])")
# A row someone else holds is left out rather than waited for: a learner deleting his data is never kept waiting by this
# and never meets it in a deadlock. Were his deletion undone, the event would be sent again, which is harmless.
_MARK = """
update coach.event set forwarded_at = %(at)s
where id in (select id from coach.event where id = any(%(ids)s::bigint[]) for update skip locked)
"""
_COUNTS = """
select
  count(*) filter (where forwarded_at >= %(week)s and forwarded_at < %(now)s) as week,
  count(*) filter (where forwarded_at >= %(before)s and forwarded_at < %(week)s) as before,
  count(*) filter (where forwarded_at is null and learner_id is not null) as waiting
from coach.event
"""


@dataclass(frozen=True)
class Waiting:
    """An event to send, with what is sent of its learner as he is now."""

    id: int
    at: datetime
    kind: str
    data: Mapping[str, Any]
    analytics_id: UUID
    language_code: str | None
    explain_lang: str
    interests: tuple[str, ...]  # as stored, his own topic among them as ``CUSTOM``
    own_topic: bool
    level: int | None  # None before he has a notebook, as is ``per_day``
    per_day: int | None  # the number he chose last, though it may start tomorrow


@dataclass(frozen=True)
class Forwarded:
    """The founder's report's numbers: the events PostHog took in the week and in the 7 days before, and those waiting."""

    week: int
    before: int
    waiting: int


async def waiting(pool: Pool, limit: int, *, but: Sequence[int] = ()) -> list[Waiting]:
    """The first ``limit`` events that wait, in the order of their ids, without those of the ids ``but``."""
    return await _read(pool, _FRESH, but, limit)


async def still_waiting(pool: Pool, ids: Sequence[int]) -> list[Waiting]:
    """Those of the events ``ids`` that still wait: one whose learner has deleted his data is gone."""
    return await _read(pool, _THESE, ids, len(ids))


async def theme_ids(pool: Pool) -> frozenset[str]:
    """The id of every theme stored, the retired ones too."""
    async with pool.connection() as conn:
        rows = await (await conn.execute("select id from coach.theme")).fetchall()
    return frozenset(row["id"] for row in rows)


async def mark(pool: Pool, ids: Sequence[int], at: datetime) -> None:
    """Record that PostHog took these events."""
    async with pool.connection() as conn:
        await conn.execute(_MARK, {"ids": list(ids), "at": at})


async def counts(conn: Conn, now: datetime, week: timedelta) -> Forwarded:
    params = {"now": now, "week": now - week, "before": now - 2 * week}
    row = await (await conn.execute(_COUNTS, params)).fetchone()
    assert row is not None
    return Forwarded(row["week"], row["before"], row["waiting"])


async def _read(pool: Pool, query: str, ids: Sequence[int], limit: int) -> list[Waiting]:
    async with pool.connection() as conn:
        rows = await (await conn.execute(query, {"ids": list(ids), "limit": limit, "custom": CUSTOM})).fetchall()
    return [Waiting(**{**row, "interests": tuple(row["interests"])}) for row in rows]
