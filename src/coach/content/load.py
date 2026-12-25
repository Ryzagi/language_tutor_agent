"""``python -m coach.content.load (--demo | --fixture [--per-theme N]) [--drop-language LANG] [--allow-remote]``: store
the bot's own content, the English demo pack and the pack of every other language with a live theme (``coach.content.packs``), or the
synthetic fixture content the tests use, as the next content version of the database ``COACH_DATABASE_URL`` names, read
from the process environment over a ``.env`` in the working directory.

It refuses any host but this machine unless given ``--allow-remote``: a load retires every theme it does not hold and
hides every exercise it leaves out, and a ``.env`` in the working directory may name the live Supabase project.

Three more things are refused before anything is written: a pack with any fault (``coach.content.pack_checks``), each of
them named; a load that would leave no live theme of a language the stored content teaches now, unless
``--drop-language`` names it, since its learners would be left without a course; and a pack that gives a stored
exercise another key (``_refuse_moves``), since who was sent it could be asked it again."""

import argparse
import asyncio
import os
import sys
from collections import defaultdict
from collections.abc import Collection, Mapping
from datetime import UTC, datetime
from pathlib import Path

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row

from coach.content.demo import demo_exercises, demo_placement, demo_themes
from coach.content.fixture import fixture_exercises, fixture_placement, fixture_themes
from coach.content.languages import ENGLISH, LANGUAGES
from coach.content.pack_checks import pack_faults
from coach.content.packs import PackContent, PackError, pack_content, pack_languages, read_pack
from coach.pipeline.candidate import normalise
from coach.settings import read_env_file
from coach.store.content import load_content, replace_content
from coach.store.db import Conn

ENV_FILE = Path(".env")
LOCAL_HOSTS = ("127.0.0.1", "localhost")
DEFAULT_PER_THEME = 40
_STORED_SENTENCES = (  # every version of an exercise, for an older one may have been sent
    "select distinct theme_id, split_part(key, '~', 1) as key, body ->> 'sentence' as sentence from coach.exercise"
    " where origin = 'load' and lang = any(%s::text[]) order by key, sentence"
)


class LoadRefused(ValueError):
    """A load that would take from learners what they have; the message says what, and nothing was written."""


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m coach.content.load", description="Store content as the next content version."
    )
    pack = parser.add_mutually_exclusive_group(required=True)
    pack.add_argument(
        "--demo", action="store_true", help="load the English demo pack and the pack of every other language"
    )
    pack.add_argument("--fixture", action="store_true", help="load the synthetic fixture content the tests use")
    parser.add_argument(
        "--per-theme", type=int, default=DEFAULT_PER_THEME, help="fixture exercises per theme (default %(default)s)"
    )
    parser.add_argument(
        "--drop-language",
        action="append",
        default=[],
        choices=[lang for lang in LANGUAGES if lang != ENGLISH],
        metavar="LANG",
        help="allow this load to leave out LANG, which the stored content teaches now; may be given again",
    )
    parser.add_argument("--allow-remote", action="store_true", help="allow a database host other than this machine")
    return parser


def _main(argv: list[str]) -> int:
    args = _parser().parse_args(argv)
    env = {**(read_env_file(ENV_FILE) if ENV_FILE.exists() else {}), **os.environ}
    dsn = env.get("COACH_DATABASE_URL")
    if not dsn:
        print("COACH_DATABASE_URL is not set", file=sys.stderr)
        return 1
    # psycopg's own parse error may quote the whole string, password included, so it is neither shown nor chained.
    try:
        host = conninfo_to_dict(dsn).get("host")
    except psycopg.ProgrammingError:
        print("COACH_DATABASE_URL is not a connection string psycopg can read", file=sys.stderr)
        return 1
    if host not in LOCAL_HOSTS and not args.allow_remote:
        print(f"refusing to load content into {host}: pass --allow-remote", file=sys.stderr)
        return 2
    try:
        print(asyncio.run(_load(dsn, demo=args.demo, per_theme=args.per_theme, drop=args.drop_language)))
    except (PackError, LoadRefused) as error:
        print(f"nothing was written: {error}", file=sys.stderr)
        return 1
    return 0


def _packs() -> dict[str, PackContent]:
    """The content of every pack with a live theme, by language. Raises ``PackError`` for a pack with a
    fault in its map or its stock, naming each."""
    made = {}
    for lang in pack_languages():
        pack = read_pack(lang)
        faults = pack_faults(pack)
        if faults:
            raise PackError("\n".join([f"the pack {lang!r} is refused", *map(str, faults)]))
        content = pack_content(pack)
        if content.themes:
            made[lang] = content
    return made


async def _refuse_dropped(conn: Conn, loaded: Collection[str], drop: Collection[str]) -> None:
    """Raises ``LoadRefused`` when the stored content teaches a language that is not among the ``loaded`` ones and that
    ``drop`` does not name."""
    lost = [lang for lang in (await load_content(conn)).taught if lang not in loaded and lang not in drop]
    if lost:
        named = ", ".join(map(repr, lost))
        flags = " ".join(f"--drop-language {lang}" for lang in lost)
        raise LoadRefused(
            f"the stored content teaches {named}, and this load holds no live theme of it: its learners would be left"
            f" without a course. If that is meant, pass {flags}"
        )


async def _refuse_moves(conn: Conn, packs: Mapping[str, PackContent]) -> None:
    """Raises ``LoadRefused`` when a sentence stored under a key of a pack's theme would now stand under another key of
    it. A sentence that changed under its own key is a mended exercise."""
    held: dict[tuple[str, str], set[str]] = defaultdict(set)  # theme, sentence -> the keys it is stored under
    for row in await (await conn.execute(_STORED_SENTENCES, (list(packs),))).fetchall():
        held[row["theme_id"], normalise(row["sentence"])].add(row["key"])
    moves = []
    for pack in packs.values():
        for exercise in pack.exercises:
            keys = held.get((exercise.theme_id, normalise(exercise.sentence)), set())
            if keys and exercise.key not in keys:
                moves.append(f"{', '.join(sorted(keys))} would become {exercise.key}: «{exercise.sentence}»")
    if moves:
        raise LoadRefused(
            "\n".join(["a stored exercise keeps its key, so new ones go after the old ones of their theme", *moves])
        )


async def _load(dsn: str, *, demo: bool, per_theme: int, drop: Collection[str] = ()) -> str:
    """Store the content, every language of it at once, and say what was stored. ``drop``: the languages it may leave
    without a live theme."""
    added = _packs() if demo else {}
    if demo:
        themes, families = demo_themes()
        exercises, placement = demo_exercises(themes), demo_placement(themes)
    else:
        themes, families = fixture_themes()
        exercises, placement = fixture_exercises(themes, per_theme), fixture_placement(themes)
    async with await psycopg.AsyncConnection.connect(dsn, row_factory=dict_row) as conn:
        await conn.execute("select 1 from coach.content_meta for update")  # no other load between the checks and this
        await _refuse_dropped(conn, {ENGLISH, *added}, drop)
        await _refuse_moves(conn, added)
        content = await replace_content(
            conn,
            [*themes, *(info for pack in added.values() for info in pack.themes)],
            {**families, **{tag: family for pack in added.values() for tag, family in pack.families.items()}},
            [*exercises, *(exercise for pack in added.values() for exercise in pack.exercises)],
            [*placement, *(question for pack in added.values() for question in pack.placement)],
            datetime.now(UTC),
        )
    lines = [f"content version {content.version}, map version {content.map_version}"]
    counted = {ENGLISH: (themes, exercises, placement)}
    counted |= {lang: (pack.themes, pack.exercises, pack.placement) for lang, pack in added.items()}
    lines += [
        f"{lang}: {len(infos)} themes, {len(asked)} exercises, {len(placed)} placement questions"
        for lang, (infos, asked, placed) in counted.items()
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
