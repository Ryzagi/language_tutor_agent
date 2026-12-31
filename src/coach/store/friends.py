"""Friends (2026-12-10): the friendships, each stored as two rows, one each way; the removals each learner made,
remembered; the invite codes; where a learner stands for the weekly board; the learner-days he completed; and the
writes one learner's transaction makes to another's row: the freeze his invite earned, and the nudge. Nothing here
reads a level, a theme or an answer: a friend is a name, a streak and the days he completed.

No transaction here ever waits for another learner's row. A learner's own transaction holds his row ``for no key
update`` from its start (``learners.learner_tx``); every lock on another learner's row is taken ``skip locked``, so a row
held by his own transaction, or being deleted, is passed over instead of waited for, and each later statement on that
row (its update, the foreign key of a notice queued for him or of a friendship) is covered by the lock already held.
A friendship's two rows are written and deleted the lower id's first, by whoever makes or ends it, so two transactions
on one friendship meet at its first row and the one that waits there holds no row of it. A removal is one row, the
remover's: written and deleted only in his own transactions, which run one after the other, so none of them waits there
for another learner's."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

import psycopg

from coach.store.db import Conn

# another learner as a ``Peer``: away while he has blocked the bot or gone quiet, and for good without a chat
_PEER = "id, name, day, blocked_at is not null or quiet or chat_id is null as away, language_code"
# key share is enough to refer to him, and conflicts with nothing but his deletion: a code whose owner is being
# deleted is a code nobody holds
_CODE_OWNER = f"select {_PEER} from coach.learner where invite_code = %s for key share skip locked"
_SET_CODE = "update coach.learner set invite_code = %s where id = %s"
# the lower id's row first, whoever makes the friendship: two transactions making the same one both start with the
# same row, so the second waits there holding no row of it, and no cycle can close
_BEFRIEND = (
    "insert into coach.friend (learner_id, friend_id, since)"
    " values (%(low)s, %(high)s, %(at)s), (%(high)s, %(low)s, %(at)s)"
    " on conflict do nothing"
)
_UNFRIEND = "delete from coach.friend where learner_id = %s and friend_id = %s"
_REMEMBER_REMOVED = (
    "insert into coach.friend_removed (learner_id, removed_id, at) values (%s, %s, %s)"
    " on conflict (learner_id, removed_id) do update set at = excluded.at"
)
_FORGET_REMOVED = "delete from coach.friend_removed where learner_id = %s and removed_id = %s"
_REMOVED = "select exists (select from coach.friend_removed where learner_id = %s and removed_id = %s) as yes"
# key share, as for a code's owner: his deletion takes his row for update before its cascade deletes his friendships
# in an order of its own; so it waits for this transaction instead of crossing it, and while it runs his row is
# passed over
_KEEP = "select id from coach.learner where id = %s for key share skip locked"
_FRIEND_IDS = "select friend_id from coach.friend where learner_id = %s order by friend_id"
_FRIENDS_OF = (
    f"select {_PEER} from coach.learner"
    " where id in (select friend_id from coach.friend where learner_id = %s) order by id"
)
_IS_FRIEND = "select exists (select from coach.friend where learner_id = %s and friend_id = %s) as yes"
_FRIEND_COUNT = "select count(*) as n from coach.friend where learner_id = %s"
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
_COMPLETED_DAYS = (
    "select distinct (data ->> 'day')::int as day from coach.event where learner_id = %s and kind = 'day_completed'"
)
_HOLD = f"select {_PEER} from coach.learner where id = %s for no key update skip locked"
_RAISE_PENDING = "update coach.learner set pending_freezes = pending_freezes + 1 where id = %s"
# a friend a finished day may nudge: his friends' nudges on, through the start flow, neither blocked, quiet nor
# paused, with a chat to be nudged in, his current day still running and not completed, and not nudged on it yet
_NUDGEABLE = """
    l.friend_nudges and l.onboarding_step = 'done' and l.blocked_at is null and not l.quiet and l.zone is not null
    and l.chat_id is not null and l.next_boundary_at > %(now)s and l.friend_nudge_day <> l.day
    and not coalesce((n.body ->> 'paused')::boolean, false)
    and not exists (select 1 from coach.event e
                     where e.learner_id = l.id and e.kind = 'day_completed' and (e.data ->> 'day')::int = l.day)
"""
_NUDGE_CANDIDATES = f"""
select l.id as learner_id, l.zone
  from coach.friend f
  join coach.learner l on l.id = f.friend_id
  join coach.notebook n on n.learner_id = l.id
 where f.learner_id = %(me)s and {_NUDGEABLE}
 order by l.id
"""
# each chosen friend's row locked in id order and passed over while another transaction holds it; checked again
# under the lock, then marked nudged on his day
_CLAIM_NUDGES = f"""
update coach.learner c set friend_nudge_day = c.day
 where c.id in (select l.id
                  from coach.learner l
                  join coach.notebook n on n.learner_id = l.id
                 where l.id = any(%(ids)s) and {_NUDGEABLE}
                 order by l.id
                   for no key update of l skip locked)
returning c.id as learner_id, c.day, c.next_boundary_at, c.language_code
"""


@dataclass(frozen=True)
class Peer:
    """Another learner, as one learner's transaction reads him: his id, his name, his current learner-day, whether he
    is away (he blocked the bot, went quiet or has no Telegram, so no notice goes to him), and his language code, which
    picks the language of a notice to him."""

    id: int
    name: str | None
    day: int
    away: bool
    language_code: str | None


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


@dataclass(frozen=True)
class Candidate:
    """A friend a finished day may nudge, with his time zone."""

    learner_id: int
    zone: str


@dataclass(frozen=True)
class Nudged:
    """A friend just marked nudged on his current learner-day, which ends at ``next_boundary_at``, with his language
    code, which picks the language of the nudge."""

    learner_id: int
    day: int
    next_boundary_at: datetime
    language_code: str | None


async def code_owner(conn: Conn, code: str) -> Peer | None:
    """The learner whose invite code is ``code``, his row then held against deletion until this transaction ends; None
    when nobody holds it, or while its owner is being deleted. Never waits."""
    row = await (await conn.execute(_CODE_OWNER, (code,))).fetchone()
    return None if row is None else Peer(**row)


async def claim_code(conn: Conn, learner_id: int, code: str) -> bool:
    """Give the learner ``code`` as his invite code; False, with nothing changed, when another learner holds it."""
    try:
        async with conn.transaction():  # a savepoint: a code taken already rolls back this update alone
            await conn.execute(_SET_CODE, (code, learner_id))
    except psycopg.errors.UniqueViolation:
        return False
    return True


async def befriend(conn: Conn, a: int, b: int, at: datetime) -> bool:
    """Make ``a`` and ``b`` friends since ``at``, one row each way, the lower id's row first; False, with nothing
    changed, when they are already."""
    low, high = sorted((a, b))
    cursor = await conn.execute(_BEFRIEND, {"low": low, "high": high, "at": at})
    return cursor.rowcount > 0


async def keep(conn: Conn, learner_id: int) -> bool:
    """Hold another learner's row against his deletion until this transaction ends, without waiting: False while his
    deletion, or a change of his invite code, holds it this instant, or when he is gone. His own transaction does not
    stop it."""
    return await (await conn.execute(_KEEP, (learner_id,))).fetchone() is not None


async def unfriend(conn: Conn, a: int, b: int) -> bool:
    """End the friendship of ``a`` and ``b``: its two rows deleted, the lower id's first, as ``befriend`` writes them;
    False, with nothing changed, when they are not friends. The other learner's row is held first (``keep``)."""
    low, high = sorted((a, b))
    first = await conn.execute(_UNFRIEND, (low, high))
    second = await conn.execute(_UNFRIEND, (high, low))
    return first.rowcount + second.rowcount > 0


async def remember_removed(conn: Conn, learner_id: int, removed_id: int, at: datetime) -> None:
    """Remember that ``learner_id`` removed ``removed_id`` from his friends at ``at``: written in the remover's own
    transaction, with the removed one's row held (``keep``)."""
    await conn.execute(_REMEMBER_REMOVED, (learner_id, removed_id, at))


async def forget_removed(conn: Conn, learner_id: int, removed_id: int) -> None:
    """Forget that ``learner_id`` removed ``removed_id``, if he did: in the remover's own transaction."""
    await conn.execute(_FORGET_REMOVED, (learner_id, removed_id))


async def removed(conn: Conn, learner_id: int, removed_id: int) -> bool:
    """``learner_id`` removed ``removed_id`` from his friends and has not had him back since."""
    row = await (await conn.execute(_REMOVED, (learner_id, removed_id))).fetchone()
    assert row is not None
    return bool(row["yes"])


async def friend_ids(conn: Conn, learner_id: int) -> list[int]:
    """The ids of his friends, in id order."""
    return [row["friend_id"] for row in await (await conn.execute(_FRIEND_IDS, (learner_id,))).fetchall()]


async def friends_of(conn: Conn, learner_id: int) -> list[Peer]:
    """His friends, in id order, read without a lock."""
    rows = await (await conn.execute(_FRIENDS_OF, (learner_id,))).fetchall()
    return [Peer(**row) for row in rows]


async def is_friend(conn: Conn, learner_id: int, friend_id: int) -> bool:
    """``friend_id`` is one of his friends."""
    row = await (await conn.execute(_IS_FRIEND, (learner_id, friend_id))).fetchone()
    assert row is not None
    return bool(row["yes"])


async def friend_count(conn: Conn, learner_id: int) -> int:
    """How many friends he has."""
    row = await (await conn.execute(_FRIEND_COUNT, (learner_id,))).fetchone()
    assert row is not None
    return int(row["n"])


async def standings(conn: Conn, learner_ids: Sequence[int], since: datetime) -> list[Standing]:
    """Where each of these learners stands, in id order, counting the learner-days each completed since ``since``; an
    id with no learner is left out. A learner-day logged complete twice counts once."""
    rows = await (await conn.execute(_STANDINGS, {"ids": list(learner_ids), "since": since})).fetchall()
    return [Standing(**row) for row in rows]


async def completed_days(conn: Conn, learner_id: int) -> set[int]:
    """The learner-days he completed, as committed: a day logged twice is one day."""
    return {row["day"] for row in await (await conn.execute(_COMPLETED_DAYS, (learner_id,))).fetchall()}


async def hold(conn: Conn, learner_id: int) -> Peer | None:
    """Lock another learner's row for this transaction's writes to it, without waiting: None when his own
    transaction, or anyone else, holds it this instant, or when he is gone."""
    row = await (await conn.execute(_HOLD, (learner_id,))).fetchone()
    return None if row is None else Peer(**row)


async def add_pending_freeze(conn: Conn, learner_id: int) -> None:
    """One more freeze waiting on his row for his own next transaction; his row must be held (``hold``)."""
    await conn.execute(_RAISE_PENDING, (learner_id,))


async def nudge_candidates(conn: Conn, learner_id: int, now: datetime) -> list[Candidate]:
    """His friends a finished day may nudge at ``now``, in id order, read without a lock."""
    rows = await (await conn.execute(_NUDGE_CANDIDATES, {"me": learner_id, "now": now})).fetchall()
    return [Candidate(row["learner_id"], row["zone"]) for row in rows]


async def claim_nudges(conn: Conn, learner_ids: Sequence[int], now: datetime) -> list[Nudged]:
    """Mark these friends nudged on their current learner-days, in id order, each checked again under his row's lock;
    a friend whose row another transaction holds, or who may no longer be nudged, is left out. Never waits."""
    if not learner_ids:
        return []
    rows = await (await conn.execute(_CLAIM_NUDGES, {"ids": list(learner_ids), "now": now})).fetchall()
    return sorted((Nudged(**row) for row in rows), key=lambda nudged: nudged.learner_id)
