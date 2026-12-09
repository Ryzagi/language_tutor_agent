"""Orders say what each exercise the writer writes on a theme must be: its kind, the learner's interest it is set in,
how many options it has, which of the theme's mistakes go into its wrong options, and whether it contrasts the theme
with a form it is confused with. They follow from the theme's notes and a seed alone, with no AI call."""

import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType

from coach.content.model import INTERESTS, ExerciseKind, ThemeInfo, ThemeType
from coach.engine.levels import Level

# (default) the kinds of exercise written on each type of theme, in the order they take turns
KINDS_FOR: Mapping[ThemeType, tuple[ExerciseKind, ...]] = MappingProxyType(
    {
        ThemeType.GRAMMAR: (ExerciseKind.FILL_GAP, ExerciseKind.PICK_SENTENCE, ExerciseKind.PICK_REPLY),
        ThemeType.COLLOCATIONS: (ExerciseKind.PICK_WORD, ExerciseKind.FILL_GAP),
        ThemeType.USAGE: (ExerciseKind.FILL_GAP, ExerciseKind.PICK_SENTENCE, ExerciseKind.PICK_REPLY),
        ThemeType.WORD_FORMATION: (ExerciseKind.FILL_GAP, ExerciseKind.PICK_WORD),
        ThemeType.SET_PHRASES: (ExerciseKind.PICK_REPLY, ExerciseKind.PICK_MEANING, ExerciseKind.PICK_WORD),
    }
)
PICK_SENTENCE_SHARE = 5  # §14: at A0 to A2 at most 1 order in 5 is pick_sentence
CONTRAST_EVERY = 4  # (default) every fourth order contrasts the theme with a form it is confused with


@dataclass(frozen=True)
class Order:
    """What one exercise on a theme must be."""

    theme_id: str
    kind: ExerciseKind
    interest: str
    options: int  # 3 at A0 to A2 (§14: three is preferred), 4 from B1
    mistakes: tuple[str, ...]  # the tags of the wrong options: options - 1 of them, all different
    contrast: bool


def plan_orders(info: ThemeInfo, count: int, interests: Sequence[str], seed: int) -> list[Order]:
    """``count`` orders for the theme of ``info``, planned from its notes; the same seed gives the same list.

    The kinds take turns in the order of ``KINDS_FOR``, so no kind comes twice in a row; at A0 to A2, once
    ``count // PICK_SENTENCE_SHARE`` orders are pick_sentence, its turn goes to the kind after it. The interests take
    turns. The theme's mistakes lie in a ring, and each order takes the next ``options - 1`` of them, so over the list
    any two mistakes are used a number of times that differs by at most one. Every ``CONTRAST_EVERY``-th order is a
    contrast when the notes name a contrast form. The seed sets where the kinds and the ring start.

    Raises ValueError for a theme without notes, no interests, or an interest that is not one of ``INTERESTS``."""
    notes = info.notes
    if notes is None:
        raise ValueError(f"the theme {info.theme.id!r} has no writer notes to plan orders from")
    if not interests:
        raise ValueError("orders need at least one interest")
    unknown = [interest for interest in interests if interest not in INTERESTS]
    if unknown:
        raise ValueError(f"not interests the coach knows: {', '.join(map(repr, unknown))}")
    easy = info.theme.level <= Level.A2
    options = 3 if easy else 4
    wrong = options - 1
    kinds = KINDS_FOR[notes.type]
    tags = [mistake.tag for mistake in notes.mistakes]
    rng = random.Random(seed)
    first_kind = rng.randrange(len(kinds))
    first_tag = rng.randrange(len(tags))
    sentences = count // PICK_SENTENCE_SHARE if easy else count  # from B1, as many as take their turn
    return [
        Order(
            info.theme.id,
            kind,
            interests[n % len(interests)],
            options,
            tuple(tags[(first_tag + n * wrong + k) % len(tags)] for k in range(wrong)),
            bool(notes.contrast) and (n + 1) % CONTRAST_EVERY == 0,
        )
        for n, kind in enumerate(_kinds(kinds, first_kind, count, sentences))
    ]


def _kinds(kinds: Sequence[ExerciseKind], first: int, count: int, sentences: int) -> list[ExerciseKind]:
    """``count`` kinds taking turns in the order of ``kinds``, beginning with ``kinds[first]``. Once ``sentences``
    turns have gone to pick_sentence, its turn goes to the kind after it."""
    planned: list[ExerciseKind] = []
    turn = first
    while len(planned) < count:
        kind = kinds[turn % len(kinds)]
        turn += 1
        if kind == ExerciseKind.PICK_SENTENCE:
            if sentences == 0:
                continue
            sentences -= 1
        planned.append(kind)
    return planned
