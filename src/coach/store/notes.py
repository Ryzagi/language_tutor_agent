"""A theme's writer notes and the audit's doubts about them, stored on the theme as JSON objects with the dataclasses'
field names, and read back by ``load_content``.

``set_notes`` keeps the notes consistent with the map: every mistake names a tag the theme may use (its own, or one a
live theme of its level or lower owns), or a new tag the notes bring into the map, owned by the theme, of one of the
``FAMILIES``. It keeps them consistent in themselves too: each contrast entry names a form and the tag of one of the
notes' mistakes, and no other entry names that tag; and the mistakes one exercise may offer together share a slot, of
which at least one holds ``SLOT_FEWEST`` or more mistakes."""

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from datetime import datetime

from psycopg.types.json import Jsonb

from coach.content.model import FAMILIES, Content, Doubt, WriterNotes
from coach.engine.levels import Level
from coach.store.content import _snapshot_if_changed, load_content, load_course
from coach.store.db import Conn

MISTAKES = (2, 8)  # the fewest and the most mistakes in a theme's notes
SLOT_FEWEST = 2  # the fewest mistakes of a slot an exercise can be written from; the notes need one such slot
TAG_NAME = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")  # at most MAX_TAG_CHARS characters; a slot's label is named so too
MAX_TAG_CHARS = 40


class NotesError(ValueError):
    """Notes or doubts the store refuses; the message names the theme and what is wrong."""


def usable_tags(content: Content, theme_id: str) -> dict[str, str]:
    """Tag -> family, in map order: the theme's own tags and the tags owned by live themes of its level or lower.
    Raises KeyError for a theme the content does not hold."""
    level = content.themes[theme_id].theme.level
    tmap = content.of(content.themes[theme_id].lang).tmap
    return {
        tag: tmap.families[tag]
        for easier in Level
        if easier <= level
        for theme in tmap.at(easier)
        for tag in theme.tags
    }


async def set_notes(
    conn: Conn, theme_id: str, notes: WriterNotes, new_tags: Mapping[str, str], now: datetime
) -> Content:
    """Store ``notes`` as the writer notes of the live theme ``theme_id``, in place of any notes and doubts stored
    before, and bring ``new_tags`` (tag -> family) into the map, owned by the theme, in one transaction; return the
    content as stored, with the map of the theme's language. A new tag raises the map version, with a snapshot of the
    new map, as a content load does, and the content version by one; a later load keeps it (origin 'notes'). Raises
    ``NotesError`` for notes the map cannot hold, or whose contrast entries do not each name a form and a mistake of
    their own; nothing is written then."""
    async with conn.transaction():
        # Held to the commit, as a content load holds it, so a load and new tags are stored one after the other.
        meta = (
            await (await conn.execute("select version, map_version from coach.content_meta for update")).fetchall()
        )[0]
        content = await load_content(conn)
        _check(content, theme_id, notes, new_tags)
        await conn.execute(  # the doubts were about the notes before these
            "update coach.theme set notes = %s, doubts = null, notes_at = %s where id = %s",
            (Jsonb(asdict(notes)), now, theme_id),
        )
        if new_tags:
            async with conn.cursor() as cur:
                await cur.executemany(
                    "insert into coach.tag (tag, family, theme_id, origin) values (%s, %s, %s, 'notes')",
                    [(tag, family, theme_id) for tag, family in new_tags.items()],
                )
            grown = await load_content(conn)
            map_version = await _snapshot_if_changed(conn, grown.tmap, meta["map_version"], now)
            await conn.execute(
                "update coach.content_meta set version = %s, map_version = %s", (meta["version"] + 1, map_version)
            )
        return await load_course(conn, content.themes[theme_id].lang)


async def set_doubts(conn: Conn, theme_id: str, doubts: Sequence[Doubt], now: datetime) -> None:
    """Store ``doubts`` as the audit's doubts about the notes of theme ``theme_id``, in place of any stored before.
    Raises ``NotesError`` for a theme without notes."""
    rows = await (
        await conn.execute(
            "update coach.theme set doubts = %s, notes_at = %s where id = %s and notes is not null returning id",
            (Jsonb([asdict(doubt) for doubt in doubts]), now, theme_id),
        )
    ).fetchall()
    if not rows:
        raise NotesError(f"theme {theme_id!r} has no notes, so there is nothing to doubt")


async def store_settled(
    conn: Conn, theme_id: str, notes: WriterNotes, new_tags: Mapping[str, str], doubts: Sequence[Doubt], now: datetime
) -> Content:
    """Store settled notes and the doubts that stand about them in one transaction: ``notes`` and ``new_tags`` as
    ``set_notes`` stores them, then ``doubts`` as ``set_doubts`` does, so the notes are never stored without their
    doubts, nor await an audit they had. Return the content as stored, these doubts included. Raises ``NotesError`` as
    ``set_notes`` does; nothing is written then, and the notes and doubts stored before stay."""
    async with conn.transaction():
        content = await set_notes(conn, theme_id, notes, new_tags, now)
        await set_doubts(conn, theme_id, doubts, now)
        return await load_course(conn, content.themes[theme_id].lang)


async def audit_pending(conn: Conn, theme_id: str) -> bool:
    """Whether the theme ``theme_id`` has notes whose doubts were never stored: ``set_notes`` stores notes with no
    doubts at all, and ``set_doubts`` stores them as a list, empty when the audit doubts nothing; so these notes still
    await their audit. False for a theme without notes and for one the store does not hold."""
    row = await (
        await conn.execute(
            "select notes is not null and doubts is null as pending from coach.theme where id = %s", (theme_id,)
        )
    ).fetchone()
    return row is not None and bool(row["pending"])


def _check(content: Content, theme_id: str, notes: WriterNotes, new_tags: Mapping[str, str]) -> None:
    if theme_id not in content.tmap.themes:
        raise NotesError(f"theme {theme_id!r} is not a live theme")
    fewest, most = MISTAKES
    if not fewest <= len(notes.mistakes) <= most:
        raise NotesError(f"the notes of theme {theme_id!r} hold {len(notes.mistakes)} mistakes, not {fewest} to {most}")
    seen: set[str] = set()
    for mistake in notes.mistakes:
        if mistake.tag in seen:
            raise NotesError(f"the notes of theme {theme_id!r} name the tag {mistake.tag!r} twice")
        seen.add(mistake.tag)
    tied: set[str] = set()
    for entry in notes.contrast:
        if not entry.form.strip():
            raise NotesError(f"the notes of theme {theme_id!r} hold a contrast entry with an empty form")
        if entry.tag not in seen:
            raise NotesError(
                f"the contrast entry {entry.form!r} of theme {theme_id!r} names the tag {entry.tag!r}, which none of"
                " its mistakes carries"
            )
        if entry.tag in tied:
            raise NotesError(f"the notes of theme {theme_id!r} tie two contrast entries to the tag {entry.tag!r}")
        tied.add(entry.tag)
    slots = Counter(mistake.slot for mistake in notes.mistakes)
    for slot in slots:
        if not TAG_NAME.fullmatch(slot) or len(slot) > MAX_TAG_CHARS:
            raise NotesError(
                f"the slot {slot!r} of theme {theme_id!r} is not lowercase words and digits joined by hyphens,"
                f" at most {MAX_TAG_CHARS} characters"
            )
    if max(slots.values()) < SLOT_FEWEST:
        raise NotesError(
            f"no slot of the notes of theme {theme_id!r} holds {SLOT_FEWEST} or more mistakes, so no exercise can offer"
            " them together"
        )
    for tag, family in new_tags.items():
        if tag in content.tmap.families:
            raise NotesError(f"the new tag {tag!r} of theme {theme_id!r} is already a tag of the map")
        if not TAG_NAME.fullmatch(tag) or len(tag) > MAX_TAG_CHARS:
            raise NotesError(
                f"the new tag {tag!r} of theme {theme_id!r} is not lowercase words and digits joined by hyphens,"
                f" at most {MAX_TAG_CHARS} characters"
            )
        if family not in FAMILIES:
            raise NotesError(
                f"the new tag {tag!r} of theme {theme_id!r} has the family {family!r}, which is not a family of mistakes"
            )
        if tag not in seen:
            raise NotesError(f"the new tag {tag!r} of theme {theme_id!r} is given, but no mistake names it")
    usable = usable_tags(content, theme_id)
    for mistake in notes.mistakes:
        if mistake.tag not in usable and mistake.tag not in new_tags:
            owner = content.tmap.owner(mistake.tag)
            where = f"owned by {owner!r}, a theme above its level," if owner else "not a tag of the map"
            raise NotesError(
                f"the notes of theme {theme_id!r} name the tag {mistake.tag!r}, which is {where} and not a new tag"
            )
