"""What the calibration of a checker model reads, and nothing it writes: the stock's exercises by level, the drafts the
pipeline's checks failed, the pipeline's exercises hidden by hand, and the own topics their orders were set in. Every
query here only reads."""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from coach.content.model import ExerciseKind
from coach.content.topics import OwnTopic
from coach.engine.levels import Level
from coach.pipeline.candidate import CandidateDraft
from coach.pipeline.orders import Order
from coach.store.db import Conn

_STOCK = (
    "select e.id, e.key, t.level from coach.exercise e join coach.theme t on t.id = e.theme_id"
    " where e.lang = 'en' and e.origin = 'load' and e.status = 'live' order by e.key"
)
_FAILED = (
    "select o.id as order_id, o.run, o.theme_id, o.kind, o.interest, o.options, o.mistakes, o.contrast, a.number,"
    " a.draft, a.verdicts from coach.write_attempt a join coach.write_order o on o.id = a.order_id"
    " where not a.accepted and a.draft is not null and cardinality(a.faults) = 0 order by o.id, a.number"
)
_HIDDEN = "select id from coach.exercise where origin = 'pipeline' and status = 'hidden' order by id"
_TOPICS = "select key, text, medical from coach.topic where key = any(%s::text[])"


@dataclass(frozen=True)
class StockRow:
    """A live exercise a content load stored: the hand-checked stock."""

    id: int
    key: str
    level: Level  # its theme's


@dataclass(frozen=True)
class FailedDraft:
    """A draft a paid check failed, as its attempt was stored."""

    order_id: int
    number: int  # the attempt's number at its order
    order: Order  # with no topic: the caller looks it up by the interest
    draft: CandidateDraft
    verdicts: tuple[Mapping[str, Any], ...]  # as stored: {check, passed, detail}, in the order they ran


async def stock_rows(conn: Conn) -> list[StockRow]:
    """Every live exercise of origin 'load' of the English course, by key, with its theme's level."""
    found = await (await conn.execute(_STOCK)).fetchall()
    return [StockRow(row["id"], row["key"], Level(row["level"])) for row in found]


async def failed_drafts(conn: Conn) -> list[FailedDraft]:
    """Every attempt stored with a draft, no free fault and not accepted, by order and number: the drafts a paid check
    failed, or that every check passed and another order's exercise took the place of. The caller tells them apart by
    their verdicts."""
    found = await (await conn.execute(_FAILED)).fetchall()
    return [
        FailedDraft(
            row["order_id"],
            row["number"],
            Order(
                row["theme_id"],
                ExerciseKind(row["kind"]),
                row["interest"],
                row["options"],
                tuple(row["mistakes"]),
                row["contrast"],
            ),
            CandidateDraft.model_validate(row["draft"]),
            tuple(row["verdicts"]),
        )
        for row in found
    ]


async def hidden_pipeline_ids(conn: Conn) -> list[int]:
    """The ids of the exercises the pipeline stored that are hidden now, which only a person does: hidden by hand."""
    found = await (await conn.execute(_HIDDEN)).fetchall()
    return [row["id"] for row in found]


async def own_topics(conn: Conn, keys: Collection[str]) -> dict[str, OwnTopic]:
    """The own topics of ``keys`` the store holds, by key; a key it does not hold is left out."""
    wanted: Sequence[str] = sorted(set(keys))
    if not wanted:
        return {}
    found = await (await conn.execute(_TOPICS, (list(wanted),))).fetchall()
    return {row["key"]: OwnTopic(row["key"], row["text"], row["medical"]) for row in found}
