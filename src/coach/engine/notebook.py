"""The learner's notebook: every theme's progress and the state of the day, plus the requests and answers."""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from enum import StrEnum
from types import MappingProxyType

from coach.engine.levels import Level


class ThemeState(StrEnum):
    ASSUMED_KNOWN = "assumed_known"
    CHECKED_ONCE = "checked_once"
    CHECKED = "checked"
    SUSPECT = "suspect"
    HOLE = "hole"
    IN_PLAN = "in_plan"
    ACTIVE = "active"
    PAUSED = "paused"
    PASSED_REPEATING = "passed_repeating"
    PASSED_DROPPED = "passed_dropped"
    PASSED_RETIRED = "passed_retired"


PASSED_STATES = frozenset({ThemeState.PASSED_REPEATING, ThemeState.PASSED_DROPPED, ThemeState.PASSED_RETIRED})
DONE_STATES = PASSED_STATES | {ThemeState.CHECKED, ThemeState.CHECKED_ONCE}


class Origin(StrEnum):  # why an active theme is in the plan
    LEVEL = "level"  # a theme of his level or above, met for the first time
    HOLE = "hole"  # a lower theme he failed two checks on
    REOPENED = "reopened"  # a passed theme reopened by failed signals


class AnswerKind(StrEnum):
    MAIN = "main"
    EXTRA = "extra"
    ONE_MORE = "one_more"
    REVIEW = "review"
    SPOT_CHECK = "spot_check"
    SECOND_CHECK = "second_check"
    FOCUS = "focus"
    TEST_OUT = "test_out"
    LEVEL_UP_CHECK = "level_up_check"
    PLACEMENT = "placement"


class Outcome(StrEnum):
    RIGHT = "right"
    WRONG = "wrong"
    DONT_KNOW = "dont_know"


class SideKind(StrEnum):
    SECOND_CHECK = "second_check"  # second check of a suspect theme
    URGENT_CHECK = "urgent_check"  # spot check asked for by the stuck rule or a tag trigger
    PREREQ_CHECK = "prereq_check"  # first spot check of a prerequisite
    REVIEW = "review"
    FOCUS = "focus"
    SPOT_CHECK = "spot_check"  # any other first spot check
    CONFIRM_CHECK = "confirm_check"  # turns checked once into checked


@dataclass(frozen=True)
class ThemeProgress:
    theme_id: str
    state: ThemeState
    origin: Origin = Origin.LEVEL
    counter: int = 0
    answer_days: frozenset[int] = frozenset()  # days with a main or one-more answer
    main_answers: int = 0  # main answers since the theme first became active
    opening_right: int = 0  # right main answers so far, counted only until the first miss
    opening_broken: bool = False  # a main answer has been missed
    answers_since_start: int = 0  # main answers and extras since it became active or came back from a pause
    started_on: int | None = None
    test_out_used: bool = False
    entry_check: bool = False  # needs one spot check before it may become active (set by a level change)
    paused_on: int | None = None
    resume_ready: bool = False  # another theme has passed since this one was paused
    paused_by_move_down: bool = False
    passed_on: int | None = None
    repeat_chosen: bool = False  # he tapped Repeat or Drop; until then the theme is treated as repeating
    review_step: int = 0  # index into Rules.review_gaps
    review_due: int | None = None
    last_review_on: int | None = None
    signals: tuple[bool, ...] = ()  # True = failed; newest last; at most Rules.signal_window
    checked_right_on: int | None = None
    checked_kind: str | None = None  # exercise kind of the first right spot check; the confirming check avoids it
    suspect_on: int | None = None


@dataclass(frozen=True)
class LevelCounters:
    down: int = 0
    up: int = 0
    down_quiet_until: int = 0  # the counters bring no move-down offer before this day
    up_quiet_until: int = 0
    too_easy_on: int | None = None  # last day he tapped "Too easy"


@dataclass(frozen=True)
class TagHit:
    tag: str
    family: str
    owner: str  # theme id that owns the tag
    in_theme: str
    day: int


@dataclass(frozen=True)
class FocusThread:
    family: str
    started_on: int
    last_slot_on: int | None = None


@dataclass(frozen=True)
class Streak:
    current: int = 0
    longest: int = 0
    freezes: int = 0


@dataclass(frozen=True)
class TestOut:
    __test__ = False  # not a dataclass field: stops pytest collecting the class in test modules
    theme_id: str
    right: int = 0


@dataclass(frozen=True)
class LevelUpCheck:
    asked: int = 0
    right: int = 0


class Purpose(StrEnum):
    MAIN = "main"
    REVIEW = "review"
    SPOT_CHECK = "spot_check"
    SECOND_CHECK = "second_check"
    FOCUS = "focus"
    EXTRA = "extra"
    ONE_MORE = "one_more"
    TEST_OUT = "test_out"
    LEVEL_UP_CHECK = "level_up_check"


@dataclass(frozen=True)
class ExerciseRequest:
    theme_id: str
    purpose: Purpose
    planned: bool = True  # counts toward the day's planned set
    contrast: bool = False
    prefer_tag: str | None = None  # one of his own recurring mistakes to include as a wrong option
    avoid_kind: str | None = None  # exercise kind not to use (extras differ from the missed exercise)
    show_rule_card: bool = False
    family: str | None = None  # mistake family, for Purpose.FOCUS
    side_kind: SideKind | None = None
    serial: int = field(default=0, compare=False)  # issued by the engine when it opens the request; equality ignores it


@dataclass(frozen=True)
class Answer:
    theme_id: str
    kind: AnswerKind
    outcome: Outcome
    chosen_tag: str | None = None  # specific tag of the wrong option he chose; None for right and "I don't know"
    exercise_kind: str | None = None
    late: bool = False  # the tapped question was served on an earlier day (the shell knows which)
    serial: int | None = None  # the serial of the question he tapped; None checks nothing
    heard: bool = False  # he built the sentence from its recording: a miss may be of his ear alone


@dataclass(frozen=True)
class DayState:
    main_slots: int = 0
    side_slots: int = 0
    overflow_slots: int = 0  # how many of the main slots serve overdue reviews today
    served_main: int = 0
    served_side: int = 0
    answered: int = 0  # planned questions answered today
    skipped: int = 0  # planned slots dropped because nothing could be served
    open: ExerciseRequest | None = None
    late: ExerciseRequest | None = None  # yesterday's planned request that was still open when the day changed
    extras_theme: str | None = None  # set by the first wrong main or review answer of the day
    extras_left: int = 0
    extras_deferred: bool = False
    extras_avoid_kind: str | None = None
    one_more_used: int = 0
    unservable: frozenset[str] = frozenset()  # skip_open's keys: a theme id, "family:<family>", "test-out:<theme id>"


@dataclass(frozen=True)
class Notebook:
    level: Level
    questions_per_day: int
    day: int = 1
    progress: Mapping[str, ThemeProgress] = field(default_factory=dict)  # read-only after construction
    counters: LevelCounters = LevelCounters()
    first_theme: str | None = None
    first_theme_ends_on: int | None = None  # last day of the first theme's period; None once it is over
    setting_since: int = 1  # day the questions-per-day setting took effect
    pending_questions_per_day: int | None = None  # applies from the next day
    fast_start_until: int | None = None  # last day of a fast start
    recent_side: tuple[SideKind, ...] = ()  # kinds of his last 3 side slots, newest last
    urgent_checks: tuple[str, ...] = ()  # theme ids to spot-check straight after second checks
    tag_hits: tuple[TagHit, ...] = ()  # last Rules.tag_memory_days days
    tag_triggered_on: Mapping[str, int] = field(default_factory=dict)  # owner theme id -> day it was last triggered
    focus: FocusThread | None = None
    streak: Streak = Streak()
    today: DayState = DayState()
    test_out: TestOut | None = None
    level_up_check: LevelUpCheck | None = None
    move_down_offered: bool = False
    paused: bool = False
    missed_days: int = 0  # consecutive finished days with no answer, not counting paused days
    absent_days: int = 0  # consecutive finished days with no answer, paused or not
    catching_up: bool = False  # back after 7 or more absent days (paused or not) and still has overdue reviews
    map_finished_told: bool = False
    serial: int = 0  # the last serial issued

    def __post_init__(self) -> None:
        object.__setattr__(self, "progress", MappingProxyType(dict(self.progress)))
        object.__setattr__(self, "tag_triggered_on", MappingProxyType(dict(self.tag_triggered_on)))


def progress_of(nb: Notebook, theme_id: str) -> ThemeProgress:
    """The progress of ``theme_id``; raises KeyError for a theme the notebook does not hold."""
    return nb.progress[theme_id]


def with_progress(nb: Notebook, p: ThemeProgress) -> Notebook:
    """A copy of ``nb`` with ``p`` as the progress of its theme."""
    return replace(nb, progress={**nb.progress, p.theme_id: p})
