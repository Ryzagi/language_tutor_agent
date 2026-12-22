"""The interface texts in a learner's language. ``texts_ru`` and ``texts_en`` hold the same names with the same
``str.format`` fields, and ``of`` picks one by a Telegram language code, with no fallback from one to the other.

A learner's language is English when his ``language_code`` starts with "en", in any case, and Russian otherwise, a
missing code too. The code is the one Telegram gave at his sign-up until he picks a language in the menu, which stores
"ru" or "en" in its place. A stranger, who has no row yet, is answered by the code of his Telegram client."""

from datetime import date
from types import ModuleType

from coach.render import texts_en, texts_ru

LANGS = ("ru", "en")  # the interface languages, as the menu stores them
_MONTHS_EN = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)


def lang(language_code: str | None) -> str:
    """The interface language of ``language_code``: "en" for a code that starts with "en" in any case, else "ru"."""
    return "en" if language_code is not None and language_code.lower().startswith("en") else "ru"


def of(language_code: str | None) -> ModuleType:
    """The texts module of the language ``lang`` reads in ``language_code``."""
    return texts_en if lang(language_code) == "en" else texts_ru


def day(when: date, language_code: str | None) -> str:
    """A date as a text in the language of ``language_code`` writes it, never by the process's locale: 22.03.2027 in
    Russian, 22 March 2027 in English."""
    if lang(language_code) == "en":
        return f"{when.day} {_MONTHS_EN[when.month - 1]} {when.year}"
    return f"{when.day:02d}.{when.month:02d}.{when.year}"
