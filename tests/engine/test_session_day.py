from dataclasses import replace
from types import MappingProxyType

import pytest

from coach.engine.effects import LevelUpCheckOffer, MoveDownOffer, StreakChanged
from coach.engine.levels import Level
from coach.engine.notebook import (
    ExerciseRequest,
    LevelCounters,
    LevelUpCheck,
    Purpose,
    SideKind,
    Streak,
    TagHit,
    TestOut,
    ThemeProgress,
    ThemeState,
    progress_of,
    with_progress,
)
from coach.engine.plan import active
from coach.engine.requests import side_request
from coach.engine.rules import RULES
from coach.engine.session import begin_day, new_notebook, next_request, set_paused, skip_open
from coach.engine.slots import day_slots
from tests.fixtures.maps import tiny_map
from tests.fixtures.notebooks import plain_notebook

TMAP = tiny_map()


def learner(*progress, day=20, **changes):
    """B1 at 3 a day, past the first theme's week, b1-present-perfect active since day 1."""
    nb = plain_notebook(Level.B1, TMAP)
    nb = with_progress(
        nb, ThemeProgress("b1-present-perfect", ThemeState.ACTIVE, counter=8, main_answers=10, started_on=1)
    )
    for p in progress:
        nb = with_progress(nb, p)
    nb = replace(nb, day=day, first_theme="b1-present-perfect", **changes)
    return replace(nb, today=day_slots(nb))


def repeating(theme_id, due):
    return ThemeProgress(
        theme_id,
        ThemeState.PASSED_REPEATING,
        counter=15,
        passed_on=1,
        review_step=2,
        review_due=due,
        last_review_on=due - 14,
    )


def answer_open(nb):
    req = nb.today.open
    if req.purpose is Purpose.REVIEW:
        p = progress_of(nb, req.theme_id)
        if p.state is ThemeState.PASSED_REPEATING:  # a review of a retired theme is practice only
            nb = with_progress(nb, replace(p, review_due=nb.day + 3))
    return replace(nb, today=replace(nb.today, open=None, answered=nb.today.answered + 1))


def serve(nb, n):
    reqs = []
    for _ in range(n):
        nb, req = next_request(nb, TMAP)
        if req is None:
            break
        reqs.append(req)
        nb = answer_open(nb)
    return nb, reqs


def go_silent(nb, days):
    effects = []
    for _ in range(days):
        nb, eff = begin_day(nb, TMAP)
        effects += eff
    return nb, effects


def silent_learner():
    return learner(
        repeating("b1-conditionals", 25),
        repeating("b1-passive", 26),
        repeating("b1-used-to", 27),
        streak=Streak(current=10, longest=10, freezes=2),
        counters=LevelCounters(down=5, up=7),
    )


# new_notebook


def test_new_notebook_starts_the_first_theme_of_his_level():
    nb = new_notebook(Level.B1, TMAP)
    assert (nb.level, nb.questions_per_day, nb.day) == (Level.B1, 3, 1)
    assert (nb.first_theme, nb.first_theme_ends_on) == ("b1-present-perfect", 7)
    first = progress_of(nb, "b1-present-perfect")
    assert (first.state, first.started_on) == (ThemeState.ACTIVE, 1)
    assert progress_of(nb, "a2-past-simple").state is ThemeState.ASSUMED_KNOWN
    assert progress_of(nb, "b1-conditionals").state is ThemeState.IN_PLAN
    assert progress_of(nb, "b2-wish").state is ThemeState.IN_PLAN
    assert (nb.today.main_slots, nb.today.side_slots, nb.today.overflow_slots) == (3, 0, 0)  # §7 step 5


def test_the_first_session_size_comes_from_the_rules():
    nb = new_notebook(Level.B1, TMAP, rules=replace(RULES, first_session_questions=5))
    assert (nb.questions_per_day, nb.today.main_slots) == (5, 5)


def test_new_notebook_keeps_placement_marks_and_still_starts_at_his_level():
    marks = {
        "a1-be": ThemeState.CHECKED_ONCE,
        "a1-articles": ThemeState.SUSPECT,
        "a2-past-simple": ThemeState.HOLE,
        "b1-conditionals": ThemeState.CHECKED_ONCE,
    }
    nb = new_notebook(Level.B1, TMAP, marks=marks)
    be, articles = progress_of(nb, "a1-be"), progress_of(nb, "a1-articles")
    assert (be.state, be.checked_right_on) == (ThemeState.CHECKED_ONCE, 1)
    assert (articles.state, articles.suspect_on) == (ThemeState.SUSPECT, 1)
    assert progress_of(nb, "a2-past-simple").state is ThemeState.HOLE  # prerequisite of the first theme, not started
    assert progress_of(nb, "a1-plural").state is ThemeState.ASSUMED_KNOWN
    cond = progress_of(nb, "b1-conditionals")
    assert (cond.state, cond.checked_right_on) == (ThemeState.IN_PLAN, None)  # a mark at his level is ignored
    assert active(nb) == ["b1-present-perfect"]


def test_an_a0_learner_starts_on_the_first_theme_above_an_empty_level():
    nb = new_notebook(Level.A0, TMAP)  # tiny_map has no A0 themes
    assert (nb.level, nb.first_theme) == (Level.A0, "a1-be")
    assert active(nb) == ["a1-be"]
    assert not any(p.state is ThemeState.ASSUMED_KNOWN for p in nb.progress.values())


# begin_day


def test_the_first_theme_has_the_first_week_to_itself():
    nb, _ = go_silent(new_notebook(Level.B1, TMAP), 6)
    assert (nb.day, nb.first_theme_ends_on) == (7, 7)
    assert active(nb) == ["b1-present-perfect"]
    assert (nb.today.main_slots, nb.today.side_slots) == (3, 0)
    nb, _ = begin_day(nb, TMAP)
    assert nb.first_theme_ends_on is None
    assert active(nb) == ["b1-present-perfect", "b1-conditionals"]
    assert (nb.today.main_slots, nb.today.side_slots) == (2, 1)


def test_the_first_theme_week_ends_early_once_the_theme_passes():
    nb = replace(new_notebook(Level.B1, TMAP), day=4, first_theme_ends_on=4)  # the pass on day 4 set it
    nb = with_progress(
        nb,
        ThemeProgress(
            "b1-present-perfect", ThemeState.PASSED_REPEATING, counter=15, passed_on=4, review_due=7, last_review_on=4
        ),
    )
    nb, _ = begin_day(nb, TMAP)
    assert (nb.day, nb.first_theme_ends_on, nb.today.side_slots) == (5, None, 1)  # §9 "or until it passes"


def test_begin_day_passes_its_rules_on():
    side = MappingProxyType({1: 0, 3: 2, 5: 2, 10: 3})
    rules = replace(RULES, first_offer_day=4, side_slots=side)
    nb, effects = begin_day(learner(day=3, counters=LevelCounters(down=11)), TMAP, rules)
    assert (nb.day, effects) == (4, [MoveDownOffer(Level.A2)])
    assert (nb.today.main_slots, nb.today.side_slots) == (1, 2)
    wide = replace(RULES, active_themes=MappingProxyType({1: 1, 3: 3, 5: 2, 10: 3}))
    assert active(begin_day(learner(day=3), TMAP, wide)[0]) == ["b1-present-perfect", "b1-conditionals", "b1-passive"]


def test_a_learner_silent_for_forty_days():
    nb, effects = go_silent(silent_learner(), 40)
    assert (nb.day, nb.missed_days, nb.absent_days) == (60, 40, 40)
    assert effects == [  # freezes first, one break, nothing else
        StreakChanged(current=10, freeze_used=True, broken=False),
        StreakChanged(current=10, freeze_used=True, broken=False),
        StreakChanged(current=0, freeze_used=False, broken=True),
    ]
    assert nb.streak == Streak(current=0, longest=10, freezes=0)
    assert (nb.counters.down, nb.counters.up) == (0, 0)


@pytest.mark.parametrize("paused", [False, True])
def test_level_counters_clear_after_thirty_days_away_paused_or_not(paused):  # spec §13
    nb, _ = go_silent(replace(silent_learner(), paused=paused), 29)
    assert (nb.absent_days, nb.counters.down, nb.counters.up) == (29, 5, 7)
    nb, _ = begin_day(nb, TMAP)
    assert (nb.absent_days, nb.missed_days, nb.counters.down, nb.counters.up) == (30, 0 if paused else 30, 0, 0)


@pytest.mark.parametrize(
    "counters, offer, offered, check",
    [
        (LevelCounters(down=11), MoveDownOffer(Level.A2), True, None),
        (LevelCounters(up=22), LevelUpCheckOffer(Level.B2), False, LevelUpCheck()),
    ],
    ids=["down", "up"],
)
def test_a_counter_over_its_line_before_day_eight_fires_on_day_eight(counters, offer, offered, check):
    nb, effects = begin_day(learner(day=6, counters=counters), TMAP)
    assert (nb.day, effects) == (7, [])  # §13: no offer before day 8
    nb, effects = begin_day(nb, TMAP)
    assert (nb.day, effects) == (8, [offer])
    assert (nb.move_down_offered, nb.level_up_check) == (offered, check)
    _, effects = begin_day(nb, TMAP)
    assert effects == []  # an open offer is not made again


def test_no_move_down_offer_into_a_level_he_has_finished():
    counters = LevelCounters(down=11)  # 3 a day: line 11
    assert begin_day(learner(counters=counters), TMAP)[1] == [MoveDownOffer(Level.A2)]
    a2_passed = [repeating(theme.id, 30) for theme in TMAP.at(Level.A2)]
    nb, effects = begin_day(learner(*a2_passed, counters=counters), TMAP)
    assert effects == []
    assert (nb.move_down_offered, nb.level_up_check, nb.counters.down) == (False, None, 11)


def test_tag_hits_older_than_thirty_days_are_dropped_each_morning():
    old = TagHit("ps-for-pp", "tense", "b1-present-perfect", "b1-passive", 1)
    recent = TagHit("past-form", "tense", "a2-past-simple", "b1-present-perfect", 2)
    nb, _ = begin_day(learner(day=30, tag_hits=(old, recent)), TMAP)
    assert (nb.day, nb.tag_hits) == (31, (recent,))
    nb, _ = begin_day(nb, TMAP)
    assert (nb.day, nb.tag_hits) == (32, ())


def test_yesterdays_open_question_is_kept_for_a_late_answer():  # spec §11: later answers still count
    nb, req = next_request(learner(), TMAP)
    assert req == ExerciseRequest("b1-present-perfect", Purpose.MAIN)
    nb, _ = begin_day(nb, TMAP)
    assert (nb.day, nb.today.open, nb.today.late) == (21, None, req)
    nb, _ = begin_day(nb, TMAP)
    assert (nb.day, nb.today.late) == (22, None)  # for one day only


@pytest.mark.parametrize(
    "request_, run",
    [
        (ExerciseRequest("b1-present-perfect", Purpose.EXTRA, planned=False), {}),
        (ExerciseRequest("b1-present-perfect", Purpose.ONE_MORE, planned=False), {}),
        (ExerciseRequest("b1-passive", Purpose.REVIEW, planned=False), {}),
        (
            ExerciseRequest("b1-conditionals", Purpose.TEST_OUT, planned=False),
            {"test_out": TestOut("b1-conditionals", right=2)},
        ),
        (
            ExerciseRequest("b2-wish", Purpose.LEVEL_UP_CHECK, planned=False),
            {"level_up_check": LevelUpCheck(asked=2, right=1)},
        ),
    ],
    ids=["extra", "one-more", "one-more-review", "test-out", "level-up-check"],
)
def test_an_unplanned_open_request_expires_and_its_run_ends_unused(request_, run):
    tried = ThemeProgress("b1-conditionals", ThemeState.IN_PLAN, test_out_used="test_out" in run)
    nb = learner(tried, **run)
    nb, _ = begin_day(replace(nb, today=replace(nb.today, open=request_)), TMAP)
    check = LevelUpCheck() if "level_up_check" in run else None  # a check cut short is offered again
    assert (nb.today.open, nb.today.late, nb.test_out, nb.level_up_check) == (None, None, None, check)
    assert progress_of(nb, "b1-conditionals").test_out_used is False  # the attempt is not used up


def test_a_returning_learner_clears_overdue_reviews_one_main_slot_a_day():
    nb, _ = go_silent(silent_learner(), 40)
    assert nb.catching_up and nb.questions_per_day == 3
    assert (nb.today.main_slots, nb.today.overflow_slots) == (2, 1)  # 3 overdue would give 2 without §17
    nb, reqs = serve(nb, 2)
    assert reqs[0] == ExerciseRequest("b1-conditionals", Purpose.REVIEW)
    assert reqs[1].purpose is Purpose.MAIN  # reviews never fill the whole day
    nb, _ = begin_day(nb, TMAP)
    assert nb.catching_up and nb.missed_days == 0
    for tid in ("b1-passive", "b1-used-to"):
        nb = with_progress(nb, replace(progress_of(nb, tid), review_due=nb.day + 5))
    nb, _ = begin_day(nb, TMAP)
    assert not nb.catching_up


def test_a_learner_back_from_a_long_pause_also_clears_overdue_reviews_one_main_slot_a_day():
    nb, _ = go_silent(replace(silent_learner(), paused=True), 30)
    nb = set_paused(nb, False)  # he is back
    assert (nb.day, nb.missed_days, nb.absent_days) == (50, 0, 30)  # paused days are not missed, but he was away
    assert nb.catching_up
    assert (nb.today.main_slots, nb.today.overflow_slots) == (2, 1)  # 3 overdue would give 2 without §17


def test_a_paused_learner_keeps_his_streak():
    nb, effects = go_silent(learner(paused=True, streak=Streak(5, 5, 1)), 10)
    assert (effects, nb.streak, nb.missed_days) == ([], Streak(5, 5, 1), 0)


def test_a_new_setting_applies_from_the_next_day():
    nb = learner(
        ThemeProgress("b1-conditionals", ThemeState.ACTIVE, counter=6, started_on=8),
        ThemeProgress("b1-passive", ThemeState.ACTIVE, counter=4, answer_days=frozenset({12, 13}), started_on=12),
        questions_per_day=10,
        pending_questions_per_day=1,
    )
    nb, _ = begin_day(nb, TMAP)
    assert (nb.day, nb.questions_per_day, nb.pending_questions_per_day, nb.setting_since) == (21, 1, None, 21)
    assert active(nb) == ["b1-present-perfect"]
    cond, passive = progress_of(nb, "b1-conditionals"), progress_of(nb, "b1-passive")
    assert (cond.state, cond.counter) == (ThemeState.PAUSED, 6)
    assert (passive.state, passive.counter, passive.answer_days) == (ThemeState.PAUSED, 4, frozenset({12, 13}))
    assert (nb.today.main_slots, nb.today.side_slots) == (1, 0)


def test_the_one_a_day_week_starts_when_a_fast_start_ends():
    nb = learner(
        ThemeProgress("b1-conditionals", ThemeState.ACTIVE, counter=3, started_on=6),
        day=9,
        questions_per_day=1,
        fast_start_until=9,
    )
    nb, _ = begin_day(nb, TMAP)
    assert (nb.day, nb.fast_start_until, nb.setting_since) == (10, None, 10)
    assert progress_of(nb, "b1-conditionals").state is ThemeState.PAUSED
    assert (nb.today.main_slots, nb.today.side_slots) == (1, 0)
    nb, _ = go_silent(nb, 2)
    assert (nb.day, nb.today.main_slots, nb.today.side_slots) == (12, 0, 1)  # day 3 of the week from day 10


# next_request


def test_day_one_opens_on_the_first_theme_under_its_rule_card():
    nb, req = next_request(new_notebook(Level.B1, TMAP), TMAP)
    # a2-past-simple is unchecked, but the very first theme gets no entry check (§11)
    assert req == ExerciseRequest("b1-present-perfect", Purpose.MAIN, show_rule_card=True)
    assert (nb.today.open, nb.today.served_main) == (req, 1)
    assert next_request(nb, TMAP) == (nb, req)


def test_the_planned_set_ends_with_none():
    nb, reqs = serve(new_notebook(Level.B1, TMAP), 4)
    assert [(r.theme_id, r.purpose) for r in reqs] == [("b1-present-perfect", Purpose.MAIN)] * 3
    assert next_request(nb, TMAP) == (nb, None)


def test_overflow_reviews_take_the_first_main_slots_most_overdue_first():
    nb = learner(repeating("b1-used-to", 18), repeating("b1-conditionals", 15), repeating("b1-passive", 17))
    assert nb.today.overflow_slots == 2
    _, reqs = serve(nb, 2)
    assert reqs == [ExerciseRequest("b1-conditionals", Purpose.REVIEW), ExerciseRequest("b1-passive", Purpose.REVIEW)]


def test_an_empty_side_slot_becomes_a_main_slot():
    nb = replace(new_notebook(Level.A0, TMAP), day=20, first_theme_ends_on=None)  # nothing to spot-check
    nb = replace(nb, today=day_slots(nb))
    assert (nb.today.main_slots, nb.today.side_slots) == (2, 1)
    nb, reqs = serve(nb, 3)
    assert [(r.theme_id, r.purpose, r.side_kind) for r in reqs] == [("a1-be", Purpose.MAIN, None)] * 3
    assert (nb.today.served_side, nb.today.skipped) == (1, 0)
    assert next_request(nb, TMAP)[1] is None


def test_a_new_theme_first_spot_checks_its_unchecked_prerequisite():
    second = ThemeProgress("b1-passive", ThemeState.ACTIVE, started_on=20)  # needs a2-past-simple
    _, reqs = serve(learner(second), 2)  # on day 20 the rotation opens on b1-present-perfect
    assert reqs[0].theme_id == "b1-present-perfect"
    assert reqs[1] == side_request(SideKind.PREREQ_CHECK, "a2-past-simple")
    checked = with_progress(
        learner(second), ThemeProgress("a2-past-simple", ThemeState.CHECKED_ONCE, checked_right_on=15)
    )
    _, reqs = serve(checked, 2)
    assert (reqs[1].theme_id, reqs[1].purpose, reqs[1].show_rule_card) == ("b1-passive", Purpose.MAIN, True)


def test_a_main_slot_serves_a_pending_entry_check_first():
    waiting = ThemeProgress("b1-conditionals", ThemeState.IN_PLAN, entry_check=True)
    nb, _ = begin_day(learner(waiting), TMAP)
    assert active(nb) == ["b1-present-perfect"]  # fill_active waits behind the check
    nb, req = next_request(nb, TMAP)
    assert req == ExerciseRequest("b1-conditionals", Purpose.SPOT_CHECK)  # planned, no side kind
    assert (nb.today.served_main, nb.today.served_side) == (1, 0)
    passed = ThemeProgress("b1-conditionals", ThemeState.CHECKED_ONCE, checked_right_on=21)
    _, req = next_request(with_progress(answer_open(nb), passed), TMAP)
    assert (req.theme_id, req.purpose) == ("b1-present-perfect", Purpose.MAIN)


def test_a_confirming_check_avoids_the_kind_of_its_first_check():
    lower = [
        ThemeProgress(t.id, ThemeState.CHECKED) for t in TMAP.themes.values() if t.level < Level.B1 and t.id != "a1-be"
    ]
    once = ThemeProgress("a1-be", ThemeState.CHECKED_ONCE, checked_right_on=10, checked_kind="fill_gap")
    _, reqs = serve(learner(*lower, once, day=40), 3)
    assert reqs[2] == ExerciseRequest(
        "a1-be", Purpose.SPOT_CHECK, avoid_kind="fill_gap", side_kind=SideKind.CONFIRM_CHECK
    )


def test_with_no_active_theme_main_slots_follow_the_map_finished_order():
    done = [
        ThemeProgress(t.id, ThemeState.PASSED_RETIRED, counter=15, passed_on=5)
        for t in TMAP.themes.values()
        if t.level >= Level.B1
    ]
    _, req = next_request(learner(*done, repeating("b1-passive", 30), repeating("b1-used-to", 25)), TMAP)
    assert req == ExerciseRequest("b1-used-to", Purpose.REVIEW)  # a review brought forward
    retired = learner(*done)
    _, reqs = serve(retired, 2)
    assert [r.theme_id for r in reqs] == ["b2-third-conditional", "b2-wish"]  # top down
    hit = TagHit("ps-for-pp", "tense", "b1-present-perfect", "b2-wish", 19)
    _, req = next_request(replace(retired, tag_hits=(hit,)), TMAP)
    assert req == ExerciseRequest("b1-present-perfect", Purpose.REVIEW)  # behind his top mistake


def test_slots_with_nothing_to_serve_shrink_the_day():
    nb = new_notebook(Level.C1, TMAP)  # nothing at C1 or above in tiny_map
    assert nb.first_theme is None and active(nb) == []
    nb, req = next_request(nb, TMAP)
    assert req.purpose is Purpose.SPOT_CHECK
    assert progress_of(nb, req.theme_id).state is ThemeState.ASSUMED_KNOWN
    assert nb.today.skipped == 2
    nb = answer_open(nb)
    assert next_request(nb, TMAP)[1] is None
    _, effects = begin_day(nb, TMAP)
    assert effects == [StreakChanged(current=1, freeze_used=False, broken=False)]


# skip_open


def test_a_day_the_stock_cannot_serve_still_counts():
    nb = new_notebook(Level.B1, TMAP)
    assert skip_open(nb, TMAP) == nb
    nb, _ = next_request(nb, TMAP)
    nb = skip_open(nb, TMAP)
    assert (nb.today.open, nb.today.skipped, nb.today.served_main) == (None, 0, 0)  # the slot is given back
    while next_request(nb, TMAP)[1] is not None:
        nb = skip_open(next_request(nb, TMAP)[0], TMAP)
    nb, _ = next_request(nb, TMAP)
    assert (nb.today.answered, nb.today.skipped) == (0, 3)  # with no theme left to serve the day's target shrinks
    _, effects = begin_day(nb, TMAP)
    assert effects == [StreakChanged(current=1, freeze_used=False, broken=False)]


@pytest.mark.parametrize("purpose, extras_left", [(Purpose.EXTRA, 0), (Purpose.ONE_MORE, 2)])
def test_skip_open_closes_an_unplanned_request_outside_the_planned_set(purpose, extras_left):
    nb = learner()
    unplanned = ExerciseRequest("b1-present-perfect", purpose, planned=False)
    nb = replace(nb, today=replace(nb.today, open=unplanned, extras_theme="b1-present-perfect", extras_left=2))
    after = skip_open(nb, TMAP)
    # nothing skipped; a theme with no extra of another kind may have a main question, one with no one more has none
    unservable = frozenset() if purpose is Purpose.EXTRA else frozenset({"b1-present-perfect"})
    assert after.today == replace(nb.today, open=None, extras_left=extras_left, unservable=unservable)


@pytest.mark.parametrize(
    "request_, run",
    [
        (
            ExerciseRequest("b1-conditionals", Purpose.TEST_OUT, planned=False),
            {"test_out": TestOut("b1-conditionals", right=2)},
        ),
        (
            ExerciseRequest("b2-wish", Purpose.LEVEL_UP_CHECK, planned=False),
            {"level_up_check": LevelUpCheck(asked=2, right=1)},
        ),
    ],
    ids=["test-out", "level-up-check"],
)
def test_skip_open_ends_a_run_it_cannot_serve_without_using_it_up(request_, run):
    tried = ThemeProgress("b1-conditionals", ThemeState.IN_PLAN, test_out_used="test_out" in run)
    nb = learner(tried, **run)
    after = skip_open(replace(nb, today=replace(nb.today, open=request_)), TMAP)
    check = LevelUpCheck() if "level_up_check" in run else None  # a check cut short is offered again
    # practice on a theme goes on without a test-out of it, which takes no exercise he has seen
    key = f"test-out:{request_.theme_id}" if "test_out" in run else request_.theme_id
    today = replace(nb.today, unservable=frozenset({key}))
    assert (after.today, after.test_out, after.level_up_check) == (today, None, check)
    assert progress_of(after, "b1-conditionals").test_out_used is False
