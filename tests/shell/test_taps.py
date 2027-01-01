"""Every tap and message of a learner is one ``tap`` event with a label from a fixed list, and nothing else of it."""

import inspect
import itertools
import re
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest
from aiogram.filters.callback_data import CallbackData
from aiogram.methods import AnswerCallbackQuery
from aiogram.types import Message

from coach.bot import taps
from coach.bot.app import build_dispatcher
from coach.engine.levels import Level
from coach.engine.session import new_notebook, set_paused
from coach.flow import daily
from coach.flow.onboarding import _KEYS
from coach.render import callbacks, texts_en, texts_ru
from coach.render.callbacks import (
    Ans,
    Ask,
    Down,
    Easy,
    Fr,
    Hard,
    Later,
    Menu,
    Misc,
    More,
    Next,
    Onb,
    PassChoice,
    Plc,
    Prof,
    Report,
    Rule,
    TestOut,
    Up,
    Wd,
)
from coach.store import numbers
from coach.store import taps as store
from coach.store.learners import NewLearner, learner_tx
from tests.shell.conftest import T0, make_learner

UID = 1001
CLASSES = [
    cls
    for _, cls in inspect.getmembers(callbacks, inspect.isclass)
    if issubclass(cls, CallbackData) and cls is not CallbackData
]


async def events(pool):
    """The data of every tap stored, in order."""
    async with pool.connection() as conn:
        rows = await (await conn.execute("select data from coach.event where kind = 'tap' order by id")).fetchall()
    return [row["data"] for row in rows]


async def count(pool, table):
    async with pool.connection() as conn:
        return (await (await conn.execute(f"select count(*) as n from coach.{table}")).fetchone())["n"]


# The labels


@pytest.mark.parametrize(
    "tapped, label",
    [
        (Ans(s=7, o=2), "answer"),
        (Ans(s=7, o=9), "dont_know"),
        (Next(), "next"),
        (Later(), "later"),
        (Rule(s=7), "rule"),
        (Report(s=7), "report"),
        (More(), "one_more"),
        (Hard(), "too_hard"),
        (Easy(), "too_easy"),
        (Down(v=1), "level_down"),
        (Down(v=0), "level_down.stay"),
        (Up(v=1), "level_up"),
        (Up(v=0), "level_up.not_now"),
        (TestOut(th="b1-x", v=1), "test_out"),
        (TestOut(th="b1-x", v=0), "test_out.not_now"),
        (PassChoice(th="b1-x", v=1), "passed.repeat"),
        (PassChoice(th="b1-x", v=0), "passed.drop"),
        (Plc(r=3, q=2, o=1), "placement.answer"),
        (Plc(r=3, q=2, o=9), "placement.dont_know"),
        (Plc(r=3, q=0, o=0), "placement.menu"),
        (Onb(k="level", v="know"), "onboarding.level"),
        (Onb(k="greeting", v="go"), "onboarding.greeting"),
        (Onb(k="greeting", v="lang"), "onboarding.language_switch"),
        (Onb(k="greeting", v="ru"), "onboarding.language_switch"),
        (Onb(k="greeting", v="en"), "onboarding.language_switch"),
        (Prof(k="time", v="2130"), "profile.time"),
        (Prof(k="tz", v="Europe/Berlin"), "profile.zone"),
        (Prof(k="pause", v="0"), "profile.resume"),
        (Prof(k="course", v="zh-test"), "profile.course"),
        (Misc(k="missed", v="time"), "missed_days"),
        (Misc(k="en", v="1"), "english.accept"),
        (Misc(k="del", v="ask"), "delete.open"),
        (Misc(k="phones", v="out"), "app.sign_out"),
        (Misc(k="phones", v="gone"), "old"),
        (Misc(k="themes", v="0"), "plan.themes"),
        (Misc(k="themes", v="3"), "plan.themes"),
        (Menu(k="plan"), "menu.plan"),
        (Menu(k="lang-en"), "menu.language_set"),
        (Menu(k="stats-es"), "stats.language"),
        (Menu(k="course"), "menu.course"),
        (Menu(k="stats-xx"), "old"),
        (Fr(k="rm", v=77), "friends.remove"),
        (Wd(k="know", w=7, d=3, i=2, n=10, y=1), "words.know"),
        (Ask(k="ask", s=7), "ask.start"),
        (Prof(k="gone", v="1"), "old"),  # a button of a version before this one
        (Misc(k="del", v="gone"), "old"),
    ],
)
def test_the_label_of_a_button(tapped, label):
    assert taps.button(tapped.pack()) == label


@pytest.mark.parametrize("data", [None, "", "zz:1", "a:x:1", "a:1", "n:1", ":", "a"])
def test_callback_data_that_cannot_be_read_is_old(data):
    assert taps.button(data) == "old"


def test_every_callback_class_has_labels_and_no_label_holds_a_value():
    assert len(CLASSES) >= 20
    ints, words = (0, 1, 2, 9, 31337), ("0", "1", "yes", "no", "ask", "2130", "Europe/Berlin", "lol", "b1-if")
    for cls in CLASSES:
        kinds = {"unknown", *taps._KINDS.get(cls, {}), *(k for owner, k, _ in taps._VALUES if owner is cls)}
        fields = {
            name: sorted(kinds) if name == "k" else ints if info.annotation is int else words
            for name, info in cls.model_fields.items()
        }
        if cls is Wd:  # five numbers that the label never reads
            fields.update(dict.fromkeys("wdiny", (0, 31337)))
        seen = set()
        for values in itertools.product(*fields.values()):
            tapped = cls(**dict(zip(fields, values)))
            label = taps.button(tapped.pack())
            seen.add(label)
            assert label in taps.LABELS
            carried = [str(v) for name, v in zip(fields, values) if name != "k"]
            assert not any(value in re.split(r"[._]", label) or value == label for value in carried), (tapped, label)
        assert seen - {"old"}, f"{cls.__name__} has no label"


def test_the_labels_are_plain_names():
    for label in taps.LABELS:
        assert re.fullmatch(r"[a-z]+(_[a-z]+)*(\.[a-z]+(_[a-z]+)*)?", label), label


def test_every_button_written_in_the_code_has_a_label():
    root = Path(inspect.getfile(callbacks)).parents[1]
    written = [(Onb, key) for key in _KEYS]
    classes = {cls.__name__: cls for cls in CLASSES}
    for path in ("render/words.py", "render/exercise.py", "render/cards.py", "render/weekly.py", "worker/tick.py"):
        written += [(classes[c], k) for c, k in re.findall(r'\b([A-Z]\w+)\(k="([\w-]+)"', (root / path).read_text())]
    for path in ("screens", "friends", "ask", "daily", "profile", "account"):
        source = (root / "flow" / f"{path}.py").read_text()
        written += [(classes[c], k) for c, k in re.findall(r'\b([A-Z]\w+)\(k="([\w-]+)"', source)]
        if path == "profile":
            written += [(Prof, k) for k in re.findall(r'if key == "(\w+)"', source)]
    assert len(written) > 40
    known = {(cls, k) for cls, kinds in taps._KINDS.items() for k in kinds} | {(c, k) for c, k, _ in taps._VALUES}
    assert not set(written) - known


def said(text=None, caption=None):
    chat = {"id": 1, "type": "private"}
    return Message.model_validate({"message_id": 1, "date": 0, "chat": chat, "text": text, "caption": caption})


@pytest.mark.parametrize(
    "message, label",
    [
        (said("/menu"), "cmd.menu"),
        (said("/menu@CoachTestBot now"), "cmd.menu"),
        (said("/start abcd1234"), "cmd.start"),
        (said("/nosuchcommand"), "cmd.other"),
        (said("/"), "cmd.other"),
        (said("меня зовут Аня"), "text"),
        (said("either/or"), "text"),
        (said(), "media"),
        (said(caption="my cat"), "media"),
        (said(caption="/today"), "cmd.today"),  # aiogram takes a command from a caption too
    ],
)
def test_the_label_of_a_message(message, label):
    assert taps.message(message) == label


# What is stored


async def test_every_command_and_text_is_one_event(harness):
    await make_learner(harness.pool, harness.content)
    commands = ("start", "menu", "today", "plan", "stats", "help", "profile", "friends")
    for command in commands:
        await harness.say(UID, f"/{command}")
    await harness.say(UID, "/start abcd1234")
    await harness.say(UID, "/nosuchcommand")
    await harness.say(UID, "а как сказать 42?")
    labels = [*(f"cmd.{command}" for command in commands), "cmd.start", "cmd.other", "text"]
    assert await events(harness.pool) == [{"b": label} for label in labels]  # the label and nothing else


async def test_every_button_of_the_screens_is_one_event_with_a_label_of_its_own(harness):
    paused = set_paused(new_notebook(Level.B1, harness.content.tmap), True)
    await make_learner(harness.pool, harness.content, nb=paused)
    buttons = {}
    for command in ("/menu", "/plan", "/help", "/friends", "/profile", "/today"):
        await harness.say(UID, command)
        shown = harness.last(UID)
        buttons.update({data: shown.message_id for data in shown.buttons if not data.startswith("http")})
    buttons.pop(Later().pack(), None)
    before = len(await events(harness.pool))
    assert len(buttons) > 20
    for data, message_id in buttons.items():
        await harness.tap(UID, data, message_id=message_id)
    stored = [event["b"] for event in (await events(harness.pool))[before:]]
    assert stored == [taps.button(data) for data in buttons]
    assert "old" not in stored


async def test_a_new_learners_taps_are_recorded_and_the_strangers_start_is_not(harness):
    await harness.say(UID, "/start")
    assert await count(harness.pool, "learner") == 1 and await events(harness.pool) == []
    message = harness.last(UID)
    await harness.tap(UID, message.buttons[0], message_id=message.message_id)
    await harness.say(UID, "/start")
    assert await events(harness.pool) == [{"b": "onboarding.greeting"}, {"b": "cmd.start"}]


async def test_a_stranger_records_nothing(harness):
    for text in ("/menu", "/nosuchcommand", "hello"):
        await harness.say(2002, text)
    for data in (Next().pack(), "zz:1", Misc(k="del", v="yes").pack()):
        await harness.tap(2002, data, message_id=3)
    assert await count(harness.pool, "event") == 0


async def test_the_founders_numbers_are_not_recorded(harness):
    await make_learner(harness.pool, harness.content)
    harness.deps.settings = replace(harness.deps.settings, admin_chat_id=UID)
    harness.dp = build_dispatcher(harness.deps)
    await harness.say(UID, "/numbers")
    assert await events(harness.pool) == []
    await harness.say(UID, "/menu")
    assert await events(harness.pool) == [{"b": "cmd.menu"}]


@pytest.mark.parametrize("language_code, t", [("ru", texts_ru), ("en", texts_en)])
@pytest.mark.parametrize("data", ["zz:1", "a:x:1", Misc(k="gone", v="1").pack()])
async def test_a_button_no_longer_read_is_old_and_keeps_its_toast(harness, data, language_code, t):
    await make_learner(harness.pool, harness.content, language_code=language_code)
    (call,) = await harness.tap(UID, data, message_id=3)
    assert isinstance(call, AnswerCallbackQuery) and call.text == t.TOAST_OLD_BUTTON
    async with harness.pool.connection() as conn:
        row = await (await conn.execute("select at, data from coach.event where kind = 'tap'")).fetchone()
    assert row == {"at": T0, "data": {"b": "old"}}


async def test_a_tap_that_only_gets_a_toast_is_a_tap(harness):
    async with learner_tx(harness.pool, harness.contents, UID, T0, create=NewLearner(chat_id=UID, language_code="ru")):
        pass
    (call,) = await harness.tap(UID, Next().pack(), message_id=3)
    assert call.text == texts_ru.TOAST_OLD_BUTTON
    assert await events(harness.pool) == [{"b": "next"}]


# When it fails


async def test_a_failure_while_recording_does_not_lose_what_the_tap_did(harness, monkeypatch, caplog):
    await make_learner(harness.pool, harness.content)
    await harness.say(UID, "/today")
    question = harness.last(UID)
    before = await events(harness.pool)

    def broken(_):
        raise RuntimeError("secret words")

    monkeypatch.setattr(taps, "button", broken)
    monkeypatch.setattr(taps, "message", broken)
    await harness.tap(UID, Ans(s=1, o=0).pack(), message_id=question.message_id)
    async with harness.pool.connection() as conn:
        row = await (await conn.execute("select answered_at from coach.sent where serial = 1")).fetchone()
    assert row == {"answered_at": T0}
    assert await harness.say(UID, "/menu")
    assert await events(harness.pool) == before
    assert "a tap was not recorded: RuntimeError" in caplog.text and "secret words" not in caplog.text


async def test_an_old_button_is_answered_when_it_cannot_be_recorded(harness, monkeypatch, caplog):
    await make_learner(harness.pool, harness.content, language_code="en")
    monkeypatch.setattr(store, "_NOTE_OLD", "select no_such_column from coach.learner")
    (call,) = await harness.tap(UID, "zz:1", message_id=3)
    assert call.text == texts_en.TOAST_OLD_BUTTON
    assert await events(harness.pool) == []
    assert "was not recorded: UndefinedColumn" in caplog.text


async def test_a_failed_tap_leaves_no_event(harness, monkeypatch):
    await make_learner(harness.pool, harness.content)

    async def broken(*args, **kwargs):
        raise RuntimeError("flow failed")

    monkeypatch.setattr(daily, "serve_next", broken)
    with pytest.raises(RuntimeError):
        await harness.tap(UID, Next().pack(), message_id=3)
    assert await events(harness.pool) == []  # stored with what the tap did, or not at all


# His data


async def test_deleting_his_data_removes_his_taps_and_no_one_elses(harness):
    await make_learner(harness.pool, harness.content)
    await make_learner(harness.pool, harness.content, tg_user_id=1002)
    for uid in (UID, 1002):
        await harness.say(uid, "/menu")
        await harness.tap(uid, "zz:1", message_id=3)
    await harness.tap(UID, Misc(k="del", v="ask").pack(), message_id=3)
    assert len(await events(harness.pool)) == 5
    await harness.tap(UID, Misc(k="del", v="yes").pack(), message_id=3)
    assert await count(harness.pool, "learner") == 1
    assert await events(harness.pool) == [{"b": "cmd.menu"}, {"b": "old"}]
    await harness.tap(UID, "zz:1", message_id=3)  # a stranger again
    assert await count(harness.pool, "event") == 3  # with the account_deleted of nobody


# The report's index


async def test_the_reports_reads_by_kind_and_time_use_the_index(pool, content):
    learner = await make_learner(pool, content)
    async with pool.connection() as conn:
        await conn.execute(
            "insert into coach.event (learner_id, at, kind, data) select %s, %s - n * interval '10 minutes',"
            " case when n %% 50 = 0 then 'ask' else 'tap' end, '{\"b\": \"next\"}' from generate_series(1, 20000) n",
            (learner.id, T0),
        )
        await conn.execute("analyze coach.event")
        params = {
            "kinds": ["ask", "friend_added"],
            "tap": "tap",
            "now": T0,
            "week": T0 - timedelta(days=7),
            "before": T0 - timedelta(days=14),
        }
        for query in (numbers._EVENTS, numbers._TAPS, numbers._WANTED):
            plan = await (await conn.execute("explain " + query, params)).fetchall()
            assert "event_kind_at" in str(plan)
