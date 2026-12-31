"""The session: the facade the bot calls to start a notebook, open each day, serve the day's questions, record his
answers and take his buttons and settings."""

from collections.abc import Mapping
from dataclasses import replace

from coach.engine import testout
from coach.engine.adopt import adopt_map  # noqa: F401 (re-exported)
from coach.engine.answers import record_answer  # noqa: F401 (re-exported)
from coach.engine.effects import Effect, LevelChanged, LevelUpCheckOffer, MoveDownOffer, StreakChanged
from coach.engine.extras import defer_extras
from coach.engine.level_change import can_move_down, change_level, level_done
from coach.engine.level_evidence import cleared, declined, too_easy_allowed, too_hard_allowed
from coach.engine.levels import Level, above, below
from coach.engine.notebook import (
    PASSED_STATES,
    DayState,
    ExerciseRequest,
    LevelUpCheck,
    Notebook,
    Purpose,
    SideKind,
    TestOut,
    ThemeProgress,
    ThemeState,
    progress_of,
    with_progress,
)
from coach.engine.plan import active, fill_active, pending_entry_check, shrink_active
from coach.engine.requests import main_request, next_main_theme, side_request
from coach.engine.reviews import drop, keep
from coach.engine.rules import QUESTIONS_PER_DAY, RULES, Rules
from coach.engine.runs import _end_run, _level_offer, _level_up_check_request, _serve, _unseen_above, _up_declined
from coach.engine.side import pick_side
from coach.engine.slots import day_slots, overdue_reviews
from coach.engine.streak import close_day
from coach.engine.tags import top_tag
from coach.engine.themes import ThemeMap

_SIGN_UP_DAY = 1
_DROPPED_OR_RETIRED = frozenset({ThemeState.PASSED_DROPPED, ThemeState.PASSED_RETIRED})


def new_notebook(
    level: Level,
    tmap: ThemeMap,
    *,
    marks: Mapping[str, ThemeState] | None = None,
    day: int = _SIGN_UP_DAY,
    rules: Rules = RULES,
) -> Notebook:
    """A notebook at ``level`` begun on ``day``, his sign-up day unless he adds a course later. Themes below it keep their placement mark from ``marks``, else are taken
    as known; themes at or above it are in the plan. The first theme of the lowest level from his up that has any
    themes is active, alone for its first week; with no such theme there is none. The day is the first session, of
    ``first_session_questions``."""
    marks = marks or {}
    progress = {
        theme.id: _placed(theme.id, marks.get(theme.id, ThemeState.ASSUMED_KNOWN), day)
        if theme.level < level
        else ThemeProgress(theme.id, ThemeState.IN_PLAN)
        for theme in tmap.themes.values()
    }
    nb = Notebook(level, rules.first_session_questions, day=day, progress=progress, setting_since=day)
    first = next((theme.id for at in Level if at >= level for theme in tmap.at(at)), None)
    if first is not None:
        nb = with_progress(nb, replace(progress_of(nb, first), state=ThemeState.ACTIVE, started_on=day))
        nb = replace(nb, first_theme=first, first_theme_ends_on=day - 1 + rules.first_theme_days)
    return replace(nb, today=day_slots(nb, rules))


def begin_day(
    nb: Notebook, tmap: ThemeMap, rules: Rules = RULES, *, done: bool = False, answered: bool = False
) -> tuple[Notebook, list[Effect]]:
    """``nb`` on the morning of the next day, with the streak change and the level offer to report, if any. The day
    that ends is closed: the streak, the missed and absent days, and yesterday's open request, kept one more day when
    it was planned. The new day is opened: old tag hits are forgotten, a new setting or the end of a fast start takes
    effect, the first theme's period ends once it is over, the active themes are filled, and the day gets its slots.
    ``done``: he finished the ending day's set in another course, so the day is completed whatever stands here;
    ``answered``: he answered something in another course, so the day is not missed."""
    nb, late, effects = _finish_day(nb, rules, done=done, answered=answered)
    nb = _open_day(nb, tmap, late, rules)
    nb, offers = _level_offer(nb, tmap, rules)
    return nb, [*effects, *offers]


def next_request(nb: Notebook, tmap: ThemeMap, rules: Rules = RULES) -> tuple[Notebook, ExerciseRequest | None]:
    """``nb`` with the next request of the planned set open, and that request; the open request again while one is
    open; None once the planned set is used up. Main slots come first, then side slots; a side slot with nothing to
    serve becomes a main slot, and a slot with nothing at all to serve is skipped. No slot asks on a key unservable
    today (``skip_open``): it passes over it, and is skipped when that leaves it nothing, so the day still completes."""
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
            return _serve(replace(nb, today=t), req)
        nb = replace(nb, today=replace(t, skipped=t.skipped + 1))  # nothing to serve: the target shrinks


def skip_open(nb: Notebook, tmap: ThemeMap, rules: Rules = RULES) -> Notebook:
    """``nb`` with its open request closed because the stock cannot serve it. Its key (its theme, or ``family:`` and
    the family for a focus request) is unservable for the rest of the day: no request on it is opened again until the
    next day. A test-out closes itself alone (``_test_out_key``): it takes no exercise he has seen, and practice on
    the theme does. A main question gives its slot back and the active themes are filled, so the next theme takes the place
    of one that ran out of exercises. Any other planned one counts as skipped and its slot stays used; an unplanned
    one leaves the planned set alone, and a skipped test-out or level-up check question ends that run without using it
    up (``_end_run``). A skipped extra drops the day's extras and nothing else: it asks for another kind of exercise
    than the one he missed, so its theme may have main questions left."""
    req = nb.today.open
    if req is None:
        return nb
    if req.purpose is Purpose.EXTRA:
        return replace(nb, today=replace(nb.today, open=None, extras_left=0))
    if req.purpose is Purpose.FOCUS:
        key = f"family:{req.family}"
    else:
        key = _test_out_key(req.theme_id) if req.purpose is Purpose.TEST_OUT else req.theme_id
    today = replace(nb.today, open=None, unservable=nb.today.unservable | {key})
    if req.planned and req.purpose is Purpose.MAIN:
        if today.served_side:  # side slots come last, so a main question served after one took a side slot
            today = replace(today, served_side=today.served_side - 1)
        else:
            today = replace(today, served_main=today.served_main - 1)
        return fill_active(replace(nb, today=today), tmap, rules)
    if req.planned:
        return replace(nb, today=replace(today, skipped=today.skipped + 1))
    return _end_run(replace(nb, today=today), req)


def ask_anew(nb: Notebook) -> tuple[Notebook, ExerciseRequest | None]:
    """``nb`` with its open request open again under the next serial, and that request: the exercise it was given is not
    to be shown, and it waits for another. None while no question is open."""
    return (nb, None) if nb.today.open is None else _serve(nb, nb.today.open)


def extras_now(nb: Notebook) -> tuple[Notebook, ExerciseRequest | None]:
    """``nb`` with the next of today's extras open, and that request, served outside the planned set; None while a
    question is open or when no extras are left. The answer, not this, uses the extra up. On a theme unservable today
    (``skip_open``) the extras left are dropped and None comes back; the theme stays set, so no later miss earns
    extras again that day."""
    t = nb.today
    if t.open is not None or t.extras_left == 0:
        return nb, None
    assert t.extras_theme is not None
    if t.extras_theme in t.unservable:
        return replace(nb, today=replace(t, extras_left=0)), None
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
    from a planned slot, which checks its prerequisites first and counts as level evidence. A theme unservable today
    (``skip_open``) is left out of both. None while a question is open, once ``one_more_max`` are used today, or with
    nothing to serve. The answer, not this, uses one up."""
    t = nb.today
    if t.open is not None or t.one_more_used >= rules.one_more_max:
        return nb, None
    overdue = [theme_id for theme_id in overdue_reviews(nb) if theme_id not in t.unservable]
    if overdue:
        return _serve(nb, ExerciseRequest(overdue[0], Purpose.REVIEW, planned=False))
    eligible = [
        theme_id
        for theme_id in active(nb)
        if theme_id not in t.unservable and progress_of(nb, theme_id).main_answers > 0
    ]
    if not eligible:
        return nb, None
    theme_id = eligible[(nb.day + t.served_main + t.one_more_used) % len(eligible)]
    return _serve(nb, replace(main_request(nb, tmap, theme_id, rules), purpose=Purpose.ONE_MORE, planned=False))


def set_used_up(nb: Notebook) -> bool:
    """Every slot of today's planned set has been served or skipped."""
    t = nb.today
    return t.served_main + t.served_side >= t.main_slots + t.side_slots


def can_one_more(nb: Notebook, tmap: ThemeMap, rules: Rules = RULES) -> bool:
    """A "one more" question is what comes next for him: no question is open, the planned set is used up, no extras
    are owed, and ``one_more`` has a question to open."""
    t = nb.today
    return t.open is None and set_used_up(nb) and t.extras_left == 0 and one_more(nb, tmap, rules)[1] is not None


def day_completed(nb: Notebook) -> bool:
    """Today's planned set is finished, every slot of it answered or skipped: the day counts for the streak when it
    closes."""
    t = nb.today
    return t.answered + t.skipped >= t.main_slots + t.side_slots


def can_test_out(nb: Notebook, tmap: ThemeMap, theme_id: str) -> bool:
    """``theme_id`` may be tested out now ("I know this"): the theme allows it (``testout.allowed``), its level is not
    above his, and it is not unservable today (``skip_open``). False for a theme above his level, which he may reach
    in his plan once his own level's themes are taken. Raises KeyError for an unknown theme."""
    return (
        testout.allowed(progress_of(nb, theme_id))
        and tmap.get(theme_id).level <= nb.level
        and not {theme_id, _test_out_key(theme_id)} & nb.today.unservable
    )


def start_test_out(
    nb: Notebook, tmap: ThemeMap, theme_id: str, rules: Rules = RULES
) -> tuple[Notebook, ExerciseRequest | None]:
    """``nb`` with a test-out of ``theme_id`` under way, its one attempt used and its first question open, and that
    request, served outside the planned set. None, with ``nb`` itself, while a question is open or when the theme may
    not be tested out now (``can_test_out``). ``rules`` is not used."""
    if nb.today.open is not None or not can_test_out(nb, tmap, theme_id):
        return nb, None
    p = progress_of(nb, theme_id)
    nb = replace(with_progress(nb, replace(p, test_out_used=True)), test_out=TestOut(theme_id))
    return _serve(nb, ExerciseRequest(theme_id, Purpose.TEST_OUT, planned=False))


def too_hard(nb: Notebook, tmap: ThemeMap, rules: Rules = RULES) -> tuple[Notebook, list[Effect]]:
    """``nb`` with the move down offered, and the offer to report, on any day, quiet period or not. ``nb`` itself and
    no effect exactly when the button does not show (``too_hard_allowed``): at A0, when every theme of the level below
    is done, or while the offer already stands (an old or doubled tap). ``rules`` is not used."""
    if not too_hard_allowed(nb, tmap):
        return nb, []
    down = below(nb.level)
    assert down is not None
    return replace(nb, move_down_offered=True), [MoveDownOffer(down)]


def too_easy(nb: Notebook, tmap: ThemeMap, rules: Rules = RULES) -> tuple[Notebook, list[Effect]]:
    """``nb`` with a level-up check offered and the tap noted, and the offer to report. ``nb`` itself and no effect
    exactly when the button does not show (``too_easy_allowed``): at C1 and above, at the map's last level, within
    ``too_easy_every_days`` of the last tap, or while a level-up check is offered or under way, which is never restarted
    and leaves the tap unused."""
    if not too_easy_allowed(nb, tmap, rules):
        return nb, []
    nb = replace(nb, counters=replace(nb.counters, too_easy_on=nb.day), level_up_check=LevelUpCheck())
    up = above(nb.level)
    assert up is not None
    return nb, [LevelUpCheckOffer(up)]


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
    down = below(nb.level)
    assert down is not None
    nb, effects = change_level(nb, tmap, down, rules)
    return replace(fill_active(nb, tmap, rules), move_down_offered=False), effects


def answer_level_up_offer(
    nb: Notebook, tmap: ThemeMap, accept: bool, rules: Rules = RULES
) -> tuple[Notebook, ExerciseRequest | None]:
    """``nb`` after he answered the level-up check offer, and the check's first question, served outside the planned
    set. Declining ends the check and quiets the Up counter for ``quiet_days``, serving nothing. Accepting opens the
    check's first question; with nothing in the level above to ask, it counts as declining. ``nb`` itself comes back
    with no check offered (an old tap), on declining while the check's question is open, on accepting while any
    question is open, and on accepting when the level above still has unseen themes but each is unservable today
    (``skip_open``): the offer stands."""
    if nb.level_up_check is None:
        return nb, None
    if not accept:
        if nb.today.open is not None and nb.today.open.purpose is Purpose.LEVEL_UP_CHECK:
            return nb, None
        return _up_declined(nb, rules), None
    if nb.today.open is not None:
        return nb, None
    req = _level_up_check_request(nb, tmap)
    if req is not None:
        return _serve(nb, req)
    if _unseen_above(nb, tmap):
        return nb, None
    return _up_declined(nb, rules), None


def after_pass(nb: Notebook, theme_id: str, repeat: bool) -> Notebook:
    """``nb`` after he tapped Repeat (``repeat``) or Drop on the passed theme ``theme_id``; ``nb`` itself unless the
    theme is repeating with no choice made since its last pass, so each pass takes one choice and an old button on a
    theme since chosen, reopened, dropped, retired or repeating again after a failed review does nothing."""
    p = progress_of(nb, theme_id)
    if p.state is not ThemeState.PASSED_REPEATING or p.repeat_chosen:
        return nb
    return with_progress(nb, keep(p) if repeat else drop(p))


def set_repeat(nb: Notebook, theme_id: str, repeat: bool, rules: Rules = RULES) -> Notebook:
    """``nb`` after he chose Repeat (``repeat``) or Drop for the finished theme ``theme_id`` in his profile, whether or
    not he answered its pass message; the choice is recorded either way. Repeat on a dropped theme starts its reviews
    again from the first gap, counted from today; Drop on a repeating theme drops it (``reviews.drop``). ``nb`` itself
    on a theme neither repeating nor dropped, and when the choice changes nothing."""
    p = progress_of(nb, theme_id)
    if p.state is ThemeState.PASSED_DROPPED and repeat:
        new = replace(
            p,
            state=ThemeState.PASSED_REPEATING,
            review_step=0,
            review_due=nb.day + rules.review_gaps[0],
            last_review_on=nb.day,
            repeat_chosen=True,
        )
    elif p.state is ThemeState.PASSED_REPEATING:
        new = keep(p) if repeat else drop(p)
    elif p.state is ThemeState.PASSED_DROPPED:
        new = keep(p)
    else:
        return nb
    return nb if new == p else with_progress(nb, new)


def set_questions(nb: Notebook, n: int, *, fast_start: bool = False, rules: Rules = RULES) -> Notebook:
    """``nb`` with ``n`` questions a day chosen, taking effect the next day; raises ValueError unless ``n`` is one of
    ``QUESTIONS_PER_DAY``. One a day with a ``fast_start`` chosen in his first ``fast_start_days``, while the setting
    he started with is in force and nothing but one a day is pending, takes effect at once, running at
    ``fast_start_questions`` until the last of those days (spec §7). Such a ``fast_start`` after another setting (one
    in force since a later day, or another number pending) returns ``nb`` itself, so an old onboarding tap cannot
    override it; after his first week ``fast_start`` is ignored, so an old button cannot start another such week."""
    if n not in QUESTIONS_PER_DAY:
        raise ValueError(f"questions per day must be one of {QUESTIONS_PER_DAY}, not {n}")
    unchanged_since_start = nb.setting_since == 1 and nb.pending_questions_per_day in (None, 1)
    if fast_start and n == 1 and not unchanged_since_start:
        return nb
    if fast_start and n == 1 and nb.day <= rules.fast_start_days:
        return replace(nb, questions_per_day=1, pending_questions_per_day=None, fast_start_until=rules.fast_start_days)
    return replace(nb, pending_questions_per_day=n)


def setting_starts_today(nb: Notebook) -> bool:
    """Whether a number of questions chosen now is today's already (``start_setting_today``): today's planned set has
    not begun, with nothing of it served, answered or skipped, no question open and nothing owed or used of the day;
    and today is not day 1, which is the first session's."""
    t = nb.today
    untouched = DayState(main_slots=t.main_slots, side_slots=t.side_slots, overflow_slots=t.overflow_slots, late=t.late)
    return nb.day > 1 and t == untouched


def start_setting_today(nb: Notebook, tmap: ThemeMap, rules: Rules = RULES) -> Notebook:
    """``nb`` with the number of questions he has just chosen in force today already, when ``setting_starts_today``:
    a number changed before the day's questions were sent is that day's number (founder, 2026-12-24). Today is then
    planned as its morning would have planned it with that number pending: a fast start under way ends, the active
    themes shrink or fill, and the day gets its slots anew; yesterday's request he may still answer stays. ``nb``
    itself when nothing is pending or today has begun: the number then waits for the next day."""
    if nb.pending_questions_per_day is None or not setting_starts_today(nb):
        return nb
    late = nb.today.late
    nb = fill_active(_take_setting(nb, nb.day, rules), tmap, rules)
    return replace(nb, today=replace(day_slots(nb, rules), late=late))


def set_paused(nb: Notebook, paused: bool) -> Notebook:
    """``nb`` paused, or no longer paused."""
    return replace(nb, paused=paused)


def can_set_level(nb: Notebook, tmap: ThemeMap, level: Level) -> bool:
    """He may set ``level`` by hand in his profile (spec §17): it is not his own, it is at most C1 and not above
    the last level of the map, and it is not done (``level_done``), since a finished level would move him on again at
    his next answer. A level with no themes is never done."""
    highest = tmap.highest()
    if highest is None or level > min(highest, Level.C1):
        return False
    return level != nb.level and not level_done(replace(nb, level=level), tmap)


def set_level(nb: Notebook, tmap: ThemeMap, level: Level, rules: Rules = RULES) -> tuple[Notebook, list[Effect]]:
    """``nb`` at the ``level`` he set by hand in his profile (spec §17), with the one change to report. He moves there
    a level at a time, each move the usual level change (``change_level``), so no level between is skipped; then the
    active themes are filled and any move-down offer is closed. Raises ValueError above C1; ``nb`` itself and no
    effect at any other level he may not set (``can_set_level``): his own, a finished one or one above the map."""
    if level > Level.C1:
        raise ValueError(f"a level set by hand goes up to C1, not {level.label}")
    if not can_set_level(nb, tmap, level):
        return nb, []
    old = nb.level
    step = above if level > old else below
    while nb.level != level:
        next_level = step(nb.level)
        assert next_level is not None
        nb, _ = change_level(nb, tmap, next_level, rules)
    return replace(fill_active(nb, tmap, rules), move_down_offered=False), [LevelChanged(old, level)]


def _test_out_key(theme_id: str) -> str:
    """The key ``skip_open`` makes unservable when the stock has no question for a test-out of ``theme_id``."""
    return f"test-out:{theme_id}"


def _placed(theme_id: str, state: ThemeState, day: int) -> ThemeProgress:
    """The progress of a theme below his level that placement left in ``state``, a mark made on ``day``."""
    return ThemeProgress(
        theme_id,
        state,
        checked_right_on=day if state is ThemeState.CHECKED_ONCE else None,
        suspect_on=day if state is ThemeState.SUSPECT else None,
    )


def _finish_day(
    nb: Notebook, rules: Rules, *, done: bool = False, answered: bool = False
) -> tuple[Notebook, ExerciseRequest | None, list[Effect]]:
    """``nb`` with its day closed, the planned request still open (kept for a late answer), and the streak change. A
    day with no answer adds a missed day unless he is paused, and an absent day either way; ``absence_reset_days``
    absent days clear the level counters. A day the stock could not serve at all (every planned slot skipped, nothing
    answered) is neither missed nor absent: both counts and the level counters stay as they were. An unplanned open
    request is dropped and its run ends unused. A day ``done`` in another course is completed, and one with
    anything ``answered`` there is not silent."""
    t = nb.today
    completed = done or day_completed(nb)
    streak, used, broken = close_day(nb.streak, completed=completed, day=nb.day, paused=nb.paused, rules=rules)
    effects: list[Effect] = [StreakChanged(streak.current, used, broken)] if streak != nb.streak else []
    nb = replace(nb, streak=streak)
    silent = t.answered == 0 and not done and not answered
    unserved = silent and t.skipped >= t.main_slots + t.side_slots
    if not unserved:
        absent = nb.absent_days + 1 if silent else 0
        nb = replace(
            nb,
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
    nb = replace(nb, today=replace(nb.today, unservable=frozenset()))  # before the active themes are filled below
    if nb.pending_questions_per_day is not None:
        nb = _take_setting(nb, day, rules)
    if nb.fast_start_until is not None and day > nb.fast_start_until:
        nb = shrink_active(replace(nb, fast_start_until=None, setting_since=day), rules)
    if nb.first_theme_ends_on is not None and day > nb.first_theme_ends_on:
        nb = replace(nb, first_theme_ends_on=None)
    nb = fill_active(nb, tmap, rules)
    returning = nb.catching_up or nb.absent_days >= rules.return_after_missed_days  # paused days count: he was away
    nb = replace(nb, catching_up=returning and bool(overdue_reviews(nb)))
    return replace(nb, today=replace(day_slots(nb, rules), late=late))


def _take_setting(nb: Notebook, day: int, rules: Rules) -> Notebook:
    """``nb`` with its pending number of questions in force since ``day``. A new setting also ends a fast start under
    way, and the active themes shrink to what it allows."""
    assert nb.pending_questions_per_day is not None, "only a pending setting is taken"
    nb = replace(
        nb,
        questions_per_day=nb.pending_questions_per_day,
        pending_questions_per_day=None,
        setting_since=day,
        fast_start_until=None,
    )
    return shrink_active(nb, rules)


def _main_slot(nb: Notebook, tmap: ThemeMap, *, overflow: bool, rules: Rules = RULES) -> ExerciseRequest | None:
    """The request for a main slot: a pending entry check; else, in an ``overflow`` slot, the most overdue review;
    else the next active theme in turn, after a spot check of its first prerequisite still taken as known; else, with
    no active theme, the map-finished order. A theme unservable today is passed over. None when there is nothing to
    serve, also when there are active themes but none is servable today."""
    unservable = nb.today.unservable
    entry = pending_entry_check(nb, tmap, rules)
    if entry is not None and entry not in unservable:
        return ExerciseRequest(entry, Purpose.SPOT_CHECK)
    if overflow and (overdue := [theme_id for theme_id in overdue_reviews(nb) if theme_id not in unservable]):
        return ExerciseRequest(overdue[0], Purpose.REVIEW)
    theme_id = next_main_theme(nb)
    if theme_id is None:
        return None if active(nb) else _map_finished(nb, tmap)
    unchecked = _unchecked_prerequisite(nb, tmap, theme_id)
    if unchecked is not None:
        return side_request(SideKind.PREREQ_CHECK, unchecked)
    return main_request(nb, tmap, theme_id, rules)


def _unchecked_prerequisite(nb: Notebook, tmap: ThemeMap, theme_id: str) -> str | None:
    """The first prerequisite of ``theme_id`` still taken as known, while the theme has had no main answer; the first
    theme is exempt (spec §11). A prerequisite unservable today is passed over: with none left the theme starts on its
    own main question, and a later side slot still checks the prerequisite."""
    if theme_id == nb.first_theme or progress_of(nb, theme_id).main_answers != 0:
        return None
    prerequisites = tmap.get(theme_id).prerequisites
    return next(
        (
            pid
            for pid in prerequisites
            if pid not in nb.today.unservable and progress_of(nb, pid).state is ThemeState.ASSUMED_KNOWN
        ),
        None,
    )


def _map_finished(nb: Notebook, tmap: ThemeMap) -> ExerciseRequest | None:
    """A review for a main slot with no active theme (spec §11): the repeating theme due first, brought forward; else
    the passed theme owning his most frequent mistake tag; else the dropped and retired themes in turn, the highest
    level first, then in map order. A theme unservable today is left out of all three. None when no theme has passed,
    or none that has is servable today."""
    unservable = nb.today.unservable
    due_first = min(
        (
            (p.review_due, p.theme_id)
            for p in nb.progress.values()
            if p.state is ThemeState.PASSED_REPEATING and p.theme_id not in unservable
        ),
        default=None,
    )
    if due_first is not None:
        return ExerciseRequest(due_first[1], Purpose.REVIEW)
    tag = top_tag(nb)
    owner = tmap.owner(tag) if tag is not None else None
    if owner is not None and owner not in unservable and progress_of(nb, owner).state in PASSED_STATES:
        return ExerciseRequest(owner, Purpose.REVIEW)
    top_down = [
        theme.id
        for level in reversed(Level)
        for theme in tmap.at(level)
        if theme.id not in unservable and progress_of(nb, theme.id).state in _DROPPED_OR_RETIRED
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
