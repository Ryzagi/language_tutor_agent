"""Recording an answer and what it does to the notebook."""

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
    MapFinished,
    PatternNoticed,
    TestOutOffer,
    ThemeReopened,
    ThemeStuck,
)
from coach.engine.extras import extras_due, open_extras, take_extra
from coach.engine.level_change import change_level, level_done
from coach.engine.level_evidence import add_evidence, check_step, evidence_for, has_level_above
from coach.engine.levels import above
from coach.engine.notebook import (
    Answer,
    AnswerKind,
    ExerciseRequest,
    FocusThread,
    Notebook,
    Outcome,
    Purpose,
    SideKind,
    ThemeProgress,
    ThemeState,
    progress_of,
    with_progress,
)
from coach.engine.plan import _pass_theme, fill_active
from coach.engine.requests import KIND_FOR
from coach.engine.reviews import dropped_review, reopen, review, should_reopen
from coach.engine.rules import RULES, Rules
from coach.engine.runs import _end_run, _level_offer, _level_up_check_request, _serve, _unseen_above, _up_declined
from coach.engine.side import drop_urgent, remember_side
from coach.engine.stuck import is_stuck, pause_stuck
from coach.engine.tags import family_hits, focus_family, note_hit, owner_trigger, pattern_due
from coach.engine.themes import ThemeMap

_LEFT_TO_LEARN = frozenset({ThemeState.IN_PLAN, ThemeState.ACTIVE, ThemeState.PAUSED, ThemeState.HOLE})


def record_answer(nb: Notebook, tmap: ThemeMap, answer: Answer, rules: Rules = RULES) -> tuple[Notebook, list[Effect]]:
    """``nb`` after ``answer``, with the effects to report. An answer to today's question must match the open request,
    and closes it; a late one (``answer.late``) must match yesterday's kept request, counts for learning with today's
    day number, opens no extras and leaves today's set alone. An answer that names a serial must name that request's, so
    a redelivered or stale tap cannot answer a later question. Any other answer changes nothing: ``nb`` comes back as it
    is. An answer that pauses its theme as stuck earns no extras on it (founder default): the day's extras stay as they
    were before the answer, so the day's next miss earns them. A miss on a question he heard (``answer.heard``) is practice
    only: it may be a word he misheard and says nothing of the theme, which stays as it was, a review still due. After the answer has done its work on the theme, in this
    order: a side slot answered today is remembered, the mistake tag of a wrong option is noted, a finished level moves
    him up unless the answer has already moved him (one level move per answer), changed level evidence may bring an
    offer, the answer that finishes today's planned set completes the day, a test-out or level-up check still under way
    opens its next question, and the end of the map is told once."""
    req = nb.today.late if answer.late else nb.today.open
    if req is None or not _answers(answer, req):
        return nb, []
    before, counters, level = progress_of(nb, answer.theme_id), nb.counters, nb.level
    nb, effects = _learn(nb, tmap, answer, req, rules)
    nb, settled = _settle(nb, tmap, answer.theme_id, rules)
    nb, effects = _no_extras_when_stuck(nb, answer.theme_id, effects, settled)
    if not answer.late and req.side_kind is not None:
        nb = remember_side(nb, _remembered_side(req.side_kind, before), rules)
    nb, tagged = _note_mistake(nb, tmap, answer, rules)
    nb, moved = _move_up_when_done(nb, tmap, rules) if nb.level == level else (nb, [])
    nb, offered = _level_offer(nb, tmap, rules) if nb.counters != counters else (nb, [])
    nb, completed = _close(nb, req, late=answer.late)
    nb = _next_in_run(nb, tmap, req, rules)
    nb, finished = _tell_map_finished(nb)
    return nb, [*effects, *settled, *tagged, *moved, *offered, *completed, *finished]


def _answers(answer: Answer, req: ExerciseRequest) -> bool:
    """``answer`` is one to ``req``: of its kind, on its theme, and under its serial when it names one. A focus request
    names no theme, and its answer names the theme of the exercise the shell served."""
    if answer.serial is not None and answer.serial != req.serial:
        return False
    return KIND_FOR[req.purpose] is answer.kind and (req.purpose is Purpose.FOCUS or req.theme_id == answer.theme_id)


def _learn(
    nb: Notebook, tmap: ThemeMap, answer: Answer, req: ExerciseRequest, rules: Rules
) -> tuple[Notebook, list[Effect]]:
    """``nb`` after what ``answer`` to ``req`` does to its theme and to today, with the effects to report. A focus
    exercise changes no theme; no request takes a placement answer."""
    if answer.heard and answer.outcome is not Outcome.RIGHT:
        return _misheard(nb, answer, req), []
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


def _misheard(nb: Notebook, answer: Answer, req: ExerciseRequest) -> Notebook:
    """``nb`` after a miss on a question he heard: no theme changes, and an extra or a one-more question is used up."""
    if answer.kind is AnswerKind.EXTRA:
        return replace(nb, today=take_extra(nb.today))
    if answer.kind is AnswerKind.ONE_MORE or (answer.kind is AnswerKind.REVIEW and not req.planned):
        return replace(nb, today=replace(nb.today, one_more_used=nb.today.one_more_used + 1))
    return nb


def _main_answer(nb: Notebook, tmap: ThemeMap, answer: Answer, rules: Rules) -> tuple[Notebook, list[Effect]]:
    """``nb`` after a main or one-more answer, with the extras and the test-out offer to report. The theme counts it
    whatever its state: the counter, today as an answer day, the main answers, the answers since it started and the
    opening run. Either may bring the test-out offer, on a theme at or below his level only, so every offer can be
    taken (``session.can_test_out``). Only a main answer is level evidence and earns extras (unless it is late); a one
    more uses up one of the day's one-more questions."""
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
    offered = testout.offer_due(p, rules) and tmap.get(answer.theme_id).level <= nb.level
    offer: list[Effect] = [TestOutOffer(answer.theme_id)] if offered else []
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
    assert nb.test_out is not None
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
    assert nb.level_up_check is not None
    run, verdict = check_step(nb.level_up_check, answer.outcome, rules)
    if verdict is None:
        return replace(nb, level_up_check=run), []
    if verdict:
        up = above(nb.level)
        assert up is not None
        nb, effects = change_level(nb, tmap, up, rules)
        return fill_active(nb, tmap, rules), effects
    return _up_declined(nb, rules), []


def _open_extras(nb: Notebook, answer: Answer, rules: Rules) -> tuple[Notebook, list[Effect]]:
    """``nb`` with extras opened on the answer's theme, and the extras to report, when ``answer`` is the day's first
    missed main or review answer; a late answer opens none."""
    if answer.late or not extras_due(nb.today, answer.kind, answer.outcome):
        return nb, []
    today = open_extras(nb.today, answer.theme_id, answer.exercise_kind, rules)
    return replace(nb, today=today), [ExtrasDue(answer.theme_id)]


def _no_extras_when_stuck(
    nb: Notebook, theme_id: str, learned: list[Effect], settled: list[Effect]
) -> tuple[Notebook, list[Effect]]:
    """``nb`` and ``learned`` without the extras the answer opened on ``theme_id`` when ``settled`` paused that theme
    as stuck. Extras open only while none are set today (none left, none deferred), so clearing them puts the day back
    as it was before the answer; extras an earlier answer earned are left alone."""
    if ThemeStuck(theme_id) not in settled or ExtrasDue(theme_id) not in learned:
        return nb, learned
    today = replace(nb.today, extras_theme=None, extras_left=0, extras_avoid_kind=None)
    return replace(nb, today=today), [effect for effect in learned if effect != ExtrasDue(theme_id)]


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
    answer, "I don't know" and a miss on a question he heard record no tag."""
    tag = answer.chosen_tag
    if tag is None or answer.outcome is not Outcome.WRONG or answer.heard:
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
    """``nb`` moved up a level, with the change to report, when every theme of his level is done and the map goes on
    above it (``has_level_above``); the active themes are then filled."""
    up = above(nb.level)
    if up is None or not has_level_above(nb, tmap) or not level_done(nb, tmap):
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
    under way; a test-out asks on its theme again. A level-up check left with no unseen theme ends as declined; one
    whose unseen themes are all unservable today ends unused (``_end_run``), offered again."""
    if req.purpose is Purpose.TEST_OUT and nb.test_out is not None:
        return _serve(nb, ExerciseRequest(nb.test_out.theme_id, Purpose.TEST_OUT, planned=False))[0]
    if req.purpose is Purpose.LEVEL_UP_CHECK and nb.level_up_check is not None:
        following = _level_up_check_request(nb, tmap)
        if following is not None:
            return _serve(nb, following)[0]
        if _unseen_above(nb, tmap):
            return _end_run(nb, req)
        return _up_declined(nb, rules)
    return nb


def _tell_map_finished(nb: Notebook) -> tuple[Notebook, list[Effect]]:
    """``nb`` with the end of the map told, and that news to report, the first time no theme is left to learn: none
    in the plan, active, paused or a hole."""
    if nb.map_finished_told or any(p.state in _LEFT_TO_LEARN for p in nb.progress.values()):
        return nb, []
    return replace(nb, map_finished_told=True), [MapFinished()]
