"""Learners and the per-learner transaction: ``learner_tx`` locks the learner row, loads his notebook (adopting a newer
theme map and taking the freezes his invited friends left him), and on a clean exit writes back only what changed, with
the engine calls and events it logged. The map it works on, and the one his notebook adopts, is that of the language he
learns.

A language may be left without a live theme for a while (``LearnerTx.course_away``). A notebook is not adopted then: an
empty map would take every theme of it away, and his progress with them. It keeps its themes and its map version, and
is adopted when the language is back.

The row is locked ``for no key update``: his own transactions still run one after the other, while another learner's
transaction may insert a row that refers to his (a friendship, a notice queued for him) without waiting for his. Only
deleting him, or giving him his invite code, takes the stronger lock, until that transaction ends."""

import dataclasses
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, time
from typing import Any
from uuid import UUID

from psycopg import sql
from psycopg.types.json import Jsonb

from coach.content.model import Content
from coach.engine.adopt import adopt_map, full, thin
from coach.engine.codec import CODEC_VERSION, notebook_from_json, notebook_to_json
from coach.engine.levels import Level
from coach.engine.notebook import Notebook
from coach.engine.streak import give_freeze
from coach.store.content import ContentCache, ContentError
from coach.store.db import Conn, Pool

_CREATE = (
    "insert into coach.learner (tg_user_id, chat_id, language_code, created_at) values (%s, %s, %s, %s)"
    " on conflict (tg_user_id) do nothing"
)
_UPSERT_NOTEBOOK = (
    "insert into coach.notebook (learner_id, body, codec_version, map_version, updated_at) values (%s, %s, %s, %s, %s)"
    " on conflict (learner_id) do update set body = excluded.body, codec_version = excluded.codec_version,"
    " map_version = excluded.map_version, updated_at = excluded.updated_at"
)
_INSERT_CALL = (
    "insert into coach.engine_call (learner_id, seq, at, map_version, name, args) values (%s, %s, %s, %s, %s, %s)"
)
_INSERT_EVENT = "insert into coach.event (learner_id, at, kind, data) values (%s, %s, %s, %s)"
_NOTE_FIRST_ANSWER = (
    "insert into coach.theme_total as t (theme_id, first_answers, first_right) values (%s, 1, %s::int)"
    " on conflict (theme_id) do update"
    " set first_answers = t.first_answers + 1, first_right = t.first_right + excluded.first_right"
)
_NOTE_PASS = (
    "insert into coach.theme_total as t (theme_id, passes, answers_to_pass, days_to_pass) values (%s, 1, %s, %s)"
    " on conflict (theme_id) do update"
    " set passes = t.passes + 1, answers_to_pass = t.answers_to_pass + excluded.answers_to_pass,"
    " days_to_pass = t.days_to_pass + excluded.days_to_pass"
)
ACCOUNT_DELETED = "account_deleted"  # the event left by a deleted learner; it says nothing of him
_SHOWN = ("day_card_day", "offer_day")  # the columns written only after Telegram accepted the message
_SIGN_UP_LOCK = 0x636F616368  # "coach": the advisory lock that lets one limited sign-up run at a time


@dataclass(frozen=True)
class Learner:  # one field per column of coach.learner, in column order
    id: int
    tg_user_id: int
    chat_id: int
    language_code: str | None
    lang: str
    created_at: datetime
    onboarding_step: str
    onboarding_at: datetime | None
    followup_sent: bool
    waiting_for: str | None
    interests: tuple[str, ...]
    custom_interest: str | None
    interest_cursor: int
    declared_level: Level | None
    explain_lang: str
    english_offered: bool
    zone: str | None
    local_time: time | None
    next_boundary_at: datetime | None
    day: int
    notified_day: int
    notified_at: datetime | None
    day_card_day: int
    offer_day: int
    reminder_day: int
    missed_notice_day: int
    reports_day: int
    reports_count: int
    streak_note: dict[str, Any] | None
    quiet: bool
    blocked_at: datetime | None
    last_placement_at: datetime | None
    name: str | None  # his Telegram first name, shown to his friends
    invite_code: str | None  # made the first time he opens the friends screen
    invited_by: int | None  # the learner whose link brought him into the bot
    invite_rewarded: bool  # his third completed day gave him and his inviter their freezes
    pending_freezes: int  # freezes his invited friends' third days gave him, not in his notebook yet
    friend_nudge_day: int  # his learner-day on which a friend's finished day last nudged him
    friend_nudges: bool  # a friend's finished day may nudge him; he can turn it off on the friends screen
    weekly_note_at: datetime | None  # when his last weekly note was queued
    weekly_note: bool  # he gets the weekly note; he can turn it off in his profile
    analytics_id: UUID  # random, his name in PostHog (coach.worker.posthog) and used for nothing else
    course_done_day: int  # the last learner-day whose set he finished in a language he left that same day
    course_answered_day: int  # and the last one he answered a question in such a language
    sound: bool  # he is sent recordings; he can turn them all off in his profile
    setup_step: str | None  # what he is still asked after his first questions (coach.flow.onboarding); None: nothing


# His row by the columns his fields name, never by a star: psycopg prepares a query on a connection after a few runs,
# and Postgres refuses a prepared plan whose result columns changed, as a star's do when a migration adds a column.
_COLUMNS = sql.SQL(", ").join(sql.Identifier(f.name) for f in dataclasses.fields(Learner))
_BY_TG_USER = sql.SQL("select {} from coach.learner where tg_user_id = %s for no key update").format(_COLUMNS)
_BY_ID = sql.SQL("select {} from coach.learner where id = %s for no key update").format(_COLUMNS)


@dataclass(frozen=True)
class NewLearner:
    """A stranger to sign up. With ``limit`` he is signed up only while fewer learners than that exist (§21)."""

    chat_id: int
    language_code: str | None
    limit: int | None = None


@dataclass(eq=False)
class LearnerTx:
    """One action on one learner, inside the transaction that holds his row locked."""

    conn: Conn
    content: Content  # read in this transaction; its map is of the language he learns
    now: datetime
    learner: Learner
    nb: Notebook | None
    catchup: Any = None  # a days.Catchup, set by days.advance
    map_version: int = 0  # what his notebook is stored with
    _changed: set[str] = field(default_factory=set, init=False, repr=False)
    _calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list, init=False, repr=False)
    _events: list[tuple[str, dict[str, Any]]] = field(default_factory=list, init=False, repr=False)
    _deleted: bool = field(default=False, init=False, repr=False)

    @property
    def course_away(self) -> bool:
        """The stored content holds no live theme of the language he learns: nothing can be asked, planned or tested,
        and his notebook, when he has one, waits as it is."""
        return not self.content.tmap.themes

    def update(self, **changes: Any) -> None:
        """Change these columns of the learner; only the columns changed this way are written."""
        self.learner = dataclasses.replace(self.learner, **changes)
        self._changed.update(changes)

    def call(self, name: str, **args: Any) -> None:
        """Log an engine call; ``args`` must be JSON-native."""
        self._calls.append((name, args))

    def event(self, kind: str, /, **data: Any) -> None:
        """Log an event; ``kind`` is positional only, so ``data`` may hold a field named "kind"."""
        self._events.append((kind, data))

    def delete(self) -> None:
        """Delete the learner, and with him every row of his, on exit; all that is written is an ``ACCOUNT_DELETED``
        event of nobody, without data."""
        self._deleted = True


@asynccontextmanager
async def learner_tx(
    pool: Pool, contents: ContentCache, tg_user_id: int, now: datetime, *, create: NewLearner | None = None
) -> AsyncIterator[LearnerTx | None]:
    """The transaction on the learner with this Telegram user id, or None for a stranger; with ``create`` a stranger
    is signed up first, unless ``create.limit`` learners exist already: then nobody is created and None is yielded.
    Raises ``ContentError`` when his notebook is on a newer map than any content stored."""
    async with _transaction(pool, contents, _BY_TG_USER, tg_user_id, now, create) as tx:
        yield tx


@asynccontextmanager
async def by_id_tx(
    pool: Pool, contents: ContentCache, learner_id: int, now: datetime
) -> AsyncIterator[LearnerTx | None]:
    """The transaction on the learner with this row id, or None when there is none."""
    async with _transaction(pool, contents, _BY_ID, learner_id, now, None) as tx:
        yield tx


async def stored_language_code(pool: Pool, tg_user_id: int, *, stranger: str | None) -> str | None:
    """The language code stored on the learner with this Telegram user id, read without a lock; ``stranger`` when no
    learner has it."""
    async with pool.connection() as conn:
        query = "select language_code from coach.learner where tg_user_id = %s"
        row = await (await conn.execute(query, (tg_user_id,))).fetchone()
    return stranger if row is None else row["language_code"]


async def count(conn: Conn) -> int:
    row = await (await conn.execute("select count(*) as n from coach.learner")).fetchone()
    assert row is not None
    return int(row["n"])


async def note_first_answer(tx: LearnerTx, theme_id: str, right: bool) -> None:
    """Count a learner's first main answer on this theme in its totals, which keep no learner id (§19). Written in his
    transaction, so it rolls back with his answer."""
    await tx.conn.execute(_NOTE_FIRST_ANSWER, (theme_id, right))


async def note_pass(tx: LearnerTx, theme_id: str, answers: int, days: int) -> None:
    """Count a pass of this theme in its totals, with the main answers and the answer days it took (§19)."""
    await tx.conn.execute(_NOTE_PASS, (theme_id, answers, days))


async def mark_shown(pool: Pool, learner_id: int, **days: int) -> None:
    """Raise ``day_card_day`` and ``offer_day`` to the days given, never lowering one. Any other name: ValueError."""
    unknown = sorted(set(days) - set(_SHOWN))
    if unknown:
        raise ValueError(f"mark_shown sets only {' and '.join(_SHOWN)}, not {', '.join(unknown)}")
    if not days:
        return
    assignments = sql.SQL(", ").join(sql.SQL("{0} = greatest({0}, %s)").format(sql.Identifier(name)) for name in days)
    query = sql.SQL("update coach.learner set {} where id = %s").format(assignments)
    async with pool.connection() as conn:
        await conn.execute(query, [*days.values(), learner_id])


@asynccontextmanager
async def _transaction(
    pool: Pool, contents: ContentCache, select: sql.Composed, key: int, now: datetime, create: NewLearner | None
) -> AsyncIterator[LearnerTx | None]:
    async with pool.connection() as conn, conn.transaction():
        content = await contents.get(conn)
        row = await (await conn.execute(select, (key,))).fetchone()
        if row is None and create is not None and create.limit is not None:
            # One limited sign-up at a time, held to the commit, so the count cannot be passed by two at once.
            await conn.execute("select pg_advisory_xact_lock(%s)", (_SIGN_UP_LOCK,))
            row = await (await conn.execute(select, (key,))).fetchone()  # signed up while this one waited
            if row is None and await count(conn) >= create.limit:
                yield None
                return
        if row is None and create is not None:
            await conn.execute(_CREATE, (key, create.chat_id, create.language_code, now))
            row = await (await conn.execute(select, (key,))).fetchone()
        if row is None:
            yield None
            return
        learner = _learner(row)
        stored = await (
            await conn.execute("select body, map_version from coach.notebook where learner_id = %s", (learner.id,))
        ).fetchone()
        held: Notebook | None = None  # his notebook as it is stored
        loaded: Notebook | None = None  # and as he works on it
        stored_map_version: int | None = None
        adopted_from: int | None = None
        if stored is not None:
            held = loaded = notebook_from_json(stored["body"])
            stored_map_version = stored["map_version"]
            if stored_map_version > content.map_version:  # a load committed after this transaction read the content
                content = await contents.get(conn)
                if stored_map_version > content.map_version:
                    raise ContentError(
                        f"the notebook of learner {learner.id} is on map version {stored_map_version},"
                        f" newer than the stored content's {content.map_version}"
                    )
        content = content.of(learner.lang)
        tx = LearnerTx(conn, content, now, learner, loaded)
        tx.map_version = content.map_version
        if loaded is not None and stored_map_version is not None:
            if tx.course_away:
                tx.map_version = stored_map_version
            else:
                if stored_map_version == tx.map_version:  # the themes it lacks are those ``thin`` left out
                    tx.nb = held = loaded = full(loaded, content.tmap)
                # A notebook of the same version may hold other themes than the map: the code from before there were
                # several languages gave every learner the themes of all of them.
                if stored_map_version < tx.map_version or loaded.progress.keys() != content.tmap.themes.keys():
                    tx.nb = loaded = adopt_map(loaded, content.tmap)
                    adopted_from = stored_map_version
        if adopted_from is not None:
            tx.call("adopt_map", from_map_version=adopted_from)
        _take_pending_freezes(tx)
        yield tx
        if tx._deleted:
            await conn.execute("delete from coach.learner where id = %s", (learner.id,))
            await conn.execute(_INSERT_EVENT, (None, now, ACCOUNT_DELETED, Jsonb({})))
            return
        if tx.nb is not None and (tx.nb is not held or stored_map_version != tx.map_version):
            await conn.execute(
                _UPSERT_NOTEBOOK,
                (
                    learner.id,
                    Jsonb(notebook_to_json(thin(tx.nb, tx.content.tmap))),
                    CODEC_VERSION,
                    tx.map_version,
                    now,
                ),
            )
            tx.update(day=tx.nb.day)
        await _write_learner(conn, tx)
        await _write_calls(conn, tx)
        if tx._events:
            async with conn.cursor() as cur:
                await cur.executemany(
                    _INSERT_EVENT, [(learner.id, now, kind, Jsonb(data)) for kind, data in tx._events]
                )


def _take_pending_freezes(tx: LearnerTx) -> None:
    """The freezes his invited friends' third days left on his row turned into real ones, each through ``give_freeze``
    and logged when it was added; one that does not fit, since he holds the most already, is lost without a word. Kept
    on his row while he has no notebook. Every transaction of his opens here, so none can miss them; the friend's
    transaction that raised them never touches his notebook."""
    pending = tx.learner.pending_freezes
    if pending <= 0 or tx.nb is None:
        return
    streak, added = tx.nb.streak, 0
    for _ in range(pending):
        streak, given = give_freeze(streak)
        if given:
            tx.call("give_freeze")
            added += 1
    if added:
        tx.nb = dataclasses.replace(tx.nb, streak=streak)
    tx.update(pending_freezes=0)
    tx.event("invite_freezes", pending=pending, added=added)


def _learner(row: dict[str, Any]) -> Learner:
    """His row as a ``Learner``, from the columns it has fields for: a column a migration added before the code that
    knows it is left out, so the old code still runs on the new table. A column it needs and the row lacks: KeyError."""
    values = {f.name: row[f.name] for f in dataclasses.fields(Learner)}
    level = values["declared_level"]
    return Learner(
        **{**values, "interests": tuple(values["interests"]), "declared_level": None if level is None else Level(level)}
    )


async def _write_learner(conn: Conn, tx: LearnerTx) -> None:
    """One update of the columns ``tx.update`` changed, in column order."""
    names = [f.name for f in dataclasses.fields(Learner) if f.name in tx._changed]
    if not names:
        return
    assignments = sql.SQL(", ").join(sql.SQL("{} = %s").format(sql.Identifier(name)) for name in names)
    query = sql.SQL("update coach.learner set {} where id = %s").format(assignments)
    await conn.execute(query, [*(_column(getattr(tx.learner, name)) for name in names), tx.learner.id])


async def _write_calls(conn: Conn, tx: LearnerTx) -> None:
    """The logged engine calls, numbered on from the learner's last one."""
    if not tx._calls:
        return
    row = await (
        await conn.execute(
            "select coalesce(max(seq), 0) as seq from coach.engine_call where learner_id = %s", (tx.learner.id,)
        )
    ).fetchone()
    assert row is not None
    async with conn.cursor() as cur:
        await cur.executemany(
            _INSERT_CALL,
            [
                (tx.learner.id, row["seq"] + n, tx.now, tx.content.map_version, name, Jsonb(args))
                for n, (name, args) in enumerate(tx._calls, start=1)
            ],
        )


def _column(value: Any) -> Any:
    """A learner field as its column takes it: a tuple as a list, a dict as JSON, a level as its int."""
    if isinstance(value, tuple):
        return list(value)
    if isinstance(value, dict):
        return Jsonb(value)
    if isinstance(value, Level):
        return int(value)
    return value
