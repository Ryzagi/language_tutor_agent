from dataclasses import replace

import pytest

from coach.engine.effects import DroppedThemeReview, ThemeReopened
from coach.engine.levels import Level
from coach.engine.notebook import (
    FocusThread,
    Origin,
    Outcome,
    TagHit,
    ThemeState,
    progress_of,
    with_progress,
)
from coach.engine.reviews import dropped_review
from coach.engine.tags import (
    family_hits,
    focus_family,
    note_hit,
    owner_trigger,
    pattern_due,
    top_tag,
)
from tests.fixtures.maps import tiny_map
from tests.fixtures.notebooks import plain_notebook

TMAP = tiny_map()
PAST_FORM_TWICE = ((3, "past-form", "b1-passive"), (9, "past-form", "b1-used-to"))


def hits(nb, *items):
    """items are (day, tag, in_theme); returns the notebook on the last item's day."""
    for day, tag, in_theme in items:
        nb = note_hit(replace(nb, day=day), TMAP, tag, in_theme)
    return nb


def fam(tag, days):
    """Hits of one tag on the given days, alternating between two exercise themes."""
    return [(d, tag, ("b1-passive", "b1-used-to")[i % 2]) for i, d in enumerate(days)]


def learner(theme_id, level=Level.B1, **changes):
    nb = plain_notebook(level, TMAP)
    return with_progress(nb, replace(progress_of(nb, theme_id), **changes))


def test_note_hit_records_owner_family_and_day():
    nb = note_hit(replace(plain_notebook(Level.B1, TMAP), day=5), TMAP, "past-form", "b1-passive")
    assert nb.tag_hits == (TagHit("past-form", "tense", "a2-past-simple", "b1-passive", 5),)


def test_note_hit_forgets_hits_after_30_days():  # §9 "the last 30 days"
    nb = plain_notebook(Level.B1, TMAP)
    kept = hits(nb, (1, "past-form", "b1-passive"), (30, "be-omitted", "b1-passive"))
    assert [h.day for h in kept.tag_hits] == [1, 30]
    gone = hits(nb, (1, "past-form", "b1-passive"), (31, "be-omitted", "b1-passive"))
    assert [h.day for h in gone.tag_hits] == [31]


def test_an_unknown_tag_is_ignored():
    nb = replace(plain_notebook(Level.B1, TMAP), day=5)
    assert note_hit(nb, TMAP, "no-such-tag", "b1-passive") == nb
    assert owner_trigger(nb, TMAP, "no-such-tag") == (nb, [])


def test_family_hits_count_a_family_over_the_last_14_days():
    nb = hits(
        plain_notebook(Level.B1, TMAP),
        (1, "past-form", "b1-passive"),
        (5, "ps-for-pp", "b1-passive"),
        (14, "be-omitted", "b1-passive"),
    )
    assert (family_hits(nb, "tense"), family_hits(nb, "be")) == (2, 1)
    assert family_hits(replace(nb, day=15), "tense") == 1


def test_the_pattern_line_comes_at_3_hits_of_a_family_in_14_days():  # §12 "Third time in two weeks"
    two = hits(plain_notebook(Level.B1, TMAP), (2, "past-form", "b1-passive"), (9, "ps-for-pp", "b1-used-to"))
    assert not pattern_due(two, "tense")
    assert pattern_due(hits(two, (15, "past-form", "b1-passive")), "tense")
    assert not pattern_due(hits(two, (16, "past-form", "b1-passive")), "tense")


# §11 "Mistakes that point at another theme", row 1
@pytest.mark.parametrize("state", [ThemeState.ASSUMED_KNOWN, ThemeState.CHECKED_ONCE, ThemeState.CHECKED])
def test_trigger_spot_checks_an_assumed_or_checked_theme(state):
    nb = hits(
        learner("a1-articles", state=state), (3, "article-omitted", "b1-passive"), (9, "article-omitted", "b1-used-to")
    )
    after, effects = owner_trigger(nb, TMAP, "article-omitted")
    assert (after.urgent_checks, effects) == (("a1-articles",), [])
    assert progress_of(after, "a1-articles").state is state
    assert after.tag_triggered_on["a1-articles"] == 9


# row 2
def test_trigger_on_a_repeating_theme_adds_one_failed_signal():
    nb = hits(
        learner("a2-past-simple", state=ThemeState.PASSED_REPEATING, counter=15, review_due=40, signals=(False, False)),
        *PAST_FORM_TWICE,
    )
    after, effects = owner_trigger(nb, TMAP, "past-form")
    p = progress_of(after, "a2-past-simple")
    assert (p.state, p.signals, p.review_due) == (ThemeState.PASSED_REPEATING, (False, False, True), 40)
    assert effects == []


def test_trigger_reopens_a_repeating_theme_at_2_failed_of_the_last_3():
    nb = hits(
        learner("a2-past-simple", state=ThemeState.PASSED_REPEATING, counter=15, review_due=40, signals=(False, True)),
        *PAST_FORM_TWICE,
    )
    after, effects = owner_trigger(nb, TMAP, "past-form")
    p = progress_of(after, "a2-past-simple")
    assert (p.state, p.origin, p.counter, p.signals) == (ThemeState.IN_PLAN, Origin.REOPENED, 8, ())
    assert effects == [ThemeReopened("a2-past-simple")]


# row 3
def test_trigger_on_a_dropped_theme_gives_one_review_the_next_day():
    nb = hits(learner("a2-past-simple", state=ThemeState.PASSED_DROPPED, counter=15), *PAST_FORM_TWICE)
    after, effects = owner_trigger(nb, TMAP, "past-form")
    p = progress_of(after, "a2-past-simple")
    assert (p.state, p.review_due) == (ThemeState.PASSED_DROPPED, 10)
    assert effects == [DroppedThemeReview("a2-past-simple")]


@pytest.mark.parametrize(
    "outcome, state, due, signals",
    [
        (Outcome.RIGHT, ThemeState.PASSED_DROPPED, None, ()),
        (Outcome.WRONG, ThemeState.PASSED_REPEATING, 13, (True,)),
    ],
)
def test_the_one_review_decides_whether_a_dropped_theme_repeats(outcome, state, due, signals):
    nb = hits(learner("a2-past-simple", state=ThemeState.PASSED_DROPPED, counter=15), *PAST_FORM_TWICE)
    after, _ = owner_trigger(nb, TMAP, "past-form")
    p = dropped_review(progress_of(after, "a2-past-simple"), outcome, 10)
    assert (p.state, p.review_due, p.signals) == (state, due, signals)


# row 4
@pytest.mark.parametrize(
    "state",
    [
        ThemeState.ACTIVE,
        ThemeState.PAUSED,
        ThemeState.SUSPECT,
        ThemeState.HOLE,
        ThemeState.IN_PLAN,
        ThemeState.PASSED_RETIRED,
    ],
)
def test_trigger_does_nothing_in_other_states(state):
    nb = hits(learner("a2-past-simple", state=state, counter=6, signals=(False, True)), *PAST_FORM_TWICE)
    after, effects = owner_trigger(nb, TMAP, "past-form")
    assert progress_of(after, "a2-past-simple") == progress_of(nb, "a2-past-simple")
    assert (after.urgent_checks, effects) == ((), [])
    assert after.tag_triggered_on["a2-past-simple"] == 9


def test_trigger_does_nothing_for_a_theme_above_his_level():
    # moved down from B1 to A2: his passed B1 theme is now above his level
    nb = learner(
        "b1-present-perfect",
        level=Level.A2,
        state=ThemeState.PASSED_REPEATING,
        counter=15,
        review_due=40,
        signals=(False, True),
    )
    nb = hits(nb, (3, "ps-for-pp", "a2-comparatives"), (9, "ps-for-pp", "a2-some-any"))
    after, effects = owner_trigger(nb, TMAP, "ps-for-pp")
    assert progress_of(after, "b1-present-perfect") == progress_of(nb, "b1-present-perfect")
    assert effects == []


def test_trigger_needs_two_hits_in_exercises_of_other_themes():
    nb = learner("a1-articles", state=ThemeState.CHECKED)
    one = hits(nb, (9, "article-omitted", "b1-passive"))
    assert owner_trigger(one, TMAP, "article-omitted") == (one, [])
    mixed = hits(nb, (3, "article-omitted", "a1-articles"), (9, "article-omitted", "b1-passive"))
    assert owner_trigger(mixed, TMAP, "article-omitted") == (mixed, [])


def test_trigger_needs_both_hits_within_14_days():
    nb = learner("a1-articles", state=ThemeState.CHECKED)
    apart = hits(nb, (1, "article-omitted", "b1-passive"), (15, "article-omitted", "b1-used-to"))
    assert owner_trigger(apart, TMAP, "article-omitted")[0].urgent_checks == ()
    close = hits(nb, (2, "article-omitted", "b1-passive"), (15, "article-omitted", "b1-used-to"))
    assert owner_trigger(close, TMAP, "article-omitted")[0].urgent_checks == ("a1-articles",)


def test_a_theme_is_triggered_at_most_once_in_14_days():
    nb = hits(
        learner("a1-articles", state=ThemeState.CHECKED_ONCE),
        (9, "article-omitted", "b1-passive"),
        (10, "article-omitted", "b1-used-to"),
    )
    nb, _ = owner_trigger(nb, TMAP, "article-omitted")
    assert (nb.urgent_checks, nb.tag_triggered_on["a1-articles"]) == (("a1-articles",), 10)
    nb = hits(
        replace(nb, urgent_checks=()),  # the check was served
        (22, "article-omitted", "b1-passive"),
        (23, "article-omitted", "b1-used-to"),
    )
    blocked, _ = owner_trigger(nb, TMAP, "article-omitted")
    assert blocked.urgent_checks == ()
    again, _ = owner_trigger(hits(blocked, (24, "article-omitted", "b1-passive")), TMAP, "article-omitted")
    assert (again.urgent_checks, again.tag_triggered_on["a1-articles"]) == (("a1-articles",), 24)


def test_focus_needs_four_hits_across_two_themes():  # §12 Focus thread
    nb = plain_notebook(Level.B1, TMAP)
    assert focus_family(hits(nb, *[(d, "past-form", "b1-passive") for d in (1, 2, 3, 4)])) is None
    assert focus_family(hits(nb, *fam("past-form", (1, 2, 3)))) is None
    four = hits(nb, *fam("past-form", (1, 2, 3, 4)))
    assert focus_family(four) == "tense"
    assert focus_family(replace(four, day=15)) is None  # the day-1 hit is out of the 14 days


def test_focus_takes_the_family_with_most_hits_then_the_latest():
    nb = plain_notebook(Level.B1, TMAP)
    more = hits(nb, *fam("past-form", (1, 2, 3, 4, 5)), *fam("be-omitted", (6, 7, 8, 9)))
    assert focus_family(more) == "tense"
    tied = hits(nb, *fam("past-form", (1, 2, 3, 4)), *fam("be-omitted", (5, 6, 7, 8)))
    assert focus_family(tied) == "be"


def test_no_new_focus_while_a_thread_runs():
    nb = replace(plain_notebook(Level.B1, TMAP), focus=FocusThread("be", started_on=1))
    nb = hits(nb, *fam("past-form", (11, 12, 13, 14)))
    assert focus_family(nb) is None
    assert focus_family(replace(nb, day=15)) == "tense"


def test_top_tag_is_the_most_frequent_then_the_latest():
    nb = plain_notebook(Level.B1, TMAP)
    assert top_tag(nb) is None
    nb = hits(nb, (1, "past-form", "b1-passive"), (2, "past-form", "b1-passive"), (3, "be-omitted", "b1-passive"))
    assert top_tag(nb) == "past-form"
    assert top_tag(hits(nb, (4, "be-omitted", "b1-passive"))) == "be-omitted"
