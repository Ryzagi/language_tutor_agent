"""The session: the facade the bot calls to start a notebook, open each day and serve the day's questions."""

from collections.abc import Mapping
from dataclasses import replace

from coach.engine.effects import Effect, LevelUpCheckOffer, MoveDownOffer, StreakChanged
from coach.engine.extras import take_extra
from coach.engine.level_evidence import cleared, offer_due
from coach.engine.levels import Level, above, below
from coach.engine.notebook import (
    PASSED_STATES,
    ExerciseRequest,
    LevelUpCheck,
    Notebook,
    Purpose,
    SideKind,
    ThemeProgress,
    ThemeState,
    progress_of,
    with_progress,
)
from coach.engine.plan import fill_active, pending_entry_check, shrink_active
from coach.engine.requests import main_request, next_main_theme, side_request
from coach.engine.rules import RULES, Rules
from coach.engine.side import pick_side
from coach.engine.slots import day_slots, overdue_reviews
from coach.engine.streak import close_day
from coach.engine.tags import top_tag
from coach.engine.themes import ThemeMap

_SIGN_UP_DAY = 1
_FIRST_SESSION_QUESTIONS = 3  # §7 step 5: the first session, before he picks his questions a day
_DROPPED_OR_RETIRED = frozenset({ThemeState.PASSED_DROPPED, ThemeState.PASSED_RETIRED})


def new_notebook(
    level: Level, tmap: ThemeMap, *, marks: Mapping[str, ThemeState] | None = None, rules: Rules = RULES
) -> Notebook:
    """A sign-up day notebook at ``level``. Themes below it keep their placement mark from ``marks``, else are taken
    as known; themes at or above it are in the plan. The first theme of the lowest level from his up that has any
    themes is active, alone for its first week; with no such theme there is none. The day is the first session."""
    marks = marks or {}
    progress = {
        theme.id: _placed(theme.id, marks.get(theme.id, ThemeState.ASSUMED_KNOWN))
        if theme.level < level
        else ThemeProgress(theme.id, ThemeState.IN_PLAN)
        for theme in tmap.themes.values()
    }
    nb = Notebook(level, _FIRST_SESSION_QUESTIONS, day=_SIGN_UP_DAY, progress=progress)
    first = next((theme.id for at in Level if at >= level for theme in tmap.at(at)), None)
    if first is not None:
        nb = with_progress(nb, replace(progress_of(nb, first), state=ThemeState.ACTIVE, started_on=_SIGN_UP_DAY))
        nb = replace(nb, first_theme=first, first_theme_ends_on=rules.first_theme_days)
    return replace(nb, today=day_slots(nb, rules))


def begin_day(nb: Notebook, tmap: ThemeMap, rules: Rules = RULES) -> tuple[Notebook, list[Effect]]:
    """``nb`` on the morning of the next day, with the streak change and the level offer to report, if any. The day
    that ends is closed: the streak, the missed and absent days, and yesterday's open request, kept one more day when
    it was planned. The new day is opened: old tag hits are forgotten, a new setting or the end of a fast start takes
    effect, the first theme's period ends once it is over, the active themes are filled, and the day gets its slots."""
    nb, late, effects = _finish_day(nb, rules)
    nb = _open_day(nb, tmap, late, rules)
    nb, offers = _level_offer(nb, rules)
    return nb, [*effects, *offers]


def next_request(nb: Notebook, tmap: ThemeMap, rules: Rules = RULES) -> tuple[Notebook, ExerciseRequest | None]:
    """``nb`` with the next request of the planned set open, and that request; the open request again while one is
    open; None once the planned set is used up. Main slots come first, then side slots; a side slot with nothing to
    serve becomes a main slot, and a slot with nothing at all to serve is skipped."""
    if nb.today.open is not None:
        return nb, nb.today.open
    while True:
        t = nb.today
        k = t.served_main + t.served_side  # planned slots consumed
        if k >= t.main_slots + t.side_slots:
            return nb, None
        if k < t.main_slots:
            req = _main_slot(nb, tmap, overflow=k < t.overflow_slots, rules=rules)
            t = replace(t, served_main=t.served_main + 1)
        else:
            picked = pick_side(nb, tmap, rules)
            req = _side_slot(nb, *picked) if picked else _main_slot(nb, tmap, overflow=False, rules=rules)
            t = replace(t, served_side=t.served_side + 1)
        if req is not None:
            return replace(nb, today=replace(t, open=req)), req
        nb = replace(nb, today=replace(t, skipped=t.skipped + 1))  # nothing to serve: the target shrinks


def skip_open(nb: Notebook) -> Notebook:
    """``nb`` with its open request closed because the stock cannot serve it. A planned one counts as skipped and its
    slot stays used; an unplanned one leaves the planned set alone, a skipped extra uses up one of the day's extras,
    and a skipped test-out or level-up check question ends that run without using it up."""
    req = nb.today.open
    if req is None:
        return nb
    today = replace(nb.today, open=None)
    if req.planned:
        return replace(nb, today=replace(today, skipped=today.skipped + 1))
    if req.purpose is Purpose.EXTRA:
        today = take_extra(today)
    return _end_run(replace(nb, today=today), req)


def _level_offer(nb: Notebook, rules: Rules = RULES) -> tuple[Notebook, list[Effect]]:
    """``nb`` with the offer the level counters bring today, and the offer to report: a move down, or a level-up check
    put under way; none when no offer is due."""
    due = offer_due(nb, rules)
    if due == "down":
        return replace(nb, move_down_offered=True), [MoveDownOffer(below(nb.level))]
    if due == "up":
        return replace(nb, level_up_check=LevelUpCheck()), [LevelUpCheckOffer(above(nb.level))]
    return nb, []


def _placed(theme_id: str, state: ThemeState) -> ThemeProgress:
    """The progress of a theme below his level that placement left in ``state``, a mark made on the sign-up day."""
    return ThemeProgress(
        theme_id,
        state,
        checked_right_on=_SIGN_UP_DAY if state is ThemeState.CHECKED_ONCE else None,
        suspect_on=_SIGN_UP_DAY if state is ThemeState.SUSPECT else None,
    )


def _finish_day(nb: Notebook, rules: Rules) -> tuple[Notebook, ExerciseRequest | None, list[Effect]]:
    """``nb`` with its day closed, the planned request still open (kept for a late answer), and the streak change. A
    day with no answer adds a missed day unless he is paused, and an absent day either way; ``absence_reset_days``
    absent days clear the level counters. An unplanned open request is dropped and its run ends unused."""
    t = nb.today
    completed = t.answered + t.skipped >= t.main_slots + t.side_slots
    streak, used, broken = close_day(nb.streak, completed=completed, day=nb.day, paused=nb.paused, rules=rules)
    effects: list[Effect] = [StreakChanged(streak.current, used, broken)] if streak != nb.streak else []
    silent = t.answered == 0
    absent = nb.absent_days + 1 if silent else 0
    nb = replace(
        nb,
        streak=streak,
        missed_days=nb.missed_days + 1 if silent and not nb.paused else 0,
        absent_days=absent,
        counters=cleared(nb.counters) if absent >= rules.absence_reset_days else nb.counters,
    )
    if t.open is None or t.open.planned:
        return nb, t.open, effects
    return _end_run(nb, t.open), None, effects


def _open_day(nb: Notebook, tmap: ThemeMap, late: ExerciseRequest | None, rules: Rules) -> Notebook:
    """``nb`` on the next day, with ``late`` as the request from yesterday he may still answer."""
    day = nb.day + 1
    nb = replace(nb, day=day, tag_hits=tuple(hit for hit in nb.tag_hits if day - hit.day < rules.tag_memory_days))
    if nb.pending_questions_per_day is not None:
        nb = replace(
            nb, questions_per_day=nb.pending_questions_per_day, pending_questions_per_day=None, setting_since=day
        )
        nb = shrink_active(nb, rules)
    if nb.fast_start_until is not None and day > nb.fast_start_until:
        nb = shrink_active(replace(nb, fast_start_until=None, setting_since=day), rules)
    if nb.first_theme_ends_on is not None and day > nb.first_theme_ends_on:
        nb = replace(nb, first_theme_ends_on=None)
    nb = fill_active(nb, tmap, rules)
    returning = nb.catching_up or nb.missed_days >= rules.return_after_missed_days
    nb = replace(nb, catching_up=returning and bool(overdue_reviews(nb)))
    return replace(nb, today=replace(day_slots(nb, rules), late=late))


def _end_run(nb: Notebook, req: ExerciseRequest) -> Notebook:
    """``nb`` with the test-out or level-up check that ``req`` belongs to ended without using it up: the test-out's
    theme may be tried again. Any other request belongs to no run."""
    if req.purpose is Purpose.TEST_OUT:
        p = progress_of(nb, req.theme_id)
        return replace(with_progress(nb, replace(p, test_out_used=False)), test_out=None)
    if req.purpose is Purpose.LEVEL_UP_CHECK:
        return replace(nb, level_up_check=None)
    return nb


def _main_slot(nb: Notebook, tmap: ThemeMap, *, overflow: bool, rules: Rules = RULES) -> ExerciseRequest | None:
    """The request for a main slot: a pending entry check; else, in an ``overflow`` slot, the most overdue review;
    else the next active theme in turn, after a spot check of its first prerequisite still taken as known; else, with
    no active theme, the map-finished order. None when there is nothing to serve."""
    entry = pending_entry_check(nb, tmap, rules)
    if entry is not None:
        return ExerciseRequest(entry, Purpose.SPOT_CHECK)
    if overflow and (overdue := overdue_reviews(nb)):
        return ExerciseRequest(overdue[0], Purpose.REVIEW)
    theme_id = next_main_theme(nb)
    if theme_id is None:
        return _map_finished(nb, tmap)
    unchecked = _unchecked_prerequisite(nb, tmap, theme_id)
    if unchecked is not None:
        return side_request(SideKind.PREREQ_CHECK, unchecked)
    return main_request(nb, tmap, theme_id, rules)


def _unchecked_prerequisite(nb: Notebook, tmap: ThemeMap, theme_id: str) -> str | None:
    """The first prerequisite of ``theme_id`` still taken as known, while the theme has had no main answer; the first
    theme is exempt (spec §11)."""
    if theme_id == nb.first_theme or progress_of(nb, theme_id).main_answers != 0:
        return None
    prerequisites = tmap.get(theme_id).prerequisites
    return next((pid for pid in prerequisites if progress_of(nb, pid).state is ThemeState.ASSUMED_KNOWN), None)


def _map_finished(nb: Notebook, tmap: ThemeMap) -> ExerciseRequest | None:
    """A review for a main slot with no active theme (spec §11): the repeating theme due first, brought forward; else
    the passed theme owning his most frequent mistake tag; else the dropped and retired themes in turn, the highest
    level first, then in map order. None when no theme has passed."""
    due_first = min(
        ((p.review_due, p.theme_id) for p in nb.progress.values() if p.state is ThemeState.PASSED_REPEATING),
        default=None,
    )
    if due_first is not None:
        return ExerciseRequest(due_first[1], Purpose.REVIEW)
    tag = top_tag(nb)
    owner = tmap.owner(tag) if tag is not None else None
    if owner is not None and progress_of(nb, owner).state in PASSED_STATES:
        return ExerciseRequest(owner, Purpose.REVIEW)
    top_down = [
        theme.id
        for level in reversed(Level)
        for theme in tmap.at(level)
        if progress_of(nb, theme.id).state in _DROPPED_OR_RETIRED
    ]
    if not top_down:
        return None
    return ExerciseRequest(top_down[nb.today.served_main % len(top_down)], Purpose.REVIEW)


def _side_slot(nb: Notebook, kind: SideKind, target: str) -> ExerciseRequest:
    """The request for a side slot of ``kind`` on ``target``; a confirming check avoids the exercise kind of the
    theme's first right check (spec §9)."""
    req = side_request(kind, target)
    if kind is SideKind.CONFIRM_CHECK:
        return replace(req, avoid_kind=progress_of(nb, target).checked_kind)
    return req
