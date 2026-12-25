"""Synthetic content of two more languages for the tests, beside the fixture's English: a Spanish and a Chinese course of
two levels, A0 and A1, whose texts say what they are and teach nothing."""

from collections.abc import Sequence
from datetime import datetime

from coach.content.fixture import fixture_exercises, fixture_placement, fixture_themes
from coach.content.languages import LANGUAGES
from coach.content.model import (
    Content,
    Exercise,
    ExerciseKind,
    Option,
    PlacementQuestion,
    RuleCard,
    ThemeInfo,
)
from coach.engine.levels import Level
from coach.engine.placement import PlacementItem
from coach.engine.themes import Risk, Theme
from coach.store.content import replace_content
from coach.store.db import Pool

LEVELS = (Level.A0, Level.A1)
THEMES_A_LEVEL = 2
FAMILY = "literal"


def _reads(lang: str, text: str) -> str | None:
    """The reading of ``text`` in a Chinese course; None in another."""
    return text if lang == "zh" else None


def _words(lang: str, n: int) -> tuple[str, str]:
    """(a word of the course's n-th exercise, its reading or None)."""
    return (f"字{n}", f"zì{n}") if lang == "zh" else (f"palabra{n}", "")


def course_themes(lang: str, levels: Sequence[Level] = LEVELS) -> list[ThemeInfo]:
    """The course's themes, ``<lang>-<level>-t<n>``, each after the one before it."""
    infos: list[ThemeInfo] = []
    before: tuple[str, ...] = ()
    order = LANGUAGES[lang].order_base
    for level in levels:
        for n in range(1, THEMES_A_LEVEL + 1):
            order += 1
            theme_id = f"{lang}-{level.label.lower()}-t{n}"
            tags = tuple(f"{theme_id}-{letter}" for letter in "abc")
            infos.append(
                ThemeInfo(
                    Theme(theme_id, level, order, before, Risk.MEDIUM, tags),
                    f"Тема {theme_id}",
                    f"Theme {theme_id}",
                    RuleCard(f"Правило {theme_id}.", None, ("*Uno* is one.", "*Dos* is two."), None),
                    lang=lang,
                )
            )
            before = (theme_id,)
    return infos


def course_families(themes: Sequence[ThemeInfo]) -> dict[str, str]:
    return {tag: FAMILY for info in themes for tag in info.theme.tags}


def _options(info: ThemeInfo, n: int, wrong: int) -> tuple[Option, ...]:
    lang = info.lang
    word, reading = _words(lang, n)
    right = Option(word, True, None, "Так верно.", "This is right.", reading or None)
    others = [
        Option(f"{word}{mark}", False, tag, f"Ошибка {tag}.", f"The mistake {tag}.", _reads(lang, f"{reading}{mark}"))
        for tag, mark in zip([*info.theme.tags, info.theme.tags[0]], "xyzw")
    ]
    return (right, *others[:wrong])


def course_exercises(themes: Sequence[ThemeInfo], per_theme: int) -> list[Exercise]:
    exercises = []
    for info in themes:
        for n in range(1, per_theme + 1):
            word, reading = _words(info.lang, n)
            exercises.append(
                Exercise(
                    0,
                    f"demo-{info.theme.id}-{n:02d}",
                    info.theme.id,
                    ExerciseKind.FILL_GAP if n % 2 else ExerciseKind.PICK_WORD,
                    "general",
                    False,
                    f"{info.theme.id} ___ {n}.",
                    f"{info.theme.id} {word} {n}.",
                    _options(info, n, 2),
                    f"Перевод {n}.",
                    None,
                    info.title_en,
                    _reads(info.lang, f"dú ___ {n}."),
                    _reads(info.lang, f"dú {reading} {n}."),
                )
            )
    return exercises


def course_placement(themes: Sequence[ThemeInfo]) -> list[PlacementQuestion]:
    return [
        PlacementQuestion(
            PlacementItem(f"pl-{info.theme.id}-{k}", info.theme.id, info.theme.level),
            f"{info.theme.id} ___ {k}?",
            _options(info, k, 3),
            k == 3,
            _reads(info.lang, f"dú ___ {k}?"),
        )
        for info in themes
        for k in (1, 2, 3)
    ]


async def load_courses(
    pool: Pool,
    now: datetime,
    *langs: str,
    per_theme: int = 12,
    english: int = 12,
    levels: Sequence[Level] = LEVELS,
    placement: bool = True,
) -> Content:
    """Store the fixture's English with the synthetic courses of ``langs`` beside it."""
    themes, families = fixture_themes()
    exercises, questions = fixture_exercises(themes, english), fixture_placement(themes)
    for lang in langs:
        added = course_themes(lang, levels)
        themes = [*themes, *added]
        families = {**families, **course_families(added)}
        exercises = [*exercises, *course_exercises(added, per_theme)]
        questions = [*questions, *(course_placement(added) if placement else [])]
    async with pool.connection() as conn:
        return await replace_content(conn, themes, families, exercises, questions, now)
