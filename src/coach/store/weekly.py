"""What the weekly note reads of a learner's stored week, and who is due one. Nothing here writes."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from coach.store.db import Conn

WEEK = timedelta(days=7)
# The least time between two notes. Two Sunday evenings are over six days apart, and over five even when he moved
# between the two ends of the map meanwhile; one Sunday evening, followed around the map, never lasts two.
APART = timedelta(days=4)

# Who is due at ``now``: the evening is open in his zone, the note is on and not sent this week, he is through the
# start flow, neither blocked, quiet nor paused, he has a chat it can go to, and he answered a question in the last
# seven days. A zone Postgres or Python does not know is in no list, so it never fails the query.
DUE = f"""
select l.id
  from coach.learner l
  join coach.notebook n on n.learner_id = l.id
 where l.zone = any(%(evening_zones)s::text[])
   and l.weekly_note and (l.weekly_note_at is null or l.weekly_note_at <= %(now)s - interval '{APART.days} days')
   and l.onboarding_step = 'done' and l.blocked_at is null and not l.quiet and l.chat_id is not null
   and not coalesce((n.body ->> 'paused')::boolean, false)
   and exists (select 1 from coach.sent s
                where s.learner_id = l.id and s.answered_at > %(now)s - interval '{WEEK.days * 24} hours')
 order by l.id
"""
_ANSWERS = (
    "select answered_at as at, outcome = 'right' as is_right from coach.sent"
    " where learner_id = %s and answered_at > %s and answered_at <= %s"
)
_PASSED = (
    "select data ->> 'theme_id' as theme_id from coach.event"
    " where learner_id = %s and kind = 'theme_passed' and at > %s and at <= %s order by at, id"
)
_ANSWERED_ON = (
    "select s.serial from coach.sent s join coach.exercise e on e.id = s.exercise_id"
    " where s.learner_id = %s and e.theme_id = %s and s.answered_at is not null order by s.serial desc limit 1"
)


@dataclass(frozen=True)
class Answered:
    at: datetime
    right: bool


async def answers(conn: Conn, learner_id: int, since: datetime, until: datetime) -> list[Answered]:
    """His answers after ``since`` and up to ``until``, in no order; the level test's are not among them."""
    rows = await (await conn.execute(_ANSWERS, (learner_id, since, until))).fetchall()
    return [Answered(row["at"], bool(row["is_right"])) for row in rows]


async def passed_themes(conn: Conn, learner_id: int, since: datetime, until: datetime) -> Sequence[str]:
    """The ids of the themes he passed after ``since`` and up to ``until``, in the order he did, each once."""
    rows = await (await conn.execute(_PASSED, (learner_id, since, until))).fetchall()
    return list(dict.fromkeys(row["theme_id"] for row in rows))


async def answered_serial(conn: Conn, learner_id: int, theme_id: str) -> int | None:
    """The serial of the last question of this theme he answered, whose Rule button opens the theme's card; None when
    he answered none."""
    row = await (await conn.execute(_ANSWERED_ON, (learner_id, theme_id))).fetchone()
    return None if row is None else int(row["serial"])
