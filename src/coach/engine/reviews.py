"""The review schedule of a passed theme, its signals, reopening, retiring, and dropping or keeping it."""

import bisect
from dataclasses import replace

from coach.engine.notebook import Origin, Outcome, ThemeProgress, ThemeState
from coach.engine.rules import RULES, Rules

_SCHEDULED_STATES = frozenset({ThemeState.PASSED_REPEATING, ThemeState.PASSED_DROPPED})


def start_reviews(p: ThemeProgress, day: int, rules: Rules = RULES) -> ThemeProgress:
    """``p`` passed on ``day``: repeating, first due after the first gap, with no signals yet, no entry check and no
    Repeat or Drop chosen, so every pass, by counter or by test-out, offers that choice once."""
    return replace(
        p,
        state=ThemeState.PASSED_REPEATING,
        passed_on=day,
        review_step=0,
        review_due=day + rules.review_gaps[0],
        last_review_on=day,
        signals=(),
        entry_check=False,
        repeat_chosen=False,
    )


def review(p: ThemeProgress, outcome: Outcome, day: int, rules: Rules = RULES) -> ThemeProgress:
    """``p`` after a review on ``day``. Right at the last gap retires it; any other right answer moves to the first
    gap longer than the days since the last review (at most the last gap), and always at least one gap on; not right
    goes back to the first gap. The answer is added as a signal; reopening is the caller's call (``should_reopen``)."""
    right = outcome is Outcome.RIGHT
    last_step = len(rules.review_gaps) - 1
    reviewed = replace(add_signal(p, not right, rules), last_review_on=day)
    if right and p.review_step == last_step:
        return replace(reviewed, state=ThemeState.PASSED_RETIRED, review_due=None)
    if right:
        assert p.last_review_on is not None
        gaps_passed = bisect.bisect_right(rules.review_gaps, day - p.last_review_on)
        step = max(p.review_step + 1, min(gaps_passed, last_step))
    else:
        step = 0
    return replace(reviewed, review_step=step, review_due=day + rules.review_gaps[step])


def add_signal(p: ThemeProgress, failed: bool, rules: Rules = RULES) -> ThemeProgress:
    """``p`` with one more signal (``True`` when failed), keeping only the newest ``signal_window``."""
    return replace(p, signals=(*p.signals, failed)[-rules.signal_window :])


def should_reopen(p: ThemeProgress, rules: Rules = RULES) -> bool:
    """At least ``signal_fails_to_reopen`` of the kept signals failed."""
    return sum(p.signals) >= rules.signal_fails_to_reopen


def reopen(p: ThemeProgress, rules: Rules = RULES) -> ThemeProgress:
    """``p`` back in the plan as a reopened theme: counter at ``reopen_counter``, signals and answers started again,
    no review due and no entry check."""
    return replace(
        p,
        state=ThemeState.IN_PLAN,
        origin=Origin.REOPENED,
        counter=rules.reopen_counter,
        signals=(),
        answers_since_start=0,
        review_due=None,
        entry_check=False,
    )


def days_overdue(p: ThemeProgress, day: int) -> int:
    """Days past the due review of a repeating theme, or of a dropped theme given one review; else 0."""
    if p.state not in _SCHEDULED_STATES or p.review_due is None:
        return 0
    return max(0, day - p.review_due)


def drop(p: ThemeProgress) -> ThemeProgress:
    """``p`` after he tapped Drop: no scheduled reviews."""
    return replace(p, state=ThemeState.PASSED_DROPPED, review_due=None, repeat_chosen=True)


def keep(p: ThemeProgress) -> ThemeProgress:
    """``p`` after he tapped Repeat: the schedule stays as it is."""
    return replace(p, repeat_chosen=True)


def dropped_review(p: ThemeProgress, outcome: Outcome, day: int, rules: Rules = RULES) -> ThemeProgress:
    """``p`` after the one review a dropped theme gets on ``day``: right keeps it dropped; not right repeats it from
    the first gap with one failed signal."""
    if outcome is Outcome.RIGHT:
        return replace(p, state=ThemeState.PASSED_DROPPED, review_due=None, last_review_on=day)
    return replace(
        p,
        state=ThemeState.PASSED_REPEATING,
        review_step=0,
        review_due=day + rules.review_gaps[0],
        last_review_on=day,
        signals=(True,),
    )
