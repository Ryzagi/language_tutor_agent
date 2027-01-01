"""The interface language (the founder, 2026-12-22): a learner whose language code starts with "en" gets every
interface text in English, the buttons, his own screens and what the worker or another learner's action sends him;
any other learner gets Russian, as before. A stranger is answered in the language of his Telegram. The exercises,
their Russian translation, the explanations (``explain_lang``) and the rule cards stay as they are."""

import ast
import html
import re
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from aiogram.methods import AnswerCallbackQuery, EditMessageText, SendMessage

from coach.content.model import GAMES_TOPIC, INTERESTS
from coach.engine.codec import notebook_from_json
from coach.engine.levels import Level
from coach.engine.notebook import Streak, TagHit
from coach.engine.rules import RULES
from coach.engine.session import day_completed, new_notebook
from coach.flow import daily, onboarding, profile
from coach.flow.out import Screen, Send
from coach.render import cards, texts, texts_en, texts_ru
from coach.render.callbacks import Ans, Menu, More, Next, Onb, Prof
from coach.render.texts import day as written_day
from coach.store import stock
from coach.store.learners import learner_tx
from tests.shell.conftest import T0, Shown, make_learner
from tests.shell.test_friends import (
    INVITER,
    NOON,
    befriend,
    code_of,
    completed,
    ends,
    finisher,
    friend_of,
    learner,
    notebook,
    notices,
    under_card,
)

UID, STRANGER = 1001, 2002
ENGLISH_HELP = texts_en.HELP.format(language="English")
RUSSIAN_HELP = texts_ru.HELP.format(language="английского")
CYRILLIC = re.compile(r"[Ѐ-ӿ]")
SCREENS = ["plan", "stats", "profile", "friends", "help"]
FULL = ["today", "plan", "stats", "words", "friends", "profile", "help"]
RULE_CARD = "📘 <b>"  # how a rule card, Russian content, begins
EXPLANATION = "📈 "  # and how the explanation of an answered question does, which holds Russian content too
BOUNDARY = datetime(2026, 12, 7, 20, 40, tzinfo=UTC)  # make_learner's first boundary: 21:40 in Berlin


def interface(text: str) -> str:
    """A message's own words: without an exercise's sentence or option in its quote, or a translation behind its
    spoiler. A folded quote is the bot's own text (the help's, a placement's result), so it stays."""
    text = re.sub(r"<blockquote>.*?</blockquote>", "", text, flags=re.DOTALL)
    return re.sub(r"<tg-spoiler>.*?</tg-spoiler>", "", text, flags=re.DOTALL)


def assert_english(shown: Shown) -> None:
    """Not a Russian letter in the message's own words or on its buttons, but for the greeting's button to Russian,
    which names that language in itself."""
    assert not CYRILLIC.search(interface(shown.text)), shown.text
    russian = [label for label in shown.labels if CYRILLIC.search(label)]
    assert russian in ([], [texts_en.BUTTON_OTHER_LANGUAGE]), shown.labels


def said(calls: list[Any]) -> list[tuple[type, str | None]]:
    return [(type(c), c.text) for c in calls]


def first_theme(content: Any) -> str:
    """The theme a new B1 notebook starts with: the one its first question and its plan name."""
    return new_notebook(Level.B1, content.tmap).first_theme


def with_mistakes(nb: Any, content: Any) -> Any:
    """``nb`` on day 20 with two mistakes of one tag of his first theme, so the statistics name a theme."""
    theme = content.tmap.get(first_theme(content))
    tag = theme.tags[0]
    hits = tuple(TagHit(tag, content.tmap.family(tag), content.tmap.owner(tag), theme.id, day) for day in (19, 20))
    return replace(nb, day=20, tag_hits=hits)


def titles(content: Any, lang: str) -> tuple[str, str]:
    """The escaped titles, in ``lang``, of his first theme (the plan's) and of the theme his mistakes name."""
    owner = content.tmap.owner(content.tmap.get(first_theme(content)).tags[0])
    return html.escape(content.title(first_theme(content), lang)), html.escape(content.title(owner, lang))


# His language


@pytest.mark.parametrize(
    "code, texts", [("en", texts_en), ("en-GB", texts_en), ("EN", texts_en), ("ru", texts_ru), ("uk", texts_ru)]
)
async def test_the_menu_is_in_the_language_his_stored_code_gives(harness, code, texts):
    await make_learner(harness.pool, harness.content, language_code=code)
    calls = await harness.say(UID, "/menu", language_code="de")  # the client's code of the moment changes nothing
    assert said(calls) == [(SendMessage, texts.MENU)]
    menu = harness.last(UID)
    assert menu.buttons[: len(FULL)] == [Menu(k=key).pack() for key in FULL]
    labels = [texts.MENU_BUTTON_TODAY, texts.MENU_BUTTON_PLAN, texts.MENU_BUTTON_STATS, texts.MENU_BUTTON_WORDS]
    assert menu.labels[:4] == labels


async def test_a_learner_without_a_code_gets_russian(harness):
    await make_learner(harness.pool, harness.content, language_code=None)
    assert said(await harness.say(UID, "/menu")) == [(SendMessage, texts_ru.MENU)]


@pytest.mark.parametrize("key", SCREENS)
async def test_every_screen_of_the_menu_comes_in_english_to_an_english_learner(harness, key):
    nb = with_mistakes(new_notebook(Level.B1, harness.content.tmap), harness.content)
    await make_learner(harness.pool, harness.content, nb=nb, language_code="en")
    await harness.say(UID, "/menu")
    assert_english(harness.last(UID))
    await harness.tap(UID, Menu(k=key).pack(), message_id=harness.last(UID).message_id)
    opened = harness.last(UID)
    assert_english(opened)
    plan_title, stats_title = titles(harness.content, "en")
    expected = {
        "plan": (texts_en.PLAN_PACE, plan_title),  # theme titles in English too
        "stats": (texts_en.STATS_TITLE, stats_title),
        "profile": ("👤 <b>Profile</b>", texts_en.INTEREST_GENERAL),
        "friends": (texts_en.FRIENDS_NONE, texts_en.FRIENDS_LINK.split(":")[0]),
        "help": (ENGLISH_HELP, ENGLISH_HELP),
    }[key]
    assert all(part in opened.text for part in expected), opened.text


@pytest.mark.parametrize("key", SCREENS)
async def test_every_screen_of_the_menu_still_comes_in_russian_to_a_russian_learner(harness, key):
    nb = with_mistakes(new_notebook(Level.B1, harness.content.tmap), harness.content)
    await make_learner(harness.pool, harness.content, nb=nb)
    await harness.tap(UID, Menu(k=key).pack(), message_id=3, language_code="en")  # his Telegram is English now
    opened = harness.last(UID)
    plan_title, stats_title = titles(harness.content, "ru")
    expected = {
        "plan": (texts_ru.PLAN_PACE, plan_title),
        "stats": (texts_ru.STATS_TITLE, stats_title),
        "profile": ("👤 <b>Профиль</b>", texts_ru.INTEREST_GENERAL),
        "friends": (texts_ru.FRIENDS_NONE,),
        "help": (RUSSIAN_HELP,),
    }[key]
    assert all(part in opened.text for part in expected), opened.text


async def test_the_profile_s_screens_come_in_english(harness):
    await make_learner(harness.pool, harness.content, language_code="en")
    await harness.say(UID, "/profile")
    profile = harness.last(UID)
    assert profile.labels[0] == texts_en.PROFILE_BUTTON_INTERESTS
    for data in profile.buttons[:8]:  # every setting's screen, edited into the profile's message, and the retake
        await harness.tap(UID, data, message_id=profile.message_id)
        [edited] = [shown for shown in harness.chat(UID) if shown.message_id == profile.message_id]
        assert_english(edited)
    for message in harness.chat(UID):
        assert_english(message)


# A question and its explanation


def question_in(harness: Any) -> Shown:
    """His last message with answer buttons."""
    return [shown for shown in harness.chat(UID) if shown.buttons and shown.buttons[0].startswith("a:")][-1]


@pytest.mark.parametrize("explain_lang", ["en", "ru"])
async def test_a_question_its_buttons_and_its_explanation_come_in_english(harness, explain_lang):
    await make_learner(harness.pool, harness.content, language_code="en", explain_lang=explain_lang)
    await harness.say(UID, "/menu")
    await harness.tap(UID, Menu(k="today").pack(), message_id=harness.last(UID).message_id)
    card, question = harness.chat(UID)[-2:]
    assert card.text.startswith(RULE_CARD) and CYRILLIC.search(card.text)  # the rule card stays Russian content
    assert question == question_in(harness)
    assert_english(question)
    assert question.labels[-2:] == [texts_en.BUTTON_DONT_KNOW, texts_en.BUTTON_RULE]
    kinds = [texts_en.KIND_FILL_GAP, texts_en.KIND_PICK_WORD, texts_en.KIND_PICK_SENTENCE, texts_en.KIND_PICK_REPLY]
    assert any(question.text.startswith(kind) for kind in [*kinds, texts_en.KIND_PICK_MEANING])
    serial = int(question.buttons[0].split(":")[1])
    calls = await harness.tap(UID, Ans(s=serial, o=9).pack(), message_id=question.message_id)
    explained = harness.last(UID)
    assert explained.message_id == question.message_id  # edited in place
    assert texts_en.EXPLAIN_DONT_KNOW in explained.text
    title = html.escape(harness.content.title(first_theme(harness.content), "en"))
    assert texts_en.EXPLAIN_THEME.split("{")[0] + title in explained.text  # in English, whatever the explanations'
    assert explained.labels[0] == texts_en.BUTTON_NEXT
    assert explained.labels[-2:] == [texts_en.BUTTON_RULE, texts_en.BUTTON_REPORT]
    assert not [label for label in explained.labels if CYRILLIC.search(label)]
    if explain_lang == "en":  # every word of it in English but a glossed word's Russian meaning, which is content
        gloss = texts_en.EXPLAIN_GLOSS.split("{")[0]
        assert not CYRILLIC.search("\n".join(line for line in explained.text.split("\n") if gloss not in line))
    else:
        assert CYRILLIC.search(explained.text)  # why it is right, in Russian as he chose
    rule = await harness.tap(UID, f"r:{serial}", message_id=question.message_id)
    assert harness.last(UID).text.startswith(RULE_CARD)  # the Rule button: the Russian card again
    assert AnswerCallbackQuery in [type(c) for c in calls + rule]


async def test_a_russian_learner_with_english_explanations_keeps_his_russian_interface(harness):
    await make_learner(harness.pool, harness.content, explain_lang="en")
    await harness.tap(UID, Menu(k="today").pack(), message_id=3, language_code="en")
    question = question_in(harness)
    assert question.labels[-2:] == [texts_ru.BUTTON_DONT_KNOW, texts_ru.BUTTON_RULE]
    serial = int(question.buttons[0].split(":")[1])
    await harness.tap(UID, Ans(s=serial, o=9).pack(), message_id=question.message_id)
    explained = harness.last(UID)
    assert texts_ru.EXPLAIN_DONT_KNOW in explained.text
    title = html.escape(harness.content.title(first_theme(harness.content), "en"))
    assert texts_ru.EXPLAIN_THEME.split("{")[0] + title in explained.text  # as before: as his explanations are
    assert explained.labels[0] == texts_ru.BUTTON_NEXT


async def topic_line(harness: Any, ui: str, explain_lang: str) -> tuple[str, Any]:
    """The topic line of his first explanation at B1, after "I don't know", and the exercise it explains."""
    await make_learner(harness.pool, harness.content, language_code=ui, explain_lang=explain_lang)
    await harness.tap(UID, Menu(k="today").pack(), message_id=3)
    question = question_in(harness)
    serial = int(question.buttons[0].split(":")[1])
    await harness.tap(UID, Ans(s=serial, o=9).pack(), message_id=question.message_id)
    [explained] = [shown for shown in harness.chat(UID) if shown.message_id == question.message_id]
    async with learner_tx(harness.pool, harness.contents, UID, T0) as tx:
        assert tx is not None
        sent = await stock.get_sent(tx, serial)
    assert sent is not None
    [line] = [line for line in explained.text.split("\n") if line.startswith("📚")]
    return line, sent.exercise


@pytest.mark.parametrize("ui", ["en", "ru"])
@pytest.mark.parametrize("explain_lang", ["en", "ru"])
async def test_the_topic_line_at_b1_names_the_theme_once(harness, ui, explain_lang):
    line, ex = await topic_line(harness, ui, explain_lang)
    t = texts_en if ui == "en" else texts_ru
    title_en = html.escape(harness.content.title(ex.theme_id, "en"))
    assert html.escape(ex.term_en) == title_en  # as in the stock: the term is the English title
    if ui == explain_lang == "ru":  # exactly as before: the Russian title, the English term in brackets
        title_ru = html.escape(harness.content.title(ex.theme_id, "ru"))
        assert line == t.EXPLAIN_THEME_TERM.format(title=title_ru, term=title_en)
    else:  # the English title once, and no bracket
        assert line == t.EXPLAIN_THEME.format(title=title_en)
        assert line.count(title_en) == 1


async def test_an_english_learner_at_b1_reads_the_topic_once_without_a_bracket(harness):
    line, ex = await topic_line(harness, "en", "ru")
    title = html.escape(harness.content.title(ex.theme_id, "en"))
    assert line == f"📚 <b>Topic:</b> {title}" and line.count(title) == 1


async def test_a_russian_learner_at_b1_still_reads_the_russian_title_with_the_english_term(harness):
    line, ex = await topic_line(harness, "ru", "ru")
    title_ru = html.escape(harness.content.title(ex.theme_id, "ru"))
    assert line == f"📚 <b>Тема:</b> {title_ru} ({html.escape(ex.term_en)})"


async def test_the_day_card_comes_in_english(pool, content, contents):
    await make_learner(pool, content, language_code="en")
    async with learner_tx(pool, contents, UID, T0) as tx:
        assert tx is not None and tx.nb is not None
        tx.nb = replace(tx.nb, today=replace(tx.nb.today, served_main=3, answered=3))
        card = cards.day_card(tx)
        outs = await daily.day_end(tx)
    assert card.text.startswith(texts_en.DAY_CARD_TITLE)
    assert not CYRILLIC.search(card.text)
    assert not [b.text for row in card.rows for b in row if CYRILLIC.search(b.text)]
    assert outs and all(not CYRILLIC.search(o.screen.text) for o in outs if hasattr(o, "screen"))
    assert html.escape(content.title(first_theme(content), "en")) in card.text


@pytest.mark.parametrize("code, t, shown", [("en", texts_en, "8 December 2026"), ("ru", texts_ru, "08.12.2026")])
async def test_the_retake_s_date_is_written_as_his_language_writes_a_date(pool, content, contents, code, t, shown):
    last = T0 - timedelta(days=RULES.retake_every_days - 1)  # it opens again at T0 + 1 day, 07:00 in Berlin
    await make_learner(pool, content, last_placement_at=last, language_code=code)
    async with learner_tx(pool, contents, UID, T0) as tx:
        assert tx is not None
        outs = await profile.choose(tx, T0, "retake", "1")
    assert outs == [Send(Screen(t.PROFILE_RETAKE_WAIT.format(date=shown)))]


@pytest.mark.parametrize(
    "when, code, shown",
    [
        (date(2027, 3, 22), "en", "22 March 2027"),
        (date(2027, 3, 5), "en-GB", "5 March 2027"),
        (date(2027, 1, 1), "en", "1 January 2027"),
        (date(2027, 12, 31), "en", "31 December 2027"),
        (date(2027, 3, 5), "ru", "05.03.2027"),
        (date(2027, 12, 31), None, "31.12.2027"),
    ],
)
def test_a_date_is_written_with_the_english_month_s_name_or_the_russian_way(when, code, shown):
    assert written_day(when, code) == shown


# What the worker sends


@pytest.mark.parametrize("code, texts", [("en", texts_en), ("ru", texts_ru)])
async def test_the_daily_reminder_comes_in_his_language(harness, code, texts):
    nb = new_notebook(Level.B1, harness.content.tmap)
    nb = replace(nb, today=replace(nb.today, served_main=1, answered=1))  # 2 of the day's 3 still to answer
    await make_learner(harness.pool, harness.content, nb=nb, notified_day=1, notified_at=T0, language_code=code)
    harness.clock.set(datetime(2026, 12, 7, 16, 40, tzinfo=UTC))  # 17:40 in Berlin: 4 hours before his 21:40
    assert (await harness.tick()).reminders == 1
    assert await harness.drain() == 1
    reminder = harness.last(UID)
    assert (reminder.text, reminder.labels) == (texts.REMINDER.format(left=2), [texts.MENU_BUTTON_TODAY])
    assert reminder.buttons == [Menu(k="today").pack()]


async def test_the_day_s_first_question_and_the_missed_days_notice_come_in_english(harness):
    await make_learner(harness.pool, harness.content, notified_day=1, language_code="en")
    for n in range(3):  # three boundaries with nothing answered: the third brings the notice
        harness.clock.set(BOUNDARY + n * timedelta(days=1))
        await harness.tick()
        await harness.drain()
    shown = [s for s in harness.chat(UID) if not s.text.startswith(RULE_CARD)]
    assert any(s.buttons and s.buttons[0].startswith("a:") for s in shown)  # the day's question
    assert any(s.text == texts_en.MISSED_NOTICE for s in shown), [s.text for s in shown]
    for message in shown:
        assert_english(message)


async def test_the_follow_up_comes_in_english(harness):
    await harness.say(STRANGER, "/start", language_code="en")
    harness.clock.set(T0 + timedelta(hours=24))
    assert (await harness.tick()).followups == 1
    await harness.drain()
    followup = harness.last(STRANGER)
    assert (followup.text, followup.labels) == (texts_en.FOLLOWUP, [texts_en.FOLLOWUP_CONTINUE])


# A stranger


@pytest.mark.parametrize("code, texts", [("en", texts_en), ("en-US", texts_en), ("ru", texts_ru), ("de", texts_ru)])
async def test_a_stranger_is_told_to_press_start_in_the_language_of_his_telegram(harness, code, texts):
    assert said(await harness.say(STRANGER, "/menu", language_code=code)) == [(SendMessage, texts.REPLY_PRESS_START)]
    calls = await harness.tap(STRANGER, Menu(k="plan").pack(), message_id=3, language_code=code)
    assert said(calls) == [(AnswerCallbackQuery, texts.TOAST_PRESS_START)]
    calls = await harness.tap(STRANGER, "zz:unknown", message_id=3, language_code=code)  # the catch-all's old button
    assert said(calls) == [(AnswerCallbackQuery, texts.TOAST_OLD_BUTTON)]


async def test_a_stranger_without_a_code_is_told_in_russian(harness):
    assert said(await harness.say(STRANGER, "/menu", language_code=None)) == [(SendMessage, texts_ru.REPLY_PRESS_START)]


async def test_the_catch_all_answers_a_learner_in_his_stored_language_not_his_telegram_s(harness):
    await make_learner(harness.pool, harness.content, language_code="en")
    calls = await harness.tap(UID, "zz:unknown", message_id=3, language_code="ru")
    assert said(calls) == [(AnswerCallbackQuery, texts_en.TOAST_OLD_BUTTON)]


def onb(key: str, value: str) -> str:
    return Onb(k=key, v=value).pack()


async def switches(pool: Any) -> list[Any]:
    """The data of every stored switch of the interface language, in order."""
    async with pool.connection() as conn:
        found = await conn.execute("select data from coach.event where kind = 'interface_language' order by id")
        return [row["data"] for row in await found.fetchall()]


async def test_a_stranger_whose_telegram_is_english_signs_up_into_english_onboarding(harness):
    await harness.say(STRANGER, "/start", language_code="en-US")
    assert (await learner(harness.pool, STRANGER))["language_code"] == "en-US"  # kept as Telegram gave it
    greeting = harness.last(STRANGER)
    assert (greeting.text, greeting.labels) == (texts_en.ONB_GREETING, [texts_en.ONB_GO, "🌐 Интерфейс на русском"])
    taps = [
        onb("greeting", "go"),
        onb("language", "en"),
        onb("interests", "general"),
        onb("interests", "games"),
        onb("interests", "lol"),
        onb("interests", "back"),
        onb("interests", "done"),
        onb("level", "know"),
        onb("declared", "B1"),
        onb("check", "0"),
    ]
    settings = [
        onb("questions", "1"),
        onb("fast", "1"),
        onb("time", "grid"),
        onb("time", "2100"),
        onb("zone", "Europe/Berlin"),
    ]
    for data in taps:
        await harness.tap(STRANGER, data, message_id=harness.last(STRANGER).message_id, language_code="en-US")
    for n in range(3):
        question = harness.last(STRANGER)
        await harness.tap(STRANGER, question.buttons[-2], message_id=question.message_id)
        if n < 2:
            await harness.tap(STRANGER, Next().pack(), message_id=question.message_id)
    for data in settings:
        await harness.tap(STRANGER, data, message_id=harness.last(STRANGER).message_id, language_code="en-US")
    assert (await learner(harness.pool, STRANGER))["onboarding_step"] == "done"
    shown = harness.chat(STRANGER)
    assert any(s.text == texts_en.ONB_DONE.format(time="21:00") for s in shown)
    for message in shown:
        if not message.text.startswith((RULE_CARD, EXPLANATION)):
            assert_english(message)


@pytest.mark.parametrize("code", ["ru", "uk", None])
async def test_any_other_stranger_signs_up_into_russian_onboarding(harness, code):
    await harness.say(STRANGER, "/start", language_code=code)
    greeting = harness.last(STRANGER)
    assert (greeting.text, greeting.labels) == (texts_ru.ONB_GREETING, [texts_ru.ONB_GO, "🌐 Interface in English"])
    await harness.tap(STRANGER, onb("greeting", "go"), message_id=greeting.message_id, language_code="en")
    assert harness.last(STRANGER).text == texts_ru.ONB_LANGUAGE  # his stored code, not his Telegram's of the moment


async def test_the_greeting_s_own_button_switches_the_language_in_place_and_the_setup_goes_on_in_it(harness):
    """Telegram's code is not always the language he reads: a learner whose Telegram was in English signed up with
    "ru" and got Russian (2026-12-23). One tap on the first screen puts it right."""
    await harness.say(STRANGER, "/start", language_code="ru")
    greeting = harness.last(STRANGER)
    harness.clock.now += timedelta(hours=2)
    calls = await harness.tap(STRANGER, greeting.buttons[1], message_id=greeting.message_id, language_code="ru")
    switched = harness.last(STRANGER)
    assert (switched.message_id, switched.text) == (greeting.message_id, texts_en.ONB_GREETING)  # the same message
    assert switched.labels == [texts_en.ONB_GO, "🌐 Интерфейс на русском"]  # each language named in itself
    assert [type(c) for c in calls if not isinstance(c, AnswerCallbackQuery)] == [EditMessageText]
    row = await learner(harness.pool, STRANGER)
    assert (row["language_code"], row["onboarding_step"]) == ("en", "greeting")
    assert row["onboarding_at"] == harness.clock.now  # he is here: the reminder of an unfinished start counts from now
    await harness.tap(STRANGER, onb("greeting", "go"), message_id=greeting.message_id, language_code="ru")
    assert harness.last(STRANGER).text == texts_en.ONB_LANGUAGE  # the setup goes on in English
    assert await switches(harness.pool) == [{"lang": "en"}]  # counted as the menu's switch is


async def test_the_greeting_s_button_switches_back_and_a_second_tap_on_it_changes_nothing(harness):
    await harness.say(STRANGER, "/start", language_code="en")
    greeting = harness.last(STRANGER)
    for stored, t in (("ru", texts_ru), ("en", texts_en)):
        button = harness.last(STRANGER).buttons[1]
        for _ in range(2):  # it names its language, so a double tap does not turn it back
            await harness.tap(STRANGER, button, message_id=greeting.message_id)
            assert (await learner(harness.pool, STRANGER))["language_code"] == stored
            assert harness.last(STRANGER).text == t.ONB_GREETING
    assert len(harness.chat(STRANGER)) == 1
    assert await switches(harness.pool) == [{"lang": "ru"}, {"lang": "en"}]


WAY = [  # the start by taps, and what is under way after each: the screen in his interface language, or a question
    (onb("greeting", "go"), lambda t: t.ONB_LANGUAGE),
    (onb("language", "en"), lambda t: t.ONB_INTERESTS),
    (onb("interests", "travel"), lambda t: t.ONB_INTERESTS),
    (onb("interests", "done"), lambda t: t.ONB_LEVEL.format(language=texts.language_of("en", t))),
    (onb("level", "know"), lambda t: t.ONB_DECLARED),
    (onb("declared", "B1"), lambda t: t.ONB_CHECK_OFFER.format(level="B1", questions=texts.questions(10, t))),
    (onb("check", "0"), None),
]
SETTINGS = [(onb("questions", "3"), lambda t: t.ONB_TIME), (onb("time", "2100"), lambda t: t.ONB_ZONE)]


async def switched_past_the_greeting(harness, t: Any, shown: Any) -> None:
    """He taps the greeting's other button: the greeting turns into ``t`` where it stands, a toast says so, and the
    screen he is at comes again in ``t`` as ``shown`` gives it; with None nothing else is sent. Nothing of his
    changes but the language and, until the start is over, when he was last seen at it."""
    before, greeting = await learner(harness.pool, STRANGER), harness.chat(STRANGER)[0]
    harness.clock.now += timedelta(minutes=1)
    calls = await harness.tap(STRANGER, greeting.buttons[-1], message_id=greeting.message_id)
    assert toast(calls) == t.TOAST_UI_LANG_SET
    turned = harness.chat(STRANGER)[0]
    assert (turned.text, turned.labels) == (t.ONB_GREETING, [t.BUTTON_OTHER_LANGUAGE])  # Start would be an old button
    sent = [c.text for c in calls if isinstance(c, SendMessage)]
    assert sent == ([] if shown is None else [shown(t)])
    row, begun = await learner(harness.pool, STRANGER), before["onboarding_step"] == "done"
    seen = before["onboarding_at"] if begun else harness.clock.now
    assert row == {**before, "language_code": "en" if t is texts_en else "ru", "onboarding_at": seen}


async def test_the_greeting_s_button_works_at_every_step_and_his_screen_comes_again_in_the_language_he_picked(harness):
    """A learner pressed Start, met the next screen in Russian and went back to the greeting's button: five taps on it
    did nothing (2026-12-31). The whole start is walked here with a switch at every step."""
    await harness.say(STRANGER, "/start", language_code="ru")
    t, other = texts_ru, texts_en
    for data, shown in WAY:
        await harness.tap(STRANGER, data, message_id=harness.last(STRANGER).message_id)
        t, other = other, t
        await switched_past_the_greeting(harness, t, shown)
    for n in range(3):
        question = harness.last(STRANGER)
        await harness.tap(STRANGER, question.buttons[-2], message_id=question.message_id)
        if n < 2:  # no question is open now, yet the settings wait for the last answer
            t, other = other, t
            await switched_past_the_greeting(harness, t, None)
            await harness.tap(STRANGER, Next().pack(), message_id=question.message_id)
    assert harness.last(STRANGER).buttons[0] == onb("questions", "1")  # the first setting
    t, other = other, t
    await switched_past_the_greeting(harness, t, lambda _: harness.last(STRANGER).text)
    assert t.PACE_TITLE in harness.last(STRANGER).text
    for data, shown in SETTINGS:
        await harness.tap(STRANGER, data, message_id=harness.last(STRANGER).message_id)
        t, other = other, t
        await switched_past_the_greeting(harness, t, shown)
    await harness.tap(STRANGER, onb("zone", "Europe/Berlin"), message_id=harness.last(STRANGER).message_id)
    row = await learner(harness.pool, STRANGER)
    assert (row["onboarding_step"], row["setup_step"], row["zone"]) == ("done", None, "Europe/Berlin")
    async with harness.pool.connection() as conn:  # as if Telegram had not taken the day card that came then
        await conn.execute("update coach.learner set day_card_day = 0")
    t, other = other, t
    await switched_past_the_greeting(harness, t, None)  # past the start and its settings only the greeting turns
    assert len(await switches(harness.pool)) == len(WAY) + 2 + 1 + len(SETTINGS) + 1


async def test_the_greeting_s_button_in_the_test_leaves_the_question_and_the_next_one_is_in_the_language(harness):
    await harness.say(STRANGER, "/start", language_code="ru")
    for data in (onb("greeting", "go"), onb("language", "en"), onb("interests", "general"), onb("interests", "done")):
        await harness.tap(STRANGER, data, message_id=harness.last(STRANGER).message_id)
    await harness.tap(STRANGER, onb("level", "unsure"), message_id=harness.last(STRANGER).message_id)
    await switched_past_the_greeting(harness, texts_en, None)
    question = harness.last(STRANGER)
    await harness.tap(STRANGER, question.buttons[0], message_id=question.message_id)
    assert harness.last(STRANGER).text.startswith(texts_en.PLACEMENT_QUESTION.format(n=2, total=10))


async def test_a_second_tap_past_the_greeting_sends_his_screen_once(harness):
    await harness.say(STRANGER, "/start", language_code="ru")
    greeting = harness.last(STRANGER)
    await harness.tap(STRANGER, onb("greeting", "go"), message_id=greeting.message_id)
    for _ in range(2):
        harness.clock.advance(timedelta(hours=23))
        calls = await harness.tap(STRANGER, greeting.buttons[1], message_id=greeting.message_id)
        assert toast(calls) == texts_en.TOAST_UI_LANG_SET
        assert (await learner(harness.pool, STRANGER))["onboarding_at"] == harness.clock.now  # he is at it
    assert [s.text for s in harness.chat(STRANGER)] == [
        texts_en.ONB_GREETING,
        texts_ru.ONB_LANGUAGE,
        texts_en.ONB_LANGUAGE,
    ]
    assert await switches(harness.pool) == [{"lang": "en"}]


async def his_notebook(harness) -> Any:
    async with harness.pool.connection() as conn:
        found = await conn.execute(
            "select n.body from coach.notebook n join coach.learner l on l.id = n.learner_id where l.tg_user_id = %s",
            (STRANGER,),
        )
        return notebook_from_json((await found.fetchone())["body"])


async def answer(harness) -> None:
    question = harness.last(STRANGER)
    await harness.tap(STRANGER, question.buttons[-2], message_id=question.message_id)


async def answer_the_rest(harness) -> None:
    """The open question and those a Next brings after it, to the day's end."""
    await answer(harness)
    while Next().pack() in harness.last(STRANGER).buttons:
        await harness.tap(STRANGER, Next().pack(), message_id=harness.last(STRANGER).message_id)
        await answer(harness)


async def next_day(harness) -> None:
    harness.clock.set((await learner(harness.pool, STRANGER))["next_boundary_at"] + timedelta(seconds=30))
    await harness.tick()
    await harness.drain()


async def to_the_first_question(harness) -> None:
    await harness.say(STRANGER, "/start", language_code="ru")
    for data, _ in WAY:
        await harness.tap(STRANGER, data, message_id=harness.last(STRANGER).message_id)


async def to_the_settings(harness, left_at: str) -> None:
    """From /start in Russian through his first three questions to the setting he leaves unanswered."""
    await to_the_first_question(harness)
    await answer_the_rest(harness)
    for data, _ in SETTINGS:
        if (await learner(harness.pool, STRANGER))["setup_step"] != left_at:
            await harness.tap(STRANGER, data, message_id=harness.last(STRANGER).message_id)
    assert (await learner(harness.pool, STRANGER))["setup_step"] == left_at


@pytest.mark.parametrize("left_at", onboarding.SETTINGS)
async def test_a_setting_he_left_does_not_come_under_the_next_day_s_question_nor_on_any_later_day(harness, left_at):
    await to_the_settings(harness, left_at)
    for day in range(2, 6):
        await next_day(harness)
        nb = await his_notebook(harness)
        assert nb.day == day and nb.today.open is not None
        t = texts.of((await learner(harness.pool, STRANGER))["language_code"])
        await switched_past_the_greeting(harness, texts_ru if t is texts_en else texts_en, None)  # the question is open
        await answer_the_rest(harness)
        assert day_completed(await his_notebook(harness))
        await switched_past_the_greeting(harness, t, None)  # and with the day's questions done


@pytest.mark.parametrize("day", [2, 4])
async def test_a_setting_first_asked_on_a_later_day_comes_again_in_the_language(harness, day):
    """One who left after one question has the rest on the day he is back, and the settings when they are done."""
    await to_the_first_question(harness)
    await answer(harness)
    for _ in range(2, day + 1):
        await next_day(harness)
    harness.clock.advance(timedelta(minutes=1))
    await harness.say(STRANGER, "/today")  # his open question again, under the notice of the days he missed
    await answer_the_rest(harness)
    assert (await his_notebook(harness)).day == day
    for t in (texts_en, texts_ru):
        await switched_past_the_greeting(harness, t, lambda _: harness.last(STRANGER).text)
        asked = harness.last(STRANGER)
        assert t.PACE_TITLE in asked.text and asked.buttons[0] == onb("questions", "1")


@pytest.mark.parametrize("opened", ["a retake of the level test", "one more question"])
async def test_a_setting_he_left_does_not_come_under_what_he_has_opened_himself(harness, opened):
    await to_the_settings(harness, "questions")
    if opened == "one more question":
        await harness.tap(STRANGER, More().pack(), message_id=harness.last(STRANGER).message_id)
        assert (await his_notebook(harness)).today.open is not None
    else:
        await harness.say(STRANGER, "/profile")
        await harness.tap(STRANGER, Prof(k="retake", v="1").pack(), message_id=harness.last(STRANGER).message_id)
        assert harness.last(STRANGER).text.startswith(texts_ru.PLACEMENT_QUESTION.format(n=1, total=10))
    await switched_past_the_greeting(harness, texts_en, None)


# A greeting sent before 2027-01-01: the value of its button is "lang", whichever language the button names

OLD_SWITCH = onb("greeting", "lang")


async def old_greeting(harness, monkeypatch, code: str, label: str | None = None) -> Shown:
    """The greeting of his /start, in the language of ``code``, as such a greeting stands in his chat; ``label`` is
    that of its button where it read differently."""
    now = onboarding._greeting_screen

    def then(tx: Any) -> Screen:
        (go, other), t = now(tx).rows, texts.of(tx.learner.language_code)
        return Screen(t.ONB_GREETING, (go, (replace(other[0], text=label or other[0].text, data=OLD_SWITCH),)))

    with monkeypatch.context() as before:
        before.setattr(onboarding, "_greeting_screen", then)
        await harness.say(STRANGER, "/start", language_code=code)
    greeting = harness.last(STRANGER)
    assert greeting.buttons == [onb("greeting", "go"), OLD_SWITCH]
    return greeting


@pytest.mark.parametrize("past", [False, True])
@pytest.mark.parametrize("has_it", [False, True])
@pytest.mark.parametrize(
    "code, label, named",
    [("ru", None, "en"), ("en", None, "ru"), ("ru", "🌐 English", "en"), ("en", "🌐 Русский", "ru")],
)
async def test_the_button_of_an_old_greeting_leads_to_the_language_it_names(
    harness, monkeypatch, code, label, named, has_it, past
):
    """The learner of 2026-12-31 ``has_it`` from the menu, above a greeting that still says "Interface in English"."""
    greeting, t = await old_greeting(harness, monkeypatch, code, label), texts.of(named)
    if past:
        await harness.tap(STRANGER, onb("greeting", "go"), message_id=greeting.message_id)
    if has_it:
        await harness.say(STRANGER, "/menu")
        await harness.tap(STRANGER, {"en": TO_EN, "ru": TO_RU}[named], message_id=harness.last(STRANGER).message_id)
    calls = await harness.tap(STRANGER, OLD_SWITCH, message_id=greeting.message_id)
    assert (await learner(harness.pool, STRANGER))["language_code"] == named
    assert await switches(harness.pool) == [{"lang": named}]
    assert harness.chat(STRANGER)[0].text == t.ONB_GREETING
    assert toast(calls) == (t.TOAST_UI_LANG_SET if past else None)
    assert [c.text for c in calls if isinstance(c, SendMessage)] == ([t.ONB_LANGUAGE] if past and not has_it else [])


async def test_taps_on_two_old_greetings_lead_to_one_language(harness, monkeypatch):
    first = await old_greeting(harness, monkeypatch, "ru")
    second = await old_greeting(harness, monkeypatch, "ru")
    await harness.tap(STRANGER, onb("greeting", "go"), message_id=second.message_id)
    for greeting in (first, second):
        await harness.tap(STRANGER, OLD_SWITCH, message_id=greeting.message_id)
        assert (await learner(harness.pool, STRANGER))["language_code"] == "en"
    assert [s.text for s in harness.chat(STRANGER)] == [
        texts_en.ONB_GREETING,
        texts_en.ONB_GREETING,
        texts_ru.ONB_LANGUAGE,
        texts_en.ONB_LANGUAGE,
    ]


@pytest.mark.parametrize("turned", [False, True])
@pytest.mark.parametrize("code, named", [("ru", "en"), ("en", "ru")])
async def test_quick_taps_on_an_old_greeting_switch_once(harness, monkeypatch, code, named, turned):
    """He taps again before he sees the greeting turn. The update then carries it as he tapped it, or ``turned``."""
    greeting = await old_greeting(harness, monkeypatch, code)
    await harness.tap(STRANGER, onb("greeting", "go"), message_id=greeting.message_id)
    for _ in range(4):
        shown = None if turned else greeting
        await harness.tap(STRANGER, OLD_SWITCH, message_id=greeting.message_id, shown=shown)
    assert (await learner(harness.pool, STRANGER))["language_code"] == named
    assert [s.text for s in harness.chat(STRANGER)][1:] == [texts.of(c).ONB_LANGUAGE for c in (code, named)]
    assert await switches(harness.pool) == [{"lang": named}]


async def test_an_old_greeting_telegram_does_not_show_the_bot_leads_to_the_other_language(harness, monkeypatch):
    greeting = await old_greeting(harness, monkeypatch, "ru")
    await harness.tap(STRANGER, onb("greeting", "go"), message_id=greeting.message_id)
    for named in ("en", "ru"):
        await harness.tap(STRANGER, OLD_SWITCH, message_id=greeting.message_id, readable=False)
        assert (await learner(harness.pool, STRANGER))["language_code"] == named
        assert harness.last(STRANGER).text == texts.of(named).ONB_LANGUAGE


async def test_the_topic_he_was_asked_to_type_is_still_taken_after_a_switch(harness):
    await harness.say(STRANGER, "/start", language_code="ru")
    for data in (onb("greeting", "go"), onb("language", "en"), onb("interests", "custom")):
        await harness.tap(STRANGER, data, message_id=harness.last(STRANGER).message_id)
    await harness.tap(STRANGER, onb("greeting", "en"), message_id=harness.chat(STRANGER)[0].message_id)
    assert harness.last(STRANGER).text == texts_en.ONB_INTERESTS
    await harness.say(STRANGER, "chess")
    assert (await learner(harness.pool, STRANGER))["custom_interest"] == "chess"


async def test_the_placement_test_and_its_resume_menu_come_in_english(harness):
    await harness.say(STRANGER, "/start", language_code="en")
    for data in (onb("greeting", "go"), onb("language", "en"), onb("interests", "general"), onb("interests", "done")):
        await harness.tap(STRANGER, data, message_id=harness.last(STRANGER).message_id, language_code="en")
    await harness.tap(STRANGER, onb("level", "unsure"), message_id=harness.last(STRANGER).message_id)
    first = harness.last(STRANGER)
    assert first.text.startswith(texts_en.PLACEMENT_QUESTION.format(n=1, total=10))
    assert_english(first)
    await harness.tap(STRANGER, first.buttons[0], message_id=first.message_id)  # the right option: none is missed
    await harness.say(STRANGER, "/start")  # the resume menu
    resume = harness.last(STRANGER)
    assert resume.text == texts_en.PLACEMENT_RESUME.format(answered=1, total=10)
    assert_english(resume)
    await harness.tap(STRANGER, resume.buttons[1], message_id=resume.message_id)  # start from the estimate
    for message in harness.chat(STRANGER)[-3:]:  # the result, the rule card and the first question
        if not message.text.startswith(RULE_CARD):
            assert_english(message)


# Between friends: each one reads his own language


@pytest.mark.parametrize("inviter_code, texts", [("ru", texts_ru), ("en", texts_en)])
async def test_the_inviter_s_notice_is_in_his_language_not_the_newcomer_s(harness, inviter_code, texts):
    inviter = await make_learner(harness.pool, harness.content, language_code=inviter_code)
    code = await code_of(harness, UID)
    newcomer_code = "ru" if inviter_code == "en" else "en"
    await harness.say(STRANGER, f"/start ref_{code}", first_name="Bob", language_code=newcomer_code)
    newcomer = texts_en if newcomer_code == "en" else texts_ru
    assert harness.last(STRANGER).text == newcomer.ONB_GREETING
    assert await notices(harness.pool, inviter.id) == [texts.FRIENDS_JOINED.format(name="Bob")]
    await harness.drain()
    assert harness.last(UID).text == texts.FRIENDS_JOINED.format(name="Bob")


@pytest.mark.parametrize("owner_code, texts", [("ru", texts_ru), ("en", texts_en)])
async def test_a_learner_who_opens_a_link_is_told_in_his_language_and_the_owner_in_his(harness, owner_code, texts):
    owner = await make_learner(harness.pool, harness.content, language_code=owner_code)
    code = await code_of(harness, UID)  # his name is his Telegram first name, "Learner"
    opener_code = "ru" if owner_code == "en" else "en"
    opener = texts_en if opener_code == "en" else texts_ru
    await make_learner(harness.pool, harness.content, tg_user_id=STRANGER, language_code=opener_code)
    await harness.say(STRANGER, f"/start ref_{code}", first_name="Bob")
    assert opener.FRIENDS_ADDED.format(name="Learner") in [s.text for s in harness.chat(STRANGER)]
    assert await notices(harness.pool, owner.id) == [texts.FRIENDS_CONNECTED.format(name="Bob")]


async def test_a_nudge_comes_in_each_friend_s_own_language(pool, content, contents):
    me = await finisher(pool, content)  # Боб, whose interface is Russian
    english = await friend_of(pool, content, me, 2001, language_code="en")
    russian = await friend_of(pool, content, me, 2003)
    await ends(pool, contents, UID, 10, now=NOON)
    assert await notices(pool, english.id) == [texts_en.FRIENDS_NUDGE.format(name="Боб")]
    assert await notices(pool, russian.id) == [texts_ru.FRIENDS_NUDGE.format(name="Боб")]


async def test_a_name_that_advertises_reaches_an_english_friend_as_friend(pool, content, contents):
    me = await finisher(pool, content, name="spam.com")
    english = await friend_of(pool, content, me, 2001, language_code="en")
    await ends(pool, contents, UID, 10, now=NOON)
    assert await notices(pool, english.id) == [texts_en.FRIENDS_NUDGE.format(name=texts_en.FRIENDS_NO_NAME)]


async def test_the_invite_reward_tells_each_of_the_two_in_his_own_language(pool, content, contents):
    inviter = await make_learner(
        pool, content, tg_user_id=INVITER, nb=notebook(content, day=5), name="Ann", language_code="en"
    )
    invited = await make_learner(
        pool, content, nb=notebook(content, day=3), name="Боб", invited_by=inviter.id, language_code="ru"
    )
    await befriend(pool, inviter.id, invited.id)
    await completed(pool, invited.id, (T0 - timedelta(days=3), 1), (T0 - timedelta(days=2), 2))
    assert under_card(await ends(pool, contents, UID, 3)) == [texts_ru.FRIENDS_REWARD_BOTH.format(name="Ann")]
    assert await notices(pool, inviter.id) == [texts_en.FRIENDS_REWARD_NOTICE.format(name="Боб")]


async def test_the_friends_board_names_a_friend_without_a_name_in_his_language(harness):
    await make_learner(harness.pool, harness.content, language_code="en")
    nb = replace(new_notebook(Level.B1, harness.content.tmap), streak=Streak(current=2, longest=2))
    friend = await make_learner(harness.pool, harness.content, tg_user_id=STRANGER, nb=nb, name=None)
    me = await learner(harness.pool, UID)
    await befriend(harness.pool, me["id"], friend.id)
    await harness.say(UID, "/friends")
    board = harness.last(UID)
    assert_english(board)
    assert f"{texts_en.FRIENDS_NO_NAME}: " in board.text and board.text.startswith(texts_en.FRIENDS_BOARD_TITLE)


# The language in the menu

LANG, TO_RU, TO_EN = Menu(k="lang").pack(), Menu(k="lang-ru").pack(), Menu(k="lang-en").pack()
NAMED_IN_ITS_OWN = ["Русский", "English"]  # the language screen's two buttons, in either language


def toast(calls: list[Any]) -> str | None:
    [answered] = [c for c in calls if isinstance(c, AnswerCallbackQuery)]
    return answered.text


def last_row(calls: list[Any]) -> list[tuple[str, str | None]]:
    """The (text, callback data) of the last row of buttons of the message sent among ``calls``."""
    [sent] = [c for c in calls if isinstance(c, SendMessage)]
    return [(b.text, b.callback_data) for b in sent.reply_markup.inline_keyboard[-1]]


@pytest.mark.parametrize("code, label", [("ru", "🌐 Язык: русский"), ("en", "🌐 Language: English")])
@pytest.mark.parametrize("step", ["done", "greeting"])
async def test_the_language_button_is_alone_in_the_last_row_of_both_menus(harness, code, label, step):
    await make_learner(harness.pool, harness.content, language_code=code, onboarding_step=step)
    assert last_row(await harness.say(UID, "/menu")) == [(label, LANG)]


@pytest.mark.parametrize(
    "stored, chosen, now",
    [("ru", TO_EN, texts_en), ("en", TO_RU, texts_ru), ("en-US", TO_RU, texts_ru), ("uk", TO_EN, texts_en)],
)
async def test_the_language_is_switched_from_the_menu_in_the_menu_s_own_message(harness, stored, chosen, now):
    await make_learner(harness.pool, harness.content, language_code=stored)
    before = texts_en if stored.startswith("en") else texts_ru
    await harness.say(UID, "/menu")
    menu = harness.last(UID)
    await harness.tap(UID, LANG, message_id=menu.message_id)
    screen = harness.last(UID)
    assert screen.message_id == menu.message_id  # the tapped message turned into the choice
    assert (screen.text, screen.labels, screen.buttons) == (before.UI_LANG, NAMED_IN_ITS_OWN, [TO_RU, TO_EN])
    calls = await harness.tap(UID, chosen, message_id=menu.message_id)
    back = harness.last(UID)
    assert back.message_id == menu.message_id and back.text == now.MENU  # the menu again, in the language chosen
    assert back.buttons == [Menu(k=key).pack() for key in [*FULL, "lang"]]
    assert back.labels[-1] == now.MENU_BUTTON_UI_LANG
    assert toast(calls) == now.TOAST_UI_LANG_SET
    assert (await learner(harness.pool, UID))["language_code"] == ("en" if now is texts_en else "ru")
    await harness.say(UID, "/help", language_code=stored)  # what comes next is in it, whatever his Telegram says
    assert harness.last(UID).text == now.HELP.format(language=texts.language_of("en", now))


async def test_the_language_is_switched_from_the_onboarding_menu_and_the_setup_goes_on_in_it(harness):
    await harness.say(STRANGER, "/start", language_code="ru")
    await harness.say(STRANGER, "/menu")
    menu = harness.last(STRANGER)
    assert menu.text == texts_ru.MENU_ONBOARDING
    await harness.tap(STRANGER, LANG, message_id=menu.message_id)
    assert (harness.last(STRANGER).text, harness.last(STRANGER).labels) == (texts_ru.UI_LANG, NAMED_IN_ITS_OWN)
    calls = await harness.tap(STRANGER, TO_EN, message_id=menu.message_id)
    back = harness.last(STRANGER)
    assert (back.message_id, back.text) == (menu.message_id, texts_en.MENU_ONBOARDING)
    assert back.labels == [
        texts_en.MENU_BUTTON_CONTINUE,
        texts_en.MENU_BUTTON_FRIENDS,
        texts_en.MENU_BUTTON_HELP,
        texts_en.MENU_BUTTON_UI_LANG,
    ]
    assert toast(calls) == texts_en.TOAST_UI_LANG_SET
    assert (await learner(harness.pool, STRANGER))["language_code"] == "en"
    await harness.tap(STRANGER, Menu(k="cont").pack(), message_id=menu.message_id)
    step = harness.last(STRANGER)
    assert (step.text, step.labels) == (
        texts_en.ONB_GREETING,
        [texts_en.ONB_GO, "🌐 Интерфейс на русском"],
    )  # his step, in English
    await harness.tap(STRANGER, LANG, message_id=menu.message_id)
    await harness.tap(STRANGER, TO_RU, message_id=menu.message_id)
    await harness.say(STRANGER, "/start", language_code="en")
    assert harness.last(STRANGER).text == texts_ru.ONB_GREETING  # and back, whatever his Telegram says


async def test_choosing_the_language_he_has_keeps_it_and_brings_the_menu_back(harness):
    await make_learner(harness.pool, harness.content, language_code="ru")
    await harness.say(UID, "/menu")
    menu = harness.last(UID)
    calls = await harness.tap(UID, TO_RU, message_id=menu.message_id)  # an older language screen, tapped again
    assert toast(calls) == texts_ru.TOAST_UI_LANG_SET
    assert (harness.last(UID).message_id, harness.last(UID).text) == (menu.message_id, texts_ru.MENU)
    assert (await learner(harness.pool, UID))["language_code"] == "ru"


@pytest.mark.parametrize("data", [Menu(k="lang-de").pack(), Menu(k="lang-").pack(), Menu(k="lang-EN").pack()])
async def test_a_language_the_menu_does_not_offer_is_an_old_button(harness, data):
    await make_learner(harness.pool, harness.content, language_code="en-GB")
    calls = await harness.tap(UID, data, message_id=3)
    assert said(calls) == [(AnswerCallbackQuery, texts_en.TOAST_OLD_BUTTON)]
    assert (await learner(harness.pool, UID))["language_code"] == "en-GB"


@pytest.mark.parametrize("data", [LANG, TO_RU, TO_EN])
def test_the_language_buttons_fit_telegram(data):
    assert len(data.encode()) <= 64


# The code: every text it names exists, and only what stays Russian is taken from the Russian texts directly

SRC = Path(__file__).resolve().parents[2] / "src" / "coach"
TEXTS_NAMES = {"t", "theirs", "texts_ru", "texts_en"}  # the names a texts module goes by in the code
NAME = re.compile(r"[A-Z][A-Z0-9_]*")
STRAIGHT_FROM_RUSSIAN = {  # the files that may name texts_ru itself, and why
    "render/exercise.py",  # the rule card: Russian content in either language
    "bot/app.py",  # the command list for every chat but those in English
}


def texts_named(tree: ast.AST) -> list[str]:
    """The UPPER_SNAKE names read from a texts module: ``t.X``, ``_texts(...).X`` or ``texts.of(...).X``."""
    named = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute) or not NAME.fullmatch(node.attr):
            continue
        value = node.value
        by_name = isinstance(value, ast.Name) and value.id in TEXTS_NAMES
        by_call = isinstance(value, ast.Call) and (
            (isinstance(value.func, ast.Name) and value.func.id == "_texts")
            or (isinstance(value.func, ast.Attribute) and value.func.attr == "of")
        )
        if by_name or by_call:
            named.append(node.attr)
    return named


def test_every_text_the_code_names_is_a_text_of_both_modules():
    named = {
        (path.relative_to(SRC).as_posix(), name)
        for path in SRC.rglob("*.py")
        for name in texts_named(ast.parse(path.read_text()))
    }
    assert len(named) > 250  # the check reads the code
    assert [(path, name) for path, name in sorted(named) if not hasattr(texts_ru, name)] == []
    assert [(path, name) for path, name in sorted(named) if not hasattr(texts_en, name)] == []


def test_only_what_stays_russian_is_taken_from_the_russian_texts_directly():
    users = {
        path.relative_to(SRC).as_posix()
        for path in SRC.rglob("*.py")
        if "texts_ru" in path.read_text() and not path.name.startswith("texts")
    }
    assert users == STRAIGHT_FROM_RUSSIAN


@pytest.mark.parametrize("texts", [texts_ru, texts_en])
def test_every_zone_offered_has_its_city_in_both_languages(texts):
    assert list(onboarding._cities(texts)) == list(onboarding.ZONES)
    assert set(onboarding._interest_labels(texts)) == {*INTERESTS, GAMES_TOPIC}
