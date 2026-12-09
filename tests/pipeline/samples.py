"""Ready-made inputs for the pipeline's tests, built on the fixture content."""

from dataclasses import replace
from typing import Any

from coach.content.model import Content, Mistake, ThemeInfo, ThemeType, WriterNotes
from coach.store.notes import MISTAKES, usable_tags


def notes_for(content: Content, theme_id: str) -> WriterNotes:
    """Valid notes for the live theme ``theme_id``: a mistake on each of its own tags, then on the other usable tags in
    map order, one more mistake than the fewest, so a test can drop one and still hold valid notes."""
    own = content.tmap.get(theme_id).tags
    tags = [*own, *(tag for tag in usable_tags(content, theme_id) if tag not in own)][: MISTAKES[0] + 1]
    return WriterNotes(
        ThemeType.GRAMMAR,
        f"Whether the learner picks the form the theme {theme_id} teaches.",
        tuple(_mistake(tag, n) for n, tag in enumerate(tags)),
        ("the past simple",),
        ("I got / I have gotten",),
    )


def info_with_notes(content: Content, theme_id: str, **changes: Any) -> ThemeInfo:
    """The live theme ``theme_id`` holding the notes of ``notes_for``: ``changes`` replace fields of those notes, and
    ``level`` replaces the theme's level."""
    info = content.themes[theme_id]
    level = changes.pop("level", info.theme.level)
    notes = replace(notes_for(content, theme_id), **changes)
    return replace(info, theme=replace(info.theme, level=level), notes=notes)


def _mistake(tag: str, n: int) -> Mistake:
    return Mistake(
        tag,
        f"Ошибка {tag}: не та форма.",
        f"The {tag} mistake: the wrong form.",
        f"She go there every day ({tag}).",
        f"She goes there every day ({tag}).",
        "В русском здесь другая форма." if n % 2 else None,
    )
