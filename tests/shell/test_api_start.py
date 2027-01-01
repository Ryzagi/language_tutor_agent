"""The start in the phone app: a new learner without Telegram, the steps in any order until he has his notebook, the
level test, and one who began in the bot."""

from datetime import timedelta
from typing import Any

import pytest

from coach.content.model import INTERESTS
from coach.engine.levels import Level
from coach.render import texts_en, texts_ru
from coach.render.callbacks import Onb, Plc
from coach.store.learners import by_id_tx
from tests.shell.conftest import T0, make_learner
from tests.shell.courses import load_courses
from tests.shell.phone import App, bare

UID = 1001


async def fetch(harness: Any, query: str, *params: Any) -> list[Any]:
    async with harness.pool.connection() as conn:
        return await (await conn.execute(query, params)).fetchall()


async def learner(harness: Any) -> dict[str, Any]:
    [row] = await fetch(harness, "select * from coach.learner")
    return row


async def events(harness: Any, *kinds: str) -> list[Any]:
    query = "select kind, data from coach.event where kind = any(%s) order by id"
    return [(row["kind"], row["data"]) for row in await fetch(harness, query, list(kinds))]


async def test_a_new_learner_has_no_telegram_and_starts_at_the_language(harness):
    home = await App(harness).phone().sign_up(ui="en", zone="Asia/Tbilisi")
    row = await learner(harness)
    assert (row["tg_user_id"], row["chat_id"], row["language_code"], row["zone"]) == (None, None, "en", "Asia/Tbilisi")
    assert (row["onboarding_step"], row["onboarding_at"], row["created_at"]) == ("language", T0, T0)
    assert await events(harness, "signup", "onboarding_step") == [
        ("signup", {"via": "app", "source": None, "language_code": "en"}),
        ("onboarding_step", {"step": "language"}),
    ]
    assert home["step"] == "language" and home["me"] is home["today"] is None
    assert home["learning"] == home["cards"] == [] and home["words_due"] == 0
    start = home["start"]
    assert start["language"] is None and start["picked"] == [] and start["test"] == 10
    assert [each["code"] for each in start["languages"] if each["ready"]] == ["en"]
    assert {each["name"] for each in start["languages"]} == {"English", "Español", "Deutsch", "Français", "中文"}
    assert [each["id"] for each in start["interests"]] == list(INTERESTS)
    assert [each["id"] for each in start["interests"] if each["game"]] == ["lol", "overwatch", "marvel_rivals"]
    assert start["levels"] == [{"code": code, "label": code} for code in ("A1", "A2", "B1", "B2", "C1")]


@pytest.mark.parametrize("zone", ["Mars/Olympus", "europe/moscow", "UTC\x00"])
async def test_a_zone_nobody_knows_is_not_kept_and_the_assumed_one_stands_in(harness, zone):
    phone = App(harness).phone()
    await phone.sign_up(zone=zone)
    assert (await learner(harness))["zone"] is None
    await phone.put("/start/language", {"language": "en"})
    await phone.put("/start/interests", {"interests": ["general"]})
    assert (await phone.post("/start/level", {"level": "zero"}))["me"]["zone"] == "Europe/Moscow"


async def test_his_first_time_is_the_clock_he_began_at_in_his_own_zone(harness):
    phone = App(harness).phone()
    harness.clock.set(T0 + timedelta(hours=5, minutes=20))  # 11:20 in UTC
    await phone.sign_up(zone="America/New_York")
    await phone.put("/start/language", {"language": "en"})
    await phone.put("/start/interests", {"interests": ["general"]})
    home = await phone.post("/start/level", {"level": "zero"})
    assert (home["me"]["time"], home["me"]["zone"]) == ("09:00", "America/New_York")  # 06:20 there: not before nine
    assert home["today"]["next_at"] == "2026-12-08T09:00:00-05:00"


async def test_from_the_language_to_the_first_question(harness):
    phone = App(harness).phone()
    await phone.sign_up()
    home = await phone.put("/start/language", {"language": "en"})
    assert (home["step"], home["start"]["language"]) == ("interests", "en")
    home = await phone.put("/start/interests", {"interests": ["tech", "lol", "general", "lol"]})
    assert (home["step"], home["start"]["picked"]) == ("level", ["general", "lol", "tech"])
    home = await phone.post("/start/level", {"level": "B1"})
    assert home["step"] == "done" and home["start"] is None and not home["today"]["settings_due"]
    assert (home["me"]["level"], home["me"]["interests"], home["me"]["guest"]) == (
        "B1",
        ["general", "lol", "tech"],
        True,
    )
    assert [theme["id"][:2] for theme in home["learning"]] == ["b1"]
    row = await learner(harness)
    assert (row["declared_level"], row["setup_step"], row["notified_day"]) == (int(Level.B1), "first", 1)
    assert [data["step"] for _, data in await events(harness, "onboarding_step")] == [
        "language",
        "interests",
        "level",
        "done",
    ]
    assert [row["name"] for row in await fetch(harness, "select name from coach.engine_call order by seq")] == [
        "new_notebook",
        "next_request",
    ]  # his first question is reserved
    harness.clock.advance(timedelta(minutes=1))
    question = await phone.next()
    assert question["serial"] == 1 and question["card"] is not None
    assert not await fetch(harness, "select 1 from coach.outbox")


async def test_the_steps_may_be_taken_again_until_he_has_a_notebook(harness):
    phone = App(harness).phone()
    await phone.sign_up()
    await phone.put("/start/language", {"language": "en"})
    await phone.put("/start/interests", {"interests": ["lol"]})
    await phone.post("/test")
    assert (await phone.get("/home"))["step"] == "test"
    home = await phone.put("/start/interests", {"interests": ["travel"]})
    assert (home["step"], home["start"]["picked"]) == ("level", ["travel"])
    home = await phone.put("/start/language", {"language": "en"})
    assert (home["step"], home["start"]["picked"]) == ("interests", ["travel"])
    test = (await phone.post("/test"))["test"]  # the one he began goes on, from any step behind the interests
    assert (test["run"], test["n"]) == (1, 1) and (await phone.get("/home"))["step"] == "test"
    home = await phone.post("/start/level", {"level": "zero"})
    assert home["step"] == "done" and home["me"]["level"] == "A0"
    [run] = await fetch(harness, "select finished_at, result_level from coach.placement_run")
    assert run["finished_at"] is not None and run["result_level"] is None  # left half way: dropped
    await phone.post("/test/answer", {"run": 1, "n": 1, "option": 0}, status=409)
    for method, path, said in (
        ("PUT", "/start/language", {"language": "en"}),
        ("PUT", "/start/interests", {"interests": ["tech"]}),
        ("POST", "/start/level", {"level": "C1"}),
    ):
        home = await phone.ask(method, path, said)
        assert home["step"] == "done" and (home["me"]["level"], home["me"]["interests"]) == ("A0", ["travel"])


async def test_a_step_before_its_turn_and_a_choice_that_is_not_offered_are_refused(harness):
    phone = App(harness).phone()
    await phone.sign_up()
    assert await phone.put("/start/interests", {"interests": ["lol"]}, status=409) == {"error": "start"}
    assert await phone.post("/start/level", {"level": "zero"}, status=409) == {"error": "start"}
    assert await phone.post("/test", status=409) == {"error": "start"}
    assert await phone.put("/start/language", {"language": "xx"}, status=400) == {"error": "bad"}
    await phone.put("/start/language", {"language": "en"})
    for path in ("/start/level", "/test"):
        await phone.post(path, {"level": "zero"} if path == "/start/level" else {}, status=409)
    for interests in ([], ["custom"], ["lol", "chess"], ["done"], "lol"):
        assert await phone.put("/start/interests", {"interests": interests}, status=400) == {"error": "bad"}
    assert (await phone.get("/home"))["step"] == "interests" and (await learner(harness))["interests"] == []
    await phone.put("/start/interests", {"interests": ["lol"]})
    for level in ("C2", "A0", "beginner", "a1", ""):
        assert await phone.post("/start/level", {"level": level}, status=400) == {"error": "bad"}
    for path in ("/next", "/more", "/later", "/questions/1/answer", "/act", "/words/1"):
        said = {"option": 0} if "answer" in path else {"act": "h"} if path == "/act" else {}
        said = {"due_day": 1, "known": True} if "words" in path else said
        assert await phone.post(path, said, status=409) == {"error": "start"}
    for path in ("/plan", "/words", "/words/due", "/themes/a0-to-be/rule"):
        assert await phone.get(path, status=409) == {"error": "start"}
    assert await phone.patch({"sound": False}, status=409) == {"error": "start"}


async def test_a_language_coming_soon_is_told_so_and_his_wish_is_noted(harness):
    phone = App(harness).phone()
    await phone.sign_up()
    told = texts_ru.TOAST_LANGUAGE_SOON.partition("{")[0]
    refused = await phone.put("/start/language", {"language": "de"}, status=400)
    assert refused["error"] == "soon" and refused["text"].startswith(told)
    await phone.put("/start/language", {"language": "en"})
    await phone.put("/start/interests", {"interests": ["lol"]})
    await phone.put("/start/language", {"language": "fr"}, status=400)
    home = await phone.get("/home")
    assert (home["step"], home["start"]["language"]) == ("level", "en")  # he stays where he was
    assert await events(harness, "language_wanted") == [("language_wanted", {"lang": lang}) for lang in ("de", "fr")]


async def test_another_language_leaves_the_test_and_the_level_of_the_first_behind(harness):
    await load_courses(harness.pool, T0, "es", "zh")
    phone = App(harness).phone()
    await phone.sign_up(ui="en")
    await phone.put("/start/language", {"language": "en"})
    await phone.put("/start/interests", {"interests": ["lol"]})
    await phone.post("/test")
    home = await phone.put("/start/language", {"language": "zh"})
    still_open = "select 1 from coach.placement_run where finished_at is null"
    assert home["start"]["language"] == "zh" and not await fetch(harness, still_open)
    assert home["start"]["levels"] == [{"code": "A1", "label": "HSK 2"}]
    await phone.put("/start/interests", {"interests": ["lol"]})
    test = (await phone.post("/test"))["test"]
    assert test["of"] == 4 and test["reading"] and test["options"][0]["reading"] and test["reading_open"]
    home = await phone.post("/start/level", {"level": "A1"})
    assert (home["me"]["course"], home["me"]["course_name"], home["me"]["level"]) == ("zh", "Chinese", "HSK 2")
    question = await phone.next()
    assert question["lang"] == "zh" and question["reading"] and question["options"][0]["reading"]
    answered = await phone.answer(question)
    assert answered["full_reading"] and answered["theme"]["title"].startswith("Theme zh-")


# ---- the level test


async def begun(harness: Any, **sign_up: Any) -> tuple[Any, Any]:
    """A phone at the first question of his level test."""
    phone = App(harness).phone()
    await phone.sign_up(**sign_up)
    await phone.put("/start/language", {"language": "en"})
    await phone.put("/start/interests", {"interests": ["general"]})
    return phone, (await phone.post("/test"))["test"]


@pytest.mark.parametrize(("ui", "t"), [("ru", texts_ru), ("en", texts_en)])
async def test_the_level_test_to_its_result(harness, ui, t):
    phone, test = await begun(harness, ui=ui)
    assert (await phone.get("/home"))["step"] == "test"
    for n in range(1, 11):
        assert (test["n"], test["of"], len(test["options"])) == (n, 10, 4)
        answer = await phone.post("/test/answer", {"run": test["run"], "n": n, "option": None if n == 2 else n % 2})
        test = answer["test"]
    result = answer["result"]
    home = await phone.get("/home")
    assert home["step"] == "done" and home["me"]["level"] == result["level"]
    text = result["text"]
    named, _, below = t.PLACEMENT_RESULT.format(level=result["level"]).partition("\n")
    assert named not in text and text.startswith(below) and t.ONB_FIRST_QUESTIONS in text
    assert t.PLACEMENT_MISSED_HEADER in text and "<blockquote expandable>" in text and "&lt;" in text
    [run] = await fetch(harness, "select * from coach.placement_run")
    assert run["result_level"] == int(Level[result["level"]]) and run["finished_at"] is not None
    again = await phone.post("/test/answer", {"run": run["id"], "n": 10, "option": 0})  # its answer was lost
    assert again["result"]["level"] == result["level"] and text.startswith(again["result"]["text"])
    assert (await phone.next())["serial"] == 1  # his first question had been reserved


async def test_an_answer_of_the_test_counts_once_and_only_to_the_open_question(harness):
    phone, test = await begun(harness)
    run = test["run"]
    assert await phone.post("/test/answer", {"run": run, "n": 1, "option": 4}, status=400) == {"error": "bad"}
    assert await phone.post("/test/answer", {"run": run, "n": 2, "option": 0}, status=409) == {"error": "old"}
    second = (await phone.post("/test/answer", {"run": run, "n": 1, "option": 0}))["test"]
    assert second["n"] == 2 and second["sentence"] != test["sentence"]
    assert (await phone.post("/test/answer", {"run": run, "n": 1, "option": 3}))["test"] == second
    assert (await phone.post("/test"))["test"] == second
    assert await phone.post("/test/answer", {"run": run + 1, "n": 2, "option": 0}, status=409) == {"error": "old"}
    [stored] = await fetch(harness, "select state from coach.placement_run")
    assert len(stored["state"]["answers"]) == 1


async def test_the_test_may_be_left_once_there_is_an_answer(harness):
    phone, test = await begun(harness)
    assert await phone.post("/test/leave", {"run": test["run"]}, status=409) == {"error": "old"}
    assert (await phone.get("/home"))["step"] == "test"
    for n in range(1, 4):
        await phone.post("/test/answer", {"run": test["run"], "n": n, "option": 0})
    result = (await phone.post("/test/leave", {"run": test["run"]}))["result"]
    home = await phone.get("/home")
    assert home["step"] == "done" and home["me"]["level"] == result["level"]
    waits = texts_ru.PROFILE_RETAKE_WAIT.format(date="07.03.2027")  # the next one, three months later
    assert await phone.post("/test", status=409) == {"error": "old", "text": bare(waits)}


@pytest.mark.parametrize("level", ["beginner", "B1"])
async def test_a_test_left_open_is_not_his_retake_once_he_has_a_notebook(harness, level):
    """The chat begins it, he goes back to his topics in the app, and the chat then asks for his level again."""

    async def tap(**choice: str) -> None:
        await harness.tap(UID, Onb(**choice).pack(), message_id=harness.last(UID).message_id)

    await harness.say(UID, "/start")
    for k, v in (
        ("greeting", "go"),
        ("language", "en"),
        ("interests", "tech"),
        ("interests", "done"),
        ("level", "unsure"),
    ):
        await tap(k=k, v=v)
    phone = await App(harness).phone_of((await learner(harness))["id"])
    first = (await phone.post("/test"))["test"]["run"]
    assert (await phone.put("/start/interests", {"interests": ["lol"]}))["step"] == "level"
    await harness.say(UID, "/start")
    if level == "beginner":
        await tap(k="level", v="beginner")
    else:
        await tap(k="level", v="know")
        await tap(k="declared", v=level)
        await tap(k="check", v="0")
    assert (await phone.get("/home"))["step"] == "done"
    test = (await phone.post("/test"))["test"]
    assert test["run"] != first and test["n"] == 1
    for n in range(1, 11):
        answer = await phone.post("/test/answer", {"run": test["run"], "n": n, "option": 0})
    assert answer["result"]["level"] == "C1"


async def test_a_course_without_a_test_offers_none(harness):
    await load_courses(harness.pool, T0, "es", placement=False)
    phone = App(harness).phone()
    await phone.sign_up()
    assert (await phone.put("/start/language", {"language": "es"}))["start"]["test"] == 0
    await phone.put("/start/interests", {"interests": ["general"]})
    assert await phone.post("/test", status=409) == {"error": "old"}


async def test_a_test_whose_questions_are_gone_says_so_and_lets_him_choose_again(harness):
    phone, test = await begun(harness)
    async with harness.pool.connection() as conn:
        await conn.execute("delete from coach.placement_item")
    refused = await phone.post("/test/answer", {"run": test["run"], "n": 1, "option": 0}, status=409)
    assert refused == {"error": "old", "text": bare(texts_ru.PLACEMENT_DROPPED)}
    home = await phone.get("/home")
    assert (home["step"], home["start"]["test"]) == ("level", 0)


# ---- one who began in the bot


async def test_a_language_that_lost_its_course_is_chosen_again(harness):
    await load_courses(harness.pool, T0, "es")
    phone = App(harness).phone()
    await phone.sign_up()
    await phone.put("/start/language", {"language": "es"})
    await phone.put("/start/interests", {"interests": ["general"]})
    await load_courses(harness.pool, T0)
    home = await phone.get("/home")
    assert (home["step"], home["start"]["language"]) == ("language", None)
    assert (await learner(harness))["onboarding_step"] == "level"  # to look is not to change it
    home = await phone.post("/start/level", {"level": "zero"})
    assert home["step"] == "language" and (await learner(harness))["onboarding_step"] == "language"
    assert (await phone.put("/start/language", {"language": "en"}))["step"] == "interests"


async def test_the_bot_s_start_goes_on_in_the_app_and_back(harness):
    await harness.say(UID, "/start")
    [row] = await fetch(harness, "select id from coach.learner")
    phone = await App(harness).phone_of(row["id"])
    home = await phone.get("/home")
    assert home["step"] == "language" and (await learner(harness))["onboarding_step"] == "greeting"
    assert (await phone.put("/start/language", {"language": "en"}))["step"] == "interests"
    screen = harness.last(UID).message_id
    await harness.say(UID, "/start")
    assert texts_ru.ONB_INTERESTS in harness.last(UID).text and harness.last(UID).message_id != screen
    await harness.tap(UID, Onb(k="interests", v="lol").pack(), message_id=harness.last(UID).message_id)
    assert (await phone.get("/home"))["start"]["picked"] == ["lol"]
    await phone.put("/start/interests", {"interests": ["lol", "tech"]})
    test = (await phone.post("/test"))["test"]
    await harness.say(UID, "/start")
    [go_on, *_] = harness.last(UID).buttons
    assert Plc.unpack(go_on).r == test["run"]
    await harness.tap(UID, Plc(r=test["run"], q=1, o=0).pack(), message_id=harness.last(UID).message_id)
    assert (await phone.post("/test"))["test"]["n"] == 2
    home = await phone.post("/start/level", {"level": "A2"})
    assert home["step"] == "done" and home["me"]["zone"] == "Europe/Moscow" and not home["me"]["guest"]


async def test_his_own_topic_is_kept_and_never_shown(harness):
    learner = await make_learner(
        harness.pool,
        harness.content,
        custom_interest="chess",
        interests=["general", "custom"],
        waiting_for="custom_interest",
    )
    phone = await App(harness).phone_of(learner.id)
    me = (await phone.get("/home"))["me"]
    assert me["interests"] == ["general"] and "custom" not in {each["id"] for each in me["interests_offered"]}
    me = (await phone.patch({"interests": ["tech", "lol"]}))["me"]
    assert me["interests"] == ["lol", "tech"]
    await phone.answer(await phone.next())
    async with by_id_tx(harness.pool, harness.contents, learner.id, harness.clock()) as tx:
        assert tx.learner.interests == ("lol", "tech", "custom") and tx.learner.custom_interest == "chess"
        assert tx.learner.waiting_for == "custom_interest"  # the chat still waits for what it asked him to type


@pytest.mark.parametrize("step", ["questions", "zone", "time"])
async def test_one_at_an_old_step_of_the_setup_is_through_the_start(harness, step):
    learner = await make_learner(harness.pool, harness.content)
    async with harness.pool.connection() as conn:
        await conn.execute(
            "update coach.learner set onboarding_step = %s, zone = null, local_time = null, next_boundary_at = null",
            (step,),
        )
    phone = await App(harness).phone_of(learner.id)
    home = await phone.get("/home")
    assert home["step"] == "done" and home["today"]["settings_due"] and home["me"]["zone"] == "Europe/Moscow"
    assert (await phone.next())["serial"] == 1
    done = await phone.patch({"first": True, "questions": 1, "time": "08:30", "zone": "Europe/Berlin"})
    assert (done["me"]["time"], done["me"]["zone"]) == ("08:30", "Europe/Berlin")
    assert not done["today"]["settings_due"] and "08:30" in done["toast"]
