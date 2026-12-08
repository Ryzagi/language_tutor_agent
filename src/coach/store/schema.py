"""``python -m coach.store.schema [--wait SECONDS]``: whether the database ``COACH_DATABASE_URL`` names has every
migration this version of the bot ships, the ``supabase/migrations/<YYYYMMDDHHMMSS>_<name>.sql`` files of the working
directory. The deploy runs it before it starts a new version (``deploy/remote.sh``).

Supabase's GitHub connection applies the migrations when ``master`` changes and records each version in
``supabase_migrations.schema_migrations``; a database without that table has recorded none. The check only reads.

Exit 0 when every shipped version is recorded. Otherwise it looks again every few seconds for up to SECONDS (default
0), then exits 1 naming the versions still missing. Exit 2 when it cannot check: no migration files, no readable
``COACH_DATABASE_URL``, or a database error. The connection string comes from the process environment over a ``.env``
in the working directory and is never printed."""

import argparse
import asyncio
import os
import re
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row

from coach.settings import read_env_file
from coach.store.db import Conn

MIGRATIONS = Path("supabase/migrations")
ENV_FILE = Path(".env")
POLL_EVERY_SECONDS = 5.0
_VERSIONED = re.compile(r"(\d{14})_\w+\.sql")


def shipped_versions(directory: Path) -> list[str]:
    """The versions of the ``<YYYYMMDDHHMMSS>_<name>.sql`` files in ``directory``, oldest first; Supabase skips a file
    named otherwise, and so does this."""
    matches = (_VERSIONED.fullmatch(path.name) for path in directory.glob("*.sql"))
    return sorted(match[1] for match in matches if match is not None)


async def recorded_versions(conn: Conn) -> set[str]:
    """The migration versions the database has recorded: none when it has no
    ``supabase_migrations.schema_migrations``."""
    table = await (
        await conn.execute("select to_regclass('supabase_migrations.schema_migrations') is not null as present")
    ).fetchone()
    if table is None or not table["present"]:
        return set()
    rows = await (await conn.execute("select version from supabase_migrations.schema_migrations")).fetchall()
    return {row["version"] for row in rows}


async def missing_versions(
    conn: Conn, shipped: list[str], *, wait: float, sleep: Callable[[float], Awaitable[None]]
) -> list[str]:
    """The ``shipped`` versions the database has not recorded. While some are missing it looks again every
    ``POLL_EVERY_SECONDS``, sleeping ``wait`` seconds in all at most."""
    waited = 0.0
    while True:
        recorded = await recorded_versions(conn)
        missing = [version for version in shipped if version not in recorded]
        if not missing or waited >= wait:
            return missing
        pause = min(POLL_EVERY_SECONDS, wait - waited)
        await sleep(pause)
        waited += pause


async def check(dsn: str, directory: Path, *, wait: float, sleep: Callable[[float], Awaitable[None]]) -> int:
    """The check of the module's docstring, printing what it found; returns the exit code."""
    shipped = shipped_versions(directory)
    if not shipped:
        print(f"no migration files in {directory}: run the check from the image's working directory", file=sys.stderr)
        return 2
    waiting = f", waiting up to {wait:g} seconds for them" if wait > 0 else ""
    print(f"checking that the database has the {len(shipped)} migrations up to {shipped[-1]}{waiting}", flush=True)
    try:
        async with await psycopg.AsyncConnection.connect(dsn, autocommit=True, row_factory=dict_row) as conn:
            missing = await missing_versions(conn, shipped, wait=wait, sleep=sleep)
    except psycopg.Error as exc:
        # The error's text may name the host and the user: only its class is shown.
        print(f"could not read the migrations the database has recorded: {type(exc).__name__}", file=sys.stderr)
        return 2
    if missing:
        print(
            f"the database lacks {len(missing)} of the migrations this version ships: {', '.join(missing)}."
            " Supabase's GitHub connection applies supabase/migrations when master changes: check that the"
            " connection is on and that its run for this commit succeeded, then deploy again. Nothing was applied"
            " here.",
            file=sys.stderr,
        )
        return 1
    print("the database has every migration this version ships")
    return 0


def _main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m coach.store.schema",
        description="Check that the database has every migration this version ships.",
    )
    parser.add_argument(
        "--wait", type=float, default=0.0, metavar="SECONDS", help="look again for up to SECONDS (default 0)"
    )
    args = parser.parse_args(argv)
    env = {**(read_env_file(ENV_FILE) if ENV_FILE.exists() else {}), **os.environ}
    dsn = env.get("COACH_DATABASE_URL")
    if not dsn:
        print("COACH_DATABASE_URL is not set", file=sys.stderr)
        return 2
    # psycopg's own parse error may quote the whole string, password included, so it is neither shown nor chained.
    try:
        conninfo_to_dict(dsn)
    except psycopg.ProgrammingError:
        print("COACH_DATABASE_URL is not a connection string psycopg can read", file=sys.stderr)
        return 2
    return asyncio.run(check(dsn, MIGRATIONS, wait=args.wait, sleep=asyncio.sleep))


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
