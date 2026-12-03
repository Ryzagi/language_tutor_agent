"""One procedure for every level change: a move down, a move up after a level-up check, or a finished level."""

from dataclasses import replace

from coach.engine.effects import Effect, LevelChanged
from coach.engine.level_evidence import cleared
from coach.engine.levels import Level, below
from coach.engine.notebook import DONE_STATES, Notebook, Purpose, ThemeProgress, ThemeState, progress_of, with_progress
from coach.engine.rules import RULES, Rules
from coach.engine.themes import ThemeMap

_CANCELLED_PURPOSES = frozenset({Purpose.TEST_OUT, Purpose.LEVEL_UP_CHECK, Purpose.EXTRA})


def level_done(nb: Notebook, tmap: ThemeMap) -> bool:
    """Every theme of his level is done; a level with no themes never is."""
    themes = tmap.at(nb.level)
    return bool(themes) and all(progress_of(nb, theme.id).state in DONE_STATES for theme in themes)


def can_move_down(nb: Notebook, tmap: ThemeMap) -> bool:
    """A level is below his and it is not done. A move into a done level would give him new themes of his old level and
    move him back up on his next answer; a level with no themes is never done, so a move into one stays allowed."""
    lower = below(nb.level)
    return lower is not None and not level_done(replace(nb, level=lower), tmap)


def change_level(nb: Notebook, tmap: ThemeMap, new: Level, rules: Rules = RULES) -> tuple[Notebook, list[Effect]]:
    """``nb`` moved one level, to ``new``: a test-out or level-up check under way is cancelled (the test-out may be
    tried again), with its open request and any extras still owed today; the offers and counters start afresh; active
    themes left behind are paused; moving up takes the untouched themes of the old level as known; the themes of
    ``new`` taken as known go back into the plan, each needing one spot check first, and those paused by an earlier
    move down may resume. No theme is activated. Moving to his own level changes nothing; raises ValueError for a move
    of more than one level (``session.set_level`` makes one a level at a time)."""
    old = nb.level
    if abs(new - old) > 1:
        raise ValueError(f"a level change moves one level, not from {old.label} to {new.label}")
    if new == old:
        return nb, []
    nb = _cancel_runs(nb)
    nb = replace(nb, move_down_offered=False, counters=cleared(nb.counters))
    progress = {theme_id: _moved(p, tmap.get(theme_id).level, old, new, nb.day) for theme_id, p in nb.progress.items()}
    return replace(nb, progress=progress, level=new, first_theme_ends_on=None), [LevelChanged(old, new)]


def _cancel_runs(nb: Notebook) -> Notebook:
    """``nb`` with no test-out (its theme's attempt given back), no level-up check, no open request belonging to either
    or to extras, and no extras left today. The day's other fields, its extras theme among them, are kept."""
    if nb.test_out is not None:
        nb = with_progress(nb, replace(progress_of(nb, nb.test_out.theme_id), test_out_used=False))
    today = nb.today
    if today.open is not None and today.open.purpose in _CANCELLED_PURPOSES:
        today = replace(today, open=None)
    today = replace(today, extras_left=0, extras_deferred=False)
    return replace(nb, test_out=None, level_up_check=None, today=today)


def _moved(p: ThemeProgress, theme_level: Level, old: Level, new: Level, day: int) -> ThemeProgress:
    """``p``, of a theme at ``theme_level``, after a move from ``old`` to ``new`` on ``day``. The three cases cannot
    meet on one theme: a theme paused or taken as known here is never of ``new``."""
    moving_down = new < old
    left_behind = theme_level > new if moving_down else theme_level == old
    if p.state is ThemeState.ACTIVE and left_behind:
        return replace(p, state=ThemeState.PAUSED, paused_on=day, resume_ready=False, paused_by_move_down=moving_down)
    if not moving_down and theme_level == old and p.state is ThemeState.IN_PLAN and p.main_answers == 0:
        return replace(p, state=ThemeState.ASSUMED_KNOWN, entry_check=False)
    if theme_level == new:
        if p.state is ThemeState.ASSUMED_KNOWN:
            return replace(p, state=ThemeState.IN_PLAN, entry_check=True)
        if p.state is ThemeState.PAUSED and p.paused_by_move_down:
            return replace(p, paused_by_move_down=False, resume_ready=True)
    return p
