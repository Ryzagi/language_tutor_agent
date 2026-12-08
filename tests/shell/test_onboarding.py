import html
from dataclasses import replace
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from aiogram.methods import AnswerCallbackQuery, EditMessageText, SendMessage

from coach.content.model import INTERESTS
from coach.engine.codec import notebook_from_json, notebook_to_json
from coach.engine.levels import Level
from coach.engine.schedule import zone_ok
from coach.engine.session import begin_day, new_notebook
from coach.flow import daily
from coach.render import texts_ru
from coach.render.callbacks import Ans, Misc, More, Next, Onb, Plc
from coach.render.exercise import rule_card_screen
from coach.store.content import get_exercise
from coach.store.learners import learner_tx
from tests.shell.conftest import T0, make_learner

UID = 1001


def onb(k, v):
    return Onb(k=k, v=v).pack()


QUESTIONS = [onb("questions", n) for n in ("1", "3", "5", "10")]  # §7 step 6


def label(interest):
    return getattr(texts_ru, f"INTEREST_{interest.upper()}")


def toast(calls):
    return next(m.text for m in calls if isinstance(m, AnswerCallbackQuery))


def keyboard(calls):
    """(text, callback data) of each button of the last message sent or edited in ``calls``."""
    m = [m for m in calls if isinstance(m, SendMessage | EditMessageText)][-1]
    return [(b.text, b.callback_data) for row in m.reply_markup.inline_keyboard for b in row]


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


async def to_level(h):
    await h.say(UID, "/start")
    for data in (onb("greeting", "go"), onb("interests", "general"), onb("interests", "done")):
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


async def answer_right(h):
    """Answer his open question right; returns the message id and the data tapped."""
    message_id, serial = open_question(h)
    rows = await fetch(h.pool, f"select x.exercise_id from coach.sent x {JOIN} and x.serial = %s", serial)
    async with h.pool.connection() as conn:
        exercise = await get_exercise(conn, rows[0]["exercise_id"])
    data = Ans(s=serial, o=next(i for i, o in enumerate(exercise.options) if o.right)).pack()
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


async def test_the_greeting_then_interests_toggled_in_place_at_least_one(harness):
    await harness.say(UID, "/start")
    greeting = harness.last(UID)
    assert (greeting.text, greeting.buttons) == (texts_ru.ONB_GREETING, [onb("greeting", "go")])
    row = await learner(harness.pool)
    assert (row["onboarding_step"], row["onboarding_at"]) == ("greeting", T0)
    assert len(await events(harness.pool, "signup")) == 1
    await tap(harness, onb("greeting", "go"))
    message_id = harness.last(UID).message_id
    assert toast(await tap(harness, onb("interests", "done"))) == texts_ru.TOAST_PICK_INTEREST
    for name in ("tech", "lol", "medicine", "lol"):
        calls = await tap(harness, onb("interests", name))
    assert harness.last(UID).message_id == message_id and len(harness.chat(UID)) == 2  # edited in place
    picked = {"medicine", "tech"}
    assert keyboard(calls) == [
        (texts_ru.ONB_PICKED.format(label=label(n)) if n in picked else label(n), onb("interests", n))
        for n in INTERESTS
    ] + [
        (texts_ru.INTEREST_CUSTOM, onb("interests", "custom")),
        (texts_ru.ONB_INTERESTS_DONE, onb("interests", "done")),
    ]
    assert (await learner(harness.pool))["interests"] == ["medicine", "tech"]  # INTERESTS order, not tap order
    await tap(harness, onb("interests", "done"))
    assert harness.last(UID).buttons == [onb("level", v) for v in ("beginner", "know", "unsure")]
    assert await events(harness.pool, "onboarding_step") == [{"step": "interests"}, {"step": "level"}]


async def test_a_custom_interest_is_kept_to_40_characters_and_escaped(harness):
    await harness.say(UID, "/start")
    await tap(harness, onb("greeting", "go"))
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
async def test_a_level_without_the_test_creates_the_notebook_and_starts_the_first_session(harness, taps, level):
    await to_level(harness)
    for k, v in taps:
        message_id = harness.last(UID).message_id
        calls = await harness.tap(UID, onb(k, v), message_id=message_id)
    nb = await notebook(harness.pool)
    assert (nb.level, await engine_calls(harness.pool, "new_notebook")) == (level, [{"level": int(level), "marks": {}}])
    result = texts_ru.ONB_RESULT_BEGINNER if level is Level.A0 else texts_ru.ONB_RESULT_DECLARED.format(level="B1")
    sent = [m for m in calls if isinstance(m, SendMessage)]
    card = rule_card_screen(harness.content.themes[nb.first_theme]).text
    assert [m.text for m in sent[:2]] == [result, card]  # §7 step 5: the first exercise under the rule card
    assert any(data.startswith("a:") for _, data in keyboard(sent[2:3]))
    row = await learner(harness.pool)
    assert (row["onboarding_step"], row["declared_level"]) == ("first_session", None if level is Level.A0 else 3)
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
    assert offer.text == texts_ru.ONB_CHECK_OFFER.format(level="B1")
    assert offer.buttons == [onb("check", "1"), onb("check", "0")]
    assert (await learner(harness.pool))["declared_level"] == 3


async def test_the_know_button_names_the_levels_its_picker_offers(harness):
    await harness.say(UID, "/start")
    for data in (onb("greeting", "go"), onb("interests", "general")):
        await tap(harness, data)
    labels = {data: text for text, data in keyboard(await tap(harness, onb("interests", "done")))}
    assert labels[onb("level", "know")] == texts_ru.LEVEL_KNOW
    await tap(harness, onb("level", "know"))
    offered = [Onb.unpack(data).v for data in harness.last(UID).buttons]
    assert texts_ru.LEVEL_KNOW.endswith(f"({offered[0]}–{offered[-1]})")  # A1–C1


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
    assert (await learner(harness.pool))["onboarding_step"] == "first_session"
    assert open_question(harness)


async def test_the_first_session_is_three_questions_then_questions_a_day_not_the_day_card(harness):
    await to_level(harness)
    await tap(harness, onb("level", "beginner"))
    nb = await notebook(harness.pool)
    card = rule_card_screen(harness.content.themes[nb.first_theme]).text
    for n in range(3):  # §7 step 5
        message_id, data = await answer_right(harness)
        if n < 2:
            await harness.tap(UID, Next().pack(), message_id=message_id)
    shown = harness.last(UID)
    assert shown.buttons == QUESTIONS
    assert all(getattr(texts_ru, f"PACE_{n}") in shown.text for n in (1, 3, 5, 10))
    sent = await fetch(harness.pool, f"select x.purpose from coach.sent x {JOIN}")
    assert [r["purpose"] for r in sent] == ["main"] * 3
    assert sum(s.text == card for s in harness.chat(UID)) == 1
    again = await harness.tap(UID, data, message_id=message_id)  # the last answer, redelivered
    assert toast(again) == texts_ru.TOAST_ALREADY_ANSWERED
    await harness.tap(UID, Next().pack(), message_id=message_id)  # Next on the last explanation: his step again
    assert harness.last(UID).buttons == QUESTIONS
    row = await learner(harness.pool)
    assert (row["onboarding_step"], row["day_card_day"]) == ("questions", 0)
    assert not any(More().pack() in s.buttons for s in harness.chat(UID))  # no day card before onboarding is done


async def test_a_first_session_whose_last_slot_found_no_exercise_moves_on_to_questions_a_day(harness):
    nb = new_notebook(Level.B1, harness.content.tmap)
    nb = replace(nb, today=replace(nb.today, served_main=3, answered=2, skipped=1))  # the stock had none for the 3rd
    await at_step(harness, "first_session", nb=nb)
    assert harness.last(UID).buttons == QUESTIONS
    assert (await learner(harness.pool))["onboarding_step"] == "questions"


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
    await harness.say(UID, "/start")
    await tap(harness, onb("greeting", "go"))
    await tap(harness, onb("interests", "lol"))
    first = harness.last(UID)
    calls = await harness.say(UID, command)
    again = harness.last(UID)
    assert again.message_id != first.message_id and again.buttons == first.buttons
    assert (texts_ru.ONB_PICKED.format(label=texts_ru.INTEREST_LOL), onb("interests", "lol")) in keyboard(calls)
    row = await learner(harness.pool)
    assert (row["onboarding_step"], row["interests"]) == ("interests", ["lol"])
    assert len(await events(harness.pool, "signup")) == 1


async def test_a_tap_for_a_passed_step_is_the_old_button_toast(harness):
    await to_level(harness)
    greeting, interests = harness.chat(UID)[:2]
    for message, data in [
        (greeting, onb("greeting", "go")),
        (interests, onb("interests", "tech")),
        (interests, onb("interests", "done")),
    ]:
        calls = await harness.tap(UID, data, message_id=message.message_id)
        assert toast(calls) == texts_ru.TOAST_OLD_BUTTON
        assert not [m for m in calls if isinstance(m, SendMessage | EditMessageText)]
    row = await learner(harness.pool)
    assert (row["onboarding_step"], row["interests"]) == ("level", ["general"])


async def test_the_questions_screen_shows_the_pace_and_recommends_three_and_five(harness):
    calls = await at_step(harness, "questions")  # §7 step 6, §16: the pace per option, 3 or 5 recommended
    assert keyboard(calls) == [
        (
            texts_ru.QUESTIONS_BUTTON_RECOMMENDED.format(n=n)
            if n in ("3", "5")
            else texts_ru.QUESTIONS_BUTTON.format(n=n),
            onb("questions", n),
        )
        for n in ("1", "3", "5", "10")
    ]
    assert all(getattr(texts_ru, f"PACE_{n}") in harness.last(UID).text for n in (1, 3, 5, 10))


ZONES_P1 = [  # by UTC offset; page 1
    "America/New_York",
    "Europe/London",
    "Europe/Berlin",
    "Europe/Riga",
    "Asia/Jerusalem",
    "Europe/Moscow",
    "Europe/Istanbul",
    "Asia/Tbilisi",
]
ZONES_P2 = [
    "Asia/Yerevan",
    "Asia/Dubai",
    "Europe/Samara",
    "Asia/Yekaterinburg",
    "Asia/Almaty",
    "Asia/Novosibirsk",
    "Asia/Irkutsk",
    "Asia/Vladivostok",
]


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
    assert (await learner(harness.pool))["onboarding_step"] == "zone"
    assert harness.last(UID).buttons == [onb("zone", z) for z in ZONES_P1] + [onb("zone", "p2")]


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


async def test_the_zones_show_their_local_time_on_two_pages(harness):
    assert all(zone_ok(z) for z in ZONES_P1 + ZONES_P2)
    calls = await at_step(harness, "zone")
    assert keyboard(calls) == [zone_button(z) for z in ZONES_P1] + [(texts_ru.ZONE_MORE, onb("zone", "p2"))]
    message_id = harness.last(UID).message_id
    calls = await tap(harness, onb("zone", "p2"))
    assert harness.last(UID).message_id == message_id  # the page turns in place
    assert keyboard(calls) == [zone_button(z) for z in ZONES_P2] + [(texts_ru.ZONE_BACK, onb("zone", "p1"))]
    for forged in ("Europe/Paris", "Mars/Olympus"):  # a real zone outside the list is refused too
        assert toast(await tap(harness, onb("zone", forged))) == texts_ru.TOAST_OLD_BUTTON
    await tap(harness, onb("zone", "Europe/Moscow"))
    shown = harness.last(UID)
    assert shown.text == texts_ru.ONB_TIME.format(time="09:00")  # T0 is 09:00 in Moscow
    assert shown.buttons == [onb("time", "0900"), onb("time", "grid")]
    row = await learner(harness.pool)
    assert (row["zone"], row["onboarding_step"], row["next_boundary_at"]) == ("Europe/Moscow", "time", None)


async def test_another_time_is_a_grid_of_half_hours(harness):
    await at_step(harness, "time", zone="Europe/Moscow")
    message_id = harness.last(UID).message_id
    await tap(harness, onb("time", "grid"))
    shown = harness.last(UID)
    assert shown.message_id == message_id
    assert shown.buttons == [onb("time", f"{h:02d}{m:02d}") for h in range(24) for m in (0, 30)]
    assert toast(await tap(harness, onb("time", "2400"))) == texts_ru.TOAST_OLD_BUTTON
    assert (await learner(harness.pool))["onboarding_step"] == "time"


@pytest.mark.parametrize(
    "zone, hhmm, boundary",
    [
        ("Europe/Moscow", "0900", datetime(2026, 12, 8, 6, 0, tzinfo=UTC)),  # same time tomorrow: 24 h
        ("Europe/Berlin", "1930", datetime(2026, 12, 7, 18, 30, tzinfo=UTC)),  # tonight, 12.5 h away
        ("Europe/Berlin", "1830", datetime(2026, 12, 8, 17, 30, tzinfo=UTC)),  # tonight is 11.5 h away: 35.5 h
    ],
)
async def test_the_time_ends_onboarding_with_the_first_boundary_12_to_36_hours_away(harness, zone, hhmm, boundary):
    await at_step(harness, "time", zone=zone, nb=finished_day_1(harness))
    calls = await tap(harness, onb("time", hhmm))
    local = time(int(hhmm[:2]), int(hhmm[2:]))
    row = await learner(harness.pool)
    assert (row["onboarding_step"], row["zone"], row["local_time"]) == ("done", zone, local)
    assert row["next_boundary_at"] == boundary
    assert timedelta(hours=12) <= boundary - T0 <= timedelta(hours=36)  # day 1 lasts 12 to 36 hours
    sent = [m.text for m in calls if isinstance(m, SendMessage)]
    assert sent[0] == texts_ru.ONB_DONE.format(time=local.strftime("%H:%M"))
    assert More().pack() in harness.last(UID).buttons and row["day_card_day"] == 1  # day 1's card follows
    assert await events(harness.pool, "onboarding_step") == [{"step": "done"}]


async def test_no_day_card_while_day_1_is_unfinished(harness):
    await at_step(harness, "time", zone="Europe/Moscow")  # make_learner's notebook: day 1, nothing served yet
    calls = await tap(harness, onb("time", "0900"))
    assert [m.text for m in calls if isinstance(m, SendMessage)] == [texts_ru.ONB_DONE.format(time="09:00")]


async def test_the_follow_up_button_shows_his_step_again(harness):
    await harness.say(UID, "/start")
    await tap(harness, onb("greeting", "go"))
    interests = harness.last(UID)
    await tap(harness, Misc(k="cont", v="1").pack())  # the button of the 24-hour follow-up (§7)
    again = harness.last(UID)
    assert again.message_id != interests.message_id and again.buttons == interests.buttons
