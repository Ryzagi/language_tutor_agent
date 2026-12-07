"""Per-theme totals with no learner id (spec §19: first-answer accuracy; answers and days per passed theme)."""

from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

from coach.engine.levels import Level
from coach.engine.notebook import Answer, AnswerKind, Outcome, Purpose, ThemeState, progress_of, with_progress
from coach.engine.session import new_notebook, record_answer, start_test_out
from coach.flow import daily
from coach.store import stock
from coach.store.learners import learner_tx
from coach.store.stock import SentExercise
from tests.shell.conftest import T0, make_learner

MINUTE = timedelta(minutes=1)


async def serve(pool: Any, contents: Any, uid: int, at: datetime) -> SentExercise:
    async with learner_tx(pool, contents, uid, at) as tx:
        assert tx is not None
        await daily.serve_next(tx, at)
        assert tx.nb is not None and tx.nb.today.open is not None
        sent = await stock.get_sent(tx, tx.nb.today.open.serial)
    assert sent is not None
    return sent


async def answer(pool: Any, contents: Any, uid: int, sent: SentExercise, right: bool, at: datetime) -> None:
    option = next(i for i, o in enumerate(sent.exercise.options) if o.right is right)
    async with learner_tx(pool, contents, uid, at) as tx:
        assert tx is not None
        await daily.answer(tx, at, sent.serial, option, 1)


async def totals(pool: Any, theme_id: str) -> dict[str, Any] | None:
    async with pool.connection() as conn:
        return await (await conn.execute("select * from coach.theme_total where theme_id = %s", (theme_id,))).fetchone()


async def test_a_first_main_answer_counts_once_per_learner_and_theme(pool, content, contents):
    for uid in (1001, 1002):
        await make_learner(pool, content, tg_user_id=uid)
    first = await serve(pool, contents, 1001, T0)
    await answer(pool, contents, 1001, first, True, T0 + MINUTE)
    second = await serve(pool, contents, 1001, T0 + 2 * MINUTE)
    assert second.exercise.theme_id == first.exercise.theme_id
    await answer(pool, contents, 1001, second, True, T0 + 3 * MINUTE)  # his second main answer on it
    other = await serve(pool, contents, 1002, T0)
    await answer(pool, contents, 1002, other, False, T0 + MINUTE)
    assert await totals(pool, first.exercise.theme_id) == {
        "theme_id": first.exercise.theme_id,
        "first_answers": 2,
        "first_right": 1,
        "passes": 0,
        "answers_to_pass": 0,
        "days_to_pass": 0,
    }


async def test_a_pass_adds_his_main_answers_and_answer_days(pool, content, contents):
    nb = new_notebook(Level.B1, content.tmap)
    theme = nb.first_theme
    assert theme is not None
    p = replace(progress_of(nb, theme), counter=14, main_answers=20, answer_days=frozenset({2, 4, 6, 8}))
    await make_learner(pool, content, nb=with_progress(replace(nb, day=9), p))
    sent = await serve(pool, contents, 1001, T0)
    assert sent.exercise.theme_id == theme
    await answer(pool, contents, 1001, sent, True, T0 + MINUTE)  # 15/15 on a fifth answer day: passed (§11)
    assert await totals(pool, theme) == {
        "theme_id": theme,
        "first_answers": 0,  # 20 main answers before it: no first answer
        "first_right": 0,
        "passes": 1,
        "answers_to_pass": 21,  # main_answers after the passing answer
        "days_to_pass": 5,  # len(answer_days); not the 9 days since day 1
    }


async def test_a_pass_by_test_out_is_counted(pool, content, contents):
    nb = new_notebook(Level.B1, content.tmap)
    theme = next(t.id for t in content.tmap.at(Level.B1) if progress_of(nb, t.id).state is ThemeState.IN_PLAN)
    nb, req = start_test_out(nb, content.tmap, theme)
    assert req is not None
    for _ in range(4):
        nb, _ = record_answer(nb, content.tmap, Answer(theme, AnswerKind.TEST_OUT, Outcome.RIGHT))
    await make_learner(pool, content, nb=nb)
    sent = await serve(pool, contents, 1001, T0)  # the run's fifth question (Task 16, serve_next step 1a)
    assert sent.purpose is Purpose.TEST_OUT
    await answer(pool, contents, 1001, sent, True, T0 + MINUTE)
    row = await totals(pool, theme)
    assert row is not None and (row["passes"], row["answers_to_pass"], row["days_to_pass"]) == (1, 0, 0)
