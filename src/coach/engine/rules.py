"""Every tunable number of the engine, with the spec's value as its default."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

QUESTIONS_PER_DAY = (1, 3, 5, 10)


def _read_only(values: dict[int, int]) -> Mapping[int, int]:
    """A dataclass field whose default is a read-only mapping of ``values``."""
    return field(default_factory=lambda: MappingProxyType(dict(values)))


@dataclass(frozen=True)
class Rules:
    pass_at: int = 15  # §11 Passing
    min_answer_days: int = 5  # §11 Passing
    extras_per_mistake: int = 2  # §11 A mistake costs two
    max_extras_per_day: int = 2  # §11
    test_out_length: int = 5  # §11 Test-out
    test_out_offer_after: int = 5  # §11 Test-out
    stuck_from_answer: int = 20  # §11 Stuck rule
    stuck_divisor: int = 4  # stuck when counter * stuck_divisor < answers
    review_gaps: tuple[int, ...] = (3, 7, 14, 30, 60, 120)  # §11 Reviews
    reopen_counter: int = 8  # §11 Reviews
    signal_window: int = 3  # §11 Reviews
    signal_fails_to_reopen: int = 2  # §11 Reviews
    tag_hits_for_trigger: int = 2  # §11 Mistakes that point at another theme
    tag_window_days: int = 14  # §11
    tag_memory_days: int = 30  # §9
    confirm_check_after_days: int = 30  # §9 Theme states
    active_themes: Mapping[int, int] = _read_only({1: 1, 3: 2, 5: 2, 10: 3})  # §11 What gets asked
    most_active: int = 2  # themes that ran out of exercises beside the others: at most this many times active_themes
    side_slots: Mapping[int, int] = _read_only({1: 0, 3: 1, 5: 2, 10: 3})  # §11
    side_days_at_one: tuple[int, ...] = (3, 6)  # §11
    first_theme_days: int = 7  # §9 The first theme
    overflow_one_at: int = 2  # §11 Review overflow
    overflow_two_at: int = 3  # §11 Review overflow
    overflow_slots_at_one: int = 1  # §11 Review overflow: main slots serving reviews from overflow_one_at
    overflow_slots_at_two: int = 2  # §11 Review overflow: main slots serving reviews from overflow_two_at
    catch_up_slots: int = 1  # §17 a returning learner: main slots serving reviews, in place of the overflow rule
    prereq_lookahead: int = 3  # §11 side-slot order
    spot_floor_window: int = 3  # §11 reservations
    focus_hits: int = 4  # §12 Focus thread
    focus_min_themes: int = 2  # §12
    focus_days: int = 14  # §12
    focus_every_days: int = 2  # §12
    focus_every_days_at_one: int = 7  # §11 reservations
    pattern_hits: int = 3  # §12 table
    contrast_from_answer: int = 6  # §11
    contrast_every: int = 3  # §11
    own_mistake_every: int = 4  # §15
    repeat_missed_after_days: int = 3  # a theme with nothing new left: an exercise he did not get right comes back
    repeat_right_after_days: int = 7  # and, once none of those is left, one he got right
    build_from_answer: int = 3  # the main answers in a theme after which he builds sentences he could only pick so far
    down_threshold: Mapping[int, int] = _read_only({1: 8, 3: 11, 5: 13, 10: 13})  # §13
    up_threshold: Mapping[int, int] = _read_only({1: 14, 3: 22, 5: 24, 10: 26})  # §13
    first_offer_day: int = 8  # §13 The moves
    quiet_days: int = 14  # §13
    absence_reset_days: int = 30  # §13
    level_up_check_length: int = 5  # §13
    level_up_check_pass: int = 3  # §13
    too_easy_every_days: int = 14  # §12
    placement_questions: int = 10  # §10
    placement_tie_margin: float = 0.6  # §10
    retake_every_days: int = 90  # §10 Retakes (used by the shell in plan 2)
    placement_prior_mean: float = 3.5  # §22 (middle of B1)
    placement_prior_sd: float = 2.0  # §22
    placement_declared_sd: float = 1.5  # spread of the starting belief when he declared a level
    placement_idk_rate: float = 0.5  # §22
    placement_slope: float = 1.3  # simulation model
    placement_options: int = 4  # §10
    freeze_every_days: int = 7  # §17
    max_freezes: int = 2  # §17
    one_more_max: int = 10  # §12
    return_after_missed_days: int = 7  # §17
    first_session_questions: int = 3  # §7 step 5: the first session, before he picks his questions a day
    fast_start_days: int = 7  # §7 step 6
    fast_start_questions: int = 3  # §7 step 6


RULES = Rules()
