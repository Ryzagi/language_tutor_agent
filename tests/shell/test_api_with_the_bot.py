"""The phone app beside the bot: a learner who uses both on one day, the same days played in one and in the other,
the learners without Telegram whom the bot never writes to, and the bot's code that lets a learner into the app."""

import re
import uuid
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import timedelta
from typing import Any

import pytest

from coach.bot.app import build_dispatcher, set_commands
from coach.content.model import Content
from coach.engine.levels import Level
from coach.engine.session import new_notebook
from coach.flow import daily
from coach.flow.out import Screen, Send, Toast
from coach.render import texts_en, texts_ru
from coach.render.callbacks import (
    Ans,
    Down,
    Easy,
    Hard,
    Later,
    Misc,
    More,
    Next,
    Onb,
    PassChoice,
    Plc,
    Prof,
    Rule,
    TestOut,
    Tile,
    Up,
    Wd,
)
from coach.store import announce, friends, learners, numbers, outbox
from coach.store.content import ContentCache
from coach.store.db import Pool, open_pool
from tests.shell.conftest import T0, TEMPLATE, Harness, admin, make_learner
from tests.shell.phone import App, Phone, bare
from tests.shell.test_build import ALSO, RIGHT, WRONG_ARE, order, practised
from tests.shell.test_listen import recorded

UID = 1001
DAY = timedelta(days=1)
MINUTE = timedelta(minutes=1)
WITHOUT_TELEGRAM: dict[str, Any] = {"tg_user_id": None, "chat_id": None}


async def fetch(harness: Any, query: str, *params: Any) -> list[Any]:
    async with harness.pool.connection() as conn:
        return await (await conn.execute(query, params)).fetchall()


async def both(harness: Any, **columns: Any) -> Phone:
    """A learner of the bot who has the app too."""
    learner = await make_learner(harness.pool, harness.content, **columns)
    return await App(harness).phone_of(learner.id)


def with_app(harness: Harness, limit: int | None) -> None:
    """The harness's bot as it is with ``COACH_APP_LIMIT``."""
    harness.deps.settings = replace(harness.deps.settings, app_limit=limit)
    harness.dp = build_dispatcher(harness.deps)


def serial_on(harness: Harness) -> int | None:
    """The question under his bot's last message, by its serial; None when it is no question."""
    asked = [data for data in harness.last(UID).buttons if data.startswith("a:")]
    return Ans.unpack(asked[0]).s if asked else None


# ---- one day in both


async def test_the_question_the_bot_sent_is_answered_in_the_app(harness):
    phone = await both(harness)
    harness.clock.set(T0 + timedelta(hours=15))  # past his time
    await harness.tick()
    await harness.drain()
    asked = harness.last(UID)
    question = await phone.next()
    assert question["serial"] == serial_on(harness) == 1 and question["note"] is None
    answered = await phone.answer(question)
    assert not answered["again"] and answered["today"]["done"] == 1
    await harness.tap(UID, Ans(s=1, o=1).pack(), message_id=asked.message_id)  # he taps the old message too
    shown = next(each for each in harness.chat(UID) if each.message_id == asked.message_id)
    assert texts_ru.EXPLAIN_RIGHT in shown.text  # as he answered it in the app
    [answer] = await fetch(harness, "select name, args from coach.engine_call where name = 'record_answer'")
    assert answer["args"]["outcome"] == "right"
    await harness.say(UID, "/today")
    assert serial_on(harness) == 2 == (await phone.next())["serial"]


async def test_the_question_asked_in_the_app_is_answered_in_the_bot(harness):
    phone = await both(harness)
    question = await phone.next()
    harness.clock.advance(MINUTE)
    assert (await harness.tick()).questions == 0 and await harness.drain() == 0  # it is asked already
    await harness.say(UID, "/today")
    assert serial_on(harness) == question["serial"]
    await harness.tap(UID, Ans(s=1, o=2).pack(), message_id=harness.last(UID).message_id)
    answered = await phone.answer(question)
    assert answered["again"] and answered["outcome"] == "wrong" and answered["today"]["done"] == 1
    assert answered["mine"]["text"] == question["options"][2]["text"]
    assert (await phone.next())["purpose"] == "extra"


async def test_a_day_ended_in_the_app_is_ended_in_the_bot(harness):
    phone = await both(harness)
    await phone.finish_day()
    harness.clock.set(T0 + timedelta(hours=14, minutes=39))  # a minute before his next day: a reminder's hour
    assert (await harness.tick()).reminders == 0 and await harness.drain() == 0
    await harness.say(UID, "/today")
    shown = harness.last(UID)
    assert shown.text.startswith(texts_ru.DAY_DONE.partition("{")[0]) and shown.buttons == [More().pack()]
    harness.clock.advance(5 * MINUTE)
    assert (await harness.tick()).questions == 1
    await harness.drain()
    assert (await phone.get("/home"))["today"]["day"] == 2 and (await phone.next())["serial"] == serial_on(harness)


async def test_a_question_left_in_the_chat_leads_on_when_the_day_ended_in_the_app(harness):
    """The day's card was shown in the app alone, so the explanation in the chat has the button to one more itself."""
    phone = await both(harness)
    harness.clock.set(T0 + timedelta(hours=15))
    await harness.tick()
    await harness.drain()
    asked = harness.last(UID)
    await phone.finish_day()
    harness.clock.advance(timedelta(hours=1))
    await harness.tap(UID, Ans(s=1, o=1).pack(), message_id=asked.message_id)
    shown = harness.last(UID)
    assert shown.message_id == asked.message_id and shown.buttons[0] == More().pack()
    await harness.tap(UID, shown.buttons[0], message_id=shown.message_id)
    assert serial_on(harness) == (await phone.next())["serial"]


async def test_a_tap_that_comes_twice_in_the_chat_changes_nothing_under_the_day_s_card(harness):
    """The card with that button stands under the explanation, so it has none of its own, the second time too."""
    await make_learner(harness.pool, harness.content)
    he = InTheBot(harness)
    while (serial := await he.asked()) is not None:
        await he.answer(serial, 0)
        last = serial
    [explained, card] = harness.chat(UID)[-3:-1]
    assert More().pack() in card.buttons and not {More().pack(), Next().pack()} & set(explained.buttons)
    harness.clock.advance(timedelta(seconds=5))
    await harness.tap(UID, Ans(s=last, o=0).pack(), message_id=explained.message_id)
    assert harness.chat(UID)[-3:-1] == [explained, card]


async def test_a_sentence_built_in_the_app_is_explained_at_a_tap_on_its_words_in_the_chat(harness):
    """The chat still shows it to be built, on one day to read and on another by ear. Whatever he taps under it brings
    the explanation of the answer he gave, and is no answer itself."""
    await recorded(harness.pool, harness.content)
    phone = await both(harness, nb=practised(harness.content))
    by_ear = set()
    for said, tile in ((WRONG_ARE, 0), (RIGHT, 6), (RIGHT, -1), (WRONG_ARE, -2), (RIGHT, -2), (RIGHT, 0)):
        harness.clock.advance(DAY)
        await harness.tick()
        await harness.drain()
        asked, question = harness.last(UID), await phone.next()
        assert question["kind"] == "build"
        by_ear.add(question["sound"] is not None)
        built = f"/questions/{question['serial']}/answer"
        assert not (await phone.post(built, {"built": order(said)}))["again"]
        harness.clock.advance(MINUTE)
        calls = await harness.tap(UID, Tile(s=question["serial"], i=tile).pack(), message_id=asked.message_id)
        assert calls[0].text == texts_ru.TOAST_ALREADY_ANSWERED
        shown = next(each for each in harness.chat(UID) if each.message_id == asked.message_id)
        assert (texts_ru.EXPLAIN_RIGHT in shown.text) == (said == RIGHT) and Tile(s=1, i=0).pack() not in shown.buttons
        assert Next().pack() in shown.buttons
    assert by_ear == {False, True}
    answers = await fetch(harness, "select 1 from coach.engine_call where name = 'record_answer'")
    assert len(answers) == 6 and len(await fetch(harness, "select 1 from coach.event where kind = 'answer'")) == 6


async def test_a_word_is_never_an_answer_nor_brings_one_of_another_message(harness):
    await recorded(harness.pool, harness.content)
    phone = await both(harness, nb=practised(harness.content))
    await harness.say(UID, "/today")
    old = harness.last(UID).message_id
    harness.clock.advance(MINUTE)
    await harness.say(UID, "/today")  # sent again, so the first message is an old one
    message_id = harness.last(UID).message_id
    assert message_id != old

    async def told(serial: int, message_id: int) -> Any:
        async with learners.learner_tx(harness.pool, harness.contents, UID, harness.clock()) as tx:
            return await daily.answered_elsewhere(tx, harness.clock(), serial, message_id)

    assert await told(1, message_id) == [Toast(texts_ru.TOAST_OLD_BUTTON)]
    assert await fetch(harness, "select 1 from coach.sent where answered_at is not null") == []
    await phone.post("/questions/1/answer", {"built": order(RIGHT)})
    harness.clock.advance(MINUTE)
    for serial, message in ((1, old), (2, message_id)):
        assert await told(serial, message) == [Toast(texts_ru.TOAST_OLD_BUTTON)]
        calls = await harness.tap(UID, Tile(s=serial, i=0).pack(), message_id=message)
        assert [call.text for call in calls] == [texts_ru.TOAST_OLD_BUTTON]
    assert Tile(s=1, i=0).pack() in harness.last(UID).buttons


async def test_the_day_he_opens_in_the_app_still_gets_the_bot_s_question(harness):
    """He looked at the first screen before the bot's minute came: nothing is asked yet, so the bot still asks."""
    phone = await both(harness)
    await phone.finish_day()
    harness.clock.advance(DAY)
    assert (await phone.get("/home"))["today"]["day"] == 2
    assert (await harness.tick()).questions == 1
    await harness.drain()
    assert texts_ru.DAY_LINE_SECOND_DAY.partition("{")[0] in harness.last(UID).text
    home = await phone.get("/home")
    assert home["today"]["line"] is None and (await phone.next())["serial"] == serial_on(harness)


async def test_one_back_from_a_long_silence_by_the_app_is_not_made_quiet_again(harness):
    """He opens the app and only looks at its first screen: the worker, which opened none of the days he was away for,
    asks him the day's question and reminds him of it, as anyone who looked before it did."""
    phone = await both(harness)
    await phone.finish_day()
    ticks = []
    for days in range(10):
        harness.clock.set(T0 + timedelta(days=days, hours=15))  # past his time
        ticks.append(await harness.tick())
        await harness.drain()
    assert sum(done.quieted for done in ticks) == 1 and ticks[-1].questions == 0
    harness.clock.set(T0 + 12 * DAY)
    assert (await phone.get("/home?open=1"))["today"]["day"] == 13
    harness.clock.advance(timedelta(seconds=20))
    done = await harness.tick()
    assert (done.quieted, done.questions, done.notices) == (0, 1, 0)
    await harness.drain()
    question = await phone.next()
    assert question["serial"] == serial_on(harness)
    await phone.answer(question)
    harness.clock.set(T0 + timedelta(days=12, hours=10, minutes=40))  # four hours before his next day
    assert (await harness.tick()).reminders == 1
    [row] = await fetch(harness, "select quiet, notified_day from coach.learner")
    assert (row["quiet"], row["notified_day"]) == (False, 13)
    assert len(await fetch(harness, "select 1 from coach.event where kind = 'returned'")) == 1


async def test_a_question_still_on_its_way_to_the_chat_can_be_answered(harness):
    phone = await both(harness)
    harness.clock.set(T0 + timedelta(hours=15))
    await harness.tick()  # it waits in the outbox
    question = await phone.next()
    await phone.answer(question)
    assert await harness.drain() == 0 and harness.chat(UID) == []  # answered before it was sent, so it is not


async def test_an_offer_shown_in_the_app_is_not_shown_again_in_the_bot(harness):
    phone = await both(harness)
    [card] = (await phone.post("/act", {"act": Hard().pack()}))["cards"]
    await phone.finish_day()
    await harness.say(UID, "/today")
    assert Down(v=1).pack() not in [data for shown in harness.chat(UID) for data in shown.buttons]
    harness.clock.advance(DAY)
    await harness.say(UID, "/today")
    assert (await phone.get("/home"))["cards"] == [card]


# ---- the same days in one and in the other


@pytest.fixture
async def another(pg_template: Any, content: Content) -> AsyncIterator[Harness]:
    """A harness like the first one, on a database of its own."""
    name = f"t_{uuid.uuid4().hex[:12]}"
    admin(pg_template, f"create database {name} template {TEMPLATE} owner coach_owner")
    opened: Pool = await open_pool(pg_template.dsn(name))
    try:
        yield Harness(opened, ContentCache(), content)
    finally:
        await opened.close()
        admin(pg_template, f"drop database {name} with (force)")


class InTheBot:
    """He does everything with the bot's commands and buttons."""

    def __init__(self, harness: Harness) -> None:
        self.harness = harness
        self.question = 0  # the message of the question he was asked last

    async def tap(self, data: str, message_id: int = 1) -> None:
        await self.harness.tap(UID, data, message_id=message_id)

    async def asked(self) -> int | None:
        await self.harness.say(UID, "/today")
        self.question = self.harness.last(UID).message_id
        return serial_on(self.harness)

    async def answer(self, serial: int, option: int | None) -> None:
        await self.tap(Ans(s=serial, o=9 if option is None else option).pack(), self.question)

    async def more(self) -> int | None:
        before = self.harness.last(UID).message_id
        await self.tap(More().pack())
        self.question = self.harness.last(UID).message_id
        return serial_on(self.harness) if self.question != before else None

    async def later(self) -> None:
        await self.tap(Later().pack())

    async def act(self, data: str) -> None:
        await self.tap(data)

    async def rule(self, serial: int) -> None:
        await self.tap(Rule(s=serial).pack())

    async def questions(self, n: int) -> None:
        await self.tap(Prof(k="q", v=str(n)).pack())

    async def time(self, at: str) -> None:
        await self.tap(Prof(k="time", v=at.replace(":", "")).pack())

    async def zone(self, zone: str) -> None:
        await self.tap(Prof(k="tz", v=zone).pack())

    async def pause(self, paused: bool) -> None:
        await self.tap(Prof(k="pause", v=str(int(paused))).pack())

    async def word(self, word: Any, known: bool) -> None:
        await self.tap(Wd(k="know" if known else "no", w=word["id"], d=word["due_day"], i=1, n=1).pack())


class InTheApp:
    """He does the same in the app."""

    def __init__(self, phone: Phone) -> None:
        self.phone = phone

    async def asked(self) -> int | None:
        question = (await self.phone.post("/next"))["question"]
        return None if question is None else question["serial"]

    async def answer(self, serial: int, option: int | None) -> None:
        await self.phone.answer({"serial": serial}, option)

    async def more(self) -> int | None:
        question = (await self.phone.post("/more"))["question"]
        return None if question is None else question["serial"]

    async def later(self) -> None:
        await self.phone.post("/later")

    async def act(self, data: str) -> None:
        await self.phone.post("/act", {"act": data})

    async def rule(self, serial: int) -> None:
        await self.phone.get(f"/questions/{serial}/rule")

    async def questions(self, n: int) -> None:
        await self.phone.patch({"questions": n})

    async def time(self, at: str) -> None:
        await self.phone.patch({"time": at})

    async def zone(self, zone: str) -> None:
        await self.phone.patch({"zone": zone})

    async def pause(self, paused: bool) -> None:
        await self.phone.patch({"paused": paused})

    async def word(self, word: Any, known: bool) -> None:
        await self.phone.post(f"/words/{word['id']}", {"due_day": word["due_day"], "known": known})


async def play(harness: Harness, he: InTheBot | InTheApp) -> None:
    """Three weeks of a learner who does a bit of everything, the same whoever ``he`` is."""
    chosen = (0, 0, 1, 0, 0, None, 0, 0, 0, 2, 0)  # what he answers, by the question's serial: most of it is right

    async def answered(serial: int | None, option: Any = ...) -> None:
        assert serial is not None
        harness.clock.advance(MINUTE)
        await he.answer(serial, chosen[serial % len(chosen)] if option is ... else option)
        harness.clock.advance(MINUTE)

    async def the_set() -> None:
        while (serial := await he.asked()) is not None:
            await answered(serial)

    async def due() -> list[Any]:
        query = "select w.* from coach.word w join coach.learner l on l.id = w.learner_id where w.due_day <= l.day"
        return await fetch(harness, f"{query} and not w.learned order by w.due_day, w.id limit 3")

    themes = [theme.id for theme in harness.content.tmap.at(Level.B1)]
    for day in range(1, 22):
        harness.clock.set(T0 + day * DAY)
        if day in (4, 11, 12):
            continue  # he is away
        if day == 2:  # a miss at once, its extras put off, and the rule looked at
            serial = await he.asked()
            await he.rule(serial)
            await answered(serial, 1)
            await he.later()
        if day == 5:
            await he.questions(5)
        if day == 6:  # a short test of a theme he knows, passed, and the theme dropped
            await he.act(TestOut(th=themes[2], v=1).pack())
            for _ in range(5):
                await answered(await he.asked(), 0)
            await he.act(PassChoice(th=themes[2], v=0).pack())
        if day == 7:  # one that he misses
            await he.act(TestOut(th=themes[4], v=1).pack())
            await answered(await he.asked(), 1)
        if day == 8:
            await he.time("08:30")
        if day == 9:  # today's question is left open until tomorrow
            assert await he.asked() is not None
            continue
        if day == 13:
            await he.zone("Europe/Istanbul")
        if day == 14:
            await he.pause(True)
            continue
        if day == 15:
            await he.pause(False)
        if day == 16:  # too easy: the check of the level above, missed at its first questions
            await he.act(Easy().pack())
            await he.act(Up(v=1).pack())
        if day == 18:  # too hard: he stays, and moves down when he is offered it again
            await he.act(Hard().pack())
            await he.act(Down(v=0).pack())
            await he.act(Hard().pack())
            await he.act(Down(v=1).pack())
        await the_set()
        if day % 3 == 0:
            for _ in range(2):
                if (serial := await he.more()) is not None:
                    await answered(serial)
        for n, word in enumerate(await due()):
            await he.word(word, n != 1)


ITS_OWN = ("tap", "words_review", "app_open")  # events of the chat alone, and of the app alone
SCREENS = ("declared", "time", "zone")  # steps of the bot's start that the app asks on the screen of another


def compared(row: Any) -> bool:
    """Whether a row of any table is one that both leave."""
    return row.get("kind") not in ITS_OWN and (row.get("data") or {}).get("step") not in SCREENS


async def assert_the_same(in_the_bot: Harness, in_the_app: Harness) -> dict[str, list[Any]]:
    """The one learner of each left the same behind, but for a question's message in the chat and the id drawn for his
    analytics. Gives what he left in the bot."""
    left: dict[str, list[Any]] = {}
    for table, but, by in (
        ("engine_call", "", "seq"),
        ("sent", "message_id", "serial"),
        ("notebook", "", "learner_id"),
        ("learner", "analytics_id", "id"),
        ("word", "", "id"),
        ("placement_run", "", "id"),
        ("event", "id", "id"),
        ("outbox", "", "id"),
    ):
        query = f"select to_jsonb(t) - '{but}' as row from coach.{table} t order by {by}"
        bot, app = [
            [row["row"] for row in await fetch(harness, query) if compared(row["row"])]
            for harness in (in_the_bot, in_the_app)
        ]
        for one, other in zip(bot, app):
            differs = {key: (one[key], other[key]) for key in one if one[key] != other[key]}
            assert not differs, f"{table}: {one} differs in the app: {differs}"
        assert len(bot) == len(app), table
        left[table] = bot
    return left


async def test_the_same_days_leave_the_same_behind(harness, another):
    """Three weeks once with the bot's buttons and once in the app, at the same moments: the same questions, answers,
    calls of the engine, words and days."""
    nb = new_notebook(Level.B1, harness.content.tmap)
    for each in (harness, another):
        async with each.pool.connection() as conn:  # a word of its own in every exercise
            gloss = "jsonb_build_object('gloss', 'word ' || id || ' — слово')"
            await conn.execute(f"update coach.exercise set body = body || {gloss}")
        await make_learner(each.pool, each.content, nb=nb)
    await play(harness, InTheBot(harness))
    await play(another, InTheApp(await App(another).phone_of(1)))
    left = await assert_the_same(harness, another)
    assert len(left["sent"]) > 100 and len(left["word"]) > 100 and left["learner"][0]["day"] == 22
    assert {row["name"] for row in left["engine_call"]} == {
        "after_pass",
        "answer_level_up_offer",
        "answer_move_down",
        "begin_day",
        "extras_later",
        "extras_now",
        "next_request",
        "one_more",
        "record_answer",
        "set_paused",
        "set_questions",
        "skip_open",
        "start_setting_today",
        "start_test_out",
        "too_easy",
        "too_hard",
    }


@pytest.mark.parametrize("way", ["zero", "B1", "test", "test left"])
async def test_the_same_start_leaves_the_same_behind(harness, another, way):
    """From the bot's greeting to the settings after the first questions, with the bot's buttons and in the app."""
    for each in (harness, another):
        await each.say(UID, "/start")
        each.clock.advance(MINUTE)

    async def tap(*said: Any) -> None:
        for data in said:
            await harness.tap(UID, data.pack(), message_id=harness.last(UID).message_id)

    phone = await App(another).phone_of(1)
    await tap(Onb(k="greeting", v="go"), Onb(k="language", v="en"))
    await phone.put("/start/language", {"language": "en"})
    await tap(*(Onb(k="interests", v=v) for v in ("lol", "tech", "done")))
    await phone.put("/start/interests", {"interests": ["tech", "lol"]})
    if way == "zero":
        await tap(Onb(k="level", v="beginner"))
        await phone.post("/start/level", {"level": "zero"})
    elif way == "B1":
        await tap(Onb(k="level", v="know"), Onb(k="declared", v="B1"), Onb(k="check", v="0"))
        await phone.post("/start/level", {"level": "B1"})
    else:
        await tap(Onb(k="level", v="unsure"))
        test = (await phone.post("/test"))["test"]
        for n in range(1, (4 if way == "test left" else test["of"]) + 1):
            option = (0, 0, 1, None, 0)[n % 5]
            await tap(Plc(r=test["run"], q=n, o=9 if option is None else option))
            await phone.post("/test/answer", {"run": test["run"], "n": n, "option": option})
        if way == "test left":
            await harness.say(UID, "/start")
            await tap(Plc(r=test["run"], q=0, o=1))
            await phone.post("/test/leave", {"run": test["run"]})
    in_the_bot, in_the_app = InTheBot(harness), InTheApp(phone)
    for _ in range(3):
        for each in (harness, another):
            each.clock.advance(MINUTE)
        serial = await in_the_bot.asked()
        assert serial == await in_the_app.asked()
        await in_the_bot.answer(serial, 0)
        await in_the_app.answer(serial, 0)
    for each in (harness, another):
        each.clock.advance(MINUTE)
    await tap(Onb(k="questions", v="5"), Onb(k="time", v="1900"), Onb(k="zone", v="Europe/Istanbul"))
    await phone.patch({"first": True, "questions": 5, "zone": "Europe/Istanbul", "time": "19:00"})
    await assert_the_same(harness, another)


async def test_the_same_sentences_built_leave_the_same_behind(harness, another):
    """One a day, tapped word by word in the chat and handed in whole in the app; the later ones by ear, and one of
    those read, since he cannot listen."""
    for each in (harness, another):
        await recorded(each.pool, each.content)
        await make_learner(each.pool, each.content, nb=practised(each.content))
    phone = await App(another).phone_of(1)
    by_ear = 0
    for said in (WRONG_ARE, RIGHT, None, ALSO, "Old my laptop is", RIGHT):
        for each in (harness, another):
            each.clock.advance(DAY)
        await harness.say(UID, "/today")
        message_id = harness.last(UID).message_id
        question = await phone.next()
        serial = question["serial"]
        assert question["kind"] == "build"
        by_ear += question["sound"] is not None
        if said == ALSO:
            await harness.tap(UID, Tile(s=serial, i=-2).pack(), message_id=message_id)
            await phone.post(f"/questions/{serial}/cannot-listen")
        for i in order(said or ""):
            await harness.tap(UID, Tile(s=serial, i=i).pack(), message_id=message_id)
        await harness.tap(UID, Ans(s=serial, o=9 if said is None else 8).pack(), message_id=message_id)
        await phone.post(f"/questions/{serial}/answer", {"built": order(said)} if said else {"dont_know": True})
    assert by_ear > 2
    left = await assert_the_same(harness, another)
    assert {row["heard"] for row in left["sent"]} == {None, True, False}  # to read, to hear, and not listened to


# ---- learners without Telegram


async def test_the_worker_writes_nothing_to_a_learner_without_telegram(harness):
    await make_learner(harness.pool, harness.content, **WITHOUT_TELEGRAM)
    await make_learner(harness.pool, harness.content, **WITHOUT_TELEGRAM, onboarding_step="level", onboarding_at=T0)
    await make_learner(harness.pool, harness.content)
    phone = await App(harness).phone_of(1)
    questions = reminders = 0
    for hours in range(0, 24 * 8, 2):
        harness.clock.set(T0 + timedelta(hours=hours))
        if hours == 24:
            await phone.finish_day()
        done = await harness.tick()
        questions, reminders = questions + done.questions, reminders + done.reminders
        assert done.followups == 0
        await harness.drain()
    assert questions > 3 and reminders > 0
    queued = await fetch(harness, "select distinct learner_id from coach.outbox")
    assert [row["learner_id"] for row in queued] == [3]  # him who has a chat, and nobody else
    [first] = await fetch(harness, "select day, notified_day, quiet from coach.learner where id = 1")
    assert first["day"] == 2 and not first["quiet"]  # his days wait for him to open the app


async def test_the_outbox_drops_what_was_queued_for_a_learner_without_telegram(harness):
    await make_learner(harness.pool, harness.content, **WITHOUT_TELEGRAM)
    async with harness.pool.connection() as conn:
        hello = [Send(Screen("hello"))]
        await outbox.enqueue(conn, 1, "reminder", hello, learner_day=1, due_at=T0, expires_at=T0 + DAY)
    assert await harness.drain() == 0 and harness.calls == []
    [row] = await fetch(harness, "select sent_at, last_error from coach.outbox")
    assert (row["sent_at"], row["last_error"]) == (T0, "dropped")


async def test_an_announcement_goes_to_the_chats_alone(harness):
    await make_learner(harness.pool, harness.content, **WITHOUT_TELEGRAM)
    await make_learner(harness.pool, harness.content)
    assert await announce.audience(harness.pool) == 1
    assert await announce.queue(harness.pool, "news", T0, chat=5, message=6) == 1
    assert [row["learner_id"] for row in await fetch(harness, "select learner_id from coach.outbox")] == [2]


async def test_a_friend_s_day_or_link_writes_nothing_to_a_learner_without_telegram(harness):
    me = await make_learner(harness.pool, harness.content)
    waiting = await make_learner(harness.pool, harness.content, tg_user_id=UID + 1)
    guest = await make_learner(harness.pool, harness.content, **WITHOUT_TELEGRAM, invite_code="anya0001")
    async with harness.pool.connection() as conn:
        for friend in (waiting, guest):
            await friends.befriend(conn, me.id, friend.id, T0)
    harness.clock.set(T0 + timedelta(hours=2))
    await (await App(harness).phone_of(me.id)).finish_day()  # his day ended in the app calls his friends as in the bot
    queued = await fetch(harness, "select learner_id, kind, payload from coach.outbox")
    assert [(row["learner_id"], row["kind"]) for row in queued] == [(waiting.id, "notice")]
    assert queued[0]["payload"][0]["text"] == texts_ru.FRIENDS_NUDGE.format(name=texts_ru.FRIENDS_NO_NAME)
    nudged = await fetch(harness, "select id from coach.learner where friend_nudge_day > 0")
    assert [row["id"] for row in nudged] == [waiting.id]
    await harness.say(
        UID + 2, "/start ref_anya0001"
    )  # by a link that is his: the two are friends, and he is told nothing
    his = await fetch(harness, "select friend_id from coach.friend where learner_id = %s order by 1", guest.id)
    assert [row["friend_id"] for row in his] == [me.id, guest.id + 1]
    assert len(await fetch(harness, "select 1 from coach.outbox")) == 1


async def test_the_founder_s_numbers_count_them(harness):
    await make_learner(harness.pool, harness.content)
    phone = App(harness).phone()
    await phone.begin()
    await phone.finish_day()
    counted = await numbers.read(harness.pool, T0 + timedelta(hours=1))
    assert (counted.learners, counted.finished, counted.active.week, counted.blocked) == (2, 2, 1, 0)
    assert [(came.place, came.people.week) for came in counted.came] == [("app", 1)]
    assert counted.answers.week == 3
    for step in ("language", "interests", "level", "done"):
        assert counted.steps[step].week >= 1, step


async def test_the_closed_beta_does_not_count_them(harness):
    for _ in range(3):
        await make_learner(harness.pool, harness.content, **WITHOUT_TELEGRAM)
    async with harness.pool.connection() as conn:
        assert await learners.count(conn) == 0 and await learners.count_in_app(conn, T0) == (3, 3)
    harness.deps.settings = replace(harness.deps.settings, beta_limit=1)
    harness.dp = build_dispatcher(harness.deps)
    await harness.say(UID, "/start")
    assert harness.last(UID).text == texts_ru.ONB_GREETING
    await harness.say(UID + 1, "/start")
    assert len(await fetch(harness, "select 1 from coach.learner")) == 4  # the first of the two took its one place


async def test_a_number_alone_leaves_the_first_settings_open_as_in_the_profile(harness):
    """He has not told a time yet: his next day still comes in an hour, as it would have, and he is still asked for
    his."""
    asked = {"setup_step": "questions", "day_card_day": 1}
    phone = await both(harness, **asked)
    await make_learner(harness.pool, harness.content, tg_user_id=UID + 1, **asked)
    rows = "select setup_step, next_boundary_at, onboarding_at, local_time from coach.learner order by id"
    before = (await fetch(harness, rows))[0]
    harness.clock.set(before["next_boundary_at"] - timedelta(hours=1))
    told = await phone.patch({"questions": 5})
    await harness.tap(UID + 1, Prof(k="q", v="5").pack(), message_id=1)
    assert await fetch(harness, rows) == [before, before]
    assert told["today"]["settings_due"] and told["me"]["questions_next"] == 5
    assert told["toast"] == bare(harness.last(UID + 1).text)
    logged = "select name, args from coach.engine_call where learner_id = %s order by seq"
    of_app, of_bot = [await fetch(harness, logged, n) for n in (1, 2)]
    assert of_app == of_bot and not await fetch(harness, "select 1 from coach.event where kind = 'onboarding_step'")
    # A time ends it, whichever of the settings comes with it, and his days begin at that time.
    ended = await phone.patch({"time": "19:00"})
    assert not ended["today"]["settings_due"] and ended["today"]["next_at"] == "2026-12-08T19:00:00+01:00"


# ---- the bot's code


CODE = re.compile("<code>([A-Z0-9]{4}-[A-Z0-9]{4})</code>")


@pytest.mark.parametrize("said", ["/app", "/start app"])
@pytest.mark.parametrize(("ui", "t"), [("ru", texts_ru), ("en", texts_en)])
async def test_the_bot_gives_a_code_for_the_app(harness, said, ui, t):
    with_app(harness, 0)
    await make_learner(harness.pool, harness.content, language_code=ui)
    await harness.say(UID, said)
    [shown] = harness.chat(UID)
    code = CODE.search(shown.text)[1]
    assert shown.text == t.APP_CODE.format(code=code) and shown.buttons == []
    phone = App(harness, limit=0).phone()
    home = await phone.sign_up(code=code)
    assert home["me"]["ui"] == ui and not home["me"]["guest"]


OUT = Misc(k="phones", v="out").pack()


@pytest.mark.parametrize(("ui", "t"), [("ru", texts_ru), ("en", texts_en)])
async def test_a_phone_that_signs_in_is_told_of_in_the_chat_which_signs_all_out(harness, ui, t):
    with_app(harness, 0)
    await make_learner(harness.pool, harness.content, language_code=ui)
    app = App(harness, limit=0)
    phones = [app.phone() for _ in range(3)]

    async def new_code() -> str:
        await harness.say(UID, "/app")
        return str(CODE.search(harness.last(UID).text)[1])

    for n, phone in enumerate(phones[:2]):
        code = await new_code()
        shown = harness.last(UID)
        assert shown.buttons == ([OUT] if n else [])
        assert shown.text == "\n\n".join([t.APP_CODE.format(code=code), *[t.APP_PHONES.format(n=n)] * (n > 0)])
        await phone.sign_up(code=code)
        assert await harness.drain() == 1
        told = harness.last(UID)
        assert (told.text, told.buttons) == (t.APP_SIGNED_IN, [OUT])
    code = await new_code()  # one more, which nobody has used yet
    with_app(harness, None)  # the button works for as long as its message is there
    await harness.tap(UID, OUT, message_id=told.message_id)
    [shown] = [each for each in harness.chat(UID) if each.message_id == told.message_id]
    assert (shown.text, shown.buttons) == (t.APP_SIGNED_OUT, [])
    for phone in phones[:2]:
        assert await phone.get("/home", status=401) == {"error": "session"}
    said = {"ui": ui, "zone": "Europe/Berlin", "code": code}
    assert await phones[2].post("/session", said, status=404) == {"error": "code"}
    assert await harness.drain() == 0 and not await fetch(harness, "select 1 from coach.app_session")
    taps = [row["data"]["b"] for row in await fetch(harness, "select data from coach.event where kind = 'tap'")]
    assert taps[-1] == "app.sign_out"
    with_app(harness, 0)
    await phones[2].sign_up(code=await new_code())


async def test_signing_out_is_for_his_own_phones_alone(harness):
    app = App(harness)
    his = await app.phone_of((await make_learner(harness.pool, harness.content)).id)
    other = await app.phone_of((await make_learner(harness.pool, harness.content, tg_user_id=UID + 1)).id)
    guest = app.phone()
    await guest.sign_up()
    await harness.tap(UID, OUT, message_id=1)
    assert await his.get("/home", status=401) == {"error": "session"}
    assert (await other.get("/home"))["step"] == "done" and (await guest.get("/home"))["step"] == "language"


async def test_a_learner_in_the_middle_of_the_start_gets_a_code_too(harness):
    with_app(harness, 0)
    await harness.say(UID, "/start")
    await harness.say(UID, "/app")
    code = CODE.search(harness.last(UID).text)[1]
    phone = App(harness, limit=0).phone()
    assert (await phone.sign_up(code=code))["step"] == "language"
    assert await harness.drain() == 1 and harness.last(UID).text == texts_ru.APP_SIGNED_IN
    await harness.say(UID, "/start app")
    assert CODE.search(harness.last(UID).text)[1] != code


async def test_a_stranger_from_the_app_s_link_is_signed_up_as_any_other(harness):
    with_app(harness, 5)
    await harness.say(UID, "/start app")
    assert harness.last(UID).text == texts_ru.ONB_GREETING
    [event] = await fetch(harness, "select data from coach.event where kind = 'signup'")
    await harness.say(UID + 1, "/start nothing-known")
    [_, other] = await fetch(harness, "select data from coach.event where kind = 'signup' order by id")
    assert event == other and event["data"]["source"] is None
    await harness.say(UID + 2, "/app")
    assert len(await fetch(harness, "select 1 from coach.learner")) == 2  # a command signs nobody up


@pytest.mark.parametrize("said", ["/app", "/start app"])
async def test_without_the_interface_the_bot_knows_nothing_of_the_app(harness, said):
    await make_learner(harness.pool, harness.content)
    await make_learner(harness.pool, harness.content, tg_user_id=1002)
    await harness.say(UID, said)
    await harness.say(1002, "/start nothing-known" if said == "/start app" else "/unknown")
    one, other = harness.chat(UID), harness.chat(1002)
    assert one and [(shown.text, shown.buttons) for shown in one] == [(shown.text, shown.buttons) for shown in other]
    assert await fetch(harness, "select 1 from coach.login_code") == []


async def test_the_command_is_not_in_the_menu(harness):
    with_app(harness, 5)
    await set_commands(harness.bot)
    named = [[command.command for command in call.commands] for call in harness.calls]
    assert named == [["menu"], ["menu"]]
