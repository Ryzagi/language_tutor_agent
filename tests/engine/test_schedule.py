from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from coach.engine import schedule
from coach.engine.schedule import next_notification, zone_ok

BERLIN = "Europe/Berlin"


def utc(*args):
    return datetime(*args, tzinfo=UTC)


@pytest.mark.parametrize(
    "zone, ok",
    [
        ("Europe/Berlin", True),
        ("Europe/Moscow", True),
        ("Mars/Olympus", False),
        ("", False),
        ("Europe", False),  # a folder of zones, not a zone: ZoneInfo("Europe") raises an OSError
        ("europe/berlin", False),  # exact case only, so macOS and a Linux server agree
    ],
)
def test_zone_ok(zone, ok):
    assert zone_ok(zone) is ok


def test_the_zones_are_read_from_the_disk_once(monkeypatch):
    read = []
    monkeypatch.setattr(schedule, "available_timezones", lambda: read.append(1) or {"Mars/Base"})
    schedule._installed.cache_clear()
    try:
        assert zone_ok("Mars/Base") and not zone_ok("Europe/Berlin") and len(read) == 1
    finally:
        schedule._installed.cache_clear()


def test_after_must_be_timezone_aware():
    with pytest.raises(ValueError):
        next_notification(time(21, 40), BERLIN, datetime(2026, 12, 1, 12, 0))


def test_later_the_same_day_as_utc():
    result = next_notification(time(21, 40), BERLIN, utc(2026, 12, 1, 12, 0))
    assert result == utc(2026, 12, 1, 20, 40)  # 21:40 CET
    assert result.tzinfo is UTC


def test_after_may_be_given_in_any_zone():
    after = datetime(2026, 12, 1, 15, 0, tzinfo=ZoneInfo("Europe/Moscow"))  # 12:00 UTC
    assert next_notification(time(21, 40), BERLIN, after) == utc(2026, 12, 1, 20, 40)


def test_strictly_after():
    assert next_notification(time(21, 40), BERLIN, utc(2026, 12, 1, 20, 40)) == utc(2026, 12, 2, 20, 40)


@pytest.mark.parametrize(
    "after, expected",
    [
        (utc(2026, 3, 28, 18, 40), utc(2026, 3, 29, 18, 40)),
        (utc(2026, 10, 24, 18, 40), utc(2026, 10, 25, 18, 40)),
    ],
)
def test_moscow_days_stay_24_hours(after, expected):
    assert next_notification(time(21, 40), "Europe/Moscow", after) == expected


def test_berlin_spring_forward_day_is_23_hours():
    after = utc(2026, 3, 28, 20, 40)  # 21:40 CET, 28 March
    result = next_notification(time(21, 40), BERLIN, after)
    assert result == utc(2026, 3, 29, 19, 40)  # 21:40 CEST, not 22:40
    assert result - after == timedelta(hours=23)


def test_berlin_fall_back_day_is_25_hours():
    after = utc(2026, 10, 24, 19, 40)  # 21:40 CEST, 24 October
    result = next_notification(time(21, 40), BERLIN, after)
    assert result == utc(2026, 10, 25, 20, 40)  # 21:40 CET
    assert result - after == timedelta(hours=25)


def test_a_time_in_the_spring_gap_lands_an_hour_later():
    first = next_notification(time(2, 30), BERLIN, utc(2026, 3, 28, 12, 0))
    assert first == utc(2026, 3, 29, 1, 30)  # 03:30 CEST; 02:30 does not exist
    assert next_notification(time(2, 30), BERLIN, first) == utc(2026, 3, 30, 0, 30)  # 02:30 CEST


def test_a_time_in_the_repeated_hour_uses_the_first_occurrence():
    result = next_notification(time(2, 30), BERLIN, utc(2026, 10, 24, 12, 0))
    assert result == utc(2026, 10, 25, 0, 30)  # 02:30 CEST


def test_the_repeated_hour_fires_once():
    result = next_notification(time(2, 30), BERLIN, utc(2026, 10, 25, 0, 30))
    assert result == utc(2026, 10, 26, 1, 30)  # 02:30 CET next day, not 01:30 UTC on the 25th
