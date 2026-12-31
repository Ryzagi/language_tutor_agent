"""The worker's tick (§17, §20): four passes over the learners, each queueing his messages in the outbox inside his
own transaction. The day's first question once his boundary has passed, with the missed-days notice and the quiet
from seven missed days, and once the notice that his own topic was rejected; one reminder a day while the planned set is unfinished; one follow-up 24 hours after he left
the start flow; on Sunday evening the weekly note (``coach.flow.weekly``). Each learner's row is checked again under
its lock, so a tick never races his own taps or another tick, and one learner's error never stops the pass. Every message is in the interface language of the learner it is
queued for (``texts.of``). A learner without a chat, who started in the phone app, is in none of the passes: his days
move when he opens the app."""

import html
import logging
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, fields
from datetime import UTC, datetime, time, timedelta
from types import ModuleType
from typing import Any
from zoneinfo import ZoneInfo

import psycopg

from coach.engine.session import next_request
from coach.flow import daily, days, weekly
from coach.flow.day_line import day_line
from coach.flow.out import BLUE, Button, Screen, Send
from coach.render import texts
from coach.render.callbacks import Menu, Misc
from coach.store import outbox
from coach.store.content import ContentCache
from coach.store.db import Pool
from coach.store.learners import LearnerTx, by_id_tx
from coach.store.topics import untold_rejection
from coach.store.weekly import DUE as _WEEKLY

log = logging.getLogger(__name__)

NOTICE_AFTER_MISSED = 3
QUIET_AFTER_MISSED = 7
REMINDER_BEFORE = timedelta(hours=4)
REMINDER_EVENING = time(21, 0)
NIGHT_FROM, NIGHT_UNTIL = time(22, 0), time(8, 0)
FOLLOWUP_AFTER = timedelta(hours=24)

_FIRST_QUESTION = """
select id from coach.learner
 where onboarding_step = 'done' and blocked_at is null and chat_id is not null and not quiet
   and next_boundary_at is not null
   and (next_boundary_at <= %(now)s or notified_day < day)
 order by id
"""
_REMINDER = """
select id, next_boundary_at, zone, notified_at from coach.learner
 where onboarding_step = 'done' and blocked_at is null and chat_id is not null and not quiet
   and next_boundary_at > %(now)s
   and notified_day = day and reminder_day < day and notified_at is not null
 order by id
"""
_FOLLOWUP = """
select id from coach.learner
 where onboarding_step <> 'done' and not followup_sent and blocked_at is null and chat_id is not null
   and onboarding_at <= %(now)s - interval '24 hours'
 order by id
"""


def _missed_screen(t: ModuleType) -> Screen:
    """The missed-days notice with its three choices."""
    return Screen(
        t.MISSED_NOTICE,
        rows=tuple(
            (Button(text, Misc(k="missed", v=choice).pack()),)
            for text, choice in ((t.MISSED_PAUSE, "pause"), (t.MISSED_TIME, "time"), (t.MISSED_FEWER, "fewer"))
        ),
    )


def _followup_screen(t: ModuleType) -> Screen:
    """The follow-up to a learner who left the start flow, with the button that goes on with it."""
    return Screen(t.FOLLOWUP, rows=((Button(t.FOLLOWUP_CONTINUE, Misc(k="cont", v="1").pack(), colour=BLUE),),))


@dataclass(frozen=True)
class TickStats:
    advanced: int  # learners whose day moved
    questions: int
    notices: int  # the missed-days notices, the day cards of days with nothing to serve, the rejected topics
    reminders: int
    followups: int
    quieted: int
    weekly_notes: int = 0


_Pass = Callable[[LearnerTx, datetime], Awaitable[Counter[str]]]
_Due = Callable[[Mapping[str, Any], datetime], bool]  # from the row of a pass's select: whether he is opened at all


def _always(row: Mapping[str, Any], now: datetime) -> bool:
    return True


def _reminder_due(row: Mapping[str, Any], now: datetime) -> bool:
    """Whether his reminder's instant has come, by his row alone. He waits for it most of his day, a tick comes every
    20 seconds, and opening him reads his whole notebook: so he is opened only once it has come."""
    if row["zone"] is None:
        return False
    at = _reminder_at(row["next_boundary_at"], row["zone"], row["notified_at"])
    return at is not None and at <= now and not _night(now, row["zone"])


def _is_due(due: _Due, row: Mapping[str, Any], now: datetime) -> bool:
    """``due`` of his row; a row it cannot read (a zone this machine no longer knows) is his fault alone, logged, and
    he is left for the next tick, so the others of the pass are still served."""
    try:
        return due(row, now)
    except Exception:
        log.exception("the tick could not tell whether learner %s is due", row["id"])
        return False


async def tick(pool: Pool, contents: ContentCache, now: datetime) -> TickStats:
    """One run of the four passes at ``now``; what each queued or changed, counted once his transaction committed."""
    total: Counter[str] = Counter()
    passes: tuple[tuple[str, _Pass, _Due], ...] = (
        (_FIRST_QUESTION, _first_question, _always),
        (_REMINDER, _reminder, _reminder_due),
        (_FOLLOWUP, _followup, _always),
        (_WEEKLY, _weekly_note, _always),
    )
    params = {"now": now, "evening_zones": weekly.evening_zones(now)}
    for select, handle, due in passes:
        async with pool.connection() as conn:
            rows = await (await conn.execute(select, params)).fetchall()
        for learner_id in [row["id"] for row in rows if _is_due(due, row, now)]:
            try:
                async with by_id_tx(pool, contents, learner_id, now) as tx:
                    counted: Counter[str] = Counter() if tx is None else await handle(tx, now)
            except Exception:
                log.exception("the tick failed for learner %s", learner_id)
                continue
            total.update(counted)
    return TickStats(**{f.name: total[f.name] for f in fields(TickStats)})


async def _first_question(tx: LearnerTx, now: datetime) -> Counter[str]:
    """Open the days his boundary crossed and queue the day's first question, or, when nothing can be served, the day
    card; after the question, once per learner and topic, the notice that his own topic was rejected; the missed-days
    notice once per silent stretch; quiet from seven missed days. Only a day that opens here makes him quiet: one he
    opened himself, by a command or in the phone app, ends his silence, and he is asked as anyone else is. A paused
    learner's day is marked handled with nothing sent."""
    counted: Counter[str] = Counter()
    learner = tx.learner
    if (
        learner.onboarding_step != "done"
        or learner.blocked_at is not None
        or learner.quiet
        or learner.next_boundary_at is None
        or tx.nb is None
    ):
        return counted
    t = texts.of(learner.language_code)
    crossed = (await days.advance(tx, now)).days > 0
    if crossed:
        counted["advanced"] += 1
    if tx.course_away:
        return counted  # nothing can be asked: the day waits, and is served when his course is back
    nb = tx.nb
    if tx.learner.notified_day >= nb.day:
        return counted  # his own action or another tick handled this day
    queued = False
    if nb.paused:
        pass
    elif crossed and nb.missed_days >= QUIET_AFTER_MISSED:
        tx.update(quiet=True)
        counted["quieted"] += 1
    else:
        if nb.today.open is None:
            got = await daily.reserve_open(tx, "next_request", lambda n: next_request(n, tx.content.tmap))
            if got is not None:
                req, sent = got
                header = await daily.first_question_header(tx) or await day_line(tx, req, sent.exercise.interest)
                sends = await daily.question_outs(tx, req, sent, header=header)  # sets notified_day, notified_at
                await _enqueue(tx, "question", sends, nb.day, now, serial=sent.serial)
                queued = True
                counted["questions"] += 1
                rejected = await _untold_rejection(tx)
                if rejected is not None:
                    notice = Screen(t.TOPIC_REJECTED.format(topic=html.escape(rejected)))
                    await _enqueue(tx, "notice", [Send(notice)], nb.day, now)
                    counted["notices"] += 1
            elif tx.learner.day_card_day < nb.day:  # every planned slot was skipped: nothing could be served (§15)
                card = [o for o in await daily.day_end(tx) if isinstance(o, Send)]
                await _enqueue(tx, "notice", card, nb.day, now)
                counted["notices"] += 1
        if nb.missed_days >= NOTICE_AFTER_MISSED and tx.learner.missed_notice_day <= nb.day - nb.missed_days:
            # once per silent stretch, even when the worker slept through the third boundary
            await _enqueue(tx, "notice", [Send(_missed_screen(t))], nb.day, now)
            tx.update(missed_notice_day=nb.day)
            counted["notices"] += 1
    if not queued:
        tx.update(notified_day=nb.day, notified_at=None)  # handled with no question: no reminder today
    return counted


async def _untold_rejection(tx: LearnerTx) -> str | None:
    """``untold_rejection`` under a savepoint: a database error there is logged, by its class, and loses the notice
    alone, never the question queued before it in the same transaction."""
    try:
        async with tx.conn.transaction():
            return await untold_rejection(tx)
    except psycopg.Error as error:
        log.warning(
            "the rejected-topic notice of learner %s could not be read, %s", tx.learner.id, type(error).__name__
        )
        return None


async def _reminder(tx: LearnerTx, now: datetime) -> Counter[str]:
    """One reminder on his day while the planned set is unfinished, at its instant and never at night. At that instant
    his day is marked as looked at, reminded or not (the set done, a pause, a day done in a language he left today, a
    course that is away), so that no later tick of the day opens him again."""
    counted: Counter[str] = Counter()
    learner, nb = tx.learner, tx.nb
    if (
        learner.onboarding_step != "done"
        or learner.blocked_at is not None
        or learner.quiet
        or learner.next_boundary_at is None
        or learner.next_boundary_at <= now
        or learner.notified_at is None
        or learner.zone is None
        or nb is None
        or learner.notified_day != nb.day
        or learner.reminder_day >= nb.day
    ):
        return counted
    at = _reminder_at(learner.next_boundary_at, learner.zone, learner.notified_at)
    if at is None or at > now or _night(now, learner.zone):
        return counted
    today = nb.today
    left = today.main_slots + today.side_slots - today.answered - today.skipped
    done_elsewhere = learner.course_done_day == nb.day  # his day is done, in a language he left today
    if left > 0 and not nb.paused and not tx.course_away and not done_elsewhere:
        t = texts.of(learner.language_code)
        # the menu's button: one tap to the question
        question = Button(t.MENU_BUTTON_TODAY, Menu(k="today").pack(), colour=BLUE)
        await _enqueue(tx, "reminder", [Send(Screen(t.REMINDER.format(left=left), ((question,),)))], nb.day, now)
        counted["reminders"] += 1
    tx.update(reminder_day=nb.day)
    return counted


async def _followup(tx: LearnerTx, now: datetime) -> Counter[str]:
    """One message 24 hours after he left the start flow, offering to go on (§7). He has no boundary yet, so it goes
    out once, ever."""
    counted: Counter[str] = Counter()
    learner = tx.learner
    if (
        learner.onboarding_step == "done"
        or learner.followup_sent
        or learner.blocked_at is not None
        or learner.onboarding_at is None
        or learner.onboarding_at > now - FOLLOWUP_AFTER
    ):
        return counted
    await outbox.enqueue(
        tx.conn,
        learner.id,
        "notice",
        [Send(_followup_screen(texts.of(learner.language_code)))],
        learner_day=learner.day,
        due_at=now,
        expires_at=now + FOLLOWUP_AFTER,
    )
    tx.update(followup_sent=True)
    counted["followups"] += 1
    return counted


async def _weekly_note(tx: LearnerTx, now: datetime) -> Counter[str]:
    """The note about his week, once a week on his Sunday evening."""
    return Counter(weekly_notes=int(await weekly.queue(tx, now)))


async def _enqueue(
    tx: LearnerTx, kind: str, sends: list[Send], learner_day: int, now: datetime, *, serial: int | None = None
) -> None:
    """Queue ``sends`` for him, due now and kept until his next boundary."""
    assert tx.learner.next_boundary_at is not None, "a learner past onboarding has a boundary"
    await outbox.enqueue(
        tx.conn,
        tx.learner.id,
        kind,
        sends,
        learner_day=learner_day,
        due_at=now,
        expires_at=tx.learner.next_boundary_at,
        serial=serial,
    )


def _night(at: datetime, zone: str) -> bool:
    t = at.astimezone(ZoneInfo(zone)).time()
    return t >= NIGHT_FROM or t < NIGHT_UNTIL


def _reminder_at(boundary: datetime, zone: str, notified_at: datetime) -> datetime | None:
    """Four hours before his boundary; one that falls at night moves to 21:00 on the evening before it. None when that
    is under four hours after the day's question."""
    at = boundary - REMINDER_BEFORE
    if _night(at, zone):  # 21:00 local on the evening before the boundary
        evening = boundary.astimezone(ZoneInfo(zone)).date() - timedelta(days=1)
        at = datetime.combine(evening, REMINDER_EVENING, tzinfo=ZoneInfo(zone)).astimezone(UTC)
    return at if at >= notified_at + REMINDER_BEFORE else None  # never under 4 hours after the day's question
