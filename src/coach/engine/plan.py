"""The plan order: which theme a learner works on next, and making themes active or pausing them."""

from dataclasses import replace
from itertools import zip_longest

from coach.engine.effects import Effect, ThemePassed
from coach.engine.levels import Level
from coach.engine.notebook import Notebook, Origin, ThemeProgress, ThemeState, progress_of, with_progress
from coach.engine.reviews import start_reviews
from coach.engine.rules import RULES, Rules
from coach.engine.themes import Theme, ThemeMap

_Entry = tuple[Theme, ThemeProgress]


def active(nb: Notebook) -> list[str]:
    """The ids of the active themes, by the day each started, then by id."""
    started = sorted((p.started_on, p.theme_id) for p in nb.progress.values() if p.state is ThemeState.ACTIVE)
    return [theme_id for _, theme_id in started]


def in_first_theme_period(nb: Notebook) -> bool:
    """The first theme's period is under way: its last day is set and has not gone by."""
    return nb.first_theme_ends_on is not None and nb.day <= nb.first_theme_ends_on


def on_first_day(nb: Notebook, rules: Rules = RULES) -> bool:
    """Today is the day his notebook began: the first of the first theme's period."""
    return nb.first_theme_ends_on is not None and nb.day == nb.first_theme_ends_on - rules.first_theme_days + 1


def effective_questions(nb: Notebook, rules: Rules = RULES) -> int:
    """The questions a day in force: ``fast_start_questions`` until the last day of a fast start, else his setting."""
    if nb.fast_start_until is not None and nb.day <= nb.fast_start_until:
        return rules.fast_start_questions
    return nb.questions_per_day


def active_limit(nb: Notebook, rules: Rules = RULES) -> int:
    """How many themes may be active: one during the first theme's period, else as many as the questions a day in
    force allow."""
    if in_first_theme_period(nb):
        return 1
    return rules.active_themes[effective_questions(nb, rules)]


def queue(nb: Notebook, tmap: ThemeMap, rules: Rules = RULES) -> list[str]:
    """The ids of the themes waiting to become active, in plan order: (1) holes that are prerequisites of an active
    theme or of the next ``prereq_lookahead`` new themes of his level; (2) reopened themes, then paused themes that may
    resume; (3) new themes of his level alternating with the remaining holes, his level first; (4) new themes of the
    levels above."""
    entries = [(theme, progress_of(nb, theme.id)) for level in Level for theme in tmap.at(level)]
    of_level = [theme for theme, p in entries if theme.level == nb.level and _new_in_plan(p)]
    above = [theme for theme, p in entries if theme.level > nb.level and _new_in_plan(p)]
    needed = {
        prerequisite
        for theme in [*(tmap.get(theme_id) for theme_id in active(nb)), *of_level[: rules.prereq_lookahead]]
        for prerequisite in theme.prerequisites
    }
    holes = [theme for theme, p in entries if p.state is ThemeState.HOLE]
    reopened = [theme for theme, p in entries if p.state is ThemeState.IN_PLAN and p.origin is Origin.REOPENED]
    ordered = [
        *(theme for theme in holes if theme.id in needed),
        *reopened,
        *_resuming(nb, entries),
        *_alternate(of_level, [theme for theme in holes if theme.id not in needed]),
        *above,
    ]
    return [theme.id for theme in ordered]


def fill_active(nb: Notebook, tmap: ThemeMap, rules: Rules = RULES) -> Notebook:
    """``nb`` with the head of the queue made active, one theme at a time, until the limit is reached, the queue is
    empty or its head waits for its entry check. The first theme stays alone during its period, while it has
    exercises: a theme the stock cannot serve today holds no other back (``_has_room``)."""
    if _first_theme_alone(nb):
        return nb
    while _has_room(nb, rules):
        waiting = queue(nb, tmap, rules)
        if not waiting or progress_of(nb, waiting[0]).entry_check:
            break
        nb = with_progress(nb, _activated(progress_of(nb, waiting[0]), nb.day))
    return nb


def pending_entry_check(nb: Notebook, tmap: ThemeMap, rules: Rules = RULES) -> str | None:
    """The theme at the head of the queue when it waits for its entry check and there is room for it, else None."""
    if not _has_room(nb, rules):
        return None
    waiting = queue(nb, tmap, rules)
    if waiting and progress_of(nb, waiting[0]).entry_check:
        return waiting[0]
    return None


def shrink_active(nb: Notebook, rules: Rules = RULES) -> Notebook:
    """``nb`` with the most recently started active themes (the highest id first on a tie) paused until no more are
    active than the limit allows. Each keeps its counter and answer days and may resume without waiting for a pass."""
    for theme_id in active(nb)[active_limit(nb, rules) :]:
        p = progress_of(nb, theme_id)
        nb = with_progress(nb, replace(p, state=ThemeState.PAUSED, paused_on=nb.day, resume_ready=True))
    return nb


def mark_passed_elsewhere(nb: Notebook, passed_theme: str) -> Notebook:
    """``nb`` after ``passed_theme`` passed: every other paused theme may resume, except one paused by a move down,
    which waits until he is back at its level."""
    progress = {
        theme_id: replace(p, resume_ready=True) if theme_id != passed_theme and _frees(p) else p
        for theme_id, p in nb.progress.items()
    }
    return replace(nb, progress=progress)


def _pass_theme(
    nb: Notebook, tmap: ThemeMap, theme_id: str, *, by_test_out: bool, rules: Rules = RULES
) -> tuple[Notebook, list[Effect]]:
    """``nb`` with ``theme_id`` passed today, and the pass to report with the theme that comes next: the first in the
    queue not waiting for an entry check, or None. Its reviews start, every other paused theme may resume, a pass of
    the first theme during its period ends the period with today (today keeps its slots), and the active themes are
    filled."""
    nb = with_progress(nb, start_reviews(progress_of(nb, theme_id), nb.day, rules))
    nb = mark_passed_elsewhere(nb, theme_id)
    if theme_id == nb.first_theme and in_first_theme_period(nb):
        nb = replace(nb, first_theme_ends_on=nb.day)
    next_theme = next((tid for tid in queue(nb, tmap, rules) if not progress_of(nb, tid).entry_check), None)
    return fill_active(nb, tmap, rules), [ThemePassed(theme_id, next_theme, by_test_out)]


def _first_theme_alone(nb: Notebook) -> bool:
    """The first theme's period is under way, and the first theme is active and servable today."""
    return (
        in_first_theme_period(nb)
        and nb.first_theme is not None
        and nb.first_theme not in nb.today.unservable
        and progress_of(nb, nb.first_theme).state is ThemeState.ACTIVE
    )


def _new_in_plan(p: ThemeProgress) -> bool:
    """A theme in the plan met for the first time, not a reopened one."""
    return p.state is ThemeState.IN_PLAN and p.origin is Origin.LEVEL


def _frees(p: ThemeProgress) -> bool:
    """A paused theme that another theme's pass lets resume."""
    return p.state is ThemeState.PAUSED and not p.paused_by_move_down


def _resuming(nb: Notebook, entries: list[_Entry]) -> list[Theme]:
    """The paused themes that may resume, by the day each was paused, then in map order. While a theme at or above his
    level is in the plan, these are the themes at or below his level marked ready to resume; after that, every paused
    theme except one paused today. A theme paused by a move down is never among them."""
    level_in_plan = any(theme.level >= nb.level and p.state is ThemeState.IN_PLAN for theme, p in entries)
    resuming = [
        (theme, p)
        for theme, p in entries
        if p.state is ThemeState.PAUSED
        and not p.paused_by_move_down
        and (theme.level <= nb.level and p.resume_ready if level_in_plan else p.paused_on != nb.day)
    ]
    return [theme for theme, _ in sorted(resuming, key=lambda entry: entry[1].paused_on or 0)]


def _alternate(first: list[Theme], second: list[Theme]) -> list[Theme]:
    """``first`` and ``second`` taken in turn, starting with ``first``; the tail of the longer one follows."""
    return [theme for pair in zip_longest(first, second) for theme in pair if theme is not None]


def _has_room(nb: Notebook, rules: Rules) -> bool:
    """Fewer themes are active than the limit allows, one unservable today (``skip_open``) not counted: a theme that ran
    out of exercises before he passed it must not hold up the next. With those too, at most ``most_active`` times the
    themes his questions a day allow are active, so an empty stock cannot start the whole map."""
    themes = active(nb)
    servable = [theme_id for theme_id in themes if theme_id not in nb.today.unservable]
    most = rules.most_active * rules.active_themes[effective_questions(nb, rules)]
    return len(servable) < active_limit(nb, rules) and len(themes) < most


def _activated(p: ThemeProgress, day: int) -> ThemeProgress:
    """``p`` made active on ``day``: a hole is practised as a hole, any other theme keeps its origin, and a theme that
    was active before keeps its first start day and counter; its answers count afresh."""
    return replace(
        p,
        state=ThemeState.ACTIVE,
        origin=Origin.HOLE if p.state is ThemeState.HOLE else p.origin,
        started_on=day if p.started_on is None else p.started_on,
        answers_since_start=0,
        paused_on=None,
        resume_ready=False,
    )
