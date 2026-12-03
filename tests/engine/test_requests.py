from dataclasses import replace

import pytest

from coach.engine.levels import Level
from coach.engine.notebook import (
    AnswerKind,
    DayState,
    ExerciseRequest,
    Purpose,
    SideKind,
    TagHit,
    ThemeState,
    progress_of,
    with_progress,
)
from coach.engine.requests import KIND_FOR, main_request, next_main_theme, side_request
from tests.fixtures.maps import tiny_map
from tests.fixtures.notebooks import plain_notebook

TMAP = tiny_map()
HIT = TagHit("ps-for-pp", "tense", "b1-present-perfect", "b1-passive", 19)


def put(nb, theme_id, **changes):
    return with_progress(nb, replace(progress_of(nb, theme_id), **changes))


def learner(main_answers=0):
    nb = replace(plain_notebook(Level.B1, TMAP), day=20, tag_hits=(HIT, replace(HIT, day=20)))
    nb = put(nb, "b1-conditionals", state=ThemeState.ACTIVE, started_on=3)
    return put(nb, "b1-passive", state=ThemeState.ACTIVE, started_on=1, main_answers=main_answers)


def test_main_slots_take_the_active_themes_in_turn():
    turns = [next_main_theme(replace(learner(), today=DayState(served_main=k))) for k in range(4)]
    assert turns == ["b1-passive", "b1-conditionals", "b1-passive", "b1-conditionals"]
    next_day = [next_main_theme(replace(learner(), day=21, today=DayState(served_main=k))) for k in range(2)]
    assert next_day == ["b1-conditionals", "b1-passive"]  # each day starts one theme further on
    assert next_main_theme(plain_notebook(Level.B1, TMAP)) is None


@pytest.mark.parametrize(
    "done, card, contrast, tag",
    [
        (0, True, False, None),  # answer 1: under the rule card (§12)
        (1, False, False, None),
        (3, False, False, "ps-for-pp"),  # answer 4: one of his own mistakes, 1 in 4 (§15)
        (4, False, False, None),
        (5, False, True, None),  # answer 6: first contrast exercise (§11)
        (6, False, False, None),
        (7, False, False, "ps-for-pp"),  # answer 8
        (8, False, True, None),  # answer 9: 1 in 3 from the sixth
        (11, False, True, None),  # answer 12: contrast, so no own-mistake tag
        (15, False, False, "ps-for-pp"),  # answer 16
    ],
)
def test_main_request(done, card, contrast, tag):
    assert main_request(learner(done), TMAP, "b1-passive") == ExerciseRequest(
        "b1-passive",
        Purpose.MAIN,
        contrast=contrast,
        prefer_tag=tag,
        show_rule_card=card,
    )


def test_no_own_mistake_tag_without_a_history():
    nb = replace(learner(3), tag_hits=())
    assert main_request(nb, TMAP, "b1-passive").prefer_tag is None


@pytest.mark.parametrize(
    "kind, purpose",
    [
        (SideKind.SECOND_CHECK, Purpose.SECOND_CHECK),
        (SideKind.URGENT_CHECK, Purpose.SPOT_CHECK),
        (SideKind.PREREQ_CHECK, Purpose.SPOT_CHECK),
        (SideKind.SPOT_CHECK, Purpose.SPOT_CHECK),
        (SideKind.CONFIRM_CHECK, Purpose.SPOT_CHECK),
        (SideKind.REVIEW, Purpose.REVIEW),
    ],
)
def test_side_request_for_a_theme(kind, purpose):
    assert side_request(kind, "a1-be") == ExerciseRequest("a1-be", purpose, side_kind=kind)


def test_side_request_for_a_focus_thread():
    assert side_request(SideKind.FOCUS, "tense") == ExerciseRequest(
        "",
        Purpose.FOCUS,
        family="tense",
        side_kind=SideKind.FOCUS,
    )


def test_kind_for_maps_every_purpose():
    assert dict(KIND_FOR) == {
        Purpose.MAIN: AnswerKind.MAIN,
        Purpose.REVIEW: AnswerKind.REVIEW,
        Purpose.SPOT_CHECK: AnswerKind.SPOT_CHECK,
        Purpose.SECOND_CHECK: AnswerKind.SECOND_CHECK,
        Purpose.FOCUS: AnswerKind.FOCUS,
        Purpose.EXTRA: AnswerKind.EXTRA,
        Purpose.ONE_MORE: AnswerKind.ONE_MORE,
        Purpose.TEST_OUT: AnswerKind.TEST_OUT,
        Purpose.LEVEL_UP_CHECK: AnswerKind.LEVEL_UP_CHECK,
    }
    with pytest.raises(TypeError):
        KIND_FOR[Purpose.MAIN] = AnswerKind.EXTRA
