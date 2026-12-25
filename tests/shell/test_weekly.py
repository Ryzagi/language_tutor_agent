"""The weekly note (2026-12-22): who gets it and when, what it says, its switch in the profile, and that it leaves the
learner's day as it is."""

import asyncio
import html
import json
import re
from dataclasses import replace
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from typing import Any

import pytest
from aiogram.methods import AnswerCallbackQuery
from psycopg.types.json import Jsonb

from coach.engine.codec import request_to_json
from coach.engine.levels import Level
from coach.engine.notebook import ExerciseRequest, Purpose, Streak, TagHit, ThemeState, with_progress
from coach.engine.reviews import start_reviews
from coach.engine.session import new_notebook, set_paused
from coach.flow import weekly
from coach.flow.out import sends_from_json
from coach.render import markup, texts, texts_en, texts_ru
from coach.render.callbacks import Ans, Menu, Misc, Prof, Rule
from coach.render.exercise import rule_card_screen
from coach.render.weekly import Mistake, Practising, Week, note_screen
from coach.store import friends
from coach.store.learners import by_id_tx
from coach.worker.tick import tick
from tests.shell.conftest import make_learner
from tests.shell.telegram_html import assert_telegram_html

UID = 1001
SEC, MIN, HOUR, DAY = timedelta(seconds=1), timedelta(minutes=1), timedelta(hours=1), timedelta(days=1)
SUNDAY = datetime(2026, 12, 13, 17, 0, tzinfo=UTC)  # 18:00 in Berlin
TODAY = Menu(k="today").pack()
OFF, ON = Prof(k="week", v="0").pack(), Prof(k="week", v="1").pack()
CONTENT_DIR = Path(__file__).resolve().parents[2] / "src" / "coach" / "content" / "course_data"
BLAME = ("сорв", "пропу", "потер", "missed", "lost", "only", "только", "мало")


async def rows(pool: Any, query: str, *args: Any) -> list[dict[str, Any]]:
    async with pool.connection() as conn:
        return await (await conn.execute(query, args or None)).fetchall()


async def person(pool: Any, content: Any, *, now: datetime = SUNDAY, **columns: Any) -> Any:
    """A learner on learner-day 10 whose next boundary is on Monday morning, his day's question handled."""
    nb = columns.pop("nb", None) or replace(new_notebook(Level.B1, content.tmap), day=10)
    values = {"local_time": time(9, 0), "next_boundary_at": now + 15 * HOUR, "notified_day": nb.day, **columns}
    return await make_learner(pool, content, nb=nb, now=now, **values)


async def answered(
    pool: Any, learner_id: int, *instants: datetime, right: bool = True, theme: str | None = None
) -> None:
    """Questions of his answered at these instants, of ``theme`` when given, on serials from 501 up."""
    request = Jsonb(request_to_json(ExerciseRequest(theme or "", Purpose.MAIN)))
    async with pool.connection() as conn:
        for at in instants:
            await conn.execute(
                "insert into coach.sent (learner_id, serial, exercise_id, learner_day, purpose, request, sent_at,"
                " answered_at, outcome)"
                " select %(id)s, (select greatest(500, max(serial)) + 1 from coach.sent where learner_id = %(id)s), e.id,"
                " 1, 'main', %(request)s, %(at)s, %(at)s, %(outcome)s from coach.exercise e"
                " where (%(theme)s::text is null or e.theme_id = %(theme)s)"
                " and not exists (select 1 from coach.sent s where s.learner_id = %(id)s and s.exercise_id = e.id)"
                " order by e.id desc limit 1",
                {
                    "id": learner_id,
                    "at": at,
                    "outcome": "right" if right else "wrong",
                    "theme": theme,
                    "request": request,
                },
            )


async def event(pool: Any, learner_id: int, kind: str, at: datetime, **data: Any) -> None:
    insert = "insert into coach.event (learner_id, at, kind, data) values (%s, %s, %s, %s)"
    await write(pool, insert, learner_id, at, kind, Jsonb(data))


async def write(pool: Any, query: str, *args: Any) -> None:
    async with pool.connection() as conn:
        await conn.execute(query, args)


async def notes(pool: Any, learner_id: int) -> list[dict[str, Any]]:
    """His queued weekly notes, each with its screen."""
    queued = await rows(pool, "select * from coach.outbox where learner_id = %s order by id", learner_id)
    shown = [{**row, "screen": sends_from_json(row["payload"])[0].screen} for row in queued]
    titles = (texts_ru.WEEKLY_TITLE, texts_en.WEEKLY_TITLE)
    return [row for row in shown if row["screen"].text.startswith(titles)]


async def week_of(pool: Any, contents: Any, learner_id: int, now: datetime = SUNDAY) -> Week | None:
    async with by_id_tx(pool, contents, learner_id, now) as tx:
        assert tx is not None
        return await weekly.gather(tx, now)


# Who and when


async def test_an_active_learner_gets_one_note_on_sunday_evening(pool, content, contents):
    lr = await person(pool, content)
    await answered(pool, lr.id, SUNDAY - DAY)
    stored = await rows(pool, "select body from coach.notebook where learner_id = %s", lr.id)
    assert (await tick(pool, contents, SUNDAY)).weekly_notes == 1
    (note,) = await notes(pool, lr.id)
    assert (note["kind"], note["due_at"], note["learner_day"]) == ("notice", SUNDAY, 10)
    assert note["expires_at"] == SUNDAY + 4 * HOUR  # 22:00 on his clock: never at night
    [after] = await rows(pool, "select * from coach.learner where id = %s", lr.id)
    assert after["weekly_note_at"] == SUNDAY
    assert [r["data"] for r in await rows(pool, "select data from coach.event where kind = 'weekly_note'")] == [{}]
    # no action of his: the notebook, the day and the reminder are as they were, and no engine call was made
    assert await rows(pool, "select body from coach.notebook where learner_id = %s", lr.id) == stored
    assert (after["day"], after["notified_day"], after["reminder_day"]) == (10, 10, 0)
    assert await rows(pool, "select 1 from coach.engine_call where learner_id = %s", lr.id) == []


@pytest.mark.parametrize(
    "case, columns",
    [
        ("onboarding", {"onboarding_step": "time"}),
        ("blocked", {"blocked_at": SUNDAY - HOUR}),
        ("quiet", {"quiet": True}),
        ("switched off", {"weekly_note": False}),
        ("paused", {}),
        ("no answer", {}),
        ("an old answer", {}),
        ("a question left open", {}),
    ],
)
async def test_nobody_else_gets_one(pool, content, contents, case, columns):
    nb = replace(new_notebook(Level.B1, content.tmap), day=10)
    lr = await person(pool, content, nb=set_paused(nb, True) if case == "paused" else nb, **columns)
    if case == "an old answer":
        await answered(pool, lr.id, SUNDAY - 7 * DAY)
    elif case == "a question left open":
        await answered(pool, lr.id, SUNDAY - DAY)
        await write(pool, "update coach.sent set answered_at = null where learner_id = %s", lr.id)
    elif case != "no answer":
        await answered(pool, lr.id, SUNDAY - DAY)
    assert (await tick(pool, contents, SUNDAY)).weekly_notes == 0
    assert await notes(pool, lr.id) == []
    async with by_id_tx(pool, contents, lr.id, SUNDAY) as tx:  # nor when he changed after the tick chose him
        assert await weekly.queue(tx, SUNDAY) is False


async def test_an_answer_just_inside_the_seven_days_is_enough(pool, content, contents):
    lr = await person(pool, content)
    await answered(pool, lr.id, SUNDAY - 7 * DAY + SEC)
    assert (await tick(pool, contents, SUNDAY)).weekly_notes == 1


WINDOWS = [  # zone, its Sunday's 18:00 in UTC
    ("Europe/Berlin", datetime(2026, 12, 13, 17, 0, tzinfo=UTC)),
    ("Asia/Vladivostok", datetime(2026, 12, 13, 8, 0, tzinfo=UTC)),
    ("America/New_York", datetime(2026, 12, 13, 23, 0, tzinfo=UTC)),
    ("Europe/Berlin", datetime(2027, 3, 28, 16, 0, tzinfo=UTC)),  # the clocks went forward that morning
    ("America/New_York", datetime(2026, 11, 1, 23, 0, tzinfo=UTC)),  # and back
]


@pytest.mark.parametrize("zone, six", WINDOWS)
async def test_the_window_is_from_18_00_to_21_59_on_his_own_sunday(pool, content, contents, zone, six):
    lr = await person(pool, content, now=six, zone=zone)
    await answered(pool, lr.id, six - 2 * DAY)
    for at in (six - DAY, six - SEC, six + 4 * HOUR, six + DAY):  # Saturday, 17:59:59, 22:00, Monday
        assert (await tick(pool, contents, at)).weekly_notes == 0
    assert (await tick(pool, contents, six + 4 * HOUR - SEC)).weekly_notes == 1  # 21:59:59, its last second
    assert (await notes(pool, lr.id))[0]["expires_at"] == six + 4 * HOUR


async def test_the_note_comes_at_the_first_tick_of_the_window(pool, content, contents):
    lr = await person(pool, content)
    await answered(pool, lr.id, SUNDAY - DAY)
    assert [(await tick(pool, contents, SUNDAY + n * SEC)).weekly_notes for n in (-1, 0)] == [0, 1]


async def test_one_note_a_week_after_a_restart_with_two_ticks_at_once_and_after_a_move(pool, content, contents):
    lr = await person(pool, content)
    await answered(pool, lr.id, SUNDAY - DAY)
    both = await asyncio.gather(tick(pool, contents, SUNDAY), tick(pool, contents, SUNDAY))
    assert sum(stats.weekly_notes for stats in both) == 1
    assert (await tick(pool, type(contents)(), SUNDAY + 3 * HOUR)).weekly_notes == 0  # a worker started afresh
    await write(pool, "update coach.learner set zone = 'America/New_York'")  # Sunday evening again, 6 hours later
    assert (await tick(pool, contents, SUNDAY + 6 * HOUR)).weekly_notes == 0
    assert len(await notes(pool, lr.id)) == 1


async def test_the_next_sunday_brings_the_next_note_even_from_a_zone_further_east(pool, content, contents):
    lr = await person(pool, content, weekly_note_at=SUNDAY - 7 * DAY + 4 * HOUR - SEC, zone="Asia/Vladivostok")
    at = datetime(2026, 12, 13, 8, 0, tzinfo=UTC)
    await answered(pool, lr.id, at - DAY)
    assert (await tick(pool, contents, at)).weekly_notes == 1


async def test_a_zone_nobody_knows_stops_no_one_else_s_note(pool, content, contents):
    await person(pool, content, tg_user_id=1, zone="Mars/Olympus")
    lr = await person(pool, content)
    await answered(pool, lr.id, SUNDAY - DAY)
    assert (await tick(pool, contents, SUNDAY)).weekly_notes == 1


@pytest.mark.parametrize("code, texts", [("en-GB", texts_en), ("ru", texts_ru), (None, texts_ru)])
async def test_the_note_is_in_the_receiver_s_language(pool, content, contents, code, texts):
    lr = await person(pool, content, language_code=code)
    await answered(pool, lr.id, SUNDAY - DAY)
    await tick(pool, contents, SUNDAY)
    (note,) = await notes(pool, lr.id)
    title = content.title(new_notebook(Level.B1, content.tmap).first_theme, "en" if texts is texts_en else "ru")
    text = note["screen"].text
    assert text.startswith(texts.WEEKLY_TITLE) and html.escape(title) in text
    assert note["screen"].rows[0][0].text == texts.MENU_BUTTON_TODAY


# The facts of the week


async def test_a_day_is_a_weekday_on_his_clock_and_the_two_sundays_are_one(pool, content, contents):
    lr = await person(pool, content)
    last_sunday = SUNDAY - 7 * DAY + 3 * HOUR  # 21:00, after the last note
    late = datetime(2026, 12, 8, 23, 30, tzinfo=UTC)  # 00:30 on Wednesday in Berlin
    await answered(pool, lr.id, last_sunday, last_sunday + MIN, late, SUNDAY - HOUR)
    await answered(pool, lr.id, SUNDAY - 2 * DAY, right=False)
    await answered(pool, lr.id, SUNDAY - 8 * DAY, SUNDAY - 9 * DAY, SUNDAY - 9 * DAY + HOUR, SUNDAY - 15 * DAY)
    week = await week_of(pool, contents, lr.id)
    assert week is not None
    assert (week.days, week.days_before, week.answered, week.right) == (3, 2, 5, 4)


async def test_an_answer_every_evening_makes_a_full_week(pool, content, contents):
    lr = await person(pool, content)
    await answered(pool, lr.id, *(SUNDAY + 3 * HOUR - n * DAY for n in range(1, 8)))
    week = await week_of(pool, contents, lr.id)
    assert week is not None and week.days == 7


@pytest.mark.parametrize("done, streak", [(False, 4), (True, 5)])
async def test_the_streak_holds_today_once_today_is_completed_as_the_day_card_shows_it(
    pool, content, contents, done, streak
):
    nb = replace(new_notebook(Level.B1, content.tmap), day=10, streak=Streak(4, 4, 0))
    lr = await person(pool, content, nb=nb)
    await answered(pool, lr.id, SUNDAY - HOUR)
    if done:
        await event(pool, lr.id, "day_completed", SUNDAY - HOUR, day=10)
    week = await week_of(pool, contents, lr.id)
    assert week is not None and week.streak == streak


async def test_the_topics_learned_this_week_and_still_learned_in_order(pool, content, contents):
    first, second, back, old = [theme.id for theme in content.tmap.at(Level.B1)][1:5]
    nb = replace(new_notebook(Level.B1, content.tmap), day=10)
    for theme_id in (first, second, old):
        nb = with_progress(nb, start_reviews(nb.progress[theme_id], 9))
    assert nb.progress[back].state is ThemeState.IN_PLAN  # passed this week and reopened since
    lr = await person(pool, content, nb=nb)
    await answered(pool, lr.id, SUNDAY - DAY)
    await event(pool, lr.id, "theme_passed", SUNDAY - 8 * DAY, theme_id=old)
    for n, theme_id in ((3, second), (2, back), (1, first)):
        await event(pool, lr.id, "theme_passed", SUNDAY - n * DAY, theme_id=theme_id)
    week = await week_of(pool, contents, lr.id)
    assert week is not None and week.learned == (content.title(second), content.title(first))


async def test_the_topic_in_practice_and_the_next_one_come_from_his_plan(pool, content, contents):
    nb = replace(new_notebook(Level.B1, content.tmap), day=10)
    nb = with_progress(nb, replace(nb.progress[nb.first_theme], counter=6))
    lr = await person(pool, content, nb=nb)
    await answered(pool, lr.id, SUNDAY - DAY)
    week = await week_of(pool, contents, lr.id)
    assert week is not None and week.practising == Practising(content.title(nb.first_theme), 6)
    following = next(theme.id for theme in content.tmap.at(Level.B1) if theme.id != nb.first_theme)
    assert week.next_title == content.title(following)


def mistaken(content: Any, *days: int) -> tuple[Any, str]:
    """A notebook on day 10 with a hit of one tag on each of ``days``, and the theme that owns the tag."""
    nb = replace(new_notebook(Level.B1, content.tmap), day=10)
    theme = content.tmap.get(nb.first_theme)
    tag = theme.tags[0]
    owner = content.tmap.owner(tag)
    hits = tuple(TagHit(tag, content.tmap.family(tag), owner, theme.id, day) for day in days)
    return replace(nb, tag_hits=hits), owner


async def test_the_mistake_counts_seven_learner_days_and_its_rule_button_opens_the_card(harness):
    nb, owner = mistaken(harness.content, 3, 4, 10)  # day 3 is the eighth day back
    lr = await person(harness.pool, harness.content, nb=nb)
    await answered(harness.pool, lr.id, SUNDAY - DAY, theme=owner)
    harness.clock.set(SUNDAY)
    await harness.tick()
    await harness.drain()
    note = harness.last(UID)
    assert texts_ru.WEEKLY_MISTAKE.format(title=html.escape(harness.content.title(owner)), hits=2) in note.text
    assert note.buttons == [TODAY, Rule(s=501).pack()]
    assert note.labels == [texts_ru.MENU_BUTTON_TODAY, texts_ru.BUTTON_RULE]
    await harness.tap(UID, note.buttons[1], message_id=note.message_id)
    assert harness.last(UID).text == rule_card_screen(harness.content.themes[owner]).text


async def test_a_mistake_of_a_topic_he_answered_nothing_on_has_no_rule_button(pool, content, contents):
    nb, owner = mistaken(content, 9, 10)
    lr = await person(pool, content, nb=nb)
    other = next(theme.id for theme in content.tmap.at(Level.B1) if theme.id != owner)
    await answered(pool, lr.id, SUNDAY - DAY, theme=other)
    week = await week_of(pool, contents, lr.id)
    assert week is not None and week.mistake == Mistake(content.title(owner), 2, None)


async def test_his_place_is_the_friends_board_s(pool, content, contents):
    lr = await person(pool, content)
    await answered(pool, lr.id, SUNDAY - DAY)
    week = await week_of(pool, contents, lr.id)
    assert week is not None and week.place is None  # no friends
    for uid, days in ((2001, 3), (2002, 0)):
        friend = await person(pool, content, tg_user_id=uid, name="Боб")
        async with pool.connection() as conn:
            await friends.befriend(conn, lr.id, friend.id, SUNDAY)
        for n in range(days):
            await event(pool, friend.id, "day_completed", SUNDAY - n * DAY, day=10 - n)
    await event(pool, lr.id, "day_completed", SUNDAY - DAY, day=9)
    week = await week_of(pool, contents, lr.id)
    assert week is not None and week.place == (2, 3)


# What it says

ONE = Week(days=1, days_before=0, answered=1, right=0, streak=0)
FULL = Week(
    days=7,
    days_before=5,
    answered=35,
    right=28,
    streak=12,
    learned=("A <b> & c",),
    practising=Practising("Practised", 4),
    mistake=Mistake("Articles & co", 3, 77),
    next_title="Next <one>",
    place=(2, 4),
)
BOTH = pytest.mark.parametrize("t", [texts_ru, texts_en], ids=["ru", "en"])


@BOTH
def test_a_note_built_from_one_answer(t):
    screen = note_screen(ONE, t)
    assert screen.text == "\n\n".join(
        [
            t.WEEKLY_TITLE,
            t.WEEKLY_DAYS.format(days=1) + "\n" + t.WEEKLY_ANSWERS.format(answered=1),
            t.WEEKLY_CLOSE_LIGHT,
        ]
    )
    assert [[button.data for button in row] for row in screen.rows] == [[TODAY]]


@BOTH
def test_a_note_with_every_line(t):
    screen = note_screen(FULL, t)
    assert screen.text == "\n\n".join(
        [
            t.WEEKLY_TITLE,
            "\n".join(
                [
                    t.WEEKLY_DAYS_MORE.format(days=7, more=2),
                    t.WEEKLY_ANSWERS_RIGHT.format(answered=35, right=28),
                    t.DAY_CARD_STREAK.format(days=12),
                ]
            ),
            f"{t.WEEKLY_LEARNED}\n• A &lt;b&gt; &amp; c",
            "\n".join(
                [
                    t.WEEKLY_MISTAKE.format(title="Articles &amp; co", hits=3),
                    t.WEEKLY_NEXT.format(title="Next &lt;one&gt;"),
                    t.WEEKLY_PLACE.format(place=2, total=4),
                ]
            ),
            t.WEEKLY_CLOSE_FULL,
        ]
    )
    assert_telegram_html(screen.text)
    assert [[button.data for button in row] for row in screen.rows] == [[TODAY], [Rule(s=77).pack()]]


@BOTH
def test_the_topic_in_practice_shows_only_when_none_was_learned(t):
    line = t.DAY_CARD_PROGRESS.format(title="Practised", bar=markup.bar(4, 15), counter=4, top=15)
    assert line not in note_screen(FULL, t).text
    assert line in note_screen(replace(FULL, learned=()), t).text


@BOTH
@pytest.mark.parametrize("before, more", [(0, None), (2, 2), (4, None), (6, None)])
def test_last_week_is_named_only_when_this_one_has_more_days(t, before, more):
    second = note_screen(replace(FULL, days=4, days_before=before), t).text.split("\n\n")[1].split("\n")[0]
    expected = t.WEEKLY_DAYS.format(days=4) if more is None else t.WEEKLY_DAYS_MORE.format(days=4, more=more)
    assert second == expected


@BOTH
def test_the_last_place_among_friends_is_left_out(t):
    assert "🤝" in note_screen(replace(FULL, place=(3, 4)), t).text
    assert "🤝" not in note_screen(replace(FULL, place=(4, 4)), t).text


@BOTH
def test_a_streak_of_one_and_a_mistake_made_once_are_left_out(t):
    screen = note_screen(replace(FULL, streak=1, mistake=Mistake("Articles", 1, 77)), t)
    assert "🥵" not in screen.text and "Articles" not in screen.text and len(screen.rows) == 1
    assert len(note_screen(replace(FULL, mistake=Mistake("Articles", 2, None)), t).rows) == 1


@BOTH
def test_the_closing_line_changes_with_the_week(t):
    good = t.WEEKLY_CLOSE_GOOD.format(language=texts.language("en", t))
    closings = [note_screen(replace(FULL, days=n), t).text.split("\n\n")[-1] for n in range(1, 8)]
    assert closings == [t.WEEKLY_CLOSE_LIGHT] * 3 + [good] * 3 + [t.WEEKLY_CLOSE_FULL]


@BOTH
def test_the_longest_note_stays_within_900_characters_and_blames_nobody(t):
    lang = "en" if t is texts_en else "ru"
    titles = re.findall(
        rf'"title_{lang}": ("(?:[^"\\]|\\.)*")', "".join(p.read_text() for p in CONTENT_DIR.glob("*.json"))
    )
    longest = max((json.loads(title) for title in titles), key=len)
    week = replace(FULL, learned=(longest,) * 9, mistake=Mistake(longest, 12, 7), next_title=longest, place=(50, 51))
    text = note_screen(week, t).text
    assert text.count("• ") == 3 and t.WEEKLY_LEARNED_MORE.format(n=6) in text
    shown = html.unescape(re.sub(r"<[^>]*>", "", text))
    assert len(shown) <= 900, len(shown)
    said = [getattr(t, name).casefold() for name in vars(t) if name.startswith("WEEKLY_")]
    assert not [text for text in said if any(word in text for word in BLAME)]


# The switch


def toasts(calls: list[Any]) -> list[str | None]:
    return [call.text for call in calls if isinstance(call, AnswerCallbackQuery)]


async def test_the_profile_s_button_turns_the_note_off_and_on(harness):
    lr = await person(harness.pool, harness.content)
    await answered(harness.pool, lr.id, SUNDAY - DAY)
    harness.clock.set(SUNDAY - HOUR)
    await harness.say(UID, "/profile")
    profile = harness.last(UID)
    assert (OFF, texts_ru.PROFILE_BUTTON_WEEKLY_ON) in zip(profile.buttons, profile.labels)
    assert toasts(await harness.tap(UID, OFF, message_id=profile.message_id)) == [texts_ru.TOAST_WEEKLY_OFF]
    shown = harness.last(UID)
    assert shown.message_id == profile.message_id
    assert (ON, texts_ru.PROFILE_BUTTON_WEEKLY_OFF) in zip(shown.buttons, shown.labels)
    # an old profile message's button: the same again, nothing raised, nothing flipped
    assert toasts(await harness.tap(UID, OFF, message_id=profile.message_id)) == [texts_ru.TOAST_WEEKLY_OFF]
    harness.clock.set(SUNDAY)
    assert (await harness.tick()).weekly_notes == 0
    assert toasts(await harness.tap(UID, ON, message_id=profile.message_id)) == [texts_ru.TOAST_WEEKLY_ON]
    assert OFF in harness.last(UID).buttons
    assert (await harness.tick()).weekly_notes == 1


async def test_a_switch_of_an_old_profile_does_nothing_after_his_data_was_deleted(harness):
    await person(harness.pool, harness.content)
    harness.clock.set(SUNDAY)
    await harness.tap(UID, Misc(k="del", v="yes").pack(), message_id=1)
    assert toasts(await harness.tap(UID, OFF, message_id=1)) == [texts_ru.TOAST_PRESS_START]
    await harness.say(UID, "/start")
    assert toasts(await harness.tap(UID, OFF, message_id=1)) == [texts_ru.TOAST_OLD_BUTTON]
    assert toasts(await harness.tap(UID, Rule(s=501).pack(), message_id=1)) == [texts_ru.TOAST_OLD_BUTTON]


# Beside an open question, and with his data


async def test_the_note_leaves_an_open_question_and_its_buttons_working(harness):
    lr = await person(harness.pool, harness.content)
    await answered(harness.pool, lr.id, SUNDAY - DAY)
    harness.clock.set(SUNDAY - HOUR)
    await harness.say(UID, "/today")
    question = harness.last(UID)
    choice = next(data for data in question.buttons if data.startswith("a:"))
    harness.clock.set(SUNDAY)
    await harness.tick()
    assert await harness.drain() == 1
    note = harness.last(UID)
    assert note.text.startswith(texts_ru.WEEKLY_TITLE)
    await harness.tap(UID, note.buttons[0], message_id=note.message_id)  # the open question again, in a new message
    again = harness.last(UID)
    assert again.buttons == question.buttons and again.message_id > note.message_id
    await harness.tap(UID, choice, message_id=again.message_id)
    [sent] = await rows(harness.pool, "select answered_at from coach.sent where serial = %s", Ans.unpack(choice).s)
    assert sent["answered_at"] == SUNDAY


async def test_the_question_from_before_the_note_can_still_be_answered_where_it_stands(harness):
    lr = await person(harness.pool, harness.content)
    await answered(harness.pool, lr.id, SUNDAY - DAY)
    harness.clock.set(SUNDAY - HOUR)
    await harness.say(UID, "/today")
    question = harness.last(UID)
    choice = next(data for data in question.buttons if data.startswith("a:"))
    harness.clock.set(SUNDAY)
    await harness.tick()
    await harness.drain()
    await harness.tap(UID, choice, message_id=question.message_id)
    [sent] = await rows(harness.pool, "select answered_at from coach.sent where serial = %s", Ans.unpack(choice).s)
    assert sent["answered_at"] == SUNDAY


async def test_delete_my_data_takes_the_note_with_him(harness):
    lr = await person(harness.pool, harness.content)
    await answered(harness.pool, lr.id, SUNDAY - DAY)
    harness.clock.set(SUNDAY)
    await harness.tick()
    assert len(await notes(harness.pool, lr.id)) == 1
    await harness.tap(UID, Misc(k="del", v="yes").pack(), message_id=1)
    for table, column in (("learner", "id"), ("outbox", "learner_id"), ("event", "learner_id")):
        assert await rows(harness.pool, f"select 1 from coach.{table} where {column} = %s", lr.id) == []


async def test_the_migration_s_columns(pool):
    columns = await rows(
        pool,
        "select column_name, data_type, is_nullable, column_default from information_schema.columns"
        " where table_schema = 'coach' and table_name = 'learner' and column_name like 'weekly_note%' order by 1",
    )
    assert [tuple(row.values()) for row in columns] == [
        ("weekly_note", "boolean", "NO", "true"),
        ("weekly_note_at", "timestamp with time zone", "YES", None),
    ]
