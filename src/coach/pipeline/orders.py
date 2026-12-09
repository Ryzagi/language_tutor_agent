"""Orders say what each exercise the writer writes on a theme must be: its kind, the learner's interest it is set in,
how many options it has, which of the theme's mistakes go into its wrong options, and whether it contrasts the theme
with a form it is confused with. They follow from the theme's notes and a seed alone, with no AI call."""

import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType

from coach.content.model import INTERESTS, ExerciseKind, ThemeInfo, ThemeType
from coach.engine.levels import Level

# (default) the kinds of exercise written on each type of theme, in the order they take turns. The table's rule, checked
# at import: a type's kinds all differ, and pick_sentence sits only in a cycle of three or more kinds. Its turn, once
# spent, then goes to a kind unlike the one before it, so no kind comes twice in a row and a cycle never runs dry.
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
    turns. The theme's mistake tags are dealt lap by lap, each lap a fresh shuffle, and each order takes the next
    ``options - 1`` of them: no order holds a tag twice, over the dealing any two mistakes are used a number of times
    that differs by at most one, and which mistakes meet in one order changes from lap to lap.

    Every ``CONTRAST_EVERY``-th order is a contrast when the notes hold a contrast entry, and it holds the tag of one,
    so that the writer can make that mistake's wrong option the contrast form. The entries take turns, and the tag of
    the entry whose turn it is takes the place of the last tag dealt to an order that holds no entry's tag (see
    ``_contrasts``). A contrast order moves at most one use from one tag to another, so over the finished list any two
    mistakes are used a number of times that differs by at most one plus twice the number of contrast orders. The seed
    sets where the kinds start, how the laps are shuffled and which entry has the first turn.

    Raises ValueError for a theme without notes, no interests, an interest that is not one of ``INTERESTS``, a negative
    ``count``, notes with fewer different tags than an order has wrong options, or a contrast entry whose tag is on
    none of the notes' mistakes."""
    notes = info.notes
    if notes is None:
        raise ValueError(f"the theme {info.theme.id!r} has no writer notes to plan orders from")
    if not interests:
        raise ValueError("orders need at least one interest")
    unknown = [interest for interest in interests if interest not in INTERESTS]
    if unknown:
        raise ValueError(f"not interests the coach knows: {', '.join(map(repr, unknown))}")
    if count < 0:
        raise ValueError(f"the number of orders must not be negative, and is {count}")
    easy = info.theme.level <= Level.A2
    options = 3 if easy else 4
    wrong = options - 1
    tags = list(dict.fromkeys(mistake.tag for mistake in notes.mistakes))  # each tag once, in the notes' order
    if len(tags) < wrong:
        raise ValueError(
            f"the notes of the theme {info.theme.id!r} hold {len(tags)} different mistake tags, fewer than the {wrong}"
            f" wrong options of an order at {info.theme.level.label}"
        )
    tied = [entry.tag for entry in notes.contrast]
    strays = [tag for tag in tied if tag not in tags]
    if strays:
        raise ValueError(
            f"the notes of the theme {info.theme.id!r} tie a contrast entry to {', '.join(map(repr, strays))}, which"
            " none of their mistakes carries"
        )
    kinds = KINDS_FOR[notes.type]
    rng = random.Random(seed)
    first_kind = rng.randrange(len(kinds))
    sentences = count // PICK_SENTENCE_SHARE if easy else count  # from B1, as many as take their turn
    hands = _deal(tags, wrong, count, rng)
    if tied:  # drawn after the dealing, which stays the same with entries or without
        hands = _contrasts(hands, tied, rng.randrange(len(tied)))
    return [
        Order(
            info.theme.id,
            kind,
            interests[n % len(interests)],
            options,
            hands[n],
            bool(tied) and (n + 1) % CONTRAST_EVERY == 0,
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


def _deal(tags: Sequence[str], wrong: int, count: int, rng: random.Random) -> list[tuple[str, ...]]:
    """``count`` hands of ``wrong`` different tags each: laps of ``tags`` laid end to end, each lap a fresh shuffle,
    cut into hands in turn. A lap that begins in the middle of a hand begins with tags that hand does not hold yet,
    which ``len(tags) >= wrong`` always allows; every lap still holds each tag once."""
    line: list[str] = []
    while len(line) < count * wrong:
        lap = list(tags)
        rng.shuffle(lap)
        held = line[len(line) - len(line) % wrong :]  # the tags of the hand this lap begins in
        fresh = [tag for tag in lap if tag not in held][: wrong - len(held)]
        line += fresh + [tag for tag in lap if tag not in fresh]
    return [tuple(line[n * wrong : (n + 1) * wrong]) for n in range(count)]


def _contrasts(hands: Sequence[tuple[str, ...]], tied: Sequence[str], first: int) -> list[tuple[str, ...]]:
    """``hands`` with every ``CONTRAST_EVERY``-th one holding one of the ``tied`` tags, those of the contrast entries.
    The entries take turns, beginning with ``tied[first]``. A hand that holds the tag whose turn it is keeps it, and the
    turn passes on; a hand that holds none of the tags takes that tag in place of its last one, and the turn passes on;
    a hand that holds only another entry's tag is left as it is, and the turn stays for the next contrast."""
    contrasted = list(hands)
    turn = first
    for n in range(CONTRAST_EVERY - 1, len(hands), CONTRAST_EVERY):
        hand, tag = hands[n], tied[turn % len(tied)]
        if tag in hand:
            turn += 1
        elif not any(other in hand for other in tied):
            contrasted[n] = (*hand[:-1], tag)  # not in the hand, so the hand's tags still differ
            turn += 1
    return contrasted


def _check_kinds(table: Mapping[ThemeType, tuple[ExerciseKind, ...]]) -> None:
    """Raises ValueError, naming the type, when the table breaks its rule (see ``KINDS_FOR``)."""
    for theme_type, kinds in table.items():
        if len(set(kinds)) < len(kinds):
            raise ValueError(
                f"KINDS_FOR gives {theme_type} a kind twice in its cycle, so a kind would come twice in a row"
            )
        if ExerciseKind.PICK_SENTENCE in kinds and len(kinds) < 3:
            raise ValueError(
                f"KINDS_FOR puts pick_sentence in a cycle of {len(kinds)} kinds for {theme_type}: it needs three or"
                " more, since once its turns at A0 to A2 are spent a shorter cycle repeats a kind or has none left"
            )


_check_kinds(KINDS_FOR)  # at import: a table that breaks the rule stops the module from loading
