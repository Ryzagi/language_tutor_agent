"""When a learner's daily notification next falls, at a local time in a named time zone, across clock changes."""

from datetime import UTC, datetime, time, timedelta
from functools import cache
from zoneinfo import ZoneInfo, available_timezones


@cache
def _installed() -> frozenset[str]:
    """The names of the time zones, read once: they stand in some hundreds of files."""
    return frozenset(available_timezones())


def zone_ok(zone: str) -> bool:
    """Whether ``zone`` is exactly the name of an installed time zone, such as ``"Europe/Berlin"``.

    Exact-case membership, so it never raises: a folder such as ``"Europe"``, a key in the wrong case (which a
    case-insensitive file system would load and a Linux server would reject), ``""`` and unknown names are all False."""
    return zone in _installed()


def next_notification(local: time, zone: str, after: datetime) -> datetime:
    """The first instant strictly after ``after`` at which the wall clock in ``zone`` reads ``local``, in UTC.

    ``after`` must be timezone-aware, in any zone; ValueError otherwise. For a ``zone`` that ``zone_ok`` rejects this
    raises (``ZoneInfoNotFoundError``, ``ValueError`` or ``OSError``, by the name), though a name in the wrong case may
    load on a case-insensitive file system; so callers validate the zone with ``zone_ok`` first. A ``local`` time
    skipped by a spring-forward change is read with the offset before the change, so it fires an hour later on the
    wall clock; a time repeated by a fall-back change fires at its first occurrence only (PEP 495 ``fold=0``)."""
    if after.utcoffset() is None:
        raise ValueError("after must be timezone-aware")
    tz = ZoneInfo(zone)
    wall = local.replace(tzinfo=None, fold=0)
    day = after.astimezone(tz).date()
    while True:
        candidate = datetime.combine(day, wall, tzinfo=tz).astimezone(UTC)
        if candidate > after:
            return candidate
        day += timedelta(days=1)
