"""Orders say what each exercise the writer writes on a theme must be: its kind, the learner's interest it is set in,
how many options it has, which of the theme's mistakes go into its wrong options, and whether it contrasts the theme
with a form it is confused with. They follow from the theme's notes and a seed alone, with no AI call: one endless
sequence for each seed, of which ``next_order`` deals any one and ``plan_orders`` the first few."""

import random
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
from itertools import count, islice, repeat
from types import MappingProxyType
from typing import NamedTuple

from coach.content.model import INTERESTS, ExerciseKind, ThemeInfo, ThemeType
from coach.content.topics import OwnTopic
from coach.engine.levels import Level

# (default) the kinds of exercise written on each type of theme, in the order they take turns. The table's rule, checked
# at import: a type's kinds all differ, and pick_sentence sits only in a cycle of three or more kinds. Its turn, once
# refused, then goes to a kind unlike the one before it, so no kind comes twice in a row and a cycle never runs dry.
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
SLOT_FEWEST = 2  # the fewest different tags a slot of the notes needs to be dealt from: a right and two wrong options


@dataclass(frozen=True)
class Order:
    """What one exercise on a theme must be."""

    theme_id: str
    kind: ExerciseKind
    interest: str  # a built-in interest, or the key of the learner's own topic the order is for
    options: int  # 3 at A0 to A2 (§14: three is preferred), 4 from B1; 3 from a slot of two mistakes at any level
    mistakes: tuple[str, ...]  # the tags of the wrong options: options - 1 of them, all different, all of one slot
    contrast: bool
    topic: OwnTopic | None = None  # the own topic whose key is the interest; None for a built-in interest


def next_order(info: ThemeInfo, interest: str, k: int, seed: int, topic: OwnTopic | None = None) -> Order:
    """The order number ``k`` (from 0) of the endless sequence of orders dealt from the notes of ``info``'s theme by
    ``seed``, set in ``interest``. The sequence depends on the notes and the seed alone, so the orders before ``k`` stay
    as they are however far it is dealt: whoever has dealt k orders deals the next as order k. The interest only names
    where the order is set; for an own topic it is the topic's key, and ``topic`` is that topic.

    How the orders are dealt:

    - Kinds. They take turns in the order of ``KINDS_FOR``, beginning where ``Random(seed)`` draws, so no kind comes
      twice in a row. At A0 to A2, pick_sentence takes its turn at place p only while fewer than (p + 1) //
      ``PICK_SENTENCE_SHARE`` orders before it are pick_sentence, so no stretch from the first order holds more than one
      in five; a turn it cannot take goes to the kind after it.
    - Slots. An order's wrong options all come from one slot of the notes: mistakes that one exercise may offer
      together. Notes stored before slots existed hold one slot, ``MAIN_SLOT``. Only a slot of at least ``SLOT_FEWEST``
      different tags is dealt from. The slots take turns in rounds: each round gives each slot as many turns as it holds
      tags, in an order mixed by the seed and the round's number.
    - Mistakes. Each slot's tags are dealt as before slots a theme's were: laps laid end to end, lap number n of slot s
      mixed by ``Random(f"{seed}:{s}:{n}")``, cut into hands as the slot's turns come; a lap that begins in the middle
      of a hand begins with tags that hand does not hold. So no order holds a tag twice, and within a slot any two tags
      are used a number of times that differs by at most one. An order has 3 options at A0 to A2 and 4 from B1, but
      never more than its slot's tags and the right option: a slot of two gives three options at every level.
    - Contrast. Order k is a contrast when k % ``CONTRAST_EVERY`` is ``CONTRAST_EVERY`` - 1 and its slot holds the tag
      of a contrast entry. The slot's entries take turns over its contrast orders, from one the seed draws: the tag
      whose turn it is goes into the hand, in place of the last tag dealt when the hand does not hold it already. So a
      contrast order moves at most one use from one tag to another.

    Raises ValueError for a theme without notes, notes with no slot to deal from, a contrast entry whose tag is on none
    of the notes' mistakes, a negative ``k``, an interest that is neither built in (``INTERESTS``) nor the key of
    ``topic``, and a ``topic`` given with an interest that is not its key."""
    dealing = _Dealing(info, seed)
    if k < 0:
        raise ValueError(f"an order's number must not be negative, and is {k}")
    if topic is not None and interest != topic.key:
        raise ValueError(
            f"the order is for the own topic {topic.key!r}, so its interest must be its key, not {interest!r}"
        )
    if topic is None and interest not in INTERESTS:
        raise ValueError(f"not an interest the coach knows, nor the key of a topic given with it: {interest!r}")
    return dealing.order(next(islice(dealing.shapes(), k, None)), interest, topic)


def plan_orders(info: ThemeInfo, count: int, interests: Sequence[str], seed: int) -> list[Order]:
    """The first ``count`` orders of the sequence ``next_order`` deals from the notes of ``info``'s theme by ``seed``,
    the interests taking turns: ``[next_order(info, interests[n % len(interests)], n, seed) for n in range(count)]``,
    dealt in one pass. The same seed gives the same list, and a longer list begins with a shorter one.

    Raises ValueError, as ``next_order`` does, for notes it cannot deal from; and for no interests, an interest that is
    not one of ``INTERESTS`` or a negative ``count``, a ``count`` of 0 too."""
    dealing = _Dealing(info, seed)
    if not interests:
        raise ValueError("orders need at least one interest")
    unknown = [interest for interest in interests if interest not in INTERESTS]
    if unknown:
        raise ValueError(f"not interests the coach knows: {', '.join(map(repr, unknown))}")
    if count < 0:
        raise ValueError(f"the number of orders must not be negative, and is {count}")
    shapes = islice(dealing.shapes(), count)
    return [dealing.order(shape, interests[n % len(interests)], None) for n, shape in enumerate(shapes)]


class _Shape(NamedTuple):
    """An order but for its interest."""

    kind: ExerciseKind
    mistakes: tuple[str, ...]
    contrast: bool


class _Dealing:
    """The notes of a theme as ``next_order`` deals from them, checked once, and the seed it deals by."""

    def __init__(self, info: ThemeInfo, seed: int) -> None:
        """Raises ValueError for notes ``next_order`` cannot deal from."""
        notes = info.notes
        if notes is None:
            raise ValueError(f"the theme {info.theme.id!r} has no writer notes to plan orders from")
        slots: dict[str, dict[str, None]] = {}  # slot -> its different tags, in the notes' order
        for mistake in notes.mistakes:
            slots.setdefault(mistake.slot, {})[mistake.tag] = None
        held = {tag for tags in slots.values() for tag in tags}
        strays = [entry.tag for entry in notes.contrast if entry.tag not in held]
        if strays:
            raise ValueError(
                f"the notes of the theme {info.theme.id!r} tie a contrast entry to {', '.join(map(repr, strays))}, which"
                " none of their mistakes carries"
            )
        self.slots = {slot: tuple(tags) for slot, tags in slots.items() if len(tags) >= SLOT_FEWEST}
        if not self.slots:
            raise ValueError(
                f"the notes of the theme {info.theme.id!r} have no slot to deal from: an order's mistakes come from one"
                f" slot, and no slot holds {SLOT_FEWEST} different tags or more"
            )
        self.theme_id = info.theme.id
        self.easy = info.theme.level <= Level.A2
        self.kinds = KINDS_FOR[notes.type]
        # each slot's tags of contrast entries, in the order of the entries
        self.tied = {slot: [e.tag for e in notes.contrast if e.tag in tags] for slot, tags in self.slots.items()}
        self.seed = seed

    def order(self, shape: _Shape, interest: str, topic: OwnTopic | None) -> Order:
        options = len(shape.mistakes) + 1
        return Order(self.theme_id, shape.kind, interest, options, shape.mistakes, shape.contrast, topic)

    def shapes(self) -> Iterator[_Shape]:
        """The orders, but for their interest, one after another without end (see ``next_order``)."""
        seed = self.seed
        wrong = 2 if self.easy else 3  # 3 options at A0 to A2, 4 from B1, when the slot holds enough tags
        hands = {slot: _hands(tags, min(wrong, len(tags)), f"{seed}:{slot}") for slot, tags in self.slots.items()}
        firsts = {  # the entry that has a slot's first contrast order
            slot: random.Random(f"{seed}:{slot}:contrast").randrange(len(tied))
            for slot, tied in self.tied.items()
            if tied
        }
        contrasts: Counter[str] = Counter()  # each slot's contrast orders so far
        turns = _turns(self.slots, seed)
        kinds = _kinds(self.kinds, random.Random(seed).randrange(len(self.kinds)), self.easy)
        for number, kind in enumerate(kinds):
            slot = next(turns)
            hand = next(hands[slot])
            tied = self.tied[slot]
            contrast = number % CONTRAST_EVERY == CONTRAST_EVERY - 1 and bool(tied)
            if contrast:
                tag = tied[(firsts[slot] + contrasts[slot]) % len(tied)]
                contrasts[slot] += 1
                if tag not in hand:
                    hand = (*hand[:-1], tag)  # not in the hand, so the hand's tags still differ
            yield _Shape(kind, hand, contrast)


def _kinds(kinds: Sequence[ExerciseKind], first: int, easy: bool) -> Iterator[ExerciseKind]:
    """The kinds of the orders without end, taking turns in the order of ``kinds`` from ``kinds[first]``. When ``easy``
    (A0 to A2), pick_sentence takes its turn at place p only while fewer than (p + 1) // ``PICK_SENTENCE_SHARE`` kinds
    before it are pick_sentence; otherwise its turn goes to the kind after it."""
    turn, sentences = first, 0
    for place in count():
        while True:
            kind = kinds[turn % len(kinds)]
            turn += 1
            if kind is not ExerciseKind.PICK_SENTENCE or not easy:
                break
            if sentences < (place + 1) // PICK_SENTENCE_SHARE:
                sentences += 1
                break
        yield kind


def _turns(slots: Mapping[str, Sequence[str]], seed: int) -> Iterator[str]:
    """The slot of each order without end: rounds, each giving each slot of ``slots`` as many turns as it holds tags,
    in an order mixed by ``seed`` and the round's number. A slot's label holds no "/", so no lap is mixed the same."""
    if len(slots) == 1:  # every round is the one slot's turns, however it is mixed
        yield from repeat(next(iter(slots)))
    one_round = tuple(slot for slot, tags in slots.items() for _ in tags)
    for number in count():
        yield from _mixed(one_round, f"{seed}/{number}")


@lru_cache(maxsize=4096)  # the same items and seed always give the same mix; a dealing redrawn from 0 draws it again
def _mixed(items: tuple[str, ...], seed: str) -> tuple[str, ...]:
    """``items`` in the order ``Random(seed)`` shuffles them into."""
    mixed = list(items)
    random.Random(seed).shuffle(mixed)
    return tuple(mixed)


def _hands(tags: Sequence[str], wrong: int, laps: str) -> Iterator[tuple[str, ...]]:
    """Hands of ``wrong`` different tags each, without end: laps of ``tags`` laid end to end, lap number n mixed by
    ``Random(f"{laps}:{n}")``, cut into hands in turn. A lap that begins in the middle of a hand begins with tags that
    hand does not hold yet, which ``len(tags) >= wrong`` always allows; every lap still holds each tag once."""
    line: list[str] = []  # dealt and in no hand yet: the start of the next hand, fewer than ``wrong`` different tags
    for number in count():
        lap = _mixed(tuple(tags), f"{laps}:{number}")
        fresh = [tag for tag in lap if tag not in line][: wrong - len(line)]
        line += fresh + [tag for tag in lap if tag not in fresh]
        while len(line) >= wrong:
            yield tuple(line[:wrong])
            del line[:wrong]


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
