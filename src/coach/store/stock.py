"""The stock: ``reserve`` picks the exercise a learner is sent for an engine request and writes its ``coach.sent`` row,
the one row per exercise sent to him that records his answer, or that the question expired.

A sent row means seen: an exercise is never reserved twice for one learner, whether he answered it, it expired or it
is still open, and the database itself refuses a second row for one exercise.

An exercise written for an own topic (its interest is the topic's key) is served only on the turn of his own topic, and
only to a learner whose own topic now has that key: the built-in interests and that one key are all a reservation may
take, so one learner's topic never reaches another."""

from dataclasses import dataclass
from datetime import datetime

from psycopg.types.json import Jsonb

from coach.content.model import INTERESTS, Exercise
from coach.content.topics import topic_key
from coach.engine import codec
from coach.engine.notebook import ExerciseRequest, Outcome, Purpose
from coach.store.content import get_exercise
from coach.store.db import Pool
from coach.store.learners import Learner, LearnerTx
from coach.store.topics import CUSTOM

_GENERAL = "general"
_TURN_TAKING = frozenset({Purpose.MAIN, Purpose.EXTRA, Purpose.ONE_MORE})  # the purposes that move his interest turn

# The order is the soft preferences (contrast kept longest, prefer_tag given up first), then the interest rung (his
# interest for this turn, then general, then any other built-in one), then the lowest id. Only built-in interests are
# taken, and on his own topic's turn his topic's key too (own), which is then the turn's interest. No lock on exercise
# rows: learner_tx holds his row, which serialises his reservations, and other learners may share an exercise.
_PICK = """
select e.id
from coach.exercise e
where e.status = 'live'
  and e.lang = %(lang)s
  and e.theme_id = any(%(themes)s::text[])
  and (e.interest = any(%(built_in)s::text[]) or e.interest = %(own)s::text)
  and (%(family)s::text is null or %(family)s::text = any(e.families))
  and (%(avoid_kind)s::text is null or e.kind <> %(avoid_kind)s::text)
  and not exists (select 1 from coach.sent s where s.learner_id = %(learner)s and s.exercise_id = e.id)
  and not exists (select 1 from coach.report r where r.learner_id = %(learner)s and r.exercise_id = e.id)
order by
  e.contrast <> %(contrast)s,
  case when %(prefer_tag)s::text is not null and %(prefer_tag)s::text = any(e.tags) then 0 else 1 end,
  case when e.interest = %(turn)s then 0 when e.interest = 'general' then 1 else 2 end,
  e.id
limit 1
"""
_INSERT = (
    "insert into coach.sent (learner_id, serial, exercise_id, learner_day, purpose, request, sent_at)"
    " values (%s, %s, %s, %s, %s, %s, %s)"
)
_GET = (
    "select serial, exercise_id, purpose, request, learner_day, message_id, sent_at, answered_at, option_index, outcome,"
    " counter_before, counter_after, expired from coach.sent where learner_id = %s and serial = %s"
)
_ANSWER = (
    "update coach.sent set answered_at = %s, option_index = %s, outcome = %s, late = %s, counter_before = %s,"
    " counter_after = %s where learner_id = %s and serial = %s and answered_at is null and not expired returning serial"
)
_COUNTS = (
    "select count(*) filter (where s.learner_day = %(day)s) as today,"
    " count(*) filter (where s.learner_day = %(day)s and s.outcome = 'right') as today_right,"
    " count(*) as total, count(*) filter (where s.outcome = 'right') as total_right"
    " from coach.sent s join coach.exercise e on e.id = s.exercise_id"
    " where s.learner_id = %(learner)s and s.answered_at is not null and e.lang = %(lang)s"
)
_OPEN = "answered_at is null and not expired"
_EXPIRE_BEFORE = f"update coach.sent set expired = true where learner_id = %s and learner_day < %s and {_OPEN}"
_EXPIRE = f"update coach.sent set expired = true where learner_id = %s and serial = %s and {_OPEN}"
_MESSAGE_ID = "update coach.sent set message_id = %s where learner_id = %s and serial = %s"


@dataclass(frozen=True)
class SentExercise:
    serial: int
    exercise: Exercise  # as it was sent: a sent exercise is never changed in place
    purpose: Purpose
    request: ExerciseRequest
    learner_day: int
    message_id: int | None  # None until Telegram accepted the message
    sent_at: datetime
    answered_at: datetime | None
    option_index: int | None  # None for "I don't know"
    outcome: Outcome | None
    counter_before: int | None  # None when the answer moved no counter
    counter_after: int | None
    expired: bool


async def reserve(tx: LearnerTx, req: ExerciseRequest) -> SentExercise | None:
    """Pick one live exercise for ``req`` that he was never sent and never reported, and write its row under
    ``req.serial``; None when nothing fits. A main, extra or one-more reservation moves his interest turn on. On his own
    topic's turn his topic's exercises come first; on any other turn they are never taken."""
    nb = tx.nb
    assert nb is not None, "a learner is sent exercises only once he has a notebook"
    if req.purpose is Purpose.FOCUS:
        themes = [theme.id for theme in tx.content.tmap.themes.values() if theme.level <= nb.level]
    else:
        themes = [req.theme_id]
    turn, own = _turn(tx.learner)
    params = {
        "lang": tx.learner.lang,
        "themes": themes,
        "built_in": list(INTERESTS),
        "own": own,
        "family": req.family,
        "avoid_kind": req.avoid_kind,
        "learner": tx.learner.id,
        "contrast": req.contrast,
        "prefer_tag": req.prefer_tag,
        "turn": turn,
    }
    row = await (await tx.conn.execute(_PICK, params)).fetchone()
    if row is None:
        return None
    await tx.conn.execute(
        _INSERT,
        (
            tx.learner.id,
            req.serial,
            row["id"],
            nb.day,
            req.purpose.value,
            Jsonb(codec.request_to_json(req)),
            tx.now,
        ),
    )
    if req.purpose in _TURN_TAKING:
        tx.update(interest_cursor=tx.learner.interest_cursor + 1)
    return await get_sent(tx, req.serial)


async def get_sent(tx: LearnerTx, serial: int) -> SentExercise | None:
    """His row for this serial, with the exercise as it was sent; None when he has none."""
    row = await (await tx.conn.execute(_GET, (tx.learner.id, serial))).fetchone()
    if row is None:
        return None
    outcome = row["outcome"]
    return SentExercise(
        serial=row["serial"],
        exercise=await get_exercise(tx.conn, row["exercise_id"]),
        purpose=Purpose(row["purpose"]),
        request=codec.request_from_json(row["request"]),
        learner_day=row["learner_day"],
        message_id=row["message_id"],
        sent_at=row["sent_at"],
        answered_at=row["answered_at"],
        option_index=row["option_index"],
        outcome=None if outcome is None else Outcome(outcome),
        counter_before=row["counter_before"],
        counter_after=row["counter_after"],
        expired=row["expired"],
    )


@dataclass(frozen=True)
class AnswerCounts:
    """How many exercises he has answered and how many of those right: the ones served on one learner-day, and all."""

    today: int
    today_right: int
    total: int
    total_right: int


async def answer_counts(tx: LearnerTx, learner_day: int, lang: str) -> AnswerCounts:
    """His answers in the course of ``lang`` so far, with those to the questions of ``learner_day`` counted apart. "I don't know" is an answer
    that is not right; a placement test's answers are not exercises and are not counted."""
    row = await (
        await tx.conn.execute(_COUNTS, {"day": learner_day, "learner": tx.learner.id, "lang": lang})
    ).fetchone()
    assert row is not None, "an aggregate always gives one row"
    return AnswerCounts(row["today"], row["today_right"], row["total"], row["total_right"])


async def mark_answered(
    tx: LearnerTx,
    serial: int,
    option_index: int | None,
    outcome: Outcome,
    late: bool,
    counter_before: int | None,
    counter_after: int | None,
) -> bool:
    """Record his answer; true only for the call that answered the row, false when it was answered already or is
    expired. The one conditional update absorbs doubled, redelivered and concurrent taps."""
    params = (tx.now, option_index, outcome.value, late, counter_before, counter_after, tx.learner.id, serial)
    return await (await tx.conn.execute(_ANSWER, params)).fetchone() is not None


async def expire_before(tx: LearnerTx, learner_day: int) -> None:
    """Expire his unanswered rows sent before this learner-day."""
    await tx.conn.execute(_EXPIRE_BEFORE, (tx.learner.id, learner_day))


async def mark_expired(tx: LearnerTx, serial: int) -> None:
    """Expire his row for this serial, unless it is answered."""
    await tx.conn.execute(_EXPIRE, (tx.learner.id, serial))


async def set_message_id(pool: Pool, learner_id: int, serial: int, message_id: int) -> None:
    """Store the id of the message Telegram accepted for this row, in its own short transaction; a newer message id
    replaces an older one."""
    async with pool.connection() as conn:
        await conn.execute(_MESSAGE_ID, (message_id, learner_id, serial))


def _turn(learner: Learner) -> tuple[str, str | None]:
    """His interest for this turn, and his own topic's key when this is his own topic's turn (None on any other). On
    that turn the key is the turn's interest too, so his topic's exercises come before general ones. No interest, his
    own topic's turn while his topic has no key, or an interest the coach does not know is general."""
    interests = learner.interests
    if not interests:
        return _GENERAL, None
    interest = interests[learner.interest_cursor % len(interests)]
    if interest in INTERESTS:
        return interest, None
    key = topic_key(learner.custom_interest) if interest == CUSTOM else None
    return (key, key) if key is not None else (_GENERAL, None)
