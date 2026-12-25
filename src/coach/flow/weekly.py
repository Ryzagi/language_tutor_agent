"""The weekly note (2026-12-22): on Sunday from 18:00 to 21:59 on his own clock, a learner who answered at least one
question in the last seven days gets one short message about his week, built from his stored data. It is queued like the
reminder and is no action of his: his notebook, the open question, the reminder and the day stay as they are.

His week is the seven days up to the note, so what he answers on Sunday after it counts in the next one. A day with
answers is a weekday on his clock: last Sunday's evening and this Sunday's day are one, and there are never more than
seven."""

from collections.abc import Iterable
from datetime import UTC, datetime, time
from functools import cache
from zoneinfo import ZoneInfo, available_timezones

from coach.engine import plan
from coach.engine.notebook import PASSED_STATES, Notebook, progress_of
from coach.flow import friends, screens
from coach.flow.out import Send
from coach.render import texts
from coach.render.weekly import DAYS, Mistake, Practising, Week, note_screen
from coach.store import outbox, weekly
from coach.store.friends import completed_days
from coach.store.learners import LearnerTx

SUNDAY = 6
FROM, UNTIL = time(18, 0), time(22, 0)


def evening(now: datetime, zone: ZoneInfo) -> bool:
    """The clock in ``zone`` reads Sunday, from 18:00 up to 22:00, at ``now``."""
    local = now.astimezone(zone)
    return local.weekday() == SUNDAY and FROM <= local.time() < UNTIL


def evening_zones(now: datetime) -> list[str]:
    """Every time zone whose clock is in that evening at ``now``."""
    return [zone.key for zone in _zones() if evening(now, zone)]


async def queue(tx: LearnerTx, now: datetime) -> bool:
    """Queue his note when he is due one, checked again under his row's lock; whether it was queued. It waits in the
    outbox only until the evening ends: never at night, never on Monday."""
    learner, nb = tx.learner, tx.nb
    if (
        learner.onboarding_step != "done"
        or learner.blocked_at is not None
        or learner.quiet
        or not learner.weekly_note
        or (learner.weekly_note_at is not None and learner.weekly_note_at > now - weekly.APART)
        or learner.zone is None
        or nb is None
        or nb.paused
        or tx.course_away
        or not evening(now, ZoneInfo(learner.zone))
    ):
        return False
    week = await gather(tx, now)
    if week is None:
        return False
    zone = ZoneInfo(learner.zone)
    until = datetime.combine(now.astimezone(zone).date(), UNTIL, tzinfo=zone).astimezone(UTC)
    screen = note_screen(week, texts.of(learner.language_code), learner.lang)
    await outbox.enqueue(
        tx.conn, learner.id, "notice", [Send(screen)], learner_day=nb.day, due_at=now, expires_at=until
    )
    tx.update(weekly_note_at=now)
    tx.event("weekly_note")
    return True


async def gather(tx: LearnerTx, now: datetime) -> Week | None:
    """The facts of his last seven days; None when he answered nothing in them."""
    conn, learner, nb = tx.conn, tx.learner, tx.nb
    assert nb is not None and learner.zone is not None, "a learner past onboarding has a notebook and a zone"
    since, zone = now - weekly.WEEK, ZoneInfo(learner.zone)
    stored = await weekly.answers(conn, learner.id, since - weekly.WEEK, now)
    answers = [a for a in stored if a.at > since]
    if not answers:
        return None
    passed = await weekly.passed_themes(conn, learner.id, since, now)
    upcoming = plan.queue(nb, tx.content.tmap)
    day_done = nb.day in await completed_days(conn, learner.id)  # as the day card shows it: today is in the streak
    return Week(
        days=_weekdays((a.at for a in answers), zone),
        days_before=_weekdays((a.at for a in stored if a.at <= since), zone),
        answered=len(answers),
        right=sum(a.right for a in answers),
        streak=nb.streak.current + (1 if day_done else 0),
        learned=tuple(_title(tx, theme_id) for theme_id in passed if _still_passed(tx, nb, theme_id)),
        practising=_practising(tx, nb),
        mistake=await _mistake(tx, nb),
        next_title=_title(tx, upcoming[0]) if upcoming else None,
        place=await friends.place(tx, now),
    )


def switch(tx: LearnerTx, on: bool) -> str:
    """Turn his note ``on`` or off; the toast that says how it is set now. A second tap from an old profile message
    changes nothing and is told the same."""
    if tx.learner.weekly_note != on:
        tx.update(weekly_note=on)
    t = texts.of(tx.learner.language_code)
    toast: str = t.TOAST_WEEKLY_ON if on else t.TOAST_WEEKLY_OFF
    return toast


@cache
def _zones() -> tuple[ZoneInfo, ...]:
    return tuple(ZoneInfo(name) for name in sorted(available_timezones()))


def _weekdays(instants: Iterable[datetime], zone: ZoneInfo) -> int:
    return len({at.astimezone(zone).weekday() for at in instants})


def _title(tx: LearnerTx, theme_id: str) -> str:
    """A theme's title in his interface language, raw."""
    return tx.content.title(theme_id, texts.lang(tx.learner.language_code))


def _still_passed(tx: LearnerTx, nb: Notebook, theme_id: str) -> bool:
    """Passed and not reopened since: a topic that is back in his plan is not called learned. One of a language he has
    left since stays as he left it."""
    info = tx.content.themes.get(theme_id)
    if info is not None and info.lang != tx.learner.lang:
        return True
    p = nb.progress.get(theme_id)
    return p is not None and p.state in PASSED_STATES


def _practising(tx: LearnerTx, nb: Notebook) -> Practising | None:
    """The active theme with the highest counter, as his day card picks it."""
    themes = plan.active(nb)
    if not themes:
        return None
    theme_id = max(themes, key=lambda active: progress_of(nb, active).counter)
    return Practising(_title(tx, theme_id), progress_of(nb, theme_id).counter)


async def _mistake(tx: LearnerTx, nb: Notebook) -> Mistake | None:
    """The kind of mistake he made most in his last seven learner-days, as the statistics rank and name it."""
    ranked = screens.common_mistakes(nb, DAYS)
    if not ranked:
        return None
    owner, hits = ranked[0]
    return Mistake(_title(tx, owner), hits, await weekly.answered_serial(tx.conn, tx.learner.id, owner))
