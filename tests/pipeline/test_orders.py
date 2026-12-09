"""Orders say what each exercise on a theme must be: its kind, the interest it is set in, how many options it has,
which of the theme's mistakes go into its wrong options, and whether it contrasts the theme with a form it is confused
with. Each balance rule is checked on the brief's example and then over many counts, seeds and shapes of notes."""

import os
import pickle
import subprocess
import sys
from collections import Counter
from dataclasses import replace
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

from coach.content.model import Content, ExerciseKind, ThemeInfo, ThemeType
from coach.engine.levels import Level
from coach.pipeline.orders import CONTRAST_EVERY, KINDS_FOR, PICK_SENTENCE_SHARE, plan_orders
from coach.store.notes import usable_tags
from tests.pipeline.samples import info_with_notes, notes_for

THEME = "b1-present-perfect"  # B1
EASY = "a1-present-simple"  # A1
SRC = Path(__file__).resolve().parents[2] / "src"
COUNTS = range(31)  # every count from none to past a whole turn of any ring and any kind cycle
SEEDS = range(8)
ONE = ["general"]


def with_mistakes(content: Content, number: int, **changes: Any) -> ThemeInfo:
    """THEME with notes holding ``number`` mistakes, on the tags it may use, in map order; ``changes`` as for
    ``info_with_notes``."""
    sample = notes_for(content, THEME).mistakes[0]
    tags = list(usable_tags(content, THEME))[:number]
    assert len(tags) == number
    return info_with_notes(content, THEME, mistakes=tuple(replace(sample, tag=tag) for tag in tags), **changes)


def test_orders_carry_the_theme_and_the_right_number_of_different_mistakes(content):
    info = info_with_notes(content, THEME)
    tags = {mistake.tag for mistake in info.notes.mistakes}
    orders = plan_orders(info, 12, ONE, seed=3)
    assert len(orders) == 12
    for order in orders:
        assert order.theme_id == THEME
        assert len(set(order.mistakes)) == len(order.mistakes) == order.options - 1
        assert set(order.mistakes) <= tags
    for number in (3, 4, 8):
        for level in (Level.A0, Level.A2, Level.B1, Level.C2):
            shaped = with_mistakes(content, number, level=level)
            tags = {mistake.tag for mistake in shaped.notes.mistakes}
            for count in COUNTS:
                for seed in SEEDS:
                    orders = plan_orders(shaped, count, ONE, seed)
                    where = f"{number} mistakes, {level.label}, {count} orders, seed {seed}"
                    assert len(orders) == count, where
                    assert all(len(set(o.mistakes)) == len(o.mistakes) == o.options - 1 for o in orders), where
                    assert all(set(o.mistakes) <= tags for o in orders), where


@pytest.mark.parametrize("level, options", [(Level.A0, 3), (Level.A2, 3), (Level.B1, 4), (Level.C2, 4)])
def test_three_options_up_to_a2_and_four_from_b1(content, level, options):
    orders = plan_orders(info_with_notes(content, THEME, level=level), 10, ONE, seed=1)
    assert [order.options for order in orders] == [options] * 10


def test_every_mistake_is_used_about_as_often_as_any_other(content):
    info = info_with_notes(content, THEME)
    used = Counter(tag for order in plan_orders(info, 20, ONE, seed=5) for tag in order.mistakes)
    times = [used[mistake.tag] for mistake in info.notes.mistakes]
    assert max(times) - min(times) <= 1
    for number in (3, 4, 5, 8):
        for level in (Level.A2, Level.B1):
            shaped = with_mistakes(content, number, level=level)
            for count in COUNTS:
                for seed in SEEDS:
                    used = Counter(tag for order in plan_orders(shaped, count, ONE, seed) for tag in order.mistakes)
                    times = [used[mistake.tag] for mistake in shaped.notes.mistakes]  # a mistake never used counts 0
                    assert max(times) - min(times) <= 1, (
                        f"{number} mistakes, {level.label}, {count} orders, seed {seed}"
                    )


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


def test_the_same_seed_gives_the_same_orders_and_another_seed_others(content):
    info = info_with_notes(content, THEME)
    interests = ["general", "tech"]
    assert plan_orders(info, 12, interests, seed=7) == plan_orders(info, 12, interests, seed=7)
    plans = [plan_orders(info, 12, interests, seed) for seed in range(40)]
    assert len({tuple(plan) for plan in plans}) > 1
    # the seed sets where the kind cycle starts and where the ring of mistakes starts
    assert {plan[0].kind for plan in plans} == set(KINDS_FOR[info.notes.type])
    assert {plan[0].mistakes[0] for plan in plans} == {mistake.tag for mistake in info.notes.mistakes}


def test_the_orders_do_not_depend_on_the_process(content, tmp_path):
    """No order of a set or a dict reaches the plan: processes with different hash seeds plan the same orders."""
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
            check=True,
        )
        assert done.stdout.decode().strip() == expected


@pytest.mark.parametrize("case", ["no-notes", "no-interests", "unknown-interest"])
def test_what_cannot_be_planned_is_refused(content, case):
    info = info_with_notes(content, THEME)
    planned, interests, says = {
        "no-notes": (replace(info, notes=None), ONE, THEME),
        "no-interests": (info, [], "interest"),
        "unknown-interest": (info, ["general", "cooking"], "cooking"),
    }[case]
    with pytest.raises(ValueError, match=says):
        plan_orders(planned, 4, interests, seed=0)
