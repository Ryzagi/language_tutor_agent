"""The content the coach teaches from: themes with their rule cards and writer notes, exercises and placement
questions."""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from enum import StrEnum
from types import MappingProxyType

from coach.engine.placement import PlacementItem
from coach.engine.themes import Theme, ThemeMap


class ExerciseKind(StrEnum):
    FILL_GAP = "fill_gap"
    PICK_SENTENCE = "pick_sentence"
    PICK_WORD = "pick_word"
    PICK_REPLY = "pick_reply"
    PICK_MEANING = "pick_meaning"


GAMES: tuple[str, ...] = ("lol", "overwatch", "marvel_rivals")  # the interests behind the one Games button
GAMES_TOPIC = "games"  # all of them as one topic, where their names are hidden (``coach.content.names``)
INTERESTS: tuple[str, ...] = ("general", *GAMES, "chatting", "travel", "medicine", "tech", "interviews")
# The families a mistake's tag may belong to, in this order.
FAMILIES: tuple[str, ...] = (
    "articles",
    "be",
    "auxiliary-do",
    "agreement",
    "tense",
    "word-order",
    "prepositions",
    "noun-forms",
    "comparison",
    "verb-patterns",
    "clauses",
    "literal",
    "pronouns",
    "modals",
    "word-choice",
)
MAIN_SLOT = "main"  # the slot of a mistake whose notes name none


@dataclass(frozen=True)
class Option:
    text: str
    right: bool
    tag: str | None  # exactly one specific tag on every wrong option; None on the right one
    why_ru: str  # one line: why this option is right, or which rule it breaks
    why_en: str
    reading: str | None = None  # how its text is read (pinyin), in a Chinese course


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
    reading: str | None = None  # how the sentence is read (pinyin), its gap kept, in a Chinese course
    full_reading: str | None = None  # the same of the full sentence
    tiles: tuple[str, ...] = ()  # the word buttons he may build the sentence from (``coach.content.tiles``)
    also: tuple[str, ...] = ()  # the other sentences they make that are right too
    audio: str | None = None  # the recording of the correct sentence: its path in the storage bucket
    asked: str | None = None  # the recording of ``sentence``, heard with the question (``coach.content.recordings``)


@dataclass(frozen=True)
class RuleCard:
    summary: str  # what the form is for, in Russian, one or two sentences
    pattern: str | None  # the form, such as "have / has + V3"; " · " between two: "I — am · he/she/it — is"
    examples: tuple[str, ...]  # 2 to 4 English sentences; *asterisks* mark the form being taught
    trap: str | None  # the mistake a Russian speaker makes here, in Russian


class ThemeType(StrEnum):
    GRAMMAR = "grammar"
    COLLOCATIONS = "collocations"
    USAGE = "usage"
    WORD_FORMATION = "word_formation"
    SET_PHRASES = "set_phrases"


@dataclass(frozen=True)
class Mistake:
    """A mistake Russian speakers make on a theme."""

    tag: str  # a specific tag of the map: this theme's own, or one a theme of its level or lower owns
    what_ru: str  # the mistake in one line, in Russian
    what_en: str  # the same in English
    wrong: str  # a short English example of the mistake
    right: str  # the same example, correct
    from_russian: str | None  # why a Russian speaker makes it, in Russian; None when it is not carried over
    slot: str = MAIN_SLOT  # the mistakes one exercise may offer together share a slot


@dataclass(frozen=True)
class Contrast:
    """A form a theme gets confused with, tied to the mistake that makes it: a contrast exercise offers the form as
    that mistake's wrong option."""

    form: str  # a form this theme gets confused with, as a short English noun phrase ("the past simple")
    tag: str  # the tag of the listed mistake that puts this form in the place of the theme's


@dataclass(frozen=True)
class WriterNotes:
    """What a writer of exercises needs to know about a theme."""

    type: ThemeType
    tests: str  # what exactly an exercise on this theme tests, in English
    mistakes: tuple[Mistake, ...]  # 2 to 8, their tags all different (MISTAKES of coach.store.notes)
    contrast: tuple[Contrast, ...]  # the forms this theme gets confused with, each on a mistake of its own
    both_fine: tuple[str, ...]  # variants correct in American or British English: never a wrong option


@dataclass(frozen=True)
class Doubt:
    """What the audit of a theme's notes doubts."""

    item: str  # the checklist item's id
    where: str  # the field or the tag it is about
    why: str


@dataclass(frozen=True)
class ThemeInfo:
    theme: Theme  # the engine's record
    title_ru: str
    title_en: str
    rule_card_ru: RuleCard  # at most about 500 characters in all
    retired: bool = False
    notes: WriterNotes | None = None  # None until the notes are written
    doubts: tuple[Doubt, ...] = ()  # the audit's doubts about the notes
    lang: str = "en"  # the language it teaches, a code of ``coach.content.languages``


@dataclass(frozen=True)
class PlacementQuestion:
    item: PlacementItem  # the engine's record
    sentence: str
    options: tuple[Option, ...]  # 4
    held_back: bool
    reading: str | None = None  # how the sentence is read (pinyin), its gap kept, in a Chinese course


NO_THEMES = ThemeMap({}, {})  # the map of a language without a live theme


@dataclass(frozen=True)
class Content:
    """The stored content. As ``load_content`` reads it, it holds every language at once; what is done for one learner
    works on ``of`` his language, whose map holds that language's themes only."""

    version: int
    map_version: int  # one for all languages: raised when any theme of any of them changes
    tmap: ThemeMap  # live themes only: of every language, or of one, after ``of``
    themes: Mapping[str, ThemeInfo]  # live and retired, of every language, so old explanations keep their titles
    maps: Mapping[str, ThemeMap] | None = field(default=None, repr=False, compare=False)  # by language; never None

    def __post_init__(self) -> None:
        if self.maps is None:
            object.__setattr__(self, "maps", _maps(self.tmap, self.themes))

    @property
    def taught(self) -> tuple[str, ...]:
        """The languages with live themes, by code."""
        return tuple(self.maps or ())

    def of(self, lang: str) -> "Content":
        """This content with the map of ``lang`` alone, an empty one when no live theme teaches it. The titles of every
        language and the versions stay, and so does the way to another language's map."""
        return replace(self, tmap=(self.maps or {}).get(lang, NO_THEMES))

    def title(self, theme_id: str, lang: str = "ru") -> str:
        """The theme's title in ``lang``: English for "en", Russian otherwise."""
        info = self.themes[theme_id]
        return info.title_en if lang == "en" else info.title_ru


def _maps(tmap: ThemeMap, themes: Mapping[str, ThemeInfo]) -> Mapping[str, ThemeMap]:
    """The map of each language with a theme in ``tmap``, by code: its themes, and the families of the tags they own.
    A single language's is ``tmap`` itself."""
    langs = sorted({themes[theme_id].lang for theme_id in tmap.themes})
    if len(langs) == 1:
        return MappingProxyType({langs[0]: tmap})
    maps = {}
    for lang in langs:
        own = {theme_id: theme for theme_id, theme in tmap.themes.items() if themes[theme_id].lang == lang}
        maps[lang] = ThemeMap(own, {tag: tmap.families[tag] for theme in own.values() for tag in theme.tags})
    return MappingProxyType(maps)
