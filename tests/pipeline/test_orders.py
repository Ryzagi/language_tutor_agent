"""Orders say what each exercise on a theme must be: its kind, the interest it is set in, how many options it has,
which of the theme's mistakes go into its wrong options, and whether it contrasts the theme with a form it is confused
with. Each balance rule is checked on the brief's example and then over many counts, seeds and shapes of notes; the
notes' slots, from which each order takes its mistakes, are checked on notes of several slots."""

import importlib.util
import os
import pickle
import random
import subprocess
import sys
from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import replace
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

from coach.content.model import MAIN_SLOT, Content, Contrast, ExerciseKind, ThemeInfo, ThemeType
from coach.content.topics import OwnTopic, topic_key
from coach.engine.levels import Level
from coach.pipeline import orders as orders_module
from coach.pipeline.orders import (
    CONTRAST_EVERY,
    KINDS_FOR,
    PICK_SENTENCE_SHARE,
    SLOT_FEWEST,
    Order,
    next_order,
    plan_orders,
)
from coach.store.notes import MISTAKES, usable_tags
from tests.pipeline.samples import info_with_notes, notes_for

THEME = "b1-present-perfect"  # B1
EASY = "a1-present-simple"  # A1
SRC = Path(__file__).resolve().parents[2] / "src"
COUNTS = range(31)  # every count from none to past several laps of any notes' mistakes and any kind cycle
SEEDS = range(8)
ONE = ["general"]
CONTRASTS = range(1, 4)  # the numbers of contrast entries the sweeps of contrast orders try
ENDLESS = 61  # orders 0 to 60: the sequence a pair of topic and theme is dealt, looked at far past any lap
DOTA = OwnTopic(topic_key("Dota 2") or "", "Dota 2", medical=False)


def with_mistakes(content: Content, number: int, contrasts: int = 0, **changes: Any) -> ThemeInfo:
    """THEME with notes holding ``number`` mistakes, on the tags it may use, in map order, and ``contrasts`` contrast
    entries, tied to the first mistakes; ``changes`` as for ``info_with_notes``."""
    return with_slots(content, [(MAIN_SLOT, number)], contrasts, **changes)


def with_slots(content: Content, slots: Sequence[tuple[str, int]], contrasts: int = 0, **changes: Any) -> ThemeInfo:
    """THEME with notes whose mistakes, on the tags it may use in map order, fill ``slots`` in turn, each (label, number
    of mistakes); ``contrasts`` contrast entries, tied to the first mistakes; ``changes`` as for ``info_with_notes``."""
    sample = notes_for(content, THEME).mistakes[0]
    number = sum(size for _slot, size in slots)
    tags = list(usable_tags(content, THEME))[:number]
    assert len(tags) == number
    labels = [slot for slot, size in slots for _ in range(size)]
    mistakes = tuple(replace(sample, tag=tag, slot=slot) for tag, slot in zip(tags, labels, strict=True))
    entries = tuple(Contrast(f"form {n}", tag) for n, tag in enumerate(tags[:contrasts], 1))
    return info_with_notes(content, THEME, mistakes=mistakes, contrast=entries, **changes)


def slot_of(info: ThemeInfo) -> dict[str, str]:
    """Tag -> the slot of its mistake in the notes of ``info``."""
    assert info.notes is not None
    return {mistake.tag: mistake.slot for mistake in info.notes.mistakes}


def without_contrast(info: ThemeInfo) -> ThemeInfo:
    assert info.notes is not None
    return replace(info, notes=replace(info.notes, contrast=()))


def every_plan(content: Content, contrasts: int = 0) -> Iterator[tuple[str, ThemeInfo, int, int, list[Order]]]:
    """The plans for notes of every number of mistakes one slot may be dealt from up to the most notes may hold, with
    ``contrasts`` contrast entries, at every level, over every count and seed, each with a line that says which plan it
    is, the notes' theme, the count asked for and the seed."""
    _fewest, most = MISTAKES
    for number in range(SLOT_FEWEST, most + 1):
        for level in Level:
            if number < (2 if level <= Level.A2 else 3):  # fewer than an order's wrong options: plan_orders refuses
                continue
            info = with_mistakes(content, number, contrasts, level=level)
            for count in COUNTS:
                for seed in SEEDS:
                    where = (
                        f"{number} mistakes, {contrasts} contrast entries, {level.label}, {count} orders, seed {seed}"
                    )
                    yield where, info, count, seed, plan_orders(info, count, ONE, seed)


def contrast_plans(content: Content) -> Iterator[tuple[str, ThemeInfo, int, int, list[Order]]]:
    """The plans of ``every_plan`` for notes holding each number of contrast entries in ``CONTRASTS``."""
    for contrasts in CONTRASTS:
        yield from every_plan(content, contrasts)


def import_copy(path: Path, source: str) -> None:
    """Write ``source`` to ``path`` and import it as a module of its own, leaving ``sys.modules`` as it was."""
    path.write_text(source)
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None and spec.loader is not None
    spec.loader.exec_module(importlib.util.module_from_spec(spec))


def test_orders_carry_the_theme_and_the_right_number_of_different_mistakes(content):
    info = info_with_notes(content, THEME)
    tags = {mistake.tag for mistake in info.notes.mistakes}
    orders = plan_orders(info, 12, ONE, seed=3)
    assert len(orders) == 12
    for order in orders:
        assert order.theme_id == THEME
        assert len(set(order.mistakes)) == len(order.mistakes) == order.options - 1
        assert set(order.mistakes) <= tags
    for where, shaped, count, _seed, orders in every_plan(content):
        tags = {mistake.tag for mistake in shaped.notes.mistakes}
        assert len(orders) == count, where
        assert all(len(set(o.mistakes)) == len(o.mistakes) == o.options - 1 for o in orders), where
        assert all(set(o.mistakes) <= tags for o in orders), where


@pytest.mark.parametrize("level, options", [(Level.A0, 3), (Level.A2, 3), (Level.B1, 4), (Level.C2, 4)])
def test_three_options_up_to_a2_and_four_from_b1(content, level, options):
    orders = plan_orders(info_with_notes(content, THEME, level=level), 10, ONE, seed=1)
    assert [order.options for order in orders] == [options] * 10


def test_every_mistake_is_used_about_as_often_as_any_other(content):
    """The dealing, seen in notes without a contrast entry: a contrast order may change it (see the contrast tests)."""
    info = info_with_notes(content, THEME, contrast=())
    used = Counter(tag for order in plan_orders(info, 20, ONE, seed=5) for tag in order.mistakes)
    times = [used[mistake.tag] for mistake in info.notes.mistakes]
    assert max(times) - min(times) <= 1
    for where, shaped, _count, _seed, orders in every_plan(content):
        assert all(len(set(order.mistakes)) == len(order.mistakes) for order in orders), where  # no tag twice
        used = Counter(tag for order in orders for tag in order.mistakes)
        times = [used[mistake.tag] for mistake in shaped.notes.mistakes]  # a mistake never used counts 0
        assert max(times) - min(times) <= 1, where


def test_the_mistakes_that_meet_in_one_order_change_from_lap_to_lap(content):
    info = with_mistakes(content, 6, level=Level.B1)  # two orders take one lap whole: a fixed ring would give 2 sets
    for seed in SEEDS:
        orders = plan_orders(info, 40, ONE, seed)
        assert len({frozenset(order.mistakes) for order in orders}) > 2, f"seed {seed}"


def test_no_kind_twice_in_a_row_and_only_kinds_the_type_allows(content):
    for kind_type in ThemeType:
        allowed = set(KINDS_FOR[kind_type])
        assert len(allowed) == len(KINDS_FOR[kind_type]) > 1  # several kinds, so none may come twice in a row
        for level in Level:
            info = info_with_notes(content, THEME, type=kind_type, level=level)
            assert {order.kind for order in plan_orders(info, 20, ONE, seed=0)} == allowed  # every kind takes turns
            for count in COUNTS:
                for seed in SEEDS:
                    kinds = [order.kind for order in plan_orders(info, count, ONE, seed)]
                    where = f"{kind_type}, {level.label}, {count} orders, seed {seed}: {kinds}"
                    assert set(kinds) <= allowed, where
                    assert all(kind != after for kind, after in pairwise(kinds)), where


@pytest.mark.parametrize(
    "kinds, says",
    [
        ("(ExerciseKind.PICK_WORD, ExerciseKind.PICK_SENTENCE)", "pick_sentence"),  # pick_word twice once it is spent
        ("(ExerciseKind.PICK_SENTENCE,)", "pick_sentence"),  # nothing left to take its turn once it is spent: a hang
        ("(ExerciseKind.PICK_WORD, ExerciseKind.FILL_GAP, ExerciseKind.PICK_WORD)", "twice"),  # pick_word twice
    ],
)
def test_a_table_of_kinds_that_could_repeat_a_kind_or_hang_stops_the_import(kinds, says, tmp_path):
    """A copy of the module imports as it is, and a copy with a table of kinds that breaks the table's rule does not."""
    source = Path(orders_module.__file__).read_text()
    entry = "ThemeType.COLLOCATIONS: (ExerciseKind.PICK_WORD, ExerciseKind.FILL_GAP)"
    assert entry in source
    import_copy(tmp_path / "orders_as_it_is.py", source)
    with pytest.raises(ValueError, match=says):
        import_copy(
            tmp_path / "orders_with_a_broken_table.py", source.replace(entry, f"ThemeType.COLLOCATIONS: {kinds}")
        )


def test_pick_sentence_is_at_most_one_in_five_up_to_a2(content):
    info = info_with_notes(content, EASY)
    assert info.theme.level == Level.A1 and ExerciseKind.PICK_SENTENCE in KINDS_FOR[info.notes.type]
    kinds = [order.kind for order in plan_orders(info, 20, ONE, seed=0)]
    assert 0 < kinds.count(ExerciseKind.PICK_SENTENCE) <= 4
    for kind_type in (ThemeType.GRAMMAR, ThemeType.USAGE):
        for level in (Level.A0, Level.A1, Level.A2):
            shaped = info_with_notes(content, EASY, type=kind_type, level=level)
            for count in COUNTS:
                for seed in SEEDS:
                    kinds = [order.kind for order in plan_orders(shaped, count, ONE, seed)]
                    where = f"{kind_type}, {level.label}, {count} orders, seed {seed}: {kinds}"
                    assert len(kinds) == count, where  # its place goes to another kind, not dropped
                    assert kinds.count(ExerciseKind.PICK_SENTENCE) <= count // PICK_SENTENCE_SHARE, where
    above = [order.kind for order in plan_orders(info_with_notes(content, EASY, level=Level.B1), 20, ONE, seed=0)]
    assert above.count(ExerciseKind.PICK_SENTENCE) > 4  # from B1 it takes every turn of its own


def test_interests_take_turns(content):
    info = info_with_notes(content, THEME)
    orders = plan_orders(info, 7, ["general", "tech"], seed=2)
    assert [order.interest for order in orders] == ["general", "tech", "general", "tech", "general", "tech", "general"]
    three = ["lol", "medicine", "interviews"]
    assert [order.interest for order in plan_orders(info, 7, three, seed=9)] == [*three, *three, "lol"]


def test_every_fourth_order_is_a_contrast_only_when_the_notes_name_one(content):
    named = info_with_notes(content, THEME)
    assert named.notes.contrast
    orders = plan_orders(named, 12, ONE, seed=4)
    assert [number for number, order in enumerate(orders, 1) if order.contrast] == [4, 8, 12]
    unnamed = info_with_notes(content, THEME, contrast=())
    for count in COUNTS:
        for seed in SEEDS:
            every_fourth = [number % CONTRAST_EVERY == 0 for number in range(1, count + 1)]
            assert [order.contrast for order in plan_orders(named, count, ONE, seed)] == every_fourth
            assert not any(order.contrast for order in plan_orders(unnamed, count, ONE, seed))


def test_every_contrast_order_holds_a_contrast_entry_s_tag(content):
    info = info_with_notes(content, THEME)
    [entry] = info.notes.contrast
    assert all(entry.tag in order.mistakes for order in plan_orders(info, 12, ONE, seed=4) if order.contrast)
    for where, shaped, count, _seed, orders in contrast_plans(content):
        tied = {entry.tag for entry in shaped.notes.contrast}
        assert [order.contrast for order in orders] == [n % CONTRAST_EVERY == 0 for n in range(1, count + 1)], where
        assert all(tied & set(order.mistakes) for order in orders if order.contrast), where


def test_every_contrast_entry_is_used_when_the_plan_has_room(content):
    """The entries take turns from a seeded point, one to each contrast order, so a plan with at least as many contrast
    orders as entries uses every entry."""
    starts: dict[int, set[int]] = {contrasts: set() for contrasts in CONTRASTS}  # by number of entries
    for where, shaped, _count, _seed, orders in contrast_plans(content):
        tied = [entry.tag for entry in shaped.notes.contrast]
        hands = [order.mistakes for order in orders if order.contrast]
        turns = [  # the entries a rotation could begin with, holding in each contrast order the tag of its turn
            start
            for start in range(len(tied))
            if all(tied[(start + number) % len(tied)] in hand for number, hand in enumerate(hands))
        ]
        assert turns, where
        if len(hands) >= len(tied):
            assert all(any(tag in hand for hand in hands) for tag in tied), where
        if hands and len(turns) == 1:
            starts[len(tied)] |= set(turns)
    assert starts == {contrasts: set(range(contrasts)) for contrasts in CONTRASTS}  # the seed sets the first turn


def test_an_order_s_tags_still_differ_after_the_replacement(content):
    replaced = 0
    for where, shaped, count, seed, orders in contrast_plans(content):
        tags = {mistake.tag for mistake in shaped.notes.mistakes}
        assert all(len(set(o.mistakes)) == len(o.mistakes) == o.options - 1 for o in orders), where
        assert all(set(o.mistakes) <= tags for o in orders), where
        dealt = plan_orders(without_contrast(shaped), count, ONE, seed)  # the same dealing, with nothing replaced
        for order, before in zip(orders, dealt, strict=True):
            assert order.mistakes[:-1] == before.mistakes[:-1], where  # only the last tag dealt may give way
            assert order.contrast or order.mistakes == before.mistakes, where
            replaced += order.mistakes != before.mistakes
    assert replaced > 0  # the sweep holds orders whose last tag gave way


def test_the_balance_holds_within_one_plus_twice_the_contrast_orders(content):
    """The dealing differs by at most one, and a contrast order moves at most one use from one tag to another, which
    widens the gap between two tags by at most two."""
    for where, shaped, _count, _seed, orders in contrast_plans(content):
        used = Counter(tag for order in orders for tag in order.mistakes)
        times = [used[mistake.tag] for mistake in shaped.notes.mistakes]  # a mistake never used counts 0
        assert max(times) - min(times) <= 1 + 2 * sum(order.contrast for order in orders), where


def test_the_same_seed_gives_the_same_orders_and_another_seed_others(content):
    info = info_with_notes(content, THEME)
    interests = ["general", "tech"]
    assert plan_orders(info, 12, interests, seed=7) == plan_orders(info, 12, interests, seed=7)
    plans = [plan_orders(info, 12, interests, seed) for seed in range(40)]
    assert len({tuple(plan) for plan in plans}) > 1
    # the seed sets where the kind cycle starts and how the mistakes are dealt
    assert {plan[0].kind for plan in plans} == set(KINDS_FOR[info.notes.type])
    assert {plan[0].mistakes[0] for plan in plans} == {mistake.tag for mistake in info.notes.mistakes}


def test_the_orders_do_not_depend_on_the_process(content, tmp_path):
    """No order of a set reaches the plan: processes with different hash seeds plan the same orders."""
    info = info_with_notes(content, THEME)  # handed to the child pickled: data this test made itself
    script = (
        "import pickle, sys\n"
        "from coach.pipeline.orders import plan_orders\n"
        "print(repr(plan_orders(pickle.load(sys.stdin.buffer), 12, ['general', 'tech'], 7)))\n"
    )
    expected = repr(plan_orders(info, 12, ["general", "tech"], 7))
    for hash_seed in ("1", "2"):
        done = subprocess.run(
            [sys.executable, "-c", script],
            input=pickle.dumps(info),
            cwd=tmp_path,
            env={"PATH": os.environ["PATH"], "PYTHONPATH": str(SRC), "PYTHONHASHSEED": hash_seed},
            capture_output=True,
            check=False,
        )
        assert done.returncode == 0, done.stderr.decode()
        assert done.stdout.decode().strip() == expected


@pytest.mark.parametrize(
    "case",
    ["no-notes", "no-interests", "unknown-interest", "negative-count", "no-usable-slot", "contrast-tag-not-a-mistake"],
)
def test_what_cannot_be_planned_is_refused(content, case):
    info = info_with_notes(content, THEME)  # B1: an order has three wrong options
    first, second, third, *_rest = info.notes.mistakes
    alone = (first, replace(second, slot="b"), replace(third, slot="c"))  # three slots of one mistake each
    stray = (Contrast("the past simple", "no-such-tag"),)  # a contrast order would hold a tag the notes do not hold
    planned, count, interests, says = {
        "no-notes": (replace(info, notes=None), 4, ONE, "no writer notes"),
        "no-interests": (info, 4, [], "interest"),
        "unknown-interest": (info, 4, ["general", "cooking"], "cooking"),
        "negative-count": (info, -1, ONE, "negative"),
        "no-usable-slot": (replace(info, notes=replace(info.notes, mistakes=alone, contrast=())), 4, ONE, "no slot"),
        "contrast-tag-not-a-mistake": (replace(info, notes=replace(info.notes, contrast=stray)), 4, ONE, "no-such-tag"),
    }[case]
    with pytest.raises(ValueError, match=says):
        plan_orders(planned, count, interests, seed=0)


@pytest.mark.parametrize(
    "case",
    [
        "no-notes",
        "no-usable-slot",
        "negative-k",
        "unknown-interest",
        "topic-key-without-its-topic",
        "another-topic",
        "built-in-interest-with-a-topic",
    ],
)
def test_what_next_order_cannot_deal_is_refused(content, case):
    info = info_with_notes(content, THEME)
    first, second, *_rest = info.notes.mistakes
    alone = replace(info, notes=replace(info.notes, mistakes=(first, replace(second, slot="b")), contrast=()))
    chess = OwnTopic(topic_key("chess") or "", "chess", medical=False)
    dealt, interest, k, topic, says = {
        "no-notes": (replace(info, notes=None), "general", 0, None, "no writer notes"),
        "no-usable-slot": (alone, "general", 0, None, "no slot"),
        "negative-k": (info, "general", -1, None, "negative"),
        "unknown-interest": (info, "cooking", 0, None, "cooking"),
        "topic-key-without-its-topic": (info, DOTA.key, 0, None, DOTA.key),  # a topic's key, but no topic is given
        "another-topic": (info, DOTA.key, 0, chess, DOTA.key),  # the topic given is another one
        "built-in-interest-with-a-topic": (info, "general", 0, DOTA, "general"),  # the order would say two things
    }[case]
    with pytest.raises(ValueError, match=says):
        next_order(dealt, interest, k, seed=0, topic=topic)


def test_an_own_topic_s_orders_carry_the_topic_and_its_key(content):
    info = info_with_notes(content, THEME)
    orders = [next_order(info, DOTA.key, k, seed=4, topic=DOTA) for k in range(12)]
    assert all(order.interest == DOTA.key and order.topic == DOTA for order in orders)
    built_in = [next_order(info, "general", k, seed=4) for k in range(12)]
    assert all(order.topic is None for order in built_in)
    # the interest only names where an order is set: the same seed deals the same orders for a topic and for "general"
    assert [replace(order, interest="general", topic=None) for order in orders] == built_in


def test_the_sequence_is_endless_and_each_prefix_stays_as_it_was(content):
    """``next_order`` deals the k-th order of one endless sequence: the orders up to k never change as k grows, and
    ``plan_orders`` is that sequence's first orders, the interests taking turns."""
    shapes = [
        [(MAIN_SLOT, 4)],
        [(MAIN_SLOT, SLOT_FEWEST)],
        [("a", 3), ("b", 2), ("c", 1)],
        [("a", 2), ("b", 2), ("c", 4)],
    ]
    for slots in shapes:
        for level in (Level.A1, Level.B1):
            info = with_slots(content, slots, contrasts=2, level=level)
            for seed in range(3):
                endless = plan_orders(info, ENDLESS, ONE, seed)
                where = f"{slots}, {level.label}, seed {seed}"
                assert [next_order(info, "general", k, seed) for k in range(ENDLESS)] == endless, where
                for count in (0, 1, 7, 30):
                    assert plan_orders(info, count, ONE, seed) == endless[:count], where
                interests = ["general", "tech", "lol"]
                dealt = [next_order(info, interests[n % 3], n, seed) for n in range(20)]
                assert plan_orders(info, 20, interests, seed) == dealt, where


def every_slotted_plan(content: Content, contrasts: int = 0) -> Iterator[tuple[str, ThemeInfo, list[Order]]]:
    """The first ``ENDLESS`` orders for notes of several shapes of slots, with ``contrasts`` contrast entries, at every
    level and every seed of ``SEEDS``, each with a line that says which they are."""
    shapes = [
        [("a", 3), ("b", 2), ("c", 1)],
        [("a", 2), ("b", 2)],
        [("a", 1), ("b", 5), ("c", 2)],
        [("a", 4), ("b", 4)],
    ]
    for slots in shapes:
        for level in Level:
            info = with_slots(content, slots, contrasts, level=level)
            for seed in SEEDS:
                yield (
                    f"{slots}, {contrasts} contrast entries, {level.label}, seed {seed}",
                    info,
                    plan_orders(info, ENDLESS, ONE, seed),
                )


def test_every_order_takes_its_mistakes_from_one_slot_of_two_or_more(content):
    for contrasts in (0, 3):
        for where, info, orders in every_slotted_plan(content, contrasts):
            slots = slot_of(info)
            sizes = Counter(slots.values())
            easy = info.theme.level <= Level.A2
            for order in orders:
                [slot] = {slots[tag] for tag in order.mistakes}  # one slot
                assert sizes[slot] >= SLOT_FEWEST, where  # a slot of one mistake is never dealt from
                assert len(set(order.mistakes)) == len(order.mistakes) == order.options - 1, where
                assert order.options == min(3 if easy else 4, sizes[slot] + 1), where
            used = {slots[tag] for order in orders for tag in order.mistakes}
            assert used == {slot for slot, size in sizes.items() if size >= SLOT_FEWEST}, where


@pytest.mark.parametrize("level", list(Level))
def test_a_slot_of_two_gives_three_options_at_every_level(content, level):
    info = with_mistakes(content, SLOT_FEWEST, contrasts=1, level=level)
    tags = {mistake.tag for mistake in info.notes.mistakes}
    for seed in SEEDS:
        orders = plan_orders(info, 30, ONE, seed)
        assert all(order.options == 3 and set(order.mistakes) == tags for order in orders)


def test_slots_take_turns_in_proportion_to_their_size(content):
    """Each round of turns, as many as the usable slots hold mistakes together, gives each slot as many turns as it
    holds mistakes, so every prefix of whole rounds uses the slots exactly in proportion to their size."""
    for where, info, orders in every_slotted_plan(content):
        slots = slot_of(info)
        sizes = {slot: size for slot, size in Counter(slots.values()).items() if size >= SLOT_FEWEST}
        turn = sum(sizes.values())
        dealt = [slots[order.mistakes[0]] for order in orders]
        for rounds in range(1, len(dealt) // turn + 1):
            assert Counter(dealt[: rounds * turn]) == {slot: rounds * size for slot, size in sizes.items()}, where


def test_within_a_slot_every_mistake_is_used_about_as_often_as_any_other(content):
    for where, info, orders in every_slotted_plan(content):
        slots = slot_of(info)
        for slot in {slots[order.mistakes[0]] for order in orders}:
            used = Counter(tag for order in orders for tag in order.mistakes if slots[tag] == slot)
            times = [used[tag] for tag, its in slots.items() if its == slot]
            assert max(times) - min(times) <= 1, f"{where}, slot {slot}"


def test_a_contrast_order_holds_an_entry_of_its_own_slot_and_every_entry_is_used(content):
    """Every fourth order is a contrast when its slot holds the tag of a contrast entry; that slot's entries take turns
    in its contrast orders, so each entry of a slot that is dealt from is used."""
    for where, info, orders in every_slotted_plan(content, contrasts=4):
        slots = slot_of(info)
        sizes = Counter(slots.values())
        tied = {entry.tag for entry in info.notes.contrast}
        for number, order in enumerate(orders):
            slot = slots[order.mistakes[0]]
            can = number % CONTRAST_EVERY == CONTRAST_EVERY - 1 and any(slots[tag] == slot for tag in tied)
            assert order.contrast == can, f"{where}, order {number}"
            assert not order.contrast or tied & set(order.mistakes), f"{where}, order {number}"
        used = {tag for order in orders if order.contrast for tag in order.mistakes if tag in tied}
        assert used == {tag for tag in tied if sizes[slots[tag]] >= SLOT_FEWEST}, where


def test_pick_sentence_is_at_most_one_in_five_in_every_prefix_up_to_a2(content):
    for slots in ([(MAIN_SLOT, 4)], [("a", 2), ("b", 3)]):
        for level in (Level.A0, Level.A1, Level.A2):
            info = with_slots(content, slots, level=level)
            for seed in SEEDS:
                kinds = [order.kind for order in plan_orders(info, ENDLESS, ONE, seed)]
                for count in range(ENDLESS + 1):
                    assert kinds[:count].count(ExerciseKind.PICK_SENTENCE) <= count // PICK_SENTENCE_SHARE
                # its turns are not lost: it falls behind its share by at most the one turn still to come
                assert kinds.count(ExerciseKind.PICK_SENTENCE) >= ENDLESS // PICK_SENTENCE_SHARE - 1
                assert all(kind != after for kind, after in pairwise(kinds))


def test_notes_without_slots_keep_today_s_kinds_and_contrast_from_b1(content):
    """Notes stored before slots existed read as one slot, "main": from B1, where pick_sentence takes every turn of
    its own, the kinds take turns from the place ``Random(seed)`` draws first, as before slots, and every fourth order
    is a contrast."""
    info = info_with_notes(content, THEME)
    kinds = KINDS_FOR[info.notes.type]
    for seed in SEEDS:
        first = random.Random(seed).randrange(len(kinds))
        orders = plan_orders(info, 12, ONE, seed)
        assert [order.kind for order in orders] == [kinds[(first + n) % len(kinds)] for n in range(12)]
        assert [order.contrast for order in orders] == [n % CONTRAST_EVERY == CONTRAST_EVERY - 1 for n in range(12)]
