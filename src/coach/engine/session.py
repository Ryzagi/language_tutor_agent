"""The session: the facade the bot calls to start a notebook, open each day, serve the day's questions, record his
answers and take his buttons and settings."""

from collections.abc import Mapping
from dataclasses import replace

from coach.engine import testout
from coach.engine.checks import second_check, spot_check
from coach.engine.counter import count_answer, is_passed
from coach.engine.effects import (
    DayComplete,
    Effect,
    ExtrasDue,
    FocusStarted,
    HoleFound,
    LevelChanged,
    LevelUpCheckOffer,
    MapFinished,
    MoveDownOffer,
    PatternNoticed,
    StreakChanged,
    TestOutOffer,
    ThemePassed,
    ThemeReopened,
    ThemeStuck,
)
from coach.engine.extras import defer_extras, extras_due, open_extras, take_extra
from coach.engine.level_change import can_move_down, change_level, level_done
from coach.engine.level_evidence import (
    add_evidence,
    check_step,
    cleared,
    declined,
    evidence_for,
    offer_due,
    too_easy_allowed,
)
from coach.engine.levels import Level, above, below
from coach.engine.notebook import (
    PASSED_STATES,
    Answer,
    AnswerKind,
    ExerciseRequest,
    FocusThread,
    LevelUpCheck,
    Notebook,
    Outcome,
    Purpose,
    SideKind,
    TestOut,
    ThemeProgress,
    ThemeState,
    progress_of,
    with_progress,
)
from coach.engine.plan import (
    active,
    fill_active,
    in_first_theme_period,
    mark_passed_elsewhere,
    pending_entry_check,
    queue,
    shrink_active,
)
from coach.engine.requests import KIND_FOR, main_request, next_main_theme, side_request
from coach.engine.reviews import drop, dropped_review, keep, reopen, review, should_reopen, start_reviews
from coach.engine.rules import QUESTIONS_PER_DAY, RULES, Rules
from coach.engine.side import drop_urgent, pick_side, remember_side
from coach.engine.slots import day_slots, overdue_reviews
from coach.engine.streak import close_day
from coach.engine.stuck import is_stuck, pause_stuck
from coach.engine.tags import family_hits, focus_family, note_hit, owner_trigger, pattern_due, top_tag
from coach.engine.themes import ThemeMap

_SIGN_UP_DAY = 1
_DROPPED_OR_RETIRED = frozenset({ThemeState.PASSED_DROPPED, ThemeState.PASSED_RETIRED})
_LEFT_TO_LEARN = frozenset({ThemeState.IN_PLAN, ThemeState.ACTIVE, ThemeState.PAUSED, ThemeState.HOLE})


def new_notebook(
    level: Level, tmap: ThemeMap, *, marks: Mapping[str, ThemeState] | None = None, rules: Rules = RULES
) -> Notebook:
    """A sign-up day notebook at ``level``. Themes below it keep their placement mark from ``marks``, else are taken
    as known; themes at or above it are in the plan. The first theme of the lowest level from his up that has any
    themes is active, alone for its first week; with no such theme there is none. The day is the first session, of
    ``first_session_questions``."""
    marks = marks or {}
    progress = {
        theme.id: _placed(theme.id, marks.get(theme.id, ThemeState.ASSUMED_KNOWN))
        if theme.level < level
        else ThemeProgress(theme.id, ThemeState.IN_PLAN)
        for theme in tmap.themes.values()
    }
    nb = Notebook(level, rules.first_session_questions, day=_SIGN_UP_DAY, progress=progress)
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
    nb, offers = _level_offer(nb, tmap, rules)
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
    and a skipped test-out or level-up check question ends that run without using it up (``_end_run``)."""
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
    is. After the answer has done its work on the theme, in this order: a side slot answered today is remembered, the
    mistake tag of a wrong option is noted, a finished level moves him up unless the answer has already moved him (one
    level move per answer), changed level evidence may bring an offer, the answer that finishes today's planned set
    completes the day, a test-out or level-up check still under way opens its next question, and the end of the map is
    told once."""
    req = nb.today.late if answer.late else nb.today.open
    if req is None or not _answers(answer, req):
        return nb, []
    before, counters, level = progress_of(nb, answer.theme_id), nb.counters, nb.level
    nb, effects = _learn(nb, tmap, answer, req, rules)
    nb, settled = _settle(nb, tmap, answer.theme_id, rules)
    if not answer.late and req.side_kind is not None:
        nb = remember_side(nb, _remembered_side(req.side_kind, before), rules)
    nb, tagged = _note_mistake(nb, tmap, answer, rules)
    nb, moved = _move_up_when_done(nb, tmap, rules) if nb.level == level else (nb, [])
    nb, offered = _level_offer(nb, tmap, rules) if nb.counters != counters else (nb, [])
    nb, completed = _close(nb, req, late=answer.late)
    nb = _next_in_run(nb, tmap, req, rules)
    nb, finished = _tell_map_finished(nb)
    return nb, [*effects, *settled, *tagged, *moved, *offered, *completed, *finished]


def extras_now(nb: Notebook) -> tuple[Notebook, ExerciseRequest | None]:
    """``nb`` with the next of today's extras open, and that request, served outside the planned set; None while a
    question is open or when no extras are left. The answer, not this, uses the extra up."""
    t = nb.today
    if t.open is not None or t.extras_left == 0:
        return nb, None
    return _serve(nb, ExerciseRequest(t.extras_theme, Purpose.EXTRA, planned=False, avoid_kind=t.extras_avoid_kind))


def extras_later(nb: Notebook) -> Notebook:
    """``nb`` with today's extras put off until later; ``nb`` itself when none are waiting, so a tap on an old "Later"
    button cannot put off extras the day has not earned yet."""
    if nb.today.extras_left == 0:
        return nb
    return replace(nb, today=defer_extras(nb.today))


def one_more(nb: Notebook, tmap: ThemeMap, rules: Rules = RULES) -> tuple[Notebook, ExerciseRequest | None]:
    """``nb`` with a "one more" question open, and that request, served outside the planned set: the most overdue
    review first, else in turn his active themes that have had a main answer, so a theme's first exercise always comes
    from a planned slot, which checks its prerequisites first and counts as level evidence. None while a question is
    open, once ``one_more_max`` are used today, or with nothing to serve. The answer, not this, uses one up."""
    t = nb.today
    if t.open is not None or t.one_more_used >= rules.one_more_max:
        return nb, None
    overdue = overdue_reviews(nb)
    if overdue:
        return _serve(nb, ExerciseRequest(overdue[0], Purpose.REVIEW, planned=False))
    eligible = [theme_id for theme_id in active(nb) if progress_of(nb, theme_id).main_answers > 0]
    if not eligible:
        return nb, None
    theme_id = eligible[(nb.day + t.served_main + t.one_more_used) % len(eligible)]
    return _serve(nb, replace(main_request(nb, tmap, theme_id, rules), purpose=Purpose.ONE_MORE, planned=False))


def start_test_out(
    nb: Notebook, tmap: ThemeMap, theme_id: str, rules: Rules = RULES
) -> tuple[Notebook, ExerciseRequest | None]:
    """``nb`` with a test-out of ``theme_id`` under way, its one attempt used and its first question open, and that
    request, served outside the planned set. None while a question is open or when the theme may not be tested out.
    ``tmap`` and ``rules`` are not used."""
    p = progress_of(nb, theme_id)
    if nb.today.open is not None or not testout.allowed(p):
        return nb, None
    nb = replace(with_progress(nb, replace(p, test_out_used=True)), test_out=TestOut(theme_id))
    return _serve(nb, ExerciseRequest(theme_id, Purpose.TEST_OUT, planned=False))


def too_hard(nb: Notebook, tmap: ThemeMap, rules: Rules = RULES) -> tuple[Notebook, list[Effect]]:
    """``nb`` with the move down offered, and the offer to report, on any day, quiet period or not; nothing at A0 or
    when every theme of the level below is done (``can_move_down``). ``rules`` is not used."""
    if not can_move_down(nb, tmap):
        return nb, []
    return replace(nb, move_down_offered=True), [MoveDownOffer(below(nb.level))]


def too_easy(nb: Notebook, rules: Rules = RULES) -> tuple[Notebook, list[Effect]]:
    """``nb`` with a level-up check offered and the tap noted, and the offer to report; nothing at C1 and above, within
    ``too_easy_every_days`` of the last tap, or while a level-up check is offered or under way, which is never
    restarted and leaves the tap unused."""
    if nb.level_up_check is not None or not too_easy_allowed(nb, rules):
        return nb, []
    nb = replace(nb, counters=replace(nb.counters, too_easy_on=nb.day), level_up_check=LevelUpCheck())
    return nb, [LevelUpCheckOffer(above(nb.level))]


def answer_move_down(nb: Notebook, tmap: ThemeMap, accept: bool, rules: Rules = RULES) -> tuple[Notebook, list[Effect]]:
    """``nb`` after he answered the move-down offer, with the change to report. Accepting moves him one level down,
    which cancels an open test-out (its attempt unused), level-up check and extras, and fills the active themes; once
    every theme of the level below is done (``can_move_down``) accepting changes nothing else. "Stay" quiets the Down
    counter for ``quiet_days``. Either way the offer is closed. With no offer open (an old or doubled tap) ``nb``
    itself comes back."""
    if not nb.move_down_offered:
        return nb, []
    if not accept:
        return replace(nb, counters=declined(nb.counters, "down", nb.day, rules), move_down_offered=False), []
    if not can_move_down(nb, tmap):
        return replace(nb, move_down_offered=False), []
    nb, effects = change_level(nb, tmap, below(nb.level), rules)
    return replace(fill_active(nb, tmap, rules), move_down_offered=False), effects


def answer_level_up_offer(
    nb: Notebook, tmap: ThemeMap, accept: bool, rules: Rules = RULES
) -> tuple[Notebook, ExerciseRequest | None]:
    """``nb`` after he answered the level-up check offer, and the check's first question, served outside the planned
    set. Declining ends the check and quiets the Up counter for ``quiet_days``, serving nothing. Accepting opens the
    check's first question; with nothing in the level above to ask, it counts as declining. ``nb`` itself comes back
    with no check offered (an old tap), on declining while the check's question is open, and on accepting while any
    question is open."""
    if nb.level_up_check is None:
        return nb, None
    if not accept:
        if nb.today.open is not None and nb.today.open.purpose is Purpose.LEVEL_UP_CHECK:
            return nb, None
        return _up_declined(nb, rules), None
    if nb.today.open is not None:
        return nb, None
    req = _level_up_check_request(nb, tmap)
    if req is None:
        return _up_declined(nb, rules), None
    return _serve(nb, req)


def after_pass(nb: Notebook, theme_id: str, repeat: bool) -> Notebook:
    """``nb`` after he tapped Repeat (``repeat``) or Drop on the passed theme ``theme_id``; ``nb`` itself unless the
    theme is still repeating, so an old button on a theme since reopened, dropped or retired does nothing."""
    p = progress_of(nb, theme_id)
    if p.state is not ThemeState.PASSED_REPEATING:
        return nb
    return with_progress(nb, keep(p) if repeat else drop(p))


def set_questions(nb: Notebook, n: int, *, fast_start: bool = False, rules: Rules = RULES) -> Notebook:
    """``nb`` with ``n`` questions a day chosen, taking effect the next day; raises ValueError unless ``n`` is one of
    ``QUESTIONS_PER_DAY``. One a day with a ``fast_start`` chosen in his first ``fast_start_days`` takes effect at
    once, running at ``fast_start_questions`` until the last of those days (spec §7); later ``fast_start`` is ignored,
    so an old onboarding button cannot start another such week."""
    if n not in QUESTIONS_PER_DAY:
        raise ValueError(f"questions per day must be one of {QUESTIONS_PER_DAY}, not {n}")
    if fast_start and n == 1 and nb.day <= rules.fast_start_days:
        return replace(nb, questions_per_day=1, pending_questions_per_day=None, fast_start_until=rules.fast_start_days)
    return replace(nb, pending_questions_per_day=n)


def set_paused(nb: Notebook, paused: bool) -> Notebook:
    """``nb`` paused, or no longer paused."""
    return replace(nb, paused=paused)


def set_level(nb: Notebook, tmap: ThemeMap, level: Level, rules: Rules = RULES) -> tuple[Notebook, list[Effect]]:
    """``nb`` at the ``level`` he set by hand in his profile (spec §17), with the one change to report. He moves there
    a level at a time, each move the usual level change (``change_level``), so no level between is skipped; then the
    active themes are filled and any move-down offer is closed. ``nb`` itself at his own level; raises ValueError
    above C1."""
    if level == nb.level:
        return nb, []
    if level > Level.C1:
        raise ValueError(f"a level set by hand goes up to C1, not {level.label}")
    old = nb.level
    step = above if level > old else below
    while nb.level != level:
        nb, _ = change_level(nb, tmap, step(nb.level), rules)
    return replace(fill_active(nb, tmap, rules), move_down_offered=False), [LevelChanged(old, level)]


def _level_offer(nb: Notebook, tmap: ThemeMap, rules: Rules = RULES) -> tuple[Notebook, list[Effect]]:
    """``nb`` with the offer the level counters bring today, and the offer to report: a move down, or a level-up check
    put under way; none when no offer is due, or when a move down is due and every theme of the level below is done
    (``can_move_down``)."""
    due = offer_due(nb, rules)
    if due == "down":
        if not can_move_down(nb, tmap):
            return nb, []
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
    if nb.pending_questions_per_day is not None:  # a new setting also ends a fast start under way
        nb = replace(
            nb,
            questions_per_day=nb.pending_questions_per_day,
            pending_questions_per_day=None,
            setting_since=day,
            fast_start_until=None,
        )
        nb = shrink_active(nb, rules)
    if nb.fast_start_until is not None and day > nb.fast_start_until:
        nb = shrink_active(replace(nb, fast_start_until=None, setting_since=day), rules)
    if nb.first_theme_ends_on is not None and day > nb.first_theme_ends_on:
        nb = replace(nb, first_theme_ends_on=None)
    nb = fill_active(nb, tmap, rules)
    returning = nb.catching_up or nb.absent_days >= rules.return_after_missed_days  # paused days count: he was away
    nb = replace(nb, catching_up=returning and bool(overdue_reviews(nb)))
    return replace(nb, today=replace(day_slots(nb, rules), late=late))


def _end_run(nb: Notebook, req: ExerciseRequest) -> Notebook:
    """``nb`` with the test-out or level-up check that ``req`` belongs to ended without using it up: the test-out's
    theme may be tried again, and the level-up check goes back to offered with nothing asked, so his "Take the check"
    button starts it again. Any other request belongs to no run."""
    if req.purpose is Purpose.TEST_OUT:
        p = progress_of(nb, req.theme_id)
        return replace(with_progress(nb, replace(p, test_out_used=False)), test_out=None)
    if req.purpose is Purpose.LEVEL_UP_CHECK:
        return replace(nb, level_up_check=LevelUpCheck())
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


def _answers(answer: Answer, req: ExerciseRequest) -> bool:
    """``answer`` is one to ``req``: of its kind, on its theme. A focus request names no theme, and its answer names
    the theme of the exercise the shell served."""
    return KIND_FOR[req.purpose] is answer.kind and (req.purpose is Purpose.FOCUS or req.theme_id == answer.theme_id)


def _learn(
    nb: Notebook, tmap: ThemeMap, answer: Answer, req: ExerciseRequest, rules: Rules
) -> tuple[Notebook, list[Effect]]:
    """``nb`` after what ``answer`` to ``req`` does to its theme and to today, with the effects to report. A focus
    exercise changes no theme; no request takes a placement answer."""
    if answer.kind in (AnswerKind.MAIN, AnswerKind.ONE_MORE):
        return _main_answer(nb, tmap, answer, rules)
    if answer.kind is AnswerKind.EXTRA:
        return _extra_answer(nb, answer, rules), []
    if answer.kind is AnswerKind.REVIEW:
        return _review_answer(nb, tmap, answer, one_more=not req.planned, rules=rules)
    if answer.kind is AnswerKind.SPOT_CHECK:
        return _spot_check_answer(nb, tmap, answer, rules), []
    if answer.kind is AnswerKind.SECOND_CHECK:
        return _second_check_answer(nb, tmap, answer, rules)
    if answer.kind is AnswerKind.TEST_OUT:
        return _test_out_answer(nb, tmap, answer, rules)
    if answer.kind is AnswerKind.LEVEL_UP_CHECK:
        return _level_up_check_answer(nb, tmap, answer, rules)
    return nb, []


def _main_answer(nb: Notebook, tmap: ThemeMap, answer: Answer, rules: Rules) -> tuple[Notebook, list[Effect]]:
    """``nb`` after a main or one-more answer, with the extras and the test-out offer to report. The theme counts it
    whatever its state: the counter, today as an answer day, the main answers, the answers since it started and the
    opening run. Either may bring the test-out offer. Only a main answer is level evidence and earns extras (unless it
    is late); a one more uses up one of the day's one-more questions."""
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
    offer: list[Effect] = [TestOutOffer(answer.theme_id)] if testout.offer_due(p, rules) else []
    if answer.kind is AnswerKind.ONE_MORE:
        return replace(nb, today=replace(nb.today, one_more_used=nb.today.one_more_used + 1)), offer
    evidence = evidence_for(nb, tmap, answer, before)
    if evidence is not None:
        nb = replace(nb, counters=add_evidence(nb.counters, evidence, right))
    nb, effects = _open_extras(nb, answer, rules)
    return nb, [*effects, *offer]


def _extra_answer(nb: Notebook, answer: Answer, rules: Rules) -> Notebook:
    """``nb`` after an extra, with one fewer extra left today. An active theme counts it on its counter and among the
    answers since it started, but not as an answer day; on a theme in any other state it is practice only."""
    p = progress_of(nb, answer.theme_id)
    if p.state is ThemeState.ACTIVE:
        p = count_answer(p, answer.outcome is Outcome.RIGHT, nb.day, counts_as_day=False, rules=rules)
        nb = with_progress(nb, replace(p, answers_since_start=p.answers_since_start + 1))
    return replace(nb, today=take_extra(nb.today))


def _review_answer(
    nb: Notebook, tmap: ThemeMap, answer: Answer, *, one_more: bool, rules: Rules
) -> tuple[Notebook, list[Effect]]:
    """``nb`` after a review, with the reopening and the extras to report. A theme with a review due takes the one
    review of a dropped theme, else the next step of its schedule; when that leaves enough failed signals it is
    reopened and the active themes are filled. On a theme with no review due (retired, dropped and not given its one
    review, or reopened since the review was served, as a late review may find it) the answer is practice only. A
    miss on a planned review earns extras as a main answer does; a review served as one more (``one_more``) earns none
    and uses up one of the day's one-more questions."""
    p = progress_of(nb, answer.theme_id)
    effects: list[Effect] = []
    if p.review_due is not None:
        reviewed = dropped_review if p.state is ThemeState.PASSED_DROPPED else review
        p = reviewed(p, answer.outcome, nb.day, rules)
        if should_reopen(p, rules):
            nb = fill_active(with_progress(nb, reopen(p, rules)), tmap, rules)
            effects.append(ThemeReopened(answer.theme_id))
        else:
            nb = with_progress(nb, p)
    if one_more:
        return replace(nb, today=replace(nb.today, one_more_used=nb.today.one_more_used + 1)), effects
    nb, extras = _open_extras(nb, answer, rules)
    return nb, [*effects, *extras]


def _spot_check_answer(nb: Notebook, tmap: ThemeMap, answer: Answer, rules: Rules) -> Notebook:
    """``nb`` after a spot check: the theme moves on its check, the first spot check of a theme taken as known is level
    evidence, the theme is no longer an urgent check, and the active themes are filled, so a failed entry check starts
    its theme at once and a passed one lets the next theme take its turn."""
    before = progress_of(nb, answer.theme_id)
    p = spot_check(before, answer.outcome, nb.day, rules)
    nb = with_progress(nb, _with_check_kind(before, p, answer.exercise_kind))
    evidence = evidence_for(nb, tmap, answer, before)
    if evidence is not None:
        nb = replace(nb, counters=add_evidence(nb.counters, evidence, answer.outcome is Outcome.RIGHT))
    return fill_active(drop_urgent(nb, answer.theme_id), tmap, rules)


def _second_check_answer(nb: Notebook, tmap: ThemeMap, answer: Answer, rules: Rules) -> tuple[Notebook, list[Effect]]:
    """``nb`` after the second check of a suspect theme, which is no level evidence, with the hole it found to report,
    if any. A hole found fills the active themes, so it starts at once when there is room."""
    before = progress_of(nb, answer.theme_id)
    p = _with_check_kind(before, second_check(before, answer.outcome, nb.day), answer.exercise_kind)
    nb = with_progress(nb, p)
    if p.state is not ThemeState.HOLE or before.state is ThemeState.HOLE:
        return nb, []
    return fill_active(nb, tmap, rules), [HoleFound(answer.theme_id)]


def _with_check_kind(before: ThemeProgress, after: ThemeProgress, exercise_kind: str | None) -> ThemeProgress:
    """``after``, a check of a theme that was ``before``; a check that made the theme checked once keeps its
    ``exercise_kind``, which the confirming check avoids (spec §9)."""
    if after.state is ThemeState.CHECKED_ONCE and before.state is not ThemeState.CHECKED_ONCE:
        return replace(after, checked_kind=exercise_kind)
    return after


def _test_out_answer(nb: Notebook, tmap: ThemeMap, answer: Answer, rules: Rules) -> tuple[Notebook, list[Effect]]:
    """``nb`` after a test-out question, with the pass to report. The run's last right answer passes the theme without
    the day minimum; a miss ends the run, its one attempt used; else the run goes on. The theme's counter never
    moves."""
    run, verdict = testout.step(nb.test_out, answer.outcome, rules)
    if verdict is None:
        return replace(nb, test_out=run), []
    nb = replace(nb, test_out=None)
    if verdict:
        return _pass_theme(nb, tmap, answer.theme_id, by_test_out=True, rules=rules)
    return nb, []


def _level_up_check_answer(nb: Notebook, tmap: ThemeMap, answer: Answer, rules: Rules) -> tuple[Notebook, list[Effect]]:
    """``nb`` after a level-up check question, with the move to report. Enough right moves him up a level and fills
    the active themes; once that is out of reach the check ends and the Up counter is quiet for ``quiet_days``; else
    the check goes on."""
    run, verdict = check_step(nb.level_up_check, answer.outcome, rules)
    if verdict is None:
        return replace(nb, level_up_check=run), []
    if verdict:
        nb, effects = change_level(nb, tmap, above(nb.level), rules)
        return fill_active(nb, tmap, rules), effects
    return _up_declined(nb, rules), []


def _up_declined(nb: Notebook, rules: Rules) -> Notebook:
    """``nb`` with the level-up check declined or failed: it is over, and the Up counter is back at 0 and quiet for
    ``quiet_days``."""
    return replace(nb, level_up_check=None, counters=declined(nb.counters, "up", nb.day, rules))


def _level_up_check_request(nb: Notebook, tmap: ThemeMap) -> ExerciseRequest | None:
    """The next question of the level-up check: with k questions asked, the k-th unseen theme of the level above his,
    in map order, from the first again when there are fewer unseen themes than questions; None when there is none. A
    theme is unseen when it has not passed and has had no main answer. A check's own answers do neither, but a late
    main answer given while its question is open can take the last one (``_next_in_run`` then ends the check)."""
    unseen = [
        p.theme_id
        for p in (progress_of(nb, theme.id) for theme in tmap.at(above(nb.level)))
        if p.state not in PASSED_STATES and p.main_answers == 0
    ]
    if not unseen:
        return None
    return ExerciseRequest(unseen[nb.level_up_check.asked % len(unseen)], Purpose.LEVEL_UP_CHECK, planned=False)


def _open_extras(nb: Notebook, answer: Answer, rules: Rules) -> tuple[Notebook, list[Effect]]:
    """``nb`` with extras opened on the answer's theme, and the extras to report, when ``answer`` is the day's first
    missed main or review answer; a late answer opens none."""
    if answer.late or not extras_due(nb.today, answer.kind, answer.outcome):
        return nb, []
    today = open_extras(nb.today, answer.theme_id, answer.exercise_kind, rules)
    return replace(nb, today=today), [ExtrasDue(answer.theme_id)]


def _settle(nb: Notebook, tmap: ThemeMap, theme_id: str, rules: Rules) -> tuple[Notebook, list[Effect]]:
    """``nb`` after an answer on ``theme_id``, with the pass or the stuck pause to report. An active theme that meets
    the pass rule is passed; else one that is stuck is paused today, its prerequisites join the urgent checks in map
    order (each once) and the active themes are filled. Either way a test-out under way on the theme ends, given back
    unused on the pause. A theme in any other state is left as it is."""
    p = progress_of(nb, theme_id)
    if p.state is not ThemeState.ACTIVE:
        return nb, []
    if is_passed(p, rules):
        nb = _test_out_stopped(nb, theme_id, unused=False)
        return _pass_theme(nb, tmap, theme_id, by_test_out=False, rules=rules)
    if not is_stuck(p, rules):
        return nb, []
    prerequisites = [tmap.get(pid) for pid in tmap.get(theme_id).prerequisites]
    in_map_order = [theme.id for theme in sorted(prerequisites, key=lambda theme: (theme.level, theme.order))]
    urgent = tuple(dict.fromkeys((*nb.urgent_checks, *in_map_order)))
    nb = replace(with_progress(nb, pause_stuck(p, nb.day)), urgent_checks=urgent)
    nb = _test_out_stopped(nb, theme_id, unused=True)
    return fill_active(nb, tmap, rules), [ThemeStuck(theme_id)]


def _test_out_stopped(nb: Notebook, theme_id: str, *, unused: bool) -> Notebook:
    """``nb`` with the test-out under way on ``theme_id``, if any, ended and its open question closed, the theme having
    passed or paused by another answer (a late one: nothing else can be answered while its question is open). A run
    ended ``unused`` gives the theme its one attempt back."""
    if nb.test_out is None or nb.test_out.theme_id != theme_id:
        return nb
    today = nb.today
    if today.open is not None and today.open.purpose is Purpose.TEST_OUT and today.open.theme_id == theme_id:
        today = replace(today, open=None)
    nb = replace(nb, test_out=None, today=today)
    if unused:
        nb = with_progress(nb, replace(progress_of(nb, theme_id), test_out_used=False))
    return nb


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


def _remembered_side(kind: SideKind, before: ThemeProgress) -> SideKind:
    """The kind a side slot of ``kind`` is remembered as, its theme having been ``before`` the answer: an urgent check
    of a theme no longer taken as known is a confirming check, not the first spot check the floor asks for."""
    if kind is SideKind.URGENT_CHECK and before.state is not ThemeState.ASSUMED_KNOWN:
        return SideKind.CONFIRM_CHECK
    return kind


def _note_mistake(nb: Notebook, tmap: ThemeMap, answer: Answer, rules: Rules) -> tuple[Notebook, list[Effect]]:
    """``nb`` after a wrong option's mistake tag, with what it brings to report. The hit is noted in the exercise's
    theme; a tag owned by another theme may trigger that theme, and a theme it reopens may become active at once; a
    family hit often enough is noticed; and a family hit often enough across themes starts a focus thread. A right
    answer and "I don't know" record no tag."""
    tag = answer.chosen_tag
    if tag is None or answer.outcome is not Outcome.WRONG:
        return nb, []
    nb = note_hit(nb, tmap, tag, answer.theme_id, rules)
    effects: list[Effect] = []
    if tmap.owner(tag) != answer.theme_id:
        nb, triggered = owner_trigger(nb, tmap, tag, rules)
        effects += triggered
        if any(isinstance(effect, ThemeReopened) for effect in triggered):
            nb = fill_active(nb, tmap, rules)
    family = tmap.family(tag)
    if family is not None and pattern_due(nb, family, rules):
        effects.append(PatternNoticed(family, family_hits(nb, family, rules)))
    focus = focus_family(nb, rules)
    if focus is not None:
        nb = replace(nb, focus=FocusThread(focus, started_on=nb.day))
        effects.append(FocusStarted(focus))
    return nb, effects


def _move_up_when_done(nb: Notebook, tmap: ThemeMap, rules: Rules) -> tuple[Notebook, list[Effect]]:
    """``nb`` moved up a level, with the change to report, when every theme of his level is done and a level is above
    it; the active themes are then filled."""
    up = above(nb.level)
    if up is None or not level_done(nb, tmap):
        return nb, []
    nb, effects = change_level(nb, tmap, up, rules)
    return fill_active(nb, tmap, rules), effects


def _close(nb: Notebook, req: ExerciseRequest, *, late: bool) -> tuple[Notebook, list[Effect]]:
    """``nb`` with ``req`` answered, and the day's completion to report. A late answer clears yesterday's request and
    shows he was here today, and never completes a day. An answer to today's request closes it; a planned one counts
    as answered, and completes the day when it is the one that finishes the planned set."""
    if late:
        return replace(nb, absent_days=0, today=replace(nb.today, late=None)), []
    today = replace(nb.today, open=None)
    if not req.planned:
        return replace(nb, today=today), []
    today = replace(today, answered=today.answered + 1)
    complete = today.answered + today.skipped == today.main_slots + today.side_slots
    return replace(nb, today=today), ([DayComplete(nb.day)] if complete else [])


def _next_in_run(nb: Notebook, tmap: ThemeMap, req: ExerciseRequest, rules: Rules) -> Notebook:
    """``nb`` with the next question open when the answered ``req`` belongs to a test-out or level-up check still
    under way; a test-out asks on its theme again. A level-up check left with nothing to ask ends as declined."""
    if req.purpose is Purpose.TEST_OUT and nb.test_out is not None:
        return _serve(nb, ExerciseRequest(nb.test_out.theme_id, Purpose.TEST_OUT, planned=False))[0]
    if req.purpose is Purpose.LEVEL_UP_CHECK and nb.level_up_check is not None:
        following = _level_up_check_request(nb, tmap)
        if following is None:
            return _up_declined(nb, rules)
        return _serve(nb, following)[0]
    return nb


def _serve(nb: Notebook, req: ExerciseRequest) -> tuple[Notebook, ExerciseRequest]:
    """``nb`` with ``req`` open, and ``req``."""
    return replace(nb, today=replace(nb.today, open=req)), req


def _tell_map_finished(nb: Notebook) -> tuple[Notebook, list[Effect]]:
    """``nb`` with the end of the map told, and that news to report, the first time no theme is left to learn: none
    in the plan, active, paused or a hole."""
    if nb.map_finished_told or any(p.state in _LEFT_TO_LEARN for p in nb.progress.values()):
        return nb, []
    return replace(nb, map_finished_told=True), [MapFinished()]
