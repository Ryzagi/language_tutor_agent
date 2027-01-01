"""Changing the language he learns from the profile: each language keeps its own notebook."""

from dataclasses import replace
from datetime import timedelta

import pytest
from aiogram.methods import EditMessageText, SendMessage

from coach.content.languages import level_label
from coach.engine.adopt import full
from coach.engine.codec import notebook_from_json
from coach.engine.levels import Level
from coach.engine.notebook import Streak, ThemeState, progress_of, with_progress
from coach.engine.session import new_notebook
from coach.flow import days
from coach.render import texts_en, texts_ru
from coach.render.callbacks import Ans, Menu, Plc, Prof
from coach.store import courses, placement_runs
from coach.store.learners import by_id_tx, learner_tx
from coach.worker.tick import tick
from tests.shell.conftest import T0, make_learner
from tests.shell.courses import load_courses
from tests.shell.test_onboarding import UID, events, keyboard, layout, learner, notebook, toast


def course(value):
    return Prof(k="course", v=value).pack()


async def tap(h, data):
    """His tap on a button of the last message the bot sent him, or of one from before the test."""
    shown = h.chat(UID)
    return await h.tap(UID, data, message_id=shown[-1].message_id if shown else 999)


def sent(calls):
    return [m.text for m in calls if isinstance(m, SendMessage | EditMessageText)]


async def fetch(pool, query, *params):
    async with pool.connection() as conn:
        return await (await conn.execute(query, params)).fetchall()


async def english(h, *langs, **columns):
    """A learner of English at B1 on his first day, with courses of ``langs`` to change to."""
    whole = await load_courses(h.pool, T0, *(langs or ("es", "zh")))
    return whole, await make_learner(h.pool, whole.of("en"), nb=new_notebook(Level.B1, whole.of("en").tmap), **columns)


async def finish_set(h):
    """Every question of the day's set answered right; the calls of the last answer."""
    calls = await h.say(UID, "/today")
    while True:
        nb = await notebook(h.pool)
        if nb.today.open is None:
            return calls
        (row,) = await fetch(
            h.pool, "select message_id, exercise_id from coach.sent where serial = %s", nb.today.open.serial
        )
        (ex,) = await fetch(h.pool, "select body from coach.exercise where id = %s", row["exercise_id"])
        right = next(i for i, option in enumerate(ex["body"]["options"]) if option["right"])
        calls = await h.tap(UID, Ans(s=nb.today.open.serial, o=right).pack(), message_id=row["message_id"])
        if (await notebook(h.pool)).today.answered < nb.today.main_slots + nb.today.side_slots:
            await h.say(UID, "/today")


async def test_the_button_is_there_only_with_another_language_to_change_to(harness):
    await make_learner(harness.pool, harness.content)
    calls = await harness.say(UID, "/profile")
    assert course("menu") not in [data for _, data in keyboard(calls)]
    await load_courses(harness.pool, T0, "zh")
    calls = await harness.say(UID, "/profile")
    assert keyboard(calls)[0] == (texts_ru.PROFILE_BUTTON_COURSE, course("menu"))
    assert "Учим: <b>английский</b>" in sent(calls)[-1]
    assert layout(await tap(harness, course("menu"))) == [
        [("✅ English · B1", course("en"))],
        [("中文", course("zh"))],
        [(texts_ru.PROFILE_BUTTON_BACK, Prof(k="menu", v="1").pack())],
    ]
    assert toast(await tap(harness, course("en"))) == "Сейчас и так учим английский."
    assert toast(await tap(harness, course("es"))) == texts_ru.TOAST_OLD_BUTTON


async def test_a_look_at_a_new_language_changes_nothing(harness):
    await english(harness)
    before = await notebook(harness.pool)
    calls = await tap(harness, course("zh"))
    assert layout(calls) == [
        [(texts_ru.LEVEL_BEGINNER, course("zh-A0"))],
        [(level_label("zh", Level.A1), course("zh-A1"))],
        [(texts_ru.LEVEL_UNSURE, course("zh-test"))],
        [(texts_ru.PROFILE_BUTTON_BACK, Prof(k="menu", v="1").pack())],
    ]
    assert (await learner(harness.pool))["lang"] == "en" and await notebook(harness.pool) == before


@pytest.mark.parametrize("value", ["zh-C1", "zh-B1", "zh-x", "de-A0", "en-A0", "-", ""])
async def test_what_the_screen_does_not_offer_is_an_old_button(harness, value):
    await english(harness)
    assert toast(await tap(harness, Prof(k="course", v=value).pack())) == texts_ru.TOAST_OLD_BUTTON
    assert (await learner(harness.pool))["lang"] == "en"


async def test_a_new_language_begins_at_the_level_named_and_the_old_one_waits(harness):
    whole, _ = await english(harness, declared_level=4, last_placement_at=T0)
    await harness.say(UID, "/today")
    left = await notebook(harness.pool)
    calls = await tap(harness, course("zh-A1"))
    told = texts_ru.COURSE_NEW.format(language="китайский", was="английского", level="HSK 2")
    assert sent(calls)[0] == told and len(sent(calls)) > 1  # and its first question
    row, nb = await learner(harness.pool), await notebook(harness.pool)
    assert (row["lang"], row["declared_level"], row["last_placement_at"]) == ("zh", None, None)
    assert nb.level is Level.A1 and nb.progress.keys() < whole.of("zh").tmap.themes.keys()  # only what he has begun
    assert nb.today.open.serial > left.today.open.serial
    (held,) = await fetch(harness.pool, "select * from coach.shelved_notebook")
    assert (held["lang"], held["declared_level"], held["last_placement_at"]) == ("en", 4, T0)
    assert notebook_from_json(held["body"]) == left and held["map_version"] == whole.map_version
    assert await events(harness.pool, "course_changed") == [{"lang": "zh", "was": "en", "new": True}]
    assert toast(await tap(harness, course("zh-A0"))) == texts_ru.TOAST_OLD_BUTTON  # the screen left behind


async def test_back_the_same_day_his_open_question_comes_again_and_can_be_answered(harness):
    await english(harness, last_placement_at=T0)
    await harness.say(UID, "/today")
    left = await notebook(harness.pool)
    (row,) = await fetch(harness.pool, "select message_id from coach.sent")
    await tap(harness, course("zh-A0"))
    old = Ans(s=left.today.open.serial, o=9).pack()
    calls = await harness.tap(UID, old, message_id=row["message_id"])
    assert toast(calls) == texts_ru.TOAST_OTHER_COURSE.format(language="английского")
    calls = await tap(harness, course("en"))
    assert sent(calls)[0] == texts_ru.COURSE_BACK.format(language="английский", was="китайского", level="B1")
    nb = await notebook(harness.pool)
    assert (nb.today, nb.progress) == (left.today, left.progress)
    assert (await learner(harness.pool))["last_placement_at"] == T0
    assert [r["lang"] for r in await fetch(harness.pool, "select lang from coach.shelved_notebook")] == ["zh"]
    (row,) = await fetch(harness.pool, "select message_id from coach.sent where serial = %s", left.today.open.serial)
    await harness.tap(UID, old, message_id=row["message_id"])
    assert (await notebook(harness.pool)).today.answered == 1


async def test_a_day_finished_before_the_change_counts_for_the_streak(harness):
    await english(harness)
    await finish_set(harness)
    await tap(harness, course("zh-A0"))
    row = await learner(harness.pool)
    assert row["course_done_day"] == 1
    async with learner_tx(harness.pool, harness.contents, UID, row["next_boundary_at"]) as tx:
        await days.advance(tx, row["next_boundary_at"])
        assert (tx.nb.day, tx.nb.streak.current, tx.nb.missed_days) == (2, 1, 0)
        assert tx.learner.streak_note is None


async def test_a_day_not_finished_in_any_language_breaks_the_streak(harness):
    whole = await load_courses(harness.pool, T0, "zh")
    nb = replace(new_notebook(Level.B1, whole.of("en").tmap, day=8), streak=Streak(7, 7, 0))
    await make_learner(harness.pool, whole.of("en"), nb=nb)
    await tap(harness, course("zh-A0"))
    row = await learner(harness.pool)
    async with learner_tx(harness.pool, harness.contents, UID, row["next_boundary_at"]) as tx:
        await days.advance(tx, row["next_boundary_at"])
        assert tx.nb.streak == Streak(0, 7, 0)


async def test_the_worker_sends_the_new_languages_question_and_no_reminder_on_a_finished_day(harness):
    await english(harness)
    await finish_set(harness)
    await tap(harness, course("zh-A0"))
    row = await learner(harness.pool)
    late = row["next_boundary_at"] - timedelta(minutes=30)
    assert (await tick(harness.pool, harness.contents, late)).reminders == 0
    assert (await tick(harness.pool, harness.contents, row["next_boundary_at"])).questions == 1
    (question,) = await fetch(
        harness.pool,
        "select e.lang from coach.outbox o join coach.sent s on s.learner_id = o.learner_id and s.serial = o.serial"
        " join coach.exercise e on e.id = s.exercise_id",
    )
    assert question["lang"] == "zh"


async def test_a_question_still_waiting_to_be_sent_is_withdrawn(harness):
    _, who = await english(harness)
    assert (await tick(harness.pool, harness.contents, who.next_boundary_at)).questions == 1
    harness.clock.set(who.next_boundary_at)
    await tap(harness, course("zh-A0"))
    (row,) = await fetch(harness.pool, "select last_error from coach.outbox where kind = 'question'")
    assert row["last_error"] == "dropped"
    harness.clock.advance(timedelta(minutes=5))
    await tap(harness, course("en"))  # and comes at once when he is back
    nb = await notebook(harness.pool)
    (row,) = await fetch(harness.pool, "select message_id from coach.sent where serial = %s", nb.today.open.serial)
    assert row["message_id"] is not None


async def answer_test(h, right):
    """The open test answered to its end, each question by its right option, the first, or not at all; the last calls."""
    calls = []
    while True:
        async with learner_tx(h.pool, h.contents, UID, h.clock()) as tx:
            run = await placement_runs.open_run(tx)
            if run is None:
                return calls
        calls = await tap(h, Plc(r=run.id, q=len(run.pl.answers) + 1, o=0 if right else 9).pack())


@pytest.mark.parametrize("right, level", [(True, Level.A1), (False, Level.A0)])
async def test_a_new_language_begun_with_the_test(harness, right, level):
    await english(harness)
    calls = await tap(harness, course("zh-test"))
    assert sent(calls)[0] == texts_ru.COURSE_TEST.format(language="китайский", was="английского")
    row = await learner(harness.pool)
    assert (row["lang"], row["onboarding_step"]) == ("zh", "done")
    calls = await answer_test(harness, right)
    assert texts_ru.PLACEMENT_RESULT.format(level=level_label("zh", level)) in sent(calls)[0]
    nb = await notebook(harness.pool)
    assert nb.level is level and nb.today.open is not None and len(sent(calls)) > 1
    if right:  # the marks of a first test: what he showed he knows
        assert ThemeState.CHECKED_ONCE in {p.state for p in nb.progress.values()}
    assert (await learner(harness.pool))["last_placement_at"] is not None


async def test_the_test_after_answers_there_only_moves_the_level(harness):
    await english(harness)
    await tap(harness, course("zh-test"))
    await finish_set(harness)
    done = await notebook(harness.pool)
    await answer_test(harness, True)
    nb = await notebook(harness.pool)
    assert nb.level is Level.A1 and nb.today.answered == done.today.answered > 0
    assert progress_of(nb, "zh-a0-t1").main_answers > 0


async def test_an_open_test_of_the_language_left_is_dropped(harness):
    await english(harness)
    await harness.tap(UID, Prof(k="retake", v="1").pack(), message_id=1)
    await tap(harness, course("zh-A0"))
    assert await fetch(harness.pool, "select id from coach.placement_run where finished_at is null") == []
    (held,) = await fetch(harness.pool, "select last_placement_at from coach.shelved_notebook")
    assert held["last_placement_at"] is None  # he may take it as soon as he is back


async def test_a_paused_learner_is_told_so_and_gets_no_question(harness):
    whole = await load_courses(harness.pool, T0, "es")
    nb = replace(new_notebook(Level.B1, whole.of("en").tmap), paused=True)
    await make_learner(harness.pool, whole.of("en"), nb=nb, language_code="en")
    calls = await tap(harness, course("es-A0"))
    (told,) = sent(calls)
    assert told.startswith(texts_en.COURSE_NEW.format(language="Spanish", was="English", level="A0"))
    assert texts_en.PROFILE_PAUSED_LINE in told and (await notebook(harness.pool)).paused


async def test_a_map_changed_meanwhile_is_adopted_on_the_return(harness):
    await english(harness)
    await tap(harness, course("zh-A0"))
    await tap(harness, course("en"))
    whole = await load_courses(harness.pool, T0, "es", "zh", levels=(Level.A0, Level.A1, Level.A2))
    await tap(harness, course("zh"))
    async with learner_tx(harness.pool, harness.contents, UID, T0) as tx:
        assert set(tx.nb.progress) == set(whole.of("zh").tmap.themes)


async def test_a_language_left_and_taken_up_again_has_every_theme_as_it_was(harness):
    whole, _ = await english(harness)
    await harness.say(UID, "/today")
    async with learner_tx(harness.pool, harness.contents, UID, T0) as tx:
        left = tx.nb
    await tap(harness, course("zh-A0"))
    (held,) = await fetch(harness.pool, "select body from coach.shelved_notebook")
    assert len(held["body"]["progress"]) < len(left.progress)
    assert full(notebook_from_json(held["body"]), whole.of("en").tmap) == left
    async with learner_tx(harness.pool, harness.contents, UID, T0) as tx:
        assert (await courses.shelf(tx))["en"] == left
    await tap(harness, course("en"))
    async with learner_tx(harness.pool, harness.contents, UID, T0) as tx:
        assert tx.nb.progress == left.progress


async def test_deleting_his_data_takes_the_shelf_too(harness):
    _, who = await english(harness)
    await tap(harness, course("zh-A0"))
    async with by_id_tx(harness.pool, harness.contents, who.id, T0) as tx:
        tx.delete()
    assert await fetch(harness.pool, "select lang from coach.shelved_notebook") == []


async def answer_one(h):
    await h.say(UID, "/today")
    serial = (await notebook(h.pool)).today.open.serial
    (row,) = await fetch(h.pool, "select message_id from coach.sent where serial = %s", serial)
    await h.tap(UID, Ans(s=serial, o=9).pack(), message_id=row["message_id"])


async def test_who_answered_before_the_change_is_not_silent_that_day(harness):
    whole = await load_courses(harness.pool, T0, "zh")
    nb = replace(new_notebook(Level.B1, whole.of("en").tmap, day=8), missed_days=6, absent_days=6)
    who = await make_learner(harness.pool, whole.of("en"), nb=nb)
    await answer_one(harness)
    await tap(harness, course("zh-A0"))
    stats = await tick(harness.pool, harness.contents, who.next_boundary_at)
    assert (stats.quieted, stats.questions) == (0, 1)
    nb = await notebook(harness.pool)
    assert (nb.day, nb.missed_days, nb.absent_days) == (9, 0, 0)


async def test_the_statistics_count_the_day_finished_in_the_language_left(harness):
    await english(harness)
    await finish_set(harness)
    await tap(harness, course("zh-A0"))
    assert texts_ru.DAY_CARD_STREAK.format(days=1) in sent(await harness.say(UID, "/stats"))[-1]


async def test_a_level_button_of_the_language_left_is_old(harness):
    await english(harness)
    await tap(harness, course("zh-A0"))
    assert toast(await tap(harness, Prof(k="lvl", v="A1").pack())) == texts_ru.TOAST_OLD_BUTTON
    assert (await notebook(harness.pool)).level is Level.A0
    calls = await tap(harness, Prof(k="lvl", v="menu").pack())
    assert keyboard(calls)[0] == ("HSK 2", Prof(k="lvl", v="zh-A1").pack())
    await tap(harness, Prof(k="lvl", v="zh-A1").pack())
    assert (await notebook(harness.pool)).level is Level.A1


async def test_the_tests_result_withdraws_a_question_of_the_course_from_zero(harness):
    _, who = await english(harness)
    await tap(harness, course("zh-test"))
    harness.clock.set(who.next_boundary_at)
    assert (await tick(harness.pool, harness.contents, who.next_boundary_at)).questions == 1
    await answer_test(harness, True)
    assert [r["last_error"] for r in await fetch(harness.pool, "select last_error from coach.outbox")] == ["dropped"]


def stats_of(lang):
    return Menu(k=f"stats-{lang}").pack()


async def test_the_statistics_are_of_one_language_and_a_button_shows_anothers(harness):
    await english(harness)
    await finish_set(harness)
    answered = (await notebook(harness.pool)).today.answered
    await tap(harness, course("zh-A1"))
    await answer_one(harness)
    before = await notebook(harness.pool)
    calls = await harness.say(UID, "/stats")
    text = sent(calls)[-1]
    assert text.startswith(texts_ru.STATS_TITLE_OF.format(language="китайский"))
    assert texts_ru.STATS_TODAY.format(answers=1, right=0) in text and "HSK 2" in text
    streak = texts_ru.DAY_CARD_STREAK.format(days=1) + texts_ru.STATS_STREAK_SHARED
    assert streak in text
    assert layout(calls) == [[("English", stats_of("en")), ("✅ 中文", stats_of("zh"))]]
    calls = await tap(harness, stats_of("en"))
    text = sent(calls)[-1]
    assert not any(isinstance(m, SendMessage) for m in calls)  # in the same message
    assert text.startswith(texts_ru.STATS_TITLE_OF.format(language="английский")) and "B1" in text
    assert texts_ru.STATS_TODAY.format(answers=answered, right=answered) in text and streak in text
    assert layout(calls) == [
        [("✅ English", stats_of("en")), ("中文", stats_of("zh"))],
        [(texts_ru.STATS_BUTTON_LEARN.format(language="английский"), course("en"))],
    ]
    assert (await learner(harness.pool))["lang"] == "zh" and await notebook(harness.pool) == before  # only a look
    await tap(harness, course("en"))
    assert (await learner(harness.pool))["lang"] == "en"


async def test_with_one_language_begun_the_statistics_have_no_buttons(harness):
    await english(harness)
    (message,) = [m for m in await harness.say(UID, "/stats") if isinstance(m, SendMessage)]
    assert message.text.startswith(texts_ru.STATS_TITLE) and message.reply_markup is None
    for lang in ("zh", "fr", "", "x"):
        assert toast(await tap(harness, stats_of(lang))) == texts_ru.TOAST_OLD_BUTTON


async def test_the_menu_names_the_language_and_opens_the_choice_with_levels_and_reviews(harness):
    whole = await load_courses(harness.pool, T0, "zh")
    nb = new_notebook(Level.B1, whole.of("en").tmap)
    theme_id = next(iter(nb.progress))
    passed = replace(nb.progress[theme_id], state=ThemeState.PASSED_REPEATING, passed_on=1, review_due=3)
    await make_learner(harness.pool, whole.of("en"), nb=with_progress(nb, passed))
    calls = await harness.say(UID, "/menu")
    assert layout(calls)[1] == [(texts_ru.MENU_BUTTON_COURSE.format(language="English"), Menu(k="course").pack())]
    await tap(harness, course("zh-A0"))
    harness.clock.advance(timedelta(days=4))
    calls = await tap(harness, Menu(k="course").pack())
    english_now = texts_ru.COURSE_BUTTON_DUE.format(language="English", level="B1", n=1)
    assert [row[0] for row in layout(calls)[:2]] == [(english_now, course("en")), ("✅ 中文 · HSK 1", course("zh"))]


async def test_the_menu_has_no_language_to_learn_when_there_is_one(harness):
    await make_learner(harness.pool, harness.content)
    calls = await harness.say(UID, "/menu")
    assert Menu(k="course").pack() not in [data for _, data in keyboard(calls)]


async def test_a_language_without_a_course_now_is_left_out_of_the_statistics(harness):
    await english(harness)
    await tap(harness, course("zh-A0"))
    await tap(harness, course("en"))
    await load_courses(harness.pool, T0, "es")
    (message,) = [m for m in await harness.say(UID, "/stats") if isinstance(m, SendMessage)]
    assert message.text.startswith(texts_ru.STATS_TITLE) and message.reply_markup is None
    assert toast(await tap(harness, stats_of("zh"))) == texts_ru.TOAST_OLD_BUTTON
