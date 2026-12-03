from dataclasses import replace

import pytest

from coach.engine.levels import Level
from coach.engine.notebook import ThemeProgress, ThemeState, progress_of
from coach.engine.stuck import is_stuck, pause_stuck
from tests.fixtures.maps import tiny_map
from tests.fixtures.notebooks import plain_notebook


def progress(**changes) -> ThemeProgress:
    base = progress_of(plain_notebook(Level.B1, tiny_map()), "b1-passive")
    return replace(base, **{"state": ThemeState.ACTIVE, **changes})


@pytest.mark.parametrize(
    "answers, counter, expected",
    [
        (19, 0, False),  # never before the 20th answer
        (20, 4, True),   # §11 Stuck rule: below 5 at 20 answers
        (20, 5, False),
        (21, 5, True),   # 5 < 21 / 4: a true quarter, not floor division
        (24, 5, True),   # below 6 at 24: checked after every answer, not only at 20
        (24, 6, False),
        (28, 6, True),   # below 7 at 28
        (28, 7, False),
    ],
)
def test_stuck_below_a_quarter_of_the_answers(answers, counter, expected):
    assert is_stuck(progress(answers_since_start=answers, counter=counter)) is expected


def test_counts_answers_since_the_theme_started_or_returned():
    returned = progress(main_answers=40, answers_since_start=10, counter=0)
    assert is_stuck(returned) is False
    with_extras = progress(main_answers=14, answers_since_start=20, counter=4)
    assert is_stuck(with_extras) is True


def test_only_an_active_theme_is_stuck():
    assert is_stuck(progress(state=ThemeState.PAUSED, answers_since_start=20, counter=0)) is False


def test_pause_stuck_keeps_counter_and_days_and_waits_for_another_pass():
    p = progress(counter=4, answer_days=frozenset({1, 2, 3}), answers_since_start=20, started_on=1)
    paused = pause_stuck(p, 9)
    assert paused.state is ThemeState.PAUSED
    assert (paused.paused_on, paused.resume_ready, paused.paused_by_move_down) == (9, False, False)
    assert (paused.counter, paused.answer_days, paused.started_on) == (4, frozenset({1, 2, 3}), 1)
