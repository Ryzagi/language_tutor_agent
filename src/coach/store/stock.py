"""The stock: ``reserve`` picks the exercise a learner is sent for an engine request and writes its ``coach.sent`` row,
the row that records his answer to it, or that the question expired.

A sent row means seen: as long as a request finds an exercise he was never sent, he gets no other. Once a theme he is
practising or repeating has none left, the exercises he did not get right the last time come back after
``repeat_missed_after_days``, and after those the ones he did after ``repeat_right_after_days``, the longest ago first:
most themes hold 26 exercises, and a learner who had them all could otherwise never pass (2026-12-26). A check, a
test-out or a focus question asks what he knows, so it never takes a repeat.

An exercise with tiles (``coach.content.tiles``) is either picked from options or built from its words: he builds once he
has some practice in its theme, and in a review. Which of the two a question is, and what he has built so far, stands in
``built`` of its row. Every second sentence he builds, where it has a recording, he hears in place of reading what it says
in Russian: ``heard`` of its row. Once he could not listen, no other is one to hear that day.

An exercise with a recording comes before one without, whatever their interests, so new exercises wait until they are
recorded or the recorded ones of the theme are used up (founder, 2026-12-27). A learner who turned the recordings off is
picked for without this, and an own topic's exercises, which never have one, do not wait on its turn.

An exercise written for an own topic (its interest is the topic's key) is served only on the turn of his own topic, and
only to a learner whose own topic now has that key: the built-in interests and that one key are all a reservation may
take, so one learner's topic never reaches another.

An exercise that his level test asked him (``coach.store.topic_questions``) is never picked: he has seen it.

Where the names of games are hidden (``coach.content.names``), an exercise that uses one is not picked, and the games are
one topic: whoever chose any of them gets the exercises of all, on one turn."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from psycopg.types.json import Jsonb

from coach.content.model import GAMES, GAMES_TOPIC, INTERESTS, Exercise
from coach.content.tiles import Built, judge
from coach.content.topics import topic_key
from coach.engine import codec
from coach.engine.levels import Level
from coach.engine.notebook import ExerciseRequest, Notebook, Outcome, Purpose, progress_of
from coach.engine.plan import on_first_day
from coach.engine.rules import RULES
from coach.store.content import exercise_of, get_exercise
from coach.store.db import Pool
from coach.store.learners import LearnerTx
from coach.store.placement_runs import ASKED
from coach.store.topics import CUSTOM

GENERAL = "general"  # the interest in a bit of everything
_TURN_TAKING = frozenset({Purpose.MAIN, Purpose.EXTRA, Purpose.ONE_MORE})  # the purposes that move his interest turn
_REPEATING = _TURN_TAKING | {Purpose.REVIEW}  # the purposes that may take an exercise he was sent before
# ``LearnerTx.hides`` in the database, with the parameters of ``LearnerTx.hidden``.
SHOWN = "(%(names)s::text is null or e.interest = any(%(nameless)s::text[]) or e.body::text !~ %(names)s::text)"

# An exercise he was never sent comes first (``last`` is his latest row for one he was), then the repeats as the module's
# docstring orders them. Among the new ones the order is the soft preferences (contrast kept longest, prefer_tag given
# up first), then those with a recording (sound), then the interest rung, then the lowest id. When an exercise of his interests is due (``_due``) the rung is his interest for this turn, another of his,
# general, any other built-in one; when it is not, general comes before his. Only built-in interests are
# taken, and on his own topic's turn his topic's key too (own), which is then the turn's interest. No lock on exercise
# rows: learner_tx holds his row, which serialises his reservations, and other learners may share an exercise.
_IN_ORDER = f"""
select e.id, e.interest, e.body -> 'tiles' is not null as tiles, e.body -> 'audio' is not null as audio,
  e.body -> 'asked' is not null as asked
from coach.exercise e
left join lateral (
  select s.learner_day, s.outcome is not distinct from 'right' as was_right
  from coach.sent s
  where s.learner_id = %(learner)s and s.exercise_id = e.id
  order by s.serial desc
  limit 1
) last on true
where e.status = 'live'
  and e.lang = %(lang)s
  and e.theme_id = any(%(themes)s::text[])
  and (e.interest = any(%(built_in)s::text[]) or e.interest = %(own)s::text)
  and (%(family)s::text is null or %(family)s::text = any(e.families))
  and (%(avoid_kind)s::text is null or e.kind <> %(avoid_kind)s::text)
  and (last.learner_day is null or %(repeats)s and last.learner_day <= %(day)s - case when last.was_right
    then %(right_after)s else %(missed_after)s end)
  and not exists (select 1 from coach.report r where r.learner_id = %(learner)s and r.exercise_id = e.id)
  and e.id <> all({ASKED})
order by
  last.learner_day is not null,
  last.was_right,
  last.learner_day,
  e.contrast <> %(contrast)s,
  case when %(prefer_tag)s::text is not null and %(prefer_tag)s::text = any(e.tags) then 0 else 1 end,
  %(sound)s and e.body -> 'audio' is null and e.interest is distinct from %(own)s::text,
  case when e.interest = 'general' and 'general' <> all(%(turn)s::text[]) then case when %(due)s then 2 else 0 end
    when e.interest = any(%(turn)s::text[]) then 1 when e.interest = any(%(his)s::text[]) then case when %(due)s then 1.5 else 2 end
    else 3 end,
  e.id
"""
_PICK = f"{_IN_ORDER}limit 1"
# Where names are hidden, the first in that order that holds none. They are looked for in one exercise after another
# until then, and not in all: a focus question may come from thousands, and the pattern takes its time (``offset 0``
# keeps Postgres from looking at all of them first).
_PICK_NAMELESS = (
    f"select o.id, o.interest, o.tiles, o.audio, o.asked from ({_IN_ORDER}offset 0) o"
    f" where (select {SHOWN} from coach.exercise e where e.id = o.id) limit 1"
)
# In one theme: how many live exercises of his interests he was not sent, how many he was, and how many of any interest.
_SHARE = f"""
select (
    select count(*) from coach.exercise e
    where e.status = 'live' and e.lang = %(lang)s and e.theme_id = %(theme)s and e.interest = any(%(his)s::text[])
      and not exists (select 1 from coach.sent s where s.learner_id = %(learner)s and s.exercise_id = e.id)
      and e.id <> all({ASKED})
      and {SHOWN}
  ) as left_of_his,
  count(*) filter (where e.interest = any(%(his)s::text[])) as sent_of_his,
  count(*) as sent
from coach.sent s join coach.exercise e on e.id = s.exercise_id
where s.learner_id = %(learner)s and e.lang = %(lang)s and e.theme_id = %(theme)s
"""
_INSERT = (
    "insert into coach.sent (learner_id, serial, exercise_id, learner_day, purpose, request, sent_at, built, heard)"
    " values (%s, %s, %s, %s, %s, %s, %s, %s::smallint[], %s)"
)
# Whether the last sentence he was to build was one to read, and whether he could not listen today.
_HEARING = """
select (
    select s.heard is null from coach.sent s
    where s.learner_id = %(learner)s and s.built is not null
    order by s.serial desc limit 1
  ) as read_last,
  exists (
    select 1 from coach.sent s where s.learner_id = %(learner)s and s.learner_day = %(day)s and s.heard = false
  ) as cannot
"""
_GET = (
    "select serial, exercise_id, purpose, request, learner_day, message_id, sent_at, answered_at, option_index, outcome,"
    " counter_before, counter_after, expired, built, heard, exists (select 1 from coach.sent b where b.learner_id = s.learner_id"
    " and b.exercise_id = s.exercise_id and b.serial < s.serial) as repeated"
    " from coach.sent s where learner_id = %s and serial = %s"
)
_ANSWER = (
    "update coach.sent set answered_at = %s, option_index = %s, outcome = %s, late = %s, counter_before = %s,"
    " counter_after = %s where learner_id = %s and serial = %s and answered_at is null and not expired returning serial"
)
# A tap on a word: it goes to the end of what he built, unless it is there already or the question is no longer his to
# build. -1 takes the last one back, and -2 says that he cannot listen: the question then shows what it asks in Russian,
# and one he answers by an option shows its sentence openly.
_PLACE = """
update coach.sent s set heard = case when %(tile)s = -2 and s.heard then false else s.heard end,
  built = case
  when %(tile)s = -2 then s.built
  when %(tile)s < 0 then s.built[:cardinality(s.built) - 1]
  when %(tile)s = any(s.built) or %(tile)s >= jsonb_array_length(e.body -> 'tiles') then s.built
  else s.built || %(tile)s::smallint end
from coach.learner l, coach.exercise e
where l.tg_user_id = %(user)s and s.learner_id = l.id and s.serial = %(serial)s and e.id = s.exercise_id
  and (s.built is not null or %(tile)s = -2 and s.heard is not null) and s.answered_at is null and not s.expired
  and (s.message_id is null or s.message_id = %(message)s)
returning s.built, s.heard, s.purpose, l.language_code,
  (select (n.body ->> 'level')::int from coach.notebook n where n.learner_id = l.id) as level, e.id, e.key, e.theme_id, e.kind, e.interest, e.contrast, e.body
"""
_ANSWERED = (
    "select 1 from coach.sent s join coach.learner l on l.id = s.learner_id where l.tg_user_id = %s and s.serial = %s"
    " and (s.message_id is null or s.message_id = %s) and s.answered_at < %s"
)
# The whole sentence at once, as the phone app hands it in.
_BUILD = (
    "update coach.sent set built = %s::smallint[]"
    " where learner_id = %s and serial = %s and built is not null and answered_at is null and not expired"
)
_COUNTS = (
    "select count(*) filter (where s.learner_day = %(day)s) as today,"
    " count(*) filter (where s.learner_day = %(day)s and s.outcome = 'right') as today_right,"
    " count(*) as total, count(*) filter (where s.outcome = 'right') as total_right"
    " from coach.sent s join coach.exercise e on e.id = s.exercise_id"
    " where s.learner_id = %(learner)s and s.answered_at is not null and e.lang = %(lang)s"
)
_DAY_ANSWERS = (
    "select count(*) as total, count(*) filter (where s.outcome = 'right') as right_answers, max(s.answered_at) as at"
    " from coach.sent s join coach.exercise e on e.id = s.exercise_id"
    " where s.learner_id = %s and s.learner_day = %s and s.answered_at is not null and e.lang = %s"
)
_OPEN = "answered_at is null and not expired"
_EXPIRE_BEFORE = f"update coach.sent set expired = true where learner_id = %s and learner_day < %s and {_OPEN}"
_EXPIRE = f"update coach.sent set expired = true where learner_id = %s and serial = %s and {_OPEN}"
_UNHEARD = f"update coach.sent set heard = false where learner_id = %s and serial = %s and heard and {_OPEN}"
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
    repeated: bool  # he was sent the same exercise before
    built: tuple[int, ...] | None  # the tiles he tapped, in order; None for a question he answers by an option
    heard: bool  # a recording comes with the question, and he has not said that he cannot listen

    @property
    def by_ear(self) -> bool:
        """He builds the sentence from its recording and has read no Russian."""
        return self.heard and self.built is not None

    @property
    def handed_in(self) -> Built | None:
        """The sentence he built and handed in; None before that, after "I don't know" and where he picks an option."""
        if not self.built or self.outcome in (None, Outcome.DONT_KNOW):
            return None
        return judge(self.exercise, self.built)


@dataclass(frozen=True)
class Board:
    """A sentence he is building, as his tap left it, or a question he answers by an option and cannot listen to."""

    exercise: Exercise
    purpose: Purpose
    built: tuple[int, ...] | None  # None for a question he answers by an option
    heard: bool
    level: Level
    language_code: str | None  # his interface language


async def reserve(tx: LearnerTx, req: ExerciseRequest) -> SentExercise | None:
    """Pick one live exercise for ``req`` that he never reported, one he was never sent or, when ``req`` has none of
    those left, one that may come back, and write its row under ``req.serial``; None when nothing fits. A main, extra or one-more reservation moves his interest turn on, unless the
    exercise is of none of his; with an own topic it always does, so that the topic never waits. On his own
    topic's turn his topic's exercises come first; on any other turn they are never taken."""
    nb = tx.nb
    assert nb is not None, "a learner is sent exercises only once he has a notebook"
    if req.purpose is Purpose.FOCUS:
        themes = [theme.id for theme in tx.content.tmap.themes.values() if theme.level <= nb.level]
    else:
        themes = [req.theme_id]
    turn, own = _turn(tx)
    due = own is not None or req.purpose is Purpose.FOCUS or await _due(tx, req.theme_id)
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
        "turn": list(turn),
        "his": (his := _his(tx)),
        "due": due,
        "sound": tx.learner.sound,
        "repeats": req.purpose in _REPEATING,
        "day": nb.day,
        "missed_after": RULES.repeat_missed_after_days,
        "right_after": RULES.repeat_right_after_days,
        **tx.hidden,
    }
    row = await (await tx.conn.execute(_PICK_NAMELESS if tx.names_hidden else _PICK, params)).fetchone()
    if row is None:
        return None
    builds = row["tiles"] and _builds(nb, req)
    if builds:
        heard = row["audio"] and await _hears(tx, nb.day)
    else:
        heard = row["asked"] and await can_listen(tx, nb.day)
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
            [] if builds else None,
            True if heard else None,
        ),
    )
    his_own = row["interest"] in his or CUSTOM in tx.learner.interests
    if req.purpose in _TURN_TAKING and his_own:
        tx.update(interest_cursor=tx.learner.interest_cursor + 1)
    return await get_sent(tx, req.serial)


async def get_sent(tx: LearnerTx, serial: int) -> SentExercise | None:
    """His row for this serial, with the exercise as it was sent; None when he has none."""
    row = await (await tx.conn.execute(_GET, (tx.learner.id, serial))).fetchone()
    if row is None:
        return None
    outcome, exercise = row["outcome"], await get_exercise(tx.conn, row["exercise_id"])
    return SentExercise(
        serial=row["serial"],
        exercise=exercise,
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
        repeated=row["repeated"],
        built=None if row["built"] is None else tuple(row["built"]),
        heard=bool(row["heard"]) and (exercise.asked if row["built"] is None else exercise.audio) is not None,
    )


async def hold(tx: LearnerTx, serial: int) -> None:
    """Hold his row for this serial until the transaction ends: no word goes into the sentence he hands in between
    reading it and marking it answered. A tap on a word that waited for this finds the question answered."""
    await tx.conn.execute(
        "select 1 from coach.sent where learner_id = %s and serial = %s for update", (tx.learner.id, serial)
    )


async def place(pool: Pool, tg_user_id: int, serial: int, message_id: int, tile: int) -> Board | None:
    """His tap on a word of the sentence he builds in this message, in a short transaction of its own: a tap on a word
    changes nothing else of his, so his notebook is not read. A tap that changes nothing, such as one Telegram delivers
    twice, still gives the board. None when there is nothing to build there any more."""
    params = {"user": tg_user_id, "serial": serial, "message": message_id, "tile": tile}
    async with pool.connection() as conn:
        row = await (await conn.execute(_PLACE, params)).fetchone()
    if row is None:
        return None
    exercise, built = exercise_of(row), None if row["built"] is None else tuple(row["built"])
    heard = bool(row["heard"]) and exercise.audio is not None
    return Board(exercise, Purpose(row["purpose"]), built, heard, Level(row["level"]), row["language_code"])


async def answered_before(pool: Pool, tg_user_id: int, serial: int, message_id: int, moment: datetime) -> bool:
    """Whether the question in this message of his was answered before ``moment``."""
    async with pool.connection() as conn:
        found = await (await conn.execute(_ANSWERED, (tg_user_id, serial, message_id, moment))).fetchone()
    return found is not None


async def build(tx: LearnerTx, serial: int, tiles: Sequence[int]) -> None:
    """The sentence he built in the phone app, whole, in place of the words he may have tapped in the chat before.
    Nothing when the question is not his to build any more. Its row must be held (``hold``): it is answered next."""
    await tx.conn.execute(_BUILD, (list(tiles), tx.learner.id, serial))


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


@dataclass(frozen=True)
class DayAnswers:
    """The answers to the questions of one learner-day: how many, how many right, and when the last was given."""

    right: int
    total: int
    at: datetime | None


async def day_answers(tx: LearnerTx, learner_day: int, lang: str) -> DayAnswers:
    """His answers to the questions of ``learner_day`` in the course of ``lang``."""
    row = await (await tx.conn.execute(_DAY_ANSWERS, (tx.learner.id, learner_day, lang))).fetchone()
    assert row is not None, "an aggregate always gives one row"
    return DayAnswers(row["right_answers"], row["total"], row["at"])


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


async def unheard(pool: Pool, learner_id: int, serial: int) -> None:
    """The recording of this question could not be sent: it is one to read now, as if he had said he cannot listen."""
    async with pool.connection() as conn:
        await conn.execute(_UNHEARD, (learner_id, serial))


async def cannot_listen(tx: LearnerTx, serial: int) -> None:
    """He says in the phone app that he cannot listen: the question is one to read now, and no other is one to hear
    that day. Nothing for one he does not hear, or that is no longer open."""
    await tx.conn.execute(_UNHEARD, (tx.learner.id, serial))


async def can_listen(tx: LearnerTx, learner_day: int) -> bool:
    """Whether he may be sent recordings on this learner-day: until he says that he cannot listen, and never while he
    has them turned off."""
    return (await _hearing(tx, learner_day))[1]


async def _hears(tx: LearnerTx, learner_day: int) -> bool:
    """Whether the sentence he is to build now is one to hear: every second one is, the first is one to read, and none
    is on a day he could not listen."""
    return all(await _hearing(tx, learner_day))


async def _hearing(tx: LearnerTx, learner_day: int) -> tuple[bool, bool]:
    """Whether the last sentence he was to build was one to read, and whether he can listen on this day."""
    row = await (await tx.conn.execute(_HEARING, {"learner": tx.learner.id, "day": learner_day})).fetchone()
    assert row is not None, "a select without a table always gives one row"
    return bool(row["read_last"]), tx.learner.sound and not row["cannot"]


def _builds(nb: Notebook, req: ExerciseRequest) -> bool:
    """Whether he builds the sentence of an exercise that has tiles: in a review, and in a theme's practice after his
    first few answers there. A check and a test-out ask as they always did, so that they stay as hard as they were."""
    if req.purpose is Purpose.REVIEW:
        return True
    return req.purpose in _TURN_TAKING and progress_of(nb, req.theme_id).main_answers >= RULES.build_from_answer


async def _due(tx: LearnerTx, theme_id: str) -> bool:
    """Whether the theme's next exercise should be one of his interests: they are spread evenly over the answers that
    pass a theme, so a few of them do not all come first, and with as many as that every exercise is one. On his first
    day it always should: the first questions he sees show him that the coach took up what he picked (founder,
    2026-12-26)."""
    assert tx.nb is not None
    if on_first_day(tx.nb):
        return True
    params = {"his": _his(tx), "learner": tx.learner.id, "lang": tx.learner.lang, "theme": theme_id, **tx.hidden}
    row = await (await tx.conn.execute(_SHARE, params)).fetchone()
    assert row is not None, "an aggregate always gives one row"
    in_all = row["left_of_his"] + row["sent_of_his"]
    return bool(row["sent_of_his"] * RULES.pass_at <= row["sent"] * in_all)


def _turn(tx: LearnerTx) -> tuple[tuple[str, ...], str | None]:
    """His interest for this turn, all the games when it is theirs together, and his own topic's key when this is his
    own topic's turn (None on any other). On that turn the key is the turn's interest too, so his topic's exercises come
    before general ones. No interest, his own topic's turn while his topic has no key, or an interest the coach does not
    know is general."""
    learner, topics = tx.learner, tx.topics
    if not topics:
        return (GENERAL,), None
    topic = topics[learner.interest_cursor % len(topics)]
    if topic in INTERESTS or topic == GAMES_TOPIC:
        return interests_of(topic), None
    key = topic_key(learner.custom_interest) if topic == CUSTOM else None
    return ((key,), key) if key is not None else ((GENERAL,), None)


def _his(tx: LearnerTx) -> list[str]:
    """The built-in interests that are his: with the games as one topic all of them, whichever he chose."""
    return [interest for topic in tx.topics for interest in interests_of(topic) if interest in INTERESTS]


def interests_of(topic: str) -> tuple[str, ...]:
    """The interests whose exercises are on ``topic``: all the games' where they are one topic."""
    return GAMES if topic == GAMES_TOPIC else (topic,)
