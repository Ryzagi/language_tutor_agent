"""``python -m coach.content.load --fixture [--per-theme N] [--allow-remote]``: store the synthetic fixture content as
the next content version of the database ``COACH_DATABASE_URL`` names, read from the process environment over a
``.env`` in the working directory.

It refuses any host but this machine unless given ``--allow-remote``: the fixture retires every theme it does not
hold, and a ``.env`` in the working directory may name the live Supabase project."""

import argparse
import asyncio
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row

from coach.content.fixture import fixture_exercises, fixture_placement, fixture_themes
from coach.settings import read_env_file
from coach.store.content import replace_content

ENV_FILE = Path(".env")
LOCAL_HOSTS = ("127.0.0.1", "localhost")
DEFAULT_PER_THEME = 40


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m coach.content.load", description="Store content as the next content version."
    )
    parser.add_argument("--fixture", action="store_true", required=True, help="load the synthetic fixture content")
    parser.add_argument(
        "--per-theme", type=int, default=DEFAULT_PER_THEME, help="exercises per theme (default %(default)s)"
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
        print(f"refusing to load fixture content into {host}: pass --allow-remote", file=sys.stderr)
        return 2
    print(asyncio.run(_load(dsn, args.per_theme)))
    return 0


async def _load(dsn: str, per_theme: int) -> str:
    themes, families = fixture_themes()
    exercises = fixture_exercises(themes, per_theme)
    placement = fixture_placement(themes)
    async with await psycopg.AsyncConnection.connect(dsn, row_factory=dict_row) as conn:
        content = await replace_content(conn, themes, families, exercises, placement, datetime.now(UTC))
    return (
        f"content version {content.version}, map version {content.map_version}: {len(themes)} themes,"
        f" {len(exercises)} exercises, {len(placement)} placement questions"
    )


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
