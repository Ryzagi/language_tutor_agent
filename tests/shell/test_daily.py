from dataclasses import replace
from datetime import timedelta

import pytest

from coach.engine.levels import Level
from coach.engine.notebook import Answer, AnswerKind, Outcome, Purpose, Streak, ThemeState, progress_of, with_progress
from coach.engine.reviews import start_reviews
from coach.engine.session import new_notebook, one_more, record_answer, start_test_out
from coach.engine.slots import day_slots
from coach.flow import daily
from coach.flow.out import Button, Screen, Send, Toast
from coach.render import texts_ru
from coach.render.callbacks import More
from coach.render.exercise import question_screen, rule_card_screen
from coach.store import stock
from coach.store.learners import NewLearner, learner_tx
from tests.shell.conftest import T0, make_learner

DAY_END = Send(Screen("day end"))  # stands in for Task 18's day card


@pytest.fixture
def day_end(monkeypatch):
    async def fake(tx):
        return [DAY_END]

    monkeypatch.setattr(daily, "day_end", fake)


async def fetch(pool, sql, *params):
    async with pool.connection() as conn:
        return await (await conn.execute(sql, params)).fetchall()


async def calls(pool, learner_id):
    rows = await fetch(pool, "select name from coach.engine_call where learner_id = %s order by seq", learner_id)
    return [row["name"] for row in rows]


async def hide_theme(pool, theme_id):
    async with pool.connection() as conn:
        await conn.execute("update coach.exercise set status = 'hidden' where theme_id = %s", (theme_id,))


def questions(outs):
    return [o for o in outs if isinstance(o, Send) and o.sent_serial is not None]


def right(ex):
    return next(i for i, o in enumerate(ex.options) if o.right)


def wrong(ex):
    return next(i for i, o in enumerate(ex.options) if not o.right)


def mid_test_out(tmap):
    """Day 1 at B1, a test-out of the second B1 theme one right answer in: question 2 is open with no sent row yet."""
    nb = new_notebook(Level.B1, tmap)
    other = next(t.id for t in tmap.at(Level.B1) if t.id != nb.first_theme)
    nb, req = start_test_out(nb, tmap, other)
    nb, _ = record_answer(nb, tmap, Answer(other, AnswerKind.TEST_OUT, Outcome.RIGHT, serial=req.serial))
    return nb, other


def two_active(tmap):
    """Day 10 at 3 a day, past the first week: the first theme (started day 1) and a second (day 9) active, 2 main
    slots, so slot 1 serves the first theme and slot 2 the second."""
    nb = new_notebook(Level.B1, tmap)
    first = nb.first_theme
    second = next(t.id for t in tmap.at(Level.B1) if t.id != first)
    nb = with_progress(nb, replace(progress_of(nb, first), counter=5, main_answers=5))
    nb = with_progress(nb, replace(progress_of(nb, second), state=ThemeState.ACTIVE, started_on=9, main_answers=3))
    nb = replace(nb, day=10, first_theme_ends_on=None)
    return replace(nb, today=day_slots(nb)), first, second


def broken_streak(content, freezes=0):
    return replace(new_notebook(Level.B1, content.tmap), streak=Streak(current=5, longest=7, freezes=freezes))


async def test_enter_does_nothing_before_the_notebook_exists(pool, contents):
    async with learner_tx(pool, contents, 2002, T0, create=NewLearner(chat_id=2002, language_code="ru")) as tx:
        assert await daily.enter(tx, T0) == []
        assert tx.nb is None


async def test_enter_moves_the_day_on_and_says_nothing_to_a_learner_who_was_not_away(pool, content, contents):
    await make_learner(pool, content)
    now = T0 + timedelta(hours=15)  # 21:00 UTC, past 21:40 Berlin
    async with learner_tx(pool, contents, 1001, now) as tx:
        assert await daily.enter(tx, now) == []
        assert (tx.nb.day, tx.catchup.days) == (2, 1)


@pytest.mark.parametrize("columns", [{"quiet": True}, {"blocked_at": T0}])
async def test_a_returning_learner_gets_welcome_back_one_streak_line_one_question(pool, content, contents, columns):
    learner = await make_learner(pool, content, nb=broken_streak(content), **columns)
    now = T0 + timedelta(days=10)
    async with learner_tx(pool, contents, 1001, now) as tx:
        outs = await daily.enter(tx, now)
        outs += await daily.serve_next(tx, now, resend=True)  # what /today adds after enter
        assert (tx.learner.quiet, tx.learner.blocked_at, tx.learner.streak_note) == (False, None, None)
    streak = texts_ru.STREAK_NOTE_BROKEN.format(longest=7)  # §17: the longest streak, a fresh start
    assert texts_ru.WELCOME_BACK in outs[0].screen.text and streak in outs[0].screen.text
    assert all(streak not in o.screen.text for o in outs[1:])
    assert len(questions(outs)) == 1
    kinds = [row["kind"] for row in await fetch(pool, "select kind from coach.event where learner_id = %s", learner.id)]
    assert kinds.count("returned") == 1


@pytest.mark.parametrize("step", ["questions", "level"])
async def test_a_learner_back_mid_onboarding_is_unblocked_with_no_welcome(pool, content, contents, step):
    # /start and /today show his onboarding step themselves; enter only clears the block
    learner = await make_learner(
        pool, content, onboarding_step=step, blocked_at=T0, zone=None, local_time=None, next_boundary_at=None
    )
    if step == "level":  # he blocked the bot before the placement test: no notebook yet
        async with pool.connection() as conn:
            await conn.execute("delete from coach.notebook where learner_id = %s", (learner.id,))
    async with learner_tx(pool, contents, 1001, T0) as tx:
        assert await daily.enter(tx, T0) == []
        assert tx.learner.blocked_at is None
    rows = await fetch(pool, "select kind from coach.event where learner_id = %s", learner.id)
    assert [row["kind"] for row in rows] == ["returned"]


@pytest.mark.parametrize("freezes, name", [(0, "STREAK_NOTE_BROKEN"), (1, "STREAK_NOTE_FREEZE")])
async def test_the_days_first_question_carries_the_streak_line_once(pool, content, contents, freezes, name):
    await make_learner(pool, content, nb=broken_streak(content, freezes))
    now = T0 + timedelta(hours=15)  # day 1 closed unfinished: the streak broke, or a freeze kept it
    async with learner_tx(pool, contents, 1001, now) as tx:
        await daily.enter(tx, now)
        q = questions(await daily.serve_next(tx, now))[0]
        sent = await stock.get_sent(tx, q.sent_serial)
        assert tx.learner.streak_note is None
    header = getattr(texts_ru, name).format(longest=7)
    assert q.screen == question_screen(sent.exercise, sent.serial, level=Level.B1, rule_button=True, header=header)


async def test_the_first_question_comes_under_its_rule_card(pool, content, contents):
    await make_learner(pool, content)
    async with learner_tx(pool, contents, 1001, T0) as tx:
        outs = await daily.serve_next(tx, T0)
        sent = await stock.get_sent(tx, tx.nb.today.open.serial)
        assert (tx.learner.notified_day, tx.learner.notified_at) == (1, T0)
    first = new_notebook(Level.B1, content.tmap).first_theme
    assert outs == [
        Send(rule_card_screen(content.themes[first])),  # §12: the card, then the first exercise under it
        Send(question_screen(sent.exercise, sent.serial, level=Level.B1, rule_button=True), sent_serial=sent.serial),
    ]


@pytest.mark.parametrize(
    "today, later, purpose",
    [
        ({}, False, Purpose.EXTRA),  # §11: the 2 extras come right after the explanation
        ({}, True, Purpose.MAIN),  # "Later today" puts them behind the planned questions
        ({"extras_deferred": True, "served_main": 3, "answered": 3}, False, Purpose.EXTRA),  # ... and here they are
    ],
)
async def test_extras_come_first_unless_put_off(pool, content, contents, today, later, purpose):
    nb = new_notebook(Level.B1, content.tmap)
    nb = replace(nb, today=replace(nb.today, extras_theme=nb.first_theme, extras_left=2, **today))
    await make_learner(pool, content, nb=nb)
    async with learner_tx(pool, contents, 1001, T0) as tx:
        outs = await (daily.later(tx, T0) if later else daily.serve_next(tx, T0))
        assert (await stock.get_sent(tx, questions(outs)[0].sent_serial)).purpose is purpose


@pytest.mark.parametrize(
    "seconds, message_id, resend, again",
    [
        (29, None, False, False),  # not yet delivered, but young: a doubled Next
        (31, None, False, True),  # lost between commit and send: sent again, rule card included
        (31, 500, False, False),  # delivered: Next only acknowledges
        (5, 500, True, True),  # /today shows it again
    ],
)
async def test_an_open_question_is_sent_again_only_when_lost_or_asked_for(
    pool, content, contents, seconds, message_id, resend, again
):
    learner = await make_learner(pool, content)
    async with learner_tx(pool, contents, 1001, T0) as tx:
        first = await daily.serve_next(tx, T0)
    if message_id is not None:
        await stock.set_message_id(pool, learner.id, questions(first)[0].sent_serial, message_id)
    now = T0 + timedelta(seconds=seconds)
    async with learner_tx(pool, contents, 1001, now) as tx:
        outs = await daily.serve_next(tx, now, resend=resend)
    assert outs == (first if again else [Toast(texts_ru.TOAST_ONE_MOMENT)])


async def test_a_question_served_in_this_transaction_is_never_sent_twice(pool, content, contents):
    await make_learner(pool, content)
    async with learner_tx(pool, contents, 1001, T0) as tx:
        outs = await daily.serve_next(tx, T0)
        assert await daily.serve_next(tx, T0, resend=True) == []
        assert await daily.serve_next(tx, T0) == []
    assert len(questions(outs)) == 1


async def test_a_run_question_with_no_sent_row_is_reserved_under_its_header(pool, content, contents):
    nb, other = mid_test_out(content.tmap)
    await make_learner(pool, content, nb=nb)
    async with learner_tx(pool, contents, 1001, T0) as tx:
        outs = await daily.serve_next(tx, T0)
        sent = await stock.get_sent(tx, nb.today.open.serial)
    assert (sent.purpose, sent.exercise.theme_id) == (Purpose.TEST_OUT, other)
    header = texts_ru.RUN_COUNTER.format(n=2, total=5)  # "n/5"; no Rule button on a test-out
    assert outs == [
        Send(
            question_screen(sent.exercise, sent.serial, level=Level.B1, rule_button=False, header=header),
            sent_serial=sent.serial,
        )
    ]


async def test_a_run_the_stock_cannot_serve_ends_unused_and_the_day_goes_on(pool, content, contents):
    nb, other = mid_test_out(content.tmap)
    learner = await make_learner(pool, content, nb=nb)
    await hide_theme(pool, other)
    async with learner_tx(pool, contents, 1001, T0) as tx:
        outs = await daily.serve_next(tx, T0)
        sent = await stock.get_sent(tx, questions(outs)[0].sent_serial)
        assert (tx.nb.test_out, progress_of(tx.nb, other).test_out_used) == (None, False)  # attempt given back
        assert other in tx.nb.today.unservable
    assert outs[0] == Send(Screen(texts_ru.RUN_ENDED_NO_STOCK))
    assert (sent.purpose, sent.exercise.theme_id) == (Purpose.MAIN, nb.first_theme)
    assert (await calls(pool, learner.id)).count("skip_open") == 1


async def test_a_theme_with_no_stock_is_skipped_once_for_the_whole_day(pool, content, contents, day_end):
    learner = await make_learner(pool, content)
    first = new_notebook(Level.B1, content.tmap).first_theme  # alone in the first week: all 3 slots are its
    await hide_theme(pool, first)
    for minute in (0, 1):
        now = T0 + timedelta(minutes=minute)
        async with learner_tx(pool, contents, 1001, now) as tx:
            assert await daily.serve_next(tx, now) == [DAY_END]  # the day can still be completed
            assert (tx.nb.today.skipped, tx.nb.today.unservable) == (3, frozenset({first}))
    assert (await calls(pool, learner.id)).count("skip_open") == 1  # not asked again that day
    assert await fetch(pool, "select serial from coach.sent where learner_id = %s", learner.id) == []


async def test_a_skipped_slot_goes_to_the_next_active_theme(pool, content, contents):
    nb, first, second = two_active(content.tmap)
    await make_learner(pool, content, nb=nb)
    await hide_theme(pool, first)
    async with learner_tx(pool, contents, 1001, T0) as tx:
        outs = await daily.serve_next(tx, T0)
        sent = await stock.get_sent(tx, questions(outs)[0].sent_serial)
        assert tx.nb.today.skipped == 1
    assert (sent.purpose, sent.exercise.theme_id) == (Purpose.MAIN, second)  # the engine's next pick


@pytest.mark.parametrize("card_day, resend, expected", [(0, False, "card"), (1, True, "done"), (1, False, "toast")])
async def test_a_used_up_set(pool, content, contents, day_end, card_day, resend, expected):
    nb = new_notebook(Level.B1, content.tmap)
    await make_learner(
        pool, content, nb=replace(nb, today=replace(nb.today, served_main=3, answered=3)), day_card_day=card_day
    )
    async with learner_tx(pool, contents, 1001, T0) as tx:
        outs = await daily.serve_next(tx, T0, resend=resend)
    done = Send(Screen(texts_ru.DAY_DONE.format(time="21:40"), ((Button(texts_ru.BUTTON_ONE_MORE, More().pack()),),)))
    assert outs == {"card": [DAY_END], "done": [done], "toast": [Toast(texts_ru.TOAST_DAY_DONE)]}[expected]


@pytest.mark.parametrize("case", ["unknown", "run", "main"])
async def test_the_rule_button(pool, content, contents, case):
    nb = mid_test_out(content.tmap)[0] if case == "run" else new_notebook(Level.B1, content.tmap)
    await make_learner(pool, content, nb=nb)
    async with learner_tx(pool, contents, 1001, T0) as tx:
        serial = questions(await daily.serve_next(tx, T0))[0].sent_serial
        outs = await daily.rule(tx, T0, serial + 50 if case == "unknown" else serial)
        info = tx.content.themes[(await stock.get_sent(tx, serial)).exercise.theme_id]
    # an unanswered test-out question must not get its rule
    assert outs == ([Send(rule_card_screen(info))] if case == "main" else [Toast(texts_ru.TOAST_OLD_BUTTON)])


async def test_a_review_question_carries_no_rule_button(pool, content, contents):
    # §11: a review is served without the theme's name; the Rule button comes only on main, extra and one more
    nb = new_notebook(Level.B1, content.tmap)
    theme = content.tmap.at(Level.A2)[0].id
    nb = with_progress(nb, start_reviews(replace(progress_of(nb, theme), counter=15), 1))  # due on day 4
    nb = replace(nb, day=5, today=replace(nb.today, served_main=3, answered=3))
    nb, req = one_more(nb, content.tmap)  # §12: the overdue review first; open with no sent row, so Next reserves it
    assert req is not None and req.purpose is Purpose.REVIEW
    await make_learner(pool, content, nb=nb)
    async with learner_tx(pool, contents, 1001, T0) as tx:
        (q,) = questions(await daily.serve_next(tx, T0))
        sent = await stock.get_sent(tx, q.sent_serial)
        assert await daily.rule(tx, T0, q.sent_serial) == [Toast(texts_ru.TOAST_OLD_BUTTON)]
    assert q.screen == question_screen(sent.exercise, sent.serial, level=Level.B1, rule_button=False)
