"""What the writer hands back for an order: a candidate exercise, in the shape the AI's answer takes. An accepted draft
becomes an exercise of the bot's own, its options in an order the seed alone decides."""

import random

from pydantic import BaseModel

from coach.content.model import Exercise, ExerciseKind, Option, ThemeInfo
from coach.pipeline.orders import Order

GAP = "___"  # the gap in the sentence of a fill_gap or pick_word exercise: exactly three underscores
_FINAL_STOPS = (".", "!", "?")


class OptionDraft(BaseModel):
    text: str
    right: bool
    tag: str | None  # null on the right option; on a wrong one, the tag of the order's mistake it makes
    why_ru: str  # one line in Russian: why this option is right, or which rule it breaks
    why_en: str  # the same line in English


class CandidateDraft(BaseModel):
    sentence: str  # with GAP for fill_gap and pick_word; a Russian cue for pick_sentence
    full_sentence: str
    options: list[OptionDraft]
    translation_ru: str | None  # at A0 and A1 only
    gloss: str | None  # "word — значение", or null
    # null; for an own topic, why no natural exercise can be set in it, in one line. Last, with a default, so that a
    # draft stored before it existed still reads; OpenAI's strict schema makes it required all the same.
    unfit: str | None = None


def normalise(text: str) -> str:
    """``text`` as two sentences are compared for sameness: casefolded, every run of spaces made one space, stripped,
    and one final ".", "!" or "?" dropped."""
    normal = " ".join(text.casefold().split())
    if normal.endswith(_FINAL_STOPS):
        normal = normal[:-1].rstrip()
    return normal


def stock_text(kind: ExerciseKind, sentence: str, full_sentence: str) -> str:
    """What tells an exercise of ``kind`` from the others in stock, as it is written: its full sentence; for pick_reply,
    whose full sentence is the reply alone, the remark, a space and the reply, since one reply answers many remarks."""
    return f"{sentence} {full_sentence}" if kind is ExerciseKind.PICK_REPLY else full_sentence


def stock_key(kind: ExerciseKind, sentence: str, full_sentence: str) -> str:
    """``stock_text`` normalised: two exercises with the same key are the same exercise. The free checks' duplicate
    rule and the pilot, keying the exercises in stock and checking a draft at its acceptance, all use this key, so that
    they never disagree."""
    return normalise(stock_text(kind, sentence, full_sentence))


def to_exercise(order: Order, draft: CandidateDraft, info: ThemeInfo, key: str, seed: int) -> Exercise:
    """The exercise ``draft`` writes for ``order``, keyed ``key`` and not yet stored (id 0): its theme, kind, interest
    and contrast are the order's, its ``term_en`` the English title of ``info``'s theme, and its options are the draft's
    in an order mixed by ``seed``; the same seed gives the same order in every process."""
    options = [Option(o.text, o.right, o.tag, o.why_ru, o.why_en) for o in draft.options]
    random.Random(seed).shuffle(options)
    return Exercise(
        0,
        key,
        order.theme_id,
        order.kind,
        order.interest,
        order.contrast,
        draft.sentence,
        draft.full_sentence,
        tuple(options),
        draft.translation_ru,
        draft.gloss,
        info.title_en,
    )
