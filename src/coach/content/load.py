"""``python -m coach.content.load (--demo | --fixture [--per-theme N]) [--allow-remote]``: store the bot's own
content, the English demo pack and the pack of every other language with a live theme (``coach.content.packs``), or the
synthetic fixture content the tests use, as the next content version of the database ``COACH_DATABASE_URL`` names, read
from the process environment over a ``.env`` in the working directory.

It refuses any host but this machine unless given ``--allow-remote``: a load retires every theme it does not hold and
hides every exercise it leaves out, and a ``.env`` in the working directory may name the live Supabase project. A pack
that breaks a rule of its map is refused with every fault named, before anything is written."""

import argparse
import asyncio
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row

from coach.content.demo import demo_exercises, demo_placement, demo_themes
from coach.content.fixture import fixture_exercises, fixture_placement, fixture_themes
from coach.content.languages import ENGLISH
from coach.content.pack_checks import course_faults
from coach.content.packs import PackContent, PackError, pack_content, pack_languages, read_pack
from coach.settings import read_env_file
from coach.store.content import replace_content

ENV_FILE = Path(".env")
LOCAL_HOSTS = ("127.0.0.1", "localhost")
DEFAULT_PER_THEME = 40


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
        print(asyncio.run(_load(dsn, demo=args.demo, per_theme=args.per_theme)))
    except PackError as error:
        print(f"nothing was written: {error}", file=sys.stderr)
        return 1
    return 0


def _packs() -> dict[str, PackContent]:
    """The content of every pack with a live theme, by language. Raises ``PackError`` for a pack whose map breaks a
    rule, naming each fault."""
    made = {}
    for lang in pack_languages():
        pack = read_pack(lang)
        faults = course_faults(pack)
        if faults:
            raise PackError("\n".join([f"the pack {lang!r} is refused", *map(str, faults)]))
        content = pack_content(pack)
        if content.themes:
            made[lang] = content
    return made


async def _load(dsn: str, *, demo: bool, per_theme: int) -> str:
    """Store the content, every language of it at once, and say what was stored."""
    added = _packs() if demo else {}
    if demo:
        themes, families = demo_themes()
        exercises, placement = demo_exercises(themes), demo_placement(themes)
    else:
        themes, families = fixture_themes()
        exercises, placement = fixture_exercises(themes, per_theme), fixture_placement(themes)
    async with await psycopg.AsyncConnection.connect(dsn, row_factory=dict_row) as conn:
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
