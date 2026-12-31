"""The phones signed in to the app, and the one-time codes that let a phone in for a learner of the bot.

Neither a session's token nor a code is stored, and neither is ever logged: the tables hold the sha256 of each, so
whoever reads them can sign in with nothing he finds there.

A session ends when its phone signs out, when he signs all of them out in his chat (``coach.flow.app_code``), and once
nothing was asked with it for ``LASTS``: a learner of the bot then needs a new code. That of a learner without Telegram
is kept for good, since nothing else would bring him back to what is his."""

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from psycopg.types.json import Jsonb

from coach.store.db import Pool
from coach.store.learners import LearnerTx

CODE_LASTS = timedelta(minutes=10)
LASTS = timedelta(days=180)
_LETTERS = "ACDEFGHJKMNPQRTUVWXY34679"  # none that is read as another: 0 and O, 1, I and L, 2 and Z, 5 and S, 8 and B
_CODE_LENGTH = 8
_SEEN_EVERY = timedelta(days=1)  # how often a session's last use is written, since every request asks for its session
_OPENED_EVERY = timedelta(hours=1)  # and how often that the app was opened

_OPEN = (
    "insert into coach.app_session (token_hash, learner_id, created_at, used_at, device, version)"
    " values (%s, %s, %s, %s, %s, %s)"
)
_FIND = (
    "select s.learner_id, s.used_at, s.version, l.tg_user_id is null as guest"
    " from coach.app_session s join coach.learner l on l.id = s.learner_id where s.token_hash = %s"
)
_SEEN = (
    "update coach.app_session set used_at = %s, device = coalesce(%s, device), version = coalesce(%s, version)"
    " where token_hash = %s"
)
_OPENED = (
    "update coach.app_session set opened_at = %s"
    " where token_hash = %s and (opened_at is null or opened_at <= %s) returning learner_id"
)
_KEEP = "update coach.app_session set request = %s, request_at = %s, brought = %s where token_hash = %s"
_KEPT = (
    "select brought from coach.app_session"
    " where token_hash = %s and request = %s and request_at > coalesce(%s::timestamptz, '-infinity')"
)
_CLOSE = "delete from coach.app_session where token_hash = %s"
_CLOSE_ALL = "delete from coach.app_session where learner_id = %s"
_PHONES = "select count(*) as n from coach.app_session where learner_id = %s and used_at > %s"
_NEW_CODE = (
    "insert into coach.login_code (code_hash, learner_id, expires_at) values (%s, %s, %s)"
    " on conflict (learner_id) do update set code_hash = excluded.code_hash, expires_at = excluded.expires_at"
)
_WHOSE = "select learner_id from coach.login_code where code_hash = %s and expires_at > %s"
_TAKE = "delete from coach.login_code where code_hash = %s and learner_id = %s and expires_at > %s returning learner_id"
_WITHDRAW = "delete from coach.login_code where learner_id = %s"


@dataclass(frozen=True)
class Phone:
    """What a request says of the phone it comes from; None for what it does not say."""

    device: str | None  # ios or android
    version: str | None  # the app's


@dataclass(frozen=True)
class Session:
    token_hash: bytes
    learner_id: int
    used_at: datetime
    version: str | None


async def open_session(tx: LearnerTx, phone: Phone) -> str:
    """A session of his for ``phone``: the token it keeps, which nobody can be told again."""
    token = secrets.token_urlsafe(32)
    await tx.conn.execute(_OPEN, (_hash(token), tx.learner.id, tx.now, tx.now, phone.device, phone.version))
    return token


async def find(pool: Pool, token: str, now: datetime) -> Session | None:
    """The session this token opened; None for any other token, and once the phone was signed out or the session has
    ended, which deletes it."""
    async with pool.connection() as conn:
        row = await (await conn.execute(_FIND, (_hash(token),))).fetchone()
        if row is None:
            return None
        guest = row.pop("guest")
        if not guest and now - row["used_at"] >= LASTS:
            await conn.execute(_CLOSE, (_hash(token),))
            return None
    return Session(_hash(token), **row)


async def seen(tx: LearnerTx, session: Session, phone: Phone) -> None:
    """Note that the session was used, at most once a day or when the app's version has changed."""
    updated = phone.version is not None and phone.version != session.version
    if updated or tx.now - session.used_at >= _SEEN_EVERY:
        await tx.conn.execute(_SEEN, (tx.now, phone.device, phone.version, session.token_hash))


async def opened(tx: LearnerTx, session: Session) -> bool:
    """Note that the app was opened on this phone. False when it was within the hour before: the two are one opening."""
    params = (tx.now, session.token_hash, tx.now - _OPENED_EVERY)
    return await (await tx.conn.execute(_OPENED, params)).fetchone() is not None


async def keep(tx: LearnerTx, session: Session, request: str, brought: dict[str, Any]) -> None:
    """Keep what this ``request`` of the phone ``brought`` him, in place of the one kept before it."""
    await tx.conn.execute(_KEEP, (request, tx.now, Jsonb(brought), session.token_hash))


async def kept(
    tx: LearnerTx, session: Session, request: str, *, within: timedelta | None = None
) -> dict[str, Any] | None:
    """What this ``request`` brought when the phone sent it last, for one that comes again since its answer was lost;
    None when another was kept after it, or when it was longer ago than ``within``."""
    since = None if within is None else tx.now - within
    row = await (await tx.conn.execute(_KEPT, (session.token_hash, request, since))).fetchone()
    return None if row is None else row["brought"]


async def close(tx: LearnerTx, session: Session) -> None:
    await tx.conn.execute(_CLOSE, (session.token_hash,))


async def close_all(tx: LearnerTx) -> None:
    """Sign every phone of his out. A code he has not used yet lets nobody in either."""
    await tx.conn.execute(_CLOSE_ALL, (tx.learner.id,))
    await tx.conn.execute(_WITHDRAW, (tx.learner.id,))


async def phones(tx: LearnerTx) -> int:
    """How many phones are signed in as him."""
    row = await (await tx.conn.execute(_PHONES, (tx.learner.id, tx.now - LASTS))).fetchone()
    assert row is not None
    return int(row["n"])


async def new_code(tx: LearnerTx) -> str:
    """A code that lets one phone in as him, as he is shown it: XXXX-XXXX. It takes the place of the one before."""
    code = "".join(secrets.choice(_LETTERS) for _ in range(_CODE_LENGTH))
    await tx.conn.execute(_NEW_CODE, (_hash(code), tx.learner.id, tx.now + CODE_LASTS))
    return f"{code[:4]}-{code[4:]}"


async def whose(pool: Pool, code: str, now: datetime) -> int | None:
    """The learner a code was given to, typed in any case, with or without its dash and with any spaces; None for one
    that was never given, was used, was replaced or has run out."""
    async with pool.connection() as conn:
        row = await (await conn.execute(_WHOSE, (_hash(_typed(code)), now))).fetchone()
    return None if row is None else int(row["learner_id"])


async def take_code(tx: LearnerTx, code: str) -> bool:
    """Use his code up; false when that has happened since ``whose`` was asked."""
    params = (_hash(_typed(code)), tx.learner.id, tx.now)
    return await (await tx.conn.execute(_TAKE, params)).fetchone() is not None


def _typed(code: str) -> str:
    return "".join(ch for ch in code.upper() if ch.isalnum())


def _hash(secret: str) -> bytes:
    return hashlib.sha256(secret.encode()).digest()
