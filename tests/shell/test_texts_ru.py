import re
import string

import pytest

from coach.render import texts_ru

SHARED = [
    "TOAST_OLD_BUTTON",
    "TOAST_ALREADY_ANSWERED",
    "TOAST_EXPIRED",
    "TOAST_PRESS_START",
    "TOAST_DAY_DONE",
    "TOAST_ONE_MOMENT",
    "REPLY_USE_BUTTONS",
    "REPLY_PRESS_START",
]


def test_every_text_is_a_non_empty_string_and_toasts_fit_telegram():
    names = [name for name in vars(texts_ru) if name.isupper()]
    assert set(SHARED) <= set(names)
    assert all(isinstance(getattr(texts_ru, n), str) and getattr(texts_ru, n).strip() for n in names)
    # answerCallbackQuery; also PROFILE_TOAST_...
    assert all(len(getattr(texts_ru, n)) <= 200 for n in names if "TOAST_" in n)


@pytest.mark.parametrize(
    "name, fields",
    [
        ("EXPLAIN_YOUR_CHOICE", {"option", "why"}),
        ("EXPLAIN_OPTION_LINE", {"option", "why"}),
        ("EXPLAIN_THEME", {"title"}),
        ("EXPLAIN_THEME_TERM", {"title", "term"}),
        ("EXPLAIN_GLOSS", {"gloss"}),
        ("RULE_CARD_TITLE", {"title"}),
    ],
)
def test_templates_take_their_named_fields(name, fields):
    assert {f for _, f, _, _ in string.Formatter().parse(getattr(texts_ru, name)) if f} == fields


TAGS = re.compile(r"</?(b|i|u|s|code|pre|tg-spoiler|blockquote( expandable)?)>")


def test_no_text_holds_a_character_telegram_html_would_misread():
    # parse mode HTML: a stray <, > or & makes Telegram refuse the message, and the Sender skips a refused message
    for name in (n for n in vars(texts_ru) if n.isupper()):
        assert not set("<>&") & set(TAGS.sub("", getattr(texts_ru, name))), name
