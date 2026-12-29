"""The founder's report: its numbers from seeded rows, its message, the hidden command and the weekly sending."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from aiogram.methods import SendMessage
from psycopg.types.json import Jsonb

import coach.worker.numbers as worker
from coach.bot.app import build_dispatcher
from coach.bot.taps import LABELS
from coach.engine.levels import Level
from coach.engine.session import new_notebook, set_paused
from coach.render import numbers as render
from coach.render import texts_en, texts_ru
from coach.settings import Settings
from coach.store.forward import Forwarded
from coach.store.numbers import (
    Came,
    Errors,
    ExerciseLine,
    Numbers,
    Pair,
    ReportedLine,
    Share,
    Spend,
    Tapped,
    Wanted,
    claim_week,
    read,
)
from coach.worker.main import run
from tests.shell.conftest import TOKEN, RecordingSession, make_learner
from tests.shell.telegram_html import assert_telegram_html

SEC, HOUR, DAY = timedelta(seconds=1), timedelta(hours=1), timedelta(days=1)
NOW = datetime(2026, 12, 21, 7, 0, tzinfo=UTC)  # a Monday, ISO week 52
ADMIN = 777


async def execute(pool, query, params=()):
    async with pool.connection() as conn:
        await conn.execute(query, params)


async def event(pool, learner_id, at, kind, **data):
    await execute(
        pool,
        "insert into coach.event (learner_id, at, kind, data) values (%s, %s, %s, %s)",
        (learner_id, at, kind, Jsonb(data)),
    )


async def steps(pool, learner_id, at, *names):
    for name in names:
        await event(pool, learner_id, at, "onboarding_step", step=name)


async def exercise_ids(pool, count):
    async with pool.connection() as conn:
        rows = await (await conn.execute("select id from coach.exercise order by id limit %s", (count,))).fetchall()
    return [row["id"] for row in rows]


async def sent(pool, learner_id, serial, exercise_id, at, day, outcome="right", *, option=0, late=False):
    """An answered question of learner-day ``day``; ``at`` None leaves it unanswered."""
    answered = at is not None
    option_index = option if answered and outcome != "dont_know" else None
    await execute(
        pool,
        "insert into coach.sent (learner_id, serial, exercise_id, learner_day, purpose, request, sent_at, answered_at,"
        " option_index, outcome, late) values (%s, %s, %s, %s, 'main', '{}', %s, %s, %s, %s, %s)",
        (
            learner_id,
            serial,
            exercise_id,
            day,
            at or NOW,
            at,
            option_index,
            outcome if answered else None,
            late if answered else None,
        ),
    )


async def markers(pool):
    async with pool.connection() as conn:
        rows = await (
            await conn.execute("select learner_id, data from coach.event where kind = 'founder_report' order by id")
        ).fetchall()
    return [(row["learner_id"], row["data"]) for row in rows]


async def test_an_empty_database_gives_zeros_and_a_message(pool):
    numbers = await read(pool, NOW)
    assert numbers == Numbers(now=NOW)
    text = render.report(numbers)
    assert_telegram_html(text)
    assert "Next day: nobody to judge yet (nobody to judge yet)" in text
    assert "Median answers on such a day: - (-)" in text
    assert "Right: - (-)" in text


async def test_the_people_and_their_onboarding(pool, content):
    paused_nb = set_paused(new_notebook(Level.B1, content.tmap), True)
    old = NOW - 30 * DAY
    done = await make_learner(pool, content, tg_user_id=1, now=NOW - 2 * DAY, language_code="EN-gb")
    stuck = await make_learner(pool, content, tg_user_id=2, now=NOW - 7 * DAY, onboarding_step="level")  # on the edge
    before = await make_learner(pool, content, tg_user_id=3, now=NOW - 7 * DAY - SEC, language_code="ru")
    await make_learner(pool, content, tg_user_id=4, now=old, nb=paused_nb, interests=["custom"], custom_interest="чай")
    await make_learner(pool, content, tg_user_id=5, now=old, blocked_at=old, custom_interest="не выбрана")
    back = await make_learner(pool, content, tg_user_id=6, now=old, blocked_at=old)
    await event(pool, back.id, old + DAY, "unblocked")  # his row is cleared only at his next action
    await steps(pool, done.id, NOW - DAY, "language", "interests", "level", "declared", "level", "done")
    await steps(pool, stuck.id, NOW - DAY, "language", "interests", "level")
    await steps(pool, before.id, NOW - 7 * DAY - SEC, "language")
    await steps(pool, before.id, NOW - 6 * DAY, "interests", "done")  # after his own week ended
    n = await read(pool, NOW)
    assert (n.learners, n.finished, n.paused, n.blocked, n.english, n.own_topic) == (6, 5, 1, 1, 1, 1)
    assert n.signed_up == Pair(2, 1)
    assert n.steps == {
        "language": Pair(2, 1),
        "interests": Pair(2, 0),
        "level": Pair(2, 0),
        "declared": Pair(1, 0),
        "done": Pair(1, 0),
    }


async def test_where_the_people_of_the_two_weeks_came_from(pool, content):
    came = [("invite", None, 1), ("link", "tiktok", 1), ("link", "tiktok", 2), ("link", "tiktok", 8), ("link", None, 9)]
    for uid, (via, source, days) in enumerate(came, start=1):
        learner = await make_learner(pool, content, tg_user_id=uid)
        await event(pool, learner.id, NOW - days * DAY, "signup", language_code="ru", via=via, source=source)
    old = await make_learner(pool, content, tg_user_id=9)  # from before the bot kept how one came
    await event(pool, old.id, NOW - DAY, "signup", language_code="ru")
    n = await read(pool, NOW)
    assert n.came == (Came("tiktok", Pair(2, 1)), Came("invite", Pair(1, 0)), Came("link", Pair(0, 1)))


async def test_the_activity_on_both_sides_of_the_weeks_edge(pool, content):
    a = await make_learner(pool, content, tg_user_id=1)
    b = await make_learner(pool, content, tg_user_id=2)
    ids = await exercise_ids(pool, 9)
    edge = NOW - 7 * DAY
    await sent(pool, a.id, 1, ids[0], edge - 7 * DAY - SEC, 1)  # before both weeks
    await sent(pool, a.id, 2, ids[1], edge - SEC, 8, "wrong")
    await sent(pool, a.id, 3, ids[2], edge, 9)
    await sent(pool, a.id, 4, ids[3], NOW - DAY, 12)
    await sent(pool, a.id, 5, ids[4], NOW - DAY, 11, "wrong", late=True)  # yesterday's question: day 12 too
    await sent(pool, a.id, 6, ids[5], NOW - DAY, 12, "dont_know")
    await sent(pool, a.id, 7, ids[6], NOW, 13)  # not before now
    await sent(pool, a.id, 8, ids[7], None, 13)
    await sent(pool, b.id, 1, ids[0], NOW - DAY, 1)
    n = await read(pool, NOW)
    assert (n.answers, n.right, n.wrong, n.dont_know) == (Pair(5, 1), Pair(3, 0), Pair(1, 1), Pair(1, 0))
    assert (n.active, n.learner_days) == (Pair(2, 1), Pair(3, 1))
    assert (n.median, n.median_before) == (1, 1)  # 1, 3 and 1 answers on the three days


async def test_the_two_shares_of_coming_back(pool, content):
    ids = await exercise_ids(pool, 4)
    t = NOW - 15 * DAY  # just old enough for both shares

    async def learner(n, first_at, *answers, **columns):
        """Answers as (days after the first, learner-day, late)."""
        lr = await make_learner(pool, content, tg_user_id=n, **columns)
        for serial, (after, day, late) in enumerate(answers, start=1):
            await sent(pool, lr.id, serial, ids[serial - 1], first_at + after * DAY, day, late=late)

    await learner(1, t, (0, 1, False), (1, 2, False), (7, 8, False))  # both
    await learner(2, t, (0, 3, False), (1, 3, True))  # the next day only, by a late answer to the first day's question
    await learner(3, t, (0, 1, False), (0.1, 1, False), (6, 7, False), (14, 15, False))  # neither: days 6 and 14 after
    await learner(4, t, (0, 1, False), (13, 14, False), blocked_at=NOW)  # the last day of the second week; blocked
    await learner(5, t + SEC, (0, 1, False), (1, 2, False))  # too young for the second share
    await learner(6, NOW - 3 * DAY, (0, 1, False))  # just old enough for the first
    await learner(7, NOW - 3 * DAY + SEC, (0, 1, False), (1, 2, False))  # too young for either
    n = await read(pool, NOW)
    assert (n.next_day, n.week_later) == (Share(3, 6), Share(2, 4))
    assert (n.next_day_before, n.week_later_before) == (Share(3, 5), Share(0, 0))  # 7 days ago


async def test_the_exercises_to_look_at(pool, content):
    learners = [await make_learner(pool, content, tg_user_id=n) for n in range(1, 11)]
    low, forty, few, misleading, own, tie, gone = await exercise_ids(pool, 7)
    answers = {  # the options chosen: 0 is right, 9 is "I don't know"
        low: [0, 1, 2, 3, 9, 9],  # 1 of 6, and no wrong option above the right one
        forty: [0, 0, 1, 2, 3],  # exactly 40%
        few: [1, 1, 1, 1],  # four answers judge nothing
        misleading: [0, 0, 0, 0, 1, 1, 1, 1, 1],  # 44% right, but option 1 leads
        own: [1, 1, 1, 1, 1],
        tie: [0, 0, 1, 1, 2],
        gone: [1, 1, 1, 1, 1],  # the worst of all, but hidden: nobody is served it any more
    }
    for serial, (exercise_id, options) in enumerate(answers.items(), start=1):
        for learner, option in zip(learners, options):
            outcome = {0: "right", 9: "dont_know"}.get(option, "wrong")
            await sent(pool, learner.id, serial, exercise_id, NOW - 40 * DAY, 1, outcome, option=option)
    await sent(pool, learners[9].id, 9, low, None, 1)  # an open question is no answer
    await execute(pool, "update coach.exercise set interest = 'own-0123456789abcdef' where id = %s", (own,))
    await execute(pool, "update coach.exercise set status = 'hidden' where id = %s", (gone,))
    n = await read(pool, NOW)
    assert [(e.id, e.right, e.answers, e.hidden) for e in n.low] == [(own, 0, 5, False), (low, 1, 6, False)]
    assert [(e.id, e.wrong_option, e.right) for e in n.misleading] == [(own, 5, 0), (misleading, 5, 4)]
    assert n.low[0].sentence is None  # it could tell what the learner typed
    assert n.low[1].sentence and n.low[1].theme_id in content.themes


async def test_one_learner_who_keeps_missing_an_exercise_counts_once(pool, content):
    """An exercise he missed comes back: its later answers tell of him, not of the exercise."""
    learners = [await make_learner(pool, content, tg_user_id=n) for n in range(1, 6)]
    (one,) = await exercise_ids(pool, 1)
    for serial in range(1, 7):
        await sent(pool, learners[0].id, serial, one, NOW - (40 - serial) * DAY, serial, "wrong", option=1)
    n = await read(pool, NOW)
    assert (n.low, n.misleading) == ((), ())
    for learner in learners[1:]:
        await sent(pool, learner.id, 1, one, NOW - 9 * DAY, 1, "wrong", option=2)
        await sent(pool, learner.id, 2, one, NOW - 5 * DAY, 4, "right")
    n = await read(pool, NOW)
    assert [(e.id, e.right, e.answers) for e in n.low] == [(one, 0, 5)]
    assert [(e.id, e.wrong_option) for e in n.misleading] == [(one, 4)]


async def test_at_most_five_exercises_are_listed(pool, content):
    learners = [await make_learner(pool, content, tg_user_id=n) for n in range(1, 6)]
    for serial, exercise_id in enumerate(await exercise_ids(pool, 7), start=1):
        for learner in learners:
            await sent(pool, learner.id, serial, exercise_id, NOW - DAY, 1, "wrong", option=1)
            await execute(
                pool,
                "insert into coach.report (learner_id, exercise_id, at) values (%s, %s, %s)",
                (learner.id, exercise_id, NOW - DAY),
            )
    n = await read(pool, NOW)
    assert (len(n.low), len(n.misleading), len(n.reported), n.reports) == (5, 5, 5, Pair(35, 0))


async def test_the_reports_and_the_other_signals(pool, content):
    a, b, c = [await make_learner(pool, content, tg_user_id=n) for n in (1, 2, 3)]
    x, y, z = await exercise_ids(pool, 3)
    last, this = NOW - 8 * DAY, NOW - DAY
    for learner, exercise_id, at in ((a, x, this), (b, y, this), (c, y, this), (c, x, last), (a, z, last)):
        await execute(
            pool,
            "insert into coach.report (learner_id, exercise_id, at) values (%s, %s, %s)",
            (learner.id, exercise_id, at),
        )
    for lang, at in (("de", this), ("de", last), ("de", NOW - 40 * DAY), ("es", this), ("es", this)):
        await event(pool, a.id, at, "language_wanted", lang=lang)
    for kind, at in (("friend_added", this), ("ask", this), ("ask", this), ("ask", last), ("weekly_note", last)):
        await event(pool, b.id, at, kind)
    for spent_on, cost, at in (("night-20261220", "0.25", this), ("night-20261213", "1", last), ("ask", "0.004", this)):
        await execute(
            pool,
            "insert into coach.ai_spend (run, step, model, input_tokens, cached_tokens, output_tokens, cost_usd, at)"
            " values (%s, 's', 'm', 1, 0, 1, %s, %s)",
            (spent_on, Decimal(cost), at),
        )
    n = await read(pool, NOW)
    assert n.reports == Pair(3, 2)
    assert [(r.id, r.reports) for r in n.reported] == [(y, Pair(2, 0)), (x, Pair(1, 1))]
    assert n.wanted == (Wanted("de", Pair(1, 1), 3), Wanted("es", Pair(2, 0), 2))
    assert n.events == {"friend_added": Pair(1, 0), "ask": Pair(2, 1), "weekly_note": Pair(0, 1)}
    assert n.spend == (Spend("night", Decimal("0.25"), Decimal(1)), Spend("ask", Decimal("0.004"), Decimal(0)))
    text = render.report(n)
    assert "Word reviews: 0 (0)" in text and "AI cost: $0.25 ($1.00)" in text and "• ask: under $0.01 ($0.00)" in text


async def test_the_buttons_of_the_two_weeks_and_no_tap_among_the_other_events(pool, content):
    a, b = [await make_learner(pool, content, tg_user_id=n) for n in (1, 2)]
    edge = NOW - 7 * DAY
    for learner, at, label in (
        (a, NOW - DAY, "next"),
        (b, edge, "next"),  # the week's first instant
        (a, edge - SEC, "next"),
        (a, NOW - DAY, "menu.plan"),
        (a, edge - DAY, "rule"),  # only in the week before
        (a, edge - 7 * DAY - SEC, "next"),  # before both weeks
        (a, NOW, "next"),  # not before now
    ):
        await event(pool, learner.id, at, "tap", b=label)
    await event(pool, a.id, NOW - DAY, "ask")
    n = await read(pool, NOW)
    assert n.tapped == (Tapped("next", Pair(2, 1)), Tapped("menu.plan", Pair(1, 0)), Tapped("rule", Pair(0, 1)))
    assert n.events == {"ask": Pair(1, 0)} and n.wanted == () and n.steps == {}


async def test_reading_waits_for_no_learners_transaction(pool, content):
    learner = await make_learner(pool, content)
    async with pool.connection() as conn, conn.transaction():
        await conn.execute("select id from coach.learner where id = %s for update", (learner.id,))
        assert (await read(pool, NOW)).learners == 1


async def test_posthogs_numbers_are_read_only_when_it_is_on(pool, content):
    learner = await make_learner(pool, content)
    for forwarded in (NOW - SEC, NOW - 7 * DAY, NOW - 7 * DAY - SEC, NOW - 15 * DAY, None):
        await event(pool, learner.id, NOW - 20 * DAY, "answer", outcome="right")
        await execute(
            pool,
            "update coach.event set forwarded_at = %s where id = (select max(id) from coach.event)",
            (forwarded,),
        )
    await event(pool, None, NOW - DAY, "founder_report", week="2026-W51")  # never sent, so it does not wait
    off, on = await read(pool, NOW), await read(pool, NOW, posthog=True)
    assert off.forwarded is None and "Events handed to PostHog: off" in render.report(off)
    assert on.forwarded == Forwarded(2, 1, 1)
    assert "Events handed to PostHog: 2 (1), waiting now: 1" in render.report(on)
    assert on.events == {} and on.answers == Pair() and on.tapped == ()  # the answers' events count for nothing


async def test_the_errors_of_the_week(pool, content):
    learner = await make_learner(pool, content)
    for logger, at, more in (
        *[("aiogram.dispatcher", NOW - DAY, {})] * 3,
        ("aiogram.dispatcher", NOW - DAY, {"skipped": 40}),
        *[("b", NOW - 7 * DAY, {})] * 2,
        *[("a", NOW - SEC, {})] * 2,
        ("last", NOW - DAY, {}),
        ("b", NOW - 7 * DAY - SEC, {"skipped": 9}),
        ("b", NOW, {}),
    ):
        await event(pool, None, at, "server_error", logger=logger, func="f", line=1, type="none", **more)
    await event(pool, None, NOW - DAY, "account_deleted")
    await event(pool, learner.id, NOW - DAY, "too_hard")
    await event(pool, None, NOW - DAY, "founder_report", week="2026-W51")
    n = await read(pool, NOW, posthog=True)
    assert n.errors == Errors(9, (("aiogram.dispatcher", 4), ("a", 2), ("b", 2), ("last", 1)), 40)
    assert n.forwarded.waiting == 13  # every error, the deletion and the learner's event, and not the founder's marker
    assert "Errors: 9 (aiogram.dispatcher 4, a 2, b 2), not recorded: 40" in render.report(n).split("\n")


def test_the_errors_line():
    line = lambda errors: next(
        each for each in render.report(replace(FULL, errors=errors)).split("\n") if each.startswith("Errors")
    )
    assert line(Errors()) == "Errors: 0"
    two = (("aiogram.dispatcher", 11), ("coach.store.outbox", 3))
    assert line(Errors(14, two)) == "Errors: 14 (aiogram.dispatcher 11, coach.store.outbox 3)"
    assert line(Errors(1, (("<b>" + "x" * 90, 1),))) == "Errors: 1 (&lt;b&gt;" + "x" * 37 + " 1)"


# The message

FULL = Numbers(
    now=NOW,
    learners=40,
    finished=30,
    paused=2,
    blocked=3,
    english=9,
    own_topic=6,
    signed_up=Pair(12, 8),
    active=Pair(20, 18),
    came=(
        *(Came(place, Pair(2, 1)) for place in ("tiktok", "invite", "direct", "vk", "blog", "link")),
        Came("chat", Pair(1, 0)),
        Came("forum", Pair(0, 2)),
    ),
    steps={"language": Pair(11, 8), "done": Pair(7, 5), "settings": Pair(6, 5)},
    next_day=Share(5, 12),
    next_day_before=Share(4, 9),
    week_later=Share(1, 4),
    answers=Pair(200, 100),
    right=Pair(130, 50),
    wrong=Pair(50, 40),
    dont_know=Pair(20, 10),
    learner_days=Pair(60, 33),
    median=3.5,
    median_before=3,
    low=(ExerciseLine(17, "a1-be", "She ___ <b> & " + "x" * 60, False, 8, 2),),
    misleading=(ExerciseLine(18, "a1-have", None, True, 9, 2, 5),),
    reports=Pair(3, 1),
    reported=(ReportedLine(19, "b1-if", "If I ___,\nI would.", False, Pair(2, 1)),),
    wanted=(Wanted("de", Pair(1, 2), 5),),
)


def test_the_message_from_fixed_numbers():
    text = render.report(FULL)
    assert_telegram_html(text)
    lines = text.split("\n")
    for line in (
        "14 Dec 2026 to 21 Dec 2026. In brackets: the 7 days before.",
        "Finished onboarding, in all: 30",
        "Signed up: 12 (8)",
        "Came from: tiktok 2 (1), invite 2 (1), direct 2 (1), vk 2 (1), blog 2 (1), link 2 (1), other 1 (2)",
        "First questions: 7 (5)",
        "All settings: 6 (5)",
        "Interests: 0 (0)",
        "Next day: 5 of 12, 42% (4 of 9, 44%)",
        "A week later: 1 of 4, 25% (nobody to judge yet)",
        "Right: 65% (50%)",
        "I don't know: 10% (10%)",
        "Median answers on such a day: 3.5 (3)",
        "• #17 a1-be, 25% of 8 right: She ___ &lt;b&gt; &amp; " + "x" * 46 + "…",
        "• #18 a1-have, hidden, 22% of 9 right, one wrong 56%: (own topic, not shown)",
        "• #19 b1-if, reports 2 (1): If I ___, I would.",
        "Taps on a language coming soon: de 1 (2), all time 5",
        "Interface: Russian 31, English 9 (all who signed up)",
        "AI cost: $0.00 ($0.00)",
    ):
        assert line in lines, line
    assert "—" not in text and "–" not in text


def test_the_message_stays_under_the_limit_with_large_numbers():
    big = 10**9
    pair, share = Pair(big, big), Share(big, big)
    line = ExerciseLine(big, "c2-a-theme-with-a-very-long-identifier", "&" * 300, True, big, big, big)
    numbers = replace(
        FULL,
        **dict.fromkeys(("learners", "finished", "paused", "blocked", "english", "own_topic"), big),
        **dict.fromkeys(("signed_up", "active", "answers", "right", "wrong", "dont_know", "learner_days"), pair),
        **dict.fromkeys(("next_day", "next_day_before", "week_later", "week_later_before"), share),
        steps={step: pair for step, _ in render._STEPS},
        came=(Came("x" * 30, pair),) * 9,
        low=(line,) * 5,
        misleading=(line,) * 5,
        reports=pair,
        reported=(ReportedLine(big, line.theme_id, line.sentence, True, pair),) * 5,
        wanted=(Wanted("de", pair, big),) * 8,
        events=dict.fromkeys(("friend_added", "weekly_note", "ask", "words_review"), pair),
        tapped=tuple(Tapped(label, pair) for label in sorted(LABELS)),
        spend=(Spend("a-long-name", Decimal(big), Decimal(big)),) * 20,
        errors=Errors(big, tuple(("&" * 99, big) for _ in range(5)), big),
        forwarded=Forwarded(big, big, big),
    )
    text = render.report(numbers)
    assert len(text) <= render.LIMIT
    assert "<b>Buttons</b>" in text and "Events handed to PostHog" in text
    assert_telegram_html(text)


def test_a_full_message_of_a_busy_week_keeps_every_exercise_with_its_sentence():
    line = ExerciseLine(6104, "b2-reported-questions-1", "She said that she ___ him " + "x" * 60, True, 120, 40, 60)
    numbers = replace(
        FULL,
        low=(line,) * 5,
        misleading=(line,) * 5,
        reported=(ReportedLine(line.id, line.theme_id, line.sentence, True, Pair(3, 1)),) * 5,
        spend=(Spend("night", Decimal(3), Decimal(2)), Spend("ask", Decimal(3), Decimal(2))),
    )
    text = render.report(numbers)
    assert len(text) <= render.LIMIT
    assert text.count(line.sentence[:60] + "…") == 15
    errors = Errors(61, (("coach.bot.handlers", 20), ("aiogram.dispatcher", 20), ("coach.worker.posthog", 9)))
    busy = replace(numbers, tapped=tapped(30), forwarded=Forwarded(12345, 9876, 321), errors=errors)
    text = render.report(busy)  # all of it fits: the full lists, the buttons and PostHog's line
    assert len(text) <= render.LIMIT
    assert text.count(line.sentence[:60] + "…") == 15 and len(buttons_section(text)) == 14
    longer = replace(line, theme_id="c1-a-theme-with-a-much-longer-name-than-most")
    busier = replace(
        busy,
        low=(longer,) * 5,
        misleading=(longer,) * 5,
        reported=(replace(busy.reported[0], theme_id=longer.theme_id),) * 5,
    )
    text = render.report(busier)  # the sentences give way first: every exercise and every button stay
    assert len(text) <= render.LIMIT
    assert text.count(f"• #{line.id} ") == text.count(line.sentence[:20]) == 15
    assert line.sentence[:60] not in text
    assert buttons_section(text)[0] == "<b>Buttons</b> (top 12)" and len(buttons_section(text)) == 14
    assert "Events handed to PostHog: 12345 (9876), waiting now: 321" in text.split("\n")


@pytest.mark.parametrize("size", render._SIZES)
def test_every_size_of_the_message_keeps_every_section(size):
    text = render._message(replace(FULL, tapped=tapped(30), forwarded=Forwarded(1, 0, 2)), *size)
    assert text.count("<b>") == 8 and "<b>Buttons</b>" in text and "Events handed to PostHog: 1 (0), waiting" in text


def tapped(count):
    names = sorted(LABELS)[:count]
    return tuple(Tapped(name, Pair(100 + count - i, 1)) for i, name in enumerate(names))


def buttons_section(text):
    (section,) = [part.split("\n") for part in text.split("\n\n") if part.startswith("<b>Buttons</b>")]
    return section


def test_the_buttons_with_no_taps_with_a_few_and_with_many():
    nothing = ["<b>Buttons</b>", "Different ones: 0 (0), taps in all: 0 (0)"]
    assert buttons_section(render.report(FULL)) == nothing
    last_week = replace(FULL, tapped=(Tapped("next", Pair(0, 4)),))
    assert buttons_section(render.report(last_week)) == ["<b>Buttons</b>", "Different ones: 0 (1), taps in all: 0 (4)"]
    few = replace(
        FULL, tapped=(Tapped("next", Pair(9, 4)), Tapped("menu.plan", Pair(2, 0)), Tapped("rule", Pair(0, 1)))
    )
    assert buttons_section(render.report(few)) == [
        "<b>Buttons</b> (top 2)",
        "• next: 9 (4)",
        "• menu.plan: 2 (0)",
        "Different ones: 2 (2), taps in all: 11 (5)",
    ]
    many = buttons_section(render.report(replace(FULL, tapped=tapped(30))))
    assert many[0] == "<b>Buttons</b> (top 12)"
    assert many[1:-1] == [f"• {each.label}: {each.taps.week} (1)" for each in tapped(30)[:12]]
    assert many[-1] == "Different ones: 30 (30), taps in all: 3465 (30)"


# /numbers


def with_admin(harness, chat_id=ADMIN):
    harness.deps.settings = replace(harness.deps.settings, admin_chat_id=chat_id)
    harness.dp = build_dispatcher(harness.deps)


async def test_numbers_in_the_admin_chat_gives_the_report_without_a_learner(harness):
    with_admin(harness)
    (call,) = await harness.say(ADMIN, "/numbers")
    assert isinstance(call, SendMessage) and call.chat_id == ADMIN and call.parse_mode == "HTML"
    assert call.text == render.report(Numbers(now=harness.clock()))


async def test_numbers_in_the_admin_chat_leaves_his_learners_row_alone(harness):
    learner = await make_learner(harness.pool, harness.content, tg_user_id=ADMIN, quiet=True)
    with_admin(harness)
    (call,) = await harness.say(ADMIN, "/numbers")
    assert call.text.startswith("<b>Numbers of the week</b>")
    async with harness.pool.connection() as conn:
        row = await (await conn.execute("select quiet from coach.learner where id = %s", (learner.id,))).fetchone()
    assert row == {"quiet": True}


@pytest.mark.parametrize("admin", [ADMIN, None], ids=["another-chat", "setting-unset"])
async def test_numbers_anywhere_else_is_an_unknown_command(harness, admin):
    uid = 1001 if admin is not None else ADMIN
    if admin is not None:
        with_admin(harness)
    for code, t in (("ru", texts_ru), ("en", texts_en)):
        calls = [(await harness.say(uid, text, language_code=code)) for text in ("/numbers", "/nosuchcommand")]
        assert [[call.text for call in each] for each in calls] == [[t.REPLY_PRESS_START]] * 2
    await make_learner(harness.pool, harness.content, tg_user_id=uid)
    calls = [(await harness.say(uid, text)) for text in ("/numbers", "/nosuchcommand")]
    assert [[call.text for call in each] for each in calls] == [[texts_ru.REPLY_USE_BUTTONS]] * 2


# The weekly sending


@pytest.fixture
def telegram(monkeypatch):
    """The Bot API behind the worker's own bot."""
    session = RecordingSession()
    real = worker._send
    monkeypatch.setattr(worker, "_send", lambda *args: real(*args, session=session))
    return session


def settings_for(pool, admin=ADMIN):
    return Settings(bot_token=TOKEN, database_url=pool.conninfo, admin_chat_id=admin)


async def test_the_report_goes_out_once_on_monday(pool, telegram):
    settings = settings_for(pool)
    times = [NOW - SEC, NOW, NOW + 20 * SEC, NOW + 16 * HOUR, NOW + DAY, NOW + 6 * DAY]
    assert [await worker.weekly(pool, settings, at) for at in times] == [False, True, False, False, False, False]
    (call,) = telegram.calls
    assert (call.chat_id, call.parse_mode) == (ADMIN, "HTML")
    assert call.text == render.report(Numbers(now=NOW))
    assert await markers(pool) == [(None, {"week": "2026-W52"})]
    assert await worker.weekly(pool, settings, NOW + 7 * DAY)  # the next Monday
    assert await markers(pool) == [(None, {"week": "2026-W52"}), (None, {"week": "2026-W53"})]


async def test_a_marked_week_sends_nothing(pool, telegram):
    assert await claim_week(pool, "2026-W52", NOW)
    assert not await claim_week(pool, "2026-W52", NOW)
    assert not await worker.weekly(pool, settings_for(pool), NOW)
    assert telegram.calls == []


async def test_without_the_setting_nothing_is_sent_or_marked(pool, telegram):
    assert not await worker.weekly(pool, settings_for(pool, None), NOW)
    assert telegram.calls == [] and await markers(pool) == []


async def test_the_worker_sends_it_and_a_failed_send_stops_no_tick_and_is_not_tried_again(pool, telegram, caplog):
    telegram.fail("sendMessage", 403, {"ok": False, "error_code": 403, "description": "Forbidden: bot was blocked"})
    times = iter([NOW, NOW + 20 * SEC, NOW + 40 * SEC])
    slept = []

    async def sleep(seconds):
        slept.append(seconds)

    await run(settings_for(pool), clock=lambda: next(times), sleep=sleep, ticks=3)
    assert len(slept) == 2 and len(telegram.calls) == 1
    assert "the founder's weekly report failed" in caplog.text and TOKEN not in caplog.text
    assert await markers(pool) == [(None, {"week": "2026-W52"})]
