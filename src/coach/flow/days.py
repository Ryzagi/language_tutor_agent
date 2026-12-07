"""A learner's days: the boundary at which his next day opens, the catch-up that opens every day crossed since his last
action, and a change of his daily time.

A boundary is the first instant his wall clock reads his time at least 12 hours after the one before, so day 1 lasts
12 to 36 hours and a time change keeps the boundary already scheduled: tonight at the old time, from tomorrow at the
new one."""

from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import Any

from coach.engine.effects import LevelUpCheckOffer, MoveDownOffer, StreakChanged
from coach.engine.schedule import next_notification, zone_ok
from coach.engine.session import begin_day
from coach.store import stock
from coach.store.learners import LearnerTx

_SHORTEST_DAY = timedelta(hours=12)


@dataclass(frozen=True)
class Catchup:
    days: int  # boundaries crossed by this call
    was_quiet: bool  # he was quiet or blocked when the call began


def first_boundary(local: time, zone: str, after: datetime) -> datetime:
    """The first instant at which the wall clock in ``zone`` reads ``local``, at least 12 hours after ``after``."""
    return next_notification(local, zone, after + _SHORTEST_DAY - timedelta(microseconds=1))


async def advance(tx: LearnerTx, now: datetime) -> Catchup:
    """Open every day whose boundary is at or before ``now``, one ``begin_day`` each, and schedule the next boundary.
    The catch-up is returned and stored in ``tx.catchup``. Nothing happens before he has a notebook and a boundary."""
    learner = tx.learner
    was_quiet = learner.quiet or learner.blocked_at is not None
    boundary = learner.next_boundary_at
    crossed = 0
    if tx.nb is not None and boundary is not None:
        assert learner.local_time is not None and learner.zone is not None, "a boundary is set with his time and zone"
        note: dict[str, Any] | None = None
        while boundary <= now:
            tx.nb, effects = begin_day(tx.nb, tx.content.tmap)
            tx.call("begin_day")
            for effect in effects:
                if isinstance(effect, StreakChanged) and (effect.broken or effect.freeze_used):
                    note = {"broken": effect.broken, "freeze_used": effect.freeze_used, "longest": tx.nb.streak.longest}
                elif isinstance(effect, MoveDownOffer):
                    tx.event("offer", offer="down", to=effect.to.label)
                elif isinstance(effect, LevelUpCheckOffer):
                    tx.event("offer", offer="up", to=effect.to.label)
            boundary = first_boundary(learner.local_time, learner.zone, boundary)
            crossed += 1
        if crossed:
            tx.update(next_boundary_at=boundary)
            if note is not None:
                tx.update(streak_note=note)
            await stock.expire_before(tx, tx.nb.day - 1)  # yesterday's questions stay answerable
    catchup = Catchup(days=crossed, was_quiet=was_quiet)
    tx.catchup = catchup
    return catchup


async def reschedule(tx: LearnerTx, local: time, zone: str, now: datetime) -> None:
    """Store his daily time and zone; ValueError for a zone that ``zone_ok`` rejects. The first boundary is set only
    during onboarding, when he has none: a later change keeps the boundary already scheduled."""
    if not zone_ok(zone):
        raise ValueError(f"unknown time zone: {zone!r}")
    changes: dict[str, Any] = {"local_time": local, "zone": zone}
    if tx.learner.next_boundary_at is None:
        changes["next_boundary_at"] = first_boundary(local, zone, now)
    tx.update(**changes)
