from dataclasses import replace

import pytest

from coach.engine.levels import Level
from coach.engine.notebook import Origin, Outcome, ThemeProgress, ThemeState, progress_of
from coach.engine.notebook import TestOut as OpenTestOut  # pytest would try to collect a name starting "Test"
from coach.engine.testout import allowed, offer_due, step
from tests.fixtures.maps import tiny_map
from tests.fixtures.notebooks import plain_notebook


def progress(**changes) -> ThemeProgress:
    base = progress_of(plain_notebook(Level.B1, tiny_map()), "b1-passive")
    return replace(base, **{"state": ThemeState.ACTIVE, **changes})


def run(outcomes: list[Outcome]) -> tuple[OpenTestOut, list[bool | None]]:
    t, verdicts = OpenTestOut("b1-passive"), []
    for outcome in outcomes:
        t, verdict = step(t, outcome)
        verdicts.append(verdict)
    return t, verdicts


@pytest.mark.parametrize(
    "changes, expected",
    [
        ({}, True),                                                          # active theme of his level
        ({"state": ThemeState.IN_PLAN}, True),                               # "I know this" in the plan
        ({"test_out_used": True}, False),                                    # one attempt per theme
        ({"origin": Origin.HOLE}, False),                                    # not on holes
        ({"state": ThemeState.HOLE}, False),
        ({"state": ThemeState.IN_PLAN, "origin": Origin.REOPENED}, False),   # not on reopened themes
        ({"state": ThemeState.PAUSED}, False),
        ({"state": ThemeState.PASSED_REPEATING}, False),
    ],
)
def test_allowed(changes, expected):
    assert allowed(progress(**changes)) is expected


@pytest.mark.parametrize(
    "changes, expected",
    [
        ({"main_answers": 5, "opening_right": 5}, True),
        ({"main_answers": 4, "opening_right": 4}, False),
        ({"main_answers": 6, "opening_right": 6}, False),  # offered once, at the fifth answer
        ({"main_answers": 5, "opening_right": 4, "opening_broken": True}, False),
        ({"main_answers": 5, "opening_right": 5, "test_out_used": True}, False),
        ({"main_answers": 5, "opening_right": 5, "origin": Origin.HOLE}, False),
    ],
)
def test_offered_once_after_five_right_main_answers(changes, expected):
    assert offer_due(progress(**changes)) is expected


def test_five_right_in_a_row_pass():
    t, verdicts = run([Outcome.RIGHT] * 5)
    assert verdicts == [None, None, None, None, True]
    assert (t.theme_id, t.right) == ("b1-passive", 5)


@pytest.mark.parametrize("miss", [Outcome.WRONG, Outcome.DONT_KNOW])
def test_the_first_miss_ends_the_run(miss):
    t, verdicts = run([Outcome.RIGHT, Outcome.RIGHT, miss])
    assert verdicts == [None, None, False]
    assert t.right == 2
