"""Synthetic packs for the tests, written to a folder of the test's own: two themes of A0 and one of A1 in Spanish or in
Chinese, whose texts keep every mechanical rule and teach nothing.

``<lang>-a0-one`` and ``<lang>-a1-three`` are live, with a first stock of 24 exercises each; ``<lang>-a0-two`` waits, so
the third theme stands on the first through it and holds the tag of the second for now."""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

INTERESTS = (
    *["general"] * 12,
    *["tech", "medicine", "interviews", "chatting", "marvel_rivals"] * 2,
    "lol",
    "overwatch",
)
KINDS = ("fill_gap", "pick_sentence", "fill_gap", "pick_reply")
STOCK = 24
DIGITS = "零一二三四五六七八九"
SPOKEN = ("líng", "yī", "èr", "sān", "sì", "wǔ", "liù", "qī", "bā", "jiǔ")
Files = dict[str, Any]  # the path of a pack's file under its folder -> its data


def ids(lang: str) -> tuple[str, str, str]:
    return f"{lang}-a0-one", f"{lang}-a0-two", f"{lang}-a1-three"


def tag(theme_id: str, letter: str) -> str:
    """The tag of the theme's own mistake ``letter``."""
    lang, _, slug = theme_id.split("-")
    return f"{lang}-{slug}-{letter}"


def mistake(lang: str, name: str, owner: str) -> dict[str, Any]:
    right, wrong = ("我是。", "我很是。") if lang == "zh" else ("Yo soy.", "Yo es.")
    return {
        "tag": name,
        "family": "literal",
        "owner": owner,
        "slot": "main",
        "what_ru": f"Ошибка {name}.",
        "what_en": f"The mistake {name}.",
        "wrong": wrong,
        "right": right,
        "from_russian": None,
    }


def theme(
    lang: str, theme_id: str, order: int, prerequisites: list[str], borrowed: str | None = None
) -> dict[str, Any]:
    """A theme with two mistakes of its own, ``a`` and ``b``, and a third: its own ``c``, or one ``borrowed`` from the
    second theme."""
    third = mistake(lang, borrowed, ids(lang)[1]) if borrowed else mistake(lang, tag(theme_id, "c"), theme_id)
    example = "我*是*一。 Wǒ *shì* yī. — Я один." if lang == "zh" else "Yo *soy* uno. — Я один."
    return {
        "id": theme_id,
        "level": theme_id.split("-")[1].upper(),
        "order": order,
        "prerequisites": prerequisites,
        "type": "grammar",
        "title_ru": f"Тема {theme_id}",
        "title_en": f"Theme {theme_id}",
        "risk": "high",
        "rule_card": {"summary": "Правило.", "pattern": None, "examples": [example, example], "trap": None},
        "notes": {
            "tests": "Whether the learner picks the form.",
            "mistakes": [
                mistake(lang, tag(theme_id, "a"), theme_id),
                mistake(lang, tag(theme_id, "b"), theme_id),
                third,
            ],
            "contrast": [{"form": "another form", "tag": tag(theme_id, "a")}],
            "both_fine": [],
        },
        "cautions": ["Never offer a form that is right."],
    }


def words(lang: str, n: int) -> list[tuple[str, str]]:
    """The right word of exercise ``n`` and two wrong ones, each with its reading."""
    if lang == "zh":
        return [("是", "shì"), ("有", "yǒu"), ("在", "zài")]
    return [("soy", ""), ("es", ""), ("eres", "")]


def number(lang: str, n: int) -> tuple[str, str]:
    if lang == "zh":
        return "".join(DIGITS[int(d)] for d in str(n)), " ".join(SPOKEN[int(d)] for d in str(n))
    return str(n), ""


def option(lang: str, text: str, reading: str, name: str | None) -> dict[str, Any]:
    made = {"text": text, "right": name is None, "tag": name, "ru": "Это форма.", "en": "This is the form."}
    return {**made, "reading": reading} if lang == "zh" else made


def exercise(lang: str, theme_id: str, tags: list[str], n: int) -> dict[str, Any]:
    """The theme's ``n``-th exercise, from 0: the right option goes round the three places."""
    kind = KINDS[n % len(KINDS)]
    said, spoken = number(lang, n)
    level = theme_id.split("-")[1]
    frame = f"{'一' if level == 'a0' else '二'}我{{}}{said}。" if lang == "zh" else f"En {level} yo {{}} el {said}."
    heard = f"{'Yī' if level == 'a0' else 'Èr'} wǒ {{}} {spoken}."
    gap = kind == "fill_gap"
    options = [
        option(lang, word if gap else frame.format(word), reading if gap else heard.format(reading), name)
        for (word, reading), name in zip(words(lang, n), [None, tags[n % 3], tags[(n + 1) % 3]], strict=True)
    ]
    right = options[0]
    place = n % 3
    options.insert(place, options.pop(0))
    sentence = {"fill_gap": frame.format("___"), "pick_sentence": f"Скажи: я номер {n}."}.get(
        kind, f"你好{said}？" if lang == "zh" else f"¿Quién es {level} {n}?"
    )
    made = {
        "theme": theme_id,
        "kind": kind,
        "interest": INTERESTS[n],
        "contrast": False,
        "sentence": sentence,
        "full": frame.format(words(lang, n)[0][0]) if gap else right["text"],
        "options": options,
        "translation_ru": f"Я номер {n}.",
        "gloss": None,
    }
    if lang == "zh":
        reading = {"fill_gap": heard.format("___"), "pick_sentence": None}.get(kind, f"Nǐ hǎo {spoken}?")
        made |= {"reading": reading, "full_reading": heard.format(words(lang, n)[0][1])}
    if made["contrast"] is False and tags[0] in (tags[n % 3], tags[(n + 1) % 3]) and n in (0, 2, 3, 5):
        made["contrast"] = True  # four exercises that offer the contrast entry's mistake
    return made


def question(lang: str, theme_id: str, tags: list[str], k: int) -> dict[str, Any]:
    level = theme_id.split("-")[1]
    said, spoken = number(lang, k + 40)
    names = [None, tags[0], tags[1], tags[2]]
    four = [*words(lang, k), ("去", "qù") if lang == "zh" else ("somos", "")]
    options = [option(lang, word, reading, name) for (word, reading), name in zip(four, names, strict=True)]
    options.insert(k, options.pop(0))
    if lang == "zh":
        first, heard = ("他", "Tā") if level == "a0" else ("她", "Tā")
        return {
            "theme": theme_id,
            "sentence": f"{first}___{said}。",
            "reading": f"{heard} ___ {spoken}.",
            "options": options,
        }
    return {"theme": theme_id, "sentence": f"En {level} él ___ {said}.", "options": options}


def tags_of(entry: Mapping[str, Any]) -> list[str]:
    return [m["tag"] for m in entry["notes"]["mistakes"]]


def pack_files(lang: str) -> Files:
    """The files of the synthetic pack of ``lang``: the A0 theme's stock in one file, the A1 theme's in another."""
    one, two, three = ids(lang)
    first = theme(lang, one, 1, [])
    third = theme(lang, three, 3, [two], borrowed=tag(two, "a"))
    return {
        "course/a0.json": {"themes": [first, theme(lang, two, 2, [one])]},
        "course/a1.json": {"themes": [third]},
        "course/live.json": {"live": [one, three]},
        **{
            f"stock/{name}.json": {
                "exercises": [exercise(lang, entry["id"], tags_of(entry), n) for n in range(STOCK)],
                "placement": [question(lang, entry["id"], tags_of(entry), k) for k in range(3)],
            }
            for name, entry in (("a0", first), ("a1", third))
        },
    }


def write_pack(root: Path, lang: str, files: Files) -> None:
    for name, data in files.items():
        path = root / lang / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
