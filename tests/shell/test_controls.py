from collections.abc import Iterator
from dataclasses import replace
from datetime import datetime, timedelta
from itertools import count
from typing import Any

import pytest
from aiogram.methods import AnswerCallbackQuery, SendMessage

from coach.content.model import Content
from coach.engine.effects import LevelChanged
from coach.engine.levels import Level
from coach.engine.notebook import DayState, LevelUpCheck, Notebook, Purpose, ThemeState, with_progress
from coach.engine.reviews import start_reviews
from coach.engine.rules import RULES
from coach.engine.session import new_notebook, next_request, one_more
from coach.flow import controls, daily
from coach.flow.out import Out, Screen, Send, Toast
from coach.render import cards, texts_ru
from coach.render.callbacks import Ans, Down, Easy, Hard, More, PassChoice, Up
from coach.render.callbacks import TestOut as TestOutData  # pytest would try to collect a name starting "Test"
from coach.store import stock
from coach.store.learners import learner_tx
from tests.shell.conftest import T0, make_learner

TG = 1001  # make_learner's tg_user_id


def clock() -> Iterator[datetime]:
    """Instants a minute apart: serve_next takes a row whose sent_at equals tx.now as written in its own transaction."""
    return (T0 + timedelta(minutes=m) for m in count(1))


def ids(content: Content, level: Level) -> list[str]:
    return [theme.id for theme in content.tmap.at(level)]


def edit(nb: Notebook, theme_id: str, **fields: Any) -> Notebook:
    return with_progress(nb, replace(nb.progress[theme_id], **fields))


def passed(nb: Notebook, theme_id: str) -> Notebook:
    return with_progress(nb, start_reviews(replace(nb.progress[theme_id], counter=15), nb.day))


def after_the_set(nb: Notebook, **today: Any) -> Notebook:
    """nb on day 10, the first theme's week over, its 3 planned questions answered."""
    day = DayState(main_slots=3, served_main=3, answered=3, **today)
    return replace(nb, day=10, first_theme_ends_on=None, today=day)


def datas(out: Out) -> list[str]:
    assert isinstance(out, Send)
    return [button.data for row in out.screen.rows for button in row]


def asked(outs: list[Out]) -> int:
    """The serial of the one question among outs."""
    (serial,) = [o.sent_serial for o in outs if isinstance(o, Send) and o.sent_serial is not None]
    return serial


def option(sent: stock.SentExercise, right: bool) -> int:
    return next(i for i, o in enumerate(sent.exercise.options) if o.right is right)


def ack(methods: list[Any]) -> str | None:
    (answered,) = [m for m in methods if isinstance(m, AnswerCallbackQuery)]
    return answered.text


async def act(pool, contents, now: datetime, flow, *args: Any):
    """One learner action in its own transaction: (outs, tx)."""
    async with learner_tx(pool, contents, TG, now) as tx:
        assert tx is not None
        outs = await flow(tx, now, *args)
    return outs, tx


async def question(pool, contents, serial: int) -> stock.SentExercise:
    async with learner_tx(pool, contents, TG, T0) as tx:
        sent = await stock.get_sent(tx, serial)
    assert sent is not None
    return sent


async def answer(pool, contents, now: datetime, serial: int, right: bool):
    sent = await question(pool, contents, serial)
    return await act(pool, contents, now, daily.answer, serial, option(sent, right), 900 + serial)


async def hide_theme(pool, theme_id: str) -> None:
    """Empties the stock of theme_id."""
    async with pool.connection() as conn:
        await conn.execute("update coach.exercise set status = 'hidden' where theme_id = %s", (theme_id,))


async def events(pool, kind: str) -> list[dict[str, Any]]:
    async with pool.connection() as conn:
        cur = await conn.execute("select data from coach.event where kind = %s order by id", (kind,))
        return [row["data"] for row in await cur.fetchall()]


async def calls(pool, name: str) -> list[dict[str, Any]]:
    async with pool.connection() as conn:
        cur = await conn.execute("select args from coach.engine_call where name = %s order by seq", (name,))
        return [row["args"] for row in await cur.fetchall()]


@pytest.mark.parametrize("extras_owed", [False, True])
async def test_one_more_before_the_set_and_its_extras_are_done_does_what_next_does(
    pool, content, contents, extras_owed
):
    nb = new_notebook(Level.B1, content.tmap)
    if extras_owed:
        nb = after_the_set(nb, extras_theme=ids(content, Level.B1)[0], extras_left=2, extras_deferred=True)
    await make_learner(pool, content, nb=nb)
    outs, tx = await act(pool, contents, T0, controls.one_more)
    sent = await question(pool, contents, asked(outs))
    assert sent.purpose == (Purpose.EXTRA if extras_owed else Purpose.MAIN)  # never ONE_MORE mid-set
    assert tx.nb.today.one_more_used == 0


async def test_one_more_after_the_set_serves_the_overdue_review_then_an_active_theme(pool, content, contents):
    b1, a2 = ids(content, Level.B1), ids(content, Level.A2)
    nb = edit(new_notebook(Level.B1, content.tmap), b1[0], main_answers=4, counter=4)
    nb = edit(nb, a2[0], state=ThemeState.PASSED_REPEATING, review_due=8, last_review_on=5)  # overdue on day 10
    await make_learner(pool, content, nb=after_the_set(nb))
    now = clock()
    tapped = next(now)
    outs, _ = await act(pool, contents, tapped, controls.one_more)
    review = await question(pool, contents, asked(outs))
    assert (review.purpose, review.exercise.theme_id) == (Purpose.REVIEW, a2[0])  # §12: overdue reviews first
    doubled, _ = await act(pool, contents, tapped + timedelta(seconds=10), controls.one_more)
    assert doubled == [Toast(texts_ru.TOAST_ONE_MOMENT)]  # a doubled tap reserves nothing
    await answer(pool, contents, next(now), review.serial, right=True)
    outs, tx = await act(pool, contents, next(now), controls.one_more)
    more = await question(pool, contents, asked(outs))
    assert (more.purpose, more.exercise.theme_id) == (Purpose.ONE_MORE, b1[0])
    assert tx.nb.today.one_more_used == 1


@pytest.mark.parametrize(
    "used, main_answers, toast",
    [(RULES.one_more_max, 4, "TOAST_ONE_MORE_LIMIT"), (0, 0, "TOAST_NOTHING_MORE")],  # §12: up to 10 a day
)
async def test_one_more_refused_says_why(pool, content, contents, used, main_answers, toast):
    nb = edit(new_notebook(Level.B1, content.tmap), ids(content, Level.B1)[0], main_answers=main_answers)
    await make_learner(pool, content, nb=after_the_set(nb, one_more_used=used))
    outs, tx = await act(pool, contents, T0, controls.one_more)
    assert outs == [Toast(getattr(texts_ru, toast))]
    assert tx.nb.today.open is None


async def test_one_more_on_an_empty_stock_skips_that_theme_and_serves_another(pool, content, contents):
    # Review Focus "The stock runs out": the same theme is not asked again that day
    b1 = ids(content, Level.B1)
    nb = edit(new_notebook(Level.B1, content.tmap), b1[0], main_answers=3)
    nb = after_the_set(edit(nb, b1[1], state=ThemeState.ACTIVE, started_on=5, main_answers=3))
    empty = one_more(nb, content.tmap)[1].theme_id  # the theme the engine asks first
    (other,) = {b1[0], b1[1]} - {empty}
    await make_learner(pool, content, nb=nb)
    await hide_theme(pool, empty)
    outs, tx = await act(pool, contents, T0, controls.one_more)
    assert (await question(pool, contents, asked(outs))).exercise.theme_id == other  # retry=True
    assert empty in tx.nb.today.unservable


async def test_too_hard_twice_gives_one_offer(pool, content, contents):
    await make_learner(pool, content)
    now = clock()
    (offer,), tx = await act(pool, contents, next(now), controls.too_hard)
    assert set(datas(offer)) == {Down(v=1).pack(), Down(v=0).pack()}
    assert offer.marks == {"offer_day": 1} and tx.nb.move_down_offered
    again, _ = await act(pool, contents, next(now), controls.too_hard)
    assert again == [Toast(texts_ru.TOAST_OLD_BUTTON)]  # Task 5 refuses the second tap
    assert len(await events(pool, "too_hard")) == 1


def down_offered(content: Content, *, a2_done: bool = False) -> Notebook:
    nb = replace(new_notebook(Level.B1, content.tmap), move_down_offered=True)
    for theme_id in ids(content, Level.A2) if a2_done else []:
        nb = edit(nb, theme_id, state=ThemeState.CHECKED)
    return nb


async def test_accepting_the_move_down(pool, content, contents):
    await make_learner(pool, content, nb=down_offered(content))
    async with learner_tx(pool, contents, TG, T0) as tx:
        outs = await controls.move_down(tx, T0, True)
        moved = cards.effect_screen(tx, LevelChanged(Level.B1, Level.A2), cause="move_down")
    assert outs == [Send(moved)]
    assert (tx.nb.level, tx.nb.move_down_offered) == (Level.A2, False)
    again, _ = await act(pool, contents, T0 + timedelta(minutes=1), controls.move_down, True)
    assert again == [Toast(texts_ru.TOAST_OLD_BUTTON)]


async def test_staying_quiets_the_down_counter(pool, content, contents):
    nb = down_offered(content)
    await make_learner(pool, content, nb=replace(nb, counters=replace(nb.counters, down=11)))
    outs, tx = await act(pool, contents, T0, controls.move_down, False)
    assert outs == [Toast(texts_ru.TOAST_STAY_LEVEL.format(level="B1"))]
    assert (tx.nb.level, tx.nb.move_down_offered) == (Level.B1, False)
    assert (tx.nb.counters.down, tx.nb.counters.down_quiet_until) == (0, 1 + RULES.quiet_days)  # §13 "Stay"


async def test_accepting_into_a_finished_level_says_so(pool, content, contents):
    await make_learner(pool, content, nb=down_offered(content, a2_done=True))
    outs, tx = await act(pool, contents, T0, controls.move_down, True)
    assert outs == [Send(Screen(texts_ru.MOVE_DOWN_LEVEL_DONE.format(below="A2", level="B1")))]
    assert (tx.nb.level, tx.nb.move_down_offered) == (Level.B1, False)


async def test_too_easy_then_a_check_of_five_with_three_right_moves_him_up(pool, content, contents):
    await make_learner(pool, content)
    now = clock()
    (offer,), tx = await act(pool, contents, next(now), controls.too_easy)
    assert set(datas(offer)) == {Up(v=1).pack(), Up(v=0).pack()} and tx.nb.level_up_check == LevelUpCheck()
    assert len(await events(pool, "too_easy")) == 1  # §19: how often "Too easy" is tapped
    outs, _ = await act(pool, contents, next(now), controls.level_up, True)
    for right in (False, False, True, True):
        assert (await question(pool, contents, asked(outs))).purpose == Purpose.LEVEL_UP_CHECK
        await answer(pool, contents, next(now), asked(outs), right)
        outs, tx = await act(pool, contents, next(now), daily.serve_next)  # the next question has no sent row yet
    assert (tx.nb.level, tx.nb.level_up_check) == (Level.B1, LevelUpCheck(asked=4, right=2))
    sent, last = await question(pool, contents, asked(outs)), next(now)
    async with learner_tx(pool, contents, TG, last) as tx:
        outs = await daily.answer(tx, last, sent.serial, option(sent, True), 999)
        by_check = cards.effect_screen(tx, LevelChanged(Level.B1, Level.B2), cause="check_passed")
        by_finishing = cards.effect_screen(tx, LevelChanged(Level.B1, Level.B2), cause="level_finished")
    assert (tx.nb.level, tx.nb.level_up_check) == (Level.B2, None)  # §13: three right of five
    assert Send(by_check) in outs and Send(by_finishing) not in outs
    assert await calls(pool, "answer_level_up_offer") == [{"accept": True}]  # logged with its arguments for replay


async def test_declining_the_check_quiets_the_up_counter(pool, content, contents):
    nb = new_notebook(Level.B1, content.tmap)
    nb = replace(nb, level_up_check=LevelUpCheck(), counters=replace(nb.counters, up=22))
    await make_learner(pool, content, nb=nb)
    outs, tx = await act(pool, contents, T0, controls.level_up, False)
    assert outs == [Toast(texts_ru.TOAST_CHECK_LATER)] and tx.nb.level_up_check is None
    assert (tx.nb.counters.up, tx.nb.counters.up_quiet_until) == (0, 1 + RULES.quiet_days)  # §13
    again, _ = await act(pool, contents, T0 + timedelta(minutes=1), controls.level_up, False)
    assert again == [Toast(texts_ru.TOAST_OLD_BUTTON)]


async def test_taking_the_check_while_a_question_is_open_keeps_the_offer(pool, content, contents):
    offered = replace(new_notebook(Level.B1, content.tmap), level_up_check=LevelUpCheck())
    nb, req = next_request(offered, content.tmap)  # today's first question is open
    await make_learner(pool, content, nb=nb)
    outs, tx = await act(pool, contents, T0, controls.level_up, True)
    assert outs == [Toast(texts_ru.TOAST_ANSWER_OPEN_FIRST)]  # refused, not declined
    assert tx.nb.level_up_check == LevelUpCheck() and tx.nb.today.open.serial == req.serial


async def test_taking_the_check_with_nothing_to_ask_ends_it(pool, content, contents):
    nb = replace(new_notebook(Level.B1, content.tmap), level_up_check=LevelUpCheck())
    for theme_id in ids(content, Level.B2):
        nb = edit(nb, theme_id, main_answers=1)  # practised, so no B2 theme is unseen
    await make_learner(pool, content, nb=nb)
    outs, tx = await act(pool, contents, T0, controls.level_up, True)
    assert outs == [Send(Screen(texts_ru.LEVEL_UP_NOTHING_TO_ASK.format(level="B2")))]  # the engine declined
    assert tx.nb.level_up_check is None and tx.nb.counters.up_quiet_until == 1 + RULES.quiet_days


async def test_an_empty_stock_on_the_first_check_question_keeps_the_offer(pool, content, contents):
    b2 = ids(content, Level.B2)
    await make_learner(pool, content, nb=replace(new_notebook(Level.B1, content.tmap), level_up_check=LevelUpCheck()))
    await hide_theme(pool, b2[0])  # the check asks the first unseen B2 theme first
    now = clock()
    outs, tx = await act(pool, contents, next(now), controls.level_up, True)
    assert outs == [Toast(texts_ru.TOAST_NO_STOCK)]
    assert (tx.nb.level_up_check, tx.nb.today.open) == (LevelUpCheck(), None)  # retry=False; ended unused
    assert b2[0] in tx.nb.today.unservable
    outs, _ = await act(pool, contents, next(now), controls.level_up, True)
    assert (await question(pool, contents, asked(outs))).exercise.theme_id == b2[1]  # Task 4: another theme


async def test_taking_the_check_when_no_unseen_theme_can_be_served_today(pool, content, contents):
    nb = replace(new_notebook(Level.B1, content.tmap), level_up_check=LevelUpCheck())
    nb = replace(nb, today=replace(nb.today, unservable=frozenset(ids(content, Level.B2))))
    await make_learner(pool, content, nb=nb)
    outs, tx = await act(pool, contents, T0, controls.level_up, True)
    assert outs == [Toast(texts_ru.TOAST_NO_STOCK)]  # Task 4: refused, not declined; nothing is open
    assert (tx.nb.level_up_check, tx.nb.today.open) == (LevelUpCheck(), None)


async def test_a_test_out_walked_five_of_five_passes_the_theme(pool, content, contents):
    theme = ids(content, Level.B1)[1]
    await make_learner(pool, content)
    now = clock()
    later, _ = await act(pool, contents, next(now), controls.test_out, theme, False)
    assert later == [Toast(texts_ru.TOAST_TEST_OUT_LATER)]
    outs, _ = await act(pool, contents, next(now), controls.test_out, theme, True)
    for n in range(5):
        if n:
            outs, _ = await act(pool, contents, next(now), daily.serve_next)
        sent = await question(pool, contents, asked(outs))
        assert (sent.purpose, sent.exercise.theme_id) == (Purpose.TEST_OUT, theme)
        outs, tx = await answer(pool, contents, next(now), sent.serial, right=True)
    assert tx.nb.progress[theme].state == ThemeState.PASSED_REPEATING  # §11: 5 of 5, no 5-day minimum
    assert PassChoice(th=theme, v=1).pack() in [d for o in outs if isinstance(o, Send) for d in datas(o)]
    assert await calls(pool, "start_test_out") == [{"theme_id": theme}]  # logged with its arguments for replay


async def test_a_test_out_failed_at_the_second_question_is_used_up(pool, content, contents):
    theme = ids(content, Level.B1)[1]
    await make_learner(pool, content)
    now = clock()
    outs, _ = await act(pool, contents, next(now), controls.test_out, theme, True)
    await answer(pool, contents, next(now), asked(outs), right=True)
    outs, _ = await act(pool, contents, next(now), daily.serve_next)
    _, tx = await answer(pool, contents, next(now), asked(outs), right=False)
    assert (tx.nb.test_out, tx.nb.today.open) == (None, None)  # §11: it stops at the first miss
    assert tx.nb.progress[theme].state == ThemeState.IN_PLAN and tx.nb.progress[theme].test_out_used
    outs, _ = await act(pool, contents, next(now), daily.serve_next)
    assert (await question(pool, contents, asked(outs))).purpose == Purpose.MAIN  # the planned set again
    for theme_id in (theme, "no-such-theme"):  # one attempt per theme; a theme the map lost
        again, _ = await act(pool, contents, next(now), controls.test_out, theme_id, True)
        assert again == [Toast(texts_ru.TOAST_OLD_BUTTON)]


async def test_an_empty_stock_on_a_test_out_start_gives_the_attempt_back(pool, content, contents):
    theme = ids(content, Level.B1)[1]
    await make_learner(pool, content)
    await hide_theme(pool, theme)
    outs, tx = await act(pool, contents, T0, controls.test_out, theme, True)
    assert outs == [Toast(texts_ru.TOAST_NO_STOCK)]
    assert (tx.nb.test_out, tx.nb.today.open, tx.nb.progress[theme].test_out_used) == (None, None, False)
    assert f"test-out:{theme}" in tx.nb.today.unservable


async def test_repeat_then_a_second_tap_is_refused(pool, content, contents):
    theme = ids(content, Level.B1)[2]
    await make_learner(pool, content, nb=passed(new_notebook(Level.B1, content.tmap), theme))
    outs, tx = await act(pool, contents, T0, controls.pass_choice, theme, True)
    assert outs == [Toast(texts_ru.TOAST_REPEAT_KEPT)] and tx.nb.progress[theme].repeat_chosen
    again, tx = await act(pool, contents, T0 + timedelta(minutes=1), controls.pass_choice, theme, False)
    assert again == [Toast(texts_ru.TOAST_OLD_BUTTON)]  # Task 5: once per pass
    assert tx.nb.progress[theme].state == ThemeState.PASSED_REPEATING
    assert await events(pool, "pass_choice") == [{"theme_id": theme, "repeat": True}]  # §19 Repeat versus Drop


async def test_drop_ends_the_reviews(pool, content, contents):
    theme = ids(content, Level.B1)[2]
    await make_learner(pool, content, nb=passed(new_notebook(Level.B1, content.tmap), theme))
    outs, tx = await act(pool, contents, T0, controls.pass_choice, theme, False)
    assert outs == [Toast(texts_ru.TOAST_DROPPED)]
    assert (tx.nb.progress[theme].state, tx.nb.progress[theme].review_due) == (ThemeState.PASSED_DROPPED, None)
    unknown, _ = await act(pool, contents, T0 + timedelta(minutes=1), controls.pass_choice, "no-such-theme", True)
    assert unknown == [Toast(texts_ru.TOAST_OLD_BUTTON)]


async def test_more_through_the_bot(harness):
    nb = edit(new_notebook(Level.B1, harness.content.tmap), ids(harness.content, Level.B1)[0], main_answers=4)
    await make_learner(harness.pool, harness.content, nb=after_the_set(nb))
    await harness.tap(TG, More().pack(), message_id=1)
    assert Ans(s=1, o=9).pack() in harness.last(TG).buttons  # the one-more question, serial 1


async def test_hard_then_stay_through_the_bot(harness):
    await make_learner(harness.pool, harness.content)
    await harness.tap(TG, Hard().pack(), message_id=1)
    offer = harness.last(TG)
    assert set(offer.buttons) == {Down(v=1).pack(), Down(v=0).pack()}
    methods = await harness.tap(TG, Down(v=0).pack(), message_id=offer.message_id)
    assert ack(methods) == texts_ru.TOAST_STAY_LEVEL.format(level="B1")


async def test_easy_then_not_now_through_the_bot(harness):
    await make_learner(harness.pool, harness.content)
    await harness.tap(TG, Easy().pack(), message_id=1)
    offer = harness.last(TG)
    assert set(offer.buttons) == {Up(v=1).pack(), Up(v=0).pack()}
    methods = await harness.tap(TG, Up(v=0).pack(), message_id=offer.message_id)
    assert ack(methods) == texts_ru.TOAST_CHECK_LATER


async def test_test_out_through_the_bot(harness):
    await make_learner(harness.pool, harness.content)
    await harness.tap(TG, TestOutData(th=ids(harness.content, Level.B1)[1], v=1).pack(), message_id=1)
    assert Ans(s=1, o=9).pack() in harness.last(TG).buttons


async def test_pass_choice_through_the_bot(harness):
    theme = ids(harness.content, Level.B1)[2]
    await make_learner(harness.pool, harness.content, nb=passed(new_notebook(Level.B1, harness.content.tmap), theme))
    methods = await harness.tap(TG, PassChoice(th=theme, v=0).pack(), message_id=1)
    assert ack(methods) == texts_ru.TOAST_DROPPED


async def test_a_control_from_a_learner_mid_onboarding_is_an_old_button(harness):
    await make_learner(harness.pool, harness.content, onboarding_step="questions")
    methods = await harness.tap(TG, Hard().pack(), message_id=1)
    assert ack(methods) == texts_ru.TOAST_OLD_BUTTON
    assert not [m for m in methods if isinstance(m, SendMessage)]
