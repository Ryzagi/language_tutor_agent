"""``python -m coach.content.notes_load (--file PATH | --pack) [--dry-run] [--allow-remote]``: store the writer notes
of a hand-written notes file, or those of the course pack, as the settled notes of the themes it names, in the database
``COACH_DATABASE_URL`` names, read from the process environment over a ``.env`` in the working directory.

The file is a JSON list with an object for each theme, in the shape of the map's cards: its ``id``, its ``notes``
(``tests``, ``mistakes``, ``contrast``, ``both_fine``) and, when it is not grammar, its ``type``. Each mistake gives its
``tag``, its ``family``, its ``owner`` (``"this"`` for a tag of the theme's own, else the id of the theme that owns it),
its texts and, when it shares no slot with the theme's main mistakes, its ``slot``. Whatever else an entry holds (its
rule card, its titles and level, its ``doubts``, ``TAKES OVER`` lines among them) is for people and is not read: the
theme's place, titles and rule card stay as stored.

``--pack`` stores, in place of a file, the notes of every live theme of the English course's pack
(``coach.content.course``: the fixture's 26, and each new theme on its list of themes gone live), each mistake's owner
its tag's effective owner. They name the live map's themes and tags, so the content is loaded first
(``python -m coach.content.load --demo``). The packs of the other languages are not stored by it: nothing writes from
their notes yet.

The notes are stored as audited, with no doubt standing, so the pilot writes from them as they are. The file is stored
whole or not at all, in one transaction: an entry naming a theme the database does not hold or has retired, an unknown
family, a tag whose owner or family differs from the map's, or notes the store refuses refuse the whole file, and
nothing is written. A theme whose stored notes equal the file's, audited with no doubt, is left as it is ("unchanged"),
so loading the same file again writes nothing. ``--dry-run`` stores the whole file in a transaction it then rolls back:
it says what a load would do and changes nothing.

It refuses any host but this machine unless given ``--allow-remote``, before any connection, as
``python -m coach.content.load`` does: the database it writes to may be the one real learners use."""

import argparse
import asyncio
import json
import os
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from types import MappingProxyType
from typing import Any

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row

from coach.content.course import live_ids, notes_entries
from coach.content.languages import ENGLISH
from coach.content.load import LOCAL_HOSTS
from coach.content.model import FAMILIES, MAIN_SLOT, Content, Contrast, Mistake, ThemeType, WriterNotes
from coach.settings import read_env_file
from coach.store.content import load_content, load_course
from coach.store.db import Conn
from coach.store.notes import NotesError, audit_pending, store_settled

ENV_FILE = Path(".env")
THIS = "this"  # the owner of a mistake's tag that is the entry's own theme
EXIT_REFUSED = 1  # a setting is missing, or the file cannot be read or is refused; nothing was written
EXIT_REMOTE = 2  # another machine's database without --allow-remote; no connection was made
STORED, UNCHANGED = "stored", "unchanged"
# The notes' type by its name in the file: a ThemeType's value, or the name the map's cards spell with a space.
TYPE_NAMES: Mapping[str, ThemeType] = MappingProxyType(
    {
        **{theme_type.value: theme_type for theme_type in ThemeType},
        "usage pattern": ThemeType.USAGE,
        "word formation": ThemeType.WORD_FORMATION,
        "set phrases": ThemeType.SET_PHRASES,
    }
)


class NotesFileError(ValueError):
    """A notes file the loader refuses; the message names the theme and the field at fault."""


@dataclass(frozen=True)
class NotesEntry:
    """A theme's notes as the file gives them, ready for ``store_settled``."""

    theme_id: str
    notes: WriterNotes
    new_tags: Mapping[str, str] = field(default_factory=dict)  # tag -> family: the tags the notes bring into the map


def parse_notes_file(data: Any, content: Content) -> list[NotesEntry]:
    """The entries of a notes file read as JSON (``data``), in map order, whatever their order in the file, checked
    against ``content``, the content as stored. A mistake whose owner is ``"this"`` (or the entry's own id) carries a new
    tag unless the map holds the tag, and then the map must give it to this theme, with the same family; one whose
    owner is another theme's id carries a tag that theme owns in the map or brings in as a new tag in an earlier entry,
    with the same family. Raises ``NotesFileError`` naming the theme and the field for: a file that is not a list of
    entries, an entry without an id, a theme named twice, a theme the content does not hold or has retired, a field
    missing or of the wrong kind, an unknown type or family, and a tag whose owner or family is not the map's."""
    if not isinstance(data, list):
        raise NotesFileError("the notes file is not a JSON list of themes")
    entries: dict[str, Mapping[str, Any]] = {}
    for number, entry in enumerate(data, 1):
        if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
            raise NotesFileError(f"entry {number} of the notes file has no theme id")
        theme_id = entry["id"]
        if theme_id in entries:
            raise NotesFileError(f"theme {theme_id!r}: the file holds it twice")
        if theme_id not in content.themes:
            raise NotesFileError(f"theme {theme_id!r}: the database holds no such theme")
        if content.themes[theme_id].lang != ENGLISH:
            raise NotesFileError(
                f"theme {theme_id!r}: notes are stored for the English course, not for another language's"
            )
        if theme_id not in content.tmap.themes:
            raise NotesFileError(f"theme {theme_id!r}: the theme is retired")
        entries[theme_id] = entry
    owned = {tag: (content.tmap.owner(tag), family) for tag, family in content.tmap.families.items()}
    in_order = sorted(
        entries, key=lambda theme_id: (content.tmap.get(theme_id).level, content.tmap.get(theme_id).order)
    )
    return [_entry(theme_id, entries[theme_id], owned) for theme_id in in_order]


async def load_notes(conn: Conn, entries: Sequence[NotesEntry], now: datetime, *, dry_run: bool) -> list[str]:
    """Store each entry's notes and new tags as ``store_settled`` does, with no doubt, in one transaction, in the
    entries' order; rolled back when ``dry_run``. A theme whose stored notes equal the entry's, audited with no doubt
    (an empty list stored), and which brings no new tag, is left as it is. One line for each entry: its theme, then
    "stored" (with its new tags) or "unchanged". Raises ``NotesError`` for notes the store refuses: nothing is written
    then."""
    lines: list[str] = []
    async with conn.transaction(force_rollback=dry_run):
        # Held to the commit, as set_notes and a content load hold it, so no other writer changes notes meanwhile.
        await conn.execute("select version from coach.content_meta for update")
        stored = await load_content(conn)
        for entry in entries:
            info = stored.themes.get(entry.theme_id)
            if (
                info is not None
                and info.notes == entry.notes
                and not info.doubts
                and not entry.new_tags
                and not await audit_pending(conn, entry.theme_id)
            ):
                lines.append(f"{entry.theme_id}: {UNCHANGED}")
                continue
            await store_settled(conn, entry.theme_id, entry.notes, entry.new_tags, (), now)
            new = f", new tags: {', '.join(entry.new_tags)}" if entry.new_tags else ""
            lines.append(f"{entry.theme_id}: {STORED}{new}")
    return lines


def pack_notes() -> list[dict[str, Any]]:
    """The notes of the live themes of the course pack as the entries of a notes file, in map order, each mistake's
    owner its tag's effective owner."""
    return notes_entries(live_ids())


def main(argv: list[str], *, env: Mapping[str, str] | None = None) -> int:
    """The command of the module's docstring; returns its exit code: 0, the file was loaded (or, with ``--dry-run``,
    would load); ``EXIT_REFUSED``, ``COACH_DATABASE_URL`` is missing or unreadable, or the file cannot be read or is
    refused, with nothing written; ``EXIT_REMOTE``, another machine's database without ``--allow-remote``, refused
    before any connection. ``env`` given: the settings come from it alone, and no ``.env`` is opened."""
    args = _parser().parse_args(argv)
    if env is None:
        env = {**(read_env_file(ENV_FILE) if ENV_FILE.exists() else {}), **os.environ}
    dsn = env.get("COACH_DATABASE_URL")
    if not dsn:
        return _end(EXIT_REFUSED, "COACH_DATABASE_URL is not set")
    # psycopg's own parse error may quote the whole string, password included, so it is neither shown nor chained.
    try:
        host = conninfo_to_dict(dsn).get("host")
    except psycopg.ProgrammingError:
        return _end(EXIT_REFUSED, "COACH_DATABASE_URL is not a connection string psycopg can read")
    if host not in LOCAL_HOSTS and not args.allow_remote:
        return _end(EXIT_REMOTE, f"refusing to load notes into {host}: pass --allow-remote")
    if args.pack:
        data: Any = pack_notes()
    else:
        try:
            data = json.loads(Path(args.file).read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            return _end(EXIT_REFUSED, f"cannot read the notes file {args.file}: {error}")
    try:
        lines = asyncio.run(_load(dsn, data, datetime.now(UTC), dry_run=args.dry_run))
    except (NotesFileError, NotesError) as error:
        return _end(EXIT_REFUSED, f"the notes file is refused and nothing was written: {error}")
    stored = sum(line.split(": ", 1)[1].startswith(STORED) for line in lines)
    print("\n".join(lines))
    print(
        f"{stored} themes stored, {len(lines) - stored} unchanged"
        + (" (dry run: nothing was written)" if args.dry_run else "")
    )
    return 0


async def _load(dsn: str, data: Any, now: datetime, *, dry_run: bool) -> list[str]:
    # In autocommit, the transaction of load_notes is the outermost one: it commits, or rolls back, as it ends.
    async with await psycopg.AsyncConnection.connect(dsn, row_factory=dict_row, autocommit=True) as conn:
        entries = parse_notes_file(data, await load_course(conn, ENGLISH))
        return await load_notes(conn, entries, now, dry_run=dry_run)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m coach.content.notes_load",
        description="Store a notes file's notes as the themes' settled notes.",
    )
    notes = parser.add_mutually_exclusive_group(required=True)
    notes.add_argument("--file", help="the notes file: a JSON list of themes with their notes")
    notes.add_argument("--pack", action="store_true", help="the notes of every live theme of the course pack")
    parser.add_argument("--dry-run", action="store_true", help="check and store the file, then roll it all back")
    parser.add_argument("--allow-remote", action="store_true", help="allow a database host other than this machine")
    return parser


def _end(code: int, line: str) -> int:
    print(line, file=sys.stderr)
    return code


def _entry(theme_id: str, entry: Mapping[str, Any], owned: dict[str, tuple[str | None, str]]) -> NotesEntry:
    """The entry of ``theme_id``. ``owned`` holds each tag's owner and family: the map's, and the new tags of the
    entries read before this one, to which this entry's new tags are added."""
    notes = _field(theme_id, entry, "notes", dict)
    named = entry.get("type")
    if named is None:
        theme_type = ThemeType.GRAMMAR
    elif not isinstance(named, str) or named not in TYPE_NAMES:
        raise NotesFileError(f"theme {theme_id!r}: type {named!r} is not a type of theme")
    else:
        theme_type = TYPE_NAMES[named]
    new_tags: dict[str, str] = {}
    mistakes = []
    for number, data in enumerate(_field(theme_id, notes, "mistakes", list, "notes.")):
        where = f"notes.mistakes[{number}]."
        mistake = _object(theme_id, data, where)
        tag = _field(theme_id, mistake, "tag", str, where)
        family = _field(theme_id, mistake, "family", str, where)
        owner = _field(theme_id, mistake, "owner", str, where)
        if family not in FAMILIES:
            raise NotesFileError(f"theme {theme_id!r}: {where}family {family!r} is not a family of mistakes")
        owner_id = theme_id if owner == THIS else owner
        held = owned.get(tag)
        if held is None:
            if owner_id != theme_id:
                raise NotesFileError(
                    f"theme {theme_id!r}: {where}owner {owner!r} owns no tag {tag!r}, neither in the map nor as a new"
                    " tag of an earlier theme of the file"
                )
            new_tags[tag] = family
            owned[tag] = (theme_id, family)
        elif held[0] != owner_id:
            raise NotesFileError(
                f"theme {theme_id!r}: {where}owner {owner!r}, but the tag {tag!r} is owned by {held[0]!r}"
            )
        elif held[1] != family:
            raise NotesFileError(
                f"theme {theme_id!r}: {where}family {family!r}, but the tag {tag!r} has the family {held[1]!r}, and a"
                " tag's family never changes"
            )
        mistakes.append(
            Mistake(
                tag,
                _field(theme_id, mistake, "what_ru", str, where),
                _field(theme_id, mistake, "what_en", str, where),
                _field(theme_id, mistake, "wrong", str, where),
                _field(theme_id, mistake, "right", str, where),
                _field(theme_id, mistake, "from_russian", (str, type(None)), where),
                _field(theme_id, mistake, "slot", (str, type(None)), where, missing=None) or MAIN_SLOT,
            )
        )
    contrast = []
    for number, data in enumerate(_field(theme_id, notes, "contrast", list, "notes.")):
        where = f"notes.contrast[{number}]."
        entry_data = _object(theme_id, data, where)
        contrast.append(
            Contrast(_field(theme_id, entry_data, "form", str, where), _field(theme_id, entry_data, "tag", str, where))
        )
    both_fine = _field(theme_id, notes, "both_fine", list, "notes.")
    for number, variant in enumerate(both_fine):
        if not isinstance(variant, str):
            raise NotesFileError(f"theme {theme_id!r}: notes.both_fine[{number}] is not text")
    return NotesEntry(
        theme_id,
        WriterNotes(
            theme_type,
            _field(theme_id, notes, "tests", str, "notes."),
            tuple(mistakes),
            tuple(contrast),
            tuple(both_fine),
        ),
        new_tags,
    )


_KINDS: dict[type, str] = {dict: "an object", list: "a list", str: "text"}
_ABSENT = object()


def _field(
    theme_id: str,
    data: Mapping[str, Any],
    name: str,
    kind: type | tuple[type, ...],
    where: str = "",
    *,
    missing: Any = _ABSENT,
) -> Any:
    """``data[name]``, of ``kind``; ``missing`` when it is absent and ``missing`` is given. Raises ``NotesFileError``
    naming the theme and the field, ``where`` and ``name``."""
    if name not in data:
        if missing is not _ABSENT:
            return missing
        raise NotesFileError(f"theme {theme_id!r}: {where}{name} is missing")
    value = data[name]
    if not isinstance(value, kind):
        kinds = kind if isinstance(kind, tuple) else (kind,)
        said = " or ".join(_KINDS.get(each, "null") for each in kinds)
        raise NotesFileError(f"theme {theme_id!r}: {where}{name} is not {said}")
    return value


def _object(theme_id: str, data: Any, where: str) -> Mapping[str, Any]:
    if not isinstance(data, dict):
        raise NotesFileError(f"theme {theme_id!r}: {where.rstrip('.')} is not an object")
    return data


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
