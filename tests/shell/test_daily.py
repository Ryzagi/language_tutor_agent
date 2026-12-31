import html
from dataclasses import replace
from datetime import timedelta

import pytest

from coach.engine.effects import (
    DayComplete,
    DroppedThemeReview,
    ExtrasDue,
    FocusStarted,
    HoleFound,
    LevelChanged,
    LevelUpCheckOffer,
    MapFinished,
    MoveDownOffer,
    PatternNoticed,
    StreakChanged,
    TestOutOffer,
    ThemePassed,
    ThemeReopened,
    ThemeStuck,
)
from coach.engine.levels import Level
from coach.engine.notebook import (
    Answer,
    AnswerKind,
    LevelCounters,
    LevelUpCheck,
    Outcome,
    Purpose,
    Streak,
    ThemeState,
    progress_of,
    with_progress,
)
from coach.engine.plan import active
from coach.engine.reviews import start_reviews
from coach.engine.rules import RULES
from coach.engine.session import (
    answer_level_up_offer,
    begin_day,
    new_notebook,
    one_more,
    record_answer,
    start_test_out,
)
from coach.engine.slots import day_slots
from coach.flow import controls, daily
from coach.flow.out import BLUE, Button, Edit, Screen, Send, Toast
from coach.render import callbacks, cards, markup, texts_ru
from coach.render.callbacks import More
from coach.render.exercise import expired_screen, explanation_screen, question_screen, rule_card_screen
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
        card, q = await daily.serve_next(tx, now)
        sent = await stock.get_sent(tx, q.sent_serial)
        assert tx.learner.streak_note is None
    header = getattr(texts_ru, name).format(longest=7)
    plain = rule_card_screen(content.themes[sent.exercise.theme_id])
    assert card.screen == replace(plain, text=f"{header}\n\n{plain.text}")  # it opens the day's first message
    assert q.screen == question_screen(sent.exercise, sent.serial, level=Level.B1, rule_button=True, t=texts_ru)


async def test_the_first_question_comes_under_its_rule_card(pool, content, contents):
    await make_learner(pool, content)
    async with learner_tx(pool, contents, 1001, T0) as tx:
        outs = await daily.serve_next(tx, T0)
        sent = await stock.get_sent(tx, tx.nb.today.open.serial)
        assert (tx.learner.notified_day, tx.learner.notified_at) == (1, T0)
    first = new_notebook(Level.B1, content.tmap).first_theme
    assert outs == [
        Send(rule_card_screen(content.themes[first])),  # §12: the card, then the first exercise under it
        Send(
            question_screen(sent.exercise, sent.serial, level=Level.B1, rule_button=True, t=texts_ru),
            sent_serial=sent.serial,
        ),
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
            question_screen(sent.exercise, sent.serial, level=Level.B1, rule_button=False, t=texts_ru, header=header),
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
        assert f"test-out:{other}" in tx.nb.today.unservable
    assert outs[0] == Send(Screen(texts_ru.RUN_ENDED_NO_STOCK))
    assert (sent.purpose, sent.exercise.theme_id) == (Purpose.MAIN, nb.first_theme)
    assert (await calls(pool, learner.id)).count("skip_open") == 1


async def test_a_theme_with_no_stock_is_asked_once_and_the_next_one_starts_at_once(pool, content, contents):
    learner = await make_learner(pool, content)
    first = new_notebook(Level.B1, content.tmap).first_theme  # alone in the first week: all 3 slots are its
    await hide_theme(pool, first)
    for minute in range(3):
        now = T0 + timedelta(minutes=minute)
        q, ex = await serve(pool, contents, now)
        assert ex.theme_id != first
        _, nb = await tap(pool, contents, now, q.sent_serial, right(ex))
    assert (nb.today.answered, nb.today.skipped, nb.today.unservable) == (3, 0, frozenset({first}))
    assert active(nb) == sorted([first, ex.theme_id])
    assert (await calls(pool, learner.id)).count("skip_open") == 1  # not asked again that day


async def test_with_no_stock_at_all_the_day_can_still_be_completed(pool, content, contents, day_end):
    learner = await make_learner(pool, content)
    async with pool.connection() as conn:
        await conn.execute("update coach.exercise set status = 'hidden'")
    for minute in (0, 1):
        now = T0 + timedelta(minutes=minute)
        async with learner_tx(pool, contents, 1001, now) as tx:
            assert await daily.serve_next(tx, now) == [DAY_END]
            assert (tx.nb.today.skipped, len(active(tx.nb))) == (3, 4)  # not the whole map is started
    asked = (await calls(pool, learner.id)).count("skip_open")
    assert asked <= 6  # each of the 4 themes once, and a check of what they build on
    assert await fetch(pool, "select serial from coach.sent where learner_id = %s", learner.id) == []


async def test_themes_with_too_few_exercises_to_pass_never_cost_him_a_question(pool, content, contents):
    """A theme here holds 12 exercises and is passed with 15 right answers more than wrong ones. Until 2026-12-26 a
    learner who had them all was left with that theme for good: it held up the next, and his days went empty."""
    learner = await make_learner(pool, content)
    async with learner_tx(pool, contents, 1001, T0) as tx:
        tx.nb = begin_day(tx.nb, content.tmap)[0]
    for day in range(2, 42):
        now = T0 + timedelta(minutes=day)
        for n in range(6):  # his 3 questions, and up to 2 extras after a mistake; then the day's end
            async with learner_tx(pool, contents, 1001, now) as tx:
                sent = [await stock.get_sent(tx, q.sent_serial) for q in questions(await daily.serve_next(tx, now))]
                nb = tx.nb
            if not sent:
                break
            ex = sent[0].exercise
            await tap(pool, contents, now, sent[0].serial, wrong(ex) if (day + n) % 7 == 0 else right(ex))
        assert (nb.day, nb.today.answered, nb.today.skipped) == (day, 3, 0)
        async with learner_tx(pool, contents, 1001, now) as tx:
            tx.nb = begin_day(replace(tx.nb, today=replace(tx.nb.today, open=None)), content.tmap)[0]
    assert sum(p.state is ThemeState.PASSED_REPEATING for p in nb.progress.values()) >= 3
    rows = await fetch(
        pool, "select count(*) - count(distinct exercise_id) as again from coach.sent where learner_id = %s", learner.id
    )
    assert rows[0]["again"] > 0


async def test_a_question_that_comes_back_says_so(pool, content, contents):
    learner = await make_learner(pool, content)
    first = new_notebook(Level.B1, content.tmap).first_theme
    async with pool.connection() as conn:  # one exercise in the whole stock
        await conn.execute(
            "update coach.exercise set status = 'hidden'"
            " where id <> (select min(id) from coach.exercise where theme_id = %s)",
            (first,),
        )
    q, ex = await serve(pool, contents, T0)
    assert texts_ru.QUESTION_REPEATED not in q.screen.text
    await tap(pool, contents, T0, q.sent_serial, wrong(ex))
    async with learner_tx(pool, contents, 1001, T0) as tx:
        tx.nb = replace(tx.nb, day=4, today=replace(new_notebook(Level.B1, content.tmap).today))
    async with learner_tx(pool, contents, 1001, T0) as tx:
        (again,) = questions(await daily.serve_next(tx, T0))
        sent = await stock.get_sent(tx, again.sent_serial)
    assert (sent.exercise.id, sent.repeated) == (ex.id, True)
    assert again.screen.text.startswith(texts_ru.QUESTION_REPEATED)
    outs, nb = await tap(pool, contents, T0, again.sent_serial, right(ex))
    assert nb.progress[first].counter == 1 and isinstance(outs[0], Edit)  # it counts as any other answer
    rows = await fetch(pool, "select outcome from coach.sent where learner_id = %s order by serial", learner.id)
    assert [row["outcome"] for row in rows] == ["wrong", "right"]


async def test_a_skipped_slot_goes_to_the_next_active_theme(pool, content, contents):
    nb, first, second = two_active(content.tmap)
    await make_learner(pool, content, nb=nb)
    await hide_theme(pool, first)
    async with learner_tx(pool, contents, 1001, T0) as tx:
        outs = await daily.serve_next(tx, T0)
        sent = await stock.get_sent(tx, questions(outs)[0].sent_serial)
        assert (tx.nb.today.skipped, tx.nb.today.served_main) == (0, 1)  # its slot is not lost
    assert (sent.purpose, sent.exercise.theme_id) == (Purpose.MAIN, second)  # the engine's next pick


def set_done(tmap, **today):
    """Day 1 at B1 with its 3 planned questions answered, all on the first theme."""
    nb = new_notebook(Level.B1, tmap)
    nb = with_progress(nb, replace(progress_of(nb, nb.first_theme), main_answers=3, counter=3))
    return replace(nb, today=replace(nb.today, served_main=3, answered=3, **today))


@pytest.mark.parametrize("card_day, resend, expected", [(0, False, "card"), (1, True, "done"), (1, False, "done")])
async def test_a_used_up_set_ends_with_the_day_card_then_with_a_message_that_the_day_is_done(
    pool, content, contents, day_end, card_day, resend, expected
):
    """Next gets the message too, with its button for one more: a notice at the top of the screen was not seen."""
    await make_learner(pool, content, nb=set_done(content.tmap), day_card_day=card_day)
    async with learner_tx(pool, contents, 1001, T0) as tx:
        outs = await daily.serve_next(tx, T0, resend=resend)
    done = Send(
        Screen(
            texts_ru.DAY_DONE.format(time="21:40"), ((Button(texts_ru.BUTTON_ONE_MORE, More().pack(), colour=BLUE),),)
        )
    )
    assert outs == {"card": [DAY_END], "done": [done]}[expected]
    assert not any(isinstance(out, Toast) for out in outs)


async def test_the_message_that_the_day_is_done_has_no_button_once_no_more_can_be_had(pool, content, contents):
    await make_learner(pool, content, nb=set_done(content.tmap, one_more_used=RULES.one_more_max), day_card_day=1)
    async with learner_tx(pool, contents, 1001, T0) as tx:
        outs = await daily.serve_next(tx, T0)
    assert outs == [Send(Screen(texts_ru.DAY_DONE_NO_MORE.format(time="21:40")))]  # no button that only refuses
    assert "Ещё один" not in outs[0].screen.text


def first_button(out):
    return out.screen.rows[0][0]


def leads_on(outs):
    """The buttons that lead on, by message: Next, Later, One more and the extras."""
    on = {callbacks.Next().pack(), callbacks.Later().pack(), More().pack()}
    return [
        [b.text for b in row if b.data in on] for out in outs if hasattr(out, "screen") for row in out.screen.rows[:1]
    ]


async def test_the_explanation_offers_next_during_the_set_and_one_more_once_the_set_is_done(pool, content, contents):
    """A learner whose day was done tapped Next eight times (2026-12-23): practising on is one tap. The answer that
    ends the day brings the day card under it, and One more stands there alone (founder, 2026-12-27)."""
    nb = new_notebook(Level.B1, content.tmap)
    await make_learner(pool, content, nb=replace(nb, today=replace(nb.today, served_main=1, answered=1)))
    q, ex = await serve(pool, contents, T0)
    outs, _ = await tap(pool, contents, T0, q.sent_serial, right(ex))  # the second of three planned
    assert first_button(outs[0]) == Button(texts_ru.BUTTON_NEXT, callbacks.Next().pack(), colour=BLUE)
    q, ex = await serve(pool, contents, T0 + timedelta(minutes=1))
    outs, after = await tap(pool, contents, T0 + timedelta(minutes=2), q.sent_serial, right(ex))  # the last planned
    assert after.today.answered == 3
    assert leads_on(outs) == [[], [texts_ru.BUTTON_ONE_MORE]]  # the explanation, then the day card
    again, _ = await tap(pool, contents, T0 + timedelta(minutes=2), q.sent_serial, right(ex))
    assert leads_on(again)[0] == []  # a repeated tap shows the same explanation
    # the one more it leads to is answered: one more again, until the day's ten are used
    async with learner_tx(pool, contents, 1001, T0 + timedelta(minutes=3)) as tx:
        (extra,) = questions(await controls.one_more(tx, tx.now))
        sent = await stock.get_sent(tx, extra.sent_serial)
    outs, after = await tap(pool, contents, T0 + timedelta(minutes=4), sent.serial, right(sent.exercise))
    assert (sent.purpose, after.today.one_more_used) == (Purpose.ONE_MORE, 1)
    assert first_button(outs[0]) == Button(texts_ru.BUTTON_ONE_MORE, More().pack(), colour=BLUE)


async def test_the_last_extra_question_of_the_day_ends_on_next_which_says_the_day_is_done(pool, content, contents):
    await make_learner(pool, content, nb=set_done(content.tmap, one_more_used=RULES.one_more_max - 1), day_card_day=1)
    async with learner_tx(pool, contents, 1001, T0) as tx:
        (extra,) = questions(await controls.one_more(tx, tx.now))
        sent = await stock.get_sent(tx, extra.sent_serial)
    outs, after = await tap(pool, contents, T0 + timedelta(minutes=1), sent.serial, right(sent.exercise))
    assert after.today.one_more_used == RULES.one_more_max
    assert first_button(outs[0]) == Button(texts_ru.BUTTON_NEXT, callbacks.Next().pack(), colour=BLUE)
    async with learner_tx(pool, contents, 1001, T0 + timedelta(minutes=2)) as tx:
        assert await daily.serve_next(tx, tx.now) == [Send(Screen(texts_ru.DAY_DONE_NO_MORE.format(time="21:40")))]


async def test_after_a_wrong_last_planned_answer_the_day_card_leads_to_the_questions_it_owes(pool, content, contents):
    nb = new_notebook(Level.B1, content.tmap)
    await make_learner(pool, content, nb=replace(nb, today=replace(nb.today, served_main=2, answered=2)))
    q, ex = await serve(pool, contents, T0)
    outs, after = await tap(pool, contents, T0, q.sent_serial, wrong(ex))
    assert after.today.extras_left > 0
    assert leads_on(outs) == [[], [texts_ru.BUTTON_EXTRAS]]  # the explanation, then the day card
    async with learner_tx(pool, contents, 1001, T0 + timedelta(minutes=1)) as tx:
        (extra,) = questions(await controls.one_more(tx, tx.now))
        sent = await stock.get_sent(tx, extra.sent_serial)
    assert sent.purpose is Purpose.EXTRA
    outs, _ = await tap(pool, contents, T0 + timedelta(minutes=2), sent.serial, right(sent.exercise))
    assert leads_on(outs) == [[texts_ru.BUTTON_NEXT]]  # no card follows, and nothing would come before the other extra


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
    assert q.screen == question_screen(sent.exercise, sent.serial, level=Level.B1, rule_button=False, t=texts_ru)


async def serve(pool, contents, now):
    """Next in its own transaction: (the question's Send, its exercise)."""
    async with learner_tx(pool, contents, 1001, now) as tx:
        q = questions(await daily.serve_next(tx, now))[0]
        return q, (await stock.get_sent(tx, q.sent_serial)).exercise


async def tap(pool, contents, now, serial, option, message_id=10):
    """A tap as the handler runs it: enter, then answer. (outs, the notebook after)."""
    async with learner_tx(pool, contents, 1001, now) as tx:
        outs = await daily.enter(tx, now) + await daily.answer(tx, now, serial, option, message_id)
        return outs, tx.nb


def explained(content, ex, chosen, serial, *, counter_line, extras_due, level=Level.B1, more=False):
    return explanation_screen(
        ex,
        chosen,
        theme_title=content.title(ex.theme_id),
        title_lang="ru",
        explain_lang="ru",
        level=level,
        counter_line=counter_line,
        serial=serial,
        extras_due=extras_due,
        t=texts_ru,
        more=more,
    )


def buttons(out):
    return [b.data for row in out.screen.rows for b in row]


def esc(content, theme_id):
    return html.escape(content.title(theme_id))


def at_day_four(tmap, counter):
    """Day 4 of the first week: the first theme at ``counter`` with main answers on days 1 to 3."""
    nb = new_notebook(Level.B1, tmap)
    p = replace(
        progress_of(nb, nb.first_theme),
        counter=counter,
        answer_days=frozenset({1, 2, 3}),
        main_answers=12,
        answers_since_start=12,
        opening_broken=True,
    )
    nb = replace(with_progress(nb, p), day=4)
    return replace(nb, today=day_slots(nb))


def finishing_b1(tmap):
    """Day 5: the last of 3 planned questions is next, on the first theme at 14 with answers on days 1 to 4, and every
    other B1 theme checked: one right answer passes the theme, finishes B1 and completes the day."""
    nb = new_notebook(Level.B1, tmap)
    for theme in tmap.at(Level.B1)[1:]:
        nb = with_progress(nb, replace(progress_of(nb, theme.id), state=ThemeState.CHECKED))
    p = replace(
        progress_of(nb, nb.first_theme),
        counter=14,
        answer_days=frozenset({1, 2, 3, 4}),
        main_answers=14,
        answers_since_start=14,
        opening_broken=True,
    )
    nb = replace(with_progress(nb, p), day=5)
    return replace(nb, today=replace(day_slots(nb), served_main=2, answered=2))


@pytest.mark.parametrize("bad", ["serial", "option"])
async def test_a_tap_on_an_unknown_serial_or_option_is_an_old_button(pool, content, contents, bad):
    learner = await make_learner(pool, content)
    q, ex = await serve(pool, contents, T0)
    serial, option = (q.sent_serial + 50, right(ex)) if bad == "serial" else (q.sent_serial, len(ex.options))
    outs, _ = await tap(pool, contents, T0, serial, option)
    assert outs == [Toast(texts_ru.TOAST_OLD_BUTTON)]
    assert "record_answer" not in await calls(pool, learner.id)


async def test_a_tap_on_another_message_than_the_one_stored_is_an_old_button(pool, content, contents):
    """After "delete my data" and /start his serials begin at 1 again: an old message's button must not count."""
    learner = await make_learner(pool, content)
    q, ex = await serve(pool, contents, T0)
    await stock.set_message_id(pool, learner.id, q.sent_serial, 500)
    outs, _ = await tap(pool, contents, T0, q.sent_serial, right(ex), message_id=10)
    assert outs == [Toast(texts_ru.TOAST_OLD_BUTTON)]
    assert "record_answer" not in await calls(pool, learner.id)


@pytest.mark.parametrize(
    "counter, pick, line, after",
    [
        (0, "wrong", "COUNTER_HELD", 0),  # shown when held at 0
        (0, "dont_know", "COUNTER_HELD", 0),  # §9: "I don't know" counts as wrong
        (8, "right", "COUNTER_UP", 9),  # §11: "+1 → 9/15"
        (8, "wrong", "COUNTER_DOWN", 7),
        (15, "right", "COUNTER_HELD", 15),  # held at 15 on the 4th answer day: one more day needed
    ],
)
async def test_the_counter_line(pool, content, contents, counter, pick, line, after):
    await make_learner(pool, content, nb=at_day_four(content.tmap, counter))
    q, ex = await serve(pool, contents, T0)
    option = {"right": right(ex), "wrong": wrong(ex), "dont_know": 9}[pick]
    outs, _ = await tap(pool, contents, T0, q.sent_serial, option)
    expected = getattr(texts_ru, line).format(bar=markup.bar(after, 15), counter=after, top=15)
    if after == 15:
        expected += texts_ru.COUNTER_DAYS_LEFT.format(days=1)  # 5-day minimum, 4 days so far
    chosen = None if pick == "dont_know" else option
    assert outs == [
        Edit(10, explained(content, ex, chosen, q.sent_serial, counter_line=expected, extras_due=pick != "right"))
    ]  # §11: a missed main earns the 2 extras
    row = (
        await fetch(
            pool,
            "select option_index, outcome, counter_before, counter_after from coach.sent where serial = %s",
            q.sent_serial,
        )
    )[0]
    assert row == {"option_index": chosen, "outcome": pick, "counter_before": counter, "counter_after": after}


async def test_a_doubled_tap_gets_the_same_explanation_and_counts_once(pool, content, contents):
    learner = await make_learner(pool, content)
    q1, ex = await serve(pool, contents, T0)
    first, _ = await tap(pool, contents, T0 + timedelta(seconds=5), q1.sent_serial, right(ex))
    q2, _ = await serve(pool, contents, T0 + timedelta(seconds=10))  # question 2 is now open
    # Telegram redelivers tap 1, or a second device taps another option of question 1
    again, nb = await tap(pool, contents, T0 + timedelta(seconds=11), q1.sent_serial, wrong(ex))
    assert again == [Edit(10, first[0].screen), Toast(texts_ru.TOAST_ALREADY_ANSWERED)]
    assert nb.today.open.serial == q2.sent_serial  # it never counts for question 2
    assert (await calls(pool, learner.id)).count("record_answer") == 1


async def test_yesterdays_kept_question_counts_as_a_late_answer(pool, content, contents):
    learner = await make_learner(pool, content)
    q, ex = await serve(pool, contents, T0)
    now = T0 + timedelta(hours=15)  # the 21:40 boundary has passed: day 2
    outs, nb = await tap(pool, contents, now, q.sent_serial, right(ex))
    line = texts_ru.COUNTER_UP.format(bar=markup.bar(1, 15), counter=1, top=15)
    assert outs == [Edit(10, explained(content, ex, right(ex), q.sent_serial, counter_line=line, extras_due=False))]
    rows = await fetch(
        pool, "select args from coach.engine_call where learner_id = %s and name = 'record_answer'", learner.id
    )
    assert [(row["args"]["serial"], row["args"]["late"]) for row in rows] == [(q.sent_serial, True)]
    assert (nb.day, nb.today.late, progress_of(nb, ex.theme_id).counter) == (2, None, 1)


async def test_a_question_from_three_days_ago_gets_the_expired_screen_and_no_engine_call(pool, content, contents):
    learner = await make_learner(pool, content)
    q, ex = await serve(pool, contents, T0)
    outs, _ = await tap(pool, contents, T0 + timedelta(days=3), q.sent_serial, right(ex))
    assert outs == [Edit(10, expired_screen(ex, t=texts_ru)), Toast(texts_ru.TOAST_EXPIRED)]
    assert "record_answer" not in await calls(pool, learner.id)
    row = (await fetch(pool, "select expired, answered_at from coach.sent where serial = %s", q.sent_serial))[0]
    assert row == {"expired": True, "answered_at": None}


async def test_five_right_test_out_answers_given_through_next_pass_the_theme(pool, content, contents):
    nb, other = mid_test_out(content.tmap)  # one right already; questions 2 to 5 come through Next (step 1a)
    learner = await make_learner(pool, content, nb=nb)
    for n in range(2, 6):
        now = T0 + timedelta(minutes=n)
        q, ex = await serve(pool, contents, now)
        run = texts_ru.RUN_COUNTER.format(n=n, total=5)
        assert q.screen == question_screen(ex, q.sent_serial, level=Level.B1, rule_button=False, t=texts_ru, header=run)
        outs, nb = await tap(pool, contents, now, q.sent_serial, right(ex))
        assert outs[0] == Edit(10, explained(content, ex, right(ex), q.sent_serial, counter_line=run, extras_due=False))
    assert progress_of(nb, other).state is ThemeState.PASSED_REPEATING  # §11: 5 of 5, no day minimum
    assert buttons(outs[1]) == [callbacks.PassChoice(th=other, v=1).pack(), callbacks.PassChoice(th=other, v=0).pack()]
    rows = await fetch(pool, "select counter_before from coach.sent where learner_id = %s", learner.id)
    assert [row["counter_before"] for row in rows] == [None] * 4  # a test-out moves no counter


async def test_a_test_out_missed_at_question_two_says_it_did_not_pass(pool, content, contents):
    nb, other = mid_test_out(content.tmap)
    await make_learner(pool, content, nb=nb)
    q, ex = await serve(pool, contents, T0)
    outs, after = await tap(pool, contents, T0, q.sent_serial, wrong(ex))
    line = texts_ru.RUN_COUNTER.format(n=1, total=5)  # still one right of five
    assert outs == [  # the engine reports no effect for a failed run
        Edit(10, explained(content, ex, wrong(ex), q.sent_serial, counter_line=line, extras_due=False)),
        Send(Screen(texts_ru.TEST_OUT_FAILED.format(title=esc(content, other)))),
    ]
    assert (after.test_out, progress_of(after, other).test_out_used) == (None, True)  # one attempt per theme


@pytest.mark.parametrize("pick", ["wrong", "right"])
async def test_a_level_up_check_ends_with_a_message_either_way(pool, content, contents, pick):
    nb = replace(new_notebook(Level.B1, content.tmap), level_up_check=LevelUpCheck())
    nb, _ = answer_level_up_offer(nb, content.tmap, True)
    await make_learner(pool, content, nb=nb)
    for n in range(1, 4):  # §13: three wrong cannot reach 3 of 5; three right pass
        now = T0 + timedelta(minutes=n)
        q, ex = await serve(pool, contents, now)
        option = right(ex) if pick == "right" else wrong(ex)
        outs, nb = await tap(pool, contents, now, q.sent_serial, option)
        assert outs[0] == Edit(
            10, explained(content, ex, option, q.sent_serial, counter_line=None, extras_due=False, level=nb.level)
        )  # no counter line on a check
        assert len(outs) == (2 if n == 3 else 1)
    text = (
        texts_ru.LEVEL_CHECK_PASSED.format(old="B1", new="B2")
        if pick == "right"
        else texts_ru.LEVEL_UP_CHECK_FAILED.format(level="B1")
    )
    assert outs[1] == Send(Screen(text))


async def test_one_answer_that_passes_a_theme_finishes_the_level_and_ends_the_day(pool, content, contents, day_end):
    nb = finishing_b1(content.tmap)
    await make_learner(pool, content, nb=nb)
    q, ex = await serve(pool, contents, T0)
    async with learner_tx(pool, contents, 1001, T0) as tx:
        outs = await daily.answer(tx, T0, q.sent_serial, right(ex), 10)
        passed = cards.effect_screen(
            tx, ThemePassed(nb.first_theme, content.tmap.at(Level.B2)[0].id), cause="level_finished"
        )
        moved = cards.effect_screen(tx, LevelChanged(Level.B1, Level.B2), cause="level_finished")
    assert isinstance(outs[0], Edit)
    assert outs[1:] == [Send(passed), Send(moved), DAY_END]  # explanation, effects, day card
    assert moved == Screen(texts_ru.LEVEL_FINISHED.format(old="B1", new="B2"))  # §16 wording, not "check passed"
    kinds = [row["kind"] for row in await fetch(pool, "select kind from coach.event order by id")]
    assert kinds.count("theme_passed") == 1 and kinds.count("level_changed") == 1
    async with learner_tx(pool, contents, 1001, T0) as tx:  # the reply was lost: Telegram redelivers the tap
        again = await daily.answer(tx, T0, q.sent_serial, right(ex), 10)
    # Review Focus "state survives": the explanation and the day card come back; the pass and level messages do not
    assert again == [outs[0], Toast(texts_ru.TOAST_ALREADY_ANSWERED), DAY_END]


async def test_the_same_answer_during_the_setup_is_an_old_button_and_brings_no_day_card(
    pool, content, contents, day_end
):
    # the setup comes before the first session (founder, 2026-12-08): no answer counts before he is done, so a question
    # left open by a first session begun before that order is an old button while he finishes the setup
    nb = finishing_b1(content.tmap)
    learner = await make_learner(pool, content, nb=nb)
    q, ex = await serve(pool, contents, T0)
    async with pool.connection() as conn:
        await conn.execute("update coach.learner set onboarding_step = 'time' where id = %s", (learner.id,))
    for _ in range(2):  # the tap, then the same tap redelivered
        async with learner_tx(pool, contents, 1001, T0) as tx:
            assert await daily.answer(tx, T0, q.sent_serial, right(ex), 10) == [Toast(texts_ru.TOAST_OLD_BUTTON)]
            assert (await stock.get_sent(tx, q.sent_serial)).answered_at is None
    kinds = [row["kind"] for row in await fetch(pool, "select kind from coach.event order by id")]
    assert kinds.count("theme_passed") == kinds.count("level_changed") == kinds.count("day_completed") == 0


async def test_offers_carry_their_buttons_and_marks_and_silent_effects_are_only_logged(pool, content, contents):
    learner = await make_learner(pool, content)
    theme = new_notebook(Level.B1, content.tmap).first_theme
    effects = [
        TestOutOffer(theme),
        MoveDownOffer(Level.A2),
        LevelUpCheckOffer(Level.B2),
        ExtrasDue(theme),
        DayComplete(1),
        StreakChanged(1, False, False),
        PatternNoticed("tense", 3),
        FocusStarted("tense"),
    ]
    async with learner_tx(pool, contents, 1001, T0) as tx:
        outs = await daily.present_effects(tx, effects, cause="level_finished")
    assert [buttons(o) for o in outs] == [
        [callbacks.TestOut(th=theme, v=1).pack(), callbacks.TestOut(th=theme, v=0).pack()],
        [callbacks.Down(v=1).pack(), callbacks.Down(v=0).pack()],
        [callbacks.Up(v=1).pack(), callbacks.Up(v=0).pack()],
    ]
    assert [o.marks for o in outs] == [{}, {"offer_day": 1}, {"offer_day": 1}]  # only level offers are marked
    assert outs[1].screen.text == texts_ru.MOVE_DOWN_OFFER.format(to="A2", level="B1")
    kinds = [r["kind"] for r in await fetch(pool, "select kind from coach.event where learner_id = %s", learner.id)]
    assert sorted(kinds) == ["focus_started", "offer", "offer", "offer", "pattern"]  # logged, not shown


@pytest.mark.parametrize(
    "cause, name",
    [
        ("check_passed", "LEVEL_CHECK_PASSED"),
        ("level_finished", "LEVEL_FINISHED"),
        ("move_down", "LEVEL_MOVED_DOWN"),
        ("set_level", "LEVEL_SET"),
    ],
)
async def test_the_level_change_message_follows_its_cause(pool, content, contents, cause, name):
    await make_learner(pool, content)
    async with learner_tx(pool, contents, 1001, T0) as tx:
        outs = await daily.present_effects(tx, [LevelChanged(Level.B1, Level.B2)], cause=cause)
    assert outs == [Send(Screen(getattr(texts_ru, name).format(old="B1", new="B2")))]


@pytest.mark.parametrize(
    "make, name",
    [
        (ThemeStuck, "THEME_STUCK"),
        (HoleFound, "HOLE_FOUND"),
        (ThemeReopened, "THEME_REOPENED"),
        (DroppedThemeReview, "DROPPED_THEME_REVIEW"),
        (lambda t: MapFinished(), "MAP_FINISHED"),
    ],
)
async def test_plain_effect_messages(pool, content, contents, make, name):
    await make_learner(pool, content)
    theme = new_notebook(Level.B1, content.tmap).first_theme
    async with learner_tx(pool, contents, 1001, T0) as tx:
        outs = await daily.present_effects(tx, [make(theme)], cause="level_finished")
    assert outs == [Send(Screen(getattr(texts_ru, name).format(title=esc(content, theme))))]


@pytest.mark.parametrize("has_next", [True, False])
async def test_a_passed_theme_names_the_next_one_only_when_there_is_one(pool, content, contents, has_next):
    await make_learner(pool, content)
    passed, following = (t.id for t in content.tmap.at(Level.B1)[:2])
    async with learner_tx(pool, contents, 1001, T0) as tx:
        (out,) = await daily.present_effects(
            tx, [ThemePassed(passed, following if has_next else None)], cause="level_finished"
        )
    parts = [
        texts_ru.THEME_PASSED.format(title=esc(content, passed)),
        *([texts_ru.THEME_PASSED_NEXT.format(title=esc(content, following))] if has_next else []),
        texts_ru.THEME_PASSED_ASK,
    ]
    assert out.screen.text == "\n\n".join(parts)  # §11's message
    assert buttons(out) == [callbacks.PassChoice(th=passed, v=1).pack(), callbacks.PassChoice(th=passed, v=0).pack()]


def extra_or_one_more(tmap, case):
    """Day 4, the first theme at 8 (at_day_four): an extra on it; a one-more question on it after the set; or an extra
    on a passed A2 theme (the extras a wrong review earns)."""
    nb = at_day_four(tmap, 8)
    if case == "one_more":
        nb = replace(nb, today=replace(nb.today, served_main=3, answered=3))
        return one_more(nb, tmap)[0]  # open with no sent row: Next reserves it (serve_next step 1a)
    theme = nb.first_theme
    if case == "extra_after_review":
        theme = tmap.at(Level.A2)[0].id
        nb = with_progress(nb, start_reviews(replace(progress_of(nb, theme), counter=15), 1))
    return replace(nb, today=replace(nb.today, extras_theme=theme, extras_left=2))


@pytest.mark.parametrize(
    "case, purpose, counters",
    [("extra", "extra", (8, 9)), ("one_more", "one_more", (8, 9)), ("extra_after_review", "extra", (None, None))],
)
async def test_extras_and_one_more_show_the_counter_when_it_moves(pool, content, contents, case, purpose, counters):
    # a counter line after every main, one-more or extra answer on a theme that has a counter (§11: "A right extra
    # adds 1"); none after the extras a wrong review earns, which are practice only (§11)
    await make_learner(pool, content, nb=extra_or_one_more(content.tmap, case))
    q, ex = await serve(pool, contents, T0)
    outs, _ = await tap(pool, contents, T0, q.sent_serial, right(ex))
    line = None if counters[0] is None else texts_ru.COUNTER_UP.format(bar=markup.bar(9, 15), counter=9, top=15)
    one_more = case == "one_more"  # there the set is done and nothing is owed: the card offers one more
    expected = explained(
        content, ex, right(ex), q.sent_serial, counter_line=line, extras_due=not one_more, more=one_more
    )
    assert outs[0] == Edit(10, expected)  # one of the two extras is still owed
    row = (
        await fetch(
            pool, "select purpose, counter_before, counter_after from coach.sent where serial = %s", q.sent_serial
        )
    )[0]
    assert (row["purpose"], row["counter_before"], row["counter_after"]) == (purpose, *counters)


async def test_a_wrong_answer_reaches_the_engine_with_its_tag_and_kind_and_the_extra_avoids_that_kind(
    pool, content, contents
):
    # §8, §11: every wrong option's tag feeds his mistake memory and the tag triggers; §11: "An extra is a different
    # kind of exercise from the one he missed"; the engine-call log holds the whole answer
    learner = await make_learner(pool, content)
    q, ex = await serve(pool, contents, T0)
    option = wrong(ex)
    _, nb = await tap(pool, contents, T0, q.sent_serial, option)
    rows = await fetch(
        pool, "select args from coach.engine_call where learner_id = %s and name = 'record_answer'", learner.id
    )
    assert [row["args"] for row in rows] == [
        {
            "theme_id": ex.theme_id,
            "kind": "main",
            "outcome": "wrong",
            "chosen_tag": ex.options[option].tag,
            "exercise_kind": ex.kind.value,
            "late": False,
            "serial": q.sent_serial,
        }
    ]
    assert [hit.tag for hit in nb.tag_hits] == [ex.options[option].tag]
    _, extra = await serve(pool, contents, T0 + timedelta(minutes=1))  # Next: the first of the 2 extras
    assert extra.kind is not ex.kind


async def test_a_glossed_word_is_logged_when_its_exercise_is_answered(pool, content, contents):
    # §14: "Glossed words are logged for a later word strand"; §19 counts them
    learner = await make_learner(pool, content)
    q, ex = await serve(pool, contents, T0)
    async with pool.connection() as conn:  # whatever the fixture glossed, this exercise now carries a gloss
        await conn.execute(
            "update coach.exercise set body = jsonb_set(body, '{gloss}', to_jsonb(%s::text)) where id = %s",
            ("tenant: someone who rents", ex.id),
        )
    await tap(pool, contents, T0, q.sent_serial, right(ex))
    rows = await fetch(pool, "select data from coach.event where learner_id = %s and kind = 'gloss_served'", learner.id)
    assert [row["data"] for row in rows] == [{"exercise_id": ex.id, "gloss": "tenant: someone who rents"}]


@pytest.mark.parametrize("seconds, late, day", [(-1, False, 1), (0, True, 2)])
async def test_an_answer_a_second_before_the_boundary_counts_for_today(pool, content, contents, seconds, late, day):
    # Review Focus "the day boundary": he answers at 21:39:59 with the next notification at 21:40 (20:40 UTC)
    learner = await make_learner(pool, content)
    q, ex = await serve(pool, contents, T0)
    now = T0 + timedelta(hours=14, minutes=40, seconds=seconds)
    _, nb = await tap(pool, contents, now, q.sent_serial, right(ex))
    rows = await fetch(
        pool, "select args from coach.engine_call where learner_id = %s and name = 'record_answer'", learner.id
    )
    assert [row["args"]["late"] for row in rows] == [late]
    assert (nb.day, progress_of(nb, ex.theme_id).counter) == (day, 1)


async def test_day_end_sends_the_marked_card_and_the_standing_offer_and_logs_the_day(pool, content, contents):
    nb = new_notebook(Level.B1, content.tmap)
    nb = replace(nb, move_down_offered=True, today=replace(nb.today, served_main=3, answered=3))
    learner = await make_learner(pool, content, nb=nb)
    async with learner_tx(pool, contents, 1001, T0) as tx:
        outs = await daily.day_end(tx)
        expected = [Send(cards.day_card(tx), marks={"day_card_day": 1}), *cards.standing_offer(tx)]
    assert outs == expected and len(outs) == 2
    rows = await fetch(
        pool, "select data from coach.event where learner_id = %s and kind = 'day_completed'", learner.id
    )
    assert [row["data"] for row in rows] == [{"day": 1}]


async def test_an_offer_the_last_planned_answer_brings_comes_once_under_the_card(pool, content, contents):
    nb = replace(new_notebook(Level.B1, content.tmap), day=8, counters=LevelCounters(down=100))
    await make_learner(pool, content, nb=replace(nb, today=replace(nb.today, served_main=2, answered=2)))
    q, ex = await serve(pool, contents, T0)
    outs, after = await tap(pool, contents, T0, q.sent_serial, wrong(ex))
    assert after.move_down_offered
    assert [out.marks for out in outs[1:]] == [{"day_card_day": 8}, {"offer_day": 8}]


async def test_the_last_planned_answer_brings_the_card_and_a_repeat_tap_brings_it_back(pool, content, contents):
    nb = new_notebook(Level.B1, content.tmap)
    await make_learner(pool, content, nb=replace(nb, today=replace(nb.today, served_main=2, answered=2)))
    q, ex = await serve(pool, contents, T0)
    outs, _ = await tap(pool, contents, T0, q.sent_serial, right(ex))
    async with learner_tx(pool, contents, 1001, T0) as tx:
        card = Send(cards.day_card(tx), marks={"day_card_day": 1})
    assert outs[1:] == [card]
    # the card was lost (day_card_day is written only once Telegram accepted it): a repeat tap brings it back
    again, _ = await tap(pool, contents, T0, q.sent_serial, right(ex))
    assert again[1:] == [Toast(texts_ru.TOAST_ALREADY_ANSWERED), card]


async def test_the_day_card_appears_when_the_stock_runs_out(pool, content, contents):
    nb = new_notebook(Level.B1, content.tmap)
    await make_learner(pool, content, nb=nb)
    async with pool.connection() as conn:
        await conn.execute("update coach.exercise set status = 'hidden'")
    async with learner_tx(pool, contents, 1001, T0) as tx:
        outs = await daily.serve_next(tx, T0)
        assert outs == [Send(cards.day_card(tx), marks={"day_card_day": 1})]  # Review Focus: "the stock runs out"
    assert texts_ru.DAY_CARD_DONE.format(done=0) in outs[0].screen.text.split("\n")
