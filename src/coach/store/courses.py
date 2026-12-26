"""The notebooks of the languages a learner has left for another: one row a language in ``coach.shelved_notebook``,
while ``coach.notebook`` holds the one of the language he learns now. Every function works inside his transaction,
which holds his row locked."""

from collections.abc import Mapping
from typing import Any

from psycopg.types.json import Jsonb

from coach.content.model import Content
from coach.engine.adopt import full, thin
from coach.engine.codec import CODEC_VERSION, notebook_from_json, notebook_to_json
from coach.engine.levels import Level
from coach.engine.notebook import Notebook
from coach.store.content import ContentError
from coach.store.learners import LearnerTx

_SHELVE = (
    "insert into coach.shelved_notebook"
    " (learner_id, lang, body, codec_version, map_version, declared_level, last_placement_at, shelved_at)"
    " values (%s, %s, %s, %s, %s, %s, %s, %s)"
)
_HELD = "select exists (select 1 from coach.shelved_notebook where learner_id = %s and lang = %s) as held"
_SHELF = "select lang, body, map_version from coach.shelved_notebook where learner_id = %s"
_TAKE = (
    "delete from coach.shelved_notebook where learner_id = %s and lang = %s"
    " returning body, map_version, declared_level, last_placement_at"
)


async def has(tx: LearnerTx, lang: str) -> bool:
    """He has learned ``lang`` before and left it for the language he learns now."""
    row = await (await tx.conn.execute(_HELD, (tx.learner.id, lang))).fetchone()
    assert row is not None
    return bool(row["held"])


async def shelf(tx: LearnerTx) -> dict[str, Notebook]:
    """The notebooks of the languages he has left, by language, each as he left it. They stay where they are."""
    rows = await (await tx.conn.execute(_SHELF, (tx.learner.id,))).fetchall()
    return {row["lang"]: _held(row, tx.content.of(row["lang"])) for row in rows}


async def swap(tx: LearnerTx, lang: str) -> Notebook | None:
    """Put the notebook in use on the shelf and make ``lang`` the language he learns, with its map. Returns that
    language's own notebook, taken off the shelf as it was left, or None when he never learned it: the caller sets
    ``tx.nb`` either way, before the transaction ends."""
    learner, nb = tx.learner, tx.nb
    assert nb is not None and lang != learner.lang, "a learner with a notebook changes to another language"
    row = await (await tx.conn.execute(_TAKE, (learner.id, lang))).fetchone()
    if row is not None and row["map_version"] > tx.content.map_version:
        raise ContentError(f"a shelved notebook of learner {learner.id} is on a newer map than the content read")
    level = None if learner.declared_level is None else int(learner.declared_level)
    body = Jsonb(notebook_to_json(thin(nb, tx.content.tmap)))
    await tx.conn.execute(
        _SHELVE,
        (learner.id, learner.lang, body, CODEC_VERSION, tx.map_version, level, learner.last_placement_at, tx.now),
    )
    declared = None if row is None or row["declared_level"] is None else Level(row["declared_level"])
    tx.update(lang=lang, declared_level=declared, last_placement_at=None if row is None else row["last_placement_at"])
    tx.content = tx.content.of(lang)
    tx.map_version = tx.content.map_version
    return None if row is None else _held(row, tx.content)


def _held(row: Mapping[str, Any], content: Content) -> Notebook:
    """The notebook of a shelved row, in the course of ``content``. On the map it was left on it has every theme again;
    on a newer one the themes it lacks come with ``resume_course``, which adopts the map."""
    nb = notebook_from_json(row["body"])
    return full(nb, content.tmap) if row["map_version"] == content.map_version else nb
