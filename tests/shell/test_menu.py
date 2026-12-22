"""The menu: the bot's one listed command, /menu, whose message carries a button for every screen."""

import re

import pytest
from aiogram import Bot
from aiogram.methods import AnswerCallbackQuery, SendMessage, SetMyCommands

from coach.bot.app import set_commands
from coach.render import texts_en, texts_ru
from coach.render.callbacks import Menu
from coach.store.learners import NewLearner, learner_tx
from tests.shell.conftest import T0, TOKEN, RecordingSession, make_learner

UID = 1001
# the buttons of a learner past onboarding
FULL = ["today", "plan", "stats", "words", "friends", "profile", "help", "lang"]
OLD = {"plan": "/plan", "stats": "/stats", "profile": "/profile", "friends": "/friends", "help": "/help"}
TEXTS = [name for name in vars(texts_ru) if name.isupper()]


def said(calls) -> list[tuple[type, str | None]]:
    return [(type(c), c.text) for c in calls]


async def in_onboarding(harness) -> None:
    """A learner who pressed /start and has answered nothing yet."""
    async with learner_tx(harness.pool, harness.contents, UID, T0, create=NewLearner(chat_id=UID, language_code="ru")):
        pass


async def test_menu_is_the_only_command_the_bot_lists():
    session = RecordingSession()
    await set_commands(Bot(TOKEN, session=session))
    [listed, english] = session.calls  # for every chat, then for a Telegram in English (2026-12-22)
    assert isinstance(listed, SetMyCommands) and isinstance(english, SetMyCommands)
    assert [(c.command, c.description) for c in listed.commands] == [("menu", texts_ru.CMD_MENU)]
    assert listed.language_code is None and listed.scope is None
    assert [(c.command, c.description) for c in english.commands] == [("menu", texts_en.CMD_MENU)]
    assert english.language_code == "en" and english.scope is None


async def test_menu_sends_one_message_with_a_button_for_every_screen(harness):
    await make_learner(harness.pool, harness.content)
    calls = await harness.say(UID, "/menu")
    assert said(calls) == [(SendMessage, texts_ru.MENU)]
    assert harness.last(UID).buttons == [Menu(k=key).pack() for key in FULL]


@pytest.mark.parametrize("key", sorted(OLD))
async def test_a_menu_button_opens_the_screen_its_old_command_opened(harness, key):
    await make_learner(harness.pool, harness.content)
    await harness.say(UID, OLD[key])
    by_command = harness.last(UID)
    await harness.say(UID, "/menu")
    menu = harness.last(UID)
    calls = await harness.tap(UID, Menu(k=key).pack(), message_id=menu.message_id)
    by_button = harness.last(UID)
    assert by_button.message_id != menu.message_id  # a new message: the menu stays above it
    assert (by_button.text, by_button.buttons) == (by_command.text, by_command.buttons)
    assert AnswerCallbackQuery in [type(c) for c in calls]  # the tap is answered


async def test_the_today_button_sends_the_question_of_the_day(harness):
    await make_learner(harness.pool, harness.content)
    await harness.say(UID, "/menu")
    await harness.tap(UID, Menu(k="today").pack(), message_id=harness.last(UID).message_id)
    question = harness.last(UID)
    assert question.text != texts_ru.MENU and question.buttons  # a question with its answer buttons
    await harness.say(UID, "/today")
    assert harness.last(UID).text == question.text  # the same open question, as /today sends it again


async def test_menu_during_onboarding_offers_to_go_on_and_what_works_at_any_step(harness):
    await in_onboarding(harness)
    calls = await harness.say(UID, "/menu")
    assert said(calls) == [(SendMessage, texts_ru.MENU_ONBOARDING)]
    menu = harness.last(UID)
    assert menu.buttons == [Menu(k=key).pack() for key in ("cont", "friends", "help", "lang")]
    await harness.say(UID, "/start")
    step = harness.last(UID)
    await harness.tap(UID, Menu(k="cont").pack(), message_id=menu.message_id)
    assert harness.last(UID).text == step.text  # his onboarding step again


@pytest.mark.parametrize("key", ["today", "plan", "stats", "words", "profile"])
async def test_an_old_full_menu_tapped_during_onboarding_sends_his_step_again(harness, key):
    await in_onboarding(harness)
    await harness.say(UID, "/start")
    step = harness.last(UID)
    await harness.tap(UID, Menu(k=key).pack(), message_id=step.message_id)
    assert harness.last(UID).text == step.text


async def test_the_go_on_button_after_onboarding_opens_the_menu(harness):
    await make_learner(harness.pool, harness.content)
    await harness.tap(UID, Menu(k="cont").pack(), message_id=3)  # the onboarding menu, tapped once he is through
    assert harness.last(UID).text == texts_ru.MENU


async def test_an_unknown_menu_button_is_an_old_button(harness):
    await make_learner(harness.pool, harness.content)
    calls = await harness.tap(UID, Menu(k="nothing").pack(), message_id=3)
    assert said(calls) == [(AnswerCallbackQuery, texts_ru.TOAST_OLD_BUTTON)]


async def test_menu_from_a_stranger_gets_press_start(harness):
    assert said(await harness.say(2002, "/menu")) == [(SendMessage, texts_ru.REPLY_PRESS_START)]
    calls = await harness.tap(2002, Menu(k="plan").pack(), message_id=3)
    assert said(calls) == [(AnswerCallbackQuery, texts_ru.TOAST_PRESS_START)]


@pytest.mark.parametrize("name", TEXTS)
def test_no_text_sends_him_to_a_command_other_than_menu_and_start(name):
    # the old commands still work when typed, but the bot names only /menu, and /start for a stranger
    assert not re.search(r"/(today|plan|stats|profile|friends|help)\b", getattr(texts_ru, name)), name


def test_help_tells_him_where_the_menu_is():
    assert "/menu" in texts_ru.HELP and "/menu" in texts_ru.REPLY_USE_BUTTONS
