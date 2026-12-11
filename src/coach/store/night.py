"""The night's runs in the store (``coach.night_run``): the lease that lets one process write a night, how the night
ended and its report; and what the night reads of its orders and its spend.

A process holds a night's lease while the row's ``lease_until`` is the instant it last wrote there: each renewal and
the night's end compare that instant before they write, so a process whose lease another one took over after it
expired can neither renew it nor end the night. A takeover writes a later instant than the expired one, so the two
never match."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from psycopg.types.json import Jsonb

from coach.content.model import ExerciseKind
from coach.pipeline.orders import Order
from coach.store.db import Conn
from coach.store.pipeline import StoredOrder

NIGHT_PREFIX = "night-"  # every night's run is named so (coach.pipeline.night.night_name)

# A new night's row, or the row of a night nobody holds and that has not ended: the lease is taken.
_CLAIM = """
insert into coach.night_run (run, limit_tokens, started_at, lease_until)
values (%(run)s, %(limit)s, %(now)s, %(until)s)
on conflict (run) do update set lease_until = excluded.lease_until, limit_tokens = excluded.limit_tokens
where coach.night_run.ended is null and coach.night_run.lease_until <= excluded.started_at
returning lease_until
"""
_RENEW = (
    "update coach.night_run set lease_until = %(until)s"
    " where run = %(run)s and ended is null and lease_until = %(held)s returning lease_until"
)
_END = (
    "update coach.night_run set ended = %(ended)s, ended_at = %(now)s, report = %(report)s"
    " where run = %(run)s and ended is null and lease_until = %(held)s returning run"
)
_ENDED = "select ended from coach.night_run where run = %s"
_TOKENS = (
    "select model, sum(input_tokens + output_tokens) as tokens from coach.ai_spend where run = %s"
    " group by model order by model"
)
# Each pair of own topic and theme with orders: tonight's, those of them closed without an exercise, and its orders of
# a night still open. Only an own topic's key starts with 'own-'.
_PAIRS = """
select interest, theme_id,
  count(*) filter (where run = %(run)s) as tonight,
  count(*) filter (where run = %(run)s and status in ('flagged', 'unfit')) as failed,
  count(*) filter (where status = 'open' and left(run, %(prefix_length)s) = %(prefix)s) as open
from coach.write_order
where left(interest, 4) = 'own-'
group by interest, theme_id
"""
# Each pair of own topic and theme whose last %(last)s closed orders, over all runs, were all closed without an
# exercise (flagged or unfit), with when the last of them ended: its last attempt, or its creation when it had none.
_FAILING = """
with closed as (
  select o.interest, o.theme_id, o.status,
    coalesce((select max(a.at) from coach.write_attempt a where a.order_id = o.id), o.created_at) as ended,
    row_number() over (partition by o.interest, o.theme_id order by o.id desc) as back
  from coach.write_order o
  where left(o.interest, 4) = 'own-' and o.status <> 'open'
)
select interest, theme_id, max(ended) as ended
from closed
where back <= %(last)s
group by interest, theme_id
having count(*) = %(last)s and bool_and(status in ('flagged', 'unfit'))
"""
# The open orders of the nights, a pair's or a run's, oldest first, with the attempts each has had.
_OPEN = """
select o.id, o.run, o.theme_id, o.kind, o.interest, o.options, o.mistakes, o.contrast, o.status,
  (select count(*) from coach.write_attempt a where a.order_id = o.id) as attempts
from coach.write_order o
where o.status = 'open' and left(o.run, %(prefix_length)s) = %(prefix)s
  and (%(run)s::text is null or o.run = %(run)s::text)
  and (%(key)s::text is null or (o.interest = %(key)s::text and o.theme_id = %(theme)s::text))
order by o.id
"""


@dataclass(frozen=True)
class PairNight:
    """What the nights did on one pair of own topic and theme."""

    tonight: int  # orders dealt to it in tonight's run
    failed: int  # of them, closed without an exercise: flagged, or answered unfit
    open: int  # its orders of any night still open


@dataclass(frozen=True)
class NightOrder:
    """An open order of a night, with the run it belongs to."""

    run: str
    stored: StoredOrder


async def claim_night(conn: Conn, run: str, limit: int, now: datetime, lease: timedelta) -> datetime | None:
    """Take the lease of the night ``run`` until ``now + lease``: store the night when it is new, with ``limit`` (the
    writer's pool's limit in tokens), or take over one whose lease ended at ``now`` or before and that has not ended.
    Returns the instant the lease now runs to, which renews and ends it; None when another process holds the lease or
    the night has ended, and then nothing is written."""
    params = {"run": run, "limit": limit, "now": now, "until": now + lease}
    row = await (await conn.execute(_CLAIM, params)).fetchone()
    return None if row is None else row["lease_until"]


async def renew_lease(conn: Conn, run: str, held: datetime, now: datetime, lease: timedelta) -> datetime | None:
    """Move the lease of ``run`` that runs to ``held`` on to ``now + lease``, and return that instant; None when the
    lease is no longer ``held`` (another process took it over) or the night has ended, and then nothing is written."""
    params = {"run": run, "held": held, "until": now + lease}
    row = await (await conn.execute(_RENEW, params)).fetchone()
    return None if row is None else row["lease_until"]


async def end_night(
    conn: Conn, run: str, held: datetime, ended: str, report: dict[str, Any] | None, now: datetime
) -> bool:
    """Store that the night ``run`` ended as ``ended`` at ``now``, with its ``report`` (None: none could be built).
    False, and nothing written, when its lease is no longer ``held`` or it has ended already."""
    params = {
        "run": run,
        "held": held,
        "ended": ended,
        "now": now,
        "report": None if report is None else Jsonb(report),
    }
    return await (await conn.execute(_END, params)).fetchone() is not None


async def night_ended(conn: Conn, run: str) -> str | None:
    """How the night ``run`` ended: None while it runs, and when it was never started."""
    row = await (await conn.execute(_ENDED, (run,))).fetchone()
    return None if row is None else row["ended"]


async def run_tokens(conn: Conn, run: str) -> dict[str, int]:
    """The tokens, input and output, of every call ``run`` paid for, by the model that served it: the night reads its
    spend back so, and counts it against the pool of each model."""
    found = await (await conn.execute(_TOKENS, (run,))).fetchall()
    return {row["model"]: int(row["tokens"]) for row in found}


async def pair_nights(conn: Conn, run: str) -> dict[tuple[str, str], PairNight]:
    """For each pair (own topic's key, theme id) with orders, what the nights did on it (see ``PairNight``), tonight
    being ``run``."""
    params = {"run": run, "prefix": NIGHT_PREFIX, "prefix_length": len(NIGHT_PREFIX)}
    found = await (await conn.execute(_PAIRS, params)).fetchall()
    return {(row["interest"], row["theme_id"]): PairNight(row["tonight"], row["failed"], row["open"]) for row in found}


async def failing_pairs(conn: Conn, last: int) -> dict[tuple[str, str], datetime]:
    """The pairs (own topic's key, theme id) whose ``last`` closed orders, the newest by id over all runs, were all
    closed without an exercise, flagged or unfit; each with when the last of them ended (its last attempt, or its
    creation when it had none). A pair with fewer closed orders is not among them."""
    found = await (await conn.execute(_FAILING, {"last": last})).fetchall()
    return {(row["interest"], row["theme_id"]): row["ended"] for row in found}


async def open_night_orders(
    conn: Conn, *, run: str | None = None, pair: tuple[str, str] | None = None
) -> list[NightOrder]:
    """The open orders of the nights, oldest first: those of ``run`` when it is given, those of the pair (own topic's
    key, theme id) when it is given; each with the number of attempts it has had. Its order carries no topic: the
    caller looks it up by the interest."""
    key, theme = (None, None) if pair is None else pair
    params = {
        "prefix": NIGHT_PREFIX,
        "prefix_length": len(NIGHT_PREFIX),
        "run": run,
        "key": key,
        "theme": theme,
    }
    found = await (await conn.execute(_OPEN, params)).fetchall()
    return [
        NightOrder(
            row["run"],
            StoredOrder(
                row["id"],
                Order(
                    row["theme_id"],
                    ExerciseKind(row["kind"]),
                    row["interest"],
                    row["options"],
                    tuple(row["mistakes"]),
                    row["contrast"],
                ),
                row["status"],
                row["attempts"],
            ),
        )
        for row in found
    ]
