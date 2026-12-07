"""What a side slot serves: second checks, the spot-check floor, urgent checks, focus slots, prerequisite checks,
reviews and the other spot checks, in that order of priority."""

from dataclasses import replace

from coach.engine.checks import confirm_ready, second_check_ready
from coach.engine.levels import Level
from coach.engine.notebook import Notebook, SideKind, ThemeProgress, ThemeState, progress_of
from coach.engine.plan import active, queue
from coach.engine.rules import RULES, Rules
from coach.engine.slots import effective_questions
from coach.engine.themes import Risk, Theme, ThemeMap

_Choice = tuple[SideKind, str]
_Entry = tuple[Theme, ThemeProgress]

_FIRST_SPOT_KINDS = frozenset({SideKind.URGENT_CHECK, SideKind.PREREQ_CHECK, SideKind.SPOT_CHECK})
_URGENT_STATES = frozenset({ThemeState.ASSUMED_KNOWN, ThemeState.CHECKED_ONCE, ThemeState.CHECKED})
_REVIEWED_STATES = frozenset({ThemeState.PASSED_REPEATING, ThemeState.PASSED_DROPPED})
_RISK_RANK = {Risk.HIGH: 0, Risk.MEDIUM: 1, Risk.LOW: 2}
_SIGN_UP_DAY = 1


def pick_side(nb: Notebook, tmap: ThemeMap, rules: Rules = RULES) -> tuple[SideKind, str] | None:
    """What the next side slot serves, as (kind, theme id), or (FOCUS, family) for a focus slot: the first candidate,
    in step order, whose key is not unservable today (the theme id, or ``family:`` and the family for a focus slot),
    or None when there is none. The steps: (1) second checks; (2) the floor, a first spot check reserved when the last
    side slots had none; (3) urgent checks; (4) a due focus slot; (5) first spot checks of prerequisites; (6) due
    reviews; (7) the other spot checks, first or confirming."""
    entries = [(theme, progress_of(nb, theme.id)) for level in Level for theme in tmap.at(level)]
    urgent = _urgent_checks(nb)
    prerequisites = _prerequisite_checks(nb, tmap, rules)
    spots = _spot_checks(entries, nb.day, rules)
    steps = (
        _second_checks(entries, nb.day),
        _floor(nb, [*urgent, *prerequisites, *spots], rules),
        urgent,
        _focus(nb, rules),
        prerequisites,
        _reviews(nb),
        spots,
    )
    return next((choice for step in steps for choice in step if _key(choice) not in nb.today.unservable), None)


def remember_side(nb: Notebook, kind: SideKind, rules: Rules = RULES) -> Notebook:
    """``nb`` after a side slot of ``kind`` was served: the kind joins the last ``spot_floor_window`` kinds, and a focus
    slot records today on the focus thread. Urgent checks stay; only ``drop_urgent`` removes one."""
    recent = (*nb.recent_side, kind)[-rules.spot_floor_window :]
    if kind is SideKind.FOCUS and nb.focus is not None:
        return replace(nb, recent_side=recent, focus=replace(nb.focus, last_slot_on=nb.day))
    return replace(nb, recent_side=recent)


def drop_urgent(nb: Notebook, theme_id: str) -> Notebook:
    """``nb`` with ``theme_id`` no longer among the urgent checks, however many times it was listed."""
    return replace(nb, urgent_checks=tuple(other for other in nb.urgent_checks if other != theme_id))


def _key(choice: _Choice) -> str:
    """The key ``skip_open`` makes unservable for the request ``choice`` opens."""
    kind, target = choice
    return f"family:{target}" if kind is SideKind.FOCUS else target


def _second_checks(entries: list[_Entry], day: int) -> list[_Choice]:
    """Step 1: suspect themes ready for their second check, the one suspect the longest first, then in map order. A
    placement mark records no day and was made on the sign-up day."""
    ready = sorted(
        (_SIGN_UP_DAY if p.suspect_on is None else p.suspect_on, theme.level, theme.order, theme.id)
        for theme, p in entries
        if second_check_ready(p, day)
    )
    return [(SideKind.SECOND_CHECK, theme_id) for *_, theme_id in ready]


def _floor(nb: Notebook, first_spot_steps: list[_Choice], rules: Rules) -> list[_Choice]:
    """Step 2: when none of the last ``spot_floor_window`` side slots was a first spot check, the candidates of steps 3,
    5 and 7 (``first_spot_steps``, in that order) whose theme is still assumed known. Empty when a recent slot was one,
    or when no theme is assumed known. The look-back reads kinds only."""
    if any(kind in _FIRST_SPOT_KINDS for kind in nb.recent_side[-rules.spot_floor_window :]):
        return []
    return [
        (kind, theme_id)
        for kind, theme_id in first_spot_steps
        if progress_of(nb, theme_id).state is ThemeState.ASSUMED_KNOWN
    ]


def _urgent_checks(nb: Notebook) -> list[_Choice]:
    """Step 3: the themes asked for urgently, in the order asked, that a spot check can still settle. An id the notebook
    does not hold is skipped."""
    return [
        (SideKind.URGENT_CHECK, theme_id)
        for theme_id in nb.urgent_checks
        if theme_id in nb.progress and nb.progress[theme_id].state in _URGENT_STATES
    ]


def _focus(nb: Notebook, rules: Rules) -> list[_Choice]:
    """Step 4: the focus thread's family while the thread runs, once its spacing has gone by since its last slot. The
    spacing is ``focus_every_days_at_one`` at one question a day, else ``focus_every_days``."""
    thread = nb.focus
    if thread is None or nb.day - thread.started_on >= rules.focus_days:
        return []
    one_a_day = effective_questions(nb, rules) == 1
    spacing = rules.focus_every_days_at_one if one_a_day else rules.focus_every_days
    if thread.last_slot_on is not None and nb.day - thread.last_slot_on < spacing:
        return []
    return [(SideKind.FOCUS, thread.family)]


def _prerequisite_checks(nb: Notebook, tmap: ThemeMap, rules: Rules) -> list[_Choice]:
    """Step 5: prerequisites still assumed known, first those of the active themes, then those of the next
    ``prereq_lookahead`` themes in the queue, each group in map order."""
    groups = (active(nb), queue(nb, tmap, rules)[: rules.prereq_lookahead])
    return [
        (SideKind.PREREQ_CHECK, prerequisite.id)
        for theme_ids in groups
        for prerequisite in _assumed_known_prerequisites(nb, tmap, theme_ids)
    ]


def _assumed_known_prerequisites(nb: Notebook, tmap: ThemeMap, theme_ids: list[str]) -> list[Theme]:
    """The prerequisites of ``theme_ids`` that are assumed known, in map order."""
    ids = {prerequisite for theme_id in theme_ids for prerequisite in tmap.get(theme_id).prerequisites}
    known = [tmap.get(theme_id) for theme_id in ids if progress_of(nb, theme_id).state is ThemeState.ASSUMED_KNOWN]
    return sorted(known, key=lambda theme: (theme.level, theme.order))


def _reviews(nb: Notebook) -> list[_Choice]:
    """Step 6: due reviews of repeating themes and of dropped themes given one review, due today or earlier, the
    earliest due first, then by id. An overflow review answered today is already due after today."""
    due = sorted(
        (p.review_due, p.theme_id)
        for p in nb.progress.values()
        if p.state in _REVIEWED_STATES and p.review_due is not None and p.review_due <= nb.day
    )
    return [(SideKind.REVIEW, theme_id) for _, theme_id in due]


def _spot_checks(entries: list[_Entry], day: int, rules: Rules) -> list[_Choice]:
    """Step 7: first spot checks of themes assumed known and confirming checks of themes ready for one, in one list."""
    first = [(theme, SideKind.SPOT_CHECK) for theme, p in entries if p.state is ThemeState.ASSUMED_KNOWN]
    confirming = [(theme, SideKind.CONFIRM_CHECK) for theme, p in entries if confirm_ready(p, day, rules)]
    ranked = sorted([*first, *confirming], key=lambda candidate: _spot_rank(candidate[0]))
    return [(kind, theme.id) for theme, kind in ranked]


def _spot_rank(theme: Theme) -> tuple[int, int, int]:
    """High risk first (by rank, not by the ``Risk`` string), then the highest level, the nearest his, then map order."""
    return _RISK_RANK[theme.risk], -theme.level, theme.order
