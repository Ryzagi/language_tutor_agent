"""The level test's questions on a learner's topics (founder, 2027-01-01): exercises of the stock on what he picked, in
place of the test's own questions, which are about everyday things and the same for everyone.

Only exercises that look like the test's own questions are taken: a sentence with one gap, stored by a load. Left out are
a contrast exercise, which asks more than its theme, one that is too easy for its level (``content.level_test``), and
one he was sent or was asked in a test. His topics take turns. On one topic an exercise with four options comes before
one with three, which a guess gets right more often, and which of them it is differs from test to test. A topic of his
own has none: what the night writes for it is read by no one before it is sent.

The item of such a question is ``content.STOCK`` and the id of its exercise. The exercise is not practised after
the test, for he has seen it (``placement_runs.ASKED``)."""

from collections.abc import Collection, Sequence

from coach.content.level_test import left_out
from coach.content.model import GAMES_TOPIC, INTERESTS, ExerciseKind, PlacementQuestion
from coach.engine.placement import PlacementItem
from coach.store.content import STOCK, VERSION_MARK, exercise_of
from coach.store.learners import LearnerTx
from coach.store.placement_runs import ASKED
from coach.store.stock import GENERAL, SHOWN, interests_of

# Names are looked for last, and only until one without any is found: to look takes far longer than the rest (as in
# ``stock``).
_PICK = f"""
select o.id, o.theme_id from (
  select e.id, e.theme_id
  from coach.exercise e
  where e.status = 'live' and e.origin = 'load' and e.lang = %(lang)s and e.theme_id = any(%(themes)s::text[])
    and e.kind = %(kind)s and not e.contrast and e.interest = any(%(his)s::text[])
    and split_part(e.key, '{VERSION_MARK}', 1) <> all(%(left_out)s::text[])
    and not exists (select 1 from coach.sent s where s.learner_id = %(learner)s and s.exercise_id = e.id)
    and e.id <> all({ASKED})
  order by e.interest <> all(%(turn)s::text[]), jsonb_array_length(e.body -> 'options') desc,
    md5(%(run)s::text || '-' || e.id::text)
  offset 0
) o
where (select {SHOWN} from coach.exercise e where e.id = o.id)
limit 1
"""
_READ = "select id, key, theme_id, kind, interest, contrast, body from coach.exercise where id = any(%s::bigint[])"
_THEMES = "select id, theme_id from coach.exercise where id = any(%s::bigint[])"


def turns(tx: LearnerTx) -> tuple[str, ...]:
    """The topics his questions are on, in turns: those he picked, with the one on a bit of everything last, so that his
    first question is on a topic he named. Empty when he picked none the test has questions on."""
    known = [topic for topic in tx.topics if topic in INTERESTS or topic == GAMES_TOPIC]
    return tuple(sorted(known, key=lambda topic: topic == GENERAL))


async def pick(tx: LearnerTx, run_id: int, themes: Sequence[str], turn: str) -> PlacementItem | None:
    """An exercise on one of ``themes``, all of one level, as the next question of the run: on the topic ``turn``, else
    on another of his. None when the stock has none for him there."""
    his = [interest for topic in turns(tx) if topic != GENERAL for interest in interests_of(topic)]
    if not his or not themes:
        return None
    params = {
        "lang": tx.learner.lang,
        "themes": list(themes),
        "kind": ExerciseKind.FILL_GAP.value,
        "left_out": left_out(themes),
        "his": his,
        "learner": tx.learner.id,
        "turn": list(interests_of(turn)),
        "run": run_id,
        **tx.hidden,
    }
    row = await (await tx.conn.execute(_PICK, params)).fetchone()
    return None if row is None else _item(tx, row["id"], row["theme_id"])


async def read(tx: LearnerTx, item_ids: Collection[str], *, shown: bool = False) -> dict[str, PlacementQuestion]:
    """The questions with these item ids that are exercises of the stock, by item id, also those a load has hidden since.
    ``shown``: without those that he may not be shown here, for they name a game."""
    ids, questions = _exercises(item_ids), {}
    for row in await (await tx.conn.execute(_READ, (ids,))).fetchall() if ids else []:
        exercise = exercise_of(row)
        if shown and tx.hides(exercise):
            continue
        item = _item(tx, exercise.id, exercise.theme_id)
        questions[item.id] = PlacementQuestion(item, exercise.sentence, exercise.options, False, exercise.reading)
    return questions


async def known(tx: LearnerTx, item_ids: Collection[str]) -> set[str]:
    """Those of these items that are exercises on themes of the course he learns. An exercise stays stored whatever
    becomes of it, so one that was asked can be explained as long as its theme is taught."""
    ids = _exercises(item_ids)
    rows = await (await tx.conn.execute(_THEMES, (ids,))).fetchall() if ids else []
    return {f"{STOCK}{row['id']}" for row in rows if row["theme_id"] in tx.content.tmap.themes}


def _exercises(item_ids: Collection[str]) -> list[int]:
    """The ids of the exercises among these items."""
    return [int(item_id.removeprefix(STOCK)) for item_id in item_ids if item_id.startswith(STOCK)]


def _item(tx: LearnerTx, exercise_id: int, theme_id: str) -> PlacementItem:
    return PlacementItem(f"{STOCK}{exercise_id}", theme_id, tx.content.themes[theme_id].theme.level)
