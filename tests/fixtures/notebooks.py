"""Notebooks shared by the engine tests."""

from coach.engine.levels import Level
from coach.engine.notebook import Notebook, ThemeProgress, ThemeState
from coach.engine.themes import ThemeMap


def plain_notebook(level: Level, tmap: ThemeMap, questions_per_day: int = 3) -> Notebook:
    """A day-1 notebook at ``level``: lower themes assumed known, the rest in the plan, nothing active."""
    progress = {
        theme.id: ThemeProgress(theme.id, ThemeState.ASSUMED_KNOWN if theme.level < level else ThemeState.IN_PLAN)
        for theme in tmap.themes.values()
    }
    return Notebook(level, questions_per_day, progress=progress)
