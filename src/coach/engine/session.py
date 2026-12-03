"""The session: the facade the bot calls to start a notebook, open each day, serve the day's questions and record
his answers."""

from collections.abc import Mapping
from dataclasses import replace

from coach.engine import testout
from coach.engine.counter import count_answer, is_passed
from coach.engine.effects import (
    Effect,
    ExtrasDue,
    LevelUpCheckOffer,
    MoveDownOffer,
    StreakChanged,
    TestOutOffer,
    ThemePassed,
    ThemeStuck,
)
from coach.engine.extras import extras_due, open_extras, take_extra
from coach.engine.level_evidence import add_evidence, cleared, evidence_for, offer_due
from coach.engine.levels import Level, above, below
from coach.engine.notebook import (
    PASSED_STATES,
    Answer,
    AnswerKind,
    ExerciseRequest,
    LevelUpCheck,
    Notebook,
    Outcome,
    Purpose,
    SideKind,
    ThemeProgress,
    ThemeState,
    progress_of,
    with_progress,
)
from coach.engine.plan import (
    fill_active,
    in_first_theme_period,
    mark_passed_elsewhere,
    pending_entry_check,
    queue,
    shrink_active,
)
from coach.engine.requests import KIND_FOR, main_request, next_main_theme, side_request
from coach.engine.reviews import start_reviews
from coach.engine.rules import RULES, Rules
from coach.engine.side import pick_side
from coach.engine.slots import day_slots, overdue_reviews
from coach.engine.streak import close_day
from coach.engine.stuck import is_stuck, pause_stuck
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


def record_answer(nb: Notebook, tmap: ThemeMap, answer: Answer, rules: Rules = RULES) -> tuple[Notebook, list[Effect]]:
    """``nb`` after ``answer``, with the effects to report. An answer to today's question must match the open request,
    and closes it; a late one (``answer.late``) must match yesterday's kept request, counts for learning with today's
    day number, opens no extras and leaves today's set alone. Any other answer changes nothing: ``nb`` comes back as it
    is. Only main, extra and one-more answers are recorded so far."""
    req = nb.today.late if answer.late else nb.today.open
    if req is None or KIND_FOR[req.purpose] is not answer.kind or req.theme_id != answer.theme_id:
        return nb, []
    if answer.kind in (AnswerKind.MAIN, AnswerKind.ONE_MORE):
        nb, effects = _main_answer(nb, tmap, answer, rules)
    elif answer.kind is AnswerKind.EXTRA:
        nb, effects = _extra_answer(nb, answer, rules), []
    else:
        raise NotImplementedError(f"recording a {answer.kind} answer")
    nb, settled = _settle(nb, tmap, answer.theme_id, rules)
    effects = [*effects, *settled]
    if answer.late:
        return replace(nb, absent_days=0, today=replace(nb.today, late=None)), effects
    today = nb.today
    answered = today.answered + 1 if req.planned else today.answered
    return replace(nb, today=replace(today, open=None, answered=answered)), effects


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


def _main_answer(nb: Notebook, tmap: ThemeMap, answer: Answer, rules: Rules) -> tuple[Notebook, list[Effect]]:
    """``nb`` after a main or one-more answer, with the extras and the test-out offer to report. The theme counts it
    whatever its state: the counter, today as an answer day, the main answers, the answers since it started and the
    opening run. Only a main answer is level evidence, earns extras (unless it is late) and may bring the test-out
    offer; a one more uses up one of the day's one-more questions."""
    before = progress_of(nb, answer.theme_id)
    right = answer.outcome is Outcome.RIGHT
    p = count_answer(before, right, nb.day, counts_as_day=True, rules=rules)
    p = replace(
        p,
        main_answers=p.main_answers + 1,
        answers_since_start=p.answers_since_start + 1,
        opening_right=p.opening_right + 1 if right and not p.opening_broken else p.opening_right,
        opening_broken=p.opening_broken or not right,
    )
    nb = with_progress(nb, p)
    if answer.kind is AnswerKind.ONE_MORE:
        return replace(nb, today=replace(nb.today, one_more_used=nb.today.one_more_used + 1)), []
    effects: list[Effect] = []
    evidence = evidence_for(nb, tmap, answer, before)
    if evidence is not None:
        nb = replace(nb, counters=add_evidence(nb.counters, evidence, right))
    if not answer.late and extras_due(nb.today, answer.kind, answer.outcome):
        nb = replace(nb, today=open_extras(nb.today, answer.theme_id, answer.exercise_kind, rules))
        effects.append(ExtrasDue(answer.theme_id))
    if testout.offer_due(p, rules):
        effects.append(TestOutOffer(answer.theme_id))
    return nb, effects


def _extra_answer(nb: Notebook, answer: Answer, rules: Rules) -> Notebook:
    """``nb`` after an extra, with one fewer extra left today. An active theme counts it on its counter and among the
    answers since it started, but not as an answer day; on a theme in any other state it is practice only."""
    p = progress_of(nb, answer.theme_id)
    if p.state is ThemeState.ACTIVE:
        p = count_answer(p, answer.outcome is Outcome.RIGHT, nb.day, counts_as_day=False, rules=rules)
        nb = with_progress(nb, replace(p, answers_since_start=p.answers_since_start + 1))
    return replace(nb, today=take_extra(nb.today))


def _settle(nb: Notebook, tmap: ThemeMap, theme_id: str, rules: Rules) -> tuple[Notebook, list[Effect]]:
    """``nb`` after an answer on ``theme_id``, with the pass or the stuck pause to report. An active theme that meets
    the pass rule is passed; else one that is stuck is paused today, its prerequisites join the urgent checks in map
    order (each once) and the active themes are filled. A theme in any other state is left as it is."""
    p = progress_of(nb, theme_id)
    if p.state is not ThemeState.ACTIVE:
        return nb, []
    if is_passed(p, rules):
        return _pass_theme(nb, tmap, theme_id, by_test_out=False, rules=rules)
    if not is_stuck(p, rules):
        return nb, []
    prerequisites = [tmap.get(pid) for pid in tmap.get(theme_id).prerequisites]
    in_map_order = [theme.id for theme in sorted(prerequisites, key=lambda theme: (theme.level, theme.order))]
    urgent = tuple(dict.fromkeys((*nb.urgent_checks, *in_map_order)))
    nb = replace(with_progress(nb, pause_stuck(p, nb.day)), urgent_checks=urgent)
    return fill_active(nb, tmap, rules), [ThemeStuck(theme_id)]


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
