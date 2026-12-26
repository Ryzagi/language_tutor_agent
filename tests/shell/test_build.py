"""Sentences built from word buttons: what the buttons make, which questions are built, and a learner building one."""

import asyncio
from dataclasses import replace
from datetime import timedelta
from itertools import cycle
from typing import Any

import pytest
from aiogram.exceptions import TelegramNetworkError
from aiogram.methods import AnswerCallbackQuery, EditMessageText
from psycopg.types.json import Jsonb

from coach.ai.ask_prompt import ask_prompt
from coach.bot.sender import BOARD_SECONDS
from coach.content.demo import demo_exercises, demo_themes
from coach.content.fixture import fixture_exercises, fixture_placement, fixture_themes
from coach.content.languages import ENGLISH
from coach.content.model import Exercise, ExerciseKind, Option
from coach.content.packs import pack_content, pack_languages, read_pack
from coach.content.tiles import TILES, Built, enough, judge, makes, read_tiles, spare, tile_faults, words
from coach.engine.levels import Level
from coach.engine.notebook import ExerciseRequest, Notebook, Outcome, Purpose, progress_of, with_progress
from coach.engine.rules import RULES
from coach.engine.session import new_notebook
from coach.render import texts_en, texts_ru
from coach.render.callbacks import Ans, Tile
from coach.render.exercise import build_screen, tile_rows
from coach.store import stock
from coach.store.content import replace_content
from coach.store.learners import learner_tx
from coach.store.reports import auto_hide
from tests.shell.conftest import T0, make_learner

UID = 1001
BUILT, DONT_KNOW = 8, 9  # the option indexes of the sentence he built and of "I don't know"
TILES_SHOWN = ("old", "my", "are", "very", "laptop", "is", "really")
RIGHT, WRONG_ARE, WRONG_NONE = "My laptop is very old.", "My laptop are very old.", "My laptop very old."
ALSO = "My laptop is really old."


def exercise(**changes: Any) -> Exercise:
    options = (
        Option(WRONG_ARE, False, "t1", "Are — для нескольких.", "Are is for two or more."),
        Option(RIGHT, True, None, "Один ноутбук: is.", "One laptop: is."),
        Option(WRONG_NONE, False, "t2", "Нужен глагол.", "A verb is needed."),
    )
    cue = "Как сказать: «Мой ноутбук очень старый»?"
    made = Exercise(1, "k", "th", ExerciseKind.PICK_SENTENCE, "general", False, cue, RIGHT, options, None, None, None)
    return replace(made, **{"tiles": TILES_SHOWN, "also": (ALSO,), **changes})


def order(text: str) -> list[int]:
    """The buttons of ``TILES_SHOWN`` that make ``text``, in order."""
    return [TILES_SHOWN.index(word) for word in words(text)]


def test_sentences_are_compared_by_their_words_alone():
    assert words("Wow, it’s 7:30 already!") == ("wow", "it's", "7:30", "already")
    assert words("我是学生。") == ("我", "是", "学", "生")


@pytest.mark.parametrize(
    ("said", "option", "also"),
    [
        (RIGHT, 1, False),
        (WRONG_ARE, 0, False),
        (WRONG_NONE, 2, False),
        (ALSO, 1, True),
        ("Old my laptop is", None, False),
    ],
)
def test_what_he_built_is_an_option_another_right_sentence_or_neither(said, option, also):
    assert judge(exercise(), order(said)) == Built(said.rstrip("."), option, also)


def test_a_sentence_is_handed_in_once_it_is_as_long_as_the_shortest_option():
    assert [enough(exercise(), order(RIGHT)[:n]) for n in range(1, 6)] == [False, False, False, True, True]


def test_tiles_of_several_words_make_a_sentence_too():
    assert makes(["to the clinic", "go", "I", "to"], "I go to the clinic")
    assert not makes(["to the clinic", "go", "I"], "I go the clinic")
    assert spare(exercise()) and not spare(exercise(tiles=("my laptop", "is", "very", "old")))


def test_a_row_holds_as_many_buttons_as_its_widest_word_allows():
    assert tile_rows(["a", "an", "the", "is", "are"]) == [(0, 1, 2, 3), (4,)]
    assert tile_rows(["laptop", "is", "remember", "the"]) == [(0, 1, 2), (3,)]
    assert tile_rows(["at the airport", "is", "it"]) == [(0, 1), (2,)]
    assert tile_rows(["I", "the kids next door"]) == [(0,), (1,)]


@pytest.mark.parametrize("t", [texts_ru, texts_en])
def test_the_screen_keeps_every_button_in_its_place_while_he_builds(t):
    ex = exercise()
    empty, begun, whole = (build_screen(ex, 5, order(RIGHT)[:n], rule_button=True, t=t) for n in (0, 2, 5))
    assert "_____" in empty.text and "<b>My laptop</b>" in begun.text and "<b>My laptop is very old</b>" in whole.text
    grid = len(tile_rows(ex.tiles))
    shown = [[b.text for row in s.rows[:grid] for b in row] for s in (empty, begun, whole)]
    assert shown[0] == list(TILES_SHOWN) and shown[1] == ["old", "·", "are", "very", "·", "is", "really"]
    assert [b.data for row in empty.rows[:grid] for b in row] == [b.data for row in whole.rows[:grid] for b in row]
    assert [[b.text for b in row] for row in begun.rows[grid:-1]] == [[t.BUTTON_BUILD_UNDO]]
    short = build_screen(exercise(also=("My laptop",)), 5, order("my laptop"), rule_button=True, t=t)
    assert t.BUTTON_BUILD_DONE in [b.text for row in short.rows for b in row]  # a right one shorter than every option
    assert [[b.text for b in row] for row in whole.rows[grid:-1]] == [[t.BUTTON_BUILD_UNDO, t.BUTTON_BUILD_DONE]]
    assert len(empty.rows) == grid + 1 and t.BUILD_HINT_SPARE in empty.text


# ---- which questions are built


async def with_tiles(pool: Any, content: Any, **changes: Any) -> str:
    """Every exercise of the first B1 theme made the one of ``exercise``, its tags the theme's; the theme's id."""
    theme = content.tmap.at(Level.B1)[0]
    ex = exercise(**changes)
    tags = cycle(theme.tags)
    options = [
        {
            "text": o.text,
            "right": o.right,
            "tag": None if o.right else next(tags),
            "why_ru": o.why_ru,
            "why_en": o.why_en,
        }
        for o in ex.options
    ]
    body = {"sentence": ex.sentence, "full_sentence": ex.full_sentence, "options": options, "translation_ru": None}
    body |= {"gloss": None, "term_en": None, "tiles": list(ex.tiles), "also": list(ex.also)}
    async with pool.connection() as conn:
        await conn.execute(
            "update coach.exercise set body = %s, kind = 'pick_sentence' where theme_id = %s", (Jsonb(body), theme.id)
        )
    return theme.id


def practised(content: Any, answers: int = RULES.build_from_answer) -> Notebook:
    nb = new_notebook(Level.B1, content.tmap)
    theme_id = content.tmap.at(Level.B1)[0].id
    return with_progress(nb, replace(progress_of(nb, theme_id), main_answers=answers))


@pytest.mark.parametrize(
    ("purpose", "answers", "built"),
    [
        (Purpose.MAIN, 2, None),
        (Purpose.MAIN, 3, ()),
        (Purpose.ONE_MORE, 3, ()),
        (Purpose.REVIEW, 0, ()),
        (Purpose.TEST_OUT, 5, None),
        (Purpose.LEVEL_UP_CHECK, 5, None),
        (Purpose.SPOT_CHECK, 5, None),
    ],
)
async def test_he_builds_after_some_practice_and_in_reviews(pool, content, contents, purpose, answers, built):
    theme_id = await with_tiles(pool, content)
    await make_learner(pool, content, nb=practised(content, answers))
    async with learner_tx(pool, contents, UID, T0) as tx:
        sent = await stock.reserve(tx, ExerciseRequest(theme_id, purpose, serial=1))
        assert sent is not None and sent.built == built


async def test_an_exercise_without_tiles_is_picked_from_its_options(pool, content, contents):
    await make_learner(pool, content, nb=practised(content))
    async with learner_tx(pool, contents, UID, T0) as tx:
        sent = await stock.reserve(tx, ExerciseRequest(content.tmap.at(Level.B1)[0].id, Purpose.MAIN, serial=1))
        assert sent is not None and sent.built is None


# ---- a learner builds


async def row(pool: Any) -> dict[str, Any]:
    async with pool.connection() as conn:
        return await (
            await conn.execute("select built, outcome, option_index, counter_before, counter_after from coach.sent")
        ).fetchone()


async def question(harness: Any, **changes: Any) -> int:
    """His question to build, asked for; the id of its message."""
    await with_tiles(harness.pool, harness.content, **changes)
    await make_learner(harness.pool, harness.content, nb=practised(harness.content))
    await harness.say(UID, "/today")
    shown = harness.last(UID)
    assert texts_ru.KIND_BUILD in shown.text
    return shown.message_id


async def tap_words(harness: Any, message_id: int, text: str) -> None:
    for i in order(text):
        await harness.tap(UID, Tile(s=1, i=i).pack(), message_id=message_id)


def toast(calls: list[Any]) -> str | None:
    return next(c.text for c in calls if isinstance(c, AnswerCallbackQuery))


async def test_he_builds_the_right_sentence(harness):
    message_id = await question(harness)
    await tap_words(harness, message_id, RIGHT)
    assert "<b>My laptop is very old</b>" in harness.last(UID).text
    assert (await row(harness.pool))["outcome"] is None  # a word is no answer
    await harness.tap(UID, Ans(s=1, o=BUILT).pack(), message_id=message_id)
    said = harness.last(UID).text
    assert texts_ru.EXPLAIN_RIGHT in said and "❌" not in said and texts_ru.EXPLAIN_MISTAKES in said
    assert (await row(harness.pool)) | {"counter_before": 0} == {
        "built": order(RIGHT),
        "outcome": "right",
        "option_index": 1,
        "counter_before": 0,
        "counter_after": 1,
    }


async def test_a_known_mistake_he_builds_is_explained_as_that_option(harness):
    message_id = await question(harness)
    await tap_words(harness, message_id, WRONG_ARE)
    await harness.tap(UID, Ans(s=1, o=BUILT).pack(), message_id=message_id)
    said = harness.last(UID).text
    assert texts_ru.EXPLAIN_WRONG in said and f"❌ {WRONG_ARE}" in said and "Are — для нескольких." in said
    held = await row(harness.pool)
    assert (held["outcome"], held["option_index"]) == ("wrong", 0)
    async with harness.pool.connection() as conn:
        call = await (
            await conn.execute(
                "select args ->> 'chosen_tag' as tag from coach.engine_call where name = 'record_answer'"
            )
        ).fetchone()
    assert call["tag"] == harness.content.tmap.at(Level.B1)[0].tags[0]


async def test_any_other_wrong_sentence_is_shown_beside_the_right_one(harness):
    message_id = await question(harness)
    await tap_words(harness, message_id, "Old my laptop is")
    await harness.tap(UID, Ans(s=1, o=BUILT).pack(), message_id=message_id)
    said = harness.last(UID).text
    assert "❌ Old my laptop is" in said and texts_ru.EXPLAIN_BUILT_OTHER in said and texts_ru.EXPLAIN_WRONG in said
    held = await row(harness.pool)
    assert (held["outcome"], held["option_index"]) == ("wrong", None)
    calls = await harness.tap(UID, Ans(s=1, o=BUILT).pack(), message_id=message_id)  # tapped again: the same card
    assert toast(calls) == texts_ru.TOAST_ALREADY_ANSWERED and harness.last(UID).text == said


async def test_another_right_sentence_counts_and_is_named(harness):
    message_id = await question(harness)
    await tap_words(harness, message_id, ALSO)
    await harness.tap(UID, Ans(s=1, o=BUILT).pack(), message_id=message_id)
    said = harness.last(UID).text
    assert texts_ru.EXPLAIN_RIGHT in said
    assert texts_ru.EXPLAIN_BUILT_ALSO.format(built="My laptop is really old") in said
    assert (await row(harness.pool))["outcome"] == "right"


async def test_he_may_say_that_he_does_not_know_with_words_tapped(harness):
    message_id = await question(harness)
    await tap_words(harness, message_id, "my laptop")
    await harness.tap(UID, Ans(s=1, o=DONT_KNOW).pack(), message_id=message_id)
    said = harness.last(UID).text
    assert texts_ru.EXPLAIN_DONT_KNOW in said and "❌" not in said
    assert (await row(harness.pool))["outcome"] == "dont_know"
    await harness.tap(UID, Ans(s=1, o=DONT_KNOW).pack(), message_id=message_id)
    assert harness.last(UID).text == said


async def test_a_word_is_taken_back_and_one_tapped_twice_counts_once(harness):
    message_id = await question(harness)
    await tap_words(harness, message_id, "my are")
    await harness.tap(UID, Tile(s=1, i=TILES_SHOWN.index("are")).pack(), message_id=message_id)  # delivered twice
    assert (await row(harness.pool))["built"] == order("my are")
    await harness.tap(UID, Tile(s=1, i=-1).pack(), message_id=message_id)
    assert (await row(harness.pool))["built"] == order("my") and "<b>My</b>" in harness.last(UID).text
    for _ in range(2):  # nothing is left to take back at the second
        await harness.tap(UID, Tile(s=1, i=-1).pack(), message_id=message_id)
    assert (await row(harness.pool))["built"] == [] and "_____" in harness.last(UID).text
    await harness.tap(UID, Tile(s=1, i=7).pack(), message_id=message_id)  # there is no such word
    assert (await row(harness.pool))["built"] == []


async def test_words_tapped_faster_than_the_message_is_drawn_are_all_kept(harness):
    message_id = await question(harness)
    before = len([c for c in harness.calls if isinstance(c, EditMessageText)])
    await asyncio.gather(*(harness.tap(UID, Tile(s=1, i=i).pack(), message_id=message_id) for i in order(RIGHT)))
    assert sorted((await row(harness.pool))["built"]) == sorted(order(RIGHT))
    edits = [c for c in harness.calls if isinstance(c, EditMessageText)][before:]
    assert len(edits) < len(order(RIGHT))  # a tap with another behind it draws nothing
    built = (await row(harness.pool))["built"]
    assert judge(exercise(), built).text in edits[-1].text
    assert len([c for c in harness.calls if isinstance(c, AnswerCallbackQuery)]) == len(order(RIGHT))


@pytest.fixture
def slow_redraw(harness, monkeypatch):
    """Arms the next redraw of a board: it is drawn, and its answer comes once the second event is set."""
    held, go_on, armed = asyncio.Event(), asyncio.Event(), []
    real = harness.session.make_request

    async def make_request(bot: Any, method: Any, timeout: int | None = None) -> Any:
        if armed and isinstance(method, EditMessageText) and texts_ru.KIND_BUILD in method.text:
            armed.clear()
            held.set()
            await go_on.wait()
        return await real(bot, method, timeout)

    monkeypatch.setattr(harness.session, "make_request", make_request)
    return lambda: armed.append(1) or (held, go_on)


async def test_a_sentence_handed_in_waits_for_the_words_tapped_before_it(harness, slow_redraw):
    message_id = await question(harness)
    *begun, fourth, fifth = order(RIGHT)
    for i in begun:
        await harness.tap(UID, Tile(s=1, i=i).pack(), message_id=message_id)
    held, go_on = slow_redraw()
    taps = [asyncio.create_task(harness.tap(UID, Tile(s=1, i=fourth).pack(), message_id=message_id))]
    await held.wait()  # the fourth word is drawn as far as he sees, and the bot still waits for Telegram
    for data in (Tile(s=1, i=fifth), Ans(s=1, o=BUILT)):
        taps.append(asyncio.create_task(harness.tap(UID, data.pack(), message_id=message_id)))
        await asyncio.sleep(0.05)
    assert (await row(harness.pool))["outcome"] is None
    go_on.set()
    await asyncio.gather(*taps)
    held_row = await row(harness.pool)
    assert (held_row["built"], held_row["outcome"]) == (order(RIGHT), "right")
    edits = [c.text for c in harness.calls if isinstance(c, EditMessageText)]
    assert texts_ru.EXPLAIN_RIGHT in edits[-1]  # the explanation is drawn last, and stays
    assert "<b>My laptop is very old</b>" in edits[-2]  # the hand-in behind the fifth word does not leave it undrawn


async def test_a_word_tapped_while_the_sentence_is_judged_stays_out_of_it(harness, monkeypatch):
    message_id = await question(harness)
    await tap_words(harness, message_id, RIGHT)
    real, late = stock.mark_answered, []

    async def marked(*args: Any) -> Any:
        spare_word = TILES_SHOWN.index("really")
        late.append(asyncio.create_task(stock.place(harness.pool, UID, 1, message_id, spare_word)))
        await asyncio.sleep(0.1)
        return await real(*args)

    monkeypatch.setattr(stock, "mark_answered", marked)
    await harness.tap(UID, Ans(s=1, o=BUILT).pack(), message_id=message_id)
    assert await late[0] is None  # it waited, and found the question answered
    assert (await row(harness.pool))["built"] == order(RIGHT)


async def test_a_redraw_telegram_does_not_answer_is_given_up(harness, monkeypatch):
    message_id = await question(harness)
    real, waits = harness.session.make_request, []

    async def make_request(bot: Any, method: Any, timeout: int | None = None) -> Any:
        if isinstance(method, EditMessageText):
            waits.append(timeout)
            if len(waits) == 1:
                raise TelegramNetworkError(method=method, message="Request timeout error")
        return await real(bot, method, timeout)

    monkeypatch.setattr(harness.session, "make_request", make_request)
    await tap_words(harness, message_id, RIGHT)  # the first word's redraw fails, the next ones draw it too
    await harness.tap(UID, Ans(s=1, o=BUILT).pack(), message_id=message_id)
    assert waits[:5] == [BOARD_SECONDS] * 5 and waits[5] != BOARD_SECONDS
    assert (await row(harness.pool))["outcome"] == "right"


async def test_an_unbuilt_sentence_is_not_handed_in_and_an_option_is_no_answer_to_it(harness):
    message_id = await question(harness)
    calls = await harness.tap(UID, Ans(s=1, o=BUILT).pack(), message_id=message_id)
    assert toast(calls) == texts_ru.TOAST_BUILD_FIRST
    calls = await harness.tap(UID, Ans(s=1, o=1).pack(), message_id=message_id)
    assert toast(calls) == texts_ru.TOAST_OLD_BUTTON
    assert (await row(harness.pool))["outcome"] is None


async def test_the_question_sent_again_keeps_his_words_and_the_older_message_is_old(harness):
    message_id = await question(harness)
    await tap_words(harness, message_id, "my laptop")
    harness.clock.advance(timedelta(minutes=1))
    await harness.say(UID, "/today")
    again = harness.last(UID)
    assert again.message_id != message_id and "<b>My laptop</b>" in again.text
    calls = await harness.tap(UID, Tile(s=1, i=0).pack(), message_id=message_id)
    assert toast(calls) == texts_ru.TOAST_OLD_BUTTON
    assert (await row(harness.pool))["built"] == order("my laptop")


async def test_a_word_of_an_answered_question_or_of_no_question_is_an_old_button(harness):
    message_id = await question(harness)
    await harness.tap(UID, Ans(s=1, o=DONT_KNOW).pack(), message_id=message_id)
    for data in (Tile(s=1, i=0), Tile(s=77, i=0)):
        calls = await harness.tap(UID, data.pack(), message_id=message_id)
        assert toast(calls) == texts_ru.TOAST_OLD_BUTTON
        assert not [c for c in calls if isinstance(c, EditMessageText)]


async def test_a_sentence_handed_in_too_late_has_expired(harness):
    message_id = await question(harness)
    await tap_words(harness, message_id, RIGHT)
    harness.clock.advance(timedelta(days=5))
    await harness.tap(UID, Ans(s=1, o=BUILT).pack(), message_id=message_id)
    edited = [c for c in harness.calls if isinstance(c, EditMessageText)][-1]
    assert texts_ru.QUESTION_EXPIRED in edited.text and "<b>My laptop is very old</b>" in edited.text


async def test_words_are_not_recorded_as_taps(harness):
    message_id = await question(harness)
    await tap_words(harness, message_id, RIGHT)
    await harness.tap(UID, Ans(s=1, o=BUILT).pack(), message_id=message_id)
    async with harness.pool.connection() as conn:
        rows = await (
            await conn.execute("select data from coach.event where kind in ('tap', 'answer') order by id")
        ).fetchall()
    assert [r["data"].get("b") or r["data"]["kind"] for r in rows if r["data"].get("b") != "cmd.today"] == [
        "answer",
        "build_sentence",
    ]


async def test_a_sentence_built_wrong_does_not_hide_the_exercise(pool, content, contents):
    theme_id = await with_tiles(pool, content)
    async with pool.connection() as conn:
        first = (
            await (
                await conn.execute("select min(id) as id from coach.exercise where theme_id = %s", (theme_id,))
            ).fetchone()
        )["id"]
    for n in range(3):
        learner = await make_learner(pool, content, tg_user_id=UID + n, nb=practised(content))
        async with pool.connection() as conn:
            await conn.execute(
                "insert into coach.sent (learner_id, serial, exercise_id, learner_day, purpose, request, sent_at,"
                " answered_at, outcome, built) values (%s, 1, %s, 1, 'review', '{}', %s, %s, 'wrong', '{0}')",
                (learner.id, first, T0, T0),
            )
    async with learner_tx(pool, contents, UID, T0) as tx:
        await auto_hide(tx, first)
    async with pool.connection() as conn:
        held = await (await conn.execute("select status from coach.exercise where id = %s", (first,))).fetchone()
    assert held["status"] == "live"


def test_the_coach_is_told_what_he_built(content):
    info = content.themes[content.tmap.at(Level.B1)[0].id]
    said = ask_prompt(
        exercise(), None, info, level=Level.B1, explain_lang="ru", question="Почему?", built="Old my laptop is"
    )
    assert "he built «Old my laptop is»" in said and "word buttons" in said and "I don't know" not in said
    said = ask_prompt(exercise(), 1, info, level=Level.B1, explain_lang="ru", question="Почему?", built=ALSO[:-1])
    assert "he built «My laptop is really old», which was accepted as right too" in said


# ---- a load that brings the tiles


async def test_an_exercise_that_gains_tiles_stays_the_one_he_was_sent(pool, content):
    theme_id = content.tmap.at(Level.B1)[0].id
    themes, families = fixture_themes()
    stock_before = fixture_exercises(themes)
    before = [ex for ex in stock_before if ex.theme_id == theme_id][:3]
    sent, hidden, changed = before
    await make_learner(pool, content)
    async with pool.connection() as conn:
        for n, ex in enumerate(before, 1):
            await conn.execute(
                "insert into coach.sent (learner_id, serial, exercise_id, learner_day, purpose, request, sent_at)"
                " select l.id, %s, e.id, 1, 'main', '{}', %s from coach.learner l, coach.exercise e where e.key = %s",
                (n, T0, ex.key),
            )
        await conn.execute("update coach.exercise set status = 'hidden' where key = %s", (hidden.key,))
        held = "select id, key, status, body ? 'tiles' as tiled from coach.exercise where theme_id = %s order by id"
        old = {r["key"]: r for r in await (await conn.execute(held, (theme_id,))).fetchall()}
        given = {
            ex.key: replace(ex, tiles=("a", "b", "c", "d"), sentence=ex.sentence + ("!" if ex is changed else ""))
            for ex in before
        }
        exercises = [given.get(ex.key, ex) for ex in stock_before]
        await replace_content(conn, themes, families, exercises, fixture_placement(themes), T0)
        new = {r["key"]: r for r in await (await conn.execute(held, (theme_id,))).fetchall()}
    assert new[sent.key] == old[sent.key] | {"tiled": True}
    assert new[hidden.key] == old[hidden.key] | {"tiled": True}  # it was reported: buttons do not bring it back
    assert new[changed.key]["status"] == "hidden" and not new[changed.key]["tiled"]  # another change is a new version
    assert [r["tiled"] for key, r in new.items() if key.startswith(f"{changed.key}~")] == [True]


# ---- the tiles of the packs


def course(lang: str) -> list[Exercise]:
    return demo_exercises(demo_themes()[0]) if lang == ENGLISH else pack_content(read_pack(lang)).exercises


def test_every_file_of_tiles_is_of_a_language_with_a_course():
    assert {path.stem for path in TILES.glob("*.json")} <= {ENGLISH, *pack_languages()}


@pytest.mark.parametrize("lang", [path.stem for path in sorted(TILES.glob("*.json"))])
def test_the_tiles_make_their_exercises_sentences(lang):
    by_sentence = {(ex.theme_id, ex.full_sentence): ex for ex in course(lang) if ex.kind is ExerciseKind.PICK_SENTENCE}
    entries = read_tiles(lang)
    keys = [(entry["theme"], entry["full"]) for entry in entries]
    assert len(set(keys)) == len(keys)
    faults = [
        (key, f) for key, entry in zip(keys, entries, strict=True) for f in tile_faults(entry, by_sentence.get(key))
    ]
    assert faults == []
    assert sum(bool(ex.tiles) for ex in by_sentence.values()) == len(entries)


@pytest.mark.parametrize(
    ("changes", "fault"),
    [
        ({"tiles": ("my laptop is", "very", "old")}, "3 tiles"),
        ({"tiles": ("my", "laptop", "is", "old", "are"), "also": ()}, "do not make"),
        ({"tiles": ("laptop is", "my", "very", "old"), "also": ()}, "none of the wrong sentences"),
        ({"tiles": ("my", "laptop", "is", "very", "old")}, "already stand in the order"),
        ({"also": (WRONG_ARE,)}, "one of its options already"),
        ({"tiles": (*TILES_SHOWN, " so")}, "a space at its edge"),
    ],
)
def test_a_fault_of_the_tiles_is_named(changes, fault):
    ex = exercise(**changes)
    entry = {"theme": ex.theme_id, "full": ex.full_sentence, "tiles": list(ex.tiles), "also": list(ex.also)}
    assert any(fault in line for line in tile_faults(entry, ex))
    assert list(tile_faults(entry, None))
    assert not list(tile_faults({**entry, "tiles": list(TILES_SHOWN), "also": [ALSO]}, exercise()))
    assert Outcome.RIGHT.value == "right"
