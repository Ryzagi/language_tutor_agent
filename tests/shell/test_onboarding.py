import html
from dataclasses import replace
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from aiogram.methods import AnswerCallbackQuery, EditMessageText, SendMessage
from psycopg import sql

from coach.content.model import GAMES, GAMES_TOPIC, INTERESTS
from coach.engine.codec import notebook_from_json, notebook_to_json
from coach.engine.levels import Level
from coach.engine.schedule import zone_ok
from coach.engine.session import begin_day, new_notebook
from coach.flow import daily, onboarding
from coach.render import texts_en, texts_ru
from coach.render.callbacks import Ans, Later, Misc, More, Next, Onb, Plc
from coach.render.exercise import rule_card_screen
from coach.store.content import get_exercise
from coach.store.learners import learner_tx
from tests.shell.conftest import MIGRATIONS, T0, make_learner

UID = 1001
SETUP_FIRST = MIGRATIONS / "20261208100000_coach_setup_first.sql"  # moves the old first_session step to questions


def onb(k, v):
    return Onb(k=k, v=v).pack()


QUESTIONS = [onb("questions", n) for n in ("1", "3", "5", "10")]  # §7 step 6
PATHS = {  # the level step's three paths (§7): the taps from the level screen on
    "beginner": [("level", "beginner")],
    "declared": [("level", "know"), ("declared", "B1"), ("check", "0")],
    "test": [("level", "unsure")],
}


def label(interest):
    return getattr(texts_ru, f"INTEREST_{interest.upper()}")


def toast(calls):
    return next(m.text for m in calls if isinstance(m, AnswerCallbackQuery))


def keyboard(calls):
    """(text, callback data) of each button of the last message sent or edited in ``calls``."""
    return [button for row in layout(calls) for button in row]


def layout(calls):
    """The rows of (text, callback data) of the last message sent or edited in ``calls``."""
    m = [m for m in calls if isinstance(m, SendMessage | EditMessageText)][-1]
    return [[(b.text, b.callback_data) for b in row] for row in m.reply_markup.inline_keyboard]


def picked(interest, chosen):
    return texts_ru.ONB_PICKED.format(label=label(interest)) if interest in chosen else label(interest)


def first_screen(chosen=(), games=texts_ru.BUTTON_GAMES):
    """The rows of the interests screen in the start flow, with the interests ``chosen`` marked and the games button
    reading ``games``."""
    return [
        [(picked("general", chosen), onb("interests", "general")), (games, onb("interests", "games"))],
        [
            (picked("chatting", chosen), onb("interests", "chatting")),
            (picked("travel", chosen), onb("interests", "travel")),
        ],
        [
            (picked("medicine", chosen), onb("interests", "medicine")),
            (picked("tech", chosen), onb("interests", "tech")),
        ],
        [(picked("interviews", chosen), onb("interests", "interviews"))],
        [(texts_ru.INTEREST_CUSTOM, onb("interests", "custom"))],
        [(texts_ru.ONB_INTERESTS_DONE, onb("interests", "done"))],
    ]


def games_screen(chosen=()):
    """The rows of the games in the start flow, with the games ``chosen`` marked."""
    return [
        [
            (picked("lol", chosen), onb("interests", "lol")),
            (picked("overwatch", chosen), onb("interests", "overwatch")),
        ],
        [(picked("marvel_rivals", chosen), onb("interests", "marvel_rivals"))],
        [(texts_ru.BUTTON_GAMES_BACK, onb("interests", "back"))],
    ]


async def fetch(pool, sql, *args):
    """The rows of ``sql``; its first parameter is his Telegram user id."""
    async with pool.connection() as conn:
        return await (await conn.execute(sql, (UID, *args))).fetchall()


JOIN = "join coach.learner l on l.id = x.learner_id where l.tg_user_id = %s"


async def learner(pool):
    return (await fetch(pool, "select * from coach.learner where tg_user_id = %s"))[0]


async def notebook(pool):
    rows = await fetch(pool, f"select x.body from coach.notebook x {JOIN}")
    return notebook_from_json(rows[0]["body"]) if rows else None


async def engine_calls(pool, name):
    rows = await fetch(pool, f"select x.args from coach.engine_call x {JOIN} and x.name = %s order by x.seq", name)
    return [r["args"] for r in rows]


async def events(pool, kind):
    rows = await fetch(pool, f"select x.data from coach.event x {JOIN} and x.kind = %s order by x.id", kind)
    return [r["data"] for r in rows]


async def tap(h, data):
    """Tap ``data`` on his newest message."""
    return await h.tap(UID, data, message_id=h.last(UID).message_id)


async def to_interests(h):
    """From /start to the interests screen; returns the calls of the last tap."""
    await h.say(UID, "/start")
    await tap(h, onb("greeting", "go"))
    return await tap(h, onb("language", "en"))


async def to_level(h):
    await to_interests(h)
    for data in (onb("interests", "general"), onb("interests", "done")):
        await tap(h, data)


async def at_step(h, step, **columns):
    """A learner with a notebook at onboarding ``step`` sends /today, which shows him that step again."""
    columns = {"onboarding_step": step, "zone": None, "local_time": None, "next_boundary_at": None, **columns}
    await make_learner(h.pool, h.content, tg_user_id=UID, **columns)
    return await h.say(UID, "/today")


def open_question(h):
    """(message id, serial) of his newest message that still has answer buttons."""
    shown = next(s for s in reversed(h.chat(UID)) if any(b.startswith("a:") for b in s.buttons))
    return shown.message_id, Ans.unpack(next(b for b in shown.buttons if b.startswith("a:"))).s


async def right_option(h, serial):
    """The index of the right option of the question with ``serial``."""
    rows = await fetch(h.pool, f"select x.exercise_id from coach.sent x {JOIN} and x.serial = %s", serial)
    async with h.pool.connection() as conn:
        exercise = await get_exercise(conn, rows[0]["exercise_id"])
    return next(i for i, o in enumerate(exercise.options) if o.right)


async def answer_right(h):
    """Answer his open question right; returns the message id and the data tapped."""
    message_id, serial = open_question(h)
    data = Ans(s=serial, o=await right_option(h, serial)).pack()
    await h.tap(UID, data, message_id=message_id)
    return message_id, data


async def walk_placement(h):
    """Tap "I don't know" on each calibration question; returns how many there were."""
    for asked in range(12):
        plc = [b for b in h.last(UID).buttons if b.startswith("pl:")]
        if not plc:
            return asked
        await tap(h, next(b for b in plc if Plc.unpack(b).o == 9))
    raise AssertionError("the placement never ended")


async def first_three(h):
    """Answer his first three questions right, each but the last followed by Next; the calls of the last answer."""
    for n in range(3):
        message_id, serial = open_question(h)
        calls = await h.tap(UID, Ans(s=serial, o=await right_option(h, serial)).pack(), message_id=message_id)
        if n < 2:
            await h.tap(UID, Next().pack(), message_id=message_id)
    return calls


async def level_path(h, path):
    """From /start to the end of the level step by ``path``; the placement, when he takes it, all "I don't know"."""
    await to_level(h)
    for k, v in PATHS[path]:
        await tap(h, onb(k, v))
    if path == "test":
        await walk_placement(h)


async def settle(h, questions="3"):
    """The settings: ``questions`` a day, nine in the morning, Moscow; returns the calls of the last tap."""
    await tap(h, onb("questions", questions))
    if questions == "1":
        await tap(h, onb("fast", "1"))
    await tap(h, onb("time", "0900"))
    return await tap(h, onb("zone", "Europe/Moscow"))


async def served(pool):
    """(serial, purpose, answered) of each question sent to him, by serial."""
    rows = await fetch(pool, f"select x.serial, x.purpose, x.answered_at from coach.sent x {JOIN} order by x.serial")
    return [(r["serial"], r["purpose"], r["answered_at"] is not None) for r in rows]


def answer_buttons(h):
    return [b for s in h.chat(UID) for b in s.buttons if b.startswith("a:")]


async def old_first_session(h, step, *, answered):
    """A learner from before the setup came first, at ``step``: his first session served him a question, which he
    answered when ``answered``. Returns its serial."""
    await make_learner(h.pool, h.content, tg_user_id=UID)
    async with learner_tx(h.pool, h.deps.contents, UID, T0 - timedelta(minutes=5)) as tx:
        serial = next(o.sent_serial for o in await daily.serve_next(tx, tx.now) if o.sent_serial is not None)
    if answered:
        right = await right_option(h, serial)
        async with learner_tx(h.pool, h.deps.contents, UID, T0 - timedelta(minutes=4)) as tx:
            await daily.answer(tx, tx.now, serial, right, 0)
    local_time = "09:00" if step == "zone" else None
    async with h.pool.connection() as conn:
        await conn.execute(
            "update coach.learner set onboarding_step = %s, zone = null, local_time = %s, next_boundary_at = null"
            " where tg_user_id = %s",
            (step, local_time, UID),
        )
    return serial


def test_every_built_in_interest_has_a_label_and_the_games_are_built_in():
    assert set(onboarding._interest_labels(texts_ru)) == {*INTERESTS, GAMES_TOPIC}
    assert all(text == label(name) for name, text in onboarding._interest_labels(texts_ru).items())
    assert GAMES == ("lol", "overwatch", "marvel_rivals") and set(GAMES) <= set(INTERESTS)
    assert {"marvel_rivals", "chatting"} <= set(INTERESTS)


async def test_the_greeting_leads_to_the_language_and_english_to_the_interests(harness):
    await harness.say(UID, "/start")
    greeting = harness.last(UID)
    assert (greeting.text, greeting.buttons) == (
        texts_ru.ONB_GREETING,
        [onb("greeting", "go"), onb("greeting", "lang")],
    )
    calls = await tap(harness, onb("greeting", "go"))
    assert harness.last(UID).text == texts_ru.ONB_LANGUAGE
    assert layout(calls) == [
        [(texts_ru.BUTTON_LANGUAGE_EN, onb("language", "en"))],
        [(texts_ru.BUTTON_LANGUAGE_ES, onb("language", "es")), (texts_ru.BUTTON_LANGUAGE_DE, onb("language", "de"))],
        [(texts_ru.BUTTON_LANGUAGE_FR, onb("language", "fr")), (texts_ru.BUTTON_LANGUAGE_ZH, onb("language", "zh"))],
    ]
    assert texts_ru.BUTTON_LANGUAGE_ZH.startswith("中文")  # Chinese, named in itself (founder, 2026-12-24)
    assert (await learner(harness.pool))["onboarding_step"] == "language"
    async with harness.pool.connection() as conn:  # so that English is seen written, not left at the default
        await conn.execute("update coach.learner set lang = 'xx' where tg_user_id = %s", (UID,))
    calls = await tap(harness, onb("language", "en"))
    assert harness.last(UID).text == texts_ru.ONB_INTERESTS and layout(calls) == first_screen()
    row = await learner(harness.pool)
    assert (row["onboarding_step"], row["lang"], row["interests"]) == ("interests", "en", [])
    assert await events(harness.pool, "onboarding_step") == [{"step": "language"}, {"step": "interests"}]
    assert await events(harness.pool, "language_wanted") == []


@pytest.mark.parametrize("code", ["es", "de", "fr", "zh"])
async def test_a_language_coming_soon_answers_with_a_notice_keeps_the_screen_and_is_counted(harness, code):
    await harness.say(UID, "/start")
    await tap(harness, onb("greeting", "go"))
    shown = harness.last(UID)
    for n in (1, 2):
        calls = await tap(harness, onb("language", code))
        assert toast(calls) == "Скоро. Пока учим английский."
        assert not [m for m in calls if isinstance(m, SendMessage | EditMessageText)]  # the screen stays as it is
        assert harness.last(UID) == shown
        assert await events(harness.pool, "language_wanted") == [{"lang": code}] * n  # every tap
    row = await learner(harness.pool)
    assert (row["onboarding_step"], row["lang"]) == ("language", "en")
    await tap(harness, onb("language", "en"))  # English is one tap away
    assert (await learner(harness.pool))["onboarding_step"] == "interests"


async def test_a_learner_past_the_greeting_never_sees_the_language(harness):
    await make_learner(harness.pool, harness.content, tg_user_id=UID, onboarding_step="interests", interests=[])
    calls = await harness.say(UID, "/start")
    assert harness.last(UID).text == texts_ru.ONB_INTERESTS and layout(calls) == first_screen()
    assert (await learner(harness.pool))["lang"] == "en"


async def test_the_interests_toggle_in_place_and_at_least_one_is_needed(harness):
    await to_interests(harness)
    message_id = harness.last(UID).message_id
    assert toast(await tap(harness, onb("interests", "done"))) == texts_ru.TOAST_PICK_INTEREST
    for name in ("tech", "chatting", "medicine", "chatting"):
        calls = await tap(harness, onb("interests", name))
    assert harness.last(UID).message_id == message_id and len(harness.chat(UID)) == 3  # edited in place
    assert harness.last(UID).text == texts_ru.ONB_INTERESTS
    assert layout(calls) == first_screen({"medicine", "tech"})
    assert (await learner(harness.pool))["interests"] == ["medicine", "tech"]  # INTERESTS order, not tap order
    await tap(harness, onb("interests", "done"))
    assert harness.last(UID).buttons == [onb("level", v) for v in ("beginner", "know", "unsure")]
    steps = await events(harness.pool, "onboarding_step")
    assert steps == [{"step": "language"}, {"step": "interests"}, {"step": "level"}]


async def test_the_games_open_in_the_same_message_and_back_returns_to_the_interests(harness):
    await to_interests(harness)
    message_id = harness.last(UID).message_id
    calls = await tap(harness, onb("interests", "games"))
    games = harness.last(UID)
    assert (games.message_id, games.text, layout(calls)) == (message_id, texts_ru.ONB_GAMES, games_screen())
    calls = await tap(harness, onb("interests", "back"))
    first = harness.last(UID)
    assert (first.message_id, first.text, layout(calls)) == (message_id, texts_ru.ONB_INTERESTS, first_screen())
    assert len(harness.chat(UID)) == 3  # the greeting, the language and the interests: no other message
    row = await learner(harness.pool)
    assert (row["onboarding_step"], row["interests"]) == ("interests", [])
    reachable = {Onb.unpack(data).v for data in games.buttons + first.buttons}
    assert set(INTERESTS) <= reachable  # every built-in interest has its button on one of the two screens


async def test_a_game_toggles_in_the_games_and_the_games_button_counts_the_games_picked(harness):
    await to_interests(harness)
    message_id = harness.last(UID).message_id
    await tap(harness, onb("interests", "games"))
    for name in ("marvel_rivals", "lol", "overwatch", "lol"):
        calls = await tap(harness, onb("interests", name))
    shown = harness.last(UID)
    assert (shown.message_id, shown.text) == (message_id, texts_ru.ONB_GAMES)  # the games stay open
    assert layout(calls) == games_screen({"overwatch", "marvel_rivals"})
    assert (await learner(harness.pool))["interests"] == ["overwatch", "marvel_rivals"]  # INTERESTS order
    calls = await tap(harness, onb("interests", "back"))
    assert layout(calls) == first_screen(games=texts_ru.BUTTON_GAMES_PICKED.format(n=2))
    await tap(harness, onb("interests", "general"))  # a tap on the first screen keeps the count
    await tap(harness, onb("interests", "games"))
    await tap(harness, onb("interests", "overwatch"))
    calls = await tap(harness, onb("interests", "back"))
    assert layout(calls) == first_screen({"general"}, games=texts_ru.BUTTON_GAMES_PICKED.format(n=1))
    assert texts_ru.BUTTON_GAMES_PICKED.format(n=1) == "Игры · 1 ›"


@pytest.mark.parametrize(
    "interest, taps", [("marvel_rivals", ["games", "marvel_rivals", "back"]), ("chatting", ["chatting"])]
)
async def test_a_new_interest_alone_ends_the_step_and_brings_general_sentences(harness, interest, taps):
    async with harness.pool.connection() as conn:
        written = await (
            await conn.execute("select count(*) from coach.exercise where interest = %s", (interest,))
        ).fetchone()
    assert written["count"] == 0  # none written for it yet
    await to_interests(harness)
    for value in [*taps, "done"]:
        await tap(harness, onb("interests", value))
    row = await learner(harness.pool)
    assert (row["onboarding_step"], row["interests"]) == ("level", [interest])
    for k, v in PATHS["beginner"]:
        await tap(harness, onb(k, v))
    await settle(harness)
    _, serial = open_question(harness)
    rows = await fetch(harness.pool, f"select x.exercise_id from coach.sent x {JOIN} and x.serial = %s", serial)
    async with harness.pool.connection() as conn:
        exercise = await get_exercise(conn, rows[0]["exercise_id"])
    assert exercise.interest == "general"


async def test_a_custom_interest_is_kept_to_40_characters_and_escaped(harness):
    await to_interests(harness)
    await tap(harness, onb("interests", "custom"))
    assert harness.last(UID).text == texts_ru.ONB_CUSTOM_PROMPT
    assert (await learner(harness.pool))["waiting_for"] == "custom_interest"
    typed = "<b>Dota</b> & " + "x" * 50
    await harness.say(UID, typed)
    row = await learner(harness.pool)
    assert (row["custom_interest"], row["interests"], row["waiting_for"]) == (typed[:40], ["custom"], None)
    shown = harness.last(UID)
    assert html.escape(typed[:40]) in shown.text and "<b>Dota" not in shown.text
    await tap(harness, onb("interests", "done"))  # his own topic is enough
    assert (await learner(harness.pool))["onboarding_step"] == "level"


@pytest.mark.parametrize(
    "taps, level",
    [([("level", "beginner")], Level.A0), ([("level", "know"), ("declared", "B1"), ("check", "0")], Level.B1)],
)
async def test_a_level_without_the_test_creates_the_notebook_and_brings_the_first_question(harness, taps, level):
    await to_level(harness)
    for k, v in taps:
        message_id = harness.last(UID).message_id
        calls = await harness.tap(UID, onb(k, v), message_id=message_id)
    nb = await notebook(harness.pool)
    assert (nb.level, await engine_calls(harness.pool, "new_notebook")) == (level, [{"level": int(level), "marks": {}}])
    result = texts_ru.ONB_RESULT_BEGINNER if level is Level.A0 else texts_ru.ONB_RESULT_DECLARED.format(level="B1")
    sent = [m for m in calls if isinstance(m, SendMessage)]
    card = rule_card_screen(harness.content.themes[nb.first_theme]).text
    assert [m.text for m in sent[:2]] == [f"{result}\n\n{texts_ru.ONB_FIRST_QUESTIONS}", card]
    assert len(sent) == 3 and any(data.startswith("a:") for _, data in keyboard(sent))  # before any setting
    assert await served(harness.pool) == [(1, "main", False)]
    row = await learner(harness.pool)
    assert (row["onboarding_step"], row["setup_step"]) == ("done", "first")
    assert row["declared_level"] == (None if level is Level.A0 else 3)
    again = await harness.tap(UID, onb(*taps[-1]), message_id=message_id)  # the same tap, redelivered
    assert toast(again) == texts_ru.TOAST_OLD_BUTTON
    assert len(await engine_calls(harness.pool, "new_notebook")) == 1


async def test_he_may_declare_a1_to_c1_and_is_offered_the_test(harness):
    await to_level(harness)
    await tap(harness, onb("level", "know"))
    picks = harness.last(UID)
    assert picks.buttons == [onb("declared", v) for v in ("A1", "A2", "B1", "B2", "C1")]  # no C2 (§7, §10)
    for forged in ("C2", "A0"):
        assert toast(await tap(harness, onb("declared", forged))) == texts_ru.TOAST_OLD_BUTTON
    assert (await learner(harness.pool))["declared_level"] is None
    await tap(harness, onb("declared", "B1"))
    offer = harness.last(UID)
    assert offer.text == texts_ru.ONB_CHECK_OFFER.format(level="B1", questions="10 вопросов")
    assert offer.buttons == [onb("check", "1"), onb("check", "0")]
    assert (await learner(harness.pool))["declared_level"] == 3


async def test_the_know_button_names_the_levels_its_picker_offers(harness):
    await to_interests(harness)
    await tap(harness, onb("interests", "general"))
    labels = {data: text for text, data in keyboard(await tap(harness, onb("interests", "done")))}
    assert labels[onb("level", "know")] == "Я знаю свой уровень (A1–C1)"
    await tap(harness, onb("level", "know"))
    offered = [Onb.unpack(data).v for data in harness.last(UID).buttons]
    assert labels[onb("level", "know")].endswith(f"({offered[0]}–{offered[-1]})")  # A1–C1


@pytest.mark.parametrize("taps", [[("level", "unsure")], [("level", "know"), ("declared", "B1"), ("check", "1")]])
async def test_the_paths_with_the_test_go_through_the_placement(harness, taps):
    await to_level(harness)
    for k, v in taps:
        await tap(harness, onb(k, v))
    runs = await fetch(harness.pool, f"select x.kind from coach.placement_run x {JOIN}")
    row = await learner(harness.pool)
    assert (row["onboarding_step"], [r["kind"] for r in runs]) == ("placement", ["first"])
    assert await notebook(harness.pool) is None
    assert await walk_placement(harness) == 10  # §10: always all 10
    nb = await notebook(harness.pool)
    assert [args["level"] for args in await engine_calls(harness.pool, "new_notebook")] == [int(nb.level)]
    row = await learner(harness.pool)
    assert (row["onboarding_step"], row["setup_step"]) == ("done", "first")
    assert open_question(harness)[0] == harness.last(UID).message_id  # his first question


@pytest.mark.parametrize("path", PATHS)
async def test_each_level_path_brings_three_questions_and_then_the_settings(harness, path):  # founder, 2026-12-29
    await level_path(harness, path)
    result = harness.chat(UID)[-3]  # the test's result is edited into its last question
    assert result.text.endswith("\n\n" + texts_ru.ONB_FIRST_QUESTIONS)
    calls = await first_three(harness)
    asked = harness.last(UID)
    assert asked.text.startswith(texts_ru.SETTINGS_FIRST) and asked.buttons == QUESTIONS
    assert not [m for m in calls if isinstance(m, SendMessage) and m.text.startswith(texts_ru.DAY_CARD_TITLE)]
    await tap(harness, onb("questions", "5"))
    assert harness.last(UID).buttons == TIMES
    await tap(harness, onb("time", "0900"))
    assert harness.last(UID).buttons == [onb("zone", z) for z in CLOCKS]  # his zone is asked, not taken as assumed
    calls = await tap(harness, onb("zone", "Asia/Yerevan"))
    sent = [m.text for m in calls if isinstance(m, SendMessage)]
    assert sent[0] == texts_ru.ONB_DONE.format(time="09:00")
    assert len(sent) == 2 and sent[1].startswith(texts_ru.DAY_CARD_TITLE)  # the card that waited for his time
    assert texts_ru.DAY_CARD_TOMORROW.format(time="09:00") in sent[1]
    row = await learner(harness.pool)
    assert (row["onboarding_step"], row["setup_step"], row["day_card_day"]) == ("done", None, 1)
    assert (row["zone"], row["local_time"]) == ("Asia/Yerevan", time(9, 0))
    assert row["next_boundary_at"] == datetime(2026, 12, 8, 5, 0, tzinfo=UTC)
    assert [e["step"] for e in await events(harness.pool, "onboarding_step")][-5:] == [
        "done",
        "questions",
        "time",
        "zone",
        "settings",
    ]
    assert len(await events(harness.pool, "day_completed")) == 1
    day_2, _ = begin_day(await notebook(harness.pool), harness.content.tmap)
    assert day_2.today.main_slots == 5


async def test_the_first_session_is_three_questions_then_the_settings_then_the_day_card(harness):
    await level_path(harness, "beginner")
    nb = await notebook(harness.pool)
    card = rule_card_screen(harness.content.themes[nb.first_theme]).text
    for n in range(3):
        message_id, data = await answer_right(harness)
        if n < 2:
            await harness.tap(UID, Next().pack(), message_id=message_id)
    assert [purpose for _, purpose, _ in await served(harness.pool)] == ["main"] * 3
    assert sum(s.text == card for s in harness.chat(UID)) == 1
    asked = harness.last(UID)
    again = await harness.tap(UID, data, message_id=message_id)  # the last answer, redelivered
    assert toast(again) == texts_ru.TOAST_ALREADY_ANSWERED
    for command in ("/today", "/start"):  # the setting he is at, until he has told it
        await harness.say(UID, command)
        assert (harness.last(UID).text, harness.last(UID).buttons) == (asked.text, asked.buttons)
    assert len(await events(harness.pool, "day_completed")) == 1
    await settle(harness)
    shown = harness.last(UID)
    assert More().pack() in shown.buttons  # the day card, as for any learner who is done
    calls = await harness.tap(UID, Next().pack(), message_id=message_id)  # Next on the last explanation
    done = harness.last(UID)  # a message of its own, not a notice at the top of the screen (founder, 2026-12-24)
    assert done.message_id > shown.message_id and done.buttons == [More().pack()]
    assert done.text.startswith(texts_ru.DAY_DONE.partition("\n")[0]) and not toast(calls)
    row = await learner(harness.pool)
    assert (row["onboarding_step"], row["setup_step"], row["day_card_day"]) == ("done", None, 1)
    assert sum(s.text.startswith(texts_ru.DAY_CARD_TITLE) for s in harness.chat(UID)) == 1  # one day card


@pytest.mark.parametrize(
    "began, boundary",
    [
        (T0, T0 + timedelta(hours=24)),  # 10:00 in Moscow
        (datetime(2026, 12, 7, 23, 20, tzinfo=UTC), datetime(2026, 12, 8, 6, 0, tzinfo=UTC)),  # 02:20: at nine
        (datetime(2026, 12, 7, 20, 30, tzinfo=UTC), datetime(2026, 12, 8, 19, 0, tzinfo=UTC)),  # 23:30: at ten
    ],
)
async def test_one_who_leaves_before_the_settings_is_asked_again_a_day_after_he_began(harness, began, boundary):
    harness.clock.set(began)
    await level_path(harness, "beginner")
    assert (await learner(harness.pool))["next_boundary_at"] == boundary
    await first_three(harness)  # and he closes the bot at the first setting
    harness.clock.set(boundary + timedelta(seconds=30))
    await harness.tick()
    await harness.drain()
    message_id, serial = open_question(harness)
    assert message_id == harness.last(UID).message_id and serial == 4
    assert (await learner(harness.pool))["day"] == 2


async def test_the_settings_left_unanswered_are_asked_under_the_card_of_his_next_two_days_alone(harness):
    await level_path(harness, "beginner")
    await first_three(harness)
    asked = {}
    for day in (2, 3, 4):
        harness.clock.set((await learner(harness.pool))["next_boundary_at"] + timedelta(seconds=30))
        await harness.tick()
        await harness.drain()
        before = len(harness.chat(UID))
        await first_three(harness)
        shown = harness.chat(UID)[before:]
        assert sum(s.text.startswith(texts_ru.DAY_CARD_TITLE) for s in shown) == 1  # his card as on any day
        asked[day] = [s for s in shown if s.buttons == QUESTIONS]
    assert [len(asked[day]) for day in (2, 3, 4)] == [1, 1, 0]
    assert asked[2][0].text.startswith(texts_ru.SETTINGS_AGAIN)
    await harness.tap(UID, onb("questions", "3"), message_id=asked[3][0].message_id)  # its buttons still work
    await tap(harness, onb("time", "1900"))
    calls = await tap(harness, onb("zone", "Europe/Moscow"))
    assert [m.text for m in calls if isinstance(m, SendMessage)] == [texts_ru.ONB_DONE.format(time="19:00")]
    row = await learner(harness.pool)
    assert (row["setup_step"], row["local_time"]) == (None, time(19, 0))
    assert row["next_boundary_at"].astimezone(ZoneInfo("Europe/Moscow")).time() == time(19, 0)


async def test_a_mistake_in_his_first_three_brings_its_extra_questions_after_the_settings(harness):
    await level_path(harness, "beginner")
    for n in range(3):
        message_id, serial = open_question(harness)
        await harness.tap(UID, Ans(s=serial, o=9).pack(), message_id=message_id)  # "I don't know"
        explained = next(s for s in harness.chat(UID) if s.message_id == message_id)
        assert Later().pack() not in explained.buttons
        if n < 2:
            await harness.tap(UID, Next().pack(), message_id=message_id)
    assert [purpose for _, purpose, _ in await served(harness.pool)] == ["main"] * 3
    assert harness.last(UID).buttons == QUESTIONS
    await settle(harness)
    card = harness.last(UID)
    assert texts_ru.DAY_CARD_EXTRAS_WAITING.format(left=2) in card.text and card.buttons[0] == More().pack()
    await tap(harness, More().pack())
    assert [purpose for _, purpose, _ in await served(harness.pool)] == ["main"] * 3 + ["extra"]


async def test_a_setting_is_no_answer_while_his_first_questions_are_open(harness):
    await level_path(harness, "beginner")
    for data in (onb("questions", "3"), onb("time", "0900"), onb("zone", "Europe/Moscow")):
        assert toast(await tap(harness, data)) == texts_ru.TOAST_OLD_BUTTON
    assert (await learner(harness.pool))["setup_step"] == "first"
    assert await engine_calls(harness.pool, "set_questions") == []


async def test_a_first_session_whose_last_slot_found_no_exercise_ends_with_the_day_card(harness):
    nb = new_notebook(Level.B1, harness.content.tmap)
    nb = replace(nb, today=replace(nb.today, served_main=3, answered=2, skipped=1))  # the stock had none for the 3rd
    await at_step(harness, "time", zone="Europe/Moscow", nb=nb)
    calls = await tap(harness, onb("time", "0900"))
    assert next(m.text for m in calls if isinstance(m, SendMessage)) == texts_ru.ONB_DONE.format(time="09:00")
    assert More().pack() in harness.last(UID).buttons
    assert (await learner(harness.pool))["day_card_day"] == 1


async def test_start_from_a_finished_learner_resends_his_open_question_and_resets_nothing(harness):
    # Review Focus: "/start never resets a notebook"
    await make_learner(harness.pool, harness.content, tg_user_id=UID)
    async with learner_tx(harness.pool, harness.deps.contents, UID, T0 - timedelta(minutes=5)) as tx:
        await daily.serve_next(tx, tx.now)  # today's question went out five minutes ago
    nb = await notebook(harness.pool)
    calls = await harness.say(UID, "/start")
    assert Ans(s=nb.today.open.serial, o=9).pack() in [data for _, data in keyboard(calls)]
    assert toast(await tap(harness, onb("level", "beginner"))) == texts_ru.TOAST_OLD_BUTTON  # an old onboarding button
    assert notebook_to_json(await notebook(harness.pool)) == notebook_to_json(nb)
    assert (await learner(harness.pool))["onboarding_step"] == "done"
    assert await engine_calls(harness.pool, "new_notebook") == []


@pytest.mark.parametrize("command", ["/start", "/today"])
async def test_start_or_today_mid_onboarding_shows_his_step_again(harness, command):
    await to_interests(harness)
    await tap(harness, onb("interests", "chatting"))
    first = harness.last(UID)
    calls = await harness.say(UID, command)
    again = harness.last(UID)
    assert again.message_id != first.message_id and again.buttons == first.buttons
    assert (texts_ru.ONB_PICKED.format(label=texts_ru.INTEREST_CHATTING), onb("interests", "chatting")) in keyboard(
        calls
    )
    row = await learner(harness.pool)
    assert (row["onboarding_step"], row["interests"]) == ("interests", ["chatting"])
    assert len(await events(harness.pool, "signup")) == 1


async def test_start_in_the_games_shows_the_first_interests_screen_again(harness):
    await to_interests(harness)
    await tap(harness, onb("interests", "games"))
    await tap(harness, onb("interests", "lol"))
    calls = await harness.say(UID, "/start")
    assert harness.last(UID).text == texts_ru.ONB_INTERESTS
    assert layout(calls) == first_screen(games=texts_ru.BUTTON_GAMES_PICKED.format(n=1))


async def test_a_tap_for_a_passed_step_is_the_old_button_toast(harness):
    await to_level(harness)
    greeting, language, interests = harness.chat(UID)[:3]
    for message, data in [
        (greeting, onb("greeting", "go")),
        (greeting, onb("greeting", "lang")),
        (language, onb("language", "en")),
        (language, onb("language", "es")),
        (interests, onb("interests", "tech")),
        (interests, onb("interests", "games")),
        (interests, onb("interests", "marvel_rivals")),
        (interests, onb("interests", "back")),
        (interests, onb("interests", "done")),
    ]:
        calls = await harness.tap(UID, data, message_id=message.message_id)
        assert toast(calls) == texts_ru.TOAST_OLD_BUTTON
        assert not [m for m in calls if isinstance(m, SendMessage | EditMessageText)]
    row = await learner(harness.pool)
    assert (row["onboarding_step"], row["interests"]) == ("level", ["general"])
    assert await events(harness.pool, "language_wanted") == []


@pytest.mark.parametrize("data", [onb("language", "it"), onb("language", "EN"), onb("interests", "menu")])
async def test_a_value_its_step_does_not_list_is_an_old_button(harness, data):
    await harness.say(UID, "/start")
    await tap(harness, onb("greeting", "go"))
    if Onb.unpack(data).k == "interests":
        await tap(harness, onb("language", "en"))
    assert toast(await tap(harness, data)) == texts_ru.TOAST_OLD_BUTTON
    assert await events(harness.pool, "language_wanted") == []


def coloured(calls):
    """The coloured buttons on the last message with buttons: (text, colour)."""
    markup = [c.reply_markup for c in calls if getattr(c, "reply_markup", None) is not None][-1]
    return [(b.text, b.style) for row in markup.inline_keyboard for b in row if b.style is not None]


async def test_start_done_and_next_share_one_colour_and_answers_have_none(harness):  # founder, 2026-12-27
    assert coloured(await harness.say(UID, "/start")) == [(texts_ru.ONB_GO, "primary")]
    await tap(harness, onb("greeting", "go"))
    interests = [(texts_ru.INTEREST_CUSTOM, "success"), (texts_ru.ONB_INTERESTS_DONE, "primary")]
    assert coloured(await tap(harness, onb("language", "en"))) == interests
    assert (
        coloured(await tap(harness, onb("interests", "travel"))) == interests
    )  # a picked topic is marked, not coloured
    assert coloured(await tap(harness, onb("interests", "done"))) == []  # the levels are answers


async def test_the_questions_screen_shows_the_pace_and_recommends_three_and_five(harness):
    calls = await at_step(harness, "questions")  # §7 step 6, §16: the pace per option, 3 or 5 recommended
    signs = {"1": "1️⃣", "3": "3️⃣", "5": "5️⃣", "10": "🔟"}
    assert keyboard(calls) == [(sign, onb("questions", n)) for n, sign in signs.items()]
    text = harness.last(UID).text
    for n, sign in signs.items():  # the line of a number opens with the sign of its button
        assert getattr(texts_ru, f"PACE_{n}") in text
        assert all(getattr(t, f"PACE_{n}").startswith(sign) for t in (texts_ru, texts_en))
    assert "Я советую 3 или 5." in text and "⭐" not in text  # a star reads as Telegram Stars


CLOCKS = [  # the clocks the start offers, earliest first
    "America/Los_Angeles",
    "America/New_York",
    "Europe/London",
    "Europe/Berlin",
    "Europe/Riga",
    "Asia/Jerusalem",
    "Europe/Moscow",
    "Asia/Yerevan",
    "Asia/Yekaterinburg",
    "Asia/Omsk",
    "Asia/Novosibirsk",
    "Asia/Irkutsk",
    "Asia/Yakutsk",
    "Asia/Vladivostok",
]
TIMES = [onb("time", t) for t in ("0900", "1300", "1900", "2200", "grid")]


def zone_button(zone):
    """``zone``'s button while the harness clock stands at T0: its local time and its city."""
    local = T0.astimezone(ZoneInfo(zone)).strftime("%H:%M")
    city = getattr(texts_ru, "CITY_" + zone.rsplit("/", 1)[1].upper())
    return texts_ru.ZONE_BUTTON.format(time=local, city=city), onb("zone", zone)


def finished_day_1(h):
    nb = new_notebook(Level.B1, h.content.tmap)
    return replace(nb, today=replace(nb.today, served_main=3, answered=3))


@pytest.mark.parametrize("n", [3, 5, 10])
async def test_three_five_or_ten_are_set_at_the_tap_and_apply_from_day_2(harness, n):
    await at_step(harness, "questions")
    await tap(harness, onb("questions", str(n)))
    assert await engine_calls(harness.pool, "set_questions") == [{"n": n, "fast_start": False}]
    nb = await notebook(harness.pool)
    day_2, _ = begin_day(nb, harness.content.tmap)
    assert (nb.today.main_slots, day_2.today.main_slots) == (3, n)  # the first theme's week: every slot is main
    assert (await learner(harness.pool))["onboarding_step"] == "time"
    assert harness.last(UID).buttons == TIMES


@pytest.mark.parametrize("accept, slots_on_day_2", [("1", 3), ("0", 1)])
async def test_one_a_day_offers_the_fast_start_and_sets_the_questions_once(harness, accept, slots_on_day_2):
    await at_step(harness, "questions")
    await tap(harness, onb("questions", "1"))
    offer = harness.last(UID)
    assert (offer.text, offer.buttons) == (texts_ru.ONB_FAST_START, [onb("fast", "1"), onb("fast", "0")])
    assert (await learner(harness.pool))["onboarding_step"] == "questions"
    assert await engine_calls(harness.pool, "set_questions") == []  # nothing until he answers the offer
    await harness.tap(UID, onb("fast", accept), message_id=offer.message_id)
    again = await harness.tap(UID, onb("fast", accept), message_id=offer.message_id)  # a doubled tap
    assert toast(again) == texts_ru.TOAST_OLD_BUTTON
    assert await engine_calls(harness.pool, "set_questions") == [{"n": 1, "fast_start": accept == "1"}]
    day_2, _ = begin_day(await notebook(harness.pool), harness.content.tmap)
    assert day_2.today.main_slots == slots_on_day_2  # §7 step 6: 3 a day for the first week


async def test_he_is_asked_what_time_it_is_for_him_on_one_page_of_clocks(harness):
    assert all(zone_ok(z) for z in CLOCKS) and tuple(CLOCKS) == onboarding.START_ZONES
    assert set(CLOCKS) <= set(onboarding.ZONES) <= set(onboarding._cities(texts_ru))
    offsets = [T0.astimezone(ZoneInfo(z)).utcoffset() for z in onboarding.ZONES]
    assert offsets == sorted(offsets)  # in the profile too
    assert {T0.astimezone(ZoneInfo(z)).utcoffset() for z in CLOCKS} == set(
        offsets
    )  # no clock of the profile's is missing
    calls = await at_step(harness, "zone", local_time=time(19, 0))
    assert keyboard(calls) == [zone_button(z) for z in CLOCKS] and harness.last(UID).text == texts_ru.ONB_ZONE
    message_id = harness.last(UID).message_id
    calls = await tap(harness, onb("zone", "p2"))  # a button of the two pages there were until 2026-12-27
    assert harness.last(UID).message_id == message_id and keyboard(calls) == [zone_button(z) for z in CLOCKS]
    for forged in ("Europe/Paris", "Mars/Olympus"):  # a real zone outside the list is refused too
        assert toast(await tap(harness, onb("zone", forged))) == texts_ru.TOAST_OLD_BUTTON
    await tap(harness, onb("zone", "Asia/Almaty"))  # and one only the profile offers is taken
    row = await learner(harness.pool)
    assert (row["zone"], row["local_time"], row["onboarding_step"]) == ("Asia/Almaty", time(19, 0), "done")
    assert row["next_boundary_at"] == datetime(2026, 12, 7, 14, 0, tzinfo=UTC)


async def test_the_time_is_one_of_four_or_any_whole_hour(harness):
    calls = await at_step(harness, "time")
    assert harness.last(UID).text == texts_ru.ONB_TIME
    assert [[text for text, _ in row] for row in layout(calls)] == [
        ["🌅 Утро, 09:00", "☀️ День, 13:00"],
        ["🌆 Вечер, 19:00", "🌙 Ночь, 22:00"],
        ["Другое время"],
    ]
    message_id = harness.last(UID).message_id
    await tap(harness, onb("time", "grid"))
    shown = harness.last(UID)
    assert shown.message_id == message_id
    assert shown.buttons == [onb("time", f"{h:02d}00") for h in range(24)]
    assert toast(await tap(harness, onb("time", "2400"))) == texts_ru.TOAST_OLD_BUTTON
    assert (await learner(harness.pool))["onboarding_step"] == "time"
    await tap(harness, onb("time", "2100"))
    row = await learner(harness.pool)
    assert (row["local_time"], row["zone"], row["onboarding_step"]) == (time(21, 0), None, "zone")
    assert row["next_boundary_at"] is None and await served(harness.pool) == []


@pytest.mark.parametrize("first, second", [("zone", "time"), ("time", "zone")])
async def test_one_who_was_at_the_zone_when_it_came_before_the_time_is_asked_the_time_next(harness, first, second):
    values = {"zone": "Europe/Moscow", "time": "0900"}
    await at_step(harness, first)
    await tap(harness, onb(first, values[first]))
    assert (await learner(harness.pool))["onboarding_step"] == second
    await tap(harness, onb(second, values[second]))
    row = await learner(harness.pool)
    assert (row["onboarding_step"], row["zone"], row["local_time"]) == ("done", "Europe/Moscow", time(9, 0))


@pytest.mark.parametrize(
    "zone, hhmm, boundary",
    [
        ("Europe/Moscow", "0900", datetime(2026, 12, 8, 6, 0, tzinfo=UTC)),  # same time tomorrow: 24 h
        ("Europe/Berlin", "1930", datetime(2026, 12, 7, 18, 30, tzinfo=UTC)),  # tonight, 12.5 h away
        ("Europe/Berlin", "1830", datetime(2026, 12, 7, 17, 30, tzinfo=UTC)),  # tonight, 11.5 h away
        ("Europe/Berlin", "1300", datetime(2026, 12, 7, 12, 0, tzinfo=UTC)),  # today, exactly 6 h away
        ("Europe/Berlin", "1230", datetime(2026, 12, 8, 11, 30, tzinfo=UTC)),  # today's is 5.5 h away: 29.5 h
    ],
)
async def test_the_time_ends_onboarding_with_the_first_boundary_6_to_30_hours_away(harness, zone, hhmm, boundary):
    await at_step(harness, "time", zone=zone, nb=finished_day_1(harness))
    calls = await tap(harness, onb("time", hhmm))
    local = time(int(hhmm[:2]), int(hhmm[2:]))
    row = await learner(harness.pool)
    assert (row["onboarding_step"], row["zone"], row["local_time"]) == ("done", zone, local)
    assert row["next_boundary_at"] == boundary
    assert timedelta(hours=6) <= boundary - T0 <= timedelta(hours=30)  # day 1 lasts 6 to 30 hours
    sent = [m.text for m in calls if isinstance(m, SendMessage)]
    assert sent[0] == texts_ru.ONB_DONE.format(time=local.strftime("%H:%M"))
    assert More().pack() in harness.last(UID).buttons and row["day_card_day"] == 1  # day 1's card follows
    assert await events(harness.pool, "onboarding_step") == [{"step": "done"}]


async def test_no_day_card_while_day_1_is_unfinished(harness):
    await at_step(harness, "time", zone="Europe/Moscow")  # make_learner's notebook: day 1, nothing served yet
    calls = await tap(harness, onb("time", "0900"))
    nb = await notebook(harness.pool)
    card = rule_card_screen(harness.content.themes[nb.first_theme]).text
    sent = [m for m in calls if isinstance(m, SendMessage)]
    assert [m.text for m in sent[:2]] == [texts_ru.ONB_DONE.format(time="09:00"), card]  # the first session follows
    assert len(sent) == 3 and More().pack() not in [data for _, data in keyboard(sent)]


@pytest.mark.parametrize("command", ["/start", "/today"])
async def test_a_learner_back_at_any_setup_step_gets_that_step_and_no_question(harness, command):
    await harness.say(UID, "/start")
    walk = [  # the declared path; each tap's step
        (None, "greeting"),
        (onb("greeting", "go"), "language"),
        (onb("language", "en"), "interests"),
        (onb("interests", "general"), "interests"),
        (onb("interests", "done"), "level"),
        (onb("level", "know"), "declared"),
        (onb("declared", "B1"), "declared"),  # the test offer
    ]
    for data, step in walk:
        if data is not None:
            await tap(harness, data)
        shown = harness.last(UID)
        await harness.say(UID, command)
        again = harness.last(UID)
        assert again.message_id != shown.message_id and (again.text, again.buttons) == (shown.text, shown.buttons)
        assert (await learner(harness.pool))["onboarding_step"] == step
    assert (await served(harness.pool), answer_buttons(harness)) == ([], [])
    await harness.tap(UID, onb("check", "0"), message_id=shown.message_id)
    await first_three(harness)
    for data, step in ((None, "questions"), (onb("questions", "3"), "time"), (onb("time", "0900"), "zone")):
        if data is not None:
            await tap(harness, data)
        shown = harness.last(UID)
        await harness.say(UID, command)
        again = harness.last(UID)
        assert again.message_id != shown.message_id and (again.text, again.buttons) == (shown.text, shown.buttons)
        assert (await learner(harness.pool))["setup_step"] == step


@pytest.mark.parametrize("command", ["/start", "/today"])
async def test_a_learner_back_during_the_placement_gets_its_menu_and_no_question(harness, command):
    await to_level(harness)
    await tap(harness, onb("level", "unsure"))
    await harness.say(UID, command)
    assert all(Plc.unpack(b).q == 0 for b in harness.last(UID).buttons)  # the resume menu
    assert (await learner(harness.pool))["onboarding_step"] == "placement"
    assert await served(harness.pool) == []


@pytest.mark.parametrize("step", ["questions", "zone", "time"])
async def test_old_taps_during_the_setup_change_nothing(harness, step):
    serial = await old_first_session(harness, step, answered=False)  # a question his old first session left open
    await harness.say(UID, "/today")
    screen = harness.last(UID)
    assert (screen.buttons[0].startswith("o:"), answer_buttons(harness)) == (True, [])  # his step, not the question
    nb = notebook_to_json(await notebook(harness.pool))
    calls = len(await fetch(harness.pool, f"select x.seq from coach.engine_call x {JOIN}"))
    right = await right_option(harness, serial)
    for data in (Ans(s=serial, o=right).pack(), Ans(s=serial, o=9).pack(), More().pack()):
        tapped = await harness.tap(UID, data, message_id=screen.message_id)
        assert toast(tapped) == texts_ru.TOAST_OLD_BUTTON
        assert not [m for m in tapped if isinstance(m, SendMessage | EditMessageText)]
    for data in (Next().pack(), Later().pack()):  # his step's screen again
        await harness.tap(UID, data, message_id=screen.message_id)
        again = harness.last(UID)
        assert again.message_id != screen.message_id and (again.text, again.buttons) == (screen.text, screen.buttons)
        screen = again
    assert notebook_to_json(await notebook(harness.pool)) == nb
    assert len(await fetch(harness.pool, f"select x.seq from coach.engine_call x {JOIN}")) == calls
    assert (await served(harness.pool), answer_buttons(harness)) == ([(serial, "main", False)], [])
    assert (await learner(harness.pool))["onboarding_step"] == step


async def test_the_fast_start_is_offered_after_the_first_questions_too(harness):
    await level_path(harness, "beginner")
    await first_three(harness)
    await settle(harness, questions="1")  # with the fast start
    assert await engine_calls(harness.pool, "set_questions") == [{"n": 1, "fast_start": True}]
    nb = await notebook(harness.pool)
    day_2, _ = begin_day(nb, harness.content.tmap)
    assert (nb.today.main_slots, day_2.today.main_slots) == (3, 3)  # §7: 3 a day for the first week


@pytest.mark.parametrize("answered", [False, True])
async def test_a_learner_at_the_old_first_session_step_finishes_the_setup_then_goes_on(harness, answered):
    serial = await old_first_session(harness, "first_session", answered=answered)
    await make_learner(harness.pool, harness.content, tg_user_id=2002)  # done: the migration leaves him be
    async with harness.pool.connection() as conn:
        await conn.execute(SETUP_FIRST.read_text(encoding="utf-8"))
        steps = await (
            await conn.execute("select tg_user_id, onboarding_step from coach.learner order by 1")
        ).fetchall()
    assert [(r["tg_user_id"], r["onboarding_step"]) for r in steps] == [(UID, "questions"), (2002, "done")]
    await harness.say(UID, "/today")
    assert harness.last(UID).buttons == QUESTIONS and answer_buttons(harness) == []
    calls = await settle(harness)
    sent = [m for m in calls if isinstance(m, SendMessage)]
    assert sent[0].text == texts_ru.ONB_DONE.format(time="09:00")
    shown, open_serial = open_question(harness)
    assert shown == harness.last(UID).message_id
    if answered:  # the next question
        assert open_serial != serial
        assert await served(harness.pool) == [(serial, "main", True), (open_serial, "main", False)]
    else:  # the one he left open, under its rule card again
        nb = await notebook(harness.pool)
        card = rule_card_screen(harness.content.themes[nb.first_theme]).text
        assert open_serial == serial and [m.text for m in sent[1:2]] == [card]
        assert await served(harness.pool) == [(serial, "main", False)]
    assert (await learner(harness.pool))["onboarding_step"] == "done"


@pytest.mark.parametrize("taps", [[onb("greeting", "go")], [onb("greeting", "go"), onb("language", "en")]])
async def test_the_follow_up_button_shows_his_step_again(harness, taps):
    await harness.say(UID, "/start")
    for data in taps:
        await tap(harness, data)
    step = harness.last(UID)
    await tap(harness, Misc(k="cont", v="1").pack())  # the button of the 24-hour follow-up (§7)
    again = harness.last(UID)
    assert again.message_id != step.message_id and (again.text, again.buttons) == (step.text, step.buttons)


async def add_unknown_column(pool, *tables):
    """The column zz_future on each of ``tables`` of schema coach, as a migration of a newer version adds one."""
    async with pool.connection() as conn:
        for table in tables:
            await conn.execute(
                sql.SQL("alter table {} add column zz_future text").format(sql.Identifier("coach", table))
            )


async def test_a_column_the_code_does_not_know_on_the_learner_changes_nothing_from_start_to_an_answer(harness):
    # A push applies its migrations minutes before its code starts, and a deploy that fails keeps the old code on them.
    await add_unknown_column(harness.pool, "learner")
    await level_path(harness, "beginner")  # /start, then a tap for each step
    await settle(harness)
    await answer_right(harness)
    assert await served(harness.pool) == [(1, "main", True)]
    row = await learner(harness.pool)
    assert (row["onboarding_step"], row["zz_future"]) == ("done", None)


async def test_a_column_the_code_does_not_know_on_every_table_changes_nothing_through_two_days(harness):
    async with harness.pool.connection() as conn:
        found = await (
            await conn.execute(
                "select table_name from information_schema.tables"
                " where table_schema = 'coach' and table_type = 'BASE TABLE'"
            )
        ).fetchall()
    tables = [r["table_name"] for r in found]
    assert {"learner", "notebook", "placement_run", "sent", "outbox"} <= set(tables)
    await add_unknown_column(harness.pool, *tables)
    await level_path(harness, "test")  # the placement too
    await settle(harness)
    await answer_right(harness)
    harness.clock.set((await learner(harness.pool))["next_boundary_at"])
    assert (await harness.tick()).questions == 1  # the worker, then the outbox
    assert await harness.drain() == 1
    await answer_right(harness)
    assert [answered for _, _, answered in await served(harness.pool)] == [True, True]


@pytest.mark.parametrize(
    "text, via",
    [
        ("/start", "direct"),
        ("/start ref_anya0001", "invite"),
        ("/start ref_nobody01", "link"),  # a code nobody holds
        ("/start summer_campaign", "link"),
        ("/start from_Ivan Petrov", "link"),  # not a place as the founder names one
    ],
)
async def test_the_signup_says_how_he_came_and_nothing_of_the_link_or_the_inviter(harness, text, via):
    await make_learner(harness.pool, harness.content, tg_user_id=UID + 1, invite_code="anya0001")
    await harness.say(UID, text)
    assert await events(harness.pool, "signup") == [{"language_code": "ru", "via": via, "source": None}]
    await harness.say(UID, "/start summer_campaign")  # no second signup
    assert len(await events(harness.pool, "signup")) == 1


async def test_a_link_of_the_founder_s_names_the_place_he_put_it_in(harness):
    await harness.say(UID, "/start from_tiktok_1")
    assert await events(harness.pool, "signup") == [{"language_code": "ru", "via": "link", "source": "tiktok_1"}]
    assert harness.last(UID).text == texts_ru.ONB_GREETING
