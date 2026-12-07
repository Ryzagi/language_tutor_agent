"""Mistake tags: the hits he makes, the trigger that sends repeated mistakes back to the theme owning them, the
pattern line and the focus family."""

from collections import Counter
from collections.abc import Iterable
from dataclasses import replace

from coach.engine import reviews
from coach.engine.effects import DroppedThemeReview, Effect, ThemeReopened
from coach.engine.notebook import Notebook, TagHit, ThemeState, progress_of, with_progress
from coach.engine.rules import RULES, Rules
from coach.engine.themes import ThemeMap

_SPOT_CHECKED_STATES = frozenset({ThemeState.ASSUMED_KNOWN, ThemeState.CHECKED_ONCE, ThemeState.CHECKED})


def _within(nb: Notebook, day: int, days: int) -> bool:
    """``day`` is today or one of the ``days - 1`` days before."""
    return nb.day - day < days


def _recent(nb: Notebook, days: int) -> list[TagHit]:
    """His hits within ``days``, oldest first."""
    return [hit for hit in nb.tag_hits if _within(nb, hit.day, days)]


def _most_then_latest(keys: Iterable[str]) -> str | None:
    """The most frequent of ``keys``; on a tie, the one whose last occurrence comes later; None when there are none."""
    counts: Counter[str] = Counter()
    last: dict[str, int] = {}
    for index, key in enumerate(keys):
        counts[key] += 1
        last[key] = index
    return max(counts, key=lambda key: (counts[key], last[key]), default=None)


def note_hit(nb: Notebook, tmap: ThemeMap, tag: str, in_theme: str, rules: Rules = RULES) -> Notebook:
    """``nb`` with a hit of ``tag`` in an exercise of ``in_theme`` today, keeping only the hits within
    ``tag_memory_days``; an unknown tag is ignored."""
    owner = tmap.owner(tag)
    if owner is None:
        return nb
    family = tmap.family(tag)
    assert family is not None
    hit = TagHit(tag, family, owner, in_theme, nb.day)
    kept = tuple(h for h in (*nb.tag_hits, hit) if _within(nb, h.day, rules.tag_memory_days))
    return replace(nb, tag_hits=kept)


def family_hits(nb: Notebook, family: str, rules: Rules = RULES) -> int:
    """His hits of ``family`` within ``tag_window_days``, in exercises of any theme."""
    return sum(1 for hit in _recent(nb, rules.tag_window_days) if hit.family == family)


def pattern_due(nb: Notebook, family: str, rules: Rules = RULES) -> bool:
    """He has made a mistake of ``family`` at least ``pattern_hits`` times within ``tag_window_days``."""
    return family_hits(nb, family, rules) >= rules.pattern_hits


def _trigger_due(nb: Notebook, owner: str, rules: Rules) -> bool:
    """At least ``tag_hits_for_trigger`` hits of ``owner``'s tags in exercises of other themes within
    ``tag_window_days``, and ``owner`` not triggered within ``tag_window_days``."""
    elsewhere = sum(1 for hit in _recent(nb, rules.tag_window_days) if hit.owner == owner and hit.in_theme != owner)
    triggered_on = nb.tag_triggered_on.get(owner)
    return elsewhere >= rules.tag_hits_for_trigger and (
        triggered_on is None or not _within(nb, triggered_on, rules.tag_window_days)
    )


def owner_trigger(nb: Notebook, tmap: ThemeMap, tag: str, rules: Rules = RULES) -> tuple[Notebook, list[Effect]]:
    """``nb`` after a hit of ``tag``: when the trigger fires, the theme owning it is marked triggered today and, if it
    is not above his level, a theme taken as known gets an urgent spot check, a repeating theme a failed signal (and
    is reopened when that makes enough), and a dropped theme one review the next day. Other states are left as they
    are."""
    owner = tmap.owner(tag)
    if owner is None or not _trigger_due(nb, owner, rules):
        return nb, []
    nb = replace(nb, tag_triggered_on={**nb.tag_triggered_on, owner: nb.day})
    if tmap.get(owner).level > nb.level:
        return nb, []
    p = progress_of(nb, owner)
    if p.state in _SPOT_CHECKED_STATES:
        if owner in nb.urgent_checks:
            return nb, []
        return replace(nb, urgent_checks=(*nb.urgent_checks, owner)), []
    if p.state is ThemeState.PASSED_REPEATING:
        p = reviews.add_signal(p, True, rules)
        if reviews.should_reopen(p, rules):
            return with_progress(nb, reviews.reopen(p, rules)), [ThemeReopened(owner)]
        return with_progress(nb, p), []
    if p.state is ThemeState.PASSED_DROPPED:
        return with_progress(nb, replace(p, review_due=nb.day + 1)), [DroppedThemeReview(owner)]
    return nb, []


def focus_family(nb: Notebook, rules: Rules = RULES) -> str | None:
    """The family a focus thread should start on: None while a thread runs; otherwise, of the families with at least
    ``focus_hits`` hits within ``tag_window_days`` across at least ``focus_min_themes`` exercise themes, the one with
    the most hits, then the one hit latest."""
    if nb.focus is not None and _within(nb, nb.focus.started_on, rules.focus_days):
        return None
    recent = _recent(nb, rules.tag_window_days)
    counts = Counter(hit.family for hit in recent)
    themes: dict[str, set[str]] = {}
    for hit in recent:
        themes.setdefault(hit.family, set()).add(hit.in_theme)
    eligible = {
        family
        for family, count in counts.items()
        if count >= rules.focus_hits and len(themes[family]) >= rules.focus_min_themes
    }
    return _most_then_latest(hit.family for hit in recent if hit.family in eligible)


def top_tag(nb: Notebook) -> str | None:
    """His most frequent tag over all his kept hits, then the one hit latest; None with no hits."""
    return _most_then_latest(hit.tag for hit in nb.tag_hits)
