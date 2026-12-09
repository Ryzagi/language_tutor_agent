"""The checks that cost nothing: a good draft of each kind passes them, every way of spoiling one is found and named by
its code, and they agree with the demo pack, whose exercises are the definition of each kind the screens render."""

from collections import Counter
from collections.abc import Callable
from dataclasses import replace
from typing import Any

import pytest

from coach.content.demo import demo_exercises, demo_themes
from coach.content.model import Exercise, ExerciseKind
from coach.engine.levels import Level
from coach.pipeline import free_checks
from coach.pipeline.candidate import GAP, CandidateDraft, OptionDraft, normalise, stock_key
from coach.pipeline.free_checks import CODES, LIMITS, faults
from coach.pipeline.orders import Order
from tests.pipeline.samples import draft_for, info_with_notes, order_for

EASY = "a1-present-simple"  # A1: three options and a translation
THEME = "b1-present-perfect"  # B1: four options and no translation
TABLE = (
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
    "duplicate",
)
STRUCTURE = ("options-count", "one-right", "distinct", "gap", "full", "script")  # what every demo exercise keeps
STOCK = {normalise("He walks to work every day.")}  # the spoil test's stock; no good draft of samples is in it
FILL, WORD, SENTENCE, REPLY, MEANING = (
    ExerciseKind.FILL_GAP,
    ExerciseKind.PICK_WORD,
    ExerciseKind.PICK_SENTENCE,
    ExerciseKind.PICK_REPLY,
    ExerciseKind.PICK_MEANING,
)


def changed(draft: CandidateDraft, **fields: Any) -> CandidateDraft:
    return draft.model_copy(update=fields)


def option_changed(draft: CandidateDraft, n: int, **fields: Any) -> CandidateDraft:
    """``draft`` with fields of its option ``n`` replaced; option 0 is the right one in a draft of samples."""
    options = list(draft.options)
    options[n] = options[n].model_copy(update=fields)
    return changed(draft, options=options)


def in_both(draft: CandidateDraft, old: str, new: str) -> CandidateDraft:
    """``draft`` with ``old`` replaced by ``new`` in its sentence and its full sentence alike."""
    return changed(
        draft, sentence=draft.sentence.replace(old, new), full_sentence=draft.full_sentence.replace(old, new)
    )


@pytest.mark.parametrize("theme_id", [EASY, THEME])
@pytest.mark.parametrize("kind", list(ExerciseKind))
def test_a_good_draft_of_each_kind_has_no_faults(content, kind, theme_id):
    info = info_with_notes(content, theme_id)
    order = order_for(info, kind)
    assert faults(order, draft_for(order, info), info, set()) == []
    assert faults(order, draft_for(order, info), info, STOCK) == []


SPOILS: list[tuple[str, ExerciseKind, Callable[[CandidateDraft], CandidateDraft], tuple[str, ...]]] = [
    ("empty", FILL, lambda d: option_changed(d, 1, text="  "), ()),
    ("empty", REPLY, lambda d: changed(d, sentence=" "), ()),
    ("options-count", FILL, lambda d: changed(d, options=d.options[:-1]), ("tags",)),  # the order's mistake is missing
    ("one-right", FILL, lambda d: option_changed(d, 1, right=True), ("tags", "full")),  # which one fills the sentence?
    ("one-right", REPLY, lambda d: option_changed(d, 0, right=False, tag="no-tag"), ("tags", "full")),
    ("distinct", FILL, lambda d: option_changed(d, 2, text=d.options[1].text.upper() + "."), ()),
    ("tags", FILL, lambda d: option_changed(d, 1, tag="no-such-tag"), ()),
    ("tags", FILL, lambda d: option_changed(d, 0, tag=d.options[1].tag), ()),  # the right option carries a tag
    ("gap", FILL, lambda d: changed(d, sentence=d.sentence.replace(GAP, "____")), ("full",)),  # four underscores
    ("gap", WORD, lambda d: changed(d, sentence=d.sentence.replace(GAP, "__")), ("full",)),
    ("gap", WORD, lambda d: in_both(d, "photos", "photos ___"), ("full",)),  # two gaps
    ("gap", REPLY, lambda d: changed(d, sentence="Do you ___ to work?"), ()),
    ("full", FILL, lambda d: changed(d, full_sentence=d.full_sentence.rstrip(".")), ()),
    ("full", SENTENCE, lambda d: changed(d, full_sentence=d.options[1].text), ()),
    ("full", MEANING, lambda d: changed(d, full_sentence=d.full_sentence.replace(" — ", ": ")), ()),
    ("script", SENTENCE, lambda d: changed(d, sentence="How do you say: she walks to work?"), ()),
    ("script", SENTENCE, lambda d: option_changed(d, 2, text="Она ходит на работу."), ()),
    ("script", MEANING, lambda d: option_changed(d, 1, text="She is going to work now."), ()),
    ("script", REPLY, lambda d: changed(d, sentence="Ты ходишь на работу пешком?"), ()),
    ("script", FILL, lambda d: option_changed(d, 1, why_ru="The wrong form."), ()),
    ("script", FILL, lambda d: option_changed(d, 1, why_en="Русское «ходит» тянет к walk, а нужно walks."), ()),
    ("dash", FILL, lambda d: in_both(d, " every", " — every"), ()),
    ("dash", FILL, lambda d: in_both(d, " every", " – every"), ()),
    ("dash", WORD, lambda d: option_changed(d, 1, why_ru="The made mistake – not took."), ("script",)),
    ("dash", FILL, lambda d: option_changed(d, 1, why_en="Russian «ходит» pulls toward walk — but she walks."), ()),
    ("length", FILL, lambda d: option_changed(d, 1, text="w" * (LIMITS["button"] + 1)), ()),
    ("length", MEANING, lambda d: option_changed(d, 1, text="Она " * 23), ()),
    ("length", FILL, lambda d: in_both(d, " every day", " every day" * 15), ()),
    ("length", FILL, lambda d: option_changed(d, 1, why_ru="Слишком длинно. " * 16), ()),
    ("translation", FILL, lambda d: changed(d, translation_ru=None), ()),
    ("gloss", FILL, lambda d: changed(d, gloss="walk: ходить пешком"), ()),
    ("gloss", FILL, lambda d: changed(d, gloss="ходить — пешком"), ()),
    ("gloss", FILL, lambda d: changed(d, gloss="walk — on foot"), ("dash",)),  # no Cyrillic, so no long dash either
    ("gloss", FILL, lambda d: changed(d, gloss="walk — ходить — идти"), ()),
    ("gloss", FILL, lambda d: changed(d, gloss="walk – stroll — ходить"), ()),  # a long dash in its English half
    ("gloss", FILL, lambda d: changed(d, gloss="walk—stroll — ходить"), ()),
    ("gloss", FILL, lambda d: changed(d, gloss="walk — " + "ходить " * 12), ()),
    ("duplicate", FILL, lambda d: in_both(d, "She", "He"), ()),
]


@pytest.mark.parametrize(
    "code, kind, spoil, also", SPOILS, ids=[f"{code}-{n}" for n, (code, *_rest) in enumerate(SPOILS)]
)
def test_each_fault_is_found_and_named(content, code, kind, spoil, also):
    """Each spoil of a good A1 draft is found under its code, with the codes that necessarily come with it."""
    info = info_with_notes(content, EASY)
    order = order_for(info, kind)
    assert faults(order, spoil(draft_for(order, info)), info, STOCK) == [c for c in TABLE if c in {code, *also}]


def test_every_code_of_the_table_has_a_spoil():
    assert {code for code, *_rest in SPOILS} == set(TABLE)


def test_the_codes_the_module_lists_are_the_table_s_in_its_order():
    assert CODES == TABLE


@pytest.mark.parametrize("codes", [CODES[:-1], (*CODES, "new-rule"), (CODES[1], CODES[0], *CODES[2:])])
def test_rules_and_codes_that_drift_apart_stop_every_check(content, monkeypatch, codes):
    """A rule judged without its code in CODES, or a code without its rule, would reach the writer without advice."""
    monkeypatch.setattr(free_checks, "CODES", codes)
    info = info_with_notes(content, EASY)
    order = order_for(info)
    with pytest.raises(RuntimeError, match="CODES"):
        faults(order, draft_for(order, info), info, set())


def test_an_english_explanation_may_quote_russian_but_not_be_russian(content):
    """Ruled 2026-12-09: an English line may quote the Russian word a mistake comes from, as the demo pack does; it
    must still have more Latin letters than Cyrillic ones, and never holds a long dash."""
    info = info_with_notes(content, EASY)
    order = order_for(info)
    good = draft_for(order, info)
    quoting = "Russian «ходит» pulls toward walk, but with she the verb takes -s: walks."
    assert faults(order, option_changed(good, 1, why_en=quoting), info, set()) == []
    assert faults(order, option_changed(good, 1, why_en="Russian 'чем' pulls toward that."), info, set()) == []
    russian = "Русское «ходит» тянет к форме без -s, но после she нужно walks."
    assert faults(order, option_changed(good, 1, why_en=russian), info, set()) == ["script"]
    assert faults(order, option_changed(good, 1, why_en="«ходит»"), info, set()) == ["script"]  # no Latin letter
    dashed = quoting.replace(", but", " — but")
    assert faults(order, option_changed(good, 1, why_en=dashed), info, set()) == ["dash"]


def test_a_draft_at_a0_needs_its_translation_and_one_at_b1_must_not_have_one(content):
    a0 = info_with_notes(content, "a0-to-be")
    b1 = info_with_notes(content, THEME)
    b1_at_a1 = info_with_notes(content, THEME, level=Level.A1)
    b1_at_a2 = info_with_notes(content, THEME, level=Level.A2)
    assert (a0.theme.level, b1.theme.level) == (Level.A0, Level.B1)
    order = order_for(a0)
    good = draft_for(order, a0)
    assert good.translation_ru is not None and faults(order, good, a0, set()) == []
    for spoilt in (None, "She walks to work every day.", "Она ходит пешком. " * 12):  # none, not Russian, too long
        assert faults(order, changed(good, translation_ru=spoilt), a0, set()) == ["translation"], spoilt
    order = order_for(b1)
    good = draft_for(order, b1)
    assert good.translation_ru is None and faults(order, good, b1, set()) == []
    translated = changed(good, translation_ru="Она ходит на работу пешком.")
    assert faults(order, translated, b1, set()) == ["translation"]
    assert faults(order, translated, b1_at_a1, set()) == []  # the theme's level decides: A1 is the last with one
    assert faults(order, translated, b1_at_a2, set()) == ["translation"]
    assert faults(order, good, b1_at_a2, set()) == []


@pytest.mark.parametrize("theme_id", ["a0-to-be", EASY, THEME])
def test_an_exercise_that_asks_for_a_meaning_has_no_translation_at_any_level(content, theme_id):
    """Ruled 2026-12-09: a pick_meaning exercise's options are the Russian meanings, so a translation is its answer."""
    info = info_with_notes(content, theme_id)
    order = order_for(info, MEANING)
    good = draft_for(order, info)
    assert good.translation_ru is None and faults(order, good, info, set()) == []
    translated = changed(good, translation_ru="Она ходит на работу пешком.")
    assert faults(order, translated, info, set()) == ["translation"]


def test_a_sentence_already_in_stock_is_a_duplicate_whatever_its_case_and_final_stop(content):
    info = info_with_notes(content, EASY)
    order = order_for(info)
    draft = draft_for(order, info)
    assert draft.full_sentence == "She walks to work every day."
    for stocked in ("She walks to work every day.", "SHE WALKS TO WORK EVERY DAY", " she  walks to work every day! "):
        assert faults(order, draft, info, {normalise(stocked)}) == ["duplicate"], stocked
    assert faults(order, draft, info, {normalise("She walks to work every day today.")}) == []
    assert faults(order, draft, info, {normalise("She walked to work every day.")}) == []


def test_a_reply_in_stock_is_a_duplicate_only_with_its_own_remark(content):
    info = info_with_notes(content, EASY)
    order = order_for(info, REPLY)
    draft = draft_for(order, info)
    assert (draft.sentence, draft.full_sentence) == ("Do you walk to work?", "Yes, I do.")
    assert faults(order, draft, info, {normalise("Yes, I do.")}) == []  # the reply alone, as another kind keys it
    assert faults(order, draft, info, {stock_key(REPLY, "Do you like tea?", "Yes, I do.")}) == []  # another remark
    assert faults(order, draft, info, {stock_key(REPLY, "do you WALK to work?", "Yes, I do")}) == ["duplicate"]
    sentence = order_for(info, SENTENCE)  # every other kind is kept apart by its full sentence alone
    assert faults(sentence, draft_for(sentence, info), info, {normalise("She walks to work")}) == ["duplicate"]


def test_several_faults_come_back_together_in_the_table_s_order(content):
    info = info_with_notes(content, EASY)
    order = order_for(info)
    draft = changed(in_both(draft_for(order, info), "She", "He"), gloss="walk", translation_ru=None)  # in reverse
    draft = option_changed(draft, 1, text="w" * (LIMITS["button"] + 1), why_en="Not this form — the other one.")
    draft = option_changed(draft, 2, text="", tag="no-such-tag")
    assert faults(order, draft, info, STOCK) == ["empty", "tags", "dash", "length", "translation", "gloss", "duplicate"]


def written(exercise: Exercise) -> tuple[Order, CandidateDraft]:
    """A demo exercise as the writer would have handed it back, with the order it answers: its own kind, interest,
    contrast and number of options, and the tags of its wrong options."""
    order = Order(
        exercise.theme_id,
        exercise.kind,
        exercise.interest,
        len(exercise.options),
        tuple(o.tag for o in exercise.options if o.tag is not None),
        exercise.contrast,
    )
    options = [
        OptionDraft(text=o.text, right=o.right, tag=o.tag, why_ru=o.why_ru, why_en=o.why_en) for o in exercise.options
    ]
    draft = CandidateDraft(
        sentence=exercise.sentence,
        full_sentence=exercise.full_sentence,
        options=options,
        translation_ru=exercise.translation_ru,
        gloss=exercise.gloss,
    )
    return order, draft


STARTER_INTERESTS = ("chatting", "marvel_rivals")  # the demo pack's starter files, written by hand to these rules


def test_every_starter_exercise_of_the_demo_pack_passes_every_free_check():
    """The first exercises for Marvel Rivals and for chatting follow the writer's rules, so each passes every free check
    as the draft of the order it answers, with as many options as its level asks for and the rest of the pack as the
    stock, so that none repeats an exercise already there."""
    themes, _families = demo_themes()
    infos = {info.theme.id: info for info in themes}
    exercises = demo_exercises(themes)
    starters = [exercise for exercise in exercises if exercise.interest in STARTER_INTERESTS]
    assert len(starters) == 26 * 2 * len(STARTER_INTERESTS)
    keys = Counter(stock_key(exercise.kind, exercise.sentence, exercise.full_sentence) for exercise in exercises)
    failed = []
    for exercise in starters:
        info = infos[exercise.theme_id]
        order, draft = written(exercise)
        order = replace(order, options=3 if info.theme.level <= Level.A2 else 4)
        own = stock_key(exercise.kind, exercise.sentence, exercise.full_sentence)
        taken = {key for key, n in keys.items() if n > (1 if key == own else 0)}  # the pack without this exercise
        codes = faults(order, draft, info, taken)
        if codes:
            failed.append((exercise.key, codes))
    assert failed == []


def test_every_exercise_of_the_demo_pack_has_the_shape_of_its_kind():
    """The demo pack defines each kind, and the screens render it: no demo exercise breaks a structural rule. Limits,
    the translation, the gloss, the dash and the tags are the pipeline's own stricter rules and are left out."""
    themes, _families = demo_themes()
    infos = {info.theme.id: info for info in themes}
    exercises = demo_exercises(themes)
    assert {exercise.kind for exercise in exercises} == set(ExerciseKind)
    broken = []
    for exercise in exercises:
        order, draft = written(exercise)
        codes = [code for code in faults(order, draft, infos[exercise.theme_id], set()) if code in STRUCTURE]
        if codes:
            broken.append((exercise.key, codes))
    assert broken == []
