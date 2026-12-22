"""The interface texts in a learner's language. ``texts_ru`` and ``texts_en`` hold the same names with the same
``str.format`` fields, and ``of`` picks one by a Telegram language code, with no fallback from one to the other.

A learner's language is English when his ``language_code`` starts with "en", in any case, and Russian otherwise, a
missing code too. The code is the one Telegram gave at his sign-up until he picks a language in the menu, which stores
"ru" or "en" in its place. A stranger, who has no row yet, is answered by the code of his Telegram client."""

from types import ModuleType

from coach.render import texts_en, texts_ru

LANGS = ("ru", "en")  # the interface languages, as the menu stores them


def lang(language_code: str | None) -> str:
    """The interface language of ``language_code``: "en" for a code that starts with "en" in any case, else "ru"."""
    return "en" if language_code is not None and language_code.lower().startswith("en") else "ru"


def of(language_code: str | None) -> ModuleType:
    """The texts module of the language ``lang`` reads in ``language_code``."""
    return texts_en if lang(language_code) == "en" else texts_ru
