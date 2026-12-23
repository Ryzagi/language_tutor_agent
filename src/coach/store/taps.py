"""The event of a tap, and its writing for a button the bot can no longer read, which opens no learner's transaction."""

import logging
from datetime import datetime

import psycopg

from coach.store.db import Pool
from coach.store.learners import stored_language_code

log = logging.getLogger(__name__)

TAP = "tap"  # the event's kind; its data is {"b": <label>}, a label of ``coach.bot.taps``
OLD = "old"  # the label of a button the bot can no longer read

# The learner's language and his event in one statement, so the tap costs the one round trip it did before.
_NOTE_OLD = """
with who as (
  select id, language_code from coach.learner where tg_user_id = %(user)s
), noted as (
  insert into coach.event (learner_id, at, kind, data)
  select id, %(now)s, %(kind)s, jsonb_build_object('b', %(label)s::text) from who
)
select language_code from who
"""


async def note_old(pool: Pool, tg_user_id: int, now: datetime, *, stranger: str | None) -> str | None:
    """Record his tap on an old button and give the language code stored on him; ``stranger``, with nothing recorded,
    when no learner has this Telegram user id. When it cannot be recorded, as for a learner who is just being deleted,
    the language is still read."""
    try:
        async with pool.connection() as conn:
            row = await (
                await conn.execute(_NOTE_OLD, {"user": tg_user_id, "now": now, "kind": TAP, "label": OLD})
            ).fetchone()
    except psycopg.Error as exc:
        log.error("a tap on an old button was not recorded: %s", type(exc).__name__)
        return await stored_language_code(pool, tg_user_id, stranger=stranger)
    return stranger if row is None else row["language_code"]
