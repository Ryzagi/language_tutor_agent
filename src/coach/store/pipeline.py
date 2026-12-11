"""The content pipeline's memory: the orders of a run and the attempts at them, what every AI call cost, and the
re-checks of stored exercises; and ``add_exercise``, which puts an accepted exercise into the stock the bot serves from.

An exercise the pipeline stored has the origin 'pipeline': a content load reads, replaces and hides only exercises of
its own (origin 'load'), so it never touches one of these, and a load that names one's key is refused."""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_CEILING, Decimal

from psycopg.types.json import Jsonb

from coach.ai.api import Step, Usage
from coach.ai.meter import Spend
from coach.content.model import Exercise, ExerciseKind
from coach.pipeline.candidate import CandidateDraft
from coach.pipeline.checks import Verdict
from coach.pipeline.orders import Order
from coach.pipeline.run import Attempt
from coach.store.content import VERSION_MARK, ContentError, _exercise_columns
from coach.store.db import Conn

COST_STEP = Decimal("0.000001")  # the smallest cost ``coach.ai_spend`` holds: a millionth of a dollar
SOLVE_RECHECK = "solve"  # the kind of a re-check that solves a stored exercise blind
# The steps only a run itself calls: a model with spend in one of them wrote or checked the run. A second checker only
# solves blind, so all its spend is in Step.SOLVE, beside the run's own blind solves.
OWN_STEPS: frozenset[Step] = frozenset(Step) - {Step.SOLVE}

_INSERT_ORDER = (
    "insert into coach.write_order (run, theme_id, kind, interest, options, mistakes, contrast, created_at)"
    " values (%s, %s, %s, %s, %s, %s::text[], %s, %s) returning id"
)
_RUN_ORDERS = (
    "select o.id, o.theme_id, o.kind, o.interest, o.options, o.mistakes, o.contrast, o.status,"
    " (select count(*) from coach.write_attempt a where a.order_id = o.id) as attempts"
    " from coach.write_order o"
    " where o.run = %(run)s and (%(theme)s::text is null or o.theme_id = %(theme)s::text)"
    " order by o.id"
)
_INSERT_ATTEMPT = (
    "insert into coach.write_attempt (order_id, number, draft, faults, verdicts, accepted, at)"
    " values (%s, %s, %s, %s::text[], %s, %s, %s)"
)
_LAST_ATTEMPT = (
    "select number, draft, faults, verdicts, accepted from coach.write_attempt where order_id = %s"
    " order by number desc limit 1"
)
_STOCKED = (
    "select kind, body ->> 'sentence' as sentence, body ->> 'full_sentence' as full_sentence from coach.exercise"
    " where theme_id = %s order by id desc"
)
_CLOSE_ORDER = (
    "update coach.write_order set status = %s, exercise_id = %s where id = %s and status = 'open' returning id"
)
_INSERT_EXERCISE = (
    "insert into coach.exercise (key, theme_id, kind, interest, contrast, tags, families, body, origin)"
    " values (%(key)s, %(theme_id)s, %(kind)s, %(interest)s, %(contrast)s, %(tags)s::text[], %(families)s::text[],"
    " %(body)s, 'pipeline') returning id"
)
_INSERT_SPEND = (
    "insert into coach.ai_spend (run, step, model, input_tokens, cached_tokens, output_tokens, cost_usd, at)"
    " values (%s, %s, %s, %s, %s, %s, %s, %s)"
)
_INSERT_RECHECK = (
    "insert into coach.recheck (exercise_id, model, kind, passed, detail, at) values (%s, %s, %s, %s, %s, %s)"
)
_AWAITING_RECHECK = (
    "select o.exercise_id from coach.write_order o where o.run = %(run)s and o.status = 'done' and not exists"
    " (select 1 from coach.recheck r where r.exercise_id = o.exercise_id and r.model = %(model)s"
    " and r.kind = %(kind)s) order by o.exercise_id"
)
_SPEND_MODELS = "select distinct model from coach.ai_spend where run = %s and step = any(%s::text[]) order by model"


@dataclass(frozen=True)
class StoredOrder:
    """An order as the store holds it."""

    id: int
    order: Order
    status: str  # "open", "done", "flagged" or "unfit"
    attempts: int  # how many it has had


@dataclass(frozen=True)
class Stocked:
    """An exercise in stock, as written: what tells it from the others (see ``stock_text`` and ``stock_key``)."""

    kind: ExerciseKind
    sentence: str
    full_sentence: str


async def open_orders(conn: Conn, run: str, orders: Sequence[Order], now: datetime) -> list[StoredOrder]:
    """Store ``orders`` as open orders of ``run``, all or none, and return them in the order given, their ids rising in
    that order."""
    params = [
        (
            run,
            order.theme_id,
            order.kind.value,
            order.interest,
            order.options,
            list(order.mistakes),
            order.contrast,
            now,
        )
        for order in orders
    ]
    ids: list[int] = []
    async with conn.transaction(), conn.cursor() as cur:
        await cur.executemany(_INSERT_ORDER, params, returning=True)
        async for result in cur.results():
            row = await result.fetchone()
            assert row is not None, "an insert returning its id returns one row"
            ids.append(row["id"])
    return [StoredOrder(order_id, order, "open", 0) for order_id, order in zip(ids, orders, strict=True)]


async def run_orders(conn: Conn, run: str, theme_id: str | None = None) -> list[StoredOrder]:
    """Every order of ``run``, or of ``run`` on ``theme_id``, by id, with the number of attempts each has had."""
    found = await (await conn.execute(_RUN_ORDERS, {"run": run, "theme": theme_id})).fetchall()
    return [
        StoredOrder(
            row["id"],
            Order(
                row["theme_id"],
                ExerciseKind(row["kind"]),
                row["interest"],
                row["options"],
                tuple(row["mistakes"]),
                row["contrast"],
            ),
            row["status"],
            row["attempts"],
        )
        for row in found
    ]


async def record_attempt(conn: Conn, order_id: int, attempt: Attempt, now: datetime) -> None:
    """Store ``attempt`` at the order ``order_id``: its draft as the draft's own JSON (null when the writer refused),
    its faults, and each verdict as ``{check, passed, detail}``; its usage is not stored, since ``coach.ai_spend``
    holds what every call cost. The database refuses a number the order has had already (``UniqueViolation``)."""
    draft = None if attempt.draft is None else Jsonb(attempt.draft.model_dump(mode="json"))
    verdicts = [{"check": v.check, "passed": v.passed, "detail": v.detail} for v in attempt.verdicts]
    await conn.execute(
        _INSERT_ATTEMPT,
        (order_id, attempt.number, draft, list(attempt.faults), Jsonb(verdicts), attempt.accepted, now),
    )


async def last_attempt(conn: Conn, order_id: int) -> Attempt | None:
    """The attempt of the order ``order_id`` with the highest number, as ``record_attempt`` stored it: its number,
    draft, faults, verdicts and whether it was accepted. Its usage and its verdicts' usage are not stored, so they come
    back as none (``Usage()``). None when the order has had no attempt."""
    row = await (await conn.execute(_LAST_ATTEMPT, (order_id,))).fetchone()
    if row is None:
        return None
    draft = None if row["draft"] is None else CandidateDraft.model_validate(row["draft"])
    verdicts = tuple(Verdict(v["check"], v["passed"], v["detail"], Usage()) for v in row["verdicts"])
    return Attempt(row["number"], draft, tuple(row["faults"]), verdicts, Usage(), row["accepted"])


async def close_order(conn: Conn, order_id: int, exercise_id: int | None, *, unfit: bool = False) -> None:
    """Close the open order ``order_id``: "done" with the exercise it gave, or "flagged" when ``exercise_id`` is None;
    with ``unfit``, "unfit": the writer answered that it cannot be written, as the night closes such an order. Raises
    ValueError when no open order has this id, so an order closes once and keeps how it closed, and for an exercise
    given with ``unfit``."""
    if unfit and exercise_id is not None:
        raise ValueError(f"order {order_id} cannot be closed as unfit with an exercise")
    status = "unfit" if unfit else "flagged" if exercise_id is None else "done"
    closed = await (await conn.execute(_CLOSE_ORDER, (status, exercise_id, order_id))).fetchone()
    if closed is None:
        raise ValueError(f"order {order_id} is not open, so it cannot be closed")


async def add_exercise(conn: Conn, exercise: Exercise, families: Mapping[str, str]) -> int:
    """Store ``exercise`` live in the stock, as it is given (its options already mixed), with the origin 'pipeline',
    and return its id. Its tags and families are stored as a load stores them, the families from ``families``, the
    map's tag -> family. The content version stays: the bot reads exercises from the database for every question.

    Raises ``ContentError``, and writes nothing, for a key holding ``VERSION_MARK`` or a tag ``families`` does not
    hold; the database refuses a key another exercise holds (``UniqueViolation``)."""
    where = f"exercise {exercise.key!r} of theme {exercise.theme_id!r}"
    if VERSION_MARK in exercise.key:
        raise ContentError(f"{where} has a {VERSION_MARK!r} in its key")
    columns = _exercise_columns(exercise, families)
    unknown = [tag for tag in columns["tags"] if tag not in families]
    if unknown:
        raise ContentError(f"{where} has the tag {unknown[0]!r}, which is not a tag of the map")
    row = await (
        await conn.execute(_INSERT_EXERCISE, {**columns, "key": exercise.key, "body": Jsonb(columns["body"])})
    ).fetchone()
    assert row is not None, "an insert returning its id returns one row"
    exercise_id: int = row["id"]
    return exercise_id


async def stocked_exercises(conn: Conn, theme_id: str) -> list[Stocked]:
    """One ``Stocked`` for every exercise of the theme ``theme_id``, live or hidden, whoever stored it: its kind, its
    sentence and its full sentence as they are stored, not normalised; the newest first, by id from the highest down;
    empty for a theme with none. The duplicate rule compares their ``stock_key``s, and a writer is shown those of its
    order's kind to avoid."""
    found = await (await conn.execute(_STOCKED, (theme_id,))).fetchall()
    return [Stocked(ExerciseKind(row["kind"]), row["sentence"], row["full_sentence"]) for row in found]


async def record_spend(conn: Conn, run: str, spend: Spend, now: datetime) -> None:
    """Store what one call of ``run`` cost. The cost is rounded up to ``COST_STEP``, so that what is stored is never
    less than what was measured."""
    usage = spend.usage
    cost = spend.cost.quantize(COST_STEP, rounding=ROUND_CEILING)
    await conn.execute(
        _INSERT_SPEND,
        (
            run,
            spend.step.value,
            spend.model,
            usage.input_tokens,
            usage.cached_tokens,
            usage.output_tokens,
            cost,
            now,
        ),
    )


async def record_recheck(
    conn: Conn, exercise_id: int, model: str, kind: str, passed: bool, detail: str, now: datetime
) -> None:
    """Store one re-check of a stored exercise: the model that made it, its kind (``SOLVE_RECHECK``), whether it
    passed, and why it failed ("" when it passed)."""
    await conn.execute(_INSERT_RECHECK, (exercise_id, model, kind, passed, detail, now))


async def awaiting_recheck(conn: Conn, run: str, model: str, kind: str) -> list[int]:
    """The ids of the exercises ``run`` accepted, those of its done orders, that have no re-check of ``kind`` by
    ``model`` yet, passed or not, in id order."""
    found = await (await conn.execute(_AWAITING_RECHECK, {"run": run, "model": model, "kind": kind})).fetchall()
    return [row["exercise_id"] for row in found]


async def spend_models(conn: Conn, run: str, steps: Collection[Step]) -> set[str]:
    """The models ``run`` has spend under in any of ``steps``."""
    found = await (await conn.execute(_SPEND_MODELS, (run, [step.value for step in steps]))).fetchall()
    return {row["model"] for row in found}
