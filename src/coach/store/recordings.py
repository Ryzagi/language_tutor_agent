"""Telegram's copies of the recordings: the file id a recording was given when Telegram first fetched it from the storage
bucket. A file id is good for one bot alone; one Telegram refuses is replaced when the recording is fetched again."""

from coach.store.db import Pool

_READ = "select tg_file_id from coach.recording where path = %s"
_KEEP = (
    "insert into coach.recording (path, tg_file_id) values (%s, %s)"
    " on conflict (path) do update set tg_file_id = excluded.tg_file_id, stored_at = now()"
)


async def file_id(pool: Pool, path: str) -> str | None:
    """Telegram's file id of the recording at ``path``; None while Telegram has no copy of it."""
    async with pool.connection() as conn:
        row = await (await conn.execute(_READ, (path,))).fetchone()
    return None if row is None else str(row["tg_file_id"])


async def keep(pool: Pool, path: str, tg_file_id: str) -> None:
    """Store the file id Telegram gave the recording at ``path``."""
    async with pool.connection() as conn:
        await conn.execute(_KEEP, (path, tg_file_id))
