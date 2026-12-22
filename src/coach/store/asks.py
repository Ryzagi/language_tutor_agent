"""Learners' questions to the coach (``coach.ask``): the wait for a learner's text, his question, how it ended, and how
many he has used on his day; and the tokens all questions of a UTC day have used."""

from datetime import datetime, timedelta

from coach.ai.api import Usage
from coach.store.db import Conn
from coach.store.learners import LearnerTx

ANSWERED, FAILED = "answered", "failed"  # how a question ends
WAIT = timedelta(minutes=30)  # how long the bot waits for his text
# A question still being answered counts as used, so that he cannot ask more by asking fast. One older than this was
# left by a process that died: no call takes as long.
IN_FLIGHT = timedelta(minutes=2)

_STOP = (
    "delete from coach.ask where learner_id = %s and state = 'waiting' and serial = coalesce(%s, serial) returning id"
)
_WAIT = "insert into coach.ask (learner_id, serial, exercise_id, opened_at) values (%s, %s, %s, %s)"
_WAITING = "select id, serial from coach.ask where learner_id = %s and state = 'waiting' and opened_at > %s"
_TAKE = "update coach.ask set state = 'asked', learner_day = %s, asked_at = %s, question = %s where id = %s"
_SETTLE = (
    "update coach.ask set state = %s, on_topic = %s, answer = %s, input_tokens = %s, output_tokens = %s where id = %s"
)
_USED = (
    "select count(*) as n from coach.ask where learner_id = %s and learner_day = %s"
    " and (state = 'answered' or (state = 'asked' and asked_at > %s))"
)
_FAILURES = (
    "select count(*) filter (where state = 'failed') as failed,"
    " count(*) filter (where state = 'asked' and asked_at > %s) as in_flight"
    " from coach.ask where learner_id = %s and learner_day = %s"
)
_DROP = "delete from coach.ask where id = %s"
_UNDELIVERED = "update coach.ask set state = 'failed' where id = %s"
_SPENT = "select coalesce(sum(input_tokens + output_tokens), 0) as n from coach.ai_spend where run = %s"
_LEFT_ASKED = "select count(*) as n from coach.ask where state = 'asked' and asked_at >= %s and asked_at < %s"


async def wait(tx: LearnerTx, serial: int, exercise_id: int) -> None:
    """Start waiting for his question about this exercise, in place of any wait of his."""
    await stop_waiting(tx)
    await tx.conn.execute(_WAIT, (tx.learner.id, serial, exercise_id, tx.now))


async def stop_waiting(tx: LearnerTx, serial: int | None = None) -> bool:
    """End his wait, only one about ``serial`` when it is given; whether there was one, run out or not."""
    return await (await tx.conn.execute(_STOP, (tx.learner.id, serial))).fetchone() is not None


async def waiting(tx: LearnerTx) -> tuple[int, int] | None:
    """The id and the serial of the wait that has not run out, or None."""
    row = await (await tx.conn.execute(_WAITING, (tx.learner.id, tx.now - WAIT))).fetchone()
    return None if row is None else (row["id"], row["serial"])


async def take(tx: LearnerTx, ask_id: int, day: int, question: str) -> None:
    """The wait ``ask_id`` is over: this is his question, asked on his day ``day``."""
    await tx.conn.execute(_TAKE, (day, tx.now, question, ask_id))


async def settle(
    tx: LearnerTx, ask_id: int, state: str, *, on_topic: bool | None = None, answer: str | None = None, usage: Usage
) -> None:
    """How the question ended, ``ANSWERED`` or ``FAILED``, and the tokens its call was counted as."""
    await tx.conn.execute(_SETTLE, (state, on_topic, answer, usage.input_tokens, usage.output_tokens, ask_id))


async def used(tx: LearnerTx, day: int) -> int:
    """The questions of his day ``day`` that count: answered, or being answered now."""
    row = await (await tx.conn.execute(_USED, (tx.learner.id, day, tx.now - IN_FLIGHT))).fetchone()
    assert row is not None, "a count returns one row"
    return int(row["n"])


async def failures(tx: LearnerTx, day: int) -> tuple[int, int]:
    """The questions of his day ``day`` that failed, and those being answered now, which may still fail."""
    row = await (await tx.conn.execute(_FAILURES, (tx.now - IN_FLIGHT, tx.learner.id, day))).fetchone()
    assert row is not None, "a count returns one row"
    return int(row["failed"]), int(row["in_flight"])


async def drop(tx: LearnerTx, ask_id: int) -> None:
    """Forget a question for which no call was made: it cost nothing, so it counts for nothing."""
    await tx.conn.execute(_DROP, (ask_id,))


async def undelivered(conn: Conn, ask_id: int) -> None:
    """The message that ended the question did not reach him: it failed, however it had ended."""
    await conn.execute(_UNDELIVERED, (ask_id,))


async def spent(conn: Conn, run: str) -> int:
    """The tokens, input and output, that ``coach.ai_spend`` holds for ``run``."""
    row = await (await conn.execute(_SPENT, (run,))).fetchone()
    assert row is not None, "a sum returns one row"
    return int(row["n"])


async def left_asked(conn: Conn, since: datetime, until: datetime) -> int:
    """How many questions asked from ``since`` until ``until`` never got an end."""
    row = await (await conn.execute(_LEFT_ASKED, (since, until))).fetchone()
    assert row is not None, "a count returns one row"
    return int(row["n"])
