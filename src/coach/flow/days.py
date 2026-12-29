"""A learner's days: the boundary at which his next day opens, the catch-up that opens every day crossed since his last
action, and a change of his daily time.

The first boundary is the first instant his wall clock reads his time at least 6 hours after onboarding ends, so day 1
lasts 6 to 30 hours: a learner who signs up at night and picks a time around noon is asked again that same day. (Under
a 12-hour minimum one who signed up at 02:00 for 12:30 heard nothing for 34 hours, 2026-12-23.) Every later boundary
is the first such instant at least 12 hours after the one before, so a time change keeps the boundary already
scheduled, tonight at the old time and from tomorrow at the new one, and never makes a day of a few night hours."""

from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import Any

from coach.engine.effects import LevelUpCheckOffer, MoveDownOffer, StreakChanged
from coach.engine.schedule import next_notification, zone_ok
from coach.engine.session import begin_day
from coach.store import stock
from coach.store.learners import LearnerTx

_SHORTEST_FIRST_DAY = timedelta(hours=6)
_SHORTEST_DAY = timedelta(hours=12)


@dataclass(frozen=True)
class Catchup:
    days: int  # boundaries crossed by this call
    was_quiet: bool  # he was quiet or blocked when the call began


def first_boundary(local: time, zone: str, after: datetime) -> datetime:
    """The boundary that ends day 1: the first instant at which the wall clock in ``zone`` reads ``local``, at least
    6 hours after ``after``, when his onboarding ended."""
    return _boundary(local, zone, after, _SHORTEST_FIRST_DAY)


def next_boundary(local: time, zone: str, boundary: datetime) -> datetime:
    """The boundary after ``boundary``: the first instant at which the wall clock in ``zone`` reads ``local``, at
    least 12 hours after it."""
    return _boundary(local, zone, boundary, _SHORTEST_DAY)


def _boundary(local: time, zone: str, after: datetime, shortest: timedelta) -> datetime:
    return next_notification(local, zone, after + shortest - timedelta(microseconds=1))


async def advance(tx: LearnerTx, now: datetime) -> Catchup:
    """Open every day whose boundary is at or before ``now``, one ``begin_day`` each, and schedule the next boundary.
    The catch-up is returned and stored in ``tx.catchup``. Nothing happens before he has a notebook and a boundary.
    While his course is away the boundaries go by and no day opens: he could not answer, so none is missed."""
    learner = tx.learner
    was_quiet = learner.quiet or learner.blocked_at is not None
    boundary = learner.next_boundary_at
    crossed = 0
    if tx.nb is not None and boundary is not None:
        assert learner.local_time is not None and learner.zone is not None, "a boundary is set with his time and zone"
        note: dict[str, Any] | None = None
        if tx.course_away and boundary <= now:
            while boundary <= now:
                boundary = next_boundary(learner.local_time, learner.zone, boundary)
            tx.update(next_boundary_at=boundary)
        while boundary <= now:
            done = learner.course_done_day == tx.nb.day  # the day's set, in a language he left that day
            answered = learner.course_answered_day == tx.nb.day
            tx.nb, effects = begin_day(tx.nb, tx.content.tmap, done=done, answered=answered)
            tx.call("begin_day", **{k: True for k, v in (("done", done), ("answered", answered)) if v})
            for effect in effects:
                if isinstance(effect, StreakChanged) and (effect.broken or effect.freeze_used):
                    note = {"broken": effect.broken, "freeze_used": effect.freeze_used, "longest": tx.nb.streak.longest}
                elif isinstance(effect, MoveDownOffer):
                    tx.event("offer", offer="down", to=effect.to.label)
                elif isinstance(effect, LevelUpCheckOffer):
                    tx.event("offer", offer="up", to=effect.to.label)
            boundary = next_boundary(learner.local_time, learner.zone, boundary)
            crossed += 1
        if crossed:
            tx.update(next_boundary_at=boundary)
            if note is not None:
                tx.update(streak_note=note)
            await stock.expire_before(tx, tx.nb.day - 1)  # yesterday's questions stay answerable
    catchup = Catchup(days=crossed, was_quiet=was_quiet)
    tx.catchup = catchup
    return catchup


async def reschedule(tx: LearnerTx, local: time, zone: str, now: datetime, *, anew: bool = False) -> None:
    """Store his daily time and zone; ValueError for a zone that ``zone_ok`` rejects. The boundary is set when he has
    none, and ``anew`` when he first tells his time and zone, which were assumed until then: at least 6 hours away. A
    later change keeps the boundary already scheduled."""
    if not zone_ok(zone):
        raise ValueError(f"unknown time zone: {zone!r}")
    changes: dict[str, Any] = {"local_time": local, "zone": zone}
    if anew or tx.learner.next_boundary_at is None:
        changes["next_boundary_at"] = first_boundary(local, zone, now)
    tx.update(**changes)
