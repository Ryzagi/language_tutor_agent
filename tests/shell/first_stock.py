"""A first stock series of a new theme, written for the tests only: the 24 exercises of ``a1-object-pronouns``, as the
items of a stock file. It keeps every rule of a first series (``first_stock_faults`` of ``tests/shell/test_demo.py``)
and the free checks; the pack holds no file of it.

``a1-object-pronouns`` is an A1 theme whose prerequisite ``a0-pronouns-it`` is not live, and whose notes bring
``dative-to``, a tag ``b2-reported-speech`` holds until the theme is live: it shows every rule of a theme going live."""

from typing import Any

THEME = "a1-object-pronouns"
SERIES_FILE = "stock4_a1.json"  # a series of new themes, as the tests' series table names it
INTERESTS = (
    *["general"] * 12,
    *["tech", "medicine", "interviews", "chatting", "marvel_rivals"] * 2,
    "lol",
    "overwatch",
)
KINDS = ("fill_gap", "pick_sentence", "pick_reply")  # the kinds of a grammar theme (KINDS_FOR), 8 of each
# The wrong options' mistakes, exercise by exercise: both main mistakes, one of them twice, or dative-to twice (its own
# slot). Each main mistake is in 11 exercises, dative-to in 6; the four "both" exercises are the contrast ones.
SHAPES = ("both", "sfo", "hfh", "dat", "sfo", "hfh") * 3 + ("both", "dat", "sfo", "hfh", "dat", "dat")
TAGS = {
    "both": ("subject-for-object", "his-for-him"),
    "sfo": ("subject-for-object", "subject-for-object"),
    "hfh": ("his-for-him", "his-for-him"),
    "dat": ("dative-to", "dative-to"),
}
GAP_WORDS = {
    "both": ("him", "he", "his"),
    "sfo": ("him", "he", "they"),
    "hfh": ("him", "his", "their"),
    "dat": ("him", "to him", "for him"),
}


def option(text: str, tag: str | None) -> dict[str, Any]:
    if tag is None:
        return {"text": text, "right": True, "tag": None, "ru": "Так верно: him после глагола.", "en": "Right: him."}
    return {"text": text, "right": False, "tag": tag, "ru": f"Ошибка {tag}: не та форма.", "en": f"The {tag} slip."}


def item(n: int) -> dict[str, Any]:
    """The ``n``-th exercise, counted from 0."""
    shape, kind = SHAPES[n], KINDS[n % 3]
    right, *wrong = GAP_WORDS[shape]
    if kind == "pick_reply":
        sentence = f"What did you do with Tom's key on day {n}?" if shape == "dat" else f"Did you see Tom on day {n}?"
        if shape == "dat":
            texts = [f"I gave {word} the key on day {n}." for word in (right, *wrong)]
        else:
            texts = [f"Yes, I saw {word} there on day {n}." for word in (right, *wrong)]
        full = texts[0]
    elif kind == "pick_sentence":
        if shape == "dat":
            sentence = f"Скажи, что в день {n} ты дал Тому ключ."
            texts = [f"I gave {word} the key on day {n}." for word in (right, *wrong)]
        else:
            sentence = f"Скажи, что в день {n} ты много помог Тому."
            texts = [f"I helped {word} a lot on day {n}." for word in (right, *wrong)]
        full = texts[0]
    else:
        verb = "gave ___ the key" if shape == "dat" else "helped ___ a lot"
        sentence = f"Tom called on day {n}, and I {verb}."
        texts = [right, *wrong]
        full = sentence.replace("___", right)
    options = [option(texts[0], None), *(option(text, tag) for text, tag in zip(texts[1:], TAGS[shape], strict=True))]
    place = (n // 3) % 3
    options.insert(place, options.pop(0))
    return {
        "theme": THEME,
        "kind": kind,
        "interest": INTERESTS[n],
        "contrast": shape == "both",
        "sentence": sentence,
        "full": full,
        "options": options,
        "translation_ru": f"Том позвонил в день {n}, и я помог ему.",
        "gloss": None,
    }


def first_series() -> list[dict[str, Any]]:
    """The 24 items of the series, as a stock file holds them."""
    return [item(n) for n in range(24)]
