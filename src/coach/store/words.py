"""A learner's own words: the word to remember an exercise carries (its gloss) joins them with the exercise's first
explanation, and comes back for review at growing intervals.

A day here is the learner-day, ``nb.day``: the one the day's question goes by, which opens at his daily time and not at
midnight. Every review moves ``due_day`` past today, so a word together with the ``due_day`` it was shown with names one
review: once it is given, on any device, ``get_due`` no longer finds it.

Where the names of games are hidden (``coach.content.names``), a word that is one, or whose translation tells of one, is
left out, and no word shows a sentence that uses one. It is kept as it is, and is his again where names are shown; only
when he meets the same word without a name, that translation takes the place of the one with it."""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from coach.content.model import Exercise, ExerciseKind
from coach.store.learners import LearnerTx
from coach.store.stock import SHOWN

INTERVALS = (1, 3, 7, 21, 60)  # the days until it is due again after his first, second, ... "I know it" in a row
STAGES = len(INTERVALS) + 1  # so many of them in a row make it learned
_DASH = re.compile(r"\s+—\s+")  # what parts a gloss's word from its translation

_COLUMNS = "id, word, translation, exercise_id, stage, due_day, learned"
_ADD = (
    "insert into coach.word as his (learner_id, word, translation, exercise_id, added_at, due_day)"
    " values (%(learner)s, %(word)s, %(translation)s, %(exercise)s, %(now)s, %(today)s + 1)"
    " on conflict (learner_id, lower(word)) do update set word = excluded.word, translation = excluded.translation,"
    " exercise_id = excluded.exercise_id where (his.word || ' — ' || his.translation) ~ %(names)s::text"
)
# With the parameters of ``LearnerTx.hidden``.
_HIS = "learner_id = %(learner)s and (%(names)s::text is null or (word || ' — ' || translation) !~ %(names)s::text)"
_DUE = f"{_HIS} and not learned and due_day <= %(today)s"
_COUNTS = (
    "select count(*) as total, count(*) filter (where not learned and due_day <= %(today)s) as due"
    f" from coach.word where {_HIS}"
)
_PAGE = f"select {_COLUMNS} from coach.word where {_HIS} order by id desc limit %(size)s offset %(skip)s"
_NEXT_DUE = f"select {_COLUMNS} from coach.word where {_DUE} order by due_day, id limit %(most)s"
_GET_DUE = f"select {_COLUMNS} from coach.word where {_DUE} and id = %(word)s and due_day = %(due_day)s"
_MET_IN = (
    "select id, kind, body ->> 'sentence' as sentence, body ->> 'full_sentence' as full_sentence"
    f" from coach.exercise e where id = any(%(ids)s::bigint[]) and {SHOWN}"
)
_REVIEW = (
    "update coach.word set stage = %s, due_day = %s, reviewed_at = %s, learned = %s where learner_id = %s and id = %s"
)


@dataclass(frozen=True)
class Word:
    id: int
    word: str
    translation: str
    exercise_id: int | None  # None once the exercise it came from is gone
    stage: int  # his "I know it" answers in a row
    due_day: int
    learned: bool


@dataclass(frozen=True)
class Counts:
    total: int
    due: int  # today


def split_gloss(gloss: str) -> tuple[str, str] | None:
    """The English word and the Russian translation of ``gloss``, without spare spaces; None when it is not written
    as "word — translation"."""
    parts = [" ".join(part.split()) for part in _DASH.split(gloss, maxsplit=1)]
    return (parts[0], parts[1]) if len(parts) == 2 and all(parts) else None


async def add(tx: LearnerTx, ex: Exercise) -> None:
    """The word ``ex`` carries joins his, due on his next day; nothing when it carries none or the word is his. One of
    his that is left out here gets this translation and is shown again, as far as he has learned it."""
    parts = split_gloss(ex.gloss) if ex.gloss else None
    if parts is not None:
        word, translation = parts
        await tx.conn.execute(_ADD, _params(tx, word=word, translation=translation, exercise=ex.id, now=tx.now))


async def counts(tx: LearnerTx) -> Counts:
    row = await (await tx.conn.execute(_COUNTS, _params(tx))).fetchone()
    assert row is not None
    return Counts(row["total"], row["due"])


async def page(tx: LearnerTx, number: int, size: int) -> list[Word]:
    """His words on page ``number`` (from 0), ``size`` to a page, the newest first."""
    rows = await (await tx.conn.execute(_PAGE, _params(tx, size=size, skip=number * size))).fetchall()
    return [Word(**row) for row in rows]


async def next_due(tx: LearnerTx) -> Word | None:
    """The word due today that has waited longest."""
    return next(iter(await due(tx, 1)), None)


async def due(tx: LearnerTx, most: int) -> list[Word]:
    """The words due today, up to ``most`` of them, the one that has waited longest first."""
    rows = await (await tx.conn.execute(_NEXT_DUE, _params(tx, most=most))).fetchall()
    return [Word(**row) for row in rows]


async def get_due(tx: LearnerTx, word_id: int, due_day: int) -> Word | None:
    """His word with this id while the review it is due for since ``due_day`` is still to be given; None for any other
    word, and once that review was given."""
    row = await (await tx.conn.execute(_GET_DUE, _params(tx, word=word_id, due_day=due_day))).fetchone()
    return None if row is None else Word(**row)


async def met_in(tx: LearnerTx, words: Sequence[Word]) -> dict[int, tuple[ExerciseKind, str, str]]:
    """The kind, the question and the correct sentence of the exercise each of ``words`` came from, by the exercise's
    id; one that no longer exists, or that is not shown here, is left out."""
    ids = [word.exercise_id for word in words if word.exercise_id is not None]
    rows = await (await tx.conn.execute(_MET_IN, _params(tx, ids=ids))).fetchall() if ids else []
    return {row["id"]: (ExerciseKind(row["kind"]), row["sentence"], row["full_sentence"]) for row in rows}


async def review(tx: LearnerTx, word: Word, known: bool) -> None:
    """His answer on ``word``. Known: one stage up and due after that stage's interval; known once more when the last
    interval has passed, it is learned. Not yet: the first stage again, due on his next day."""
    stage = word.stage + 1 if known else 0
    learned = stage >= STAGES
    due_day = _today(tx) + (INTERVALS[min(stage, len(INTERVALS)) - 1] if known else 1)
    await tx.conn.execute(_REVIEW, (stage, due_day, tx.now, learned, tx.learner.id, word.id))


def _params(tx: LearnerTx, **more: Any) -> dict[str, Any]:
    return {"learner": tx.learner.id, "today": _today(tx), **tx.hidden, **more}


def _today(tx: LearnerTx) -> int:
    assert tx.nb is not None, "only a learner past onboarding has words"
    return tx.nb.day
