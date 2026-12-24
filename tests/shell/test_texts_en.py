"""The English texts: the same names as the Russian ones with the same fields, tags and emoji, the same rules for
Telegram, and the founder's: no long dash. ``texts.of`` picks a learner's module by his language code."""

import re
import string
import unicodedata

import pytest

from coach.render import texts, texts_en, texts_ru
from tests.shell.telegram_html import assert_telegram_html
from tests.shell.test_texts_ru import LABELS, SHARED, TAGS, plain

TEXTS = [name for name in vars(texts_en) if name.isupper()]
RUSSIAN = [name for name in vars(texts_ru) if name.isupper()]
CYRILLIC = re.compile(r"[Ѐ-ӿ]")
QUOTED = re.compile(r"“([^”]*)”")
# the English texts that may hold a Cyrillic letter: Russian, named in Russian
SPELT_IN_RUSSIAN = {"BUTTON_UI_LANG_RU", "BUTTON_OTHER_LANGUAGE"}


def fields(text: str) -> list[str]:
    return [field for _, field, _, _ in string.Formatter().parse(text) if field is not None]


def emoji(text: str) -> list[str]:
    return [c for c in text if unicodedata.category(c) == "So"]


def tags(text: str) -> list[str]:
    return [tag.group() for tag in TAGS.finditer(text)]


def test_the_two_modules_hold_exactly_the_same_names():
    assert TEXTS == RUSSIAN  # in the same order too, so the two files read side by side


@pytest.mark.parametrize("name", RUSSIAN)
def test_each_english_text_takes_the_russian_one_s_fields_tags_and_emoji(name):
    russian, english = getattr(texts_ru, name), getattr(texts_en, name)
    assert isinstance(english, str) and english.strip()
    assert sorted(fields(english)) == sorted(fields(russian))
    assert tags(english) == tags(russian)
    assert emoji(english) == emoji(russian)


@pytest.mark.parametrize("name", TEXTS)
def test_every_english_text_is_html_telegram_accepts(name):
    assert_telegram_html(getattr(texts_en, name))


@pytest.mark.parametrize("name", [name for name in TEXTS if plain(name)])
def test_no_english_toast_button_label_or_command_description_holds_a_tag(name):
    assert set(LABELS) <= set(TEXTS) and set(SHARED) <= set(TEXTS)
    assert "<" not in getattr(texts_en, name)


def test_english_toasts_fit_telegram():
    assert all(len(getattr(texts_en, name)) <= 200 for name in TEXTS if "TOAST_" in name)


@pytest.mark.parametrize("name", TEXTS)
def test_no_english_text_holds_a_long_dash(name):  # the founder, 2026-12-22
    assert not {"—", "–"} & set(getattr(texts_en, name)), name


@pytest.mark.parametrize("name", TEXTS)
def test_no_english_text_holds_a_russian_letter_or_russian_quotes(name):
    text = getattr(texts_en, name)
    assert name in SPELT_IN_RUSSIAN or not CYRILLIC.search(text), name
    assert not {"«", "»"} & set(text), name


@pytest.mark.parametrize("name", TEXTS)
def test_no_english_text_sends_him_to_a_command_other_than_menu_and_start(name):
    assert not re.search(r"/(today|plan|stats|profile|friends|help)\b", getattr(texts_en, name)), name


def label(text: str) -> str:
    """A button's label as a message quotes it: without its leading emoji, and without what a colon starts."""
    sign, _, rest = text.partition(" ")
    if rest and any(unicodedata.category(c) in {"So", "Mn"} for c in sign):  # "ℹ️" is a letter and a selector
        text = rest
    return text.split(":")[0]


def test_a_button_named_in_an_english_message_is_named_as_its_label():
    labels = {label(getattr(texts_en, name)) for name in TEXTS if plain(name)}
    quoted = {q for name in TEXTS for q in QUOTED.findall(getattr(texts_en, name)) if "{" not in q}
    assert quoted  # the check reads something
    assert quoted <= labels, quoted - labels


@pytest.mark.parametrize(
    "name",
    ["BUTTON_DONT_KNOW", "BUTTON_RULE", "BUTTON_NEXT", "BUTTON_LATER", "BUTTON_REPORT", "BUTTON_ONE_MORE"],
)
def test_the_recurring_english_action_buttons_lead_with_one_emoji(name):
    sign, label_text = getattr(texts_en, name).split(" ", 1)
    assert sign and not sign.isalnum() and label_text[0].isalpha()


@pytest.mark.parametrize("code", ["en", "EN", "en-US", "en-gb", "En"])
def test_a_code_that_starts_with_en_gives_english(code):
    assert texts.lang(code) == "en" and texts.of(code) is texts_en


@pytest.mark.parametrize("code", ["ru", "uk", "de", "", None, "RU", "ben"])
def test_any_other_code_gives_russian(code):
    assert texts.lang(code) == "ru" and texts.of(code) is texts_ru


def test_the_stored_codes_are_the_two_languages():
    assert {code: texts.of(code) for code in texts.LANGS} == {"ru": texts_ru, "en": texts_en}
