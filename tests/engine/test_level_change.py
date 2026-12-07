from dataclasses import replace

import pytest

from coach.engine.effects import LevelChanged
from coach.engine.level_change import can_move_down, change_level, level_done
from coach.engine.level_evidence import too_hard_allowed
from coach.engine.levels import Level
from coach.engine.notebook import (
    DayState,
    ExerciseRequest,
    LevelCounters,
    LevelUpCheck,
    Origin,
    Purpose,
    TestOut,
    ThemeState,
    progress_of,
    with_progress,
)
from tests.fixtures.maps import full_map, tiny_map
from tests.fixtures.notebooks import plain_notebook

S = ThemeState


def _set(nb, theme_id, **fields):
    return with_progress(nb, replace(progress_of(nb, theme_id), **fields))


def test_level_done_needs_every_theme_of_the_level_done():
    nb = plain_notebook(Level.B2, tiny_map())
    assert not level_done(nb, tiny_map())
    nb = _set(nb, "b2-third-conditional", state=S.PASSED_DROPPED)
    nb = _set(nb, "b2-wish", state=S.SUSPECT)
    assert not level_done(nb, tiny_map())
    nb = _set(nb, "b2-wish", state=S.CHECKED_ONCE)
    assert level_done(nb, tiny_map())


def test_an_empty_level_is_never_done():
    assert not level_done(plain_notebook(Level.C1, tiny_map()), tiny_map())


def test_he_can_move_down_only_into_a_level_that_is_not_done():
    m = tiny_map()
    nb = plain_notebook(Level.B2, m)
    assert can_move_down(nb, m)  # B1 is in the plan
    for theme in m.at(Level.B1):
        nb = _set(nb, theme.id, state=S.CHECKED)
    assert not can_move_down(nb, m)  # B1 is done
    assert can_move_down(plain_notebook(Level.A1, m), m)  # A0 has no themes, so it is never done
    assert not can_move_down(plain_notebook(Level.A0, m), m)  # nothing below A0


def test_the_same_level_changes_nothing():
    nb = plain_notebook(Level.B1, tiny_map())
    assert change_level(nb, tiny_map(), Level.B1) == (nb, [])


@pytest.mark.parametrize("new", [Level.A2, Level.C2])
def test_a_level_change_moves_one_level(new):
    with pytest.raises(ValueError):
        change_level(plain_notebook(Level.B2, tiny_map()), tiny_map(), new)


def test_too_hard_during_a_test_out_with_extras_pending():
    nb = _set(
        plain_notebook(Level.B1, tiny_map()),
        "b1-present-perfect",
        state=S.ACTIVE,
        counter=4,
        answer_days=frozenset({1, 2, 3, 4}),
        started_on=1,
        main_answers=6,
        test_out_used=True,
    )
    nb = replace(
        nb,
        day=5,
        first_theme="b1-present-perfect",
        first_theme_ends_on=7,
        test_out=TestOut("b1-present-perfect", right=2),
        move_down_offered=True,
        counters=LevelCounters(down=4, up=3, too_easy_on=2),
        today=DayState(
            main_slots=3,
            served_main=2,
            answered=1,
            extras_theme="b1-present-perfect",
            extras_left=2,
            extras_deferred=True,
            open=ExerciseRequest("b1-present-perfect", Purpose.TEST_OUT, planned=False),
        ),
    )
    after, effects = change_level(nb, tiny_map(), Level.A2)
    assert effects == [LevelChanged(Level.B1, Level.A2)]
    assert (after.level, after.test_out, after.level_up_check) == (Level.A2, None, None)
    assert progress_of(after, "b1-present-perfect").test_out_used is False  # attempt kept (§13)
    assert after.today.open is None
    assert (after.today.extras_left, after.today.extras_deferred) == (0, False)
    assert after.today.extras_theme == "b1-present-perfect"  # no second pair of extras today
    assert (after.today.main_slots, after.today.served_main, after.today.answered) == (3, 2, 1)
    assert after.move_down_offered is False
    assert after.counters == LevelCounters(too_easy_on=2)
    assert after.first_theme_ends_on is None


def test_too_hard_halfway_through_a_level_up_check():
    nb = replace(
        plain_notebook(Level.B1, tiny_map()),
        day=20,
        counters=LevelCounters(up=22, down_quiet_until=25),  # inside the quiet period after "Stay"
        level_up_check=LevelUpCheck(asked=2, right=1),
        today=DayState(open=ExerciseRequest("b2-wish", Purpose.LEVEL_UP_CHECK, planned=False)),
    )
    after, _ = change_level(nb, tiny_map(), Level.A2)
    assert (after.level, after.level_up_check, after.today.open) == (Level.A2, None, None)
    assert after.counters == LevelCounters(down_quiet_until=25)  # cancelled, not declined


@pytest.mark.parametrize(
    "purpose, theme_id, planned, kept",
    [
        (Purpose.EXTRA, "b1-present-perfect", False, False),
        (Purpose.MAIN, "b1-present-perfect", True, True),
        (Purpose.SPOT_CHECK, "a1-be", True, True),
    ],
)
def test_a_move_closes_only_an_open_request_it_cancels(purpose, theme_id, planned, kept):
    req = ExerciseRequest(theme_id, purpose, planned=planned)
    nb = replace(plain_notebook(Level.B1, tiny_map()), today=DayState(open=req))
    after, _ = change_level(nb, tiny_map(), Level.A2)
    assert after.today.open == (req if kept else None)


def test_moving_down_pauses_everything_above_and_opens_the_new_level():
    nb = plain_notebook(Level.B1, tiny_map())
    nb = _set(nb, "b1-present-perfect", state=S.ACTIVE, counter=6, answer_days=frozenset({1, 2, 3}), started_on=1)
    nb = _set(nb, "b2-wish", state=S.ACTIVE, counter=2, started_on=9)
    nb = _set(nb, "a2-past-simple", state=S.CHECKED_ONCE, checked_right_on=2)
    nb = _set(nb, "a2-comparatives", state=S.SUSPECT, suspect_on=4)
    nb = _set(nb, "a1-articles", state=S.HOLE)
    nb = replace(nb, day=20)
    after, _ = change_level(nb, tiny_map(), Level.A2)
    pp = progress_of(after, "b1-present-perfect")
    assert (pp.state, pp.counter, pp.answer_days, pp.started_on) == (
        S.PAUSED,
        6,
        frozenset({1, 2, 3}),
        1,
    )
    assert (pp.paused_by_move_down, pp.paused_on, pp.resume_ready) == (True, 20, False)
    wish = progress_of(after, "b2-wish")
    assert (wish.state, wish.counter, wish.paused_by_move_down) == (S.PAUSED, 2, True)
    assert progress_of(after, "b1-conditionals").state is S.IN_PLAN
    some_any = progress_of(after, "a2-some-any")
    assert (some_any.state, some_any.entry_check) == (S.IN_PLAN, True)
    for unchanged in ("a2-past-simple", "a2-comparatives", "a1-articles", "a1-be"):
        assert progress_of(after, unchanged) == progress_of(nb, unchanged)


def test_moving_up_pauses_the_old_level_and_assumes_its_untouched_themes_known():
    nb = plain_notebook(Level.B1, tiny_map())
    nb = _set(nb, "b1-present-perfect", state=S.ACTIVE, counter=9, started_on=3, main_answers=12)
    nb = _set(nb, "a1-articles", state=S.ACTIVE, origin=Origin.HOLE, counter=5, started_on=8)
    nb = _set(nb, "b1-passive", state=S.PASSED_REPEATING, passed_on=10, review_due=13)
    nb = _set(nb, "b1-reported", origin=Origin.REOPENED, counter=8, main_answers=18)
    nb = _set(nb, "b2-wish", state=S.PAUSED, counter=4, paused_on=12, paused_by_move_down=True)
    nb = _set(nb, "b2-third-conditional", state=S.PAUSED, counter=3, paused_on=15)
    nb = replace(nb, day=30)
    after, effects = change_level(nb, tiny_map(), Level.B2)
    assert effects == [LevelChanged(Level.B1, Level.B2)]
    pp = progress_of(after, "b1-present-perfect")
    assert (pp.state, pp.counter, pp.paused_by_move_down, pp.paused_on, pp.resume_ready) == (
        S.PAUSED,
        9,
        False,
        30,
        False,
    )
    assert progress_of(after, "a1-articles").state is S.ACTIVE  # a hole below stays active
    assert progress_of(after, "b1-conditionals").state is S.ASSUMED_KNOWN
    assert progress_of(after, "b1-used-to").state is S.ASSUMED_KNOWN
    assert progress_of(after, "b1-reported").state is S.IN_PLAN  # has answers: stays in the plan
    assert progress_of(after, "b1-passive") == progress_of(nb, "b1-passive")
    wish = progress_of(after, "b2-wish")
    assert (wish.state, wish.counter, wish.paused_by_move_down, wish.resume_ready) == (
        S.PAUSED,
        4,
        False,
        True,
    )
    assert progress_of(after, "b2-third-conditional") == progress_of(nb, "b2-third-conditional")


def test_moving_down_from_a1_to_a0():
    tmap = full_map()
    nb = _set(plain_notebook(Level.A1, tmap), "a1-01", state=S.ACTIVE, counter=4, started_on=1)
    after, effects = change_level(nb, tmap, Level.A0)
    assert effects == [LevelChanged(Level.A1, Level.A0)]
    p = progress_of(after, "a1-01")
    assert (p.state, p.counter, p.paused_by_move_down) == (S.PAUSED, 4, True)
    a0 = [progress_of(after, t.id) for t in tmap.at(Level.A0)]
    assert len(a0) == 20 and all(t.state is S.IN_PLAN and t.entry_check for t in a0)
    assert not too_hard_allowed(after, tmap)  # no move below A0
