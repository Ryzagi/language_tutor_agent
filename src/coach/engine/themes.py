"""The theme map: every theme from A0 to C2 with its order, prerequisites and mistake tags."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType

from coach.engine.levels import Level


class Risk(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


@dataclass(frozen=True)
class Theme:
    id: str
    level: Level
    order: int
    prerequisites: tuple[str, ...] = ()
    risk: Risk = Risk.MEDIUM
    tags: tuple[str, ...] = ()  # the specific mistake tags this theme owns


class MapError(ValueError):
    """A theme map that breaks one of the map's rules."""


@dataclass(frozen=True)
class ThemeMap:
    themes: Mapping[str, Theme]
    families: Mapping[str, str]  # specific tag -> family
    _by_level: Mapping[Level, tuple[Theme, ...]] = field(init=False, repr=False, compare=False)
    _owners: Mapping[str, str] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "themes", MappingProxyType(dict(self.themes)))
        object.__setattr__(self, "families", MappingProxyType(dict(self.families)))
        in_order = sorted(self.themes.values(), key=lambda theme: (theme.level, theme.order))
        by_level = {level: tuple(theme for theme in in_order if theme.level == level) for level in Level}
        owners = {tag: theme.id for theme in self.themes.values() for tag in theme.tags}
        object.__setattr__(self, "_by_level", MappingProxyType(by_level))
        object.__setattr__(self, "_owners", MappingProxyType(owners))

    def at(self, level: Level) -> tuple[Theme, ...]:
        """The themes of ``level`` in map order."""
        return self._by_level[level]

    def highest(self) -> Level | None:
        """The highest level with a theme, where the course ends; None for a map without themes."""
        return max((level for level, themes in self._by_level.items() if themes), default=None)

    def owner(self, tag: str) -> str | None:
        """The id of the theme that owns ``tag``, or None for an unknown tag."""
        return self._owners.get(tag)

    def family(self, tag: str) -> str | None:
        """The family of ``tag``, or None for an unknown tag."""
        return self.families.get(tag)

    def get(self, theme_id: str) -> Theme:
        """The theme with ``theme_id``; raises KeyError for an unknown id."""
        return self.themes[theme_id]


def build_map(themes: Iterable[Theme], families: Mapping[str, str]) -> ThemeMap:
    """A validated map of ``themes``; raises MapError at the first broken rule."""
    by_id: dict[str, Theme] = {}
    for theme in themes:
        if theme.id in by_id:
            raise MapError(f"duplicate id {theme.id!r}")
        by_id[theme.id] = theme
    _check_orders(by_id)
    _check_prerequisites(by_id)
    _check_no_cycle(by_id)
    _check_tags(by_id, families)
    return ThemeMap(by_id, families)


def _check_orders(themes: Mapping[str, Theme]) -> None:
    taken: dict[tuple[Level, int], str] = {}
    for theme in themes.values():
        slot = (theme.level, theme.order)
        if slot in taken:
            raise MapError(f"duplicate order {theme.order} at {theme.level.label}: {taken[slot]!r} and {theme.id!r}")
        taken[slot] = theme.id


def _check_prerequisites(themes: Mapping[str, Theme]) -> None:
    for theme in themes.values():
        for prerequisite in theme.prerequisites:
            if prerequisite not in themes:
                raise MapError(f"{theme.id!r} has an unknown prerequisite {prerequisite!r}")
    for theme in themes.values():
        for prerequisite in theme.prerequisites:
            if themes[prerequisite].level > theme.level:
                raise MapError(f"{theme.id!r} has a prerequisite at a higher level: {prerequisite!r}")


def _check_no_cycle(themes: Mapping[str, Theme]) -> None:
    done: set[str] = set()
    path: list[str] = []

    def visit(theme_id: str) -> None:
        if theme_id in done:
            return
        if theme_id in path:
            cycle = path[path.index(theme_id) :] + [theme_id]
            raise MapError(f"prerequisite cycle: {' -> '.join(cycle)}")
        path.append(theme_id)
        for prerequisite in themes[theme_id].prerequisites:
            visit(prerequisite)
        path.pop()
        done.add(theme_id)

    for theme_id in themes:
        visit(theme_id)


def _check_tags(themes: Mapping[str, Theme], families: Mapping[str, str]) -> None:
    owners: dict[str, str] = {}
    for theme in themes.values():
        for tag in theme.tags:
            if tag in owners:
                raise MapError(f"tag {tag!r} has two owners: {owners[tag]!r} and {theme.id!r}")
            owners[tag] = theme.id
    for tag, owner in owners.items():
        if tag not in families:
            raise MapError(f"tag {tag!r} of {owner!r} has no family")
