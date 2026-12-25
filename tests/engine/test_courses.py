"""Several courses of one learner: what goes on from course to course and what stays with its course."""

from dataclasses import replace

import pytest

from coach.engine.courses import resume_course, start_course, untouched
from coach.engine.levels import Level
from coach.engine.notebook import Answer, Outcome, Streak, ThemeState, progress_of, with_progress
from coach.engine.requests import KIND_FOR
from coach.engine.rules import RULES
from coach.engine.session import (
    begin_day,
    day_completed,
    new_notebook,
    next_request,
    record_answer,
    set_paused,
    set_questions,
)
from tests.fixtures.maps import full_map


def tmap():
    return full_map()


def finish_day(nb, themes):
    while True:
        nb, req = next_request(nb, themes)
        if req is None:
            return nb
        nb, _ = record_answer(nb, themes, Answer(req.theme_id, KIND_FOR[req.purpose], Outcome.RIGHT, serial=req.serial))


def days(nb, themes, n):
    for _ in range(n):
        nb, _ = begin_day(finish_day(nb, themes), themes)
    return nb


def test_a_new_course_begins_on_his_day_with_what_is_his():
    themes = tmap()
    current = set_paused(days(set_questions(new_notebook(Level.B1, themes), 5), themes, 9), True)
    nb = start_course(Level.A0, themes, current)
    assert (nb.day, nb.serial, nb.streak, nb.paused) == (10, current.serial, current.streak, True)
    assert nb.today.main_slots + nb.today.side_slots == 5
    assert nb.first_theme is not None and nb.first_theme_ends_on == 9 + RULES.first_theme_days
    assert progress_of(nb, nb.first_theme).started_on == 10
    assert untouched(nb) and not untouched(finish_day(nb, themes))


def planned(nb):
    return nb.today.main_slots + nb.today.side_slots


@pytest.mark.parametrize("begun", [True, False])
def test_a_number_chosen_after_the_days_first_question_waits_in_the_other_course_too(begun):
    themes = tmap()
    current = days(set_questions(new_notebook(Level.B1, themes), 10), themes, 2)
    other = days(set_questions(new_notebook(Level.A1, themes), 10), themes, 1)
    if begun:
        current, _ = next_request(current, themes)
    current = set_questions(current, 1)
    for nb in (start_course(Level.A0, themes, current), resume_course(other, themes, current)):
        assert planned(nb) == (10 if begun else 1)
        assert planned(begin_day(nb, themes)[0]) == 1


def test_an_answer_of_today_ends_the_silence_in_every_course():
    themes = tmap()
    current = replace(days(new_notebook(Level.B1, themes), themes, 2), missed_days=6, absent_days=6)
    assert start_course(Level.A0, themes, current).missed_days == 6
    nb = start_course(Level.A0, themes, replace(current, today=replace(current.today, answered=1)))
    assert (nb.missed_days, nb.absent_days) == (0, 0)
    after, _ = begin_day(nb, themes, answered=True)
    assert (after.missed_days, after.absent_days) == (0, 0)


def test_a_course_left_and_taken_up_the_same_day_is_as_it_was():
    themes = tmap()
    left, req = next_request(set_questions(new_notebook(Level.B1, themes), 3), themes)
    other = start_course(Level.A0, themes, left)
    other, opened = next_request(other, themes)
    assert opened.serial > req.serial  # a serial names one question of his, in any course
    back = resume_course(left, themes, other)
    assert back == replace(left, serial=other.serial)
    assert back.today.open == req and back.today.open.serial == req.serial


def test_the_days_away_are_no_missed_days_and_bring_the_reviews_due():
    themes = tmap()
    left = days(set_questions(new_notebook(Level.B1, themes), 3), themes, 2)
    theme_id = next(iter(themes.themes))
    due = replace(progress_of(left, theme_id), state=ThemeState.PASSED_REPEATING, passed_on=2, review_due=left.day + 5)
    left = with_progress(left, due)
    current = days(start_course(Level.A0, themes, left), themes, 20)
    back = resume_course(left, themes, current)
    assert (back.day, back.streak, back.missed_days, back.absent_days) == (current.day, current.streak, 0, 0)
    assert not back.paused and back.level is left.level
    assert back.today.overflow_slots == 1 and progress_of(back, theme_id) == due


def test_a_number_chosen_in_the_other_course_is_in_force_on_the_return():
    themes = tmap()
    left = days(set_questions(new_notebook(Level.B1, themes), 3), themes, 2)
    current = set_questions(start_course(Level.A0, themes, left), 5)
    back = resume_course(left, themes, current)
    assert back.today.main_slots + back.today.side_slots == 5


@pytest.mark.parametrize("done", [True, False])
def test_a_day_done_in_another_course_keeps_the_streak(done):
    themes = tmap()
    nb = replace(new_notebook(Level.B1, themes, day=5), streak=Streak(4, 4, 0))
    assert not day_completed(nb)
    after, _ = begin_day(nb, themes, done=done)
    assert after.streak.current == (5 if done else 0)
    assert after.missed_days == after.absent_days == (0 if done else 1)
