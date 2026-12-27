import re
import string

import pytest

from coach.render import texts, texts_en, texts_ru
from tests.shell.telegram_html import assert_telegram_html

SHARED = [
    "TOAST_OLD_BUTTON",
    "TOAST_ALREADY_ANSWERED",
    "TOAST_EXPIRED",
    "TOAST_PRESS_START",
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
        ("EXPLAIN_YOUR_CHOICE", {"why"}),
        ("EXPLAIN_WRONG_OPTION", {"option"}),
        ("EXPLAIN_OTHER_OPTION", {"option", "why"}),
        ("PLAN_OTHER_THEMES_BUTTON", {"count"}),
        ("EXPLAIN_THEME", {"title"}),
        ("EXPLAIN_THEME_TERM", {"title", "term"}),
        ("EXPLAIN_GLOSS", {"gloss"}),
        ("RULE_CARD_TITLE", {"title"}),
        ("RULE_CARD_TRAP", {"trap"}),
        ("QUESTION_TRANSLATION", {"translation"}),
        ("PLACEMENT_QUESTION", {"n", "total"}),
        ("COUNTER_UP", {"bar", "counter", "top"}),
        ("COUNTER_DOWN", {"bar", "counter", "top"}),
        ("COUNTER_HELD", {"bar", "counter", "top"}),
        ("BUTTON_GAMES_PICKED", {"n"}),
        ("FRIENDS_LINE", {"place", "name", "days", "streak", "today"}),
        ("FRIENDS_YOU", {"name"}),
        ("FRIENDS_MORE", {"n"}),
        ("FRIENDS_LINK", {"link"}),
        ("FRIENDS_JOINED", {"name"}),
        ("FRIENDS_ADDED", {"name"}),
        ("FRIENDS_CONNECTED", {"name"}),
        ("FRIENDS_REWARD_BOTH", {"name"}),
        ("FRIENDS_REWARD_FRIEND", {"name"}),
        ("FRIENDS_REWARD_NOTICE", {"name"}),
        ("FRIENDS_NUDGE", {"name"}),
        ("BUTTON_FRIENDS_REMOVE", {"name"}),
        ("TOPIC_REJECTED", {"topic"}),
    ],
)
def test_templates_take_their_named_fields(name, fields):
    assert {f for _, f, _, _ in string.Formatter().parse(getattr(texts_ru, name)) if f} == fields


def test_the_rejected_topic_notice_is_the_founder_s_wording():
    assert texts_ru.TOPIC_REJECTED == (
        "Тему «{topic}» я не смогу взять для предложений, поэтому они будут на общие темы."
    )


TAGS = re.compile(r"</?(b|i|u|s|code|pre|tg-spoiler|blockquote( expandable)?)>")


def test_no_text_holds_a_character_telegram_html_would_misread():
    # parse mode HTML: a stray <, > or & makes Telegram refuse the message, and the Sender skips a refused message
    for name in (n for n in vars(texts_ru) if n.isupper()):
        assert not set("<>&") & set(TAGS.sub("", getattr(texts_ru, name))), name


def test_button_labels_and_toasts_are_plain_text():  # Telegram reads neither as HTML
    for name in (n for n in vars(texts_ru) if n.isupper() and ("BUTTON" in n or "TOAST" in n)):
        assert not TAGS.search(getattr(texts_ru, name)), name


@pytest.mark.parametrize(
    "name",
    ["BUTTON_DONT_KNOW", "BUTTON_RULE", "BUTTON_NEXT", "BUTTON_LATER", "BUTTON_REPORT", "BUTTON_ONE_MORE"],
)
def test_the_recurring_action_buttons_lead_with_one_emoji(name):
    sign, label = getattr(texts_ru, name).split(" ", 1)
    assert sign and not sign.isalnum() and label[0].isalpha()


@pytest.mark.parametrize(
    "name, sign",
    [
        ("DAY_CARD_STREAK", "🥵"),
        ("STREAK_NOTE_BROKEN", "🥵"),
        ("DAY_CARD_FREEZES", "🥶"),
        ("STREAK_NOTE_FREEZE", "🥶"),
        ("FRIENDS_REWARD_BOTH", "🥶"),
        ("FRIENDS_REWARD_FRIEND", "🥶"),
        ("FRIENDS_REWARD_NOTICE", "🥶"),
    ],
)
def test_the_streak_and_the_freezes_have_their_own_signs(name, sign):  # founder, 2026-12-08
    assert getattr(texts_ru, name).split(" ", 1)[0] == sign
    assert not any(old in getattr(texts_ru, n) for n in vars(texts_ru) if n.isupper() for old in ("🔥", "❄"))


TEXTS = [name for name in vars(texts_ru) if name.isupper()]
LABELS = [  # the button labels whose names do not say BUTTON or BTN
    "ONB_GO",
    "ONB_INTERESTS_DONE",
    "ONB_PICKED",
    "LEVEL_BEGINNER",
    "LEVEL_KNOW",
    "LEVEL_UNSURE",
    "CHECK_TAKE",
    "CHECK_SKIP",
    "FAST_YES",
    "FAST_NO",
    "ZONE_MORE",
    "ZONE_BACK",
    "TIME_MORNING",
    "TIME_AFTERNOON",
    "TIME_EVENING",
    "TIME_NIGHT",
    "TIME_OTHER",
    "PROFILE_LANG_RU",
    "PROFILE_LANG_EN",
    "MISSED_PAUSE",
    "MISSED_TIME",
    "MISSED_FEWER",
    "FOLLOWUP_CONTINUE",
    "ENGLISH_YES",
    "ENGLISH_NO",
]
PLAIN_PREFIXES = ("CITY_", "INTEREST_", "CMD_")  # city and interest buttons, the command menu's descriptions


def plain(name: str) -> bool:
    """A text Telegram never reads as HTML: a toast, a button label or a command's description."""
    return (
        any(word in name for word in ("TOAST", "BUTTON", "_BTN_")) or name in LABELS or name.startswith(PLAIN_PREFIXES)
    )


@pytest.mark.parametrize("name", TEXTS)
def test_every_text_is_html_telegram_accepts(name):
    # a template is checked as written: its fields are filled with escaped content or other texts of this module
    assert_telegram_html(getattr(texts_ru, name))


@pytest.mark.parametrize("name", [name for name in TEXTS if plain(name)])
def test_no_toast_button_label_or_command_description_holds_a_tag(name):
    assert set(LABELS) <= set(TEXTS)
    assert "<" not in getattr(texts_ru, name)


@pytest.mark.parametrize(
    "n, russian, english",
    [
        (1, "1 вопрос", "1 question"),
        (2, "2 вопроса", "2 questions"),
        (4, "4 вопроса", "4 questions"),
        (5, "5 вопросов", "5 questions"),
        (10, "10 вопросов", "10 questions"),
        *((n, f"{n} вопросов", f"{n} questions") for n in (11, 12, 14)),
        (21, "21 вопрос", "21 questions"),
        (22, "22 вопроса", "22 questions"),
    ],
)
def test_a_number_of_questions_has_its_form(n, russian, english):
    assert (texts.questions(n, texts_ru), texts.questions(n, texts_en)) == (russian, english)
