import psycopg
import pytest

from coach.engine import placement as P
from coach.engine.levels import Level
from coach.engine.notebook import Outcome
from coach.store import placement_runs
from coach.store.content import placement_pool
from coach.store.learners import learner_tx
from coach.store.placement_runs import Run
from tests.shell.conftest import T0, make_learner


async def test_a_run_is_stored_through_the_codec_and_read_back(pool, contents, content):
    await make_learner(pool, content)
    async with pool.connection() as conn:
        items = [q.item for q in await placement_pool(conn)]
    pl = P.start(None)
    first = P.next_item(pl, items)
    assert first is not None
    pl = P.record(pl, first, Outcome.RIGHT)
    second = P.next_item(pl, items)
    assert second is not None
    pl = P.record(pl, second, Outcome.WRONG, "some-tag")
    third = P.next_item(pl, items)
    assert third is not None
    async with learner_tx(pool, contents, 1001, T0) as tx:
        made = await placement_runs.create(tx, "retake", pl)
        await placement_runs.save(tx, made.id, pl, third.id)
    async with learner_tx(pool, contents, 1001, T0) as tx:
        run = await placement_runs.open_run(tx)
        seen = await placement_runs.seen_items(tx)
        await placement_runs.finish(tx, made.id, Level.B1)
        closed = await placement_runs.open_run(tx)
    assert made == Run(made.id, "retake", pl, None, T0, None, None)
    assert run == Run(made.id, "retake", pl, third.id, T0, None, None)
    assert type(run.pl.answers[1].outcome) is Outcome and type(run.pl.answers[1].item.level) is Level
    assert seen == {first.id, second.id, third.id}
    assert closed is None
    async with pool.connection() as conn:
        row = await (await conn.execute("select finished_at, result_level from coach.placement_run")).fetchone()
    assert row == {"finished_at": T0, "result_level": 3}


async def test_a_dropped_run_ends_without_a_level_and_what_it_asked_stays_known(pool, contents, content):
    await make_learner(pool, content)
    async with learner_tx(pool, contents, 1001, T0) as tx:
        first = await placement_runs.create(tx, "retake", P.start(None))
        await placement_runs.save(tx, first.id, first.pl, "some-item")
        await placement_runs.drop(tx, first.id)
        assert await placement_runs.open_run(tx) is await placement_runs.ended(tx, first.id) is None
        second = await placement_runs.create(tx, "retake", P.start(None))
        assert await placement_runs.seen_items(tx) == {"some-item"}
        await placement_runs.finish(tx, second.id, Level.B1)
        await placement_runs.drop(tx, second.id)  # it is over: nothing is left to drop
        assert (await placement_runs.ended(tx, second.id)).result_level is Level.B1


async def test_a_learner_has_at_most_one_open_run(pool, contents, content):
    await make_learner(pool, content)
    with pytest.raises(psycopg.errors.UniqueViolation):
        async with learner_tx(pool, contents, 1001, T0) as tx:
            await placement_runs.create(tx, "retake", P.start(None))
            await placement_runs.create(tx, "retake", P.start(None))
