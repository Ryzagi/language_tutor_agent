import pytest

from coach.engine.notebook import Streak
from coach.engine.streak import close_day


@pytest.mark.parametrize(
    "before, day, after",
    [
        (Streak(), 1, Streak(current=1, longest=1, freezes=1)),               # day 1 complete: first freeze
        (Streak(), 2, Streak(current=1, longest=1, freezes=0)),               # day 1 was missed: no first freeze
        (Streak(6, 6, 1), 7, Streak(current=7, longest=7, freezes=2)),        # 7 days of streak: one more
        (Streak(13, 13, 2), 20, Streak(current=14, longest=14, freezes=2)),   # at most 2 held
        (Streak(2, 9, 0), 10, Streak(current=3, longest=9, freezes=0)),       # longest is not lowered
    ],
    ids=["day-one", "day-one-missed", "seventh-day", "cap", "longest-kept"],
)
def test_a_completed_day(before, day, after):
    assert close_day(before, completed=True, day=day, paused=False) == (after, False, False)


@pytest.mark.parametrize(
    "before, paused, expected",
    [
        (Streak(5, 5, 1), False, (Streak(5, 5, 0), True, False)),    # a freeze is used, the streak is kept
        (Streak(5, 9, 0), False, (Streak(0, 9, 0), False, True)),    # broken; longest kept to show
        (Streak(0, 3, 0), False, (Streak(0, 3, 0), False, False)),   # nothing to break
        (Streak(5, 5, 1), True, (Streak(5, 5, 1), False, False)),    # paused: frozen, no freeze spent
    ],
    ids=["freeze", "broken", "already-zero", "paused"],
)
def test_a_missed_day(before, paused, expected):
    assert close_day(before, completed=False, day=12, paused=paused) == expected
