"""The interface of the phone app against its contract: every path answers in its shape, a request made twice does its
work once, a body that is not the contract's is refused, and no question gives its answer away."""

import json
from dataclasses import replace
from datetime import timedelta
from typing import Any

import pytest
from psycopg.types.json import Jsonb

from coach.engine.levels import Level
from coach.engine.notebook import DayState, Notebook, Purpose, ThemeState, progress_of, with_progress
from coach.engine.rules import RULES
from coach.engine.session import new_notebook
from tests.shell.conftest import AUDIO_URL, make_learner
from tests.shell.phone import PATHS, App, Phone
from tests.shell.test_build import RIGHT, practised, with_tiles
from tests.shell.test_listen import PATH, recorded
from tests.shell.test_words import gloss_all

GLOSS = "routine — привычный распорядок дня"
CUE, SAY = "Как сказать", "Мой ноутбук очень старый"  # of ``test_build.exercise``


async def test_every_path_answers_in_its_shape(harness):
    app = App(harness)
    phone = app.phone()
    await phone.get("/hello")
    await phone.sign_up()
    await phone.put("/start/language", {"language": "en"})
    await phone.put("/start/interests", {"interests": ["general"]})
    asked = (await phone.post("/test"))["test"]
    await phone.post("/test/answer", {"run": asked["run"], "n": 1, "option": 0})
    await phone.post("/test/leave", {"run": asked["run"]})
    await phone.post("/start/level", {"level": "zero"})
    await gloss_all(harness.pool, GLOSS)
    question = await phone.next()
    await phone.get(f"/questions/{question['serial']}/rule")
    await phone.post(f"/questions/{question['serial']}/cannot-listen")
    await phone.answer(question, 1)
    await phone.post(f"/questions/{question['serial']}/report")
    await phone.post("/later")
    await phone.finish_day()
    await phone.post("/more")
    home = await phone.get("/home?open=1")
    await phone.post("/act", {"act": home["today"]["hard"]})
    plan = await phone.get("/plan")
    await phone.get(f"/themes/{plan['themes'][0]['id']}/rule")
    [word] = (await phone.get("/words?page=0"))["words"]
    harness.clock.advance(timedelta(days=1))
    assert [due["id"] for due in (await phone.get("/words/due"))["words"]] == [word["id"]]
    assert await phone.post(f"/words/{word['id']}", {"due_day": word["due_day"], "known": True}) == {"due": 0}
    await phone.patch({"sound": False})
    await phone.ask("DELETE", "/session")
    await phone.sign_up()
    await phone.ask("DELETE", "/me")
    assert phone.asked == PATHS.keys()


@pytest.mark.parametrize(("method", "path"), [each for each in PATHS if each[0] not in ("GET", "DELETE")])
async def test_a_body_that_is_not_the_contract_s_is_refused(harness, method, path):
    learner = await make_learner(harness.pool, harness.content)
    phone = await App(harness).phone_of(learner.id)
    path = path.replace("{serial}", "1").replace("{id}", "1")
    assert await phone.ask(method, path, {"extra": 1}, status=400) == {"error": "bad"}
    for content in (b"{", b"[]", b"null", b'"a"', b"\xff"):
        answer = await phone.send(method, path, content=content)
        assert (answer.status_code, answer.json()) == (400, {"error": "bad"}), content


# ---- a request whose answer was lost comes again


async def state(harness: Any) -> dict[str, list[Any]]:
    """All that is stored of the learners, but for when they were last seen and the logs of what was asked for."""
    stored = {}
    async with harness.pool.connection() as conn:
        for table in ("learner", "notebook", "sent", "word", "placement_run"):
            rows = await (await conn.execute(f"select to_jsonb(t) as row from coach.{table} t order by 1")).fetchall()
            stored[table] = [
                {key: value for key, value in each["row"].items() if key not in ("onboarding_at", "updated_at")}
                for each in rows
            ]
    return stored


async def test_every_request_made_twice_does_its_work_once(harness):
    phone = App(harness).phone()
    await phone.sign_up()
    await gloss_all(harness.pool, GLOSS)

    async def twice(method: str, path: str, said: Any = None) -> tuple[Any, Any]:
        first, stored = await phone.ask(method, path, said), await state(harness)
        harness.clock.advance(timedelta(seconds=5))
        second = await phone.ask(method, path, said)
        assert await state(harness) == stored, f"{method} {path} did more the second time"
        return first, second

    async def same(method: str, path: str, said: Any = None) -> Any:
        first, second = await twice(method, path, said)
        assert first == second, f"{method} {path}"
        return first

    await same("PUT", "/start/language", {"language": "en"})
    await same("PUT", "/start/interests", {"interests": ["tech", "lol"]})
    test = (await same("POST", "/test"))["test"]
    for n in range(1, 4):
        await same("POST", "/test/answer", {"run": test["run"], "n": n, "option": n % 3})
    left, again = await twice("POST", "/test/leave", {"run": test["run"]})
    assert again["result"]["level"] == left["result"]["level"]
    assert left["result"]["text"].startswith(again["result"]["text"])  # the first time a line on what comes next too
    await same("POST", "/start/level", {"level": "B1"})  # he has his notebook: it changes nothing
    for option in (1, 0, 0):
        question = (await same("POST", "/next"))["question"]
        await same("POST", f"/questions/{question['serial']}/cannot-listen")
        await same("POST", f"/questions/{question['serial']}/answer", {"option": option})
        first, second = await twice("POST", f"/questions/{question['serial']}/report")
        assert first["toast"] and second["toast"] and first != second
    await same("PATCH", "/settings", {"first": True, "questions": 5, "time": "19:00", "zone": "Europe/Riga"})
    await same("POST", "/later")
    extra = (await same("POST", "/next"))["question"]
    assert extra["purpose"] == "extra"
    await phone.finish_day()
    assert (await same("POST", "/more"))["question"]["purpose"] == "one_more"
    await phone.finish_day()
    act = (await phone.get("/plan"))["themes"][0]["test_out"]
    begun = await same("POST", "/act", {"act": act})
    assert begun["question"]["purpose"] == "test_out"
    told = await same("POST", f"/questions/{begun['question']['serial']}/answer", {"dont_know": True})
    assert told["cards"] and told["run"]["over"]
    assert (await same("POST", "/act", {"act": "h"}))["cards"]
    assert (await same("POST", "/act", {"act": "d:1"}))["cards"]
    harness.clock.advance(timedelta(days=1))
    [word] = (await phone.get("/words/due"))["words"]
    await same("POST", f"/words/{word['id']}", {"due_day": word["due_day"], "known": True})
    await same("PATCH", "/settings", {"paused": True, "ui": "en", "explain": "en", "interests": ["travel"]})


# ---- what a question may say


def at_b1(content: Any, **today: Any) -> Notebook:
    """Day 40 at B1: the first theme passed and due for its review, the second practised for long, and the set of the
    day as ``today`` says."""
    first, second = [theme.id for theme in content.tmap.at(Level.B1)][:2]
    nb = replace(new_notebook(Level.B1, content.tmap), day=40)
    nb = with_progress(
        nb, replace(progress_of(nb, first), state=ThemeState.PASSED_REPEATING, passed_on=20, review_due=40)
    )
    nb = with_progress(nb, replace(progress_of(nb, second), state=ThemeState.ACTIVE, started_on=9, main_answers=9))
    return replace(nb, today=DayState(**{"main_slots": 3, "side_slots": 1, **today}))


def told(question: dict[str, Any]) -> str:
    """All a question says but what he reads in it and picks from, and the rule card of a new theme."""
    return json.dumps(
        {key: value for key, value in question.items() if key not in ("sentence", "options", "card")},
        ensure_ascii=False,
    )


async def test_no_question_names_its_theme_or_says_which_option_is_right(harness):
    learner = await make_learner(harness.pool, harness.content, nb=at_b1(harness.content))
    phone, seen = await App(harness).phone_of(learner.id), {}

    async def ask(path: str, said: Any = None) -> Any:
        question = (await phone.post(path, said))["question"]
        if question is not None:
            seen.setdefault(question["purpose"], question)
            async with harness.pool.connection() as conn:
                query = "select e.* from coach.sent s join coach.exercise e on e.id = s.exercise_id where s.serial = %s"
                ex = await (await conn.execute(query, (question["serial"],))).fetchone()
            info = harness.content.themes[ex["theme_id"]]
            for secret in (ex["theme_id"], info.title_ru, info.title_en, info.rule_card_ru.summary, "right"):
                assert secret not in told(question).replace('"theme_id"', "")
            assert all(option.keys() == {"text", "reading"} for option in question["options"])
        return question

    n = 0
    while (question := await ask("/next")) is not None:
        await phone.answer(question, n % 2)
        n += 1
    await phone.answer(await ask("/more"))
    plan = await phone.get("/plan")
    act = next(theme["test_out"] for theme in plan["themes"] if theme["test_out"])
    await phone.answer(await ask("/act", {"act": act}), None)
    offered = await phone.post("/act", {"act": "e"})
    [yes] = [button["act"] for button in offered["cards"][0]["buttons"] if button["main"]]
    await ask("/act", {"act": yes})
    assert seen.keys() >= {"main", "extra", "one_more", "test_out", "level_check"} and seen.keys() & {"review", "check"}
    for purpose, question in seen.items():
        assert question["rule"] == (purpose in ("main", "extra", "one_more"))
        assert (question["run"] is not None) == (purpose in ("test_out", "level_check"))
        assert question["card"] is None or purpose == "main"
        status = 200 if question["rule"] else 409
        if not question["rule"] and purpose != "level_check":
            continue  # answered since, and then its rule may be read
        await phone.get(f"/questions/{question['serial']}/rule", status=status)


async def test_a_sentence_to_build_is_not_given_away(harness):
    await with_tiles(harness.pool, harness.content)
    learner = await make_learner(harness.pool, harness.content, nb=practised(harness.content))
    question = await (await App(harness).phone_of(learner.id)).next()
    assert question["kind"] == "build" and question["options"] == [] and question["fewest"] == 4 and question["spare"]
    assert question["cue"] == {"lead": CUE, "say": SAY} and question["sentence"] == f"{CUE}: «{SAY}»?"
    assert question["reading"] is question["translation"] is question["sound"] is None
    assert RIGHT.rstrip(".") not in json.dumps(question, ensure_ascii=False)


async def heard(harness: Any, app: App) -> tuple[Phone, Any]:
    """A phone with a question whose sentence he builds by ear: every second one he builds is."""
    theme_id = await recorded(harness.pool, harness.content)
    learner = await make_learner(harness.pool, harness.content, nb=practised(harness.content))
    async with harness.pool.connection() as conn:
        await conn.execute(
            "insert into coach.sent (learner_id, serial, exercise_id, learner_day, purpose, request, sent_at, built)"
            " values (%s, 0, (select min(id) from coach.exercise where theme_id <> %s), 0, 'main', '{}', %s, '{}')",
            (learner.id, theme_id, harness.clock() - timedelta(days=1)),
        )
    phone = await app.phone_of(learner.id)
    return phone, await phone.next()


async def test_a_sentence_built_by_ear_says_nothing_he_could_read(harness):
    app = App(harness)
    phone, question = await heard(harness, app)
    assert question["sound"] == f"{AUDIO_URL}/{PATH}" and question["kind"] == "build"
    assert question["sentence"] == "" and question["cue"] is None
    said = json.dumps(question, ensure_ascii=False)
    assert SAY not in said and CUE not in said and RIGHT.rstrip(".") not in said
    read = (await phone.post(f"/questions/{question['serial']}/cannot-listen"))["question"]
    assert read == {**question, "sound": None, "sentence": f"{CUE}: «{SAY}»?", "cue": {"lead": CUE, "say": SAY}}


async def test_a_question_to_hear_with_no_address_for_its_recording_is_read(harness):
    app = App(harness, audio_url=lambda request: None)
    phone, question = await heard(harness, app)
    assert question["sound"] is None and question["sentence"] and question["kind"] == "build"
    async with harness.pool.connection() as conn:
        found = await (await conn.execute("select heard from coach.sent where serial = 1")).fetchone()
    assert found["heard"] is False  # so its explanation knows that he read it
    app.change(audio_url=lambda request: AUDIO_URL)
    assert (await phone.next())["sound"] is None
    assert (await phone.answer(question, None))["meaning"] is None


async def test_the_recording_of_the_answer_comes_with_the_answer_alone(harness):
    async with harness.pool.connection() as conn:
        sound = Jsonb({"audio": PATH})
        await conn.execute("update coach.exercise set body = body || %s", (sound,))
    learner = await make_learner(harness.pool, harness.content)
    phone = await App(harness).phone_of(learner.id)
    question = await phone.next()
    assert question["sound"] is None and PATH not in json.dumps(question)
    assert (await phone.answer(question))["sound"] == f"{AUDIO_URL}/{PATH}"


def test_the_purposes_are_all_named():
    from coach.api.views import _PURPOSES

    assert _PURPOSES.keys() == set(Purpose) and RULES.test_out_length == 5
