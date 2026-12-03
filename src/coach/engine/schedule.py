"""When a learner's daily notification next falls, at a local time in a named time zone, across clock changes."""

from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def zone_ok(zone: str) -> bool:
    """Whether ``zone`` names a time zone that loads, such as ``"Europe/Berlin"``."""
    try:
        ZoneInfo(zone)
    except (ZoneInfoNotFoundError, ValueError):
        return False
    return True


def next_notification(local: time, zone: str, after: datetime) -> datetime:
    """The first instant strictly after ``after`` at which the wall clock in ``zone`` reads ``local``, in UTC.

    ``after`` must be timezone-aware, in any zone. A ``local`` time skipped by a spring-forward change is read with the
    offset before the change, so it fires an hour later on the wall clock; a time repeated by a fall-back change fires
    at its first occurrence only (PEP 495 ``fold=0``)."""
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
