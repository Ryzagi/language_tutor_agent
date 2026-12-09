"""A written candidate: the sameness of two sentences, and an accepted draft turned into an exercise of the bot's own,
with its options in an order the seed alone decides."""

import os
import pickle
import subprocess
import sys
from pathlib import Path

import pytest

from coach.content.model import ExerciseKind
from coach.pipeline.candidate import normalise, stock_key, stock_text, to_exercise
from tests.pipeline.samples import draft_for, info_with_notes, order_for

EASY = "a1-present-simple"  # A1: three options
THEME = "b1-present-perfect"  # B1: four options
SRC = Path(__file__).resolve().parents[2] / "src"


@pytest.mark.parametrize(
    "text, normal",
    [
        ("She walks to work.", "she walks to work"),
        ("  SHE   walks\tto work!  ", "she walks to work"),
        ("Do you walk?", "do you walk"),
        ("Really?!", "really?"),  # one final stop only
        ("Wait .", "wait"),
        ("Straße", "strasse"),  # casefolded, not only lowercased
        ("e.g. this", "e.g. this"),
    ],
)
def test_normalise_casefolds_collapses_spaces_and_drops_one_final_stop(text, normal):
    assert normalise(text) == normal


def test_a_reply_is_kept_apart_by_its_remark_and_every_other_kind_by_its_full_sentence():
    reply = ExerciseKind.PICK_REPLY
    assert stock_text(reply, "Did you see it?", "Yes, I did.") == "Did you see it? Yes, I did."
    assert stock_key(reply, "Did you see it?", "Yes, I did.") == "did you see it? yes, i did"
    assert stock_key(reply, " did you SEE it? ", "Yes, I did") == stock_key(reply, "Did you see it?", "Yes, I did.")
    assert stock_key(reply, "Did you call her?", "Yes, I did.") != stock_key(reply, "Did you see it?", "Yes, I did.")
    for kind in [kind for kind in ExerciseKind if kind is not reply]:
        assert stock_text(kind, "She ___ there.", "She lives there.") == "She lives there.", kind
        assert stock_key(kind, "She ___ there.", "She lives there.") == normalise("She lives there."), kind
        assert stock_key(kind, "Она живёт там?", "She lives there.") == stock_key(kind, "", "SHE LIVES THERE"), kind


@pytest.mark.parametrize("kind", list(ExerciseKind))
def test_the_exercise_keeps_everything_the_draft_and_the_order_say(content, kind):
    info = info_with_notes(content, EASY)
    order = order_for(info, kind, interest="tech", contrast=True)
    draft = draft_for(order, info)
    exercise = to_exercise(order, draft, info, "writer-a1-present-simple-7", seed=3)
    assert (exercise.id, exercise.key) == (0, "writer-a1-present-simple-7")
    assert (exercise.theme_id, exercise.kind, exercise.interest, exercise.contrast) == (EASY, kind, "tech", True)
    assert (exercise.sentence, exercise.full_sentence) == (draft.sentence, draft.full_sentence)
    assert (exercise.translation_ru, exercise.gloss) == (draft.translation_ru, draft.gloss)
    assert exercise.term_en == info.title_en
    assert sorted((o.text, o.right, o.tag, o.why_ru, o.why_en) for o in exercise.options) == sorted(
        (o.text, o.right, o.tag, o.why_ru, o.why_en) for o in draft.options
    )
    assert isinstance(exercise.options, tuple) and len(exercise.options) == len(draft.options)


@pytest.mark.parametrize("theme_id", [EASY, THEME])
def test_the_right_option_lands_on_every_position_across_seeds(content, theme_id):
    info = info_with_notes(content, theme_id)
    order = order_for(info)
    draft = draft_for(order, info)
    positions = {
        next(i for i, o in enumerate(to_exercise(order, draft, info, "k", seed).options) if o.right)
        for seed in range(40)
    }
    assert positions == set(range(order.options))


def test_the_same_seed_gives_the_same_option_order(content, tmp_path):
    """Within a process and across processes with different hash seeds; another seed may give another order."""
    info = info_with_notes(content, THEME)
    order = order_for(info)
    draft = draft_for(order, info)
    texts = [[o.text for o in to_exercise(order, draft, info, "k", seed).options] for seed in range(10)]
    assert texts == [[o.text for o in to_exercise(order, draft, info, "k", seed).options] for seed in range(10)]
    assert len({tuple(t) for t in texts}) > 1
    script = (
        "import pickle, sys\n"
        "from coach.pipeline.candidate import to_exercise\n"
        "order, draft, info = pickle.load(sys.stdin.buffer)\n"
        "print([o.text for o in to_exercise(order, draft, info, 'k', 7).options])\n"
    )
    for hash_seed in ("1", "2"):
        done = subprocess.run(
            [sys.executable, "-c", script],
            input=pickle.dumps((order, draft, info)),  # data this test made itself
            cwd=tmp_path,
            env={"PATH": os.environ["PATH"], "PYTHONPATH": str(SRC), "PYTHONHASHSEED": hash_seed},
            capture_output=True,
            check=False,
        )
        assert done.returncode == 0, done.stderr.decode()
        assert done.stdout.decode().strip() == repr(texts[7])
