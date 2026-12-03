from dataclasses import replace
from types import MappingProxyType

import pytest

import coach.sim.run as sim_run
from coach.engine.effects import DayComplete, LevelUpCheckOffer, MoveDownOffer, ThemePassed, ThemeStuck
from coach.engine.levels import Level
from coach.engine.notebook import (
    AnswerKind,
    ExerciseRequest,
    Purpose,
    SideKind,
    ThemeProgress,
    ThemeState,
    with_progress,
)
from coach.engine.requests import side_request
from coach.engine.rules import RULES
from coach.engine.session import new_notebook
from coach.sim.learner import LearnerModel
from coach.sim.run import Run, Trace, simulate
from tests.fixtures.maps import full_map

TMAP = full_map(0)
ONE_POINT = MappingProxyType({1: 1, 3: 1, 5: 1, 10: 1})  # a single point of evidence earns the offer


@pytest.mark.parametrize("questions", [1, 3, 5, 10])
def test_a_month_keeps_the_invariants(monkeypatch, questions):
    families = set(TMAP.families.values())
    requests, completed = [], set()
    real_next, real_record = sim_run.next_request, sim_run.record_answer

    def spy_next(*args):
        nb, req = real_next(*args)
        if req is not None:
            requests.append(req)
        return nb, req

    def spy_record(*args):
        answer = args[2]
        assert answer.theme_id in TMAP.themes
        nb, effects = real_record(*args)
        assert all(0 <= p.counter <= RULES.pass_at for p in nb.progress.values())
        completed.update(e.day for e in effects if isinstance(e, DayComplete))
        return nb, effects

    monkeypatch.setattr(sim_run, "next_request", spy_next)
    monkeypatch.setattr(sim_run, "record_answer", spy_record)
    trace = simulate(Run(30, questions, Level.B1, LearnerModel(ability=3.5), 1), TMAP)

    assert requests
    assert all(r.theme_id in TMAP.themes or (r.purpose is Purpose.FOCUS and r.family in families) for r in requests)
    assert completed == set(range(1, 31))
    assert len(trace.passed_by_day) == len(trace.overdue_by_day) == 30


def scripted_day(nb, day, *progress, served_side=0):
    """``nb`` on ``day`` with ``served_side`` side slots served and each of ``progress`` as its theme's progress."""
    for p in progress:
        nb = with_progress(nb, p)
    return replace(nb, day=day, today=replace(nb.today, served_side=served_side))


def test_the_runner_writes_down_what_the_session_tells_it(monkeypatch):
    # The session is scripted: each call returns the next scripted result, whatever it is given.
    signed_up = new_notebook(Level.B1, TMAP)  # b1-01 is the first theme; A0 to A2 are taken as known
    a2_19_checked = ThemeProgress("a2-19", ThemeState.CHECKED_ONCE, checked_right_on=1)
    a2_27_checked = ThemeProgress("a2-27", ThemeState.CHECKED_ONCE, checked_right_on=2)
    suspect = ThemeProgress("a2-05", ThemeState.SUSPECT, suspect_on=1)  # its second check is ready from day 2
    overdue = [ThemeProgress(t, ThemeState.PASSED_REPEATING, counter=15, review_due=1) for t in ("a1-01", "a1-02")]
    reviewed = replace(overdue[0], review_due=5)
    day1 = scripted_day(signed_up, 1, a2_19_checked)
    day2 = scripted_day(day1, 2, suspect, *overdue)
    day3 = scripted_day(day2, 3, reviewed, a2_27_checked)
    script = {
        "begin_day": iter(
            [
                (day2, [MoveDownOffer(Level.A2)]),
                (day3, [ThemeStuck("b1-02"), MoveDownOffer(Level.A2)]),  # neither is a first any more
            ]
        ),
        "next_request": iter(
            [
                # day 1: b1-05 starts; of its prerequisites a2-19 and a2-36, only a2-19 has been checked
                (day1, ExerciseRequest("b1-05", Purpose.MAIN, show_rule_card=True)),
                (day1, None),
                # day 2: a review takes a side slot while the second check of a2-05 is ready, which then waits one
                (replace(day2, today=replace(day2.today, served_side=1)), side_request(SideKind.REVIEW, "a1-01")),
                (replace(day2, today=replace(day2.today, served_side=2)), side_request(SideKind.SECOND_CHECK, "a2-05")),
                (day2, None),
                # day 3: b1-01 has no prerequisites; b1-28's prerequisite b1-07 was not taken as known at sign-up
                (day3, ExerciseRequest("b1-01", Purpose.MAIN, show_rule_card=True)),
                (day3, ExerciseRequest("b1-28", Purpose.MAIN, show_rule_card=True)),
                (day3, ExerciseRequest("b1-28", Purpose.MAIN)),  # not its first exercise
                (day3, None),
            ]
        ),
        "record_answer": iter(
            [
                (day1, [ThemePassed("b1-01", "b1-02")]),
                (day2, [ThemeStuck("b1-02")]),
                (day2, [LevelUpCheckOffer(Level.B2)]),
                (day3, [ThemePassed("b1-02", None)]),
                (day3, []),
                (day3, [LevelUpCheckOffer(Level.B2)]),  # not a first any more
            ]
        ),
    }
    for name, results in script.items():
        monkeypatch.setattr(sim_run, name, lambda *args, results=results: next(results))
    trace = simulate(Run(3, 3, Level.B1, LearnerModel(ability=3.5), 0), TMAP)
    assert all(next(results, None) is None for results in script.values())  # every scripted call was made
    assert trace == Trace(
        first_pass_day=1,
        passed_by_day=[1, 1, 2],
        move_down_offer_day=2,
        level_up_offer_day=2,
        overdue_by_day=[0, 2, 1],
        second_check_delays=[1],
        prereqs_checked_before_start=(2, 3),  # a2-19 and a2-27 checked, a2-36 not
        stuck_help_day={"b1-02": 2},
    )


def test_simulate_is_reproducible():
    run = Run(30, 3, Level.B1, LearnerModel(ability=3.5), 1)
    assert simulate(run, TMAP) == simulate(run, TMAP)


def test_a_move_down_offer_earned_in_the_first_week_is_answered_on_day_8():
    # Never right (idk 1.0): his first answer on day 1 earns the offer; begin_day brings it on day 8.
    rules = replace(RULES, down_threshold=ONE_POINT)
    run = Run(8, 3, Level.B1, LearnerModel(ability=-20.0, learn=0.0, idk=1.0), 0)
    assert simulate(run, TMAP, rules).move_down_offer_day == 8


def test_a_level_up_offer_earned_in_the_first_week_is_taken_on_day_8(monkeypatch):
    # Always right: his first answer on day 1 earns the offer; begin_day brings it on day 8.
    checked_on = []
    real_record = sim_run.record_answer

    def spy_record(*args):
        if args[2].kind is AnswerKind.LEVEL_UP_CHECK:
            checked_on.append(args[0].day)
        return real_record(*args)

    monkeypatch.setattr(sim_run, "record_answer", spy_record)
    rules = replace(RULES, up_threshold=ONE_POINT)
    trace = simulate(Run(8, 3, Level.B1, LearnerModel(ability=20.0), 0), TMAP, rules)
    assert trace.level_up_offer_day == 8
    assert checked_on[:3] == [8, 8, 8]  # three right answers pass the check


def test_two_second_checks_ready_on_the_same_day_are_both_served_without_delay(monkeypatch):
    # Two suspects from placement, both ready from day 2; always right, so no new suspects.
    # The first day with side slots (day 8 at the latest; 3 side slots at 10 a day) serves both.
    real_new, real_next = sim_run.new_notebook, sim_run.next_request
    served = []

    def with_suspects(*args, **kwargs):
        marks = {"a2-01": ThemeState.SUSPECT, "a2-02": ThemeState.SUSPECT}
        return real_new(*args, marks=marks, **kwargs)

    def spy_next(*args):
        nb, req = real_next(*args)
        if req is not None and req.purpose is Purpose.SECOND_CHECK:
            served.append((nb.day, req.theme_id))
        return nb, req

    monkeypatch.setattr(sim_run, "new_notebook", with_suspects)
    monkeypatch.setattr(sim_run, "next_request", spy_next)
    trace = simulate(Run(8, 10, Level.B1, LearnerModel(ability=20.0), 0), TMAP)
    assert [theme_id for _, theme_id in served] == ["a2-01", "a2-02"]
    assert served[0][0] == served[1][0]
    assert trace.second_check_delays == [0, 0]  # a slot given to another second check is no wait
