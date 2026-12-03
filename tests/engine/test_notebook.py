from dataclasses import FrozenInstanceError

import pytest

from coach.engine.levels import Level
from coach.engine.notebook import (
    DONE_STATES,
    PASSED_STATES,
    DayState,
    LevelCounters,
    Origin,
    Streak,
    ThemeProgress,
    ThemeState,
    progress_of,
    with_progress,
)
from tests.fixtures.maps import tiny_map
from tests.fixtures.notebooks import plain_notebook


def test_progress_defaults():
    p = ThemeProgress("b1-passive", ThemeState.IN_PLAN)
    assert (p.origin, p.counter, p.answer_days, p.main_answers) == (Origin.LEVEL, 0, frozenset(), 0)
    assert (p.signals, p.review_due, p.test_out_used, p.entry_check) == ((), None, False, False)


def test_done_and_passed_states():
    assert PASSED_STATES == {
        ThemeState.PASSED_REPEATING,
        ThemeState.PASSED_DROPPED,
        ThemeState.PASSED_RETIRED,
    }
    assert DONE_STATES == PASSED_STATES | {ThemeState.CHECKED, ThemeState.CHECKED_ONCE}


def test_plain_notebook_marks_lower_themes_assumed_known():
    nb = plain_notebook(Level.B1, tiny_map())
    assert progress_of(nb, "a1-be").state is ThemeState.ASSUMED_KNOWN
    assert progress_of(nb, "b1-passive").state is ThemeState.IN_PLAN
    assert progress_of(nb, "b2-wish").state is ThemeState.IN_PLAN
    assert (nb.level, nb.questions_per_day, nb.day) == (Level.B1, 3, 1)
    assert (nb.counters, nb.streak, nb.today) == (LevelCounters(), Streak(), DayState())


def test_with_progress_returns_a_new_notebook():
    nb = plain_notebook(Level.B1, tiny_map())
    changed = with_progress(nb, ThemeProgress("b1-passive", ThemeState.ACTIVE, counter=3))
    assert progress_of(changed, "b1-passive").counter == 3
    assert progress_of(nb, "b1-passive").counter == 0
    with pytest.raises(FrozenInstanceError):
        nb.day = 2
    with pytest.raises(TypeError):
        nb.progress["b1-passive"] = None
