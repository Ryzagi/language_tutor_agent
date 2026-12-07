"""The content the coach teaches from: themes with their rule cards, exercises and placement questions."""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from coach.engine.placement import PlacementItem
from coach.engine.themes import Theme, ThemeMap


class ExerciseKind(StrEnum):
    FILL_GAP = "fill_gap"
    PICK_SENTENCE = "pick_sentence"
    PICK_WORD = "pick_word"
    PICK_REPLY = "pick_reply"
    PICK_MEANING = "pick_meaning"


INTERESTS: tuple[str, ...] = ("general", "lol", "overwatch", "medicine", "tech", "interviews")


@dataclass(frozen=True)
class Option:
    text: str
    right: bool
    tag: str | None  # exactly one specific tag on every wrong option; None on the right one
    why_ru: str  # one line: why this option is right, or which rule it breaks
    why_en: str


@dataclass(frozen=True)
class Exercise:
    id: int  # 0 before it is stored
    key: str
    theme_id: str
    kind: ExerciseKind
    interest: str
    contrast: bool
    sentence: str  # with ___ for a gap
    full_sentence: str  # the correct sentence in full
    options: tuple[Option, ...]  # 3 or 4, exactly one right
    translation_ru: str | None  # shown behind a spoiler at A0 and A1
    gloss: str | None  # one word above his level, with its meaning
    term_en: str | None  # the English term, shown in brackets from B1


@dataclass(frozen=True)
class RuleCard:
    summary: str  # what the form is for, in Russian, one or two sentences
    pattern: str | None  # the form in one short line, such as "have / has + V3"
    examples: tuple[str, ...]  # 2 to 4 English sentences; *asterisks* mark the form being taught
    trap: str | None  # the mistake a Russian speaker makes here, in Russian


@dataclass(frozen=True)
class ThemeInfo:
    theme: Theme  # the engine's record
    title_ru: str
    title_en: str
    rule_card_ru: RuleCard  # at most about 500 characters in all
    retired: bool = False


@dataclass(frozen=True)
class PlacementQuestion:
    item: PlacementItem  # the engine's record
    sentence: str
    options: tuple[Option, ...]  # 4
    held_back: bool


@dataclass(frozen=True)
class Content:
    version: int
    map_version: int
    tmap: ThemeMap  # live themes only
    themes: Mapping[str, ThemeInfo]  # live and retired, so old explanations keep their titles

    def title(self, theme_id: str, lang: str = "ru") -> str:
        """The theme's title in ``lang``: English for "en", Russian otherwise."""
        info = self.themes[theme_id]
        return info.title_en if lang == "en" else info.title_ru
