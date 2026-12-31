"""An admin's announcement to every learner of the bot: one row a learner in the outbox, which the web process drains
through its one Sender, within Telegram's limits and after the questions due at the same time. A learner without a
chat, who started in the phone app, gets none."""

from datetime import datetime, timedelta

from psycopg.types.json import Jsonb

from coach.flow.out import Screen, Send, sends_to_json
from coach.store.db import Pool
from coach.store.outbox import PRIORITY

KIND = "announcement"
KEPT_FOR = timedelta(hours=24)  # a row not sent by then is dropped: old news wakes nobody

_REACHED = "blocked_at is null and chat_id is not null"
_COUNT = f"select count(*) as n from coach.learner where {_REACHED}"
# One announcement at a time, so two taps on one button cannot both find it unsent. The number is this lock's own.
_LOCK = "select pg_advisory_xact_lock(7203341185)"
_SENT = """
select 1 from coach.event
 where kind = 'announcement' and learner_id is null
   and data ->> 'chat' = %(chat)s::text and data ->> 'message' = %(message)s::text
"""
_QUEUE = f"""
insert into coach.outbox (learner_id, kind, priority, payload, learner_day, due_at, expires_at)
select id, %(kind)s, %(priority)s, %(payload)s, day, %(now)s, %(until)s
  from coach.learner where {_REACHED} order by id
"""
_NOTE = "insert into coach.event (learner_id, at, kind, data) values (null, %s, 'announcement', %s)"


async def audience(pool: Pool) -> int:
    """How many learners an announcement goes to now: everyone with a chat who has not blocked the bot."""
    async with pool.connection() as conn:
        row = await (await conn.execute(_COUNT)).fetchone()
    assert row is not None, "an aggregate always gives one row"
    return int(row["n"])


async def queue(pool: Pool, html: str, now: datetime, *, chat: int, message: int) -> int | None:
    """Queue ``html`` for the ``audience``, and give how many they are. ``message`` in ``chat`` is the preview the admin
    confirmed: it is sent once, however often its button is tapped, and None says it was sent before. The text itself is
    kept only in the outbox."""
    async with pool.connection() as conn, conn.transaction():
        await conn.execute(_LOCK)
        if await (await conn.execute(_SENT, {"chat": str(chat), "message": str(message)})).fetchone():
            return None
        params = {
            "kind": KIND,
            "priority": PRIORITY[KIND],
            "payload": Jsonb(sends_to_json([Send(Screen(html))])),
            "now": now,
            "until": now + KEPT_FOR,
        }
        queued = (await conn.execute(_QUEUE, params)).rowcount
        await conn.execute(_NOTE, (now, Jsonb({"chat": chat, "message": message, "queued": queued})))
    return queued
