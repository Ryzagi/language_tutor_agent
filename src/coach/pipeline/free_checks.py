"""The checks on a written candidate that cost nothing: its structure, its lengths, the script of each text, the long
dash and whether its sentence is in stock already. They run before any paid check, and what they let through is what
a learner sees, so a draft that passes them has the shape the demo pack gives its kind, which the screens render."""

import re
from collections import Counter
from collections.abc import Collection, Mapping
from types import MappingProxyType

from coach.content.model import ExerciseKind, ThemeInfo
from coach.engine.levels import Level
from coach.pipeline.candidate import GAP, CandidateDraft, OptionDraft, normalise, stock_key
from coach.pipeline.orders import Order

# (default) the most characters a text may hold: a sentence; an option on a button (fill_gap and pick_word); an option
# listed under the sentence (the other kinds); an explanation line; a gloss; a translation
LIMITS: Mapping[str, int] = MappingProxyType(
    {"sentence": 160, "button": 20, "long_option": 90, "why": 240, "gloss": 80, "translation": 200}
)
DUPLICATE = "duplicate"  # the code of a draft whose exercise is in stock already
CODES: tuple[str, ...] = (  # every fault code ``faults`` can return, in the order of its rules
    "empty",
    "options-count",
    "one-right",
    "distinct",
    "tags",
    "gap",
    "full",
    "script",
    "dash",
    "length",
    "translation",
    "gloss",
    DUPLICATE,
)
_GAP_KINDS = frozenset({ExerciseKind.FILL_GAP, ExerciseKind.PICK_WORD})
_MEANING = " — "  # between a pick_meaning sentence and its meaning, and between a glossed word and its meaning
_LONG_DASHES = ("—", "–")  # never in English text (founder, 2026-12-08)
_CYRILLIC = re.compile("[Ѐ-ӿ]")
_LATIN = re.compile("[A-Za-z]")
_UNDERSCORES = re.compile("_+")  # a run of any length counts as a gap, so a gap of the wrong length is found too


def faults(order: Order, draft: CandidateDraft, info: ThemeInfo, taken: Collection[str]) -> list[str]:
    """The codes of every rule ``draft`` breaks as the exercise ``order`` asks for on the theme of ``info``, in the
    order of the rules below, which is that of ``CODES``; empty when it breaks none. ``taken`` holds the
    ``stock_key`` of every exercise in stock.

    - empty: no sentence, full sentence, option text or explanation line is blank.
    - options-count: as many options as the order asks for.
    - one-right: exactly one option is right.
    - distinct: no two option texts are the same after ``normalise``.
    - tags: the right option has no tag; the wrong options' tags are exactly the order's mistakes, one each.
    - gap: fill_gap and pick_word have exactly one gap in the sentence, written ``GAP``; the other kinds have none.
    - full: the full sentence is the sentence with its gap filled by the right option (fill_gap, pick_word), the right
      option's text (pick_sentence, pick_reply), or the sentence, " — " and the right option's text (pick_meaning).
      It fails when the gap is not one well-formed gap or not exactly one option is right: then it cannot be judged.
    - script: pick_sentence has a Russian cue and English options, pick_meaning an English sentence and Russian
      options, the other kinds an English sentence and options; every why_ru holds Cyrillic, and every why_en is an
      English line, which may quote a Russian word (ruled 2026-12-09).
    - dash: a text without Cyrillic, and any why_en, holds no long dash.
    - length: the sentence, the options and the explanation lines are within ``LIMITS``.
    - translation: at A0 and A1 a Russian translation within ``LIMITS``; from A2 none. A pick_meaning exercise has none
      at any level: its options are the Russian meanings, so a translation would be its answer (ruled 2026-12-09).
    - gloss: none, or "word — значение" within ``LIMITS``, with no long dash in its English word.
    - duplicate: the draft's ``stock_key`` is not in ``taken``: its normalised full sentence, and for pick_reply its
      remark with the reply.

    Raises RuntimeError when the rules judged here and ``CODES`` have drifted apart."""
    right = [o for o in draft.options if o.right]
    holds = {
        "empty": all(text.strip() for text in (draft.sentence, draft.full_sentence, *_option_lines(draft.options))),
        "options-count": len(draft.options) == order.options,
        "one-right": len(right) == 1,
        "distinct": len({normalise(o.text) for o in draft.options}) == len(draft.options),
        "tags": _tags_hold(order, draft.options),
        "gap": _gap_holds(order.kind, draft.sentence),
        "full": _full_holds(order.kind, draft, right),
        "script": _script_holds(order.kind, draft),
        "dash": _dash_holds(draft),
        "length": _length_holds(order.kind, draft),
        "translation": _translation_holds(order.kind, info.theme.level, draft.translation_ru),
        "gloss": _gloss_holds(draft.gloss),
        DUPLICATE: stock_key(order.kind, draft.sentence, draft.full_sentence) not in taken,
    }
    if tuple(holds) != CODES:  # a rule added or dropped here without CODES would reach the writer without its advice
        raise RuntimeError(f"faults judges {tuple(holds)}, but CODES lists {CODES}")
    return [code for code, held in holds.items() if not held]


def _cyrillic(text: str) -> int:
    """How many Cyrillic letters ``text`` holds: a text holds Cyrillic when there is at least one."""
    return len(_CYRILLIC.findall(text))


def _english_line(text: str) -> bool:
    """An English explanation line has Latin letters, more of them than Cyrillic ones: it may quote a Russian word or
    phrase to show where a mistake comes from."""
    return len(_LATIN.findall(text)) > _cyrillic(text)


def _option_lines(options: list[OptionDraft]) -> list[str]:
    return [text for o in options for text in (o.text, o.why_ru, o.why_en)]


def _tags_hold(order: Order, options: list[OptionDraft]) -> bool:
    wrong = Counter(o.tag for o in options if not o.right)
    return all(o.tag is None for o in options if o.right) and wrong == Counter(order.mistakes)


def _gap_holds(kind: ExerciseKind, sentence: str) -> bool:
    gaps = _UNDERSCORES.findall(sentence)
    return gaps == [GAP] if kind in _GAP_KINDS else not gaps


def _full_holds(kind: ExerciseKind, draft: CandidateDraft, right: list[OptionDraft]) -> bool:
    if len(right) != 1:
        return False
    answer = right[0].text
    if kind in _GAP_KINDS:
        if not _gap_holds(kind, draft.sentence):
            return False
        before, after = draft.sentence.split(GAP)
        return draft.full_sentence == before + answer + after
    if kind is ExerciseKind.PICK_MEANING:
        return draft.full_sentence == draft.sentence + _MEANING + answer
    return draft.full_sentence == answer


def _script_holds(kind: ExerciseKind, draft: CandidateDraft) -> bool:
    russian_cue = kind is ExerciseKind.PICK_SENTENCE
    russian_options = kind is ExerciseKind.PICK_MEANING
    return (
        (_cyrillic(draft.sentence) > 0) == russian_cue
        and all((_cyrillic(o.text) > 0) == russian_options for o in draft.options)
        and all(_cyrillic(o.why_ru) > 0 and _english_line(o.why_en) for o in draft.options)
    )


def _dash_holds(draft: CandidateDraft) -> bool:
    texts = [draft.sentence, draft.full_sentence, *(o.text for o in draft.options), *(o.why_ru for o in draft.options)]
    texts += [text for text in (draft.translation_ru, draft.gloss) if text is not None]
    english = [text for text in texts if not _cyrillic(text)] + [o.why_en for o in draft.options]
    return not any(dash in text for text in english for dash in _LONG_DASHES)


def _length_holds(kind: ExerciseKind, draft: CandidateDraft) -> bool:
    option_limit = LIMITS["button"] if kind in _GAP_KINDS else LIMITS["long_option"]
    return len(draft.sentence) <= LIMITS["sentence"] and all(
        len(o.text) <= option_limit and len(o.why_ru) <= LIMITS["why"] and len(o.why_en) <= LIMITS["why"]
        for o in draft.options
    )


def _translation_holds(kind: ExerciseKind, level: Level, translation: str | None) -> bool:
    if kind is ExerciseKind.PICK_MEANING or level > Level.A1:
        return translation is None
    return translation is not None and _cyrillic(translation) > 0 and len(translation) <= LIMITS["translation"]


def _gloss_holds(gloss: str | None) -> bool:
    if gloss is None:
        return True
    word, _meaning_sign, meaning = gloss.partition(_MEANING)
    return (
        gloss.count(_MEANING) == 1
        and len(_LATIN.findall(word)) > 0
        and not _cyrillic(word)
        and not any(dash in word for dash in _LONG_DASHES)  # English text; the Russian meaning may hold one
        and _cyrillic(meaning) > 0
        and len(gloss) <= LIMITS["gloss"]
    )
