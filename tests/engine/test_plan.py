from dataclasses import replace

import pytest

from coach.engine.levels import Level
from coach.engine.notebook import Origin, ThemeState, progress_of, with_progress
from coach.engine.plan import (
    active, active_limit, fill_active, in_first_theme_period, mark_passed_elsewhere,
    pending_entry_check, queue, shrink_active,
)
from coach.engine.themes import build_map
from tests.fixtures.maps import tiny_map
from tests.fixtures.notebooks import plain_notebook

ACTIVE, IN_PLAN, PAUSED, HOLE = (
    ThemeState.ACTIVE, ThemeState.IN_PLAN, ThemeState.PAUSED, ThemeState.HOLE,
)


def put(nb, theme_id, **changes):
    return with_progress(nb, replace(progress_of(nb, theme_id), **changes))


def test_active_orders_by_start_day_then_id():
    nb = plain_notebook(Level.B1, tiny_map())
    nb = put(nb, "b1-used-to", state=ACTIVE, started_on=2)
    nb = put(nb, "b1-passive", state=ACTIVE, started_on=5)
    nb = put(nb, "b1-conditionals", state=ACTIVE, started_on=2)
    assert active(nb) == ["b1-conditionals", "b1-used-to", "b1-passive"]


def test_first_theme_period_ends_after_its_last_day():
    nb = replace(plain_notebook(Level.B1, tiny_map()), first_theme_ends_on=7, day=7)
    assert in_first_theme_period(nb)
    assert not in_first_theme_period(replace(nb, day=8))
    assert not in_first_theme_period(replace(nb, first_theme_ends_on=None))


@pytest.mark.parametrize("per_day, limit", [(1, 1), (3, 2), (5, 2), (10, 3)])
def test_active_limit_follows_the_setting(per_day, limit):
    nb = plain_notebook(Level.B1, tiny_map(), questions_per_day=per_day)
    assert active_limit(nb) == limit
    assert active_limit(replace(nb, first_theme_ends_on=7)) == 1   # §9: the first theme is alone


def test_active_limit_runs_at_three_a_day_during_a_fast_start():
    nb = replace(plain_notebook(Level.B1, tiny_map(), questions_per_day=1), fast_start_until=7, day=7)
    assert active_limit(nb) == 2
    assert active_limit(replace(nb, day=8)) == 1


def test_queue_follows_the_plan_order():
    tmap = tiny_map()
    nb = plain_notebook(Level.B1, tmap)
    nb = put(nb, "b1-present-perfect", state=ACTIVE, started_on=1)
    nb = put(nb, "a2-past-simple", state=HOLE)                  # (1) prerequisite of an active theme
    nb = put(nb, "b1-used-to", origin=Origin.REOPENED)          # (2) reopened
    nb = put(nb, "a1-plural", state=PAUSED, paused_on=5, resume_ready=True)
    nb = put(nb, "a2-some-any", state=PAUSED, paused_on=2, resume_ready=True)
    nb = put(nb, "b1-conditionals", state=PAUSED, paused_on=1)  # no pass since its pause: waits
    nb = put(nb, "b2-wish", state=PAUSED, paused_on=1, resume_ready=True)  # above his level: waits
    nb = put(nb, "b1-reported", entry_check=True)               # (3) entry check: queued with its level
    nb = put(nb, "a1-articles", state=HOLE)                     # (3) remaining holes
    nb = put(nb, "a2-comparatives", state=HOLE)
    assert queue(nb, tmap) == [
        "a2-past-simple",
        "b1-used-to", "a2-some-any", "a1-plural",
        "b1-passive", "a1-articles", "b1-reported", "a2-comparatives",
        "b2-third-conditional",
    ]


def test_queue_alternates_level_themes_with_remaining_holes():
    tmap = tiny_map()
    nb = plain_notebook(Level.B1, tmap)
    for theme_id in ["b1-present-perfect", "b1-conditionals", "b1-passive", "b1-used-to"]:
        nb = put(nb, theme_id, state=ThemeState.PASSED_REPEATING)
    for theme_id in ["a2-comparatives", "a1-plural", "a1-articles"]:
        nb = put(nb, theme_id, state=HOLE)
    assert queue(nb, tmap) == [
        "b1-reported", "a1-articles", "a1-plural", "a2-comparatives",
        "b2-third-conditional", "b2-wish",
    ]


def test_queue_looks_three_level_themes_ahead_for_holes():
    base = tiny_map()
    tmap = build_map(
        [replace(t, prerequisites=("a1-articles",)) if t.id == "b1-used-to" else t
         for t in base.themes.values()],
        base.families,
    )
    nb = put(plain_notebook(Level.B1, tmap), "a1-articles", state=HOLE)
    assert queue(nb, tmap)[:2] == ["b1-present-perfect", "a1-articles"]   # b1-used-to is 4th
    nb = put(nb, "b1-present-perfect", state=ACTIVE, started_on=1)
    assert queue(nb, tmap)[0] == "a1-articles"                             # now within 3


def test_queue_takes_every_paused_theme_once_nothing_at_or_above_his_level_is_in_plan():
    tmap = tiny_map()
    nb = plain_notebook(Level.B1, tmap)
    for theme_id in ["b1-present-perfect", "b1-passive"]:
        nb = put(nb, theme_id, state=ThemeState.PASSED_REPEATING)
    nb = put(nb, "b1-used-to", state=ACTIVE, started_on=20)
    nb = put(nb, "b1-conditionals", state=PAUSED, paused_on=9)       # no pass since its pause
    nb = put(nb, "b2-wish", state=PAUSED, paused_on=12)              # above his level
    nb = put(nb, "b2-third-conditional", state=PAUSED, paused_on=3, paused_by_move_down=True)
    nb = put(nb, "a2-comparatives", state=PAUSED, paused_on=9, resume_ready=True)
    nb = put(nb, "a1-articles", state=HOLE)
    assert queue(nb, tmap) == ["a2-comparatives", "b1-reported", "a1-articles"]
    nb = put(nb, "b1-reported", state=ThemeState.PASSED_REPEATING)   # nothing of B1 or B2 in plan
    assert queue(nb, tmap) == ["a2-comparatives", "b1-conditionals", "b2-wish", "a1-articles"]


def test_fill_active_takes_the_queue_up_to_the_limit():
    tmap = tiny_map()
    nb = put(replace(plain_notebook(Level.B1, tmap), day=4), "a2-past-simple", state=HOLE)
    filled = fill_active(nb, tmap)
    assert active(filled) == ["a2-past-simple", "b1-present-perfect"]
    hole = progress_of(filled, "a2-past-simple")
    assert (hole.origin, hole.started_on, hole.answers_since_start) == (Origin.HOLE, 4, 0)
    assert progress_of(filled, "b1-present-perfect").origin is Origin.LEVEL
    assert progress_of(filled, "b1-conditionals").state is IN_PLAN


def test_fill_active_brings_back_a_paused_theme_with_its_counter():
    tmap = tiny_map()
    nb = replace(plain_notebook(Level.B1, tmap), day=30)
    nb = put(nb, "b1-conditionals", state=ACTIVE, started_on=20)
    nb = put(nb, "b1-passive", state=PAUSED, started_on=3, counter=9,
             answer_days=frozenset({3, 4, 5}), answers_since_start=12, paused_on=10,
             resume_ready=True)
    p = progress_of(fill_active(nb, tmap), "b1-passive")
    assert (p.state, p.started_on, p.counter, p.answer_days) == (ACTIVE, 3, 9, frozenset({3, 4, 5}))
    assert (p.answers_since_start, p.paused_on, p.resume_ready) == (0, None, False)


def test_fill_active_keeps_the_first_theme_alone_in_its_week():
    tmap = tiny_map()
    nb = replace(plain_notebook(Level.B1, tmap, questions_per_day=10), day=3,
                 first_theme="b1-present-perfect", first_theme_ends_on=7)
    nb = put(nb, "b1-present-perfect", state=ACTIVE, started_on=1)
    assert active(fill_active(nb, tmap)) == ["b1-present-perfect"]
    after = fill_active(replace(nb, day=8, first_theme_ends_on=None), tmap)
    assert active(after) == ["b1-present-perfect", "b1-conditionals", "b1-passive"]


def test_fill_active_stops_at_a_theme_that_waits_for_its_entry_check():
    tmap = tiny_map()
    nb = replace(plain_notebook(Level.B1, tmap, questions_per_day=10), day=4)
    nb = put(nb, "b1-present-perfect", state=ACTIVE, started_on=1)
    nb = put(nb, "b1-passive", entry_check=True)
    filled = fill_active(nb, tmap)
    assert active(filled) == ["b1-present-perfect", "b1-conditionals"]
    assert progress_of(filled, "b1-used-to").state is IN_PLAN               # not taken past it
    failed = put(filled, "b1-passive", entry_check=False)                   # wrong: it starts at once
    assert active(fill_active(failed, tmap)) == [
        "b1-present-perfect", "b1-conditionals", "b1-passive"]
    passed = put(filled, "b1-passive", state=ThemeState.CHECKED_ONCE)        # right: the next one starts
    assert active(fill_active(passed, tmap)) == [
        "b1-present-perfect", "b1-conditionals", "b1-used-to"]


def test_pending_entry_check_is_the_head_of_the_queue_while_there_is_room():
    tmap = tiny_map()
    nb = replace(plain_notebook(Level.B1, tmap), day=4)
    nb = put(nb, "b1-conditionals", entry_check=True)
    assert pending_entry_check(nb, tmap) is None                   # b1-present-perfect is first
    nb = put(nb, "b1-present-perfect", state=ACTIVE, started_on=1)
    assert pending_entry_check(nb, tmap) == "b1-conditionals"
    full = put(nb, "a2-past-simple", state=ACTIVE, origin=Origin.HOLE, started_on=2)
    assert pending_entry_check(full, tmap) is None                 # two active at 3 a day
    done = nb
    for theme_id in tmap.themes:
        done = put(done, theme_id, state=ThemeState.PASSED_RETIRED)
    assert pending_entry_check(done, tmap) is None                 # nothing queued


def test_shrink_active_pauses_the_most_recently_started_themes():
    # Review Focus: from 10 a day with three active themes to 1 a day
    tmap = tiny_map()
    nb = replace(plain_notebook(Level.B1, tmap, questions_per_day=10), day=12)
    nb = put(nb, "b1-conditionals", state=ACTIVE, started_on=1)
    nb = put(nb, "b1-present-perfect", state=ACTIVE, started_on=4, counter=9,
             answer_days=frozenset({4, 5, 6}))
    nb = put(nb, "a2-past-simple", state=ACTIVE, origin=Origin.HOLE, started_on=6, counter=3)
    assert active(shrink_active(nb)) == active(nb)
    shrunk = shrink_active(replace(nb, questions_per_day=1))
    assert active(shrunk) == ["b1-conditionals"]
    kept = progress_of(shrunk, "b1-present-perfect")
    assert (kept.state, kept.counter, kept.answer_days) == (PAUSED, 9, frozenset({4, 5, 6}))
    assert (kept.paused_on, kept.resume_ready, kept.paused_by_move_down) == (12, True, False)
    assert progress_of(shrunk, "a2-past-simple").counter == 3
    assert queue(shrunk, tmap)[:2] == ["a2-past-simple", "b1-present-perfect"]


def test_shrink_active_breaks_a_start_day_tie_by_highest_id():
    nb = replace(plain_notebook(Level.B1, tiny_map(), questions_per_day=3), day=9)
    for theme_id, started in [("b1-conditionals", 1), ("b1-passive", 4), ("b1-used-to", 4)]:
        nb = put(nb, theme_id, state=ACTIVE, started_on=started)
    assert active(shrink_active(nb)) == ["b1-conditionals", "b1-passive"]


def test_shrink_active_when_a_fast_start_ends():
    # Review Focus: a fast start ends
    nb = replace(plain_notebook(Level.B1, tiny_map(), questions_per_day=1), fast_start_until=7, day=7)
    nb = put(nb, "b1-present-perfect", state=ACTIVE, started_on=1)
    nb = put(nb, "b1-conditionals", state=ACTIVE, started_on=5)
    assert len(active(shrink_active(nb))) == 2
    assert active(shrink_active(replace(nb, day=8))) == ["b1-present-perfect"]


def test_a_pass_frees_paused_themes_except_those_paused_by_a_move_down():
    nb = plain_notebook(Level.B1, tiny_map())
    nb = put(nb, "b1-passive", state=PAUSED, paused_on=3)
    nb = put(nb, "b2-wish", state=PAUSED, paused_on=3, paused_by_move_down=True)
    nb = mark_passed_elsewhere(nb, "b1-conditionals")
    assert progress_of(nb, "b1-passive").resume_ready
    assert not progress_of(nb, "b2-wish").resume_ready
