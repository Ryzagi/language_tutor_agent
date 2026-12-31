"""The rest of the phone app: the coach's offers and what a tap on them does, the plan, the words and the settings."""

import html
import re
from dataclasses import replace
from datetime import timedelta
from typing import Any

import pytest

from coach.api import views
from coach.engine.levels import Level
from coach.engine.notebook import Notebook, Origin, TagHit, ThemeState, progress_of, with_progress
from coach.engine.rules import RULES
from coach.engine.session import new_notebook
from coach.render import texts_en, texts_ru
from coach.render.callbacks import (
    Ans,
    Down,
    Later,
    Menu,
    Misc,
    More,
    Next,
    Onb,
    PassChoice,
    Prof,
    TestOut,
    Up,
    Wd,
)
from tests.shell.conftest import T0, make_learner
from tests.shell.courses import load_courses
from tests.shell.phone import App, bare
from tests.shell.test_words import fill, gloss_all

UID = 1001
DAY = timedelta(days=1)
COMMAND = re.compile(r"/[a-z]{3,}")


async def fetch(harness: Any, query: str, *params: Any) -> list[Any]:
    async with harness.pool.connection() as conn:
        return await (await conn.execute(query, params)).fetchall()


async def signed_in(harness: Any, nb: Notebook | None = None, **columns: Any) -> Any:
    """A phone of a learner of the bot with this notebook."""
    learner = await make_learner(harness.pool, harness.content, nb=nb, **columns)
    return await App(harness).phone_of(learner.id)


def acts(card: Any) -> list[tuple[str, bool]]:
    return [(button["act"], button["main"]) for button in card["buttons"]]


def ids(content: Any, level: Level) -> list[str]:
    return [theme.id for theme in content.tmap.at(level)]


# ---- the coach's offers


async def test_too_hard_offers_the_way_down_until_he_answers(harness):
    phone = await signed_in(harness)
    today = (await phone.get("/home"))["today"]
    assert (today["hard"], today["easy"]) == ("h", "e")
    offered = await phone.post("/act", {"act": "h"})
    [card] = offered["cards"]
    assert acts(card) == [(Down(v=1).pack(), True), (Down(v=0).pack(), False)]
    assert offered["toast"] is offered["question"] is offered["test"] is None and offered["today"]["hard"] is None
    [row] = await fetch(harness, "select offer_day from coach.learner")
    assert row["offer_day"] == 1
    for _ in range(2):
        assert (await phone.get("/home"))["cards"] == [card]  # it stands, so it is shown
    harness.clock.advance(DAY)
    assert (await phone.get("/home"))["cards"] == [card]
    [row] = await fetch(harness, "select offer_day from coach.learner")
    assert row["offer_day"] == 2
    moved = await phone.post("/act", {"act": "d:1"})
    assert moved["me"]["level"] == "A2" and [acts(each) for each in moved["cards"]] == [[]]
    assert (await phone.get("/home"))["cards"] == []
    harness.clock.advance(timedelta(minutes=5))
    again = await phone.post("/act", {"act": "d:1"})
    assert again["toast"] == texts_ru.TOAST_OLD_BUTTON and again["cards"] == [] and again["me"]["level"] == "A2"


@pytest.mark.parametrize(
    ("before", "act"),
    [
        ([], "h"),
        ([], "e"),
        (["h"], "d:1"),
        (["h"], "d:0"),
        (["e"], "u:0"),
        ([], "pf:lvl:C1"),
        ([], "pf:pause:1"),
        (["pf:pause:1"], "pf:pause:0"),
        ([], "x:en:1"),
        ([], "x:en:0"),
    ],
)
async def test_a_tap_whose_answer_was_lost_brings_it_when_it_comes_again(harness, before, act):
    """The app sends it again by itself. An older tap on that button is one on an old button."""
    phone = await signed_in(harness)
    for each in before:
        await phone.post("/act", {"act": each})
    first = await phone.post("/act", {"act": act})
    assert (first["cards"] or first["toast"]) and first["toast"] != texts_ru.TOAST_OLD_BUTTON
    done = await fetch(harness, "select body from coach.notebook")
    for _ in range(2):
        harness.clock.advance(timedelta(seconds=16))
        assert await phone.post("/act", {"act": act}) == first
    assert await fetch(harness, "select body from coach.notebook") == done
    harness.clock.advance(timedelta(minutes=5))
    later = await phone.post("/act", {"act": act})
    if act.startswith("x"):
        assert later == first  # it may be tapped at any time, and says the same each time
    else:
        assert (later["toast"], later["cards"], later["question"]) == (texts_ru.TOAST_OLD_BUTTON, [], None)


async def test_the_same_button_does_its_work_again_when_there_is_some(harness):
    phone = await signed_in(harness)
    for _ in range(2):
        assert (await phone.post("/act", {"act": "pf:pause:1"}))["me"]["paused"]
        assert not (await phone.post("/act", {"act": "pf:pause:0"}))["me"]["paused"]
    calls = await fetch(harness, "select args from coach.engine_call where name = 'set_paused' order by seq")
    assert [call["args"]["paused"] for call in calls] == [True, False, True, False]
    for _ in range(2):
        [offer] = (await phone.post("/act", {"act": "h"}))["cards"]
        assert acts(offer) == [("d:1", True), ("d:0", False)]
        stayed = await phone.post("/act", {"act": "d:0"})
        assert stayed["toast"] == texts_ru.TOAST_STAY_LEVEL.format(level="B1")


async def test_he_may_stay_at_his_level(harness):
    phone = await signed_in(harness)
    await phone.post("/act", {"act": "h"})
    stayed = await phone.post("/act", {"act": "d:0"})
    assert stayed["toast"] == texts_ru.TOAST_STAY_LEVEL.format(level="B1") and stayed["cards"] == []
    assert (await phone.get("/home"))["cards"] == []


async def test_too_easy_brings_the_level_check_and_the_level_after_it(harness):
    phone = await signed_in(harness)
    [card] = (await phone.post("/act", {"act": "e"}))["cards"]
    assert acts(card) == [(Up(v=1).pack(), True), (Up(v=0).pack(), False)]
    begun = await phone.post("/act", {"act": "u:1"})
    question = begun["question"]
    assert question["purpose"] == "level_check" and question["run"] == {"n": 1, "of": RULES.level_up_check_length}
    assert question["rule"] is False and question["card"] is None and begun["cards"] == []
    assert (await phone.get("/home"))["cards"] == []  # the check is under way
    n = 1
    while True:
        answered = await phone.answer(question)
        assert answered["run"] == {**question["run"], "over": bool(answered["cards"])}
        assert answered["counter"] is None
        again = await phone.answer(question)  # its first answer was lost on the way
        if answered["cards"]:
            assert again == answered and answered["run"]["over"]
            break
        assert again["run"] == answered["run"]
        n += 1
        question = await phone.next()
        assert question["run"] == {"n": n, "of": RULES.level_up_check_length}
    assert "B2" in answered["cards"][0]["text"] and (await phone.get("/home"))["me"]["level"] == "B2"


async def test_a_short_test_passes_a_theme_he_knows(harness):
    phone = await signed_in(harness)
    theme = (await phone.get("/plan"))["themes"][1]
    assert theme["state"] == "next" and theme["test_out"] == TestOut(th=theme["id"], v=1).pack()
    question = first = (await phone.post("/act", {"act": theme["test_out"]}))["question"]
    for n in range(1, RULES.test_out_length + 1):
        assert (question["purpose"], question["run"]) == ("test_out", {"n": n, "of": RULES.test_out_length})
        answered = await phone.answer(question)
        over = n == RULES.test_out_length
        assert answered["run"] == {"n": n, "of": RULES.test_out_length, "over": over} and answered["counter"] is None
        assert await phone.answer(question) == answered  # its first answer was lost on the way
        if not over:
            question = await phone.next()
    assert (await phone.answer(first))["run"] is None  # one long behind him
    card = answered["cards"][0]
    repeat, drop = PassChoice(th=theme["id"], v=1).pack(), PassChoice(th=theme["id"], v=0).pack()
    assert acts(card) == [(repeat, True), (drop, False)] and texts_ru.THEME_PASSED_ASK in card["text"]
    harness.clock.advance(timedelta(hours=1))
    assert await phone.answer(question) == answered  # it was lost, and with it these two buttons
    for _ in range(2):
        kept = await phone.post("/act", {"act": repeat})
        assert kept["toast"] == texts_ru.TOAST_REPEAT_KEPT
    plan = await phone.get("/plan")
    assert plan["passed"] == 1 and plan["themes"][1]["state"] == "passed" and plan["themes"][1]["test_out"] is None


@pytest.mark.parametrize("of_level", [True, False], ids=["level check", "test-out"])
async def test_a_short_test_asked_for_again_between_two_questions_goes_on(harness, of_level):
    """The app was closed before it asked for the test's next question, and he finds the way in again."""
    phone = await signed_in(harness)
    if of_level:
        await phone.post("/act", {"act": "e"})
    act = "u:1" if of_level else (await phone.get("/plan"))["themes"][1]["test_out"]
    first = (await phone.post("/act", {"act": act}))["question"]
    assert (await phone.post("/act", {"act": act}))["question"] == first
    await phone.answer(first)
    harness.clock.advance(timedelta(hours=1))
    begun = await phone.post("/act", {"act": act})
    question = begun["question"]
    assert question["purpose"] == first["purpose"] and question["run"] == {"n": 2, "of": first["run"]["of"]}
    assert begun["toast"] is None and begun["cards"] == [] and begun["test"] is None
    assert (await phone.post("/act", {"act": act}))["question"] == question == await phone.next()


async def test_a_missed_short_test_ends_and_says_so(harness):
    phone = await signed_in(harness)
    act = (await phone.get("/plan"))["themes"][0]["test_out"]
    question = (await phone.post("/act", {"act": act}))["question"]
    answered = await phone.answer(question, 1)
    assert answered["run"] == {"n": 0, "of": RULES.test_out_length, "over": True} and len(answered["cards"]) == 1
    assert await phone.answer(question, 1) == answered
    assert answered["cards"][0]["text"].startswith(texts_ru.TEST_OUT_FAILED.partition("{")[0])
    assert (await phone.get("/plan"))["themes"][0]["test_out"] is None


async def test_a_short_test_waits_for_the_answer_to_the_open_question(harness):
    phone = await signed_in(harness)
    open_question = await phone.next()
    act = (await phone.get("/plan"))["themes"][1]["test_out"]
    act = act or TestOut(th=ids(harness.content, Level.B1)[1], v=1).pack()
    refused = await phone.post("/act", {"act": act})
    assert refused["toast"] == texts_ru.TOAST_ANSWER_OPEN_FIRST and refused["question"] == open_question
    assert (await phone.next())["serial"] == open_question["serial"]
    await phone.answer(open_question)
    begun = await phone.post("/act", {"act": act})
    assert begun["toast"] is None and begun["question"]["purpose"] == "test_out"


@pytest.mark.parametrize("of_level", [True, False], ids=["level check", "test-out"])
async def test_a_short_test_in_place_of_another_brings_the_question_that_one_waits_with(harness, of_level):
    """The app was closed before it asked for the other test's next question."""
    phone = await signed_in(harness)
    begun, act = (theme["test_out"] for theme in (await phone.get("/plan"))["themes"][1:3])
    if of_level:
        await phone.post("/act", {"act": "e"})
        act = "u:1"
    await phone.answer((await phone.post("/act", {"act": begun}))["question"])
    refused = await phone.post("/act", {"act": act})
    assert refused["toast"] == texts_ru.TOAST_ANSWER_OPEN_FIRST and refused["cards"] == []
    assert refused["question"]["run"] == {"n": 2, "of": RULES.test_out_length}
    assert await phone.post("/act", {"act": act}) == refused
    assert await phone.next() == refused["question"]


@pytest.mark.parametrize(
    "act",
    [
        Ans(s=1, o=0).pack(),
        Next().pack(),
        Later().pack(),
        More().pack(),
        Menu(k="plan").pack(),
        Wd(k="day").pack(),
        Onb(k="questions", v="5").pack(),
        Misc(k="del", v="yes").pack(),
        Misc(k="en", v="2").pack(),
        Misc(k="missed", v="pause").pack(),
        Prof(k="q", v="5").pack(),
        Prof(k="lvl", v="menu").pack(),
        Prof(k="lvl", v="en-Z9").pack(),
        Prof(k="retake", v="0").pack(),
        Prof(k="pause", v="2").pack(),
        Prof(k="course", v="es").pack(),
        Prof(k="fin", v="menu").pack(),
        Down(v=2).pack(),
        "d:01",
        "d:1.0",
        "d:1:1",
        "d",
        "u: 1",
        "t:x:2",
        "h:1",
        "x",
        "",
        "h" * 65,
        "t:" + "ы" * 60 + ":1",  # short enough in letters, and too long in bytes for any button
        "p:" + "ы" * 60 + ":0",
        "pf:lvl:" + "ы" * 57,
    ],
)
async def test_a_button_the_app_has_not_is_refused(harness, act):
    phone = await signed_in(harness)
    assert await phone.post("/act", {"act": act}, status=400) == {"error": "bad"}


@pytest.mark.parametrize(
    "act", ["t:nothing:1", "p:nothing:1", "t:\x00:1", "pf:lvl:es-A1", "pf:lvl:C2", "pf:lvl:B1", "u:1"]
)
async def test_a_button_whose_time_has_passed_says_so(harness, act):
    phone = await signed_in(harness)
    answered = await phone.post("/act", {"act": act})
    assert answered["toast"] == texts_ru.TOAST_OLD_BUTTON and answered["cards"] == []


async def test_the_offer_of_english_explanations_is_answered_in_the_app(harness):
    first, *_ = ids(harness.content, Level.B2)
    nb = new_notebook(Level.B2, harness.content.tmap)
    nb = with_progress(
        nb,
        replace(
            progress_of(nb, first),
            counter=RULES.pass_at - 1,
            main_answers=20,
            answer_days=tuple(range(1, RULES.min_answer_days + 1)),
        ),
    )
    phone = await signed_in(harness, replace(nb, day=9))
    question = await phone.next()
    while question["sentence"].split()[0] != f"<{first}":
        await phone.answer(question)
        question = await phone.next()
    cards = (await phone.answer(question))["cards"]
    assert acts(cards[-1]) == [("x:en:1", True), ("x:en:0", False)]
    switched = await phone.post("/act", {"act": "x:en:1"})
    [card] = switched["cards"]
    assert switched["me"]["explain"] == "en" and card["buttons"] == []
    assert card["text"] == texts_ru.ENGLISH_ON.replace(texts_ru.IN_MENU, "") and texts_ru.IN_MENU in texts_ru.ENGLISH_ON


# ---- the plan


async def test_the_plan_shows_every_theme_of_his_level_and_what_he_closes_first(harness):
    content = harness.content
    passed, known, active, paused, *rest = ids(content, Level.B1)
    gap = ids(content, Level.A2)[1]
    nb = replace(new_notebook(Level.B1, content.tmap), day=30)
    for theme_id, changes in {
        passed: {"state": ThemeState.PASSED_REPEATING, "passed_on": 20, "review_due": 40},
        known: {"state": ThemeState.CHECKED},
        active: {"state": ThemeState.ACTIVE, "started_on": 12, "counter": 4},
        paused: {"state": ThemeState.PAUSED, "counter": 7, "started_on": 10},
        gap: {"state": ThemeState.HOLE, "origin": Origin.HOLE},
    }.items():
        nb = with_progress(nb, replace(progress_of(nb, theme_id), **changes))
    tag = content.tmap.get(active).tags[0]
    hit = TagHit(tag, content.tmap.family(tag), content.tmap.owner(tag), active, 25)
    nb = replace(nb, tag_hits=tuple(replace(hit, day=day) for day in (25, 26, 27)))
    phone = await signed_in(harness, nb)
    plan = await phone.get("/plan")
    assert (plan["level"], plan["passed"], plan["total"]) == ("B1", 1, len(ids(content, Level.B1)))
    states = {theme["id"]: theme["state"] for theme in plan["themes"]}
    assert list(states) == ids(content, Level.B1)
    assert [states[each] for each in (passed, known, active, paused)] == ["passed", "known", "active", "paused"]
    assert {states[each] for each in rest} <= {"next", "ahead"}
    assert [theme["id"] for theme in plan["gaps"]] == [gap]
    assert [(theme["id"], theme["counter"]) for theme in plan["paused"]] == [(paused, 7)]
    assert (active, 4) in [(theme["id"], theme["counter"]) for theme in plan["active"]]
    [mistake] = plan["stats"]["mistakes"]
    assert mistake["hits"] == 3
    assert (plan["stats"]["answers"], plan["stats"]["right"]) == (0, 0)
    english = await phone.patch({"ui": "en"})
    title = content.themes[passed].title_en
    assert (await phone.get("/plan"))["themes"][0]["title"] == title and english["me"]["course_name"] == "English"


# ---- his words


async def test_his_words_come_by_the_page_and_the_due_ones_longest_waiting_first(harness):
    learner = await make_learner(
        harness.pool, harness.content, nb=replace(new_notebook(Level.B1, harness.content.tmap), day=9)
    )
    await fill(harness.pool, learner.id, 16, due_day=9)
    async with harness.pool.connection() as conn:
        await conn.execute("update coach.word set due_day = 4 where id = (select max(id) from coach.word)")
        await conn.execute("update coach.word set due_day = 12 where id = (select min(id) from coach.word)")
    phone = await App(harness).phone_of(learner.id)
    pages = [await phone.get(f"/words?page={n}") for n in (0, 1, 7)]
    assert [(page["total"], page["due"], page["pages"], len(page["words"])) for page in pages] == [
        (16, 15, 2, 15),
        (16, 15, 2, 1),
        (16, 15, 2, 1),  # past the last page stands the last
    ]
    assert await phone.get("/words") == pages[0]
    due = (await phone.get("/words/due"))["words"]
    assert len(due) == 10 and due[0]["due_day"] == 4 and {word["due_day"] for word in due[1:]} == {9}
    assert (await phone.get("/home"))["words_due"] == 15
    for page in ("-1", "x", "1.5", "9999999", ""):
        assert await phone.get(f"/words?page={page}", status=400) == {"error": "bad"}


async def test_a_word_is_reviewed_once_a_day_wherever_he_does_it(harness):
    await gloss_all(harness.pool, "routine — привычный распорядок дня")
    phone = await signed_in(harness)
    question = await phone.next()
    answered = await phone.answer(question)
    assert answered["gloss"] == {"word": "routine", "translation": "привычный распорядок дня"}
    [word] = (await phone.get("/words"))["words"]
    assert (word["word"], word["stage"], word["learned"], word["due_day"]) == ("routine", 0, False, 2)
    assert word["example"] and word["stages"] == 6
    path, said = f"/words/{word['id']}", {"due_day": 2, "known": True}
    assert await phone.post(path, said) == {"due": 0}
    [same] = (await phone.get("/words"))["words"]
    assert same["stage"] == 0  # not due yet: nothing is marked
    harness.clock.advance(DAY)
    assert (await phone.get("/home"))["words_due"] == 1
    assert await phone.post(path, said) == {"due": 0}
    [known] = (await phone.get("/words"))["words"]
    assert known["stage"] == 1 and known["due_day"] > 2
    assert await phone.post(path, {**said, "known": False}) == {"due": 0}  # that review is done
    assert (await phone.get("/words"))["words"] == [known]
    assert await phone.post("/words/999", said) == {"due": 0}
    await phone.post("/words/x", said, status=404)


# ---- the settings


async def test_each_setting_is_kept(harness):
    phone = await signed_in(harness)
    changed = await phone.patch({"ui": "en", "explain": "en", "sound": False, "interests": ["travel", "lol"]})
    me = changed["me"]
    assert (me["ui"], me["explain"], me["sound"], me["interests"]) == ("en", "en", False, ["lol", "travel"])
    assert changed["toast"] is None
    assert me["interests_offered"][0]["label"] == texts_en.INTEREST_GENERAL
    moved = await phone.patch({"time": "07:05", "zone": "Pacific/Auckland"})  # a zone the bot has no button for
    assert (moved["me"]["time"], moved["me"]["zone"]) == ("07:05", "Pacific/Auckland")
    assert "07:05" in moved["toast"] and "<" not in moved["toast"]
    assert moved["today"]["next_at"] == "2026-12-08T09:40:00+13:00"  # tonight still at the old time: 21:40 in Berlin
    [row] = await fetch(harness, "select language_code, explain_lang, sound, local_time::text from coach.learner")
    assert tuple(row.values()) == ("en", "en", False, "07:05:00")
    assert await fetch(harness, "select data from coach.event where kind = 'interface_language'") == [
        {"data": {"lang": "en"}}
    ]


async def test_more_questions_start_today_only_when_the_set_has_not_begun(harness):
    phone = await signed_in(harness, replace(new_notebook(Level.B1, harness.content.tmap), day=9))
    changed = await phone.patch({"questions": 5})
    assert (changed["me"]["questions"], changed["me"]["questions_next"]) == (5, None)
    assert changed["toast"] == bare(texts_ru.PROFILE_QUESTIONS_SET_TODAY.format(n=5))
    await phone.answer(await phone.next())
    changed = await phone.patch({"questions": 10})
    assert (changed["me"]["questions"], changed["me"]["questions_next"]) == (5, 10) and "10" in changed["toast"]
    harness.clock.advance(DAY)
    me = (await phone.get("/home"))["me"]
    assert (me["questions"], me["questions_next"]) == (10, None)


async def test_a_pause_and_its_end(harness):
    phone = await signed_in(harness)
    paused = await phone.patch({"paused": True})
    assert paused["me"]["paused"] and paused["toast"] is None
    assert (await phone.patch({"paused": True}))["me"]["paused"]
    resumed = await phone.patch({"paused": False})
    assert not resumed["me"]["paused"]
    calls = await fetch(harness, "select name from coach.engine_call where name = 'set_paused'")
    assert len(calls) == 2
    [card] = (await phone.post("/act", {"act": "pf:pause:1"}))["cards"]
    assert card["text"] == texts_ru.PROFILE_PAUSED.replace(texts_ru.IN_MENU, "") and card["buttons"] == []
    back = await phone.post("/act", {"act": "pf:pause:0"})
    assert back["question"]["serial"] == 1 and not back["me"]["paused"]  # as in the bot, his day goes on at once
    await phone.post("/act", {"act": "pf:pause:1"})
    back = await phone.post("/act", {"act": "pf:pause:0"})
    assert back["question"] is None and not back["me"]["paused"]  # today's first question is open already


async def test_a_pause_ended_leaves_the_line_on_his_streak_to_the_question_after_it(harness):
    phone = App(harness).phone()
    await phone.begin("B1")
    for _ in range(2):
        await phone.finish_day()
        harness.clock.advance(DAY)
    harness.clock.advance(4 * DAY)
    paused = await phone.patch({"paused": True})
    resumed = await phone.patch({"paused": False})
    assert paused["me"]["paused"] and not resumed["me"]["paused"]
    question = await phone.next()
    assert question["note"] == texts_ru.STREAK_NOTE_BROKEN.format(longest=2)
    assert resumed["today"] == paused["today"]  # nothing was asked by the end itself
    assert (await phone.next())["note"] is None


@pytest.mark.parametrize(
    "said",
    [
        {"questions": 4},
        {"questions": "5"},
        {"questions": True},
        {"time": "24:00"},
        {"time": "7:05"},
        {"time": "07:05\n"},
        {"zone": "Moon/Base"},
        {"zone": ""},
        {"ui": "de"},
        {"explain": "de"},
        {"sound": 1},
        {"interests": []},
        {"interests": ["custom"]},
        {"interests": ["lol", "chess"]},
        {"paused": None},
        {"first": False},
        {"weekly": False},
    ],
)
async def test_one_bad_setting_changes_none(harness, said):
    phone = await signed_in(harness)
    before = await fetch(harness, "select to_jsonb(l) as l, n.body from coach.learner l join coach.notebook n on true")
    good = {"ui": "en", "sound": False, "questions": 10, "time": "08:00", "interests": ["tech"], "paused": True}
    assert await phone.patch({**good, **said}, status=400) == {"error": "bad"}
    after = await fetch(harness, "select to_jsonb(l) as l, n.body from coach.learner l join coach.notebook n on true")
    assert after == before


async def test_the_level_is_set_by_a_button_and_the_test_taken_again(harness):
    phone = await signed_in(harness)
    levels = (await phone.get("/home"))["me"]["levels"]
    assert {"label": "A2", "act": "pf:lvl:A2"} in levels
    moved = await phone.post("/act", {"act": "pf:lvl:A2"})
    assert moved["me"]["level"] == "A2" and "A2" in moved["cards"][0]["text"]
    begun = await phone.post("/act", {"act": "pf:retake:1"})
    test = begun["test"]
    assert test["n"] == 1 and begun["question"] is None and begun["cards"] == []
    assert (await phone.post("/act", {"act": "pf:retake:1"}))["test"] == test == (await phone.post("/test"))["test"]
    for n in range(1, test["of"] + 1):
        assert (await phone.post("/act", {"act": "pf:retake:1"}))["test"]["n"] == n  # he left it, and it goes on
        answer = await phone.post("/test/answer", {"run": test["run"], "n": n, "option": None})
    assert answer["result"]["level"] == "A0" == (await phone.get("/home"))["me"]["level"]
    text = answer["result"]["text"]
    assert text.startswith(f"<blockquote expandable>{texts_ru.PLACEMENT_MISSED_HEADER}")  # the app names the level
    news = texts_ru.LEVEL_SET.format(new="A0").replace(texts_ru.IN_BOT, "")
    assert text.endswith(news)  # in the same text
    refused = await phone.post("/act", {"act": "pf:retake:1"})
    assert refused["test"] is None and len(refused["cards"]) == 1  # once in three months
    told = await phone.post("/test", status=409)
    assert told == {"error": "old", "text": bare(refused["cards"][0]["text"])}
    harness.clock.advance(91 * DAY)
    begun = await phone.post("/test")  # begun by its own path too
    assert begun["test"]["run"] > test["run"] and begun == await phone.post("/test")


async def test_a_course_without_a_test_says_so_in_the_profile(harness):
    whole = await load_courses(harness.pool, T0, "es", placement=False)
    learner = await make_learner(harness.pool, whole, nb=new_notebook(Level.A0, whole.of("es").tmap), lang="es")
    phone = await App(harness).phone_of(learner.id)
    assert await phone.post("/test", status=409) == {"error": "old", "text": texts_ru.PROFILE_NO_TEST}


async def test_the_levels_of_another_course_are_named_as_it_names_them(harness):
    whole = await load_courses(harness.pool, T0, "zh")
    nb = new_notebook(Level.A0, whole.of("zh").tmap)
    learner = await make_learner(harness.pool, whole, nb=nb, lang="zh", language_code="en")
    phone = await App(harness).phone_of(learner.id)
    me = (await phone.get("/home"))["me"]
    assert (me["level"], me["course_name"]) == ("HSK 1", "Chinese")
    assert me["levels"] == [{"label": "HSK 2", "act": "pf:lvl:zh-A1"}]
    assert (await phone.post("/act", {"act": "pf:lvl:zh-A1"}))["me"]["level"] == "HSK 2"


# ---- the bot's texts


CHAT_ONLY = {  # texts that name a command and are said in the chat alone
    "DELETE_DONE",
    "FRIENDS_ADDED",
    "FRIENDS_CONNECTED",
    "FRIENDS_JOINED",
    "HELP",
    "ONB_QUESTIONS",
    "REPLY_PRESS_START",
    "REPLY_USE_BUTTONS",
    "TOAST_EXPIRED",
    "TOAST_PRESS_START",
}
WITHOUT_THE_MENU = {"ENGLISH_ON", "ONB_DONE", "PROFILE_PAUSED"}  # texts the app says too, without ``IN_MENU``
OF_THE_CHAT = {
    "FOLLOWUP",
    "HELP",
    "PLAN_LEVEL",
    "PROFILE",
    "PROFILE_LEVEL",
}  # these name the bot, and the app has its own
WITHOUT_THE_BOT = {  # texts the app says too, without ``IN_BOT``
    "LEVEL_CHECK_PASSED",
    "LEVEL_FINISHED",
    "LEVEL_MOVED_DOWN",
    "LEVEL_SET",
    "MOVE_DOWN_LEVEL_DONE",
    "PLACEMENT_RETAKE_DONE",
}
OF_THE_PAGE = {"PRIVACY"}  # /privacy, which speaks of the app and the bot alike


def test_a_text_of_the_bot_is_written_with_the_contract_s_markup_or_none():
    said = 'It isn\'t "5 < 6" & more'
    text = f"<b>{html.escape(said)}</b>{texts_en.IN_MENU}{texts_en.IN_BOT}"
    assert views.rich(text, texts_en) == "<b>It isn't &quot;5 &lt; 6&quot; &amp; more</b>"
    assert views.plain(text, texts_en) == said


@pytest.mark.parametrize("t", [texts_ru, texts_en])
def test_no_text_the_app_says_names_a_command(t):
    """The app has no commands. A new text that names one is decided here."""

    def names(text: str) -> bool:
        return COMMAND.search(re.sub(r"</\w+>|https?://\S+", "", text)) is not None

    naming = {name for name in dir(t) if name.isupper() and names(str(getattr(t, name)))}
    assert naming == CHAT_ONLY | WITHOUT_THE_MENU | OF_THE_PAGE | {"IN_MENU"}
    for name in WITHOUT_THE_MENU:
        text = getattr(t, name)
        assert t.IN_MENU in text and not names(text.replace(t.IN_MENU, "")), name


@pytest.mark.parametrize("t", [texts_ru, texts_en])
def test_no_text_the_app_says_names_the_bot(t):
    """The app is no bot. A new text that names one is decided here."""

    def names(text: str) -> bool:
        return re.search(r"\bбот|\bbot\b", re.sub(r"https?://\S+", "", text), re.IGNORECASE) is not None

    naming = {name for name in dir(t) if name.isupper() and names(str(getattr(t, name)))}
    assert naming == OF_THE_CHAT | WITHOUT_THE_BOT | OF_THE_PAGE | {"IN_BOT"}
    for name in WITHOUT_THE_BOT:
        text = getattr(t, name)
        assert t.IN_BOT in text and not names(text.replace(t.IN_BOT, "")), name
