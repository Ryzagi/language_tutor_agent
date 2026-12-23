"""The events on their way to PostHog (``coach.worker.posthog``): which wait, and the mark of those it took. They are the
learners' events and, without a person, those of the server whose kind is one of ``SERVER_EVENTS``.

An event waits while its ``forwarded_at`` is null, whatever its id, so one committed after an event with a larger id was
sent is still found. Nothing here reads a learner's Telegram ids, name, time zone or own topic: of the topic only
whether there is one, and of his chat only whether it is the founder's."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, fields
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from coach.store.db import Conn, Pool
from coach.store.learners import ACCOUNT_DELETED
from coach.store.server_errors import SERVER_ERROR
from coach.store.topics import CUSTOM

# The kinds sent though their event has no learner. An event without a learner of any other kind is never sent.
SERVER_EVENTS = (ACCOUNT_DELETED, SERVER_ERROR)

# The learners' events and the server's, each found by the index of its own and merged by id: whatever waits longest
# goes first, so neither holds the other back. The person columns of the batch's learners are read once each, however
# many events each has in it.
_WAITING = """
with batch as materialized (
  select id, learner_id, at, kind, data from (
    (
      select id, learner_id, at, kind, data
      from coach.event
      where forwarded_at is null and learner_id is not null and {which}
      order by id
      limit %(limit)s
    ) union all (
      select id, learner_id, at, kind, data
      from coach.event
      where forwarded_at is null and learner_id is null and kind = any(%(server)s::text[]) and {which}
      order by id
      limit %(limit)s
    )
  ) as either
  order by id
  limit %(limit)s
), person as materialized (
  select l.id, l.analytics_id, l.language_code, l.explain_lang, l.interests,
    %(custom)s = any(l.interests) and l.custom_interest is not null as own_topic,
    (n.body ->> 'level')::int as level,
    coalesce(n.body ->> 'pending_questions_per_day', n.body ->> 'questions_per_day')::int as per_day,
    coalesce(l.chat_id = %(admin)s::bigint, false) as internal
  from coach.learner l
  left join coach.notebook n on n.learner_id = l.id
  where l.id in (select learner_id from batch)
)
select b.id, b.at, b.kind, b.data,
  p.analytics_id, p.language_code, p.explain_lang, p.interests, p.own_topic, p.level, p.per_day, p.internal
from batch b
left join person p on p.id = b.learner_id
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
  count(*) filter (
    where forwarded_at is null and (learner_id is not null or kind = any(%(server)s::text[]))
  ) as waiting
from coach.event
"""


@dataclass(frozen=True)
class Person:
    """What is sent of a learner, as he is now."""

    analytics_id: UUID
    language_code: str | None
    explain_lang: str
    interests: tuple[str, ...]  # as stored, his own topic among them as ``CUSTOM``
    own_topic: bool
    level: int | None  # None before he has a notebook, as is ``per_day``
    per_day: int | None  # the number he chose last, though it may start tomorrow
    internal: bool  # his is the founder's own chat


@dataclass(frozen=True)
class Waiting:
    """An event to send."""

    id: int
    at: datetime
    kind: str
    data: Mapping[str, Any]
    person: Person | None  # None for an event of the server


@dataclass(frozen=True)
class Forwarded:
    """The founder's report's numbers: the events PostHog took in the week and in the 7 days before, and those waiting."""

    week: int
    before: int
    waiting: int


async def waiting(pool: Pool, limit: int, *, but: Sequence[int] = (), admin: int | None = None) -> list[Waiting]:
    """The first ``limit`` events that wait, in the order of their ids, without those of the ids ``but``. The learner
    whose chat is ``admin`` is the founder."""
    return await _read(pool, _FRESH, but, limit, admin)


async def still_waiting(pool: Pool, ids: Sequence[int], *, admin: int | None = None) -> list[Waiting]:
    """Those of the events ``ids`` that still wait: one whose learner has deleted his data is gone."""
    return await _read(pool, _THESE, ids, len(ids), admin)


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
    params = {"now": now, "week": now - week, "before": now - 2 * week, "server": list(SERVER_EVENTS)}
    row = await (await conn.execute(_COUNTS, params)).fetchone()
    assert row is not None
    return Forwarded(row["week"], row["before"], row["waiting"])


async def _read(pool: Pool, query: str, ids: Sequence[int], limit: int, admin: int | None) -> list[Waiting]:
    params = {"ids": list(ids), "limit": limit, "custom": CUSTOM, "server": list(SERVER_EVENTS), "admin": admin}
    async with pool.connection() as conn:
        rows = await (await conn.execute(query, params)).fetchall()
    return [Waiting(row["id"], row["at"], row["kind"], row["data"], _person(row)) for row in rows]


def _person(row: Mapping[str, Any]) -> Person | None:
    if row["analytics_id"] is None:
        return None
    values = {f.name: row[f.name] for f in fields(Person)}
    return Person(**{**values, "interests": tuple(row["interests"])})
