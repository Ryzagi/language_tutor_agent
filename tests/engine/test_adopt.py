from dataclasses import replace

import pytest

from coach.engine.adopt import adopt_map, full, thin
from coach.engine.effects import LevelChanged
from coach.engine.levels import Level
from coach.engine.notebook import (
    Answer,
    ExerciseRequest,
    FocusThread,
    LevelUpCheck,
    Outcome,
    Purpose,
    SideKind,
    TagHit,
    TestOut,
    ThemeProgress,
    ThemeState,
    progress_of,
    with_progress,
)
from coach.engine.plan import active
from coach.engine.requests import KIND_FOR
from coach.engine.session import begin_day, new_notebook, next_request, record_answer, set_level
from coach.engine.slots import day_slots
from coach.engine.themes import Theme, build_map
from tests.fixtures.maps import tiny_map
from tests.fixtures.notebooks import plain_notebook

M = tiny_map()
PP, CO, UT, WISH = "b1-present-perfect", "b1-conditionals", "b1-used-to", "b2-wish"
GONE = "a2-comparatives"  # below B1; owns "more-better", the only tag of the family "comparatives"
GROWN = build_map([*M.themes.values(), Theme("a2-new", Level.A2, 4), Theme("b1-new", Level.B1, 6)], dict(M.families))


def without(*gone):
    """tiny_map less the themes ``gone`` (none is another theme's prerequisite) and the tags they owned."""
    themes = [theme for theme in M.themes.values() if theme.id not in gone]
    owned = {tag for theme in themes for tag in theme.tags}
    return build_map(themes, {tag: family for tag, family in M.families.items() if tag in owned})


def learner(**fields):
    """B1 at 3 a day on day 20, b1-present-perfect active, one active place free, every theme of tiny_map held."""
    nb = plain_notebook(Level.B1, M)
    nb = with_progress(nb, ThemeProgress(PP, ThemeState.ACTIVE, counter=8, main_answers=10, started_on=1))
    nb = replace(nb, **{"day": 20, "first_theme": PP, **fields})
    return replace(nb, today=day_slots(nb))


def today(nb, **fields):
    return replace(nb, today=replace(nb.today, **fields))


def test_a_notebook_holding_the_maps_theme_ids_comes_back_as_it_is():
    nb = learner()
    assert adopt_map(nb, M) is nb


def test_a_theme_the_map_gains_is_added_as_new_notebook_adds_it():
    nb = adopt_map(learner(), GROWN)
    fresh = new_notebook(Level.B1, GROWN)
    assert set(nb.progress) == set(GROWN.themes)
    assert (
        progress_of(nb, "a2-new") == progress_of(fresh, "a2-new") == ThemeProgress("a2-new", ThemeState.ASSUMED_KNOWN)
    )
    assert progress_of(nb, "b1-new") == progress_of(fresh, "b1-new") == ThemeProgress("b1-new", ThemeState.IN_PLAN)


def test_the_active_themes_are_filled_after_the_change():
    nb = with_progress(learner(), ThemeProgress(UT, ThemeState.ACTIVE, counter=3, main_answers=3, started_on=12))
    assert active(nb) == [PP, UT]
    assert active(adopt_map(nb, without(UT))) == [PP, CO]


OWNED = TagHit("more-better", "comparatives", GONE, PP, 15)  # a tag the removed theme owned
INSIDE = TagHit("ps-for-pp", "tense", PP, GONE, 16)  # a mistake made in an exercise of the removed theme
KEPT = TagHit("past-form", "tense", "a2-past-simple", PP, 17)


@pytest.mark.parametrize(
    "fields, read, expected",
    [
        ({"urgent_checks": ("a1-be", GONE)}, lambda nb: nb.urgent_checks, ("a1-be",)),
        ({"tag_hits": (OWNED, INSIDE, KEPT)}, lambda nb: nb.tag_hits, (KEPT,)),
        ({"tag_triggered_on": {GONE: 15, "a1-be": 16}}, lambda nb: dict(nb.tag_triggered_on), {"a1-be": 16}),
        (
            {"first_theme": GONE, "first_theme_ends_on": 21},
            lambda nb: (nb.first_theme, nb.first_theme_ends_on),
            (None, None),
        ),
        ({"focus": FocusThread("comparatives", started_on=15)}, lambda nb: nb.focus, None),
    ],
    ids=["urgent-check", "tag-hits", "tag-triggered-on", "first-theme", "focus-family"],
)
def test_each_reference_to_a_removed_theme_goes_with_it(fields, read, expected):
    nb = adopt_map(learner(**fields), without(GONE))
    assert GONE not in nb.progress
    assert read(nb) == expected


def test_an_open_planned_question_on_a_removed_theme_is_skipped_and_yesterdays_dropped():
    check = ExerciseRequest(GONE, Purpose.SPOT_CHECK, side_kind=SideKind.SPOT_CHECK)
    nb = today(learner(), served_main=2, served_side=1, answered=2, open=check, late=check)
    t = adopt_map(nb, without(GONE)).today
    assert (t.open, t.late, t.answered, t.skipped) == (None, None, 2, 1)  # 2 + 1 of 3: the day still completes


@pytest.mark.parametrize(
    "gone, run, after",
    [
        (UT, {"test_out": TestOut(UT, right=2)}, (None, None)),
        (WISH, {"level_up_check": LevelUpCheck(asked=2, right=1)}, (None, LevelUpCheck())),
    ],
    ids=["test-out", "level-up-check"],
)
def test_a_run_whose_question_is_on_a_removed_theme_ends_unused(gone, run, after):
    purpose = Purpose.TEST_OUT if "test_out" in run else Purpose.LEVEL_UP_CHECK
    nb = today(learner(**run), open=ExerciseRequest(gone, purpose, planned=False))
    nb = adopt_map(nb, without(gone))
    assert (nb.today.open, nb.today.skipped, nb.test_out, nb.level_up_check) == (None, 0, *after)


def test_extras_on_a_removed_theme_are_dropped():
    nb = today(learner(), extras_theme=UT, extras_left=2, extras_deferred=True, extras_avoid_kind="fill_gap")
    t = adopt_map(nb, without(UT)).today
    assert (t.extras_theme, t.extras_left, t.extras_deferred, t.extras_avoid_kind) == (None, 0, False, None)


def test_a_focus_question_on_a_family_the_map_lost_is_skipped():
    focus = ExerciseRequest("", Purpose.FOCUS, family="comparatives", side_kind=SideKind.FOCUS)
    nb = learner(focus=FocusThread("comparatives", started_on=15))
    nb = today(nb, served_main=2, served_side=1, answered=2, open=focus)
    nb = adopt_map(nb, without(GONE))
    assert (nb.focus, nb.today.open, nb.today.skipped) == (None, None, 1)


def test_a_focus_thread_on_a_family_the_map_renamed_goes_though_no_theme_did():
    renamed = build_map(M.themes.values(), {**M.families, "more-better": "degrees"})  # "comparatives" is gone
    nb = adopt_map(learner(focus=FocusThread("comparatives", started_on=15)), renamed)
    assert (nb.focus, set(nb.progress)) == (None, set(M.themes))


@pytest.mark.parametrize("tmap", [GROWN, without(UT)], ids=["grown", "shrunk"])
def test_an_adopted_notebook_runs_thirty_days_on_its_new_map(tmap):  # without adopt_map: KeyError on day 8
    nb = adopt_map(new_notebook(Level.B1, M), tmap)
    for _ in range(30):
        nb, _ = begin_day(nb, tmap)
        for _ in range(10):
            nb, req = next_request(nb, tmap)
            if req is None:
                break
            nb, _ = record_answer(nb, tmap, Answer(req.theme_id, KIND_FOR[req.purpose], Outcome.RIGHT))
    assert (nb.day, set(nb.progress)) == (31, set(tmap.themes))


def test_a_notebook_adopted_to_a_smaller_map_changes_level():  # without adopt_map: KeyError 'b1-used-to'
    shrunk = without(UT)
    _, effects = set_level(adopt_map(new_notebook(Level.B1, M), shrunk), shrunk, Level.B2)
    assert effects == [LevelChanged(Level.B1, Level.B2)]


# The short form a notebook is stored in


def test_the_short_form_leaves_out_what_the_map_alone_tells():
    nb = with_progress(learner(), ThemeProgress("a1-be", ThemeState.ASSUMED_KNOWN, entry_check=True))
    assert set(thin(nb, M).progress) == {PP, "a1-be"}
    assert replace(thin(nb, M), progress=nb.progress) == nb
    assert full(thin(nb, M), M) == nb
    assert full(nb, M) is nb


def test_a_theme_that_stands_otherwise_than_its_level_puts_it_is_kept():
    nb = with_progress(learner(), ThemeProgress("a1-be", ThemeState.IN_PLAN))  # below his level, and not yet known
    nb = with_progress(nb, ThemeProgress(WISH, ThemeState.ASSUMED_KNOWN))  # above it, and taken as known
    assert {"a1-be", WISH} <= set(thin(nb, M).progress)
    assert full(thin(nb, M), M) == nb


def test_a_theme_the_map_does_not_hold_stays_in_the_short_form():
    nb = learner()
    assert set(thin(nb, without(UT)).progress) == {PP, UT}
    assert thin(nb, build_map([], {})) == nb  # a language without a course: his notebook waits as it is


CHECK = ExerciseRequest(GONE, Purpose.SPOT_CHECK, side_kind=SideKind.SPOT_CHECK)


@pytest.mark.parametrize(
    "nb",
    [
        today(learner(), served_side=1, open=CHECK),
        today(learner(), late=CHECK),
        today(learner(), extras_theme=GONE, extras_left=2),
        learner(first_theme=GONE, first_theme_ends_on=21),
        learner(urgent_checks=("a1-be", GONE)),
        learner(tag_hits=(OWNED,)),
        learner(tag_hits=(INSIDE,)),
        learner(tag_triggered_on={GONE: 15}),
        learner(test_out=TestOut(GONE, right=1)),
    ],
    ids=[
        "open",
        "late",
        "extras",
        "first-theme",
        "urgent-check",
        "hit-owner",
        "hit-inside",
        "triggered-on",
        "test-out",
    ],
)
def test_a_theme_named_anywhere_stays_so_that_the_map_may_lose_it(nb):
    assert progress_of(nb, GONE) == ThemeProgress(GONE, ThemeState.ASSUMED_KNOWN)  # nothing else is known of it
    assert GONE in thin(nb, M).progress
    assert adopt_map(thin(nb, M), without(GONE)) == adopt_map(nb, without(GONE)) != nb


NEEDED = {prerequisite for theme in M.themes.values() for prerequisite in theme.prerequisites}
CHANGED = [M, GROWN, *(without(theme_id) for theme_id in M.themes if theme_id not in NEEDED)]


@pytest.mark.parametrize("level", [Level.A1, Level.B1])
def test_the_short_form_is_the_whole_notebook_on_every_day_and_on_any_changed_map(level):
    """Forty days with mistakes, at every step: put back it is the same, and so is what a load of another map makes of
    it, whichever theme that map lost."""
    nb = new_notebook(level, M)
    for n in range(40):
        nb, _ = begin_day(nb, M)
        for k in range(10):
            nb, req = next_request(nb, M)
            short = thin(nb, M)
            assert full(short, M) == nb
            for tmap in CHANGED:
                assert adopt_map(short, tmap) == adopt_map(nb, tmap)
            if req is None:
                break
            tags = sorted(M.families) if (n + k) % 4 == 0 else []
            outcome = Outcome.WRONG if tags else Outcome.RIGHT
            tag = tags[(n * 7 + k) % len(tags)] if tags else None
            # A focus question is on a family; the shell answers with the theme of the exercise it picked.
            theme_id = req.theme_id or M.owner(next(t for t, family in M.families.items() if family == req.family))
            nb, _ = record_answer(nb, M, Answer(theme_id, KIND_FOR[req.purpose], outcome, chosen_tag=tag))
