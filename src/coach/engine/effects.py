"""The effects the engine reports back to the shell, which turns them into messages and buttons."""

from dataclasses import dataclass

from coach.engine.levels import Level


@dataclass(frozen=True)
class ThemePassed:
    theme_id: str
    next_theme: str | None
    by_test_out: bool = False


@dataclass(frozen=True)
class ExtrasDue:
    theme_id: str


@dataclass(frozen=True)
class TestOutOffer:
    theme_id: str
    __test__ = False  # class attribute, not a field: stops pytest collecting it


@dataclass(frozen=True)
class ThemeStuck:
    theme_id: str


@dataclass(frozen=True)
class HoleFound:
    theme_id: str


@dataclass(frozen=True)
class ThemeReopened:
    theme_id: str


@dataclass(frozen=True)
class DroppedThemeReview:
    theme_id: str


@dataclass(frozen=True)
class MoveDownOffer:
    to: Level


@dataclass(frozen=True)
class LevelUpCheckOffer:
    to: Level


@dataclass(frozen=True)
class LevelChanged:
    old: Level
    new: Level


@dataclass(frozen=True)
class PatternNoticed:
    family: str
    hits: int


@dataclass(frozen=True)
class FocusStarted:
    family: str


@dataclass(frozen=True)
class DayComplete:
    day: int


@dataclass(frozen=True)
class StreakChanged:
    current: int
    freeze_used: bool
    broken: bool


@dataclass(frozen=True)
class MapFinished:
    pass


Effect = (
    ThemePassed
    | ExtrasDue
    | TestOutOffer
    | ThemeStuck
    | HoleFound
    | ThemeReopened
    | DroppedThemeReview
    | MoveDownOffer
    | LevelUpCheckOffer
    | LevelChanged
    | PatternNoticed
    | FocusStarted
    | DayComplete
    | StreakChanged
    | MapFinished
)
