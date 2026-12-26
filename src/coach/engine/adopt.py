"""Adopting a changed theme map: a stored notebook brought in step with a map that gained or lost themes or a mistake
family. And the short form a notebook is stored in (``thin``), which leaves out what the map alone tells."""

from dataclasses import replace

from coach.engine.levels import Level
from coach.engine.notebook import DayState, ExerciseRequest, Notebook, Purpose, ThemeProgress, ThemeState
from coach.engine.plan import fill_active
from coach.engine.rules import RULES, Rules
from coach.engine.runs import _end_run
from coach.engine.themes import Theme, ThemeMap


def adopt_map(nb: Notebook, tmap: ThemeMap, rules: Rules = RULES) -> Notebook:
    """``nb`` holding exactly the themes of ``tmap``; ``nb`` itself when it already does and every family its focus
    thread and focus requests name is still in the map. A theme the map lost goes with every reference to it: an open
    request on it is closed (a planned one counts as skipped, a run ends unused, as ``skip_open`` does), and yesterday's
    request, the extras, the urgent check, the tag hits, the trigger day, a test-out and the first theme's period on it
    are dropped. A focus thread or focus request on a family the map lost goes too. A theme the map gained is added as
    ``new_notebook`` adds an unmarked theme. Then the active themes are filled. A theme whose level changed is not
    handled."""
    families = set(tmap.families.values())
    gone = set(nb.progress) - set(tmap.themes)

    def lost(req: ExerciseRequest | None) -> bool:
        """``req`` is on a theme the map lost, or is a focus request on a family it lost."""
        if req is None:
            return False
        return req.theme_id in gone or (req.purpose is Purpose.FOCUS and req.family not in families)

    focus_lost = nb.focus is not None and nb.focus.family not in families
    if set(nb.progress) == set(tmap.themes) and not (focus_lost or lost(nb.today.open) or lost(nb.today.late)):
        return nb
    req = nb.today.open
    if req is not None and lost(req):  # closed while its theme is held: _end_run reads a test-out's theme
        today = replace(nb.today, open=None)
        if req.planned:
            nb = replace(nb, today=replace(today, skipped=today.skipped + 1))
        else:
            nb = _end_run(replace(nb, today=today), req)
    if lost(nb.today.late):
        nb = replace(nb, today=replace(nb.today, late=None))
    if nb.today.extras_theme in gone:
        nb = replace(nb, today=_without_extras(nb.today))
    nb = replace(
        nb,
        progress={theme_id: p for theme_id, p in nb.progress.items() if theme_id not in gone},
        urgent_checks=tuple(theme_id for theme_id in nb.urgent_checks if theme_id not in gone),
        tag_hits=tuple(hit for hit in nb.tag_hits if hit.owner not in gone and hit.in_theme not in gone),
        tag_triggered_on={owner: day for owner, day in nb.tag_triggered_on.items() if owner not in gone},
        focus=None if focus_lost else nb.focus,
    )
    if nb.first_theme in gone:
        nb = replace(nb, first_theme=None, first_theme_ends_on=None)
    if nb.test_out is not None and nb.test_out.theme_id in gone:
        nb = replace(nb, test_out=None)
    return fill_active(full(nb, tmap), tmap, rules)


def thin(nb: Notebook, tmap: ThemeMap) -> Notebook:
    """``nb`` as it is stored: without the themes of ``tmap`` that stand as ``new_notebook`` adds an unmarked one at
    his level. Most of a course is such, and the notebook is read from the database on every tap. ``full`` puts them
    back. A theme that ``tmap`` does not hold stays, and so does one that ``nb`` names elsewhere, in an open question
    say: should the map lose it, ``adopt_map`` finds what to drop by the themes ``nb`` holds."""
    named = _named(nb)
    unmarked = {
        theme.id
        for theme in tmap.themes.values()
        if theme.id not in named and nb.progress.get(theme.id) == _unmarked(theme, nb.level)
    }
    return replace(nb, progress={theme_id: p for theme_id, p in nb.progress.items() if theme_id not in unmarked})


def _named(nb: Notebook) -> set[str | None]:
    """The themes ``nb`` refers to outside its progress: all that ``adopt_map`` drops with a theme the map lost."""
    requests = [req for req in (nb.today.open, nb.today.late) if req is not None]
    hits = [theme_id for hit in nb.tag_hits for theme_id in (hit.owner, hit.in_theme)]
    test_out = None if nb.test_out is None else nb.test_out.theme_id
    return {
        nb.first_theme,
        nb.today.extras_theme,
        test_out,
        *(req.theme_id for req in requests),
        *nb.urgent_checks,
        *hits,
        *nb.tag_triggered_on,
    }


def full(nb: Notebook, tmap: ThemeMap) -> Notebook:
    """``nb`` with every theme of ``tmap``: one it lacks is added as ``new_notebook`` adds an unmarked theme. ``nb``
    itself when it lacks none."""
    lacking = {theme.id: _unmarked(theme, nb.level) for theme in tmap.themes.values() if theme.id not in nb.progress}
    return replace(nb, progress={**nb.progress, **lacking}) if lacking else nb


def _unmarked(theme: Theme, level: Level) -> ThemeProgress:
    """A theme nothing is known of yet, in a notebook at ``level``."""
    return ThemeProgress(theme.id, ThemeState.ASSUMED_KNOWN if theme.level < level else ThemeState.IN_PLAN)


def _without_extras(t: DayState) -> DayState:
    """``t`` with no extras waiting."""
    return replace(t, extras_theme=None, extras_left=0, extras_deferred=False, extras_avoid_kind=None)
