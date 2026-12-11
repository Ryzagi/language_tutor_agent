"""Orders say what each exercise on a theme must be: its kind, the interest it is set in, how many options it has,
which of the theme's mistakes go into its wrong options, and whether it contrasts the theme with a form it is confused
with. Each balance rule is checked on the brief's example and then over many counts, seeds and shapes of notes."""

import importlib.util
import os
import pickle
import subprocess
import sys
from collections import Counter
from collections.abc import Iterator
from dataclasses import replace
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

from coach.content.model import Content, Contrast, ExerciseKind, ThemeInfo, ThemeType
from coach.engine.levels import Level
from coach.pipeline import orders as orders_module
from coach.pipeline.orders import CONTRAST_EVERY, KINDS_FOR, PICK_SENTENCE_SHARE, Order, plan_orders
from coach.store.notes import MISTAKES, usable_tags
from tests.pipeline.samples import info_with_notes, notes_for

THEME = "b1-present-perfect"  # B1
EASY = "a1-present-simple"  # A1
SRC = Path(__file__).resolve().parents[2] / "src"
COUNTS = range(31)  # every count from none to past several laps of any notes' mistakes and any kind cycle
SEEDS = range(8)
ONE = ["general"]
CONTRASTS = range(1, 4)  # the numbers of contrast entries the sweeps of contrast orders try


def with_mistakes(content: Content, number: int, contrasts: int = 0, **changes: Any) -> ThemeInfo:
    """THEME with notes holding ``number`` mistakes, on the tags it may use, in map order, and ``contrasts`` contrast
    entries, tied to the first mistakes; ``changes`` as for ``info_with_notes``."""
    sample = notes_for(content, THEME).mistakes[0]
    tags = list(usable_tags(content, THEME))[:number]
    assert len(tags) == number
    mistakes = tuple(replace(sample, tag=tag) for tag in tags)
    entries = tuple(Contrast(f"form {n}", tag) for n, tag in enumerate(tags[:contrasts], 1))
    return info_with_notes(content, THEME, mistakes=mistakes, contrast=entries, **changes)


def without_contrast(info: ThemeInfo) -> ThemeInfo:
    assert info.notes is not None
    return replace(info, notes=replace(info.notes, contrast=()))


def every_plan(content: Content, contrasts: int = 0) -> Iterator[tuple[str, ThemeInfo, int, int, list[Order]]]:
    """The plans for notes of every allowed number of mistakes, with ``contrasts`` contrast entries, at every level,
    over every count and seed, each with a line that says which plan it is, the notes' theme, the count asked for and
    the seed."""
    fewest, most = MISTAKES
    for number in range(fewest, most + 1):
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
    ["no-notes", "no-interests", "unknown-interest", "negative-count", "too-few-tags", "contrast-tag-not-a-mistake"],
)
def test_what_cannot_be_planned_is_refused(content, case):
    info = info_with_notes(content, THEME)  # B1: an order has three wrong options
    first, second, third, *_rest = info.notes.mistakes
    two_tags = (first, second, replace(third, tag=first.tag))  # three mistakes, but only two different tags
    stray = (Contrast("the past simple", "no-such-tag"),)  # a contrast order would hold a tag the notes do not hold
    planned, count, interests, says = {
        "no-notes": (replace(info, notes=None), 4, ONE, "no writer notes"),
        "no-interests": (info, 4, [], "interest"),
        "unknown-interest": (info, 4, ["general", "cooking"], "cooking"),
        "negative-count": (info, -1, ONE, "negative"),
        "too-few-tags": (replace(info, notes=replace(info.notes, mistakes=two_tags)), 4, ONE, "2 different"),
        "contrast-tag-not-a-mistake": (replace(info, notes=replace(info.notes, contrast=stray)), 4, ONE, "no-such-tag"),
    }[case]
    with pytest.raises(ValueError, match=says):
        plan_orders(planned, count, interests, seed=0)
