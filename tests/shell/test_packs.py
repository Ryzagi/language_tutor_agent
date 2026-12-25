"""The packs of the other languages: how one is read into the content, what its command prints, and every mechanical
rule of its map and its stock. The rules are shown on synthetic packs (``pack_samples``); the bot's own packs keep them
too, as soon as they are there."""

import copy
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from coach.content import load, packs
from coach.content.course import read_theme
from coach.content.demo import demo_themes
from coach.content.languages import LANGUAGES
from coach.content.load import LoadRefused
from coach.content.model import FAMILIES, ThemeInfo
from coach.content.pack_checks import (
    _exercise_faults,
    _same_reading,
    course_faults,
    file_faults,
    pack_faults,
    pinyin_fault,
    toneless,
)
from coach.content.packs import PackError, pack_content, pack_languages, read_pack
from coach.engine.levels import Level
from coach.engine.session import new_notebook
from coach.engine.themes import build_map
from coach.store.content import load_content, placement_pool
from tests.shell.conftest import make_learner
from tests.shell.pack_samples import ids, pack_files, write_pack

SRC = Path(__file__).resolve().parents[2] / "src"


# The bot's own packs


@pytest.mark.parametrize("lang", pack_languages())
def test_the_bots_own_pack_keeps_every_mechanical_rule(lang):
    assert [str(fault) for fault in pack_faults(read_pack(lang))] == []


# Reading a pack


def test_without_a_folder_there_is_no_pack(packs_root):
    assert pack_languages() == ()
    packs_root.rmdir()
    assert pack_languages() == ()
    with pytest.raises(PackError, match="es"):
        read_pack("es")


def test_a_folder_of_no_known_language_is_refused(packs_root):
    write_pack(packs_root, "xx", pack_files("es"))
    with pytest.raises(PackError, match="xx"):
        pack_languages()


@pytest.mark.parametrize("lang", ["es", "zh"])
def test_a_pack_becomes_the_content_of_its_live_themes(packs_root, lang):
    write_pack(packs_root, lang, pack_files(lang))
    made = pack_content(read_pack(lang))
    one, _, three = ids(lang)
    base = LANGUAGES[lang].order_base
    assert [(i.theme.id, i.theme.level, i.theme.order, i.lang) for i in made.themes] == [
        (one, Level.A0, base + 1, lang),
        (three, Level.A1, base + 3, lang),
    ]
    assert made.themes[1].theme.prerequisites == (one,)  # through the theme that is not live
    # its own two, and the one its owner, not live yet, leaves to it
    assert set(made.themes[1].theme.tags) == {f"{lang}-three-a", f"{lang}-three-b", f"{lang}-two-a"}
    assert set(made.families.values()) == {"literal"} and len(made.families) == 6
    build_map([i.theme for i in made.themes], made.families)
    assert [e.key for e in made.exercises[:2]] == [f"demo-{one}-01", f"demo-{one}-02"] and len(made.exercises) == 48
    assert [(q.item.id, q.held_back) for q in made.placement[:3]] == [
        (f"pl-{one}-1", False),
        (f"pl-{one}-2", False),
        (f"pl-{one}-3", True),
    ]
    first, question = made.exercises[0], made.placement[0]
    if lang == "zh":
        assert (first.sentence, first.reading, first.full_reading) == (
            "一我___零。",
            "Yī wǒ ___ líng.",
            "Yī wǒ shì líng.",
        )
        assert [o.reading for o in first.options] == ["shì", "yǒu", "zài"] and question.reading == "Tā ___ sì líng."
    else:
        assert (first.reading, first.full_reading, question.reading) == (None, None, None)
        assert {o.reading for o in first.options} == {None}


def test_what_waits_for_its_theme_stays_in_the_files(packs_root):
    files = pack_files("es")
    files["course/live.json"] = {"live": []}
    write_pack(packs_root, "es", files)
    made = pack_content(read_pack("es"))
    assert (made.themes, made.families, made.exercises, made.placement) == ([], {}, [], [])
    assert pack_faults(read_pack("es")) == []


def test_the_exercises_are_numbered_in_the_order_of_the_files_names(packs_root):
    files = pack_files("es")
    more = copy.deepcopy(files["stock/a0.json"]["exercises"][0])
    more |= {"sentence": "En mil yo ___ uno.", "full": "En mil yo soy uno."}
    files["stock/b_more.json"] = {"exercises": [more], "placement": []}
    write_pack(packs_root, "es", files)
    pack = read_pack("es")
    assert pack.counts() == {"es-a0-one": 25, "es-a1-three": 24}
    assert [e.sentence for e in pack_content(pack).exercises if e.key == "demo-es-a0-one-25"] == ["En mil yo ___ uno."]


def test_a_second_file_of_a_theme_stands_after_its_first(packs_root, tmp_path):
    files = pack_files("es")
    more = copy.deepcopy(files["stock/a0.json"]["exercises"][0])
    more |= {"sentence": "En mil yo ___ uno.", "full": "En mil yo soy uno."}
    second = {"exercises": [more], "placement": []}
    before = pack_files("es")
    files["stock/a0-2.json"] = second
    write_pack(packs_root, "es", files)
    pack = read_pack("es")
    assert list(pack.stock) == ["a0.json", "a0-2.json", "a1.json"]
    assert [e.sentence for e in pack_content(pack).exercises if e.key == "demo-es-a0-one-25"] == ["En mil yo ___ uno."]
    (packs_root / "es" / "stock" / "a0-2.json").unlink()
    write_pack(packs_root, "es", before)
    more["gloss"] = "no"
    path = tmp_path / "a0-2.json"
    path.write_text(json.dumps(second), encoding="utf-8")
    assert [fault.where.split(" ")[0] for fault in file_faults(path)] == ["demo-es-a0-one-25"]  # the key it will have


# The rules of the map


def edit(path: str, change: Callable[[Any], Any]) -> Callable[[dict[str, Any]], None]:
    """A change to the data of one file of a pack."""

    def apply(files: dict[str, Any]) -> None:
        change(files[path])

    return apply


def first(change: Callable[[dict[str, Any]], Any]) -> Callable[[dict[str, Any]], None]:
    """A change to the first theme's entry."""
    return edit("course/a0.json", lambda data: change(data["themes"][0]))


def notes(change: Callable[[dict[str, Any]], Any]) -> Callable[[dict[str, Any]], None]:
    return first(lambda entry: change(entry["notes"]))


def tagged(name: str) -> Callable[[dict[str, Any]], None]:
    """The first theme's mistake ``c`` named ``name`` instead."""
    return notes(lambda n: n["mistakes"][2].update(tag=name))


COURSE_FAULTS = {
    "a field is missing": (first(lambda e: e.pop("risk")), "shape"),
    "a field too many": (first(lambda e: e.update(extra=1)), "shape"),
    "an order that is a word": (first(lambda e: e.update(order="1")), "shape"),
    "a gap in the orders": (edit("course/a1.json", lambda d: d["themes"][0].update(order=4)), "order"),
    "an order twice": (edit("course/a1.json", lambda d: d["themes"][0].update(order=2)), "order"),
    "a level in another file": (first(lambda e: e.update(level="A1")), "level"),
    "an unknown type": (first(lambda e: e.update(type="word formation")), "type"),
    "an unknown risk": (first(lambda e: e.update(risk="none")), "risk"),
    "an unknown prerequisite": (first(lambda e: e.update(prerequisites=["a0-to-be"])), "prerequisites"),
    "a prerequisite above": (first(lambda e: e.update(prerequisites=["es-a1-three"])), "prerequisites"),
    "a cycle": (first(lambda e: e.update(prerequisites=["es-a0-two"])), "map"),
    "a card too long": (first(lambda e: e["rule_card"].update(summary="я" * 601)), "card"),
    "a card without asterisks": (first(lambda e: e["rule_card"].update(examples=["Uno.", "Dos."])), "card"),
    "one mistake": (notes(lambda n: n.update(mistakes=n["mistakes"][:1])), "mistakes"),
    "a tag without the language": (tagged("ser-omitted"), "tag"),
    "a tag of another language": (tagged("zh-one-c"), "tag"),
    "an unknown family": (notes(lambda n: n["mistakes"][0].update(family="magic")), "family"),
    "a family of its own in another theme": (
        edit("course/a1.json", lambda d: d["themes"][0]["notes"]["mistakes"][2].update(family="be")),
        "family",
    ),
    "an owner that is no theme": (notes(lambda n: n["mistakes"][0].update(owner="this")), "owner"),
    "an owner above": (notes(lambda n: n["mistakes"][0].update(owner="es-a1-three")), "owner"),
    "an owner that does not list the tag": (notes(lambda n: n["mistakes"][0].update(owner="es-a0-two")), "owner"),
    "a contrast on no mistake": (notes(lambda n: n["contrast"][0].update(tag="es-two-a")), "contrast"),
    "no two mistakes in a slot": (
        notes(lambda n: [m.update(slot=f"s{i}") for i, m in enumerate(n["mistakes"])]),
        "slot",
    ),
    "a long dash in English": (notes(lambda n: n.update(tests="One – two.")), "dash"),
    "a long dash in Spanish": (notes(lambda n: n["mistakes"][0].update(right="Yo — soy.")), "dash"),
    "an unknown live theme": (edit("course/live.json", lambda d: d["live"].append("es-a0-nine")), "live"),
    "a live theme twice": (edit("course/live.json", lambda d: d["live"].append("es-a0-one")), "live"),
}


@pytest.mark.parametrize("case", COURSE_FAULTS)
def test_a_rule_of_the_map_bites(packs_root, case):
    change, rule = COURSE_FAULTS[case]
    files = pack_files("es")
    change(files)
    write_pack(packs_root, "es", files)
    found = course_faults(read_pack("es"))
    assert rule in {fault.rule for fault in found}, [str(fault) for fault in found]


@pytest.mark.parametrize("bad", ["a0-one", "zh-a0-one", "es-a1-one", "es-a0-One", "es-a0:one", "es-a0-" + "x" * 35])
def test_a_theme_id_that_does_not_carry_its_language_and_level_is_refused(packs_root, bad):
    files = pack_files("es")
    files["course/a0.json"]["themes"][0]["id"] = bad
    write_pack(packs_root, "es", files)
    assert (bad, "id") in {(fault.where, fault.rule) for fault in course_faults(read_pack("es"))}


def test_every_fault_is_told_at_once(packs_root):
    files = pack_files("es")
    first(lambda e: e.update(type="x", risk="y"))(files)
    edit("course/a1.json", lambda d: d["themes"][0].update(order=9))(files)
    write_pack(packs_root, "es", files)
    assert {fault.rule for fault in course_faults(read_pack("es"))} >= {"type", "risk", "order"}


def test_a_chinese_card_gives_the_pinyin_after_the_characters(packs_root):
    for examples in (["我*是*一。 — Я один."] * 2, ["我*是*一。 Wo3 *shi4* yī. — Я один."] * 2):
        files = pack_files("zh")
        files["course/a0.json"]["themes"][0]["rule_card"]["examples"] = examples
        write_pack(packs_root, "zh", files)
        assert {fault.rule for fault in course_faults(read_pack("zh"))} == {"card"}, examples


# The rules of the stock


@pytest.mark.parametrize("lang", ["es", "zh"])
def test_the_synthetic_pack_keeps_every_rule(packs_root, lang):
    write_pack(packs_root, lang, pack_files(lang))
    assert [str(fault) for fault in pack_faults(read_pack(lang))] == []


def item(n: int, **changes: Any) -> Callable[[dict[str, Any]], None]:
    """A change to the fields of the ``n``-th exercise of the A0 theme, from 0: 0 is a gap, 1 a pick_sentence, 3 a
    pick_reply."""
    return edit("stock/a0.json", lambda data: data["exercises"][n].update(changes))


def chosen(n: int, place: int, **changes: Any) -> Callable[[dict[str, Any]], None]:
    """A change to an option of the ``n``-th exercise: of 0, option 0 is right."""
    return edit("stock/a0.json", lambda data: data["exercises"][n]["options"][place].update(changes))


def asked(k: int, **changes: Any) -> Callable[[dict[str, Any]], None]:
    return edit("stock/a0.json", lambda data: data["placement"][k].update(changes))


def exercises(change: Callable[[list[Any]], Any]) -> Callable[[dict[str, Any]], None]:
    return edit("stock/a0.json", lambda data: change(data["exercises"]))


def meaning(files: dict[str, Any]) -> None:
    """The first exercise made a pick_meaning that keeps its rules, but for the translation it kept."""
    one = files["stock/a0.json"]["exercises"][0]
    for n, option in enumerate(one["options"]):
        option["text"] = f"Слово {n}"
        if "reading" in option:
            option["reading"] = None
    chinese = "reading" in one
    sentence = "你好" if chinese else "Hola"
    one |= {"kind": "pick_meaning", "sentence": sentence, "full": f"{sentence} — Слово 0"}
    if chinese:
        one |= {"reading": "Nǐ hǎo", "full_reading": "Nǐ hǎo"}


STOCK_FAULTS = {
    "a reading in Spanish": (item(0, reading="Yo"), "shape"),
    "a field missing": (exercises(lambda xs: xs[0].pop("gloss")), "shape"),
    "a contrast that is a number": (item(0, contrast=1), "shape"),
    "a theme of no pack": (item(0, theme="es-a0-nine"), "theme"),
    "23 exercises": (exercises(lambda xs: xs.pop()), "count"),
    "another interest": (item(0, interest="tech"), "interests"),
    "an unknown interest": (item(0, interest="golf"), "interest"),
    "an unknown kind": (item(0, kind="type_word"), "kind"),
    "a kind the theme's type has not": (meaning, "kind-of-type"),
    "a translation that gives the answer": (meaning, "translation"),
    "no translation": (item(0, translation_ru=None), "translation"),
    "a translation in Spanish": (item(0, translation_ru="Yo soy."), "translation"),
    "two right options": (chosen(0, 1, right=True, tag=None), "options"),
    "four options at A0": (
        exercises(lambda xs: xs[0]["options"].append({**xs[0]["options"][1], "text": "son"})),
        "options",
    ),
    "two options alike": (chosen(0, 1, text="Soy"), "distinct"),
    "a tag on the right option": (chosen(0, 0, tag="es-one-a"), "tags"),
    "a wrong option without a tag": (chosen(0, 1, tag=None), "tags"),
    "a tag of another theme": (chosen(0, 1, tag="es-two-a"), "tags"),
    "no gap": (item(0, sentence="En a0 yo soy el 0."), "gap"),
    "a gap of another length": (item(0, sentence="En a0 yo ____ el 0."), "gap"),
    "a gap in a pick_reply": (item(3, sentence="¿Quién ___?"), "gap"),
    "a full sentence of another option": (item(0, full="En a0 yo es el 0."), "full"),
    "a full sentence that is not the right option": (item(1, full="Yo."), "full"),
    "a Russian sentence": (item(0, sentence="Я ___ 0.", full="Я soy 0."), "script"),
    "a Spanish cue": (item(1, sentence="Di que eres uno."), "script"),
    "an option too long for a button": (chosen(0, 1, text="x" * 21), "length"),
    "a sentence too long": (item(3, sentence="¿" + "x" * 160), "length"),
    "an English line that is Russian": (chosen(0, 1, en="Это форма."), "why"),
    "a Russian line that is English": (chosen(0, 1, ru="The form."), "why"),
    "a long dash in a sentence": (item(3, sentence="¿Quién — tú?"), "dash"),
    "a long dash in an English line": (chosen(0, 1, en="This – no."), "dash"),
    "a gloss without its meaning": (item(0, gloss="soy"), "gloss"),
    "a gloss with a hyphen": (item(0, gloss="soy - есть"), "gloss"),
    "an angle bracket": (item(0, translation_ru="Я <b>"), "angle"),
    "a repeated sentence": (item(3, sentence="¿Quién es a0 7?"), "repeat"),
    "the right option at one place": (
        exercises(lambda xs: [x["options"].sort(key=lambda o: not o["right"]) for x in xs]),
        "right-place",
    ),
    "a mistake never offered": (
        exercises(lambda xs: [o.update(tag="es-one-a") for x in xs for o in x["options"] if o["tag"] == "es-one-c"]),
        "coverage",
    ),
    "no contrast exercise": (exercises(lambda xs: [x.update(contrast=False) for x in xs]), "contrast"),
    "a contrast exercise without the contrast": (
        edit(
            "stock/a0.json",
            lambda d: [d["exercises"][1].update(contrast=True), d["exercises"][0].update(contrast=False)],
        ),
        "contrast",
    ),
    "two placement questions": (edit("stock/a0.json", lambda d: d["placement"].pop()), "placement"),
    "a placement question of three options": (
        edit("stock/a0.json", lambda d: d["placement"][0]["options"].pop()),
        "options",
    ),
    "a placement question without a gap": (asked(0, sentence="Yo soy."), "gap"),
    "a placement question twice": (asked(1, sentence="En a0 él ___ 40."), "repeat"),
}


@pytest.mark.parametrize("case", STOCK_FAULTS)
def test_a_rule_of_the_stock_bites(packs_root, case):
    change, rule = STOCK_FAULTS[case]
    files = pack_files("es")
    change(files)
    write_pack(packs_root, "es", files)
    found = pack_faults(read_pack("es"))
    assert rule in {fault.rule for fault in found}, [str(fault) for fault in found]


def test_only_one_kind_is_a_fault(packs_root):
    files = pack_files("es")
    own = files["stock/a0.json"]["exercises"]
    for n, x in enumerate(own):
        x |= {"kind": "pick_reply", "sentence": f"¿Quién es {n}?"}
        x["options"] = [{**o, "text": f"{o['text']} número {n}"} for o in x["options"]]
        x["full"] = next(o["text"] for o in x["options"] if o["right"])
    write_pack(packs_root, "es", files)
    assert [fault.rule for fault in pack_faults(read_pack("es"))] == ["kinds"]


def test_a_gap_offers_mistakes_of_one_slot_but_for_the_contrasts(packs_root):
    files = pack_files("es")
    entry = files["course/a0.json"]["themes"][0]
    entry["notes"]["mistakes"][2]["slot"] = "other"
    write_pack(packs_root, "es", files)
    found = pack_faults(read_pack("es"))
    assert found and {fault.rule for fault in found} == {"slot"}
    offered = {x["sentence"]: x for x in files["stock/a0.json"]["exercises"]}
    for fault in found:
        exercise = next(x for s, x in offered.items() if f"«{s}»" in fault.where)
        assert exercise["kind"] == "fill_gap"
        tags = {o["tag"] for o in exercise["options"]}
        assert "es-one-c" in tags and not (exercise["contrast"] and "es-one-a" in tags)


def test_a_growing_theme_that_is_not_live_is_judged_exercise_by_exercise(packs_root):
    files = pack_files("es")
    files["course/live.json"] = {"live": ["es-a1-three"]}
    files["stock/a0.json"]["exercises"] = files["stock/a0.json"]["exercises"][:5]
    write_pack(packs_root, "es", files)
    assert pack_faults(read_pack("es")) == []
    files["stock/a0.json"]["exercises"][0]["gloss"] = "no"
    write_pack(packs_root, "es", files)
    assert [fault.rule for fault in pack_faults(read_pack("es"))] == ["gloss"]


CHINESE_FAULTS = {
    "no reading": (item(0, reading=None), "reading"),
    "no full reading": (item(0, full_reading=None), "reading"),
    "no reading of an option": (chosen(0, 1, reading=None), "reading"),
    "a reading of a Russian cue": (item(1, reading="Wǒ shì."), "reading"),
    "a tone as a digit": (item(0, reading="Yi1 wo3 ___ ling2."), "pinyin"),
    "no tone at all": (item(0, full_reading="Yi wo shi ling."), "pinyin"),
    "a small first letter": (item(0, reading="yī wǒ ___ líng."), "pinyin"),
    "a Chinese stop in the pinyin": (item(0, reading="Yī wǒ ___ líng。"), "pinyin"),
    "a reading without the gap": (item(0, reading="Yī wǒ shì líng."), "gap"),
    "a full reading of another option": (item(0, full_reading="Yī wǒ yǒu líng."), "full-reading"),
    "a sentence in letters": (item(0, sentence="Wo ___ yi.", full="Wo 是 yi."), "script"),
    "a sentence too long": (item(3, sentence="你" * 41), "length"),
    "an option too long": (chosen(0, 1, text="有" * 9), "length"),
    "a gloss without pinyin": (item(0, gloss="苹果 — яблоко"), "gloss"),
    "a placement question without its reading": (asked(0, reading=None), "reading"),
}


@pytest.mark.parametrize("case", CHINESE_FAULTS)
def test_a_rule_of_the_readings_bites(packs_root, case):
    change, rule = CHINESE_FAULTS[case]
    files = pack_files("zh")
    change(files)
    write_pack(packs_root, "zh", files)
    found = pack_faults(read_pack("zh"))
    assert rule in {fault.rule for fault in found}, [str(fault) for fault in found]


def test_a_chinese_gap_above_a1_takes_longer_options_than_a_button():
    """From A2 the options of a Chinese question are always listed, so the button's width holds none of them back."""
    files = pack_files("zh")
    chosen(0, 1, text="有" * 12)(files)
    theme = read_theme(files["course/a0.json"]["themes"][0])
    exercise = {**files["stock/a0.json"]["exercises"][0], "translation_ru": None}
    above = replace(theme, level=Level.B2)
    assert "length" in {rule for rule, _ in _exercise_faults("zh", theme, exercise)}
    assert "length" not in {rule for rule, _ in _exercise_faults("zh", above, exercise)}
    next(o for o in exercise["options"] if not o["right"])["text"] = "有" * 13
    assert "length" in {rule for rule, _ in _exercise_faults("zh", above, exercise)}


def test_a_chinese_gloss_and_meaning_have_their_shape(packs_root):
    files = pack_files("zh")
    item(0, gloss="苹果 píngguǒ — яблоко")(files)
    write_pack(packs_root, "zh", files)
    assert pack_faults(read_pack("zh")) == []
    meaning(files)
    files["stock/a0.json"]["exercises"][0]["translation_ru"] = None
    write_pack(packs_root, "zh", files)
    assert {fault.rule for fault in pack_faults(read_pack("zh"))} == {"kind-of-type"}


@pytest.mark.parametrize("good", ["Wǒ ___ xuésheng.", "Xī'ān, nǚ'ér!", "lǜ", "Sān diǎn 30 fēn?", "yí ge", "ma"])
def test_pinyin_as_the_packs_write_it(good):
    assert pinyin_fault(good) == ""


@pytest.mark.parametrize("bad", ["wo3", "nü3", "hǎo。", "我", "wо", "hăo", "ma\u030c"])
def test_what_is_no_pinyin(bad):
    assert pinyin_fault(bad)


def checked(packs_root, lang, *changes):
    """The rules the synthetic pack of ``lang`` breaks after ``changes``, by the key of the item they are told of."""
    files = pack_files(lang)
    for change in changes:
        change(files)
    write_pack(packs_root, lang, files)
    return {(fault.where.split(" ")[0], fault.rule) for fault in pack_faults(read_pack(lang))}


FIRST = "demo-zh-a0-one-01"


def test_a_text_without_characters_has_no_reading_and_ends_in_no_traceback(packs_root):
    bare = item(0, sentence="___！", reading=None, full="是！", full_reading="Shì!")
    assert checked(packs_root, "zh", bare) == {(FIRST, "script")}  # the sentence, and its reading is not missed
    left_out = edit("stock/a0.json", lambda data: data["exercises"][0].pop("reading"))
    assert checked(packs_root, "zh", bare, left_out) == {(FIRST, "script")}
    wrong = item(0, sentence="___！", reading=None, full="是！", full_reading="Yǒu!")
    assert checked(packs_root, "zh", wrong) == {(FIRST, "script"), (FIRST, "full-reading")}
    name = chosen(0, 0, text="T1", reading=None)
    said = item(0, full="一我T1零。", full_reading="Yī wǒ T1 líng.")
    assert checked(packs_root, "zh", name, said) == {(FIRST, "script")}
    letters = item(0, sentence="___！", reading=None, full="T1！", full_reading=None)
    assert checked(packs_root, "zh", name, letters) == {(FIRST, "script")}
    assert (FIRST, "reading") in checked(packs_root, "zh", name, letters, item(0, full_reading="T1!"))


def test_an_unknown_kind_without_a_right_option_ends_in_no_traceback(packs_root):
    faults = checked(packs_root, "es", item(0, kind="type_word"), chosen(0, 0, right=False, tag="es-one-a"))
    assert ("demo-es-a0-one-01", "kind") in faults


@pytest.mark.parametrize("lang", ["es", "zh"])
@pytest.mark.parametrize("value", [None, 1, "", "___", "！", "T1", "<_>", [], {}, True])
def test_no_value_of_a_field_ends_the_check_in_a_traceback(packs_root, tmp_path, lang, value):
    files = pack_files(lang)
    write_pack(packs_root, lang, files)
    path = tmp_path / "a0.json"
    for part in ("exercises", "placement"):
        whole = files["stock/a0.json"][part][0]
        holders = [((), name) for name in whole] + [((k,), name) for k in range(3) for name in whole["options"][k]]
        for where, name in holders:
            data = copy.deepcopy(files["stock/a0.json"])
            held = data[part][0]
            for k in where:
                held = held["options"][k]
            held[name] = value
            path.write_text(json.dumps(data), encoding="utf-8")
            assert packs.main(["--check", str(path)]) in (0, 1), (part, where, name)
        data = copy.deepcopy(files["stock/a0.json"])
        data[part][0] = value
        path.write_text(json.dumps(data), encoding="utf-8")
        assert packs.main(["--check", str(path)]) == 1, part


@pytest.mark.parametrize("good", ["T1 yíng le.", "MP3", "CS2", "Wǒ kàn CS2."])
def test_a_digit_after_a_capital_is_a_name(good):
    assert pinyin_fault(good) == ""


@pytest.mark.parametrize("bad", ["ni3", "hao3", "Ni3 hao3", "nü3"])
def test_a_digit_after_a_small_letter_is_a_tone(bad):
    assert "digit" in pinyin_fault(bad)


@pytest.mark.parametrize(
    ("pinyin", "text", "word"),
    [
        ("Wo shì xuesheng.", "我是学生。", "Wo"),
        ("Wǒ shì xuesheng.", "我是学生。", "xuesheng"),
        ("Wǒ ___ xuésheng ma?", "我___学生吗？", ""),
        ("yi ge", "一个", ""),
        ("T1 yíng le, WiFi hěn hǎo.", "T1赢了，WiFi很好。", ""),
        ("Wifi hěn hǎo.", "WiFi很好。", "Wifi"),
        ("Xī'ān, nǚ'ér, dì-èr, 30 fēn", "西安，女儿，第二，30分", ""),
        ("Ta mǎile shū", "他买了书", "Ta"),
    ],
)
def test_every_word_of_a_reading_carries_a_tone_mark(pinyin, text, word):
    assert toneless(pinyin, text) == word


@pytest.mark.parametrize(
    "change",
    [
        item(0, reading="Yī wo ___ líng."),
        item(0, full_reading="Yī wǒ shì ling."),
        chosen(0, 1, reading="you"),
        asked(0, reading="Ta ___ sì líng."),
    ],
)
def test_a_word_without_its_tone_mark_is_a_fault_of_any_reading(packs_root, change):
    assert "pinyin" in {rule for _, rule in checked(packs_root, "zh", change)}


def test_a_word_without_its_tone_mark_is_a_fault_of_a_gloss_and_of_a_card(packs_root):
    assert checked(packs_root, "zh", item(0, gloss="苹果 pingguo — яблоко")) == {(FIRST, "gloss")}
    for example, fine in (
        ("A: 我*是*一。 A: Wǒ *shì* yī. — Я один.", True),
        ("我喜欢T1。 Wǒ xǐ*huan* T1. — Мне нравится T1.", True),
        ("我*是*一。 Wǒ *shi* yī. — Я один.", False),
        ("我*是*一。 Wǒ *shì* yī。 — Я один.", False),
    ):
        card = edit("course/a0.json", lambda d, e=example: d["themes"][0]["rule_card"].update(examples=[e, e]))
        assert {rule for _, rule in checked(packs_root, "zh", card)} == (set() if fine else {"card"}), example


def test_only_the_syllable_yi_is_forgiven_its_tone():
    assert not _same_reading("yīnggāi", "yìnggāi") and not _same_reading("Yīnyuè", "yínyuè")
    assert not _same_reading("yīn'àn", "yìn'àn")
    assert _same_reading("yī nián", "yì nián") and _same_reading("yīnián", "yì nián") and _same_reading("yí ge", "yīge")


def test_two_readings_are_the_same_but_for_spaces_the_capital_and_the_tones_of_yi_and_bu():
    assert _same_reading("Wǒ mǎi le shū.", "Wǒ mǎile shū.")
    assert _same_reading("Yī běn shū", "Yì běn shū.") and _same_reading("wǒ bù qù", "Wǒ bú qù")
    assert not _same_reading("Wǒ mǎi shū", "Wǒ mài shū") and not _same_reading("Nǐ hǎo", "Ní hǎo")


# One stock file, wherever it lies


def test_a_stock_file_is_checked_on_its_own_themes_before_it_joins_the_pack(packs_root, tmp_path):
    files = pack_files("es")
    mine = files.pop("stock/a0.json")
    files["course/live.json"] = {"live": []}
    files["stock/a1.json"]["exercises"][0]["gloss"] = "no"  # another writer's fault
    write_pack(packs_root, "es", files)
    path = tmp_path / "a0.json"
    path.write_text(json.dumps(mine), encoding="utf-8")
    assert file_faults(path) == []
    mine["exercises"].pop()
    path.write_text(json.dumps(mine), encoding="utf-8")
    assert [(fault.where, fault.rule) for fault in file_faults(path)] == [("es-a0-one", "count")]


def test_a_stock_file_takes_the_place_of_the_one_of_its_name(packs_root, tmp_path):
    files = pack_files("es")
    write_pack(packs_root, "es", files)
    path = packs_root / "es" / "stock" / "a0.json"
    assert file_faults(path) == []  # not counted twice
    other = tmp_path / "b.json"
    other.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    assert {fault.rule for fault in file_faults(other)} == {"repeat", "placement"}


def test_a_file_of_no_pack_is_told_plainly(packs_root, tmp_path):
    write_pack(packs_root, "es", pack_files("es"))
    path = tmp_path / "x.json"
    for data in ("{", '{"exercises": []}', '{"exercises": [], "placement": []}'):
        path.write_text(data, encoding="utf-8")
        with pytest.raises(PackError, match=r"x\.json"):
            file_faults(path)


# The command


def test_the_command_checks_a_pack_and_a_file(packs_root, tmp_path, capsys):
    files = pack_files("es")
    write_pack(packs_root, "es", files)
    assert packs.main(["--check", "es"]) == 0
    assert capsys.readouterr().out == "es: no fault\n"
    files["stock/a0.json"]["exercises"][0] |= {"gloss": "no", "translation_ru": None}
    write_pack(packs_root, "es", files)
    assert packs.main(["--check", "es"]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 3 and lines[-1] == "es: 2 faults"
    assert lines[0].startswith("demo-es-a0-one-01 «En a0 yo ___ el 0.»: translation:")
    path = packs_root / "es" / "stock" / "a0.json"
    assert packs.main(["--check", str(path)]) == 1
    assert packs.main(["--check", str(tmp_path / "none.json")]) == 1
    assert "none.json" in capsys.readouterr().err


def test_the_command_prints_a_theme_and_the_order(packs_root, capsys):
    write_pack(packs_root, "zh", pack_files("zh"))
    assert packs.main(["--order", "zh"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "zh-a0-one A0 1 live 24 exercises",
        "zh-a0-two A0 2 not-live 0 exercises",
        "zh-a1-three A1 3 live 24 exercises",
    ]
    assert packs.main(["zh-a0-one"]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert (shown["id"], shown["live"], shown["exercises"]) == ("zh-a0-one", True, 24)
    assert shown["cautions"] == ["Never offer a form that is right."]
    assert packs.main(["zh-a0-nine"]) == 1 and "zh-a0-nine" in capsys.readouterr().err


def test_the_command_runs_as_a_module(tmp_path):
    done = subprocess.run(
        [sys.executable, "-m", "coach.content.packs", "--check", str(tmp_path / "none.json")],
        env={"PATH": os.environ["PATH"], "PYTHONPATH": str(SRC)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 1 and "none.json" in done.stderr and "Traceback" not in done.stderr


# The load


async def test_a_load_stores_every_course_at_once(packs_root, pool, content):
    for lang in ("es", "zh"):
        write_pack(packs_root, lang, pack_files(lang))
    said = await load._load(pool.conninfo, demo=True, per_theme=1)
    async with pool.connection() as conn:
        loaded = await load_content(conn)
        questions = await placement_pool(conn, "zh")
    english: list[ThemeInfo] = demo_themes()[0]
    assert loaded.taught == ("en", "es", "zh")
    assert dict(loaded.of("en").tmap.themes) == {i.theme.id: i.theme for i in english}
    assert set(loaded.of("es").tmap.themes) == {"es-a0-one", "es-a1-three"} and len(questions) == 6
    assert "es: 2 themes, 48 exercises, 6 placement questions" in said


async def test_a_pack_without_a_live_theme_changes_nothing(packs_root, pool):
    files = pack_files("es")
    files["course/live.json"] = {"live": []}
    write_pack(packs_root, "es", files)
    await load._load(pool.conninfo, demo=True, per_theme=1)
    async with pool.connection() as conn:
        assert (await load_content(conn)).taught == ("en",)


async def test_a_pack_that_breaks_the_map_is_refused_before_anything_is_written(packs_root, pool, content):
    files = pack_files("es")
    tagged("ser-omitted")(files)
    write_pack(packs_root, "es", files)
    with pytest.raises(PackError, match="ser-omitted"):
        await load._load(pool.conninfo, demo=True, per_theme=1)
    async with pool.connection() as conn:
        assert (await load_content(conn)).version == content.version


@pytest.mark.parametrize(
    ("change", "rule"),
    [
        (edit("stock/a0.json", lambda data: data.update(exercises=[])), "count"),
        (
            edit(
                "stock/a0.json", lambda data: [o.update(right=True, tag=None) for o in data["exercises"][0]["options"]]
            ),
            "options",
        ),
    ],
)
async def test_a_pack_with_a_fault_in_its_stock_is_refused_before_anything_is_written(
    packs_root, pool, content, change, rule
):
    files = pack_files("es")
    change(files)
    write_pack(packs_root, "es", files)
    with pytest.raises(PackError, match=f"'es' is refused\n.*es-a0-one.*{rule}"):
        await load._load(pool.conninfo, demo=True, per_theme=1)
    async with pool.connection() as conn:
        assert (await load_content(conn)).version == content.version


async def stored(pool):
    """The version of the stored content, its languages, and the key, sentence and status of its Spanish exercises."""
    async with pool.connection() as conn:
        held = await load_content(conn)
        query = "select key, body ->> 'sentence' as said, status from coach.exercise where lang = 'es' order by id"
        return held.version, held.taught, await (await conn.execute(query)).fetchall()


@pytest.mark.parametrize("demo", [True, False])
@pytest.mark.parametrize("gone", ["the pack", "its live themes"])
async def test_a_load_that_would_leave_out_a_language_is_refused_until_it_is_named(packs_root, pool, demo, gone):
    files = pack_files("es")
    write_pack(packs_root, "es", files)
    await load._load(pool.conninfo, demo=True, per_theme=1)
    before = await stored(pool)
    if gone == "the pack":
        shutil.rmtree(packs_root / "es")
    else:
        write_pack(packs_root, "es", {"course/live.json": {"live": []}})
    for drop in ([], ["zh"]):
        with pytest.raises(LoadRefused, match=r"'es'.*--drop-language es"):
            await load._load(pool.conninfo, demo=demo, per_theme=1, drop=drop)
    assert await stored(pool) == before
    await load._load(pool.conninfo, demo=demo, per_theme=1, drop=["zh", "es"])
    assert (await stored(pool))[1] == ("en",)
    await load._load(pool.conninfo, demo=demo, per_theme=1)  # it is gone: nothing more is left out


async def send(pool, key):
    """The exercise ``key`` as one a learner was sent."""
    async with pool.connection() as conn:
        held = await load_content(conn)
        nb = new_notebook(Level.A0, held.of("es").tmap)
        learner = await make_learner(pool, held, nb=nb, lang="es")
        await conn.execute(
            "insert into coach.sent (learner_id, serial, exercise_id, request, purpose, learner_day, sent_at)"
            " select %s, 1, id, '{}'::jsonb, 'main', 1, now() from coach.exercise where key = %s",
            (learner.id, key),
        )


async def test_a_second_stock_file_leaves_the_exercises_sent_where_they_are(packs_root, pool):
    files = pack_files("es")
    write_pack(packs_root, "es", files)
    await load._load(pool.conninfo, demo=True, per_theme=1)
    await send(pool, "demo-es-a0-one-01")
    before = (await stored(pool))[2]
    more = copy.deepcopy(files["stock/a0.json"]["exercises"][0])
    more |= {"sentence": "En mil yo ___ uno.", "full": "En mil yo soy uno."}
    write_pack(packs_root, "es", {"stock/a0-2.json": {"exercises": [more], "placement": []}})
    await load._load(pool.conninfo, demo=True, per_theme=1)
    assert (await stored(pool))[2] == [
        *before,
        {"key": "demo-es-a0-one-25", "said": "En mil yo ___ uno.", "status": "live"},
    ]


async def test_a_load_that_would_move_an_exercise_to_another_key_is_refused(packs_root, pool):
    files = pack_files("es")

    def one(sentence):
        first = {**files["stock/a0.json"]["exercises"][0], "sentence": sentence, "full": sentence.replace("___", "soy")}
        return {"exercises": [first], "placement": []}

    write_pack(packs_root, "es", {**files, "stock/a0-2.json": one("En mil yo ___ uno.")})
    await load._load(pool.conninfo, demo=True, per_theme=1)
    await send(pool, "demo-es-a0-one-01")
    before = await stored(pool)
    write_pack(packs_root, "es", {"stock/a0-10.json": one("En cien yo ___ uno.")})  # its name sorts before a0-2
    with pytest.raises(LoadRefused, match="demo-es-a0-one-25 would become demo-es-a0-one-26"):
        await load._load(pool.conninfo, demo=True, per_theme=1)
    (packs_root / "es" / "stock" / "a0-10.json").unlink()
    own = files["stock/a0.json"]["exercises"]
    own[0], own[1] = own[1], own[0]
    write_pack(packs_root, "es", files)
    with pytest.raises(LoadRefused, match="01 would become demo-es-a0-one-02"):
        await load._load(pool.conninfo, demo=True, per_theme=1)
    assert await stored(pool) == before
    own[0], own[1] = own[1], own[0]
    own[0] |= one("En dos mil yo ___ uno.")["exercises"][0]  # mended under its own key
    write_pack(packs_root, "es", files)
    await load._load(pool.conninfo, demo=True, per_theme=1)
    version, _, held = await stored(pool)
    assert held[-1] == {"key": f"demo-es-a0-one-01~{version}", "said": "En dos mil yo ___ uno.", "status": "live"}
    own[0] |= one("En a0 yo ___ el 0.")["exercises"][0]
    own.append(one("En dos mil yo ___ uno.")["exercises"][0])  # a sentence that was sent is not asked again under 25
    write_pack(packs_root, "es", files)
    with pytest.raises(LoadRefused, match="01 would become demo-es-a0-one-25"):
        await load._load(pool.conninfo, demo=True, per_theme=1)


def test_a_family_is_one_line_of_one_list(packs_root, monkeypatch):
    files = pack_files("es")
    for part in ("course/a0.json", "course/a1.json"):
        for entry in files[part]["themes"]:
            for m in entry["notes"]["mistakes"]:
                m["family"] = "measure-words"
    write_pack(packs_root, "es", files)
    assert {fault.rule for fault in course_faults(read_pack("es"))} == {"family"}
    monkeypatch.setattr("coach.content.pack_checks.FAMILIES", (*FAMILIES, "measure-words"))
    assert course_faults(read_pack("es")) == []


@pytest.mark.parametrize(
    ("lang", "family", "known"),
    [
        ("es", "ser-estar", True),
        ("es", "mood", True),
        ("es", "particles", False),
        ("zh", "particles", True),
        ("zh", "gender", False),
    ],
)
def test_a_language_has_families_of_its_own(packs_root, lang, family, known):
    files = pack_files(lang)
    for part in ("course/a0.json", "course/a1.json"):
        for entry in files[part]["themes"]:
            for m in entry["notes"]["mistakes"]:
                m["family"] = family
    write_pack(packs_root, lang, files)
    assert {fault.rule for fault in course_faults(read_pack(lang))} == (set() if known else {"family"})


def test_an_entry_reads_as_a_theme_of_the_course():
    entry = pack_files("es")["course/a0.json"]["themes"][0]
    assert read_theme(entry).card is not None
