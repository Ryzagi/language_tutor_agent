"""The CEFR levels the coach places a learner at, ordered from easiest to hardest."""

from enum import IntEnum


class Level(IntEnum):
    A0 = 0
    A1 = 1
    A2 = 2
    B1 = 3
    B2 = 4
    C1 = 5
    C2 = 6

    @property
    def label(self) -> str:
        return self.name


def below(level: Level) -> Level | None:
    """The next easier level, or None at A0."""
    return Level(level - 1) if level > Level.A0 else None


def above(level: Level) -> Level | None:
    """The next harder level, or None at C2."""
    return Level(level + 1) if level < Level.C2 else None
