from dataclasses import replace
from fractions import Fraction

import pytest

from coach.engine.counter import count_answer, is_passed
from coach.engine.levels import Level
from coach.engine.notebook import Origin, ThemeProgress, ThemeState, progress_of
from coach.engine.rules import RULES
from tests.fixtures.maps import tiny_map
from tests.fixtures.notebooks import plain_notebook


def progress(**changes) -> ThemeProgress:
    base = progress_of(plain_notebook(Level.B1, tiny_map()), "b1-passive")
    return replace(base, **{"state": ThemeState.ACTIVE, **changes})


def days(*ds: int) -> frozenset[int]:
    return frozenset(ds)


def test_right_adds_one_and_wrong_takes_one():
    p = progress(counter=9)
    after = count_answer(p, True, 2, counts_as_day=True)
    assert after.counter == 10
    assert count_answer(p, False, 2, counts_as_day=True).counter == 8
    assert (after.main_answers, after.answers_since_start) == (0, 0)  # the session counts these
    assert p.counter == 9


def test_counter_stays_between_0_and_15():
    assert count_answer(progress(counter=0), False, 1, counts_as_day=True).counter == 0
    assert count_answer(progress(counter=15), True, 1, counts_as_day=True).counter == 15


def test_cap_of_15_holds_until_the_fifth_day():
    p = count_answer(progress(counter=14, answer_days=days(1, 2, 3, 4)), True, 4, counts_as_day=True)
    assert (p.counter, is_passed(p)) == (15, False)
    p = count_answer(p, True, 4, counts_as_day=True)
    assert p.counter == 15  # not 16 while waiting for the day minimum
    p = count_answer(p, False, 4, counts_as_day=True)
    assert p.counter == 14
    p = count_answer(p, True, 5, counts_as_day=True)
    assert (p.counter, p.answer_days, is_passed(p)) == (15, days(1, 2, 3, 4, 5), True)


def test_a_day_counts_once_however_many_answers():
    p = progress()
    for _ in range(5):
        p = count_answer(p, True, 1, counts_as_day=True)
    assert (p.counter, p.answer_days) == (5, days(1))


def test_main_answers_add_the_day_even_when_wrong_and_extras_never_do():
    p = progress(counter=3, answer_days=days(1))
    assert count_answer(p, False, 2, counts_as_day=True).answer_days == days(1, 2)
    assert count_answer(p, True, 2, counts_as_day=False).answer_days == days(1)


@pytest.mark.parametrize(
    "counter, answer_days, origin, expected",
    [
        (15, days(1, 2, 3, 4, 5), Origin.LEVEL, True),
        (15, days(1, 2, 3, 4), Origin.LEVEL, False),  # the 5-day minimum
        (14, days(1, 2, 3, 4, 5), Origin.LEVEL, False),
        (15, days(1, 2, 3, 4), Origin.HOLE, False),   # holes keep the minimum
        (15, days(40), Origin.REOPENED, True),        # §11 Reviews: not applied a second time
    ],
)
def test_is_passed(counter, answer_days, origin, expected):
    assert is_passed(progress(counter=counter, answer_days=answer_days, origin=origin)) is expected


def expected_answers(accuracy: Fraction) -> Fraction:
    """Exact mean number of answers from counter 0 to 15. Every step comes from count_answer."""
    top = RULES.pass_at
    # Unknowns E[0..top-1], E[top] = 0. Row k: E[k] - acc * E[up(k)] - (1 - acc) * E[down(k)] = 1.
    rows = []
    for k in range(top):
        row = [Fraction(0)] * top + [Fraction(1)]
        row[k] += 1
        for right, chance in ((True, accuracy), (False, 1 - accuracy)):
            nxt = count_answer(progress(counter=k), right, 1, counts_as_day=False).counter
            assert 0 <= nxt <= top, f"counter left 0..{top}: {nxt}"
            if nxt < top:
                row[nxt] -= chance
        rows.append(row)
    for i in range(top):  # Gauss-Jordan elimination
        pivot = next(r for r in range(i, top) if rows[r][i] != 0)
        rows[i], rows[pivot] = rows[pivot], rows[i]
        lead = rows[i][i]
        rows[i] = [v / lead for v in rows[i]]
        for r in range(top):
            if r != i and rows[r][i] != 0:
                factor = rows[r][i]
                rows[r] = [a - factor * b for a, b in zip(rows[r], rows[i])]
    return rows[0][top]


@pytest.mark.parametrize(
    "accuracy, expected, tolerance",
    [  # §11 Passing a theme, the answers-needed table
        (Fraction(95, 100), 16.6, 0.1),
        (Fraction(90, 100), 18.6, 0.1),
        (Fraction(80, 100), 24.4, 0.1),
        (Fraction(70, 100), 35.6, 0.1),
        (Fraction(60, 100), 65.0, 0.1),
        (Fraction(50, 100), 240, 1),
        (Fraction(1, 3), 197_000, 500),  # guessing among three options: "about 197,000"
    ],
)
def test_answers_needed_match_the_spec_table(accuracy, expected, tolerance):
    assert abs(float(expected_answers(accuracy)) - expected) <= tolerance
