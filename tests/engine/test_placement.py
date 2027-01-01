import math
from dataclasses import replace

import pytest

from coach.engine.levels import Level
from coach.engine.notebook import Outcome, ThemeState
from coach.engine.placement import (
    GRID,
    Placement,
    PlacementAnswer,
    PlacementItem,
    estimate_rounded_down,
    marks,
    next_item,
    next_level,
    record,
    result,
    start,
)
from coach.engine.rules import RULES
from tests.fixtures.maps import tiny_map


def _at(masses: dict[float, float]) -> Placement:
    """A posterior with the given mass on the given grid points and nothing elsewhere."""
    weights = [0.0] * len(GRID)
    for ability, mass in masses.items():
        weights[GRID.index(ability)] = mass
    return Placement(tuple(weights))


def _pool() -> list[PlacementItem]:
    """Ten items, each on its own theme, for every level A0 to C1."""
    return [
        PlacementItem(f"{lv.label.lower()}-q{n:02d}", f"{lv.label.lower()}-t{n:02d}", lv)
        for lv in Level
        if lv <= Level.C1
        for n in range(10)
    ]


def test_grid_runs_from_minus_half_to_six_and_a_half():
    assert len(GRID) == 141
    assert (GRID[0], GRID[80], GRID[100], GRID[-1]) == (-0.5, 3.5, 4.5, 6.5)


def test_start_is_a_normal_prior():
    i = GRID.index
    pl = start()  # mean 3.5, SD 2.0 (§22)
    assert pl.answers == ()
    assert sum(pl.weights) == pytest.approx(1.0)
    assert max(pl.weights) == pl.weights[i(3.5)]
    assert pl.weights[i(5.5)] / pl.weights[i(3.5)] == pytest.approx(math.exp(-0.5))
    declared = start(Level.B2)  # mean 4.5, SD 1.5
    assert declared.weights[i(6.0)] / declared.weights[i(4.5)] == pytest.approx(math.exp(-0.5))


def test_the_declared_spread_comes_from_the_rules():
    i = GRID.index
    narrow = start(Level.B2, rules=replace(RULES, placement_declared_sd=1.0))  # mean 4.5, SD 1.0
    assert narrow.weights[i(5.5)] / narrow.weights[i(4.5)] == pytest.approx(math.exp(-0.5))


@pytest.mark.parametrize(
    "outcome, at_35, at_45",
    [  # item at B1, difficulty 3.5. s(3.5) = 0.5; s(4.5) = 1 / (1 + e^-1.3) = 0.785835
        (Outcome.RIGHT, 0.5625, 0.812606),  # s + (1 - s) * 0.5 * 0.25
        (Outcome.DONT_KNOW, 0.25, 0.107083),  # (1 - s) * (1 - 0.5)
        (Outcome.WRONG, 0.1875, 0.080312),  # (1 - s) * 0.5 * 0.75
    ],
)
def test_record_applies_the_spec_likelihood(outcome, at_35, at_45):
    pl = start()
    item = PlacementItem("b1-q00", "b1-passive", Level.B1)
    after = record(pl, item, outcome)
    i35, i45 = GRID.index(3.5), GRID.index(4.5)
    gain = (after.weights[i45] / pl.weights[i45]) / (after.weights[i35] / pl.weights[i35])
    assert gain == pytest.approx(at_45 / at_35, rel=1e-4)
    assert sum(after.weights) == pytest.approx(1.0)
    assert after.answers == (PlacementAnswer(item, outcome),)


@pytest.mark.parametrize(
    "outcome, at_35, at_45",
    [  # he taps "I don't know" on 80% of what he cannot answer; s(3.5) = 0.5, s(4.5) = 0.785835
        (Outcome.RIGHT, 0.525, 0.796543),  # s + (1 - s) * 0.2 * 0.25; the other reading gives 0.6 and 0.828668
        (Outcome.DONT_KNOW, 0.4, 0.171332),  # (1 - s) * 0.8
        (Outcome.WRONG, 0.075, 0.032125),  # (1 - s) * 0.2 * 0.75
    ],
)
def test_the_idk_rate_is_the_share_of_unknown_questions_he_declines(outcome, at_35, at_45):
    pl = start()
    item = PlacementItem("b1-q00", "b1-passive", Level.B1)
    after = record(pl, item, outcome, rules=replace(RULES, placement_idk_rate=0.8))
    i35, i45 = GRID.index(3.5), GRID.index(4.5)
    gain = (after.weights[i45] / pl.weights[i45]) / (after.weights[i35] / pl.weights[i35])
    assert gain == pytest.approx(at_45 / at_35, rel=1e-4)


@pytest.mark.parametrize(
    "outcome, at_35, at_45",
    [  # of three options a guess is right once in three: s(3.5) = 0.5, s(4.5) = 0.785835
        (Outcome.RIGHT, 0.583333, 0.821529),  # s + (1 - s) * 0.5 / 3
        (Outcome.DONT_KNOW, 0.25, 0.107083),  # (1 - s) * 0.5, as of four
        (Outcome.WRONG, 0.166667, 0.071388),  # (1 - s) * 0.5 * 2 / 3
    ],
)
def test_a_right_answer_says_less_where_there_are_fewer_options(outcome, at_35, at_45):
    pl, item = start(), PlacementItem("ex-7", "b1-passive", Level.B1)
    after = record(pl, item, outcome, options=3)
    i35, i45 = GRID.index(3.5), GRID.index(4.5)
    gain = (after.weights[i45] / pl.weights[i45]) / (after.weights[i35] / pl.weights[i35])
    assert gain == pytest.approx(at_45 / at_35, rel=1e-4)
    assert record(pl, item, outcome, options=4) == record(pl, item, outcome)  # the test's own questions have four


@pytest.mark.parametrize(
    "pl, levels, expected",
    [
        (start(), set(Level), Level.B1),  # the mean is about 3.33
        (_at({2.9: 1.0}), set(Level), Level.A2),
        (_at({3.0: 1.0}), set(Level), Level.A2),  # 2.5 and 3.5 are equally far: the lower
        (_at({5.9: 1.0}), {Level.A0, Level.A1}, Level.A1),  # a course that ends at A1
        (_at({3.4: 1.0}), {Level.A0, Level.C1}, Level.C1),
    ],
)
def test_the_next_level_is_the_closest_to_the_posterior_mean(pl, levels, expected):
    assert next_level(pl, levels) is expected


def test_next_item_is_pitched_at_the_posterior_mean():
    pool = _pool()
    assert next_item(start(), pool).id == "b1-q00"  # prior mean about 3.33: B1 (3.5), lowest id
    assert next_item(start(), pool[::-1]).id == "b1-q00"
    assert next_item(_at({2.4: 1.0}), pool).id == "a2-q00"
    assert next_item(_at({3.0: 1.0}), pool).id == "a2-q00"  # 2.5 and 3.5 equally far: lower id
    assert next_item(_at({6.5: 1.0}), pool).id == "c1-q00"


def test_next_item_skips_used_items_and_asked_themes():
    first = PlacementItem("b1-q00", "b1-passive", Level.B1)
    same_theme = PlacementItem("b1-q01", "b1-passive", Level.B1)
    other = PlacementItem("b1-q02", "b1-used-to", Level.B1)
    pool = [first, same_theme, other]
    pl = replace(_at({3.5: 1.0}), answers=(PlacementAnswer(first, Outcome.RIGHT),))
    assert next_item(pl, pool) == other
    pl = replace(pl, answers=pl.answers + (PlacementAnswer(other, Outcome.WRONG),))
    assert next_item(pl, pool) is None  # nothing eligible left


@pytest.mark.parametrize(
    "masses, expected",
    [
        ({3.5: 0.625, 2.5: 0.375}, Level.A2),  # A2 is exactly 0.6 x B1: the lower one (§10)
        ({3.5: 0.63, 2.5: 0.37}, Level.B1),  # A2 is 0.587 x B1
        ({3.5: 0.45, 1.5: 0.30, 2.5: 0.25}, Level.B1),  # only the level directly below counts
        ({3.5: 0.40, 2.5: 0.30, 1.5: 0.30}, Level.A2),  # one step down, never two
        ({-0.5: 0.25, 0.5: 0.20, 1.5: 0.40, 2.5: 0.15}, Level.A0),  # below 1.0 is A0: 0.45
        ({4.95: 0.7, 5.0: 0.3}, Level.B2),  # level L covers [L, L + 1)
        ({5.0: 0.7, 4.95: 0.3}, Level.C1),
        ({6.5: 1.0}, Level.C1),  # never above C1
        ({6.25: 0.40, 5.5: 0.05, 4.5: 0.30, 3.5: 0.25}, Level.B2),  # C2 mass is C1's: 0.30 >= 0.27
    ],
)
def test_result_leans_low_and_stops_at_c1(masses, expected):
    assert result(_at(masses)) is expected


@pytest.mark.parametrize("outcome, expected", [(Outcome.DONT_KNOW, Level.A0), (Outcome.RIGHT, Level.C1)])
def test_ten_questions_then_a_result(outcome, expected):
    pool, pl = _pool(), start()
    while (item := next_item(pl, pool)) is not None:
        pl = record(pl, item, outcome)
    assert len(pl.answers) == 10
    assert len({a.item.theme_id for a in pl.answers}) == 10
    assert result(pl) is expected


@pytest.mark.parametrize(
    "masses, expected",
    [
        (None, Level.B1),  # the bare prior: mean about 3.3
        ({3.95: 1.0}, Level.B1),  # rounded down, not to the nearest whole number (4, B2)
        ({2.5: 0.5, 4.5: 0.5}, Level.B1),  # mean 3.5; result() gives A2
        ({-0.5: 0.6, 0.5: 0.4}, Level.A0),  # mean -0.1: never below A0
        ({6.5: 1.0}, Level.C1),  # mean 6.5: never above C1
    ],
)
def test_an_unfinished_test_starts_from_the_estimate_rounded_down(masses, expected):
    pl = start() if masses is None else _at(masses)
    assert estimate_rounded_down(pl) is expected


def test_marks_below_the_final_level():
    tmap = tiny_map()
    pl = start(Level.B1)
    for theme_id, level, outcome, tag in [
        ("a2-comparatives", Level.A2, Outcome.RIGHT, None),
        ("a1-articles", Level.A1, Outcome.WRONG, "article-omitted"),  # its own tag: a hole at once
        ("a2-past-simple", Level.A2, Outcome.WRONG, "be-omitted"),  # a1-be's tag: only suspect
        ("a1-plural", Level.A1, Outcome.DONT_KNOW, None),
        ("b1-present-perfect", Level.B1, Outcome.WRONG, "ps-for-pp"),  # at the final level
        ("b2-wish", Level.B2, Outcome.RIGHT, None),  # above the final level
    ]:
        pl = record(pl, PlacementItem(f"q-{theme_id}", theme_id, level), outcome, tag)
    assert marks(pl, Level.B1, tmap) == {
        "a2-comparatives": ThemeState.CHECKED_ONCE,
        "a1-articles": ThemeState.HOLE,
        "a2-past-simple": ThemeState.SUSPECT,
        "a1-plural": ThemeState.SUSPECT,
    }
    assert marks(pl, Level.A2, tmap) == {
        "a1-articles": ThemeState.HOLE,
        "a1-plural": ThemeState.SUSPECT,
    }


def test_an_i_dont_know_is_only_suspect_even_with_a_tag():
    # "I don't know" records no mistake tag; a caller that passes one still gets a suspect, not a hole
    item = PlacementItem("q-a1-articles", "a1-articles", Level.A1)
    pl = record(start(Level.B1), item, Outcome.DONT_KNOW, "article-omitted")
    assert marks(pl, Level.B1, tiny_map()) == {"a1-articles": ThemeState.SUSPECT}
