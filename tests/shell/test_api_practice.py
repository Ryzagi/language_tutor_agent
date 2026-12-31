"""Questions in the phone app: each says what the bot's message of it says, and so does each explanation; the refusals
of an answer; sentences built from words; the day's first question and its end."""

import html
from dataclasses import replace
from datetime import timedelta
from typing import Any

import pytest
from psycopg.types.json import Jsonb

from coach.content.model import ExerciseKind
from coach.engine.levels import Level
from coach.engine.notebook import LevelCounters, Streak
from coach.engine.session import new_notebook
from coach.render import markup, texts, texts_ru
from coach.render.callbacks import Ans, Prof, Tile
from coach.store import numbers
from tests.shell.conftest import FIXTURE_PER_THEME, T0, make_learner
from tests.shell.courses import load_courses
from tests.shell.phone import App, bare
from tests.shell.test_api_contract import heard
from tests.shell.test_build import ALSO, BUILT, RIGHT, WRONG_ARE, order, practised, with_tiles

UID = 1001
DAY = timedelta(days=1)
PLAIN = "Old my laptop is"  # what he may build that is no option and not right either


async def fetch(harness: Any, query: str, *params: Any) -> list[Any]:
    async with harness.pool.connection() as conn:
        return await (await conn.execute(query, params)).fetchall()


def labels(harness: Any, *drop: str) -> list[str]:
    """The buttons of the bot's last message but those named."""
    return [label for label in harness.last(UID).labels if label not in drop]


# ---- a question


async def of_kind(harness: Any, theme_id: str, kind: ExerciseKind, **body: Any) -> None:
    """One exercise of the theme left, of this ``kind``, with ``body`` changed."""
    async with harness.pool.connection() as conn:
        keep = "select min(id) as id from coach.exercise where theme_id = %s and kind = %s"
        found = (await (await conn.execute(keep, (theme_id, kind.value))).fetchone())["id"]
        await conn.execute("delete from coach.exercise where theme_id = %s and id <> %s", (theme_id, found))
        await conn.execute("update coach.exercise set body = body || %s where id = %s", (Jsonb(body), found))


@pytest.mark.parametrize("kind", list(ExerciseKind))
@pytest.mark.parametrize("level", [Level.A1, Level.B1])
async def test_a_question_says_what_the_bot_s_message_says(harness, level, kind):
    theme_id = harness.content.tmap.at(level)[0].id
    await of_kind(harness, theme_id, kind)
    nb = new_notebook(level, harness.content.tmap)
    learner = await make_learner(harness.pool, harness.content, nb=nb)
    question = await (await App(harness).phone_of(learner.id)).next()
    harness.clock.advance(timedelta(minutes=1))
    await harness.say(UID, "/today")
    card, shown = harness.chat(UID)[-2:]
    assert question["kind"] == kind.value and question["lang"] == "en" and question["cue"] is None
    assert markup.quote(markup.sentence(question["sentence"])) in shown.text
    assert question["reading_open"] == (level is Level.A1)
    hint = texts_ru.QUESTION_TRANSLATION.format(translation=html.escape(question["translation"] or ""))
    hinted = level is Level.A1 and kind not in (ExerciseKind.PICK_SENTENCE, ExerciseKind.PICK_MEANING)
    assert (hint in shown.text) == hinted == (question["translation"] is not None)
    options = [option["text"] for option in question["options"]]
    if any(len(option) > 20 for option in options):
        assert all(html.escape(option) in shown.text for option in options)
    else:
        assert labels(harness, texts_ru.BUTTON_DONT_KNOW, texts_ru.BUTTON_RULE) == options
    assert question["tiles"] == [] and question["fewest"] == 0 and not question["spare"]
    assert question["rule"] and texts_ru.BUTTON_RULE in shown.labels
    rule = question["card"]
    assert html.escape(rule["title"]) in card.text and html.escape(rule["summary"]) in card.text
    assert all(html.escape(form) in card.text for form in rule["forms"])
    assert all(markup.example(example) in card.text for example in rule["examples"])
    assert (rule["trap"] is not None) == (html.escape(rule["trap"] or "-") in card.text)


async def test_a_question_seen_before_says_so(harness):
    theme_id = harness.content.tmap.at(Level.B1)[0].id
    await of_kind(harness, theme_id, ExerciseKind.FILL_GAP)
    learner = await make_learner(harness.pool, harness.content)
    phone = await App(harness).phone_of(learner.id)
    question = await phone.next()
    assert not question["repeated"]
    await phone.finish_day()
    harness.clock.advance(8 * DAY)
    questions = []
    while (asked := (await phone.post("/next"))["question"]) is not None:
        questions.append(asked)
        await phone.answer(asked)
    again = [asked for asked in questions if asked["sentence"] == question["sentence"]]
    assert again and all(asked["repeated"] for asked in again)


# ---- an explanation


def as_the_bot_writes(a: dict[str, Any], t: Any, *, built: bool = False) -> str:
    """The bot's explanation, drawn from nothing but what the app is told."""

    def label(option: dict[str, Any]) -> str:
        return html.escape(option["text"] + (f" · {option['reading']}" if option["reading"] else ""))

    counter = []
    if a["counter"] is not None:
        c = a["counter"]
        moved = t.COUNTER_UP if c["after"] > c["before"] else t.COUNTER_DOWN if c["after"] < c["before"] else None
        line = (moved or t.COUNTER_HELD).format(bar=markup.bar(c["after"], c["top"]), counter=c["after"], top=c["top"])
        counter = [line + ("" if c["days_left"] is None else t.COUNTER_DAYS_LEFT.format(days=c["days_left"]))]
    title, term = html.escape(a["theme"]["title"]), a["theme"]["term"]
    theme = t.EXPLAIN_THEME.format(title=title)
    if term is not None:
        theme = t.EXPLAIN_THEME_TERM.format(title=title, term=html.escape(term))
    before, filled, after = (html.escape(a["full"][key] or "") for key in ("before", "filled", "after"))
    full = f"<b>{before}<u>{filled}</u>{after}</b>" if a["full"]["filled"] is not None else f"<b>{before}</b>"
    if a["full_reading"] is not None:
        full += "\n" + html.escape(a["full_reading"])
    verdict = {"right": t.EXPLAIN_RIGHT, "wrong": t.EXPLAIN_WRONG, "dont_know": t.EXPLAIN_DONT_KNOW}[a["outcome"]]
    parts = ["\n".join([*counter, theme]), "\n".join([verdict, markup.quote(full), html.escape(a["why"])])]
    by_ear = a["meaning"] is not None
    if by_ear:
        parts.append(t.EXPLAIN_TRANSLATION.format(translation=html.escape(a["meaning"])))
    if a["also"] is not None:
        parts.append((t.EXPLAIN_HEARD_ALSO if by_ear else t.EXPLAIN_BUILT_ALSO).format(built=html.escape(a["also"])))
    if a["mine"] is not None:
        why = a["mine"]["why"]
        said = t.EXPLAIN_BUILT_OTHER if why is None else t.EXPLAIN_YOUR_CHOICE.format(why=html.escape(why))
        parts.append(markup.quote(t.EXPLAIN_WRONG_OPTION.format(option=label(a["mine"]))) + "\n" + said)
    if a["heard_miss"]:
        parts.append(t.EXPLAIN_HEARD_MISS)
    if a["others"]:
        over = t.EXPLAIN_MISTAKES if built else t.EXPLAIN_OTHERS if len(a["others"]) > 1 else t.EXPLAIN_OTHER
        items = [t.EXPLAIN_OTHER_OPTION.format(option=label(o), why=html.escape(o["why"])) for o in a["others"]]
        parts.append(markup.quote(over + "\n" + "\n\n".join(items), expandable=True))
    if a["gloss"] is not None:
        gloss = f"{a['gloss']['word']} — {a['gloss']['translation']}"
        parts.append(t.EXPLAIN_GLOSS.format(gloss=html.escape(gloss)))
    return "\n\n".join(parts)


@pytest.mark.parametrize("option", [0, 1, None])
@pytest.mark.parametrize(
    ("level", "ui", "explain"),
    [(Level.A1, "ru", "ru"), (Level.B1, "ru", "ru"), (Level.B1, "en", "ru"), (Level.B2, "ru", "en")],
)
@pytest.mark.parametrize("kind", [ExerciseKind.FILL_GAP, ExerciseKind.PICK_SENTENCE])
async def test_an_explanation_says_what_the_bot_s_says(harness, level, ui, explain, kind, option):
    """The bot asked, he answered in the app, and a tap in the chat shows the same explanation there."""
    await of_kind(harness, harness.content.tmap.at(level)[0].id, kind, gloss="to be <over> — кончиться & всё")
    nb = new_notebook(level, harness.content.tmap)
    learner = await make_learner(harness.pool, harness.content, nb=nb, language_code=ui, explain_lang=explain)
    await harness.say(UID, "/today")
    asked = harness.last(UID)
    phone = await App(harness).phone_of(learner.id)
    question = await phone.next()
    answered = await phone.answer(question, option)
    assert answered["outcome"] == {0: "right", 1: "wrong", None: "dont_know"}[option]
    assert (answered["mine"] is not None) == (option == 1) and len(answered["others"]) == (1 if option == 1 else 2) + (
        len(question["options"]) - 3
    )
    assert (answered["full"]["filled"] is not None) == (kind is ExerciseKind.FILL_GAP)
    assert (answered["theme"]["term"] is not None) == (level is Level.B1 and ui == "ru")
    await harness.tap(UID, Ans(s=question["serial"], o=0).pack(), message_id=asked.message_id)
    [shown] = [each for each in harness.chat(UID) if each.message_id == asked.message_id]
    assert shown.text == as_the_bot_writes(answered, texts.of(ui))


@pytest.mark.parametrize("by_ear", [False, True])
@pytest.mark.parametrize("said", [RIGHT, WRONG_ARE, ALSO, PLAIN, None])
async def test_a_sentence_he_built_is_judged_and_explained_as_in_the_bot(harness, said, by_ear):
    app = App(harness)
    if by_ear:
        phone, question = await heard(harness, app)
    else:
        await with_tiles(harness.pool, harness.content)
        learner = await make_learner(harness.pool, harness.content, nb=practised(harness.content))
        phone = await app.phone_of(learner.id)
        question = await phone.next()
    harness.clock.advance(timedelta(minutes=1))
    await harness.say(UID, "/today")
    asked = harness.last(UID)
    path = f"/questions/{question['serial']}/answer"
    answered = await phone.post(path, {"dont_know": True} if said is None else {"built": order(said)})
    assert answered["outcome"] == {RIGHT: "right", ALSO: "right", None: "dont_know"}.get(said, "wrong")
    assert (answered["also"] is not None) == (said == ALSO) and answered["heard_miss"] == (
        by_ear and answered["outcome"] != "right"
    )
    assert (answered["meaning"] is not None) == by_ear and (answered["sound"] is None) == by_ear or not by_ear
    if said == PLAIN:
        assert answered["mine"] == {"text": PLAIN, "reading": None, "why": None}
    elif said == WRONG_ARE:
        assert answered["mine"]["text"] == WRONG_ARE and answered["mine"]["why"]
    else:
        assert answered["mine"] is None
    await harness.tap(UID, Ans(s=question["serial"], o=BUILT).pack(), message_id=asked.message_id)
    [shown] = [each for each in harness.chat(UID) if each.message_id == asked.message_id]
    assert shown.text == as_the_bot_writes(answered, texts_ru, built=True)
    [call] = await fetch(harness, "select args from coach.engine_call where name = 'record_answer'")
    assert call["args"].get("heard", False) == by_ear


async def test_what_he_built_in_the_chat_gives_way_to_what_he_hands_in_from_the_app(harness):
    await with_tiles(harness.pool, harness.content)
    learner = await make_learner(harness.pool, harness.content, nb=practised(harness.content))
    await harness.say(UID, "/today")
    asked = harness.last(UID)
    for i in order(WRONG_ARE)[:3]:
        await harness.tap(UID, Tile(s=1, i=i).pack(), message_id=asked.message_id)
    phone = await App(harness).phone_of(learner.id)
    answered = await phone.post("/questions/1/answer", {"built": order(RIGHT)})
    assert answered["outcome"] == "right" and not answered["again"]
    [row] = await fetch(harness, "select built from coach.sent")
    assert row["built"] == order(RIGHT)


async def test_only_another_answer_than_the_one_that_counts_is_told_that_it_comes_late(harness):
    """The same one once more is his phone's, which never heard what came of the first: it gets just that."""
    learner = await make_learner(harness.pool, harness.content)
    phone = await App(harness).phone_of(learner.id)
    for counts, others in ((0, (1, None)), (2, (0, 1, None)), (None, (0, 3))):
        question = await phone.next()
        answered = await phone.answer(question, counts)
        assert not answered["again"] and await phone.answer(question, counts) == answered
        for other in others:
            assert await phone.answer(question, other) == {**answered, "again": True}


async def test_a_sentence_handed_in_once_more_is_the_same_only_word_for_word(harness):
    await with_tiles(harness.pool, harness.content)
    learner = await make_learner(harness.pool, harness.content, nb=practised(harness.content))
    phone = await App(harness).phone_of(learner.id)
    for counts, other in (
        ({"built": order(WRONG_ARE)}, {"built": order(RIGHT)}),
        ({"built": order(RIGHT)}, {"dont_know": True}),
        ({"dont_know": True}, {"built": order(RIGHT)}),
    ):
        path = f"/questions/{(await phone.next())['serial']}/answer"
        answered = await phone.post(path, counts)
        assert not answered["again"] and await phone.post(path, counts) == answered
        assert await phone.post(path, other) == {**answered, "again": True}
        harness.clock.advance(DAY)


# ---- what is refused


@pytest.mark.parametrize(
    "said",
    [
        {},
        {"option": 3},
        {"option": -1},
        {"option": 8},
        {"option": 9},
        {"option": "0"},
        {"option": 0.0},
        {"option": True},
        {"option": None},
        {"built": [0]},
        {"dont_know": False},
        {"option": 0, "dont_know": True},
        {"option": 0, "built": None},
    ],
)
async def test_an_answer_that_fits_no_button_is_refused_and_changes_nothing(harness, said):
    learner = await make_learner(harness.pool, harness.content)
    theme_id = harness.content.tmap.at(Level.B1)[0].id
    async with harness.pool.connection() as conn:
        options = "body = jsonb_set(body, '{options}', (body -> 'options') - 3)"
        await conn.execute(f"update coach.exercise set {options} where theme_id = %s", (theme_id,))  # three are left
    phone = await App(harness).phone_of(learner.id)
    question = await phone.next()
    assert len(question["options"]) == 3
    assert await phone.post(f"/questions/{question['serial']}/answer", said, status=400) == {"error": "bad"}
    [row] = await fetch(harness, "select answered_at from coach.sent")
    assert row["answered_at"] is None


@pytest.mark.parametrize(
    "said",
    [{"option": 1}, {"built": []}, {"built": order("my laptop is")}, {"built": [0, 0, 1, 2]}, {"built": [0, 1, 2, 7]}]
    + [{"built": [0, 1, 2, -1]}, {"built": list(range(8))}, {"built": [0, 1, 2, "3"]}, {"built": None}],
)
async def test_a_sentence_no_buttons_could_make_is_refused(harness, said):
    await with_tiles(harness.pool, harness.content)
    learner = await make_learner(harness.pool, harness.content, nb=practised(harness.content))
    phone = await App(harness).phone_of(learner.id)
    question = await phone.next()
    assert (question["fewest"], len(question["tiles"])) == (4, 7)
    assert await phone.post(f"/questions/{question['serial']}/answer", said, status=400) == {"error": "bad"}
    [row] = await fetch(harness, "select answered_at, built from coach.sent")
    assert row["answered_at"] is None and row["built"] == []


async def test_a_question_that_is_not_his_or_nobody_s_is_gone(harness):
    first = await make_learner(harness.pool, harness.content)
    second = await make_learner(harness.pool, harness.content, tg_user_id=1002)
    app = App(harness)
    await (await app.phone_of(first.id)).next()
    phone = await app.phone_of(second.id)
    for serial in ("1", "77", str(2**31), "9" * 40, "x", "-1", "1.0", "²", "%00"):
        answered = await phone.send("POST", f"/questions/{serial}/answer", {"option": 0})
        assert (answered.status_code, answered.json()) == (404, {"error": "gone"}), serial
    for method, path in (("GET", "rule"), ("POST", "report"), ("POST", "cannot-listen")):
        assert await phone.ask(method, f"/questions/1/{path}", status=404) == {"error": "gone"}


async def test_yesterday_s_question_is_answered_late_and_an_older_one_has_expired(harness):
    learner = await make_learner(harness.pool, harness.content)
    phone = await App(harness).phone_of(learner.id)
    question = await phone.next()
    harness.clock.advance(DAY)
    fresh = await phone.next()
    late = await phone.answer(question)
    assert late["outcome"] == "right" and not late["again"] and late["today"]["done"] == 0
    assert (await phone.next())["serial"] == fresh["serial"]
    harness.clock.advance(2 * DAY)
    for _ in range(2):
        assert await phone.answer(fresh, status=410) == {"error": "expired"}
    await phone.post(f"/questions/{fresh['serial']}/cannot-listen", status=409)
    assert (await phone.answer(question, 1))["again"]


async def test_a_question_of_the_language_he_left_waits_for_it(harness):
    await load_courses(harness.pool, T0, "es")
    learner = await make_learner(harness.pool, harness.content)
    app = App(harness)
    phone = await app.phone_of(learner.id)
    question = await phone.next()
    await harness.tap(UID, Prof(k="course", v="es-A0").pack(), message_id=1)
    assert (await phone.get("/home"))["me"]["course"] == "es"
    refused = await phone.answer(question, status=409)
    assert refused["error"] == "old" and "английск" in refused["text"]
    assert (await phone.next())["lang"] == "es"


async def test_new_learners_of_the_app_take_no_exercise_from_the_others(harness):
    """Learners with the same interests get the same questions, so two of them can report the same ones."""
    app = App(harness)
    asked = []
    for _ in range(3):
        phone = app.phone()
        await phone.begin()
        asked.append([])
        while (question := (await phone.post("/next"))["question"]) is not None:
            asked[-1].append((question["sentence"], question["options"]))
            await phone.answer(question)
            said = await phone.post(f"/questions/{question['serial']}/report")
            assert said == {"toast": texts_ru.TOAST_REPORT_TAKEN}
    assert asked[0] == asked[1] == asked[2] and len(asked[0]) == 3
    assert await fetch(harness, "select 1 from coach.exercise where status <> 'live'") == []
    told = await numbers.read(harness.pool, harness.clock() + timedelta(minutes=1))
    assert told.reports.week == 9 and [line.reports.week for line in told.reported] == [3, 3, 3]  # he still sees them


# ---- the rule


async def test_the_rule_of_a_question_and_of_a_theme(harness):
    await load_courses(harness.pool, T0, "es")
    learner = await make_learner(harness.pool, harness.content)
    phone = await App(harness).phone_of(learner.id)
    question = await phone.next()
    rule = await phone.get(f"/questions/{question['serial']}/rule")
    assert rule == question["card"] == await phone.get(f"/themes/{rule['theme']}/rule")
    for unknown in ("es-a0-t1", "nothing", "a0-to-be%20", "..%2f"):
        answer = await phone.send("GET", f"/themes/{unknown}/rule")
        assert answer.status_code == 404
    async with harness.pool.connection() as conn:
        await conn.execute("update coach.sent set purpose = 'review', request = request || '{\"purpose\": \"review\"}'")
    assert await phone.get(f"/questions/{question['serial']}/rule", status=409) == {"error": "old"}


# ---- the day


async def test_the_first_day_from_his_first_question_to_the_settings(harness):
    phone = App(harness).phone()
    home = await phone.begin("B1")
    assert (home["today"]["total"], home["today"]["done"], home["today"]["finished"]) == (3, 0, False)
    for n, option in ((1, 1), (2, 0), (3, 0)):
        question = await phone.next()
        answered = await phone.answer(question, option)
        assert (answered["today"]["done"], answered["today"]["finished"]) == (n, n == 3)
        assert not answered["extras"]  # he was promised three questions
        assert answered["cards"] == []
    today = answered["today"]
    assert today["settings_due"] and today["extras"] and (today["answered"], today["right"]) == (3, 2)
    assert (today["streak"], today["record"], today["freezes"]) == (1, 1, 1)
    asked = await phone.post("/next")
    assert asked["question"]["purpose"] == "extra" and asked["today"]["settings_due"]
    done = await phone.patch({"first": True, "questions": 5, "time": "19:30", "zone": "Europe/Riga"})
    assert done["toast"] == bare(texts_ru.ONB_DONE.format(time="19:30").replace(texts_ru.IN_MENU, ""))
    assert (done["me"]["questions"], done["me"]["questions_next"], done["me"]["time"]) == (3, 5, "19:30")
    assert done["today"]["next_at"] == "2026-12-07T19:30:00+02:00" and not done["today"]["settings_due"]
    [row] = await fetch(harness, "select setup_step, day_card_day, local_time, zone from coach.learner")
    assert (row["setup_step"], row["day_card_day"], row["zone"]) == (None, 1, "Europe/Riga")
    steps = await fetch(harness, "select data from coach.event where kind = 'onboarding_step' order by id")
    assert steps[-1]["data"] == {"step": "settings"}
    [ended] = await fetch(harness, "select data from coach.event where kind = 'day_completed'")
    assert ended["data"] == {"day": 1}


@pytest.mark.parametrize("day", [1, 3, 4, 7])
async def test_the_settings_are_asked_after_his_first_set_on_whatever_day_he_does_it(harness, day):
    """As in the bot: left unanswered they are asked again in his first days alone."""
    phone = App(harness).phone()
    await phone.begin()
    await phone.answer(await phone.next())
    harness.clock.advance((day - 1) * DAY)
    for _ in range(3 if day > 1 else 2):
        question = await phone.next()
        answered = await phone.answer(question)
    assert await phone.answer(question) == answered  # its first answer was lost on the way
    [ended] = await fetch(harness, "select data from coach.event where kind = 'day_completed'")
    assert ended["data"] == {"day": day}
    home = await phone.get("/home")
    assert answered["today"] == home["today"] and home["today"]["finished"] and home["today"]["day"] == day
    assert home["today"]["settings_due"]
    assert (await phone.post("/next"))["today"]["settings_due"] == (day <= 3)
    await phone.patch({"first": True, "questions": 3, "time": "19:00"})
    assert not (await phone.get("/home"))["today"]["settings_due"]


async def test_the_set_done_there_is_one_more_until_there_is_none(harness):
    learner = await make_learner(harness.pool, harness.content)
    phone = await App(harness).phone_of(learner.id)
    last = await phone.finish_day()
    assert last["today"]["finished"] and last["today"]["more"] and last["cards"] == []
    [row] = await fetch(harness, "select day_card_day, notified_day from coach.learner")
    assert (row["day_card_day"], row["notified_day"]) == (1, 1)
    nothing = await phone.post("/next")
    assert nothing["question"] is None and nothing["toast"] is None and nothing["cards"] == []
    asked = 0
    while (more := await phone.post("/more"))["question"] is not None:
        assert more["today"]["more"], "the way back to the question that is open"
        assert (await phone.post("/next"))["question"] == more["question"]
        await phone.answer(more["question"])
        asked += 1
    assert asked == FIXTURE_PER_THEME - 3 and not more["today"]["more"]  # all the theme has
    assert more["toast"] == texts_ru.TOAST_NOTHING_MORE
    days = await fetch(harness, "select 1 from coach.event where kind = 'day_completed'")
    assert len(days) == 1


async def test_an_offer_that_comes_with_the_last_answer_of_the_day_comes_once(harness):
    nb = replace(new_notebook(Level.B1, harness.content.tmap), day=8, counters=LevelCounters(down=100))
    nb = replace(nb, today=replace(nb.today, served_main=2, answered=2))
    learner = await make_learner(harness.pool, harness.content, nb=nb)
    phone = await App(harness).phone_of(learner.id)
    answered = await phone.answer(await phone.next(), 1)
    [offer] = answered["cards"]
    assert answered["today"]["finished"] and [button["act"] for button in offer["buttons"]] == ["d:1", "d:0"]
    assert (await phone.get("/home"))["cards"] == [offer]


async def test_the_extras_come_next_and_may_be_put_off(harness):
    learner = await make_learner(harness.pool, harness.content)
    phone = await App(harness).phone_of(learner.id)
    answered = await phone.answer(await phone.next(), 1)
    assert answered["extras"] and answered["today"]["extras"] == 2
    assert (await phone.post("/later"))["question"]["purpose"] == "main"
    again = await phone.answer({"serial": 1})
    assert not again["extras"] and again["today"]["extras"] == 2
    await phone.answer(await phone.next())
    await phone.answer(await phone.next())
    assert (await phone.next())["purpose"] == "extra"


# ---- what opens the day


@pytest.mark.parametrize(("freezes", "note"), [(0, "BROKEN"), (1, "FREEZE")])
async def test_what_became_of_his_streak_stands_over_the_day_s_first_question_once(harness, freezes, note):
    nb = replace(new_notebook(Level.B1, harness.content.tmap), day=9, streak=Streak(6, 8, freezes))
    learner = await make_learner(harness.pool, harness.content, nb=nb)
    phone = await App(harness).phone_of(learner.id)
    harness.clock.advance(DAY)  # nothing was answered on day 9
    home = await phone.get("/home")
    assert home["today"]["day"] == 10 and home["today"]["streak"] == (0 if note == "BROKEN" else 6)
    question = await phone.next()
    told = {"BROKEN": texts_ru.STREAK_NOTE_BROKEN.format(longest=8), "FREEZE": texts_ru.STREAK_NOTE_FREEZE}
    assert question["note"] == told[note]
    await phone.answer(question)
    assert (await phone.next())["note"] is None


async def test_the_day_s_line_is_there_until_the_first_question_is_asked(harness):
    learner = await make_learner(harness.pool, harness.content)
    phone = await App(harness).phone_of(learner.id)
    assert (await phone.get("/home"))["today"]["line"] is None  # nothing to tell on the first day
    await phone.finish_day()
    harness.clock.advance(DAY)
    line = (await phone.get("/home"))["today"]["line"]
    assert line.startswith(texts_ru.DAY_LINE_SECOND_DAY) and "3 из 3" in line
    assert (await phone.get("/home"))["today"]["line"] == line
    calls = await fetch(harness, "select name from coach.engine_call order by seq")
    assert calls[-1]["name"] == "begin_day"  # it only looked at what would be asked
    asked = await phone.post("/next")
    assert asked["today"]["line"] is None and asked["question"]["note"] is None
    assert (await phone.get("/home"))["today"]["line"] is None
