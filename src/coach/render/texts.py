"""The interface texts in a learner's language. ``texts_ru`` and ``texts_en`` hold the same names with the same
``str.format`` fields, and ``of`` picks one by a Telegram language code, with no fallback from one to the other.

A learner's language is English when his ``language_code`` starts with "en", in any case, and Russian otherwise, a
missing code too. The code is the one Telegram or the phone app gave at his sign-up until he picks a language, in the
menu, on the greeting or in the app, which stores "ru" or "en" in its place. A stranger, who has no row yet, is
answered by the code of his Telegram client."""

from collections.abc import Sequence
from datetime import date
from types import ModuleType

from coach.render import texts_en, texts_ru

LANGS = ("ru", "en")  # the interface languages, as they are stored once he has picked one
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


def language(code: str, t: ModuleType) -> str:
    """The language he learns, ``code``, named in the texts ``t`` as a subject or an object."""
    names: dict[str, str] = {"en": t.LANGUAGE_EN, "es": t.LANGUAGE_ES, "zh": t.LANGUAGE_ZH}
    return names[code]


def language_of(code: str | None, t: ModuleType) -> str:
    """The same after "the level of" or "a course of", in the genitive in Russian; without a ``code`` just "the
    language", for one who has not picked his yet."""
    any_language: str = t.LANGUAGE_ANY_OF
    names: dict[str | None, str] = {"en": t.LANGUAGE_EN_OF, "es": t.LANGUAGE_ES_OF, "zh": t.LANGUAGE_ZH_OF}
    return names.get(code, any_language)


def languages(codes: Sequence[str], t: ModuleType) -> str:
    """Several languages as one list: "English, Spanish and Chinese"."""
    *others, last = [language(code, t) for code in codes]
    listed: str = t.LANGUAGES_LAST.format(others=", ".join(others), last=last) if others else last
    return listed


def questions(n: int, t: ModuleType) -> str:
    """``n`` questions, the noun in the form the number asks for in the language of ``t``."""
    return counted(n, t, (t.QUESTIONS_ONE, t.QUESTIONS_FEW, t.QUESTIONS_MANY))


def weeks(n: int, t: ModuleType) -> str:
    """``n`` weeks, as in "3 weeks ago"; the number is left out of one alone."""
    alone: str = t.WEEK
    return alone if n == 1 else counted(n, t, (t.WEEKS_ONE, t.WEEKS_FEW, t.WEEKS_MANY))


def counted(n: int, t: ModuleType, forms: tuple[str, str, str], **others: object) -> str:
    """The one of ``forms`` that the number ``n`` asks for in the language of ``t``, filled in: for 1, for 2 to 4 and
    for the rest, where Russian has 21 like 1 and 22 like 2, and English has only one and the rest."""
    one, few, many = forms
    if t is texts_en:
        form = one if n == 1 else many
    elif n % 10 == 1 and n % 100 != 11:
        form = one
    elif n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        form = few
    else:
        form = many
    return form.format(n=n, **others)


def day(when: date, language_code: str | None) -> str:
    """A date as a text in the language of ``language_code`` writes it, never by the process's locale: 22.03.2027 in
    Russian, 22 March 2027 in English."""
    if lang(language_code) == "en":
        return f"{when.day} {_MONTHS_EN[when.month - 1]} {when.year}"
    return f"{when.day:02d}.{when.month:02d}.{when.year}"
