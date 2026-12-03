"""The simulation runner: a modelled learner taken through the engine's session day by day, with a trace of what the
design's targets are measured on."""

from dataclasses import dataclass, field

from coach.engine.checks import second_check_ready
from coach.engine.effects import (
    Effect,
    ExtrasDue,
    LevelUpCheckOffer,
    MoveDownOffer,
    TestOutOffer,
    ThemePassed,
    ThemeStuck,
)
from coach.engine.levels import Level
from coach.engine.notebook import ExerciseRequest, Notebook, Purpose, ThemeState, progress_of
from coach.engine.rules import RULES, Rules
from coach.engine.session import (
    after_pass,
    answer_level_up_offer,
    answer_move_down,
    begin_day,
    extras_now,
    new_notebook,
    next_request,
    record_answer,
    set_questions,
    start_test_out,
)
from coach.engine.slots import overdue_reviews
from coach.engine.themes import ThemeMap
from coach.sim.learner import LearnerModel, SimLearner

_MAX_ANSWERS_PER_DAY = 100  # more means the engine keeps a request open: raise RuntimeError


@dataclass(frozen=True)
class Run:
    days: int
    questions_per_day: int
    placed: Level
    model: LearnerModel
    seed: int


@dataclass
class Trace:
    first_pass_day: int | None
    passed_by_day: list[int]  # entry d - 1: themes passed so far at the end of day d
    move_down_offer_day: int | None
    level_up_offer_day: int | None
    overdue_by_day: list[int]  # entry d - 1: overdue reviews once day d is open, before its first request
    second_check_delays: list[int]  # per second check served: side slots given to something else while it was ready
    prereqs_checked_before_start: tuple[int, int]  # (checked, total) prerequisites taken as known of starting themes
    stuck_help_day: dict[str, int]  # theme -> the first day it was reported stuck


@dataclass
class _Sim:
    """What a run's helpers share: the learner, the map and rules, the trace being written and the counts behind it."""

    learner: SimLearner
    tmap: ThemeMap
    rules: Rules
    first: str | None  # the first theme, exempt from prerequisite checks
    assumed: frozenset[str]  # the themes taken as known at sign-up
    trace: Trace
    passed: int = 0
    answers_today: int = 0
    waits: dict[str, int] = field(default_factory=dict)  # ready second check -> side slots it has waited


def simulate(run: Run, tmap: ThemeMap, rules: Rules = RULES) -> Trace:
    """The trace of ``run``: the learner signs up at his placed level, picks his questions a day after the first
    session, answers every request the session serves him and takes every offer that keeps him learning."""
    learner = SimLearner(run.model, tmap, run.placed, run.seed)
    nb = new_notebook(run.placed, tmap, rules=rules)
    nb = set_questions(nb, run.questions_per_day, rules=rules)  # day 1 is the 3-question first session
    assumed = frozenset(t for t, p in nb.progress.items() if p.state is ThemeState.ASSUMED_KNOWN)
    trace = Trace(None, [], None, None, [], [], (0, 0), {})
    sim = _Sim(learner, tmap, rules, nb.first_theme, assumed, trace)
    for day in range(1, run.days + 1):
        sim.answers_today = 0
        if day > 1:
            nb, effects = begin_day(nb, tmap, rules)
            nb = _react(sim, nb, effects)
        trace.overdue_by_day.append(len(overdue_reviews(nb)))
        while True:
            before = nb
            nb, req = next_request(nb, tmap, rules)
            if req is None:
                break
            _observe(sim, before, nb, req)
            nb = _answer(sim, nb, req)
        trace.passed_by_day.append(sim.passed)
    return trace


def _observe(sim: _Sim, before: Notebook, nb: Notebook, req: ExerciseRequest) -> None:
    """Notes what serving ``req`` turned ``before`` into ``nb``: a side slot ends the wait of the second check it
    serves and lengthens that of every other ready one unless it serves a second check; the first main request of a
    theme other than the first counts its prerequisites taken as known at sign-up, and those checked since."""
    if nb.today.served_side > before.today.served_side:
        ready = {t for t, p in before.progress.items() if second_check_ready(p, before.day)}
        waits = {t: sim.waits.get(t, 0) for t in ready}  # drops themes no longer waiting
        if req.purpose is Purpose.SECOND_CHECK and req.theme_id in waits:
            sim.trace.second_check_delays.append(waits.pop(req.theme_id))
        if req.purpose is not Purpose.SECOND_CHECK:
            for t in waits:
                waits[t] += 1
        sim.waits = waits
    if req.purpose is Purpose.MAIN and req.show_rule_card and req.theme_id != sim.first:
        prerequisites = [pid for pid in sim.tmap.get(req.theme_id).prerequisites if pid in sim.assumed]
        checked = sum(progress_of(nb, pid).state is not ThemeState.ASSUMED_KNOWN for pid in prerequisites)
        done, total = sim.trace.prereqs_checked_before_start
        sim.trace.prereqs_checked_before_start = (done + checked, total + len(prerequisites))


def _answer(sim: _Sim, nb: Notebook, req: ExerciseRequest) -> Notebook:
    """``nb`` after the learner answered ``req`` and the reactions to what the answer brought."""
    sim.answers_today += 1
    if sim.answers_today > _MAX_ANSWERS_PER_DAY:
        raise RuntimeError(f"over {_MAX_ANSWERS_PER_DAY} answers on day {nb.day}: the engine keeps a request open")
    answer = sim.learner.answer(req, nb.day)
    nb, effects = record_answer(nb, sim.tmap, answer, sim.rules)
    return _react(sim, nb, effects)


def _answer_open(sim: _Sim, nb: Notebook) -> Notebook:
    """``nb`` after the learner answered the open request, and each one opened after it, until none is open."""
    while nb.today.open is not None:
        nb = _answer(sim, nb, nb.today.open)
    return nb


def _react(sim: _Sim, nb: Notebook, effects: list[Effect]) -> Notebook:
    """``nb`` after the learner reacted to ``effects`` in order: he takes extras and test-outs at once, says "Stay" to
    a move down, takes a level-up check, and repeats every passed theme. The trace notes the passes, the first offer of
    each kind and the first day each theme was stuck."""
    trace = sim.trace
    for effect in effects:
        if isinstance(effect, ExtrasDue):
            while True:
                nb, req = extras_now(nb)
                if req is None:
                    break
                nb = _answer(sim, nb, req)
        elif isinstance(effect, TestOutOffer):
            nb, _ = start_test_out(nb, sim.tmap, effect.theme_id, sim.rules)
            nb = _answer_open(sim, nb)
        elif isinstance(effect, MoveDownOffer):
            if trace.move_down_offer_day is None:
                trace.move_down_offer_day = nb.day
            nb, moved = answer_move_down(nb, sim.tmap, False, sim.rules)
            nb = _react(sim, nb, moved)
        elif isinstance(effect, LevelUpCheckOffer):
            if trace.level_up_offer_day is None:
                trace.level_up_offer_day = nb.day
            nb, _ = answer_level_up_offer(nb, sim.tmap, True, sim.rules)
            nb = _answer_open(sim, nb)
        elif isinstance(effect, ThemePassed):
            if trace.first_pass_day is None:
                trace.first_pass_day = nb.day
            sim.passed += 1
            nb = after_pass(nb, effect.theme_id, True)
        elif isinstance(effect, ThemeStuck):
            trace.stuck_help_day.setdefault(effect.theme_id, nb.day)
    return nb
