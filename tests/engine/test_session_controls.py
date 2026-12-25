from dataclasses import replace

import pytest

from coach.engine.effects import LevelChanged, LevelUpCheckOffer, MoveDownOffer, ThemePassed
from coach.engine.levels import Level
from coach.engine.notebook import (
    Answer,
    AnswerKind,
    DayState,
    ExerciseRequest,
    LevelCounters,
    LevelUpCheck,
    Origin,
    Outcome,
    Purpose,
    TestOut,
    ThemeState,
    progress_of,
    with_progress,
)
from coach.engine.session import (
    after_pass,
    answer_level_up_offer,
    answer_move_down,
    begin_day,
    can_one_more,
    day_completed,
    extras_later,
    extras_now,
    next_request,
    one_more,
    record_answer,
    set_level,
    set_paused,
    set_questions,
    setting_starts_today,
    start_setting_today,
    start_test_out,
    too_easy,
    too_hard,
)
from coach.engine.slots import day_slots, effective_questions
from tests.fixtures.maps import full_map, tiny_map
from tests.fixtures.notebooks import plain_notebook

M = tiny_map()
PP = "b1-present-perfect"
CO = "b1-conditionals"
DAY = 40
R, W = Outcome.RIGHT, Outcome.WRONG


def learner(level=Level.B1, day=DAY, questions_per_day=1, tmap=M, **fields):
    nb = plain_notebook(level, tmap, questions_per_day=questions_per_day)
    return replace(nb, day=day, today=DayState(main_slots=1), **fields)


def set_theme(nb, theme_id, **fields):
    return with_progress(nb, replace(progress_of(nb, theme_id), **fields))


def active(nb, theme_id=PP, started_on=1, **fields):
    return set_theme(nb, theme_id, state=ThemeState.ACTIVE, started_on=started_on, **fields)


CONTROLS = {
    "extras_now": lambda nb: extras_now(nb),
    "one_more": lambda nb: one_more(nb, M),
    "start_test_out": lambda nb: start_test_out(nb, M, CO),
    "accept_level_up_check": lambda nb: answer_level_up_offer(nb, M, accept=True),
}


@pytest.mark.parametrize("control", list(CONTROLS))
def test_a_control_never_replaces_an_open_question(control):
    nb = active(learner(level_up_check=LevelUpCheck()), main_answers=1)
    nb = replace(nb, today=replace(nb.today, extras_theme=PP, extras_left=2))
    assert CONTROLS[control](nb)[1] is not None  # with nothing open it serves
    busy = replace(nb, today=replace(nb.today, open=ExerciseRequest(PP, Purpose.MAIN), served_main=1))
    assert CONTROLS[control](busy) == (busy, None)


def test_extras_are_served_unplanned_until_none_are_left():
    nb = active(learner())
    assert extras_later(nb) is nb  # nothing waiting: a stale "Later" tap
    nb = replace(nb, today=replace(nb.today, extras_theme=PP, extras_left=2, extras_avoid_kind="fill_gap"))
    nb = extras_later(nb)
    assert nb.today.extras_deferred
    nb, req = extras_now(nb)
    assert req == ExerciseRequest(PP, Purpose.EXTRA, planned=False, avoid_kind="fill_gap")
    assert nb.today.open == req
    nb, _ = record_answer(nb, M, Answer(PP, AnswerKind.EXTRA, R))
    nb, req = extras_now(nb)
    assert req is not None
    nb, _ = record_answer(nb, M, Answer(PP, AnswerKind.EXTRA, R))
    assert extras_now(nb)[1] is None


def after_the_set(nb, **today):
    """nb with its planned set served and answered."""
    t = nb.today
    slots = t.main_slots + t.side_slots
    return replace(nb, today=replace(t, served_main=t.main_slots, served_side=t.side_slots, answered=slots, **today))


@pytest.mark.parametrize(
    "today, expected",
    [
        ({}, True),
        ({"one_more_used": 9}, True),
        ({"one_more_used": 10}, False),  # §12: up to 10 a day
        ({"extras_left": 1}, False),  # the questions his mistake owes come first
        ({"extras_left": 2, "extras_deferred": True}, False),
        ({"open": ExerciseRequest(PP, Purpose.TEST_OUT, planned=False)}, False),  # a run's next question is open
    ],
)
def test_one_more_comes_next_only_once_the_set_is_done_with_nothing_owed_or_open(today, expected):
    nb = after_the_set(active(learner(), main_answers=1), **today)
    assert can_one_more(nb, M) is expected
    assert can_one_more(nb, M) is expected  # asking changes nothing: the notebook is not touched


def test_one_more_does_not_come_next_while_a_planned_slot_is_left_or_no_theme_is_started():
    nb = replace(active(learner(), main_answers=1), today=DayState(main_slots=2, side_slots=1))
    assert not can_one_more(nb, M)  # nothing of the set served yet
    assert not can_one_more(replace(nb, today=replace(nb.today, served_main=2, answered=2)), M)  # the side slot is left
    assert can_one_more(replace(nb, today=replace(nb.today, served_main=2, served_side=1, answered=3)), M)
    assert not can_one_more(after_the_set(active(learner(), main_answers=0)), M)  # one more never starts a theme


def test_a_day_is_completed_when_every_planned_slot_is_answered_or_skipped():
    nb = replace(active(learner(), main_answers=1), today=DayState(main_slots=2, side_slots=1))
    assert not day_completed(nb)
    assert not day_completed(replace(nb, today=replace(nb.today, answered=2)))
    assert day_completed(replace(nb, today=replace(nb.today, answered=3)))
    assert day_completed(replace(nb, today=replace(nb.today, answered=2, skipped=1)))


@pytest.mark.parametrize("used, served", [(9, True), (10, False)])  # spec §12: up to 10 a day
def test_one_more_stops_at_ten_a_day(used, served):
    nb = active(learner(), main_answers=1)
    nb = replace(nb, today=replace(nb.today, answered=1, one_more_used=used))
    assert (one_more(nb, M)[1] is not None) is served


@pytest.mark.parametrize(
    "due, theme_id, purpose, kind",
    [
        (DAY - 1, CO, Purpose.REVIEW, AnswerKind.REVIEW),  # overdue: served first
        (DAY, PP, Purpose.ONE_MORE, AnswerKind.ONE_MORE),  # due today is not overdue
    ],
)
def test_one_more_serves_an_overdue_review_before_the_active_theme(due, theme_id, purpose, kind):
    nb = set_theme(
        active(learner(), main_answers=1),
        CO,
        state=ThemeState.PASSED_REPEATING,
        review_step=1,
        review_due=due,
        last_review_on=DAY - 9,
    )
    nb, req = one_more(nb, M)
    assert (req.theme_id, req.purpose, req.planned) == (theme_id, purpose, False)
    assert nb.today.open == req
    nb, _ = record_answer(nb, M, Answer(theme_id, kind, R))
    assert (nb.today.one_more_used, nb.today.answered) == (1, 0)  # counts toward the cap, not the day


def test_one_more_takes_the_active_themes_in_turn():  # spec §12: "then his active themes"
    nb = active(active(learner(), main_answers=1), CO, started_on=2, main_answers=1)
    served = []
    for _ in range(3):
        nb, req = one_more(nb, M)
        served.append(req.theme_id)
        nb, _ = record_answer(nb, M, Answer(req.theme_id, AnswerKind.ONE_MORE, R))
    assert served == [PP, CO, PP]


def test_one_more_never_starts_a_theme():
    # a theme's first exercise comes from a planned slot, which checks its prerequisites first (spec §11)
    nb = active(learner())  # main_answers == 0
    new, req = one_more(nb, M)
    assert new is nb and req is None


def test_one_more_asks_only_on_started_themes():
    nb = active(active(learner(), main_answers=1), CO, started_on=2)  # CO is active but not started
    served = []
    for _ in range(4):
        nb, req = one_more(nb, M)
        served.append(req.theme_id)
        nb, _ = record_answer(nb, M, Answer(req.theme_id, AnswerKind.ONE_MORE, R))
    assert served == [PP] * 4
    assert progress_of(nb, CO).main_answers == 0


def test_five_right_in_a_test_out_pass_the_theme_without_the_day_minimum():
    # his first theme, in its first week (spec §9: the pass ends the week with today)
    nb = learner(day=3, first_theme=PP, first_theme_ends_on=7)
    nb = active(nb, counter=5, main_answers=5, opening_right=5, answer_days=frozenset({1, 2, 3}))
    nb, req = start_test_out(nb, M, PP)
    assert (req.theme_id, req.purpose, req.planned) == (PP, Purpose.TEST_OUT, False)
    assert nb.today.open == req and progress_of(nb, PP).test_out_used
    nb, _ = record_answer(nb, M, Answer(PP, AnswerKind.TEST_OUT, R))
    assert nb.test_out == TestOut(PP, right=1) and nb.today.open.purpose is Purpose.TEST_OUT
    for _ in range(4):
        nb, effects = record_answer(nb, M, Answer(PP, AnswerKind.TEST_OUT, R))
    assert ThemePassed(PP, CO, by_test_out=True) in effects
    assert progress_of(nb, PP).state is ThemeState.PASSED_REPEATING
    assert progress_of(nb, CO).state is ThemeState.ACTIVE
    assert (nb.test_out, nb.today.open, nb.today.answered) == (None, None, 0)
    assert nb.first_theme_ends_on == 3


def test_a_test_out_stops_at_the_first_miss_and_uses_its_one_attempt():
    nb = active(learner(), counter=5, main_answers=5, opening_right=5)
    nb, _ = start_test_out(nb, M, PP)
    nb, _ = record_answer(nb, M, Answer(PP, AnswerKind.TEST_OUT, R))
    nb, effects = record_answer(nb, M, Answer(PP, AnswerKind.TEST_OUT, W))
    p = progress_of(nb, PP)
    assert (p.state, p.counter, p.test_out_used) == (ThemeState.ACTIVE, 5, True)
    assert (nb.test_out, nb.today.open, effects) == (None, None, [])
    assert start_test_out(nb, M, PP)[1] is None


@pytest.mark.parametrize("origin", [Origin.HOLE, Origin.REOPENED])
def test_no_test_out_on_holes_or_reopened_themes(origin):
    nb = active(learner(), origin=origin)
    assert start_test_out(nb, M, PP)[1] is None


@pytest.mark.parametrize("day, quiet_until", [(2, 0), (DAY, DAY + 10)])  # first week; quiet period
def test_too_hard_brings_the_move_down_offer_on_any_day(day, quiet_until):
    nb, effects = too_hard(learner(day=day, counters=LevelCounters(down_quiet_until=quiet_until)), M)
    assert effects == [MoveDownOffer(Level.A2)] and nb.move_down_offered


def test_stay_then_too_hard_again_offers_the_move_again():
    nb, _ = too_hard(learner(counters=LevelCounters(down=9, up=4)), M)
    nb, effects = answer_move_down(nb, M, accept=False)
    assert effects == [] and not nb.move_down_offered
    assert (nb.level, nb.counters.down, nb.counters.down_quiet_until, nb.counters.up) == (Level.B1, 0, DAY + 14, 4)
    nb, effects = too_hard(nb, M)
    assert effects == [MoveDownOffer(Level.A2)]


def test_accepting_the_move_down_cancels_what_is_open_without_using_it():
    nb = active(learner(), counter=6)
    nb = replace(
        nb, level_up_check=LevelUpCheck(asked=2, right=1), today=replace(nb.today, extras_theme=PP, extras_left=2)
    )
    nb, _ = start_test_out(nb, M, CO)  # "I know this" on a theme in his plan
    nb, _ = record_answer(nb, M, Answer(CO, AnswerKind.TEST_OUT, R))
    nb, _ = too_hard(nb, M)
    nb, effects = answer_move_down(nb, M, accept=True)
    assert LevelChanged(Level.B1, Level.A2) in effects and nb.level is Level.A2
    assert (nb.test_out, nb.level_up_check, nb.today.open, nb.today.extras_left) == (None, None, None, 0)
    assert progress_of(nb, CO).test_out_used is False
    p = progress_of(nb, PP)
    assert (p.state, p.counter, p.paused_by_move_down) == (ThemeState.PAUSED, 6, True)
    assert not nb.move_down_offered


def test_the_move_down_stops_at_a0():
    nb, effects = too_hard(learner(level=Level.A1), M)
    assert effects == [MoveDownOffer(Level.A0)]
    nb, effects = answer_move_down(nb, M, accept=True)
    assert LevelChanged(Level.A1, Level.A0) in effects and nb.level is Level.A0
    assert too_hard(nb, M) == (nb, [])


def with_a2_passed(nb):
    for theme in M.at(Level.A2):
        nb = set_theme(nb, theme.id, state=ThemeState.PASSED_REPEATING, passed_on=5, review_due=DAY + 3)
    return nb


def test_too_hard_offers_no_move_down_into_a_level_he_has_finished():
    nb = with_a2_passed(learner())
    assert too_hard(nb, M) == (nb, [])


def test_accepting_a_move_down_into_a_finished_level_only_closes_the_offer():
    nb = with_a2_passed(learner(move_down_offered=True))  # offered before the last A2 theme was done
    after, effects = answer_move_down(nb, M, accept=True)
    assert (after, effects) == (replace(nb, move_down_offered=False), [])


@pytest.mark.parametrize(
    "level, too_easy_on, offered",
    [
        (Level.B1, None, True),
        (Level.B1, DAY - 13, False),
        (Level.B1, DAY - 14, True),  # spec §12: at most once in 14 days
        (Level.C1, None, False),  # hidden at C1 and C2
    ],
)
def test_too_easy_brings_the_level_up_check_at_most_once_in_14_days(level, too_easy_on, offered):
    nb = learner(level=level, counters=LevelCounters(too_easy_on=too_easy_on))
    new, effects = too_easy(nb, M)
    if offered:
        assert effects == [LevelUpCheckOffer(Level.B2)]
        assert (new.counters.too_easy_on, new.level_up_check) == (DAY, LevelUpCheck())
    else:
        assert (new, effects) == (nb, [])


def test_too_easy_never_restarts_a_level_up_check_in_progress():
    nb = learner(level_up_check=LevelUpCheck(asked=2, right=1))
    assert too_easy(nb, M) == (nb, [])


def test_declining_the_level_up_check_quiets_the_up_counter_for_14_days():
    nb = learner(counters=LevelCounters(down=3, up=22), level_up_check=LevelUpCheck())
    nb, req = answer_level_up_offer(nb, M, accept=False)
    assert req is None and nb.level_up_check is None
    assert (nb.counters.up, nb.counters.up_quiet_until, nb.counters.down) == (0, DAY + 14, 3)


def test_three_right_in_the_level_up_check_move_him_up():
    fm = full_map()
    nb = learner(tmap=fm, level_up_check=LevelUpCheck())
    nb, req = answer_level_up_offer(nb, fm, accept=True)
    assert nb.today.open == req
    asked = []
    for outcome in (R, W, R, R):
        assert (req.purpose, req.planned) == (Purpose.LEVEL_UP_CHECK, False)
        asked.append(req.theme_id)
        nb, effects = record_answer(nb, fm, Answer(req.theme_id, AnswerKind.LEVEL_UP_CHECK, outcome))
        req = nb.today.open
    assert asked == ["b2-01", "b2-02", "b2-03", "b2-04"]
    assert LevelChanged(Level.B1, Level.B2) in effects
    assert (nb.level, nb.level_up_check, nb.today.open, nb.today.answered) == (Level.B2, None, None, 0)


def test_a_level_up_check_into_a_finished_level_moves_him_one_level_only():
    # A2 checked right while he was below it: the check asks on A2, and A2 is already done when he gets there
    nb = learner(level=Level.A1, level_up_check=LevelUpCheck())
    for theme in M.at(Level.A2):
        nb = set_theme(nb, theme.id, state=ThemeState.CHECKED, checked_right_on=DAY - 50)
    nb, _ = answer_level_up_offer(nb, M, accept=True)
    for _ in range(3):
        nb, effects = record_answer(nb, M, Answer(nb.today.open.theme_id, AnswerKind.LEVEL_UP_CHECK, R))
    assert [e for e in effects if isinstance(e, LevelChanged)] == [LevelChanged(Level.A1, Level.A2)]
    assert nb.level is Level.A2


def test_a_failed_level_up_check_quiets_the_up_counter():
    fm = full_map()
    nb = learner(tmap=fm, counters=LevelCounters(up=22), level_up_check=LevelUpCheck())
    nb, _ = answer_level_up_offer(nb, fm, accept=True)
    for _ in range(3):  # 3 wrong: 3 of 5 is out of reach
        nb, effects = record_answer(nb, fm, Answer(nb.today.open.theme_id, AnswerKind.LEVEL_UP_CHECK, W))
    assert (nb.level, nb.level_up_check, nb.today.open, effects) == (Level.B1, None, None, [])
    assert (nb.counters.up, nb.counters.up_quiet_until) == (0, DAY + 14)


@pytest.mark.parametrize(
    "repeat, state, due",
    [
        (True, ThemeState.PASSED_REPEATING, DAY + 3),
        (False, ThemeState.PASSED_DROPPED, None),
    ],
)
def test_after_pass_keeps_or_drops_the_reviews(repeat, state, due):
    nb = set_theme(
        learner(), CO, state=ThemeState.PASSED_REPEATING, passed_on=DAY, review_due=DAY + 3, last_review_on=DAY
    )
    p = progress_of(after_pass(nb, CO, repeat), CO)
    assert (p.state, p.review_due, p.repeat_chosen) == (state, due, True)


def test_after_pass_changes_nothing_once_the_theme_has_moved_on():
    reopened = active(learner(), CO, origin=Origin.REOPENED, counter=8)  # reopened since its pass
    assert after_pass(reopened, CO, repeat=False) is reopened
    dropped = set_theme(learner(), CO, state=ThemeState.PASSED_DROPPED, passed_on=DAY, repeat_chosen=True)
    assert after_pass(dropped, CO, repeat=True) is dropped


def test_an_old_move_down_button_does_nothing_without_an_offer():
    nb = learner(level=Level.A1)
    assert answer_move_down(nb, M, accept=True) == (nb, [])  # no offer: no move, no quiet days
    assert answer_move_down(nb, M, accept=False) == (nb, [])
    down, _ = answer_move_down(too_hard(nb, M)[0], M, accept=True)
    assert down.level is Level.A0
    assert answer_move_down(down, M, accept=True) == (down, [])  # a double tap, at A0


def test_an_old_level_up_button_does_nothing_without_an_offer_or_once_the_check_runs():
    fm = full_map()
    nb = learner(tmap=fm)
    assert answer_level_up_offer(nb, fm, accept=True) == (nb, None)  # nothing was offered
    assert answer_level_up_offer(nb, fm, accept=False) == (nb, None)
    nb, req = answer_level_up_offer(replace(nb, level_up_check=LevelUpCheck()), fm, accept=True)
    assert req.purpose is Purpose.LEVEL_UP_CHECK
    assert answer_level_up_offer(nb, fm, accept=False) == (nb, None)  # an old "Not now": the check goes on
    nb, _ = record_answer(nb, fm, Answer(req.theme_id, AnswerKind.LEVEL_UP_CHECK, R))
    assert nb.level_up_check == LevelUpCheck(asked=1, right=1)


def test_a_level_up_check_cut_short_by_the_day_change_can_be_taken_again():
    fm = full_map()
    nb, _ = too_easy(learner(tmap=fm), fm)
    nb, _ = answer_level_up_offer(nb, fm, accept=True)
    for _ in range(2):
        nb, _ = record_answer(nb, fm, Answer(nb.today.open.theme_id, AnswerKind.LEVEL_UP_CHECK, R))
    nb, _ = begin_day(nb, fm)  # he left it with a question open
    assert (nb.level_up_check, nb.today.open, nb.counters.too_easy_on) == (LevelUpCheck(), None, DAY)
    nb, req = answer_level_up_offer(nb, fm, accept=True)  # his "Take the check" button starts it again
    assert (req.purpose, nb.today.open) == (Purpose.LEVEL_UP_CHECK, req)


def test_a_level_up_check_that_runs_out_of_questions_ends_as_declined():
    # its only unseen theme gets a main answer (yesterday's question) while the check's question is open
    nb = learner(counters=LevelCounters(up=22), level_up_check=LevelUpCheck())
    nb = set_theme(nb, "b2-third-conditional", state=ThemeState.PASSED_REPEATING, passed_on=5, review_due=DAY + 3)
    nb = active(nb, "b2-wish", main_answers=0)
    nb = replace(nb, today=replace(nb.today, late=ExerciseRequest("b2-wish", Purpose.MAIN)))
    nb, req = answer_level_up_offer(nb, M, accept=True)
    assert (req.theme_id, req.purpose) == ("b2-wish", Purpose.LEVEL_UP_CHECK)
    nb, _ = record_answer(nb, M, Answer("b2-wish", AnswerKind.MAIN, R, late=True))
    nb, effects = record_answer(nb, M, Answer("b2-wish", AnswerKind.LEVEL_UP_CHECK, R))
    assert (nb.level_up_check, nb.today.open, effects) == (None, None, [])
    assert (nb.counters.up, nb.counters.up_quiet_until) == (0, DAY + 14)


def test_a_level_up_check_with_nothing_to_ask_counts_as_declined():
    # tiny_map has no C1 themes, so a B2 learner's check has nothing to ask
    nb = learner(level=Level.B2, counters=LevelCounters(up=22), level_up_check=LevelUpCheck())
    nb, req = answer_level_up_offer(nb, M, accept=True)
    assert (req, nb.level_up_check, nb.today.open) == (None, None, None)
    assert (nb.counters.up, nb.counters.up_quiet_until) == (0, DAY + 14)


def test_setting_his_level_by_hand_moves_up_several_levels_at_once():
    nb, effects = set_level(learner(level=Level.A1), M, Level.B2)  # spec §17: his profile
    assert effects == [LevelChanged(Level.A1, Level.B2)]
    assert nb.level is Level.B2
    skipped = [progress_of(nb, t.id).state for t in (*M.at(Level.A2), *M.at(Level.B1))]
    assert set(skipped) == {ThemeState.ASSUMED_KNOWN}  # none left in the plan below his level
    assert any(progress_of(nb, t.id).state is ThemeState.ACTIVE for t in M.at(Level.B2))


def test_setting_his_level_by_hand_moves_down_several_levels_at_once():
    nb = active(learner(level=Level.B2, move_down_offered=True), "b2-wish")
    nb, effects = set_level(nb, M, Level.A2)
    assert effects == [LevelChanged(Level.B2, Level.A2)]
    assert (nb.level, nb.move_down_offered) == (Level.A2, False)
    wish = progress_of(nb, "b2-wish")
    assert (wish.state, wish.paused_by_move_down) == (ThemeState.PAUSED, True)
    reopened = [progress_of(nb, t.id) for t in (*M.at(Level.A2), *M.at(Level.B1))]
    assert all(p.state is ThemeState.IN_PLAN and p.entry_check for p in reopened)  # each checked first


def test_setting_his_level_by_hand_goes_up_to_c1():
    nb = learner()
    assert set_level(nb, M, Level.B1) == (nb, [])
    with pytest.raises(ValueError):
        set_level(nb, M, Level.C2)


def test_set_paused():
    assert set_paused(learner(), True).paused
    assert not set_paused(set_paused(learner(), True), False).paused


def evening_at_ten():
    """Day 4 at ten a day, three themes active."""
    nb = learner(day=4, questions_per_day=10)
    nb = active(nb, PP, started_on=1, counter=7)
    nb = active(nb, CO, started_on=2, counter=4)
    return active(nb, "b1-passive", started_on=3, counter=2)


def three_themes_at_ten():
    """The morning of day 5 after ``evening_at_ten``: the day's set planned and nothing of it served."""
    return begin_day(evening_at_ten(), M)[0]


def test_a_lower_number_chosen_before_todays_set_began_is_todays_already():
    """Founder, 2026-12-24: a number changed before the day's questions were sent is that day's number."""
    morning = three_themes_at_ten()
    assert (morning.day, morning.today.main_slots + morning.today.side_slots) == (5, 10)
    assert setting_starts_today(morning)
    nb = start_setting_today(set_questions(morning, 1), M)
    assert (nb.day, nb.questions_per_day, nb.pending_questions_per_day, nb.setting_since) == (5, 1, None, 5)
    assert nb.today == day_slots(nb) and nb.today.main_slots + nb.today.side_slots == 1
    assert {t: progress_of(nb, t).state for t in (PP, CO, "b1-passive")} == {
        PP: ThemeState.ACTIVE,
        CO: ThemeState.PAUSED,
        "b1-passive": ThemeState.PAUSED,
    }  # as the next morning would have left them
    assert nb == begin_day(set_questions(evening_at_ten(), 1), M)[0]  # the day a morning with it pending opens


def test_a_higher_number_chosen_before_todays_set_began_fills_the_day_and_the_active_themes():
    morning = begin_day(active(learner(day=4, questions_per_day=1), PP, started_on=1, counter=7), M)[0]
    assert morning.today.main_slots + morning.today.side_slots == 1
    nb = start_setting_today(set_questions(morning, 10), M)
    assert (nb.questions_per_day, nb.pending_questions_per_day, nb.setting_since) == (10, None, 5)
    assert nb.today == day_slots(nb) and nb.today.main_slots + nb.today.side_slots == 10
    assert len([p for p in nb.progress.values() if p.state is ThemeState.ACTIVE]) == 3  # ten a day: three themes
    assert next_request(nb, M)[1] is not None
    evening = active(learner(day=4, questions_per_day=1), PP, started_on=1, counter=7)
    assert nb == begin_day(set_questions(evening, 10), M)[0]  # the day a morning with it pending opens


@pytest.mark.parametrize(
    "today",
    [
        {"open": ExerciseRequest(PP, Purpose.MAIN, planned=True), "served_main": 1},  # the day's first question is out
        {"served_main": 1, "answered": 1},
        {"served_side": 1, "answered": 1},
        {"skipped": 1, "served_main": 1},
        {"open": ExerciseRequest(CO, Purpose.TEST_OUT, planned=False)},  # a run of his own is under way
        {"extras_left": 2, "extras_theme": PP},
        {"one_more_used": 1},
        {"unservable": frozenset({PP})},
    ],
)
def test_a_number_chosen_once_today_has_begun_waits_for_the_next_day(today):
    morning = three_themes_at_ten()
    begun = set_questions(replace(morning, today=replace(morning.today, **today)), 1)
    assert not setting_starts_today(begun)
    assert start_setting_today(begun, M) is begun
    assert (begun.questions_per_day, begun.pending_questions_per_day) == (10, 1)


def test_starting_a_setting_today_needs_a_setting_and_leaves_day_1_to_the_first_session():
    morning = three_themes_at_ten()
    assert start_setting_today(morning, M) is morning  # nothing is pending
    first = set_questions(replace(morning, day=1), 5)  # day 1 has the first session's three questions
    assert not setting_starts_today(first) and start_setting_today(first, M) is first


def test_starting_a_setting_today_keeps_yesterdays_question_and_ends_a_fast_start():
    kept = ExerciseRequest(PP, Purpose.MAIN, planned=True)
    nb = set_questions(active(learner(day=1, questions_per_day=3)), 1, fast_start=True)
    nb, _ = begin_day(nb, M)
    nb, _ = begin_day(nb, M)  # day 3 of the fast start: three a day until day 7
    nb = replace(nb, today=replace(nb.today, late=kept))
    assert (effective_questions(nb), setting_starts_today(nb)) == (3, True)
    nb = start_setting_today(set_questions(nb, 10), M)
    assert (nb.questions_per_day, nb.fast_start_until, effective_questions(nb)) == (10, None, 10)
    assert nb.today == replace(day_slots(nb), late=kept)


@pytest.mark.parametrize("n", [0, 2, 11])
def test_set_questions_accepts_only_1_3_5_10(n):
    with pytest.raises(ValueError):
        set_questions(learner(), n)


def test_a_lower_setting_applies_next_day_and_pauses_the_latest_themes():
    nb = learner(day=4, questions_per_day=10)
    nb = active(nb, PP, started_on=1, counter=7)
    nb = active(nb, CO, started_on=2, counter=4)
    nb = active(nb, "b1-passive", started_on=3, counter=2)
    nb = set_questions(nb, 1)
    assert (nb.questions_per_day, nb.pending_questions_per_day) == (10, 1)
    nb, _ = begin_day(nb, M)
    assert (nb.day, nb.questions_per_day, nb.pending_questions_per_day, nb.setting_since) == (5, 1, None, 5)
    assert {t: (progress_of(nb, t).state, progress_of(nb, t).counter) for t in (PP, CO, "b1-passive")} == {
        PP: (ThemeState.ACTIVE, 7),
        CO: (ThemeState.PAUSED, 4),
        "b1-passive": (ThemeState.PAUSED, 2),
    }
    sides = [nb.today.side_slots]
    for _ in range(2):
        nb, _ = begin_day(nb, M)
        sides.append(nb.today.side_slots)
    assert sides == [0, 0, 1]  # day 7 is day 3 of the week that began on day 5 (spec §11)


def test_a_fast_start_runs_at_three_for_the_first_week_then_at_one():
    nb = active(learner(day=1, questions_per_day=3))
    nb = set_questions(nb, 1, fast_start=True)
    assert (nb.questions_per_day, nb.pending_questions_per_day, nb.fast_start_until) == (1, None, 7)
    for _ in range(6):
        nb, _ = begin_day(nb, M)
    assert (nb.day, effective_questions(nb), progress_of(nb, CO).state) == (7, 3, ThemeState.ACTIVE)
    nb, _ = begin_day(nb, M)
    assert (nb.day, effective_questions(nb), nb.setting_since) == (8, 1, 8)
    assert (nb.today.main_slots, nb.today.side_slots) == (1, 0)
    assert (progress_of(nb, PP).state, progress_of(nb, CO).state) == (ThemeState.ACTIVE, ThemeState.PAUSED)


@pytest.mark.parametrize("day, until", [(3, 7), (7, 7), (8, None), (40, None)])
def test_a_fast_start_covers_only_his_first_week(day, until):
    nb = set_questions(learner(day=day, questions_per_day=3), 1, fast_start=True)
    assert nb.fast_start_until == until
    assert (nb.questions_per_day, nb.pending_questions_per_day) == ((1, None) if until else (3, 1))


def test_a_new_setting_ends_a_fast_start_the_next_day():
    nb = set_questions(active(learner(day=1, questions_per_day=3)), 1, fast_start=True)
    nb, _ = begin_day(nb, M)
    nb, _ = begin_day(nb, M)
    nb = set_questions(nb, 10)  # day 3: he changes his mind
    assert (effective_questions(nb), nb.pending_questions_per_day) == (3, 10)
    nb, _ = begin_day(nb, M)
    assert (nb.day, nb.questions_per_day, nb.fast_start_until, effective_questions(nb)) == (4, 10, None, 10)
    assert nb.today.main_slots + nb.today.side_slots == 10


def test_a_test_out_ends_when_its_theme_passes_another_way():
    # he starts "I know this", then answers yesterday's question on the same theme, and that passes it
    nb = active(learner(), counter=14, answer_days=frozenset({2, 3, 5, 7}), main_answers=20, answers_since_start=20)
    nb = replace(nb, today=replace(nb.today, late=ExerciseRequest(PP, Purpose.MAIN)))
    nb, req = start_test_out(nb, M, PP)
    assert req.purpose is Purpose.TEST_OUT
    nb, effects = record_answer(nb, M, Answer(PP, AnswerKind.MAIN, R, late=True))
    assert ThemePassed(PP, CO) in effects
    assert (nb.test_out, nb.today.open) == (None, None)
    assert record_answer(nb, M, Answer(PP, AnswerKind.TEST_OUT, R)) == (nb, [])  # no second pass


def test_a_test_out_ends_unused_when_its_theme_is_paused_as_stuck():
    nb = active(learner(), counter=5, main_answers=19, answers_since_start=19)
    nb = replace(nb, today=replace(nb.today, late=ExerciseRequest(PP, Purpose.MAIN)))
    nb, _ = start_test_out(nb, M, PP)
    nb, _ = record_answer(nb, M, Answer(PP, AnswerKind.MAIN, W, late=True))
    p = progress_of(nb, PP)
    assert (p.state, p.test_out_used, nb.test_out, nb.today.open) == (ThemeState.PAUSED, False, None, None)
