"""Several courses of one learner: a notebook for each language, of which one is in use. The days, the streak, the
silence, the pause, the number of questions a day and the serials are the learner's and go on from course to course;
the level, the themes and everything else is the course's own."""

from collections.abc import Mapping
from dataclasses import replace

from coach.engine.adopt import adopt_map
from coach.engine.levels import Level
from coach.engine.notebook import Notebook, ThemeState
from coach.engine.plan import effective_questions
from coach.engine.rules import RULES, Rules
from coach.engine.session import begin_day, new_notebook, set_questions, setting_starts_today, start_setting_today
from coach.engine.slots import day_slots
from coach.engine.themes import ThemeMap


def start_course(
    level: Level,
    tmap: ThemeMap,
    current: Notebook,
    *,
    marks: Mapping[str, ThemeState] | None = None,
    rules: Rules = RULES,
) -> Notebook:
    """A first notebook of the course of ``tmap`` at ``level``, begun on the day ``current`` stands at, with as
    many questions today as he has there."""
    nb = new_notebook(level, tmap, marks=marks, day=current.day, rules=rules)
    nb = _shared(replace(nb, questions_per_day=_todays(current, rules)), current)
    return replace(nb, today=day_slots(nb, rules))


def resume_course(nb: Notebook, tmap: ThemeMap, current: Notebook, rules: Rules = RULES) -> Notebook:
    """The notebook ``nb`` of another course taken up again on the day ``current`` stands at. The days since it was
    left pass in it as days of a pause do: its reviews fall due, and no day of them is missed. On the day it was left
    it goes on where it stood, its open question too."""
    nb = adopt_map(nb, tmap, rules)
    if _chosen(nb) != _todays(current, rules):
        nb = set_questions(nb, _todays(current, rules), rules=rules)
    nb = replace(nb, paused=True)
    while nb.day < current.day:
        nb, _ = begin_day(nb, tmap, rules)
    return _shared(start_setting_today(nb, tmap, rules), current)


def reviews_due(nb: Notebook) -> int:
    """How many themes wait for their review on the day ``nb`` stands at."""
    return sum(
        p.state is ThemeState.PASSED_REPEATING and p.review_due is not None and p.review_due <= nb.day
        for p in nb.progress.values()
    )


def untouched(nb: Notebook) -> bool:
    """Nothing in ``nb`` was ever answered: it is as its level alone made it."""
    return nb.today.answered == 0 and not any(
        p.main_answers or p.answer_days or p.last_review_on or p.checked_right_on or p.signals or p.test_out_used
        for p in nb.progress.values()
    )


def _chosen(nb: Notebook) -> int:
    """The number of questions a day he chose last, in force or not yet."""
    return nb.questions_per_day if nb.pending_questions_per_day is None else nb.pending_questions_per_day


def _todays(nb: Notebook, rules: Rules) -> int:
    """The number of questions of his today: the one chosen last, unless today's set had begun when he chose it. Then
    it waits for the next day in the other course too, or a change of course would cut the day short."""
    return _chosen(nb) if setting_starts_today(nb) else effective_questions(nb, rules)


def _shared(nb: Notebook, current: Notebook) -> Notebook:
    """``nb`` with what is the learner's own and not the course's, as ``current`` holds it. A serial names one question
    of his in any course, so they go on from the higher of the two. A silence ended with an answer of today."""
    silent = current.today.answered == 0
    if _chosen(nb) != _chosen(current):
        nb = replace(nb, pending_questions_per_day=_chosen(current))
    return replace(
        nb,
        streak=current.streak,
        paused=current.paused,
        missed_days=current.missed_days if silent else 0,
        absent_days=current.absent_days if silent else 0,
        serial=max(nb.serial, current.serial),
    )
