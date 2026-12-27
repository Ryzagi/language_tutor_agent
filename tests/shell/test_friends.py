"""Friends (2026-12-10): the invite link, becoming friends by it, the friends screen with the weekly board, the freeze
an invited friend's third day gives both, and the nudge a finished day sends the friends who have not finished theirs;
the learner's controls (a friend removed, friends' nudges off, a new link), the limit on friends and the names that
advertise, which no other learner sees.
"""

import asyncio
import html
import re
import unicodedata
import uuid
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import psycopg
import pytest
from aiogram.methods import AnswerCallbackQuery, SendAnimation, SendMessage
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from coach import devdb
from coach.content.model import Content
from coach.engine.codec import notebook_from_json
from coach.engine.levels import Level
from coach.engine.notebook import Notebook, Streak, TagHit
from coach.engine.session import new_notebook
from coach.flow import daily
from coach.flow import friends as friends_flow
from coach.flow.out import Button, Edit, Out, Screen, Send, Toast
from coach.render import texts_ru
from coach.render.callbacks import Fr, Menu, Misc
from coach.store import friends, outbox
from coach.store.content import ContentCache
from coach.store.learners import Learner, by_id_tx, learner_tx
from tests.shell.conftest import BOT_USERNAME, MIGRATIONS, T0, admin, make_learner
from tests.shell.telegram_html import assert_telegram_html

UID, FRIEND, OTHER = 1001, 2002, 3003
INVITER = 4004
NOON = datetime(2026, 12, 9, 11, 0, tzinfo=UTC)  # 12:00 in Berlin, where every friend made here lives
BLAME = ("сорв", "пропуст", "потеря")  # a broken streak, a missed day, a loss: never in a friend's message
SETTLED = 10  # seconds: a transaction that should never wait is given this long before the test calls it stuck
FRIENDS_TAP = Misc(k="friends", v="1").pack()
WED = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)  # a Wednesday: the week began on Monday 7 December
MONDAY, TUESDAY = datetime(2026, 12, 7, 12, 0, tzinfo=UTC), datetime(2026, 12, 8, 12, 0, tzinfo=UTC)
WED_MORNING = datetime(2026, 12, 9, 8, 0, tzinfo=UTC)
MINUTE = timedelta(minutes=1)
FRIENDS_MIGRATION = "20261210100000_coach_friends.sql"
POSTHOG_MIGRATION = "20261223101000_coach_posthog.sql"  # gives each learner a random id, which rewrites his row
NEW_COLUMNS = {
    "course_done_day": 0,
    "course_answered_day": 0,
    "name": None,
    "invite_code": None,
    "invited_by": None,
    "invite_rewarded": False,
    "pending_freezes": 0,
    "friend_nudge_day": 0,
    "friend_nudges": True,
    "weekly_note_at": None,  # these two by the weekly note's migration, applied after this one
    "weekly_note": True,
    "sound": True,  # and this one by the recordings'
}
MANAGE, BACK, NEW_LINK = Fr(k="menu", v=0).pack(), Fr(k="back", v=0).pack(), Fr(k="link", v=0).pack()
HIDDEN = "Друг"  # the name another learner sees for a name that advertises
ZWJ, ZWNJ = "\N{ZERO WIDTH JOINER}", "\N{ZERO WIDTH NON-JOINER}"  # the two format characters a stored name keeps
MOST = 50  # the friends a learner may have


async def rows(pool: Any, query: str, *args: Any) -> list[dict[str, Any]]:
    async with pool.connection() as conn:  # None, not (): with () psycopg reads a literal % as a placeholder
        return await (await conn.execute(query, args or None)).fetchall()


async def learner(pool: Any, uid: int) -> dict[str, Any]:
    [row] = await rows(pool, "select * from coach.learner where tg_user_id = %s", uid)
    return row


async def links(pool: Any) -> set[tuple[int, int]]:
    return {(r["learner_id"], r["friend_id"]) for r in await rows(pool, "select * from coach.friend")}


def texts(calls: list[Any]) -> list[str]:
    """The texts of the messages sent among ``calls``, the greeting's under its film among them."""
    sent = [
        c.text if isinstance(c, SendMessage) else c.caption for c in calls if isinstance(c, SendMessage | SendAnimation)
    ]
    return [text for text in sent if text is not None]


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


def notebook(content: Content, *, day: int, freezes: int = 1, **changes: Any) -> Notebook:
    """A B1 notebook on learner-day ``day`` holding ``freezes`` freezes, with ``changes``."""
    nb = new_notebook(Level.B1, content.tmap)
    return replace(nb, day=day, streak=Streak(day - 1, day - 1, freezes), **changes)


async def ends(pool: Any, contents: ContentCache, uid: int, day: int, now: datetime = T0) -> list[Out]:
    """His learner-day ``day`` ends with its planned set answered: what ``daily.day_end`` gives him."""
    async with learner_tx(pool, contents, uid, now) as tx:
        assert tx is not None and tx.nb is not None
        tx.nb = replace(tx.nb, day=day, today=replace(tx.nb.today, served_main=3, answered=3))
        return await daily.day_end(tx)


def under_card(outs: list[Out]) -> list[str]:
    """The texts of the messages a day's end sends after its card."""
    card, *rest = [o.screen.text for o in outs if isinstance(o, Send)]
    assert card.startswith(texts_ru.DAY_CARD_TITLE)
    return rest


async def streak_of(pool: Any, uid: int) -> Streak:
    [row] = await rows(
        pool,
        "select n.body from coach.notebook n join coach.learner l on l.id = n.learner_id where l.tg_user_id = %s",
        uid,
    )
    return notebook_from_json(row["body"]).streak


async def invited_pair(
    pool: Any, content: Content, *, freezes: int = 1, inviter_freezes: int = 1, done: tuple[int, ...] = (1, 2)
) -> tuple[Learner, Learner]:
    """Аня, and Боб whom she invited, friends since; he is on his learner-day 3 with the days ``done`` logged
    complete."""
    inviter = await make_learner(
        pool, content, tg_user_id=INVITER, nb=notebook(content, day=5, freezes=inviter_freezes), name="Аня"
    )
    invited = await make_learner(
        pool, content, nb=notebook(content, day=3, freezes=freezes), name="Боб", invited_by=inviter.id
    )
    await befriend(pool, inviter.id, invited.id)
    await completed(pool, invited.id, *((T0 - timedelta(days=4 - day), day) for day in done))
    return inviter, invited


async def finisher(pool: Any, content: Content, uid: int = UID, *, now: datetime = NOON, **columns: Any) -> Learner:
    """Боб, on his learner-day 10, made at ``now``: ``ends`` closes it."""
    columns = {"name": "Боб", **columns}
    return await make_learner(pool, content, tg_user_id=uid, nb=notebook(content, day=10), now=now, **columns)


async def friend_of(
    pool: Any,
    content: Content,
    of: Learner,
    uid: int,
    *,
    now: datetime = NOON,
    nb: Notebook | None = None,
    **columns: Any,
) -> Learner:
    """A learner in Berlin on his learner-day 7, made at ``now``, who has not finished it; a friend of ``of``."""
    made = await make_learner(pool, content, tg_user_id=uid, nb=nb or notebook(content, day=7), now=now, **columns)
    await befriend(pool, of.id, made.id)
    return made


def removing(friend_id: int) -> str:
    return Fr(k="rm", v=friend_id).pack()


def nudges(on: bool) -> str:
    """The toggle's tap that turns his friends' nudges ``on`` or off."""
    return Fr(k="nudge", v=int(on)).pack()


def toast(calls: list[Any]) -> str | None:
    [answered] = [c for c in calls if isinstance(c, AnswerCallbackQuery)]
    return answered.text


async def control(
    pool: Any, contents: ContentCache, uid: int, key: str = "menu", value: int = 0, *, now: datetime = NOON
) -> list[Out]:
    """His tap on the friends control ``key``/``value`` in his message 5, through the flow."""
    async with learner_tx(pool, contents, uid, now) as tx:
        assert tx is not None
        seeds = iter(range(100, 200)).__next__
        return await friends_flow.choose(
            tx, now, None, key, value, message_id=5, bot_username=BOT_USERNAME, seeds=seeds
        )


async def crowd(pool: Any, learner_id: int, n: int, first_uid: int) -> None:
    """``n`` new learners, Telegram ids from ``first_uid`` on, each a friend of ``learner_id``."""
    async with pool.connection() as conn:
        made = await (
            await conn.execute(
                "insert into coach.learner (tg_user_id, chat_id, created_at)"
                " select g, g, %s from generate_series(%s::bigint, %s::bigint) g returning id",
                (T0, first_uid, first_uid + n - 1),
            )
        ).fetchall()
        for row in made:
            await friends.befriend(conn, learner_id, row["id"], T0)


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


@pytest.mark.parametrize(
    "first_name, name",
    [
        ("Bob\N{RIGHT-TO-LEFT OVERRIDE}evil", "Bobevil"),  # it would reorder the rest of the line
        ("\N{LEFT-TO-RIGHT ISOLATE}Аня\N{POP DIRECTIONAL ISOLATE}", "Аня"),  # direction isolates
        ("\N{LEFT-TO-RIGHT MARK}Bob\N{ZERO WIDTH SPACE}", "Bob"),  # a direction mark and a zero-width space
        ("Ann\N{SOFT HYPHEN}Marie", "AnnMarie"),
        ("\N{ZERO WIDTH NO-BREAK SPACE}Bob", "Bob"),  # a byte order mark
        ("Bob\x07\x00\x7f\x85", "Bob"),  # control characters
        ("Bob\N{LINE SEPARATOR}Smith\x1fX", "Bob Smith X"),  # a line separator and a unit separator are spaces
        ("\N{ZERO WIDTH SPACE}" * 40 + "Аня", "Аня"),  # dropped before the cut: the 32 characters are ones that show
        ("\N{RIGHT-TO-LEFT OVERRIDE}\N{ZERO WIDTH SPACE}\x07", None),  # nothing that shows: no name
        (" \N{ZERO WIDTH JOINER}\N{ZERO WIDTH NON-JOINER} ", None),  # the joiners alone show nothing either
    ],
)
def test_a_stored_name_holds_no_format_or_control_character_but_the_two_joiners(first_name, name):
    assert friends_flow.clean_name(first_name) == name
    kept = [c for c in name or "" if unicodedata.category(c) in ("Cf", "Cc")]
    assert not [c for c in kept if c not in (ZWJ, ZWNJ)]


@pytest.mark.parametrize(
    "first_name",
    [
        "👨\N{ZERO WIDTH JOINER}👩\N{ZERO WIDTH JOINER}👧 Семья",  # a family: three emoji joined into one
        "🏳\N{VARIATION SELECTOR-16}\N{ZERO WIDTH JOINER}🌈 Ли",
        "می\N{ZERO WIDTH NON-JOINER}خواهم",  # a script that needs the non-joiner to be spelled right
        "क्\N{ZERO WIDTH JOINER}ष",
    ],
)
def test_a_name_keeps_its_joiners_and_is_stored_whole(first_name):
    assert friends_flow.clean_name(first_name) == first_name
    assert friends_flow.shown_name(first_name, texts_ru) == first_name


def test_a_domain_split_by_joiners_is_stored_with_them_and_still_shown_as_a_friend():
    stored = friends_flow.clean_name(f"spam{ZWJ}.{ZWJ}ru")
    assert stored == f"spam{ZWJ}.{ZWJ}ru"
    assert friends_flow.shown_name(stored, texts_ru) == HIDDEN


async def test_a_right_to_left_override_in_a_telegram_name_reaches_nobody(harness):
    first_name = "Bob\N{RIGHT-TO-LEFT OVERRIDE}\N{LEFT-TO-RIGHT ISOLATE}moc.ecivres\N{ZERO WIDTH SPACE}"
    await harness.say(FRIEND, "/start", first_name=first_name)
    assert (await learner(harness.pool, FRIEND))["name"] == "Bobmoc.ecivres"


ADVERTISING = [
    "Bob http",
    "HTTPS bob",
    "Hxxp HtTp",
    "www.",
    "WWW bob WwW.x",
    "t.me/bob",
    "T.ME",
    "@bob",
    "bob@",
    "shop.ru",
    "Shop.COM",
    "магазин.рф",
    "Bob.Ли",
    "a.bc d",
    "Bob\x07",
    "\x00Bob",
    "Bob\x7f",
    "Bob\x85",
    "Bob\nx",
    "Bob\rx",
    "Bob x",
    "Bob ",
    "＠bob",  # a full-width @ is an @
    "ｗｗｗ．bob",
    "shop\u200b.\u200bru",  # a zero-width space does not hide a domain
    "spam\N{ZERO WIDTH JOINER}.\N{ZERO WIDTH JOINER}ru",  # nor do the joiners a stored name keeps
    "spam\N{ZERO WIDTH NON-JOINER}.ru",
    "spam\u3002ru",  # an ideographic full stop
    "spam\uff61ru",  # a half-width one
    "spam\uff0eru",  # a full-width one
    "spam . ru",  # a dot with spaces around it, between two parts of a domain
    "SPAM \u3002 RU",
    "spam  .  ru",
    "spam1 . ru",
]
ORDINARY = [
    "Аня",
    "Анна.",
    "Bob.",
    "J.",
    "J. R.",
    "J.R.",
    "Mr. Bob",
    "O'Brien",
    "Д’Артаньян",
    "Jean-Luc",
    "Ann Marie",
    "A.1",
    "x.y",
    "Ли_.",
    "👨‍👩‍👧 Семья",
    "Боб & Ко",
    "О'Нил",
    "Анна .",  # a dot with spaces around it, but no domain after it
    "J . R.",
    "Анна. Мария",  # a space after the dot only, as after an initial
]


@pytest.mark.parametrize("name", ADVERTISING)
def test_a_name_with_a_link_an_address_or_a_control_character_advertises(name):
    assert friends_flow.advertises(name)
    assert friends_flow.shown_name(name, texts_ru) == HIDDEN


@pytest.mark.parametrize("name", ORDINARY)
def test_an_ordinary_name_does_not_advertise(name):
    assert not friends_flow.advertises(name)
    assert friends_flow.shown_name(name, texts_ru) == name


def test_a_learner_without_a_name_is_shown_as_a_friend():
    assert friends_flow.shown_name(None, texts_ru) == HIDDEN == texts_ru.FRIENDS_NO_NAME


async def test_friends_is_in_the_menu_and_in_help(harness):
    await make_learner(harness.pool, harness.content)
    await harness.say(UID, "/menu")
    assert Menu(k="friends").pack() in harness.last(UID).buttons
    assert texts_ru.MENU_BUTTON_FRIENDS.split()[-1] in texts_ru.HELP  # the button's word, in the help's list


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
    assert joined == (
        "🎉 По твоей ссылке пришёл новый друг: Боб. Теперь вы видите серии друг друга в «Друзьях» (/menu). "
        "Убрать из друзей можно там же."
    )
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
    await harness.say(FRIEND, "/start", first_name="Ян & Ко")
    harness.clock.advance(MINUTE)
    said = texts(await harness.say(FRIEND, f"/start ref_{code}", first_name="Ян & Ко"))
    added = texts_ru.FRIENDS_ADDED.format(name="Learner")
    assert added == "🤝 Learner теперь у тебя в друзьях. Ваши серии видны в «Друзьях» (/menu)."
    # the two sides of one friendship read the same; the link's owner, who did not choose it, also hears how to undo it
    assert texts_ru.FRIENDS_CONNECTED == texts_ru.FRIENDS_ADDED + " Убрать из друзей можно там же."
    assert said == [added, *await usual_start(harness, FRIEND)]  # one line, then his usual /start
    assert await links(harness.pool) == {(owner.id, other.id), (other.id, owner.id)}
    assert (await learner(harness.pool, FRIEND))["invited_by"] is None  # he was not invited into the bot
    told = texts_ru.FRIENDS_CONNECTED.format(name="Ян &amp; Ко")  # the link's owner is told too, the name escaped
    assert texts_ru.FRIENDS_CONNECTED.format(name="Ян") == (
        "🤝 Ян теперь у тебя в друзьях. Ваши серии видны в «Друзьях» (/menu). Убрать из друзей можно там же."
    )
    assert await notices(harness.pool, owner.id) == [told]
    assert await notices(harness.pool, other.id) == []
    before = len(harness.chat(UID))
    assert await harness.drain() == 1
    assert [s.text for s in harness.chat(UID)[before:]] == [told]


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
    assert await notices(harness.pool, inviter.id) == [  # one notice for each, none for the second opening
        texts_ru.FRIENDS_JOINED.format(name="Боб"),
        texts_ru.FRIENDS_CONNECTED.format(name="Learner"),
    ]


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
    share, manage = first.buttons
    assert manage == MANAGE
    parts = urlsplit(share)
    assert (parts.scheme, parts.netloc, parts.path) == ("https", "t.me", "/share/url")
    assert parse_qs(parts.query) == {
        "url": [link],
        "text": ["Тренирую английский по паре вопросов в день. Давай вместе: будем видеть серии друг друга."],
    }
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


@pytest.mark.parametrize("ahead, more", [(20, []), (22, [texts_ru.FRIENDS_MORE.format(n=2)])])
async def test_his_own_line_follows_the_twenty_shown_with_his_real_place(harness, ahead, more):
    harness.clock.set(WED)
    me = await person(harness, UID, "Влад")  # no day this week: below every friend
    async with harness.pool.connection() as conn:
        made = await (
            await conn.execute(
                "insert into coach.learner (tg_user_id, chat_id, created_at, name)"
                " select g, g, %s, 'F' || lpad((g - 5000)::text, 2, '0') from generate_series(5001, %s) g"
                " returning id",
                (WED, 5000 + ahead),
            )
        ).fetchall()
        for row in made:
            await friends.befriend(conn, me.id, row["id"], WED)
    for row in made:
        await completed(harness.pool, row["id"], (MONDAY, 1))
    assert board(await opened(harness, first_name="Влад")) == [
        *(line(n, f"F{n:02d}", 1, 0) for n in range(1, 21)),
        line(ahead + 1, "Влад", 0, 0, you=True),
        *more,  # the others not shown, he not among them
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


# The invite reward


async def test_an_invited_learner_s_third_day_gives_him_and_his_inviter_a_freeze_once(pool, content, contents):
    inviter, invited = await invited_pair(pool, content, done=(1,))
    assert under_card(await ends(pool, contents, UID, 2)) == []  # his second day: nothing yet
    assert (await learner(pool, INVITER))["pending_freezes"] == 0
    assert under_card(await ends(pool, contents, UID, 3)) == [texts_ru.FRIENDS_REWARD_BOTH.format(name="Аня")]
    assert texts_ru.FRIENDS_REWARD_BOTH.format(name="Аня") == "🥶 За твои три дня ты и Аня получили по заморозке серии."
    assert (await streak_of(pool, UID)).freezes == 2
    assert (await learner(pool, UID))["invite_rewarded"] is True
    assert (await learner(pool, INVITER))["pending_freezes"] == 1
    assert (await streak_of(pool, INVITER)).freezes == 1  # her notebook is not touched from his transaction
    notice = texts_ru.FRIENDS_REWARD_NOTICE.format(name="Боб")
    assert notice == "🥶 Боб: третий день закрыт. Тебе заморозка серии, если запас ещё не полный."
    assert await notices(pool, inviter.id) == [notice]
    [queued] = await rows(pool, "select kind, learner_day, due_at, expires_at from coach.outbox")
    assert queued == {"kind": "notice", "learner_day": 5, "due_at": T0, "expires_at": T0 + timedelta(hours=24)}
    assert under_card(await ends(pool, contents, UID, 3)) == []  # the same day's end again, its card lost: once
    assert under_card(await ends(pool, contents, UID, 4)) == []  # the fourth day: nothing more
    assert (await streak_of(pool, UID)).freezes == 2
    assert (await learner(pool, INVITER))["pending_freezes"] == 1
    assert await notices(pool, inviter.id) == [notice]
    calls = await rows(pool, "select name from coach.engine_call where learner_id = %s order by seq", invited.id)
    assert [c["name"] for c in calls] == ["give_freeze"]


async def test_a_day_logged_complete_twice_counts_once(pool, content, contents):
    inviter, invited = await invited_pair(pool, content, done=(1,))
    await completed(pool, invited.id, (T0 - timedelta(hours=1), 1))  # day 1 again
    assert under_card(await ends(pool, contents, UID, 2)) == []
    assert (await learner(pool, UID))["invite_rewarded"] is False
    assert await notices(pool, inviter.id) == []
    assert under_card(await ends(pool, contents, UID, 3)) == [texts_ru.FRIENDS_REWARD_BOTH.format(name="Аня")]


async def test_a_holder_of_two_freezes_gets_no_third_and_hears_that_his_friend_got_one(pool, content, contents):
    inviter, _ = await invited_pair(pool, content, freezes=2)
    line = texts_ru.FRIENDS_REWARD_FRIEND.format(name="Аня")
    assert line == "🥶 За твои три дня Аня получает заморозку серии, а у тебя их и так полный запас."
    assert under_card(await ends(pool, contents, UID, 3)) == [line]
    assert (await streak_of(pool, UID)).freezes == 2
    assert (await learner(pool, UID))["invite_rewarded"] is True
    assert (await learner(pool, INVITER))["pending_freezes"] == 1
    assert await notices(pool, inviter.id) == [texts_ru.FRIENDS_REWARD_NOTICE.format(name="Боб")]


async def test_the_reward_line_comes_under_his_day_card_and_the_inviter_s_freeze_with_her_next_action(harness):
    pool, content = harness.pool, harness.content
    inviter = await make_learner(pool, content, tg_user_id=INVITER, name="Аня")  # holds no freeze
    nb = notebook(content, day=3)
    nb = replace(nb, today=replace(nb.today, served_main=2, answered=2))  # one planned question left
    invited = await make_learner(pool, content, nb=nb, name="Боб", invited_by=inviter.id)
    await befriend(pool, inviter.id, invited.id)
    await completed(pool, invited.id, (T0 - timedelta(days=2), 1), (T0 - timedelta(days=1), 2))
    await harness.say(UID, "/today", first_name="Боб")
    question = harness.last(UID)
    [dont_know] = [b for b in question.buttons if b.startswith("a:") and b.endswith(":9")]
    await harness.tap(UID, dont_know, message_id=question.message_id, first_name="Боб")
    card, line = harness.chat(UID)[-2:]
    assert texts_ru.DAY_CARD_FREEZES.format(freezes=2) in card.text  # the card counts the freeze just given
    assert (line.text, line.buttons) == (texts_ru.FRIENDS_REWARD_BOTH.format(name="Аня"), [])
    before = len(harness.chat(INVITER))
    assert await harness.drain() == 1  # 07:00 in Berlin: too early for a nudge, so her notice alone
    assert [s.text for s in harness.chat(INVITER)[before:]] == [texts_ru.FRIENDS_REWARD_NOTICE.format(name="Боб")]
    assert ((await streak_of(pool, INVITER)).freezes, (await learner(pool, INVITER))["pending_freezes"]) == (0, 1)
    await harness.say(INVITER, "/help", first_name="Аня")  # any action of hers
    assert ((await streak_of(pool, INVITER)).freezes, (await learner(pool, INVITER))["pending_freezes"]) == (1, 0)


async def _say_help(harness: Any) -> None:
    await harness.say(INVITER, "/help")


async def _block(harness: Any) -> None:
    await harness.member(INVITER, "kicked")


async def _worker(harness: Any) -> None:
    [row] = await rows(harness.pool, "select id from coach.learner where tg_user_id = %s", INVITER)
    async with by_id_tx(harness.pool, harness.contents, row["id"], harness.clock()) as tx:
        assert tx is not None


@pytest.mark.parametrize("action", [_say_help, _block, _worker], ids=["help", "block", "worker"])
@pytest.mark.parametrize("held, pending, after", [(0, 1, 1), (1, 1, 2), (0, 3, 2), (2, 1, 2)])
async def test_pending_freezes_become_real_ones_whatever_opens_his_next_transaction(
    harness, action, held, pending, after
):
    await make_learner(
        harness.pool, harness.content, tg_user_id=INVITER, nb=notebook(harness.content, day=5, freezes=held)
    )
    async with harness.pool.connection() as conn:
        await conn.execute("update coach.learner set pending_freezes = %s where tg_user_id = %s", (pending, INVITER))
    await action(harness)
    assert (
        (await streak_of(harness.pool, INVITER)).freezes,
        (await learner(harness.pool, INVITER))["pending_freezes"],
    ) == (
        after,
        0,  # a freeze that does not fit is lost, and nothing is said
    )
    calls = await rows(harness.pool, "select name from coach.engine_call where name = 'give_freeze'")
    assert len(calls) == after - held  # each freeze added is logged, so the log alone rebuilds the notebook


async def test_an_inviter_without_a_notebook_keeps_his_freeze_until_he_has_one(harness):
    await harness.say(INVITER, "/start")  # a stranger, signed up: his notebook comes later
    async with harness.pool.connection() as conn:
        await conn.execute("update coach.learner set pending_freezes = 1 where tg_user_id = %s", (INVITER,))
    await harness.say(INVITER, "/help")
    assert (await learner(harness.pool, INVITER))["pending_freezes"] == 1


async def test_an_invited_learner_whose_inviter_deleted_his_data_gets_nothing(harness):
    pool, content, contents = harness.pool, harness.content, harness.contents
    await invited_pair(pool, content)
    await harness.tap(INVITER, Misc(k="del", v="yes").pack(), message_id=1)
    assert (await learner(pool, UID))["invited_by"] is None
    assert under_card(await ends(pool, contents, UID, 3)) == []
    assert ((await streak_of(pool, UID)).freezes, (await learner(pool, UID))["invite_rewarded"]) == (1, False)
    assert await rows(pool, "select id from coach.outbox") == []


async def test_a_learner_who_was_not_invited_gets_nothing(pool, content, contents):
    friend = await make_learner(pool, content, tg_user_id=INVITER, nb=notebook(content, day=5), name="Аня")
    me = await make_learner(pool, content, nb=notebook(content, day=3), name="Боб")
    await befriend(pool, friend.id, me.id)
    await completed(pool, me.id, (T0 - timedelta(days=2), 1), (T0 - timedelta(days=1), 2))
    assert under_card(await ends(pool, contents, UID, 3)) == []
    assert (await streak_of(pool, UID)).freezes == 1
    assert ((await learner(pool, UID))["invite_rewarded"], (await learner(pool, INVITER))["pending_freezes"]) == (
        False,
        0,
    )
    assert await rows(pool, "select id from coach.outbox") == []


async def test_while_the_inviter_s_own_action_runs_the_reward_waits_for_the_next_completed_day(pool, content, contents):
    inviter, _ = await invited_pair(pool, content)
    async with learner_tx(pool, contents, INVITER, T0) as busy:
        assert busy is not None  # her row is held by her own transaction: his never waits for it
        third = await asyncio.wait_for(ends(pool, contents, UID, 3), SETTLED)
    assert under_card(third) == []
    assert ((await learner(pool, UID))["invite_rewarded"], (await learner(pool, INVITER))["pending_freezes"]) == (
        False,
        0,
    )
    assert (await streak_of(pool, UID)).freezes == 1
    assert under_card(await ends(pool, contents, UID, 4)) == [texts_ru.FRIENDS_REWARD_BOTH.format(name="Аня")]
    assert (await learner(pool, INVITER))["pending_freezes"] == 1
    assert await notices(pool, inviter.id) == [texts_ru.FRIENDS_REWARD_NOTICE.format(name="Боб")]


async def test_names_in_the_reward_and_the_nudge_are_escaped(pool, content, contents):
    inviter = await make_learner(
        pool, content, tg_user_id=INVITER, nb=notebook(content, day=5), now=NOON, name="<i>Аня</i>"
    )
    invited = await make_learner(
        pool, content, nb=notebook(content, day=3), now=NOON, name="Боб & Ко", invited_by=inviter.id
    )
    await befriend(pool, inviter.id, invited.id)
    await completed(pool, invited.id, (T0 - timedelta(days=2), 1), (T0 - timedelta(days=1), 2))
    waiting = await friend_of(pool, content, invited, OTHER)
    line = texts_ru.FRIENDS_REWARD_BOTH.format(name="&lt;i&gt;Аня&lt;/i&gt;")
    assert under_card(await ends(pool, contents, UID, 3, now=NOON)) == [line]
    assert await notices(pool, inviter.id) == [
        texts_ru.FRIENDS_REWARD_NOTICE.format(name="Боб &amp; Ко"),
        texts_ru.FRIENDS_NUDGE.format(name="Боб &amp; Ко"),  # she has not finished her day either
    ]
    assert await notices(pool, waiting.id) == [texts_ru.FRIENDS_NUDGE.format(name="Боб &amp; Ко")]
    for text in (line, *await notices(pool, inviter.id)):
        assert_telegram_html(text)


# The nudge


async def test_a_finished_day_nudges_each_friend_who_has_not_finished_his(pool, content, contents):
    me = await finisher(pool, content)
    waiting = await friend_of(pool, content, me, 2001)
    done = await friend_of(pool, content, me, 2002)
    await completed(pool, done.id, (NOON - timedelta(hours=1), 7))  # his learner-day 7: finished already
    stranger = await make_learner(pool, content, tg_user_id=2003, nb=notebook(content, day=7), now=NOON)
    assert under_card(await ends(pool, contents, UID, 10, now=NOON)) == []  # nothing for him to read about it
    nudge = texts_ru.FRIENDS_NUDGE.format(name="Боб")
    assert nudge == "👋 Боб: день уже закрыт. Твои вопросы ждут."
    assert await notices(pool, waiting.id) == [nudge]
    assert await notices(pool, done.id) == await notices(pool, stranger.id) == []
    assert (await learner(pool, 2001))["friend_nudge_day"] == 7
    assert (await learner(pool, 2002))["friend_nudge_day"] == 0
    [queued] = await rows(pool, "select kind, learner_day, due_at, expires_at from coach.outbox")
    # it goes as a notice, and it is worthless once his day is over: kept until his next boundary
    assert queued == {"kind": "notice", "learner_day": 7, "due_at": NOON, "expires_at": waiting.next_boundary_at}


async def test_a_friend_is_nudged_once_a_day_however_many_friends_finish(pool, content, contents):
    names = {UID: "Боб", 2001: "Ева", 2002: "Ян"}
    made = [await finisher(pool, content, uid, name=name) for uid, name in names.items()]
    waiting = await friend_of(pool, content, made[0], 3003)
    for other in made[1:]:
        await befriend(pool, other.id, waiting.id)
    for uid in names:
        await ends(pool, contents, uid, 10, now=NOON)
    assert await notices(pool, waiting.id) == [texts_ru.FRIENDS_NUDGE.format(name="Боб")]
    async with pool.connection() as conn:  # his next learner-day: a friend's finish may nudge him again
        await conn.execute("update coach.learner set day = 8 where id = %s", (waiting.id,))
    await ends(pool, contents, 2001, 11, now=NOON + timedelta(hours=1))
    assert await notices(pool, waiting.id) == [
        texts_ru.FRIENDS_NUDGE.format(name="Боб"),
        texts_ru.FRIENDS_NUDGE.format(name="Ева"),
    ]


@pytest.mark.parametrize(
    "now, nudged",
    [
        (datetime(2026, 12, 9, 2, 0, tzinfo=UTC), False),  # 03:00 in Berlin
        (datetime(2026, 12, 9, 7, 59, tzinfo=UTC), False),  # 08:59
        (datetime(2026, 12, 9, 8, 0, tzinfo=UTC), True),  # 09:00
        (NOON, True),  # 12:00
        (datetime(2026, 12, 9, 20, 59, tzinfo=UTC), True),  # 21:59
        (datetime(2026, 12, 9, 21, 0, tzinfo=UTC), False),  # 22:00
        (datetime(2026, 12, 9, 22, 0, tzinfo=UTC), False),  # 23:00
    ],
)
async def test_a_friend_is_nudged_only_from_nine_to_ten_in_the_evening_on_his_own_clock(
    pool, content, contents, now, nudged
):
    me = await finisher(pool, content, now=now, zone="America/New_York")  # his clock does not matter
    waiting = await friend_of(pool, content, me, 2001, now=now)
    await ends(pool, contents, UID, 10, now=now)
    assert await notices(pool, waiting.id) == ([texts_ru.FRIENDS_NUDGE.format(name="Боб")] if nudged else [])
    assert (await learner(pool, 2001))["friend_nudge_day"] == (7 if nudged else 0)  # nothing is kept for later


@pytest.mark.parametrize(
    "columns",
    [
        {"blocked_at": T0},
        {"quiet": True},
        {"onboarding_step": "zone"},  # his notebook is made, his setup not finished
        {"onboarding_step": "interests", "zone": None, "local_time": None, "next_boundary_at": None},
        {"paused": True},  # in his notebook: no questions come while he is paused
        {"next_boundary_at": NOON - timedelta(minutes=1)},  # his day is over, the next not opened yet
        {"friend_nudge_day": 7},  # nudged today already
        {"friend_nudges": False},  # he turned friends' nudges off
    ],
    ids=["blocked", "quiet", "in-setup", "not-started", "paused", "day-over", "nudged-today", "nudges-off"],
)
async def test_no_nudge_to_a_friend_who_cannot_or_should_not_answer_now(pool, content, contents, columns):
    me = await finisher(pool, content)
    columns = dict(columns)
    nb = notebook(content, day=7, paused=columns.pop("paused", False))
    held = await friend_of(pool, content, me, 2001, nb=nb, **columns)
    assert under_card(await ends(pool, contents, UID, 10, now=NOON)) == []
    assert await notices(pool, held.id) == []
    assert (await learner(pool, 2001))["friend_nudge_day"] == columns.get("friend_nudge_day", 0)


async def test_one_finished_day_nudges_at_most_twenty_friends(pool, content, contents):
    me = await finisher(pool, content)
    made = [await friend_of(pool, content, me, 5001 + n) for n in range(22)]
    await ends(pool, contents, UID, 10, now=NOON)
    nudged = await rows(pool, "select learner_id from coach.outbox order by learner_id")
    assert [row["learner_id"] for row in nudged] == [friend.id for friend in made[:20]]  # the first twenty by id


def test_no_message_between_friends_reads_as_blame():
    names = [n for n in vars(texts_ru) if n.startswith("FRIENDS_")]
    assert {"FRIENDS_NUDGE", "FRIENDS_REWARD_BOTH", "FRIENDS_REWARD_NOTICE", "FRIENDS_CONNECTED"} <= set(names)
    for name in names:
        text = getattr(texts_ru, name).lower()
        assert not [word for word in BLAME if word in text], name
        assert "!" not in text and "🔥" not in text and "❄" not in text, name


FRIENDS_TEXTS = sorted(n for n in vars(texts_ru) if n.startswith(("FRIENDS_", "BUTTON_FRIENDS_", "TOAST_FRIENDS_")))
NAMED = [
    "FRIENDS_LINE",
    "FRIENDS_YOU",
    "FRIENDS_JOINED",
    "FRIENDS_ADDED",
    "FRIENDS_CONNECTED",
    "FRIENDS_REWARD_BOTH",
    "FRIENDS_REWARD_FRIEND",
    "FRIENDS_REWARD_NOTICE",
    "FRIENDS_NUDGE",
    "BUTTON_FRIENDS_REMOVE",
]
# a masculine past tense (закрыл, пришёл, закрылся) and masculine short forms (приглашён, закрыт, готов): words
# that agree with a man's name and not with a woman's
MASCULINE_ENDINGS = ("л", "лся", "ён", "ыт", "ов")
HE = {"он", "его", "него", "ему", "нему", "им", "ним", "нём"}  # "he" in any case


def test_the_texts_that_carry_a_name_are_the_ones_listed():
    assert [n for n in FRIENDS_TEXTS if "{name}" in getattr(texts_ru, n)] == sorted(NAMED)


@pytest.mark.parametrize("name", NAMED)
def test_a_text_after_a_friend_s_name_reads_the_same_for_a_man_and_a_woman(name):
    text = getattr(texts_ru, name)
    [clause] = [c for c in re.split(r"[.:;,!?\n]", text) if "{name}" in c]  # what agrees with the name
    words = re.findall(r"\w+", clause.replace("{name}", " ").lower())
    assert [w for w in words if w.endswith(MASCULINE_ENDINGS)] == [], name
    # a name is never declined: no preposition that would need it in another case comes right before it
    assert re.search(r"(?i)\b(с|со|у|к|ко|о|об|от|для|без|про|при)\s+\{name\}", text) is None, name


@pytest.mark.parametrize("name", FRIENDS_TEXTS)
def test_no_friends_text_says_he(name):
    words = set(re.findall(r"\w+", getattr(texts_ru, name).lower()))
    assert not words & HE, name


def test_the_inviter_s_notice_speaks_of_his_own_freeze_alone():
    notice = texts_ru.FRIENDS_REWARD_NOTICE.lower()
    assert "обоим" not in notice and "вам" not in notice.split() and "по заморозке" not in notice
    assert "тебе" in notice.split()


# The controls: a friend removed, friends' nudges off, a new link


@pytest.mark.parametrize("on", [True, False])
async def test_the_manage_screen_lists_his_friends_by_name_then_the_toggle_the_new_link_and_back(
    pool, content, contents, on
):
    me = await make_learner(pool, content, name="Влад", friend_nudges=on)
    eva = await make_learner(pool, content, tg_user_id=2001, name="Ева")
    bob = await make_learner(pool, content, tg_user_id=2002, name="Боб & Ко")
    nameless = await make_learner(pool, content, tg_user_id=2003)
    for friend in (eva, bob, nameless):
        await befriend(pool, me.id, friend.id)
    [screen] = await control(pool, contents, UID)
    text = (
        "👥 <b>Управление друзьями</b>\nНажми на имя, чтобы убрать из друзей. Друг об этом не узнает.\n\n"
        "<i>Сигналы — это сообщения о том, что друг уже закрыл день. Если ссылка попала к чужим, смени её: "
        "по старой больше никто не придёт, а друзья останутся.</i>"
    )
    toggle = "Сигналы от друзей: вкл" if on else "Сигналы от друзей: выкл"
    assert screen == Edit(
        5,
        Screen(
            text,
            (
                (Button("✕ Боб & Ко", removing(bob.id)),),  # a label is plain text: not escaped
                (Button("✕ Друг", removing(nameless.id)),),
                (Button("✕ Ева", removing(eva.id)),),
                (Button(toggle, nudges(not on)),),  # it shows his setting and sets the other
                (Button("Сменить ссылку", NEW_LINK),),
                (Button("‹ Назад", BACK),),
            ),
        ),
    )
    assert_telegram_html(text)


async def test_with_no_friends_the_manage_screen_says_so_and_keeps_its_controls(pool, content, contents):
    await make_learner(pool, content)
    [screen] = await control(pool, contents, UID)
    assert isinstance(screen, Edit)
    assert screen.screen.text == f"👥 <b>Управление друзьями</b>\nДрузей пока нет.\n\n{texts_ru.FRIENDS_MANAGE_NOTE}"
    assert [b.data for row in screen.screen.rows for b in row] == [nudges(False), NEW_LINK, BACK]


async def test_a_removed_friend_leaves_both_boards_at_once_and_is_told_nothing(harness):
    pool = harness.pool
    me = await make_learner(pool, harness.content, name="Влад")
    bob = await make_learner(pool, harness.content, tg_user_id=FRIEND, name="Боб")
    eva = await make_learner(pool, harness.content, tg_user_id=OTHER, name="Ева")
    await befriend(pool, me.id, bob.id)
    await befriend(pool, me.id, eva.id)
    await befriend(pool, bob.id, eva.id)
    await harness.say(UID, "/friends", first_name="Влад")
    screen = harness.last(UID)
    assert screen.buttons[1:] == [MANAGE]
    await harness.tap(UID, MANAGE, message_id=screen.message_id, first_name="Влад")
    shown = harness.last(UID)  # the same message
    assert (shown.message_id, shown.text.split("\n")[0]) == (screen.message_id, "👥 <b>Управление друзьями</b>")
    assert shown.buttons == [removing(bob.id), removing(eva.id), nudges(False), NEW_LINK, BACK]
    told = len(harness.chat(FRIEND))
    calls = await harness.tap(UID, removing(bob.id), message_id=screen.message_id, first_name="Влад")
    assert toast(calls) is None
    assert await links(pool) == {(me.id, eva.id), (eva.id, me.id), (bob.id, eva.id), (eva.id, bob.id)}
    redrawn = harness.last(UID)  # the list again, in the same message, without him
    assert (redrawn.message_id, redrawn.buttons) == (
        screen.message_id,
        [removing(eva.id), nudges(False), NEW_LINK, BACK],
    )
    assert (len(harness.chat(FRIEND)), await notices(pool, bob.id)) == (told, [])  # he is told nothing
    await harness.tap(UID, BACK, message_id=screen.message_id, first_name="Влад")
    back = harness.last(UID)  # the board again, in the same message
    assert back.message_id == screen.message_id
    assert board(back.text) == [line(1, "Влад", 0, 0, you=True), line(2, "Ева", 0, 0)]
    assert back.buttons[1:] == [MANAGE]
    assert board(await opened(harness, FRIEND, first_name="Боб")) == [
        line(1, "Боб", 0, 0, you=True),
        line(2, "Ева", 0, 0),
    ]
    assert await rows(pool, "select learner_id, removed_id from coach.friend_removed") == [
        {"learner_id": me.id, "removed_id": bob.id}  # the removal is remembered
    ]


@pytest.mark.parametrize("whom", ["his friend's friend", "nobody", "himself", "removed already"])
async def test_a_tap_to_remove_someone_who_is_not_his_friend_changes_nothing(harness, whom):
    pool = harness.pool
    me = await make_learner(pool, harness.content)
    bob = await make_learner(pool, harness.content, tg_user_id=FRIEND)
    eva = await make_learner(pool, harness.content, tg_user_id=OTHER)
    await befriend(pool, me.id, bob.id)
    await befriend(pool, bob.id, eva.id)  # Ева is his friend's friend, not his
    await harness.say(UID, "/friends")
    screen = harness.last(UID)
    await harness.tap(UID, MANAGE, message_id=screen.message_id)
    if whom == "removed already":  # a second copy of the list, or a second tap
        await harness.tap(UID, removing(bob.id), message_id=screen.message_id)
    target = {"his friend's friend": eva.id, "nobody": 999_999, "himself": me.id, "removed already": bob.id}[whom]
    before, shown = await links(pool), harness.last(UID)
    calls = await harness.tap(UID, removing(target), message_id=screen.message_id)
    assert [(type(c), toast(calls)) for c in calls] == [(AnswerCallbackQuery, texts_ru.TOAST_OLD_BUTTON)]
    assert (await links(pool), harness.last(UID)) == (before, shown)


@pytest.mark.parametrize("data", ["fr:rm:x", "fr:rm:", "fr:menu", "fr:zz:0", "fr:nudge:7", "fr:nudge:-1"])
async def test_a_malformed_friends_tap_is_an_old_button(harness, data):
    me = await make_learner(harness.pool, harness.content)
    bob = await make_learner(harness.pool, harness.content, tg_user_id=FRIEND)
    await befriend(harness.pool, me.id, bob.id)
    calls = await harness.tap(UID, data, message_id=3)
    assert [(type(c), toast(calls)) for c in calls] == [(AnswerCallbackQuery, texts_ru.TOAST_OLD_BUTTON)]
    assert len(await links(harness.pool)) == 2
    assert (await learner(harness.pool, UID))["friend_nudges"] is True


async def test_the_controls_work_at_any_step(harness):
    await harness.say(UID, "/start")  # a stranger, signed up: still in the start flow
    await harness.say(UID, "/friends")
    screen = harness.last(UID)
    calls = await harness.tap(UID, MANAGE, message_id=screen.message_id)
    assert toast(calls) is None
    assert harness.last(UID).text.startswith("👥 <b>Управление друзьями</b>\nДрузей пока нет.")


async def test_a_removed_friend_gets_no_nudge_and_gives_none(pool, content, contents):
    me = await finisher(pool, content)  # Боб, on his learner-day 10
    gone = await friend_of(pool, content, me, 2001)
    kept = await friend_of(pool, content, me, 2002)
    await control(pool, contents, UID, "rm", gone.id)  # Боб removes him
    await ends(pool, contents, UID, 10, now=NOON)
    assert await notices(pool, gone.id) == []
    assert await notices(pool, kept.id) == [texts_ru.FRIENDS_NUDGE.format(name="Боб")]
    eva = await finisher(pool, content, 3001, name="Ева")
    waiting = await friend_of(pool, content, eva, 3002)
    witness = await friend_of(pool, content, eva, 3003)
    await control(pool, contents, 3002, "rm", eva.id)  # this time the one waiting removes her
    await ends(pool, contents, 3001, 10, now=NOON)
    assert await notices(pool, waiting.id) == []
    assert await notices(pool, witness.id) == [texts_ru.FRIENDS_NUDGE.format(name="Ева")]


async def test_with_friends_nudges_off_he_gets_none_while_his_friends_still_do_and_his_own_finish_still_nudges(
    pool, content, contents
):
    me = await finisher(pool, content)  # Боб
    quiet = await friend_of(pool, content, me, 2001, name="Ян")
    loud = await friend_of(pool, content, me, 2002)
    late = await friend_of(pool, content, quiet, 2003)  # Ян's friend, not Боб's
    [screen] = await control(pool, contents, 2001, "nudge", 0)
    assert (await learner(pool, 2001))["friend_nudges"] is False
    assert isinstance(screen, Edit)  # the screen again, its toggle turned
    assert ("Сигналы от друзей: выкл", nudges(True)) in [(b.text, b.data) for row in screen.screen.rows for b in row]
    await ends(pool, contents, UID, 10, now=NOON)
    assert await notices(pool, quiet.id) == []
    assert (await learner(pool, 2001))["friend_nudge_day"] == 0
    assert await notices(pool, loud.id) == [texts_ru.FRIENDS_NUDGE.format(name="Боб")]
    await ends(pool, contents, 2001, 7, now=NOON)  # his own finished day still nudges his friends
    assert await notices(pool, late.id) == [texts_ru.FRIENDS_NUDGE.format(name="Ян")]


async def test_with_friends_nudges_off_the_connection_and_reward_notices_still_arrive(harness):
    pool, content = harness.pool, harness.content
    inviter = await make_learner(
        pool,
        content,
        tg_user_id=INVITER,
        nb=notebook(content, day=5),
        now=NOON,
        name="Аня",
        invite_code="anya0001",
        friend_nudges=False,
    )
    invited = await make_learner(
        pool, content, nb=notebook(content, day=3), now=NOON, name="Боб", invited_by=inviter.id
    )
    await befriend(pool, inviter.id, invited.id)
    await completed(pool, invited.id, (T0 - timedelta(days=2), 1), (T0 - timedelta(days=1), 2))
    await ends(pool, harness.contents, UID, 3, now=NOON)  # at noon: a nudge would follow, were hers on
    harness.clock.set(NOON)
    await make_learner(pool, content, tg_user_id=OTHER, now=NOON)
    await harness.say(OTHER, "/start ref_anya0001", first_name="Ян")
    await harness.say(FRIEND, "/start ref_anya0001", first_name="Ева")  # a stranger, invited by her
    assert await notices(pool, inviter.id) == [
        texts_ru.FRIENDS_REWARD_NOTICE.format(name="Боб"),
        texts_ru.FRIENDS_CONNECTED.format(name="Ян"),
        texts_ru.FRIENDS_JOINED.format(name="Ева"),
    ]


async def test_the_toggle_turns_his_friends_nudges_off_and_on_and_an_older_copy_changes_nothing(harness):
    await make_learner(harness.pool, harness.content)
    await harness.say(UID, "/friends")
    screen = harness.last(UID)
    await harness.tap(UID, MANAGE, message_id=screen.message_id)
    assert harness.last(UID).buttons == [nudges(False), NEW_LINK, BACK]
    assert toast(await harness.tap(UID, nudges(False), message_id=screen.message_id)) is None
    assert (await learner(harness.pool, UID))["friend_nudges"] is False
    assert harness.last(UID).buttons == [nudges(True), NEW_LINK, BACK]
    calls = await harness.tap(UID, nudges(False), message_id=screen.message_id)  # an older copy of the screen
    assert toast(calls) == texts_ru.TOAST_OLD_BUTTON
    assert (await learner(harness.pool, UID))["friend_nudges"] is False
    assert toast(await harness.tap(UID, nudges(True), message_id=screen.message_id)) is None
    assert (await learner(harness.pool, UID))["friend_nudges"] is True
    assert harness.last(UID).buttons == [nudges(False), NEW_LINK, BACK]


async def test_a_new_link_at_once_the_old_one_connects_nobody_and_his_friends_stay(harness):
    pool = harness.pool
    owner = await make_learner(pool, harness.content, name="Влад")
    old = await code_of(harness, UID)
    bob = await make_learner(pool, harness.content, tg_user_id=FRIEND, name="Боб")
    await befriend(pool, owner.id, bob.id)
    await harness.say(UID, "/friends", first_name="Влад")
    screen = harness.last(UID)
    await harness.tap(UID, MANAGE, message_id=screen.message_id, first_name="Влад")
    calls = await harness.tap(UID, NEW_LINK, message_id=screen.message_id, first_name="Влад")
    new = (await learner(pool, UID))["invite_code"]
    assert new not in (None, old) and friends_flow.code_in(f"ref_{new}") == new
    assert toast(calls) == texts_ru.TOAST_FRIENDS_NEW_LINK == "Готово, ссылка новая. Старая больше не работает."
    shown = harness.last(UID)  # the friends screen again, in the same message, with the new link
    link = f"https://t.me/{BOT_USERNAME}?start=ref_{new}"
    assert shown.message_id == screen.message_id
    assert board(shown.text) == [line(1, "Боб", 0, 0), line(2, "Влад", 0, 0, you=True)]
    assert shown.text.endswith(texts_ru.FRIENDS_LINK.format(link=link))
    share, manage = shown.buttons
    assert (parse_qs(urlsplit(share).query)["url"], manage) == ([link], MANAGE)
    assert await links(pool) == {(owner.id, bob.id), (bob.id, owner.id)}  # his friends stay
    # the old link: a stranger is signed up as usual and connected to nobody; an existing learner hears nothing
    await harness.say(OTHER, f"/start ref_{old}", first_name="Ян")
    assert harness.last(OTHER).text == texts_ru.ONB_GREETING
    assert (await learner(pool, OTHER))["invited_by"] is None
    await make_learner(pool, harness.content, tg_user_id=3004)
    await harness.say(3004, "/start")
    harness.clock.advance(MINUTE)
    said = texts(await harness.say(3004, f"/start ref_{old}"))
    assert said == await usual_start(harness, 3004)
    assert await links(pool) == {(owner.id, bob.id), (bob.id, owner.id)}
    assert await notices(pool, owner.id) == []
    # the new one connects
    await harness.say(3005, f"/start ref_{new}", first_name="Ева")
    assert (await learner(pool, 3005))["invited_by"] == owner.id
    assert len(await links(pool)) == 4
    assert await notices(pool, owner.id) == [texts_ru.FRIENDS_JOINED.format(name="Ева")]


async def test_a_new_link_is_never_the_one_he_has(pool, content, contents):
    await make_learner(pool, content, invite_code=friends_flow.invite_code(100))  # the seeds start from 100
    [screen, said] = await control(pool, contents, UID, "link")
    assert (await learner(pool, UID))["invite_code"] == friends_flow.invite_code(101)
    assert isinstance(screen, Edit) and said == Toast(texts_ru.TOAST_FRIENDS_NEW_LINK)
    events = await rows(pool, "select kind from coach.event where kind = 'invite_code_changed'")
    assert len(events) == 1


# A removal is remembered


async def test_a_removed_friend_who_opens_the_remover_s_link_again_changes_nothing_and_hears_nothing(harness):
    pool = harness.pool
    me = await make_learner(pool, harness.content, name="Влад", invite_code="vlad0001")
    bob = await make_learner(pool, harness.content, tg_user_id=FRIEND, name="Боб")
    await befriend(pool, me.id, bob.id)
    await control(pool, harness.contents, UID, "rm", bob.id, now=T0)  # Влад removes him
    removed = await rows(pool, "select * from coach.friend_removed")
    assert [(r["learner_id"], r["removed_id"], r["at"]) for r in removed] == [(me.id, bob.id, T0)]
    mine = await learner(pool, UID)
    await harness.say(FRIEND, "/start", first_name="Боб")  # his first question of the day, served
    harness.clock.advance(MINUTE)
    said = texts(await harness.say(FRIEND, "/start ref_vlad0001", first_name="Боб"))
    assert said == await usual_start(harness, FRIEND)  # his usual /start, and nothing more
    assert await links(pool) == set()
    assert await rows(pool, "select * from coach.friend_removed") == removed
    assert await rows(pool, "select id from coach.outbox") == []
    assert await rows(pool, "select id from coach.event where kind = 'friend_added'") == []
    assert await learner(pool, UID) == mine
    async with learner_tx(pool, harness.contents, FRIEND, NOON) as tx:  # a stranger to the bot no more: no line
        assert tx is not None
        assert await friends_flow.start(tx, NOON, None, "ref_vlad0001") == []


async def test_the_remover_who_opens_the_removed_friend_s_link_has_him_back(harness):
    pool = harness.pool
    me = await make_learner(pool, harness.content, name="Влад")
    bob = await make_learner(pool, harness.content, tg_user_id=FRIEND, name="Боб", invite_code="bob00001")
    await befriend(pool, me.id, bob.id)
    await control(pool, harness.contents, UID, "rm", bob.id, now=T0)
    await harness.say(UID, "/start", first_name="Влад")
    harness.clock.advance(MINUTE)
    said = texts(await harness.say(UID, "/start ref_bob00001", first_name="Влад"))
    assert said == [texts_ru.FRIENDS_ADDED.format(name="Боб"), *await usual_start(harness, UID)]
    assert await links(pool) == {(me.id, bob.id), (bob.id, me.id)}
    assert await rows(pool, "select * from coach.friend_removed") == []  # he wanted him back: the removal is gone
    assert await notices(pool, bob.id) == [texts_ru.FRIENDS_CONNECTED.format(name="Влад")]
    await control(pool, harness.contents, UID, "rm", bob.id, now=NOON)  # and he may remove him again
    assert await rows(pool, "select learner_id, removed_id, at from coach.friend_removed") == [
        {"learner_id": me.id, "removed_id": bob.id, "at": NOON}
    ]


async def test_known_a_removed_friend_who_deletes_his_data_comes_back_by_the_old_link_until_it_is_changed(harness):
    """A removal is kept by learner id, and deleting his data leaves nothing of his: signed up again, he is a new
    learner, and the old link connects him. What closes it is the link change the manage screen tells of."""
    pool = harness.pool
    me = await make_learner(pool, harness.content, name="Влад", invite_code="vlad0001")
    await harness.say(FRIEND, "/start ref_vlad0001", first_name="Боб")
    first = await learner(pool, FRIEND)
    await control(pool, harness.contents, UID, "rm", first["id"], now=T0)  # Влад removes him
    await harness.tap(FRIEND, Misc(k="del", v="yes").pack(), message_id=1)  # he deletes his data
    assert await rows(pool, "select * from coach.friend_removed") == []  # nothing of his is kept
    await harness.say(FRIEND, "/start ref_vlad0001", first_name="Боб")  # and signs up again by the old link
    again = await learner(pool, FRIEND)
    assert again["id"] != first["id"] and again["invited_by"] == me.id
    assert await links(pool) == {(me.id, again["id"]), (again["id"], me.id)}  # connected: the residual way back
    assert (await notices(pool, me.id))[-1] == texts_ru.FRIENDS_JOINED.format(name="Боб")
    assert "смени её" in texts_ru.FRIENDS_MANAGE_NOTE  # Влад is told what closes it
    await control(pool, harness.contents, UID, "rm", again["id"], now=T0)
    await control(pool, harness.contents, UID, "link", now=T0)  # Влад changes his link
    await harness.tap(FRIEND, Misc(k="del", v="yes").pack(), message_id=1)
    told = await notices(pool, me.id)
    await harness.say(FRIEND, "/start ref_vlad0001", first_name="Боб")
    assert harness.last(FRIEND).text == texts_ru.ONB_GREETING  # signed up as usual
    assert (await learner(pool, FRIEND))["invited_by"] is None
    assert await links(pool) == set()  # the old link connects nobody
    assert await notices(pool, me.id) == told


def test_no_friends_text_promises_a_removed_friend_never_comes_back():
    for name in FRIENDS_TEXTS:
        text = getattr(texts_ru, name).lower()
        assert not [word for word in ("никогда", "навсегда") if word in text], name


@pytest.mark.parametrize("remover", ["inviter", "invited"])
async def test_an_invited_learner_s_third_day_after_a_removal_gives_nothing_to_either(pool, content, contents, remover):
    inviter, invited = await invited_pair(pool, content)
    remover_uid, other = (INVITER, invited) if remover == "inviter" else (UID, inviter)
    await control(pool, contents, remover_uid, "rm", other.id, now=T0)
    assert under_card(await ends(pool, contents, UID, 3)) == []
    assert ((await streak_of(pool, UID)).freezes, (await learner(pool, UID))["invite_rewarded"]) == (1, False)
    assert (await learner(pool, INVITER))["pending_freezes"] == 0
    assert await rows(pool, "select id from coach.outbox") == []  # nothing tells the inviter about him
    assert await rows(pool, "select id from coach.event where kind = 'invite_rewarded'") == []
    # the remover opens the other's link: friends again, and the next completed day brings the reward after all
    async with pool.connection() as conn:
        await conn.execute("update coach.learner set invite_code = 'other001' where id = %s", (other.id,))
    async with learner_tx(pool, contents, remover_uid, T0) as tx:
        assert tx is not None
        await friends_flow.start(tx, T0, None, "ref_other001")
    assert len(await links(pool)) == 2
    assert under_card(await ends(pool, contents, UID, 4)) == [texts_ru.FRIENDS_REWARD_BOTH.format(name="Аня")]
    assert (await learner(pool, INVITER))["pending_freezes"] == 1


# Notices to another learner: without sound, never to one who is away, gone with the one they name


async def test_the_three_notices_go_without_sound_and_the_nudge_with_it(harness):
    pool, content = harness.pool, harness.content
    harness.clock.set(NOON)
    anya = await make_learner(
        pool, content, tg_user_id=INVITER, nb=notebook(content, day=5), now=NOON, name="Аня", invite_code="anya0001"
    )
    bob = await make_learner(pool, content, nb=notebook(content, day=3), now=NOON, name="Боб", invited_by=anya.id)
    await befriend(pool, anya.id, bob.id)
    await completed(pool, bob.id, (T0 - timedelta(days=2), 1), (T0 - timedelta(days=1), 2))
    await ends(pool, harness.contents, UID, 3, now=NOON)  # the reward's notice, then the nudge: she has not finished
    await make_learner(pool, content, tg_user_id=OTHER, now=NOON)
    await harness.say(OTHER, "/start ref_anya0001", first_name="Ян")  # a learner already: connected
    await harness.say(FRIEND, "/start ref_anya0001", first_name="Ева")  # a stranger: invited
    yan, eva = (await learner(pool, OTHER))["id"], (await learner(pool, FRIEND))["id"]
    expected = [
        (texts_ru.FRIENDS_REWARD_NOTICE.format(name="Боб"), True, bob.id),
        (texts_ru.FRIENDS_NUDGE.format(name="Боб"), False, bob.id),
        (texts_ru.FRIENDS_CONNECTED.format(name="Ян"), True, yan),
        (texts_ru.FRIENDS_JOINED.format(name="Ева"), True, eva),
    ]
    queued = await rows(
        pool, "select payload, about_learner from coach.outbox where learner_id = %s order by id", anya.id
    )
    assert [(r["payload"][0]["text"], r["payload"][0].get("silent", False), r["about_learner"]) for r in queued] == (
        expected
    )
    start = len(harness.calls)
    assert await harness.drain() == 4
    sent = [c for c in harness.calls[start:] if isinstance(c, SendMessage)]
    assert [(c.chat_id, c.text, c.disable_notification) for c in sent] == [
        (INVITER, text, True if silent else None) for text, silent, _ in expected
    ]


async def test_an_outbox_row_queued_before_sends_could_be_silent_still_loads_and_goes_with_sound(harness):
    me = await make_learner(harness.pool, harness.content)
    old = [{"text": "🤝 Ян теперь у тебя в друзьях.", "rows": [], "sent_serial": None, "marks": {}}]
    async with harness.pool.connection() as conn:  # as the code before this change wrote it: no flag, nobody named
        await conn.execute(
            "insert into coach.outbox (learner_id, kind, priority, payload, learner_day, due_at, expires_at)"
            " values (%s, 'notice', 2, %s, %s, %s, %s)",
            (me.id, Jsonb(old), me.day, T0, T0 + timedelta(hours=24)),
        )
    start = len(harness.calls)
    assert await harness.drain() == 1
    [sent] = [c for c in harness.calls[start:] if isinstance(c, SendMessage)]
    assert (sent.chat_id, sent.text, sent.disable_notification) == (UID, old[0]["text"], None)


@pytest.mark.parametrize("columns", [{"quiet": True}, {"blocked_at": T0}], ids=["quiet", "blocked"])
async def test_a_quiet_or_blocked_learner_gets_no_notice_and_finds_his_friends_on_his_board(harness, columns):
    pool, content = harness.pool, harness.content
    harness.clock.set(NOON)
    anya = await make_learner(
        pool,
        content,
        tg_user_id=INVITER,
        nb=notebook(content, day=5),
        now=NOON,
        name="Аня",
        invite_code="anya0001",
        **columns,
    )
    bob = await make_learner(pool, content, nb=notebook(content, day=3), now=NOON, name="Боб", invited_by=anya.id)
    await befriend(pool, anya.id, bob.id)
    await completed(pool, bob.id, (T0 - timedelta(days=2), 1), (T0 - timedelta(days=1), 2))
    rewarded = under_card(await ends(pool, harness.contents, UID, 3, now=NOON))
    assert rewarded == [texts_ru.FRIENDS_REWARD_BOTH.format(name="Аня")]  # the reward is his and hers all the same
    assert (await learner(pool, INVITER))["pending_freezes"] == 1
    await make_learner(pool, content, tg_user_id=OTHER, now=NOON)
    await harness.say(OTHER, "/start ref_anya0001", first_name="Ян")
    await harness.say(FRIEND, "/start ref_anya0001", first_name="Ева")
    assert await rows(pool, "select id from coach.outbox") == []  # no notice, and no nudge
    assert len(await links(pool)) == 6
    assert len(board(await opened(harness, INVITER, first_name="Аня"))) == 4  # Боб, Ян and Ева, and she


async def test_deleting_his_data_deletes_every_message_naming_him_in_others_queues_sent_or_not(harness):
    pool, content = harness.pool, harness.content
    harness.clock.set(NOON)
    anya = await make_learner(
        pool, content, tg_user_id=INVITER, nb=notebook(content, day=5), now=NOON, name="Аня", invite_code="anya0001"
    )
    bob = await make_learner(pool, content, nb=notebook(content, day=3), now=NOON, name="Боб", invited_by=anya.id)
    await befriend(pool, anya.id, bob.id)
    await completed(pool, bob.id, (T0 - timedelta(days=2), 1), (T0 - timedelta(days=1), 2))
    await ends(pool, harness.contents, UID, 3, now=NOON)  # to Аня: the reward's notice and the nudge, naming him
    assert await outbox.drain_once(pool, harness.bot, harness.deps.sender, NOON) == 1  # the notice sent, the nudge not
    await make_learner(pool, content, tg_user_id=OTHER, now=NOON)
    await harness.say(OTHER, "/start ref_anya0001", first_name="Ян")  # a notice naming Ян
    async with pool.connection() as conn:  # and one naming nobody
        own = [Send(Screen("own"))]
        await outbox.enqueue(conn, anya.id, "notice", own, learner_day=5, due_at=NOON, expires_at=NOON + MINUTE)
    yan = (await learner(pool, OTHER))["id"]
    hers = "select * from coach.outbox where learner_id = %s order by id"
    before = await rows(pool, hers, anya.id)
    assert [(r["about_learner"], r["sent_at"] is not None) for r in before] == [
        (bob.id, True),
        (bob.id, False),
        (yan, False),
        (None, False),
    ]
    her_row = await learner(pool, INVITER)
    await harness.tap(UID, Misc(k="del", v="yes").pack(), message_id=1)
    assert await rows(pool, "select id from coach.learner where id = %s", bob.id) == []
    assert await rows(pool, hers, anya.id) == before[2:]  # nothing else of hers changed
    assert await learner(pool, INVITER) == her_row
    assert not [r for r in await rows(pool, "select payload::text as p from coach.outbox") if "Боб" in r["p"]]


# Names that advertise

SOME_ADVERTISING = ["Bob http", "WWW.bob", "t.me/bob", "@Bob", "Bob.Shop", "Bob\x07"]


@pytest.mark.parametrize("name", SOME_ADVERTISING)
async def test_a_name_that_advertises_is_a_friend_on_his_friends_boards_and_lists_and_his_own_on_his(
    pool, content, contents, name
):
    me = await make_learner(pool, content, name="Влад")
    ad = await make_learner(pool, content, tg_user_id=FRIEND, name=name)
    await befriend(pool, me.id, ad.id)
    async with learner_tx(pool, contents, UID, T0) as tx:
        assert tx is not None
        [mine] = await friends_flow.show(tx, T0, None, bot_username=BOT_USERNAME, seeds=lambda: 1)
    assert isinstance(mine, Send)
    assert board(mine.screen.text) == [line(1, "Влад", 0, 0, you=True), line(2, HIDDEN, 0, 0)]
    [listed] = await control(pool, contents, UID)
    assert isinstance(listed, Edit)
    assert listed.screen.rows[0] == (Button("✕ Друг", removing(ad.id)),)
    async with learner_tx(pool, contents, FRIEND, T0) as tx:
        assert tx is not None
        [his] = await friends_flow.show(tx, T0, None, bot_username=BOT_USERNAME, seeds=lambda: 2)
    assert isinstance(his, Send)
    assert board(his.screen.text) == [line(1, html.escape(name), 0, 0, you=True), line(2, "Влад", 0, 0)]


@pytest.mark.parametrize("name", SOME_ADVERTISING)
async def test_a_name_that_advertises_is_in_no_message_to_another_learner(pool, content, contents, name):
    anya = await make_learner(
        pool, content, tg_user_id=INVITER, nb=notebook(content, day=5), now=NOON, name="Аня", invite_code="anya0001"
    )
    ad = await make_learner(
        pool, content, nb=notebook(content, day=3), now=NOON, name=name, invite_code="adcode01", invited_by=anya.id
    )
    await befriend(pool, anya.id, ad.id)
    await completed(pool, ad.id, (T0 - timedelta(days=2), 1), (T0 - timedelta(days=1), 2))
    await ends(pool, contents, UID, 3, now=NOON)  # his third day: the reward's notice, and the nudge, to Аня
    assert await notices(pool, anya.id) == [
        texts_ru.FRIENDS_REWARD_NOTICE.format(name=HIDDEN),
        texts_ru.FRIENDS_NUDGE.format(name=HIDDEN),
    ]
    bob = await make_learner(pool, content, tg_user_id=2001, now=NOON, name="Боб", invite_code="bob00001")
    async with learner_tx(pool, contents, UID, NOON) as tx:  # he opens Боб's link
        assert tx is not None
        await friends_flow.start(tx, NOON, None, "ref_bob00001")
    assert await notices(pool, bob.id) == [texts_ru.FRIENDS_CONNECTED.format(name=HIDDEN)]
    await make_learner(pool, content, tg_user_id=2002, now=NOON, name="Карл")
    async with learner_tx(pool, contents, 2002, NOON) as tx:  # Карл opens his
        assert tx is not None
        added = await friends_flow.start(tx, NOON, None, "ref_adcode01")
    assert added == [Send(Screen(texts_ru.FRIENDS_ADDED.format(name=HIDDEN)))]
    await make_learner(pool, content, tg_user_id=2003, now=NOON, name=name)
    async with learner_tx(pool, contents, 2003, NOON) as tx:  # a stranger of that name, signed up by Аня's link
        assert tx is not None
        assert await friends_flow.signed_up(tx, NOON, None, "ref_anya0001") == []
    assert (await notices(pool, anya.id))[-1] == texts_ru.FRIENDS_JOINED.format(name=HIDDEN)
    eve = await make_learner(
        pool, content, tg_user_id=2004, nb=notebook(content, day=3), now=NOON, name="Ева", invited_by=ad.id
    )
    await befriend(pool, ad.id, eve.id)
    await completed(pool, eve.id, (T0 - timedelta(days=2), 1), (T0 - timedelta(days=1), 2))
    rewarded = under_card(await ends(pool, contents, 2004, 3, now=NOON))  # Ева, whom he invited, closes her third
    assert rewarded == [texts_ru.FRIENDS_REWARD_BOTH.format(name=HIDDEN)]
    sent = [send["text"] for row in await rows(pool, "select payload from coach.outbox") for send in row["payload"]]
    assert len(sent) == 6  # Аня's three, Боб's, and his own two
    assert not [text for text in [*sent, *rewarded] if name in text or html.escape(name) in text]


@pytest.mark.parametrize("name", ["Анна.", "O'Brien"])
async def test_an_ordinary_name_with_a_dot_at_its_end_or_an_apostrophe_reaches_his_friends_as_it_is(
    pool, content, contents, name
):
    me = await finisher(pool, content, name=name)
    waiting = await friend_of(pool, content, me, 2001, name="Аня")
    await ends(pool, contents, UID, 10, now=NOON)
    assert await notices(pool, waiting.id) == [texts_ru.FRIENDS_NUDGE.format(name=html.escape(name))]
    async with learner_tx(pool, contents, 2001, NOON) as tx:
        assert tx is not None
        [shown] = await friends_flow.show(tx, NOON, None, bot_username=BOT_USERNAME, seeds=lambda: 1)
    assert isinstance(shown, Send)
    assert board(shown.screen.text)[0].startswith(f"1. {html.escape(name)}: ")


# The limit on friends


async def test_at_fifty_friends_his_link_connects_nobody_more_and_the_opener_is_told_in_one_line(harness):
    pool = harness.pool
    owner = await make_learner(pool, harness.content)
    code = await code_of(harness, UID)
    await crowd(pool, owner.id, MOST - 1, 60001)
    await make_learner(pool, harness.content, tg_user_id=FRIEND)
    said = texts(await harness.say(FRIEND, f"/start ref_{code}"))
    assert said[0] == texts_ru.FRIENDS_ADDED.format(name="Learner")  # the fiftieth
    assert len(await links(pool)) == 2 * MOST
    harness.clock.advance(MINUTE)
    said = texts(await harness.say(FRIEND, f"/start ref_{code}"))  # a friend already: nothing said
    assert said == await usual_start(harness, FRIEND)
    await make_learner(pool, harness.content, tg_user_id=OTHER)
    await harness.say(OTHER, "/start")
    harness.clock.advance(MINUTE)
    said = texts(await harness.say(OTHER, f"/start ref_{code}"))
    assert texts_ru.FRIENDS_FULL_THEIRS == "В этом списке друзей уже нет места"
    assert said == [texts_ru.FRIENDS_FULL_THEIRS, *await usual_start(harness, OTHER)]
    # a stranger is signed up as usual, told the same line, and connected to nobody
    said = texts(await harness.say(3004, f"/start ref_{code}", first_name="Ян"))
    assert said == [texts_ru.FRIENDS_FULL_THEIRS, texts_ru.ONB_GREETING]
    newcomer = await learner(pool, 3004)
    assert (newcomer["invited_by"], newcomer["name"], newcomer["onboarding_step"]) == (None, "Ян", "greeting")
    assert len(await links(pool)) == 2 * MOST
    assert await notices(pool, owner.id) == [texts_ru.FRIENDS_CONNECTED.format(name="Learner")]  # the fiftieth's


@pytest.mark.parametrize("owner_full", [False, True])
async def test_an_opener_with_fifty_friends_connects_to_nobody_and_is_told_to_make_room(harness, owner_full):
    pool = harness.pool
    owner = await make_learner(pool, harness.content)
    code = await code_of(harness, UID)
    opener = await make_learner(pool, harness.content, tg_user_id=FRIEND)
    await crowd(pool, opener.id, MOST, 60001)
    if owner_full:
        await crowd(pool, owner.id, MOST, 61001)
    await harness.say(FRIEND, "/start")
    harness.clock.advance(MINUTE)
    said = texts(await harness.say(FRIEND, f"/start ref_{code}"))
    assert texts_ru.FRIENDS_FULL_MINE == "У тебя уже слишком много друзей: убери кого-нибудь в «Друзьях»"
    told = texts_ru.FRIENDS_FULL_THEIRS if owner_full else texts_ru.FRIENDS_FULL_MINE  # the one no removal of his fixes
    assert said == [told, *await usual_start(harness, FRIEND)]
    assert len(await links(pool)) == 2 * MOST * (2 if owner_full else 1)
    assert await notices(pool, owner.id) == []


# Nobody waits for another learner's transaction


async def test_a_friend_whose_own_action_is_running_is_not_nudged_and_not_waited_for(pool, content, contents):
    me = await finisher(pool, content)
    busy = await friend_of(pool, content, me, 2001)
    free = await friend_of(pool, content, me, 2002)
    async with learner_tx(pool, contents, 2001, NOON) as tx:
        assert tx is not None  # he is answering this very moment
        await asyncio.wait_for(ends(pool, contents, UID, 10, now=NOON), SETTLED)
    assert await notices(pool, busy.id) == []
    assert await notices(pool, free.id) == [texts_ru.FRIENDS_NUDGE.format(name="Боб")]


async def test_two_friends_finishing_their_days_at_the_same_instant_do_not_deadlock(pool, content, contents):
    one = await finisher(pool, content, UID)
    two = await finisher(pool, content, 2001, name="Ева")
    await befriend(pool, one.id, two.id)
    inside = {UID: asyncio.Event(), 2001: asyncio.Event()}

    async def finish(uid: int, other: int) -> list[Out]:
        async with learner_tx(pool, contents, uid, NOON) as tx:
            assert tx is not None and tx.nb is not None
            inside[uid].set()
            await inside[other].wait()  # each holds his own row before either ends his day
            tx.nb = replace(tx.nb, today=replace(tx.nb.today, served_main=3, answered=3))
            return await daily.day_end(tx)

    ended = await asyncio.wait_for(asyncio.gather(finish(UID, 2001), finish(2001, UID)), SETTLED)
    assert [under_card(outs) for outs in ended] == [[], []]
    assert await rows(pool, "select id from coach.outbox") == []  # each was busy finishing: neither is nudged


async def test_two_learners_opening_each_other_s_links_at_the_same_instant_become_friends_once(harness):
    a = await make_learner(harness.pool, harness.content)
    code_a = await code_of(harness, UID)
    b = await make_learner(harness.pool, harness.content, tg_user_id=FRIEND)
    code_b = await code_of(harness, FRIEND)
    inside = {UID: asyncio.Event(), FRIEND: asyncio.Event()}

    async def open_link(uid: int, other: int, code: str) -> list[Out]:
        async with learner_tx(harness.pool, harness.contents, uid, T0) as tx:
            assert tx is not None
            inside[uid].set()
            await inside[other].wait()  # each holds his own row before either opens the other's link
            return await friends_flow.start(tx, T0, "Learner", f"ref_{code}")

    said = await asyncio.wait_for(
        asyncio.gather(open_link(UID, FRIEND, code_b), open_link(FRIEND, UID, code_a)), SETTLED
    )
    assert await links(harness.pool) == {(a.id, b.id), (b.id, a.id)}
    assert sorted(len(outs) for outs in said) == [0, 1]  # the first made the friendship; the second found it made
    told = [*await notices(harness.pool, a.id), *await notices(harness.pool, b.id)]
    assert told == [texts_ru.FRIENDS_CONNECTED.format(name="Learner")]


async def test_befriend_writes_the_lower_id_s_row_first_so_two_makers_of_one_friendship_wait_and_never_deadlock(
    pool, content
):
    low = await make_learner(pool, content)
    high = await make_learner(pool, content, tg_user_id=FRIEND)
    assert low.id < high.id

    async def make() -> bool:
        async with pool.connection() as conn, conn.transaction():
            return await friends.befriend(conn, high.id, low.id, T0)

    async with pool.connection() as other, other.transaction():
        # another maker of the same friendship has written his first row, the lower id's, and not committed
        await other.execute(
            "insert into coach.friend (learner_id, friend_id, since) values (%s, %s, %s)", (low.id, high.id, T0)
        )
        making = asyncio.create_task(make())
        for _ in range(1000):  # each poll is a database round trip; no sleeping
            if (await rows(pool, "select count(*) as n from pg_locks where not granted"))[0]["n"]:
                break
        else:
            raise AssertionError("befriend never waited for the other maker's first row")
        # his second row is free: the waiting maker holds no row of this friendship, so nothing can close a cycle
        await other.execute(
            "insert into coach.friend (learner_id, friend_id, since) values (%s, %s, %s)", (high.id, low.id, T0)
        )
    assert await asyncio.wait_for(making, SETTLED) is False  # made already by the other
    assert await links(pool) == {(low.id, high.id), (high.id, low.id)}


async def test_removing_a_friend_never_waits_for_his_own_transaction(pool, content, contents):
    me = await make_learner(pool, content)
    bob = await make_learner(pool, content, tg_user_id=FRIEND)
    await befriend(pool, me.id, bob.id)
    async with learner_tx(pool, contents, FRIEND, T0) as busy:
        assert busy is not None  # he is answering this very moment
        [redrawn] = await asyncio.wait_for(control(pool, contents, UID, "rm", bob.id), SETTLED)
    assert isinstance(redrawn, Edit)
    assert await links(pool) == set()


async def test_a_friend_whose_row_is_held_for_his_deletion_is_not_waited_for_and_stays(pool, content, contents):
    me = await make_learner(pool, content)
    bob = await make_learner(pool, content, tg_user_id=FRIEND)
    await befriend(pool, me.id, bob.id)
    async with pool.connection() as other, other.transaction():
        # the lock his deletion takes before it deletes his friendships, his own row first
        await other.execute("select id from coach.learner where id = %s for update", (bob.id,))
        outs = await asyncio.wait_for(control(pool, contents, UID, "rm", bob.id), SETTLED)
    assert outs == [Toast(texts_ru.TOAST_FRIENDS_BUSY)]
    assert texts_ru.TOAST_FRIENDS_BUSY == "Не получилось, нажми ещё раз через секунду."
    assert len(await links(pool)) == 2


async def test_unfriend_deletes_the_lower_id_s_row_first_so_two_removers_wait_and_never_deadlock(pool, content):
    low = await make_learner(pool, content)
    high = await make_learner(pool, content, tg_user_id=FRIEND)
    assert low.id < high.id
    await befriend(pool, low.id, high.id)

    async def remove() -> bool:
        async with pool.connection() as conn, conn.transaction():
            return await friends.unfriend(conn, high.id, low.id)

    delete = "delete from coach.friend where learner_id = %s and friend_id = %s"
    async with pool.connection() as other, other.transaction():
        await other.execute(delete, (low.id, high.id))  # another remover has deleted the lower id's row, not committed
        removing_task = asyncio.create_task(remove())
        for _ in range(1000):  # each poll is a database round trip; no sleeping
            if (await rows(pool, "select count(*) as n from pg_locks where not granted"))[0]["n"]:
                break
        else:
            raise AssertionError("unfriend never waited for the other remover's first row")
        # his second row is free: the waiting remover holds no row of this friendship
        await asyncio.wait_for(other.execute(delete, (high.id, low.id)), SETTLED)
    assert await asyncio.wait_for(removing_task, SETTLED) is False  # removed already by the other
    assert await links(pool) == set()
    await befriend(pool, low.id, high.id)
    async with pool.connection() as conn:
        assert await friends.unfriend(conn, low.id, high.id) is True
    assert await links(pool) == set()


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


def test_the_migration_keeps_every_learner_and_every_queued_message_as_they_were_and_rewrites_no_row(
    before_friends, tmp_path
):
    files = "select pg_relation_filenode('coach.learner') as learner, pg_relation_filenode('coach.outbox') as outbox"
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
        payload = Jsonb([{"text": "q", "rows": [[{"text": "A", "data": "a:7:0"}]], "sent_serial": 7, "marks": {}}])
        conn.execute(
            "insert into coach.outbox (learner_id, kind, priority, payload, learner_day, serial, due_at, expires_at,"
            " sent_at) select id, 'question', 1, %s, 4, 7, %s, %s, s from coach.learner, unnest(array[null, %s::timestamptz]) s"
            " where tg_user_id = 11",
            (payload, T0, T0 + timedelta(hours=1), T0),
        )
        before = conn.execute("select * from coach.learner order by id").fetchall()
        queued_before = conn.execute("select * from coach.outbox order by id").fetchall()
        files_before = conn.execute(files).fetchone()
    later = sorted(path.name for path in MIGRATIONS.glob("*.sql") if path.name > FRIENDS_MIGRATION)
    others = tmp_path / "others"
    others.mkdir()
    for path in MIGRATIONS.glob("*.sql"):
        if path.name < POSTHOG_MIGRATION:  # those after it build on its column
            (others / path.name).write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    applied = devdb.apply_migrations(before_friends, others)
    with psycopg.connect(before_friends, row_factory=dict_row) as conn:
        files_after = conn.execute(files).fetchone()
    applied += devdb.apply_migrations(before_friends, MIGRATIONS)
    assert sorted(applied) == [FRIENDS_MIGRATION, *later]
    with psycopg.connect(before_friends, row_factory=dict_row) as conn:
        after = conn.execute("select * from coach.learner order by id").fetchall()
        queued_after = conn.execute("select * from coach.outbox order by id").fetchall()
        friend_rows = conn.execute("select count(*) as n from coach.friend").fetchone()
        removed_rows = conn.execute("select count(*) as n from coach.friend_removed").fetchone()
        events = conn.execute("select count(*) as n from coach.event").fetchone()
    assert files_after == files_before  # neither table was rewritten
    ids = [row.pop("analytics_id") for row in after]
    assert len(set(ids)) == 2 and None not in ids  # each learner his own
    assert after == [{**row, **NEW_COLUMNS} for row in before]
    assert [row["friend_nudges"] for row in after] == [True, True]  # every learner there already gets friends' nudges
    assert len(queued_after) == 2 and queued_after == [{**row, "about_learner": None} for row in queued_before]
    assert (friend_rows, removed_rows, events) == ({"n": 0}, {"n": 0}, {"n": 1})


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
