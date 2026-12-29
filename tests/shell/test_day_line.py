"""The line over the day's first question (coach.flow.day_line)."""

import re
from dataclasses import replace
from datetime import timedelta

import pytest

from coach.content.model import INTERESTS
from coach.engine.levels import Level
from coach.engine.notebook import ExerciseRequest, Purpose, Streak, ThemeState, progress_of, with_progress
from coach.engine.session import new_notebook
from coach.flow import daily
from coach.flow.day_line import day_line
from coach.render import day_tails, texts_en, texts_ru
from coach.store import stock
from coach.store.learners import learner_tx
from tests.shell.conftest import T0, make_learner
from tests.shell.telegram_html import assert_telegram_html

TG = 1001
DAY = timedelta(days=1)


def on_day(content, day, *, streak=0, **progress):
    """A notebook of B1 on ``day``, its first theme with ``progress``."""
    nb = new_notebook(Level.B1, content.tmap)
    nb = with_progress(nb, replace(progress_of(nb, nb.first_theme), **progress))
    return replace(nb, day=day, streak=Streak(current=streak, longest=streak), serial=20)


async def answered(pool, learner_id, day, outcomes, at):
    """Answers on ``day``, one for each letter of ``outcomes``: r right, w wrong, d "I don't know"."""
    async with pool.connection() as conn:
        rows = await (await conn.execute("select id from coach.exercise where lang = 'en' order by id")).fetchall()
        for serial, letter in enumerate(outcomes, start=1):
            await conn.execute(
                "insert into coach.sent (learner_id, serial, exercise_id, learner_day, purpose, request, sent_at,"
                " answered_at, outcome) values (%s, %s, %s, %s, 'main', '{}', %s, %s, %s)",
                (
                    learner_id,
                    serial,
                    rows[serial]["id"],
                    day,
                    at,
                    at,
                    {"r": "right", "w": "wrong", "d": "dont_know"}[letter],
                ),
            )


async def line(pool, content, contents, nb, outcomes="", *, at=T0 - DAY, req=None, interest="general", **columns):
    columns = {"onboarding_at": T0 - 40 * DAY, **columns}
    learner = await make_learner(pool, content, nb=nb, **columns)
    await answered(pool, learner.id, nb.day - 1, outcomes, at)
    async with learner_tx(pool, contents, TG, T0) as tx:
        text = await day_line(tx, req or ExerciseRequest(nb.first_theme, Purpose.MAIN), interest)
    assert_telegram_html(text)
    assert not any(content.themes[theme].title_ru in text for theme in content.themes)  # it would tell the answer
    return text


@pytest.mark.parametrize(
    "outcomes, began, at, ru, en",
    [
        (
            "rrw",
            T0 - DAY,
            T0 - DAY,
            "👋 <b>Второй день.</b> Вчера получилось 2 из 3. Идём дальше!",
            "👋 <b>Day two.</b> You got 2 of 3 right yesterday. Let's keep going!",
        ),
        (  # joined in the morning and chose an evening hour: "yesterday" would be wrong
            "rrr",
            T0 - timedelta(hours=6),
            T0 - timedelta(hours=6),
            "👋 <b>Второй заход.</b> В прошлый раз получилось 3 из 3. Идём дальше!",
            "👋 <b>Round two.</b> You got 3 of 3 right last time. Let's keep going!",
        ),
        (  # joined in the evening and answered the next morning
            "rwd",
            T0 - DAY,
            T0 - timedelta(hours=2),
            "👋 <b>Второй день.</b> В прошлый раз получилось 1 из 3. Идём дальше!",
            "👋 <b>Day two.</b> You got 1 of 3 right last time. Let's keep going!",
        ),
        (
            "wd",
            T0 - DAY,
            T0 - DAY,
            "👋 <b>Второй день.</b> Первые вопросы позади. Идём дальше!",
            "👋 <b>Day two.</b> The first questions are behind you. Let's keep going!",
        ),
        ("", T0 - DAY, T0 - DAY, "", ""),  # he answered nothing on his first day
    ],
)
@pytest.mark.parametrize("code", ["ru", "en"])
async def test_the_second_day(pool, content, contents, outcomes, began, at, ru, en, code):
    text = await line(
        pool, content, contents, on_day(content, 2), outcomes, at=at, onboarding_at=began, language_code=code
    )
    assert text == (ru if code == "ru" else en)


@pytest.mark.parametrize(
    "streak, outcomes, said",
    [(7, "r", True), (30, "rw", True), (200, "r", True), (8, "r", False), (7, "", False)],  # paused at 7: said before
)
async def test_a_round_number_of_days_in_a_row(pool, content, contents, streak, outcomes, said):
    text = await line(pool, content, contents, on_day(content, 250, streak=streak), outcomes)
    expected = f"🥵 <b>{streak} дней подряд!</b> Ответь сегодня, и будет {streak + 1}."
    assert (text == expected) is said


@pytest.mark.parametrize("passed_on, said", [(9, True), (8, False)])
async def test_a_new_theme_after_a_learned_one(pool, content, contents, passed_on, said):
    nb = on_day(content, 10)
    other = next(theme for theme in nb.progress if theme != nb.first_theme)
    passed = replace(progress_of(nb, other), state=ThemeState.PASSED_REPEATING, passed_on=passed_on)
    req = ExerciseRequest(nb.first_theme, Purpose.MAIN, show_rule_card=True)
    text = await line(pool, content, contents, with_progress(nb, passed), "rrr", req=req)
    assert text == ("🎉 <b>Прошлая тема выучена!</b> Сегодня начинаем новую." if said else "")


@pytest.mark.parametrize(
    "days, ru, en",
    [
        (3, "", ""),
        (7, "Этой теме уже неделя.", "You learned this a week ago."),
        (22, "Этой теме уже 3 недели.", "You learned this 3 weeks ago."),
        (60, "Этой теме уже 8 недель.", "You learned this 8 weeks ago."),
        (150, "Этой теме уже 21 неделя.", "You learned this 21 weeks ago."),
    ],
)
async def test_a_review_says_how_long_ago_he_learned_it(pool, content, contents, days, ru, en):
    nb = on_day(content, 200, state=ThemeState.PASSED_REPEATING, passed_on=200 - days)
    req = ExerciseRequest(nb.first_theme, Purpose.REVIEW)
    text = await line(pool, content, contents, nb, "rrr", req=req)
    assert text == (f"🔁 <b>{ru}</b> Проверим, что осталось в памяти." if ru else "")
    async with pool.connection() as conn:
        await conn.execute("update coach.learner set language_code = 'en'")
    async with learner_tx(pool, contents, TG, T0) as tx:
        assert await day_line(tx, req, "general") == (f"🔁 <b>{en}</b> Let's see what stuck." if en else "")


@pytest.mark.parametrize(
    "counter, days, text",
    [
        (14, 4, "🏁 <b>Ещё один верный ответ</b>, и тема выучена. Совсем чуть-чуть!"),
        (12, 6, "🏁 <b>Ещё 3 верных ответа</b>, и тема выучена. Совсем чуть-чуть!"),
        (11, 6, ""),
        (14, 3, ""),  # it takes answers on 5 days, so not today
    ],
)
async def test_a_theme_almost_learned(pool, content, contents, counter, days, text):
    nb = on_day(content, 20, counter=counter, answer_days=frozenset(range(1, days + 1)))
    assert await line(pool, content, contents, nb, "rrr") == text


@pytest.mark.parametrize(
    "outcomes, at, ru, en",
    [
        ("w", T0 - DAY, "Вчера вопрос не поддался.", "That was a tricky question yesterday.</b>"),
        ("rrw", T0 - DAY, "Вчера 1 вопрос из 3 не поддался.", "1 of 3 was tricky yesterday.</b>"),
        (
            "rwd",
            T0 - timedelta(hours=2),
            "В прошлый раз 2 вопроса из 3 не поддались.",
            "2 of 3 were tricky last time.</b>",
        ),
        (
            "wwwwwrrrrr",
            T0 - DAY,
            "Вчера 5 вопросов из 10 не поддались.",
            "5 of 10 were tricky yesterday.</b>",
        ),
    ],
)
async def test_what_he_missed(pool, content, contents, outcomes, at, ru, en):
    nb = on_day(content, 5)
    text = await line(pool, content, contents, nb, outcomes, at=at)
    assert text == f"🎯 <b>{ru}</b> Ничего страшного, идём дальше."
    async with pool.connection() as conn:
        await conn.execute("update coach.learner set language_code = 'en'")
    async with learner_tx(pool, contents, TG, T0) as tx:
        assert (
            await day_line(tx, ExerciseRequest(nb.first_theme, Purpose.MAIN), "general")
            == f"🎯 <b>{en} No big deal, let's keep going."
        )


async def test_a_day_with_nothing_to_say_has_no_line(pool, content, contents):
    assert await line(pool, content, contents, on_day(content, 5), "rrr") == ""


async def test_a_theme_his_notebook_does_not_hold_says_nothing(pool, content, contents):
    req = ExerciseRequest("b1-no-such-theme", Purpose.MAIN)
    assert await line(pool, content, contents, on_day(content, 5), "rrr", req=req) == ""


async def test_another_course_s_answers_are_not_counted(pool, content, contents):
    assert await line(pool, content, contents, on_day(content, 5), "www", lang="es") == ""


async def test_the_line_opens_the_day_s_first_message_and_no_other(pool, content, contents):
    """Over the rule card when the question brings one, else over the question; the streak note goes before it."""
    nb = on_day(content, 5)
    learner = await make_learner(pool, content, nb=nb, notified_day=4)
    await answered(pool, learner.id, 4, "rrw", T0 - DAY)
    said = "🎯 <b>Вчера 1 вопрос из 3 не поддался.</b> Ничего страшного, идём дальше."
    async with learner_tx(pool, contents, TG, T0) as tx:
        first = await daily.serve_next(tx, T0)
        again = await daily.serve_next(tx, T0, resend=True)
        assert tx.learner.notified_day == 5
    assert len(first) == 2 and first[0].screen.text.startswith(f"{said}\n\n📘 ")
    assert first[1].screen.text.count("🎯") == 0 and again == []


async def test_the_streak_note_takes_the_line_s_place(pool, content, contents):
    nb = on_day(content, 5, main_answers=1)
    note = {"broken": False, "freeze_used": True, "longest": 4}
    learner = await make_learner(pool, content, nb=nb, notified_day=4, streak_note=note)
    await answered(pool, learner.id, 4, "rrw", T0 - DAY)
    async with learner_tx(pool, contents, TG, T0) as tx:
        (question,) = await daily.serve_next(tx, T0)
    assert question.screen.text.startswith(f"{texts_ru.STREAK_NOTE_FREEZE}\n\n")
    assert "🎯" not in question.screen.text


@pytest.mark.parametrize(
    "his, interest, topic",
    [
        (["travel", "lol"], "lol", "lol"),  # the question's own topic, so the two go together
        (["travel", "lol"], "general", "lol"),  # a question of neither: his topics in turn, day 5 of two
        (["travel", "lol"], "medicine", "lol"),
        (["general", "travel"], "general", "general"),  # he chose a bit of everything too
        (["travel", "custom"], "custom:tea", "general"),  # a question of his own topic
        (["custom"], "general", "general"),
        (["custom", "travel"], "general", "travel"),
        ([], "general", "general"),
    ],
)
async def test_the_line_ends_in_the_words_of_one_of_his_topics(pool, content, contents, his, interest, topic):
    text = await line(pool, content, contents, on_day(content, 5), "rrw", interests=his, interest=interest)
    said = "🎯 <b>Вчера 1 вопрос из 3 не поддался.</b> "
    assert text == said + day_tails.tail(topic, day_tails.MISSED, 5, texts_ru)


async def test_the_days_first_question_brings_its_own_topic_to_the_line(pool, content, contents, monkeypatch):
    seen = []
    monkeypatch.setattr(daily, "day_line", lambda tx, req, interest: seen.append(interest) or nothing())
    await make_learner(pool, content, nb=on_day(content, 5), notified_day=4)
    async with learner_tx(pool, contents, TG, T0) as tx:
        *_, question = await daily.serve_next(tx, T0)
        sent = await stock.get_sent(tx, question.sent_serial)
    assert seen == [sent.exercise.interest]


async def nothing():
    return ""


def test_every_topic_has_every_situation_in_both_languages():
    assert set(day_tails.TAILS) == set(INTERESTS)
    for topic, situations in day_tails.TAILS.items():
        assert tuple(situations) == day_tails.SITUATIONS
        for situation, pairs in situations.items():
            assert topic == "general" or len(pairs) == (3 if situation == day_tails.MISSED else 2)
            for ru, en in pairs:
                assert re.search("[а-яё]", ru) and not re.search("[а-яё]", en, re.IGNORECASE)
                assert ("{next}" in ru) == ("{next}" in en) == (situation == day_tails.STREAK)
                assert ru[-1] in ".!?" and en[-1] in ".!?" and max(len(ru), len(en)) <= 70
                assert not re.search("[—–]", ru + en)
    every = [pair for situations in day_tails.TAILS.values() for pairs in situations.values() for pair in pairs]
    assert len({ru for ru, _ in every}) == len({en for _, en in every}) == len(every)


def test_the_endings_take_turns_by_the_day():
    said = [day_tails.tail("travel", day_tails.MISSED, day, texts_en) for day in range(4)]
    assert len(set(said)) == 3 and said[0] == said[3]


def test_both_languages_keep_the_lines_free_of_a_long_dash():
    lines = [getattr(t, name) for t in (texts_ru, texts_en) for name in dir(t) if name.startswith("DAY_LINE_")]
    assert len(lines) == 30 and not [text for text in lines if "—" in text or "–" in text]
