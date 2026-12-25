"""A course whose map ends at A1: nothing moves a learner above it, and past its last theme he is told he finished."""

from dataclasses import replace

import pytest

from coach.engine.adopt import adopt_map
from coach.engine.effects import LevelChanged, LevelUpCheckOffer, MapFinished
from coach.engine.level_evidence import too_easy_allowed
from coach.engine.levels import Level
from coach.engine.notebook import (
    Answer,
    AnswerKind,
    DayState,
    ExerciseRequest,
    LevelCounters,
    Notebook,
    Outcome,
    Purpose,
    ThemeState,
    progress_of,
    with_progress,
)
from coach.engine.rules import RULES
from coach.engine.session import begin_day, can_set_level, new_notebook, record_answer, set_level, too_easy
from coach.engine.themes import Theme, ThemeMap, build_map
from tests.fixtures.maps import full_map, tiny_map

SHORT = build_map(
    [
        Theme("es-a0-one", Level.A0, 1001),
        Theme("es-a0-two", Level.A0, 1002),
        Theme("es-a1-one", Level.A1, 1003),
        Theme("es-a1-two", Level.A1, 1004),
    ],
    {},
)
LONGER = build_map([*SHORT.themes.values(), Theme("es-a2-one", Level.A2, 1005)], {})


def test_the_highest_level_of_a_map_is_the_highest_with_a_theme():
    assert (SHORT.highest(), tiny_map().highest(), full_map().highest()) == (Level.A1, Level.B2, Level.C2)
    assert ThemeMap({}, {}).highest() is None


def a1_learner(**fields) -> Notebook:
    return replace(new_notebook(Level.A1, SHORT), day=40, **fields)


def test_no_check_of_a_level_the_course_does_not_have():
    nb = a1_learner()
    assert not too_easy_allowed(nb, SHORT) and too_easy(nb, SHORT) == (nb, [])
    assert too_easy_allowed(adopt_map(nb, LONGER), LONGER)
    strong = a1_learner(counters=LevelCounters(up=1000), first_theme=None, first_theme_ends_on=None)
    assert not any(isinstance(e, LevelUpCheckOffer) for e in begin_day(strong, SHORT)[1])
    assert LevelUpCheckOffer(Level.A2) in begin_day(adopt_map(strong, LONGER), LONGER)[1]


@pytest.mark.parametrize("level", [Level.A2, Level.B1, Level.C1])
def test_a_level_above_the_course_cannot_be_set_by_hand(level):
    nb = a1_learner()
    assert not can_set_level(nb, SHORT, level) and set_level(nb, SHORT, level) == (nb, [])
    assert can_set_level(nb, SHORT, Level.A0)


def finished_but_one(tmap: ThemeMap) -> Notebook:
    """An A1 learner whose one theme left needs one more right answer to pass."""
    nb = new_notebook(Level.A1, tmap)
    last = nb.first_theme
    for theme in tmap.at(Level.A1):
        if theme.id != last:
            nb = with_progress(nb, replace(progress_of(nb, theme.id), state=ThemeState.CHECKED))
    p = replace(progress_of(nb, last), counter=RULES.pass_at - 1, main_answers=20, answer_days=frozenset({2, 3, 5, 7}))
    request = ExerciseRequest(last, Purpose.MAIN)
    return replace(with_progress(nb, p), day=40, today=DayState(main_slots=1, open=request))


def answer_right(nb: Notebook, tmap: ThemeMap):
    return record_answer(nb, tmap, Answer(nb.today.open.theme_id, AnswerKind.MAIN, Outcome.RIGHT))


def test_the_last_theme_of_the_course_ends_the_map_and_leaves_him_at_his_level():
    nb, effects = answer_right(finished_but_one(SHORT), SHORT)
    assert MapFinished() in effects and not any(isinstance(e, LevelChanged) for e in effects)
    assert nb.level is Level.A1 and nb.map_finished_told


def test_a_course_that_grew_a_level_starts_him_on_it():
    nb, _ = answer_right(finished_but_one(SHORT), SHORT)
    nb, _ = begin_day(adopt_map(nb, LONGER), LONGER)
    assert progress_of(nb, "es-a2-one").state is ThemeState.ACTIVE
