from dataclasses import replace
from types import MappingProxyType

import pytest

import coach.sim.run as sim_run
from coach.engine.effects import DayComplete
from coach.engine.levels import Level
from coach.engine.notebook import AnswerKind, Purpose, ThemeState
from coach.engine.rules import RULES
from coach.sim.learner import LearnerModel
from coach.sim.run import Run, simulate
from tests.fixtures.maps import full_map

TMAP = full_map(0)
ONE_POINT = MappingProxyType({1: 1, 3: 1, 5: 1, 10: 1})   # a single point of evidence earns the offer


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
    assert all(
        r.theme_id in TMAP.themes or (r.purpose is Purpose.FOCUS and r.family in families)
        for r in requests
    )
    assert completed == set(range(1, 31))
    assert len(trace.passed_by_day) == len(trace.overdue_by_day) == 30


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
    assert checked_on[:3] == [8, 8, 8]        # three right answers pass the check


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
    assert trace.second_check_delays == [0, 0]   # a slot given to another second check is no wait
