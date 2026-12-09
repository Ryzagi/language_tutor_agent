"""Friends (2026-12-10): the invite link, becoming friends by it, and the friends screen with the weekly board."""

import html
import uuid
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import psycopg
import pytest
from aiogram import Bot
from aiogram.methods import SendMessage, SetMyCommands
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from coach import devdb
from coach.bot.app import set_commands
from coach.engine.levels import Level
from coach.engine.notebook import Streak, TagHit
from coach.engine.session import new_notebook
from coach.flow import friends as friends_flow
from coach.render import texts_ru
from coach.render.callbacks import Misc
from coach.store import friends
from coach.store.learners import Learner, learner_tx
from tests.shell.conftest import BOT_USERNAME, MIGRATIONS, T0, TOKEN, RecordingSession, admin, make_learner
from tests.shell.telegram_html import assert_telegram_html

UID, FRIEND, OTHER = 1001, 2002, 3003
FRIENDS_TAP = Misc(k="friends", v="1").pack()
WED = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)  # a Wednesday: the week began on Monday 7 December
MONDAY, TUESDAY = datetime(2026, 12, 7, 12, 0, tzinfo=UTC), datetime(2026, 12, 8, 12, 0, tzinfo=UTC)
WED_MORNING = datetime(2026, 12, 9, 8, 0, tzinfo=UTC)
MINUTE = timedelta(minutes=1)
FRIENDS_MIGRATION = "20261210100000_coach_friends.sql"
NEW_COLUMNS = {
    "name": None,
    "invite_code": None,
    "invited_by": None,
    "invite_rewarded": False,
    "pending_freezes": 0,
    "friend_nudge_day": 0,
}


async def rows(pool: Any, query: str, *args: Any) -> list[dict[str, Any]]:
    async with pool.connection() as conn:  # None, not (): with () psycopg reads a literal % as a placeholder
        return await (await conn.execute(query, args or None)).fetchall()


async def learner(pool: Any, uid: int) -> dict[str, Any]:
    [row] = await rows(pool, "select * from coach.learner where tg_user_id = %s", uid)
    return row


async def links(pool: Any) -> set[tuple[int, int]]:
    return {(r["learner_id"], r["friend_id"]) for r in await rows(pool, "select * from coach.friend")}


def texts(calls: list[Any]) -> list[str]:
    """The texts of the messages sent among ``calls``."""
    return [c.text for c in calls if isinstance(c, SendMessage)]


async def notices(pool: Any, learner_id: int) -> list[str]:
    queued = await rows(pool, "select payload from coach.outbox where learner_id = %s order by id", learner_id)
    return [send["text"] for row in queued for send in row["payload"]]


async def code_of(harness: Any, uid: int) -> str:
    """His invite code, made by opening the friends screen."""
    await harness.say(uid, "/friends")
    code = (await learner(harness.pool, uid))["invite_code"]
    assert code is not None
    return str(code)


async def befriend(pool: Any, a: int, b: int) -> None:
    async with pool.connection() as conn:
        await friends.befriend(conn, a, b, T0)


async def completed(pool: Any, learner_id: int, *done: tuple[datetime, int]) -> None:
    """``day_completed`` events of his, each at its instant for its learner-day."""
    async with pool.connection() as conn:
        for at, day in done:
            await conn.execute(
                "insert into coach.event (learner_id, at, kind, data) values (%s, %s, 'day_completed', %s)",
                (learner_id, at, Jsonb({"day": day})),
            )


async def person(
    harness: Any, uid: int, name: str | None, *, streak: int = 0, days: int = 0, **columns: Any
) -> Learner:
    """A learner on day 10 with this streak who completed ``days`` learner-days this week (Monday, Tuesday and
    Wednesday morning), made at WED so his day is still running; a friend of the viewer unless he is the viewer."""
    nb = replace(new_notebook(Level.B1, harness.content.tmap), day=10, streak=Streak(current=streak, longest=streak))
    made = await make_learner(harness.pool, harness.content, tg_user_id=uid, nb=nb, now=WED, name=name, **columns)
    await completed(harness.pool, made.id, *list(zip((MONDAY, TUESDAY, WED_MORNING), (7, 8, 9)))[:days])
    if uid != UID:
        [viewer] = await rows(harness.pool, "select id from coach.learner where tg_user_id = %s", UID)
        await befriend(harness.pool, viewer["id"], made.id)
    return made


def line(place: int, name: str, days: int, streak: int, *, today: bool = False, you: bool = False) -> str:
    shown = texts_ru.FRIENDS_YOU.format(name=name) if you else name
    done = texts_ru.FRIENDS_TODAY if today else ""
    return texts_ru.FRIENDS_LINE.format(place=place, name=shown, days=days, streak=streak, today=done)


def board(text: str) -> list[str]:
    """The board's lines: the first block of the screen, under its title."""
    title, *lines = text.split("\n\n")[0].split("\n")
    assert title == texts_ru.FRIENDS_BOARD_TITLE
    return lines


async def opened(harness: Any, uid: int = UID, **kwargs: Any) -> str:
    await harness.say(uid, "/friends", **kwargs)
    return harness.last(uid).text


# The pieces


def test_an_invite_code_is_eight_lowercase_letters_and_digits_drawn_from_the_seed_alone():
    code = friends_flow.invite_code(7)
    assert code == friends_flow.invite_code(7) and len(code) == 8
    assert set(code) <= set("abcdefghijklmnopqrstuvwxyz0123456789")
    assert len({friends_flow.invite_code(seed) for seed in range(50)}) == 50


@pytest.mark.parametrize(
    "payload, code",
    [
        ("ref_ab12cd34", "ab12cd34"),
        (None, None),
        ("", None),
        ("ref_", None),
        ("ref_ab12cd3", None),  # too short
        ("ref_ab12cd345", None),  # too long
        ("ref_AB12CD34", None),  # capitals are no code's
        ("ref_ab12-d34", None),
        ("xref_ab12cd34", None),
        ("ab12cd34", None),
    ],
)
def test_only_a_ref_payload_with_a_well_formed_code_carries_one(payload, code):
    assert friends_flow.code_in(payload) == code


@pytest.mark.parametrize(
    "now, zone, start",
    [
        (WED, "Europe/Moscow", datetime(2026, 12, 6, 21, 0, tzinfo=UTC)),  # Monday 00:00 in Moscow
        (WED, "America/New_York", datetime(2026, 12, 7, 5, 0, tzinfo=UTC)),
        (WED, None, datetime(2026, 12, 7, 0, 0, tzinfo=UTC)),  # no zone yet: UTC
        (datetime(2026, 12, 6, 21, 30, tzinfo=UTC), "Europe/Moscow", datetime(2026, 12, 6, 21, 0, tzinfo=UTC)),
        (datetime(2026, 12, 6, 20, 59, tzinfo=UTC), "Europe/Moscow", datetime(2026, 11, 29, 21, 0, tzinfo=UTC)),
    ],
)
def test_the_week_starts_on_monday_at_midnight_on_the_viewers_clock(now, zone, start):
    assert friends_flow.week_start(now, zone) == start


@pytest.mark.parametrize(
    "first_name, name",
    [
        ("Аня", "Аня"),
        ("  Анна   Мария \n", "Анна Мария"),
        ("Б" * 40, "Б" * 32),
        ("Я" * 31 + "   Ли", "Я" * 31),  # spaces collapsed, cut to 32, then trimmed again
        ("   ", None),
        (None, None),
    ],
)
def test_a_name_is_trimmed_and_cut_to_32_characters(first_name, name):
    assert friends_flow.clean_name(first_name) == name


async def test_friends_is_in_the_command_menu_and_in_help():
    session = RecordingSession()
    await set_commands(Bot(TOKEN, session=session))
    [menu] = session.calls
    assert isinstance(menu, SetMyCommands)
    assert ("friends", texts_ru.CMD_FRIENDS) in [(c.command, c.description) for c in menu.commands]
    assert "/friends" in texts_ru.HELP


# The invite link


async def test_a_stranger_with_a_good_code_is_signed_up_connected_both_ways_and_the_inviter_told_once(harness):
    inviter = await make_learner(harness.pool, harness.content)
    code = await code_of(harness, UID)
    await harness.say(FRIEND, f"/start ref_{code}", first_name="Боб")
    greeting = harness.last(FRIEND)
    assert greeting.text == texts_ru.ONB_GREETING  # signed up exactly as without a code
    new = await learner(harness.pool, FRIEND)
    assert (new["invited_by"], new["name"]) == (inviter.id, "Боб")
    assert (await learner(harness.pool, UID))["invited_by"] is None
    assert await links(harness.pool) == {(inviter.id, new["id"]), (new["id"], inviter.id)}
    joined = texts_ru.FRIENDS_JOINED.format(name="Боб")
    assert joined == "🎉 Боб пришёл по твоей ссылке. Теперь вы видите серии друг друга в /friends"
    assert await notices(harness.pool, inviter.id) == [joined]
    assert await notices(harness.pool, new["id"]) == []
    before = len(harness.chat(UID))
    assert await harness.drain() == 1
    assert [s.text for s in harness.chat(UID)[before:]] == [joined]


@pytest.mark.parametrize("payload", ["ref_zzzzzzzz", "ref_ABCDEFGH", "ref_abc", "hello", "ref_{code}x"])
async def test_a_stranger_with_an_unknown_or_malformed_code_is_signed_up_as_usual(harness, payload):
    inviter = await make_learner(harness.pool, harness.content)
    code = await code_of(harness, UID)
    await harness.say(FRIEND, f"/start {payload.format(code=code)}")
    assert harness.last(FRIEND).text == texts_ru.ONB_GREETING
    assert (await learner(harness.pool, FRIEND))["invited_by"] is None
    assert await links(harness.pool) == set()
    assert await notices(harness.pool, inviter.id) == []


async def usual_start(harness: Any, uid: int) -> list[str]:
    """What a plain /start says to him a minute later: his question sent again, rule card first."""
    harness.clock.advance(MINUTE)
    said = texts(await harness.say(uid, "/start"))
    assert said
    return said


@pytest.mark.parametrize("payload", ["ref_{mine}", "ref_zzzzzzzz", "ref_{theirs}x", "hello"])
async def test_his_own_code_an_unknown_or_a_malformed_one_changes_nothing_and_says_nothing(harness, payload):
    await make_learner(harness.pool, harness.content)
    mine = await code_of(harness, UID)
    await make_learner(harness.pool, harness.content, tg_user_id=FRIEND)
    theirs = await code_of(harness, FRIEND)
    await harness.say(UID, "/start")  # his first question of the day, served
    harness.clock.advance(MINUTE)
    said = texts(await harness.say(UID, f"/start {payload.format(mine=mine, theirs=theirs)}"))
    assert said == await usual_start(harness, UID)  # his usual /start, and nothing more
    assert await links(harness.pool) == set()
    assert (await learner(harness.pool, UID))["invited_by"] is None


async def test_an_existing_learner_with_another_s_code_becomes_a_friend_without_being_invited(harness):
    owner = await make_learner(harness.pool, harness.content)
    code = await code_of(harness, UID)  # opened as "Learner"
    other = await make_learner(harness.pool, harness.content, tg_user_id=FRIEND)
    await harness.say(FRIEND, "/start")
    harness.clock.advance(MINUTE)
    said = texts(await harness.say(FRIEND, f"/start ref_{code}"))
    added = texts_ru.FRIENDS_ADDED.format(name="Learner")
    assert added == "🤝 Теперь вы с Learner друзья. Серии друг друга видно в /friends"
    assert said == [added, *await usual_start(harness, FRIEND)]  # one line, then his usual /start
    assert await links(harness.pool) == {(owner.id, other.id), (other.id, owner.id)}
    assert (await learner(harness.pool, FRIEND))["invited_by"] is None  # he was not invited into the bot
    assert await notices(harness.pool, owner.id) == []


async def test_opening_the_same_link_twice_changes_nothing(harness):
    inviter = await make_learner(harness.pool, harness.content)
    code = await code_of(harness, UID)
    await harness.say(FRIEND, f"/start ref_{code}", first_name="Боб")
    friend_row = await learner(harness.pool, FRIEND)
    said = texts(await harness.say(FRIEND, f"/start ref_{code}", first_name="Боб"))
    assert said == [texts_ru.ONB_GREETING]  # his current step again, as a plain /start gives it
    assert await learner(harness.pool, FRIEND) == friend_row
    assert len(await links(harness.pool)) == 2
    assert len(await notices(harness.pool, inviter.id)) == 1
    await make_learner(harness.pool, harness.content, tg_user_id=OTHER)
    assert texts(await harness.say(OTHER, f"/start ref_{code}"))[0] == texts_ru.FRIENDS_ADDED.format(name="Learner")
    harness.clock.advance(MINUTE)
    said = texts(await harness.say(OTHER, f"/start ref_{code}"))
    assert said == await usual_start(harness, OTHER)  # no line the second time
    assert len(await links(harness.pool)) == 4
    assert (await learner(harness.pool, OTHER))["invited_by"] is None
    assert len(await notices(harness.pool, inviter.id)) == 1


async def test_a_stranger_turned_away_by_the_full_beta_is_connected_to_nobody(harness):
    inviter = await make_learner(harness.pool, harness.content)
    code = await code_of(harness, UID)
    async with harness.pool.connection() as conn:
        await conn.execute(
            "insert into coach.learner (tg_user_id, chat_id, created_at)"
            " select g, g, %s from generate_series(50001::bigint, 50199::bigint) g",
            (T0,),
        )
    await harness.say(FRIEND, f"/start ref_{code}")
    assert harness.last(FRIEND).text == texts_ru.REPLY_BETA_FULL
    assert await rows(harness.pool, "select id from coach.learner where tg_user_id = %s", FRIEND) == []
    assert await links(harness.pool) == set()
    assert await notices(harness.pool, inviter.id) == []


async def test_the_name_is_kept_from_telegram_on_start_and_on_the_friends_screen(harness):
    await make_learner(harness.pool, harness.content, name="Старое")
    await harness.say(UID, "/start", first_name="  Новое   имя ")
    assert (await learner(harness.pool, UID))["name"] == "Новое имя"
    await harness.say(UID, "/friends", first_name="Я" * 40)
    assert (await learner(harness.pool, UID))["name"] == "Я" * 32
    await harness.say(FRIEND, "/start", first_name="Боб")  # a stranger's name is kept at sign-up
    assert (await learner(harness.pool, FRIEND))["name"] == "Боб"


# The friends screen


async def test_the_code_is_made_once_and_the_link_and_the_share_button_carry_it(harness):
    await make_learner(harness.pool, harness.content)
    await harness.say(UID, "/friends")
    first = harness.last(UID)
    code = (await learner(harness.pool, UID))["invite_code"]
    link = f"https://t.me/{BOT_USERNAME}?start=ref_{code}"
    assert friends_flow.code_in(f"ref_{code}") == code
    assert first.text == "\n\n".join([texts_ru.FRIENDS_NONE, texts_ru.FRIENDS_LINK.format(link=link)])
    [share] = first.buttons
    parts = urlsplit(share)
    assert (parts.scheme, parts.netloc, parts.path) == ("https", "t.me", "/share/url")
    assert parse_qs(parts.query) == {"url": [link], "text": [texts_ru.FRIENDS_SHARE_TEXT]}
    await harness.say(UID, "/profile")
    profile = harness.last(UID)
    assert FRIENDS_TAP in profile.buttons
    await harness.tap(UID, FRIENDS_TAP, message_id=profile.message_id)  # the profile's button: the same screen
    again = harness.last(UID)
    assert (again.message_id != profile.message_id, again.text, again.buttons) == (True, first.text, first.buttons)
    assert (await learner(harness.pool, UID))["invite_code"] == code


async def test_a_code_another_learner_holds_is_drawn_again(pool, content, contents):
    await make_learner(pool, content, tg_user_id=FRIEND, invite_code=friends_flow.invite_code(1))
    await make_learner(pool, content)
    seeds = iter([1, 1, 2])
    async with learner_tx(pool, contents, UID, T0) as tx:
        assert tx is not None
        await friends_flow.show(tx, T0, "Learner", bot_username=BOT_USERNAME, seeds=lambda: next(seeds))
    assert (await learner(pool, UID))["invite_code"] == friends_flow.invite_code(2)
    assert (await learner(pool, FRIEND))["invite_code"] == friends_flow.invite_code(1)


async def test_the_board_ranks_by_days_this_week_then_streak_then_name(harness):
    harness.clock.set(WED)
    await person(harness, UID, "Влад")
    await person(harness, 2001, "Ася", streak=9, days=1)
    await person(harness, 2002, "Борис", days=3)
    await person(harness, 2003, "Вера", streak=5, days=2)
    await person(harness, 2004, "Анна", streak=5, days=2)
    await person(harness, 2005, "Глеб", streak=7, days=2)
    text = await opened(harness, first_name="Влад")
    assert board(text) == [
        line(1, "Борис", 3, 0),
        line(2, "Глеб", 2, 7),
        line(3, "Анна", 2, 5),
        line(4, "Вера", 2, 5),
        line(5, "Ася", 1, 9),
        line(6, "Влад", 0, 0, you=True),
    ]
    assert text.split("\n\n")[1:] == [
        texts_ru.FRIENDS_RULES,
        texts_ru.FRIENDS_LINK.format(link=f"https://t.me/{BOT_USERNAME}?start=ref_{friends_flow.invite_code(1)}"),
    ]
    assert len(texts_ru.FRIENDS_RULES.split("\n")) == 2


async def test_the_week_begins_on_monday_on_the_viewer_s_clock_for_everyone_on_his_board(harness):
    harness.clock.set(WED)
    await person(harness, UID, "Влад", zone="Europe/Moscow")
    far = await person(harness, FRIEND, "Боб", zone="America/New_York")  # his own zone does not matter
    sunday_night = datetime(2026, 12, 6, 20, 30, tzinfo=UTC)  # 23:30 on Sunday in Moscow: last week
    monday_night = datetime(2026, 12, 6, 21, 30, tzinfo=UTC)  # 00:30 on Monday in Moscow: this week
    await completed(harness.pool, far.id, (sunday_night, 5), (monday_night, 6))
    assert board(await opened(harness, first_name="Влад")) == [line(1, "Боб", 1, 0), line(2, "Влад", 0, 0, you=True)]
    # a viewer still in the start flow has no zone: his week begins at midnight UTC, when both were last week
    await make_learner(
        harness.pool,
        harness.content,
        tg_user_id=OTHER,
        onboarding_step="interests",
        zone=None,
        local_time=None,
        next_boundary_at=None,
    )
    await befriend(harness.pool, (await learner(harness.pool, OTHER))["id"], far.id)
    text = await opened(harness, OTHER, first_name="Ян")
    assert board(text) == [line(1, "Боб", 0, 0), line(2, "Ян", 0, 0, you=True)]


async def test_each_learner_day_counts_once_and_a_week_holds_at_most_seven(harness):
    harness.clock.set(WED)
    await person(harness, UID, "Влад")
    busy = await person(harness, FRIEND, "Боб")
    hours = [MONDAY + timedelta(hours=3 * n) for n in range(8)]
    await completed(harness.pool, busy.id, *zip(hours, range(1, 9)), (WED_MORNING, 8))  # day 8 logged twice
    twice = await person(harness, OTHER, "Ева")
    await completed(harness.pool, twice.id, (MONDAY, 3), (TUESDAY, 3))
    assert board(await opened(harness, first_name="Влад")) == [
        line(1, "Боб", 7, 0),
        line(2, "Ева", 1, 0),
        line(3, "Влад", 0, 0, you=True),
    ]


async def test_today_is_done_when_his_current_day_is_completed_and_the_streak_counts_it(harness):
    harness.clock.set(WED)
    me = await person(harness, UID, "Влад", streak=4)
    await completed(harness.pool, me.id, (WED_MORNING, 10))  # his day 10, still running
    done = await person(harness, 2001, "Аня", streak=2)
    await completed(harness.pool, done.id, (WED_MORNING, 10))
    yesterday = await person(harness, 2002, "Боб", streak=2)
    await completed(harness.pool, yesterday.id, (WED_MORNING, 9))
    ended = await person(harness, 2003, "Вера", streak=2, next_boundary_at=WED - timedelta(hours=1))
    await completed(harness.pool, ended.id, (WED_MORNING, 10))  # completed, but his day ended: not today's
    assert board(await opened(harness, first_name="Влад")) == [
        line(1, "Влад", 1, 5, today=True, you=True),  # 4 closed days and today's, as his day card shows it
        line(2, "Аня", 1, 3, today=True),
        line(3, "Вера", 1, 3),
        line(4, "Боб", 1, 2),
    ]


async def test_a_friend_without_a_name_is_shown_as_a_friend_and_names_are_escaped(harness):
    harness.clock.set(WED)
    await person(harness, UID, "Влад")
    await person(harness, FRIEND, None, days=2)
    await person(harness, OTHER, "<b>Bob</b> & Co", days=1)
    text = await opened(harness, first_name="<i>me</i>")
    assert board(text) == [
        line(1, texts_ru.FRIENDS_NO_NAME, 2, 0),
        line(2, html.escape("<b>Bob</b> & Co"), 1, 0),
        line(3, html.escape("<i>me</i>"), 0, 0, you=True),
    ]
    assert "<b>Bob</b>" not in text and "<i>me</i>" not in text
    assert_telegram_html(text)


async def test_the_board_shows_the_top_twenty_and_how_many_more(harness):
    harness.clock.set(WED)
    me = await person(harness, UID, "Влад", days=1)
    async with harness.pool.connection() as conn:
        made = await (
            await conn.execute(
                "insert into coach.learner (tg_user_id, chat_id, created_at, name)"
                " select g, g, %s, 'F' || lpad((g - 5000)::text, 2, '0') from generate_series(5001, 5022) g"
                " returning id",
                (WED,),
            )
        ).fetchall()
        for row in made:
            await friends.befriend(conn, me.id, row["id"], WED)
    text = await opened(harness, first_name="Влад")
    lines = board(text)
    assert lines == [
        line(1, "Влад", 1, 0, you=True),
        *(line(n + 1, f"F{n:02d}", 0, 0) for n in range(1, 20)),
        texts_ru.FRIENDS_MORE.format(n=3),
    ]


async def test_nothing_of_a_friend_s_level_themes_or_mistakes_is_shown(harness):
    harness.clock.set(WED)
    tmap = harness.content.tmap
    theme = tmap.at(Level.C1)[0]
    hits = tuple(TagHit(tag, "family", theme.id, theme.id, 9) for tag in theme.tags)
    nb = replace(new_notebook(Level.C1, tmap), day=10, tag_hits=hits, streak=Streak(3, 3, 1))
    await person(harness, UID, "Влад")
    friend = await make_learner(
        harness.pool, harness.content, tg_user_id=FRIEND, nb=nb, now=WED, name="Аня", custom_interest="кошки"
    )
    await befriend(harness.pool, (await learner(harness.pool, UID))["id"], friend.id)
    text = await opened(harness, first_name="Влад")
    assert "Аня" in text
    assert not [level.label for level in Level if level.label in text]
    assert not [t for t in harness.content.themes if t in text or harness.content.title(t) in text]
    assert not [tag for tag in theme.tags if tag in text]
    assert "ошиб" not in text.lower() and "кошки" not in text and "уровень" not in text.split("\n\n")[0].lower()


async def test_a_learner_in_the_start_flow_may_open_the_screen_and_shows_zero_days(harness):
    await harness.say(UID, "/start")  # a stranger, signed up: his notebook comes later
    text = await opened(harness)
    assert text.startswith(texts_ru.FRIENDS_NONE)
    inviter_code = (await learner(harness.pool, UID))["invite_code"]
    await harness.say(FRIEND, f"/start ref_{inviter_code}", first_name="Боб")
    assert board(await opened(harness, FRIEND, first_name="Боб")) == [
        line(1, "Learner", 0, 0),  # a tie on days and streak: by name, and Latin comes before Cyrillic
        line(2, "Боб", 0, 0, you=True),
    ]


async def test_deleting_his_data_removes_his_friendships_both_ways_and_who_he_invited_keeps_his_row(harness):
    first = await make_learner(harness.pool, harness.content)
    await harness.say(FRIEND, f"/start ref_{await code_of(harness, UID)}")
    middle = await learner(harness.pool, FRIEND)
    await harness.say(OTHER, f"/start ref_{await code_of(harness, FRIEND)}")
    last = await learner(harness.pool, OTHER)
    assert (middle["invited_by"], last["invited_by"]) == (first.id, middle["id"])
    assert len(await links(harness.pool)) == 4
    await harness.tap(FRIEND, Misc(k="del", v="yes").pack(), message_id=1)
    assert await rows(harness.pool, "select id from coach.learner where tg_user_id = %s", FRIEND) == []
    assert await links(harness.pool) == set()
    assert (await learner(harness.pool, OTHER))["invited_by"] is None  # set null: his own row stays
    assert (await learner(harness.pool, UID))["invite_code"] is not None
    assert texts_ru.FRIENDS_NONE in await opened(harness)


# The migration


@pytest.fixture
def before_friends(pg_template: devdb.Cluster, tmp_path: Path) -> Iterator[str]:
    """A database with the migrations before this one applied, as the live database has them; its dsn."""
    name = f"m_{uuid.uuid4().hex[:12]}"
    admin(pg_template, f"create database {name} owner coach_owner")
    earlier = tmp_path / "migrations"
    earlier.mkdir()
    for path in MIGRATIONS.glob("*.sql"):
        if path.name < FRIENDS_MIGRATION:
            (earlier / path.name).write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    devdb.apply_migrations(pg_template.dsn(name), earlier)
    yield pg_template.dsn(name)
    admin(pg_template, f"drop database {name} with (force)")


def test_the_migration_keeps_every_learner_as_he_was_and_rewrites_no_row(before_friends):
    with psycopg.connect(before_friends, row_factory=dict_row) as conn:
        conn.execute(
            "insert into coach.learner (tg_user_id, chat_id, created_at, onboarding_step, zone, day, quiet)"
            " values (11, 11, %s, 'done', 'Europe/Berlin', 4, true), (12, 12, %s, 'greeting', null, 0, false)",
            (T0, T0),
        )
        conn.execute(
            "insert into coach.event (learner_id, at, kind, data)"
            " select id, %s, 'day_completed', '{\"day\": 3}' from coach.learner where tg_user_id = 11",
            (T0,),
        )
        before = conn.execute("select * from coach.learner order by id").fetchall()
        file_before = conn.execute("select pg_relation_filenode('coach.learner') as f").fetchone()
    later = sorted(path.name for path in MIGRATIONS.glob("*.sql") if path.name > FRIENDS_MIGRATION)
    assert devdb.apply_migrations(before_friends, MIGRATIONS) == [FRIENDS_MIGRATION, *later]
    with psycopg.connect(before_friends, row_factory=dict_row) as conn:
        after = conn.execute("select * from coach.learner order by id").fetchall()
        file_after = conn.execute("select pg_relation_filenode('coach.learner') as f").fetchone()
        friend_rows = conn.execute("select count(*) as n from coach.friend").fetchone()
        events = conn.execute("select count(*) as n from coach.event").fetchone()
    assert file_after == file_before  # the table was not rewritten
    assert after == [{**row, **NEW_COLUMNS} for row in before]
    assert (friend_rows, events) == ({"n": 0}, {"n": 1})


async def test_a_friendship_is_two_rows_never_with_himself(pool, content):
    a = await make_learner(pool, content)
    b = await make_learner(pool, content, tg_user_id=FRIEND)
    c = await make_learner(pool, content, tg_user_id=OTHER)
    async with pool.connection() as conn:
        assert await friends.befriend(conn, a.id, b.id, T0) is True
        assert await friends.befriend(conn, b.id, a.id, T0 + timedelta(days=1)) is False  # friends already
        assert await friends.befriend(conn, c.id, a.id, T0) is True
        assert await friends.friend_ids(conn, a.id) == [b.id, c.id]
        assert await friends.friend_ids(conn, b.id) == [a.id]
    assert await rows(pool, "select distinct since from coach.friend") == [{"since": T0}]
    with pytest.raises(psycopg.errors.CheckViolation):
        async with pool.connection() as conn:
            await conn.execute(
                "insert into coach.friend (learner_id, friend_id, since) values (%s, %s, %s)", (a.id, a.id, T0)
            )
