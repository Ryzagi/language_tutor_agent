"""A temporary local Postgres for tests and development: a cluster in a directory of its own, with the API roles
Supabase has (as stubs) and the owner role the application connects as, and the migrations applied as Supabase
applies them, each file in one transaction and recorded in ``supabase_migrations.schema_migrations``.

``python -m coach.devdb up`` starts the cluster in ``.devdb``, creates database ``coach``, applies the migrations and
prints the ``COACH_DATABASE_URL`` to use; ``python -m coach.devdb down`` stops it."""

import re
import shutil
import socket
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import psycopg

DEV_DATA_DIR = Path(".devdb")
DEV_DATABASE = "coach"
_VERSIONED = re.compile(r"(\d{14})_(\w+)\.sql")
_ROLES = {
    "anon": "create role anon nologin",
    "authenticated": "create role authenticated nologin",
    "service_role": "create role service_role nologin",
    "coach_owner": "create role coach_owner login createdb",
}


@dataclass(frozen=True)
class Cluster:
    data_dir: Path
    port: int

    def dsn(self, dbname: str = "postgres", user: str = "coach_owner") -> str:
        return f"postgresql://{user}@127.0.0.1:{self.port}/{dbname}"


def start(data_dir: Path) -> Cluster:
    """The cluster in ``data_dir``, created when the directory holds none and started when it is not running."""
    initdb, pg_ctl = _tool("initdb"), _tool("pg_ctl")
    data_dir = data_dir.resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    if not (data_dir / "PG_VERSION").exists():
        _run([initdb, "-D", str(data_dir), "-U", "postgres", "-A", "trust", "-E", "UTF8", "--no-locale", "-N"])
    if _is_running(pg_ctl, data_dir):
        return Cluster(data_dir, _running_port(data_dir))
    cluster = Cluster(data_dir, _free_port())
    options = (
        f"-p {cluster.port} -c listen_addresses=127.0.0.1 -c unix_socket_directories='' -c fsync=off"
        " -c synchronous_commit=off -c full_page_writes=off"
    )
    _run([pg_ctl, "-D", str(data_dir), "-l", str(data_dir / "server.log"), "-w", "-o", options, "start"])
    _create_missing_roles(cluster)
    return cluster


def stop(cluster: Cluster) -> None:
    _run([_tool("pg_ctl"), "-D", str(cluster.data_dir), "-m", "fast", "-w", "stop"])


def apply_migrations(dsn: str, directory: Path = Path("supabase/migrations")) -> list[str]:
    """Apply, in name order, each ``<YYYYMMDDHHMMSS>_<name>.sql`` file of ``directory`` not yet recorded, each in one
    transaction together with its record. Returns the names of the files applied."""
    migrations: list[tuple[Path, str, str]] = []
    for path in sorted(directory.glob("*.sql"), key=lambda path: path.name):
        match = _VERSIONED.fullmatch(path.name)
        if match is None:
            raise ValueError(f"{path.name} is not named <YYYYMMDDHHMMSS>_<name>.sql")
        migrations.append((path, match[1], match[2]))
    applied: list[str] = []
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute("create schema if not exists supabase_migrations")
        conn.execute(
            "create table if not exists supabase_migrations.schema_migrations (version text primary key, name text"
            " not null)"
        )
        recorded = {row[0] for row in conn.execute("select version from supabase_migrations.schema_migrations")}
        for path, version, name in migrations:
            if version in recorded:
                continue
            with conn.transaction():
                conn.execute(path.read_text(encoding="utf-8"))  # no parameters: psycopg runs every statement
                conn.execute(
                    "insert into supabase_migrations.schema_migrations (version, name) values (%s, %s)",
                    (version, name),
                )
            applied.append(path.name)
    return applied


def _tool(name: str) -> str:
    path = shutil.which(name)
    if path is None:
        raise RuntimeError(f"{name} was not found: Postgres 14 or later must be on PATH")
    return path


def _run(command: list[str]) -> None:
    done = subprocess.run(command, capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise RuntimeError(f"{' '.join(command)} exited with {done.returncode}:\n{done.stdout}{done.stderr}")


def _is_running(pg_ctl: str, data_dir: Path) -> bool:
    return subprocess.run([pg_ctl, "status", "-D", str(data_dir)], capture_output=True, check=False).returncode == 0


def _running_port(data_dir: Path) -> int:
    return int((data_dir / "postmaster.pid").read_text().splitlines()[3])  # line 4 holds the port


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _create_missing_roles(cluster: Cluster) -> None:
    with psycopg.connect(cluster.dsn(user="postgres"), autocommit=True) as conn:
        present = {
            row[0] for row in conn.execute("select rolname from pg_roles where rolname = any(%s)", (list(_ROLES),))
        }
        for role, statement in _ROLES.items():
            if role not in present:
                conn.execute(statement)


def _main(argv: list[str]) -> int:
    if argv == ["up"]:
        cluster = start(DEV_DATA_DIR)
        with psycopg.connect(cluster.dsn(user="postgres"), autocommit=True) as conn:
            if conn.execute("select 1 from pg_database where datname = %s", (DEV_DATABASE,)).fetchone() is None:
                conn.execute(f"create database {DEV_DATABASE} owner coach_owner")
        for name in apply_migrations(cluster.dsn(DEV_DATABASE)):
            print(f"applied {name}")
        print(f"COACH_DATABASE_URL={cluster.dsn(DEV_DATABASE)}")
        return 0
    if argv == ["down"]:
        data_dir = DEV_DATA_DIR.resolve()
        if _is_running(_tool("pg_ctl"), data_dir):
            stop(Cluster(data_dir, _running_port(data_dir)))
            print(f"stopped the server in {DEV_DATA_DIR}")
        else:
            print(f"no server runs in {DEV_DATA_DIR}")
        return 0
    print("usage: python -m coach.devdb up|down", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
