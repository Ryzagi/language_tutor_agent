"""The numbers of the founder's report, read in one read-only transaction that sees one state of the database and locks
no row; and the marker that lets the worker send the report once a week.

A week is the 7 days before ``now``, and each number of it comes with the same number for the 7 days before those
(``Pair``). Nothing here reads a name, a chat or what a learner typed: an exercise written for an own topic comes
without its sentence, which could tell the topic. A learner who deleted his data is in no number."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from coach.store import forward
from coach.store.db import Conn, Pool
from coach.store.forward import Forwarded
from coach.store.server_errors import SERVER_ERROR
from coach.store.taps import TAP
from coach.store.topics import CUSTOM

WEEK = timedelta(days=7)
MIN_ANSWERS = 5  # an exercise with fewer answers is not judged
LOW_PERCENT = 40  # an exercise with a smaller share right is worth a look
MOST_LISTED = 5  # the exercises of each list
# The first answer's age from which a return can be judged: the learner-days asked about are over by then. Day 1 lasts
# up to 30 hours and a change of his time may make another day last up to 36.
NEXT_DAY_JUDGED = timedelta(days=3)
WEEK_LATER_JUDGED = timedelta(days=15)
COUNTED_EVENTS = ("friend_added", "weekly_note", "ask", "words_review")
_REPORT_LOCK = 0x6E756D62  # "numb": the advisory lock that lets one process at a time claim the week's report

# The learner-day an answer was given on. ``learner_day`` is the day the question was sent, and a late answer is always
# one to yesterday's question.
_DAY = "learner_day + case when late then 1 else 0 end"

_READ_ONLY = "set transaction isolation level repeatable read, read only"
_LEARNERS = """
select
  count(*) as learners,
  count(*) filter (where l.onboarding_step = 'done') as finished,
  count(*) filter (where (n.body ->> 'paused')::boolean) as paused,
  count(*) filter (where l.blocked_at is not null and not exists (
    select 1 from coach.event e where e.learner_id = l.id and e.kind = 'unblocked' and e.at >= l.blocked_at
  )) as blocked,
  count(*) filter (where l.language_code ilike 'en%%') as english,
  count(*) filter (where %(custom)s = any(l.interests) and l.custom_interest is not null) as own_topic,
  count(*) filter (where l.created_at >= %(week)s and l.created_at < %(now)s) as signed_up,
  count(*) filter (where l.created_at >= %(before)s and l.created_at < %(week)s) as signed_up_before
from coach.learner l
left join coach.notebook n on n.learner_id = l.id
"""
# The steps reached by the people who signed up in each week, up to the end of that same week: the week before is
# counted as it stood when it ended, so both groups had the same time.
_STEPS = """
with signed as (
  select id, created_at >= %(week)s as this_week,
    case when created_at >= %(week)s then %(now)s else %(week)s end as until
  from coach.learner
  where created_at >= %(before)s and created_at < %(now)s
)
select e.data ->> 'step' as step,
  count(distinct s.id) filter (where s.this_week) as week,
  count(distinct s.id) filter (where not s.this_week) as before
from signed s
join coach.event e on e.learner_id = s.id and e.kind = 'onboarding_step' and e.at < s.until
group by 1
"""
_COMING_BACK = f"""
with answer as (
  select learner_id, answered_at, {_DAY} as day
  from coach.sent
  where answered_at < %(as_of)s
), first as (
  select learner_id, min(day) as day, min(answered_at) as at from answer group by learner_id
), judged as (
  select f.at,
    exists (select 1 from answer a where a.learner_id = f.learner_id and a.day = f.day + 1) as next_day,
    exists (
      select 1 from answer a where a.learner_id = f.learner_id and a.day between f.day + 7 and f.day + 13
    ) as week_later
  from first f
)
select
  count(*) filter (where at <= %(next_day)s) as next_day_of,
  count(*) filter (where at <= %(next_day)s and next_day) as next_day,
  count(*) filter (where at <= %(week_later)s) as week_later_of,
  count(*) filter (where at <= %(week_later)s and week_later) as week_later
from judged
"""
_ACTIVITY = """
select
  answered_at >= %(week)s as this_week,
  count(*) as answers,
  count(*) filter (where outcome = 'right') as right_answers,
  count(*) filter (where outcome = 'wrong') as wrong_answers,
  count(*) filter (where outcome = 'dont_know') as dont_know,
  count(distinct learner_id) as learners
from coach.sent
where answered_at >= %(before)s and answered_at < %(now)s
group by 1
"""
_DAYS = f"""
select this_week, count(*) as days, percentile_cont(0.5) within group (order by answers) as median
from (
  select answered_at >= %(week)s as this_week, learner_id, {_DAY} as day, count(*) as answers
  from coach.sent
  where answered_at >= %(before)s and answered_at < %(now)s
  group by 1, 2, 3
) as day
group by this_week
"""
_EXERCISE = """
  e.id, e.theme_id, e.status = 'hidden' as hidden,
  case when e.interest like 'own-%%' then null else e.body ->> 'sentence' end as sentence
"""
# Each learner's first answer to an exercise alone: one he missed may come back until he gets it right. A sentence he built
# from its words is left out: that is harder than picking it, and what he built may be no option at all.
_JUDGED = """
with first_answer as (
  select distinct on (learner_id, exercise_id) exercise_id, option_index, outcome
  from coach.sent
  where answered_at is not null and built is null
  order by learner_id, exercise_id, serial
), judged as (
  select exercise_id, count(*) as answers, count(*) filter (where outcome = 'right') as right_answers
  from first_answer
  group by exercise_id
  having count(*) >= %(min_answers)s
)"""
_LOW = f"""{_JUDGED}
select {_EXERCISE}, j.answers, j.right_answers, null as wrong_option
from judged j
join coach.exercise e on e.id = j.exercise_id
where j.right_answers * 100 < %(low)s * j.answers and e.status = 'live'
order by j.right_answers::numeric / j.answers, j.answers desc, e.id
limit %(most)s
"""
_MISLEADING = f"""{_JUDGED}, chosen as (
  select exercise_id, max(times) as times
  from (
    select exercise_id, option_index, count(*) as times
    from first_answer
    where outcome = 'wrong'
    group by exercise_id, option_index
  ) as option
  group by exercise_id
)
select {_EXERCISE}, j.answers, j.right_answers, c.times as wrong_option
from judged j
join chosen c on c.exercise_id = j.exercise_id
join coach.exercise e on e.id = j.exercise_id
where c.times > j.right_answers and e.status = 'live'
order by (c.times - j.right_answers)::numeric / j.answers desc, j.answers desc, e.id
limit %(most)s
"""
_REPORTS = """
select count(*) filter (where at >= %(week)s) as week, count(*) filter (where at < %(week)s) as before
from coach.report
where at >= %(before)s and at < %(now)s
"""
_REPORTED = f"""
select {_EXERCISE}, r.week, r.before
from (
  select exercise_id, count(*) filter (where at >= %(week)s) as week, count(*) filter (where at < %(week)s) as before
  from coach.report
  where at >= %(before)s and at < %(now)s
  group by exercise_id
) as r
join coach.exercise e on e.id = r.exercise_id
where r.week > 0
order by r.week desc, r.before desc, e.id
limit %(most)s
"""
_WANTED = """
select data ->> 'lang' as lang,
  count(*) filter (where at >= %(week)s) as week,
  count(*) filter (where at >= %(before)s and at < %(week)s) as before,
  count(*) as ever
from coach.event
where kind = 'language_wanted' and at < %(now)s
group by 1
order by ever desc, lang
"""
# How the people of each week came: by an invite, by one of the founder's links, whose place it names, or neither.
_CAME = """
select coalesce(data ->> 'source', data ->> 'via') as place,
  count(*) filter (where at >= %(week)s) as week, count(*) filter (where at < %(week)s) as before
from coach.event
where kind = 'signup' and at >= %(before)s and at < %(now)s
group by 1
order by week desc, before desc, place
"""
_EVENTS = """
select kind, count(*) filter (where at >= %(week)s) as week, count(*) filter (where at < %(week)s) as before
from coach.event
where kind = any(%(kinds)s::text[]) and at >= %(before)s and at < %(now)s
group by kind
"""
_TAPS = """
select data ->> 'b' as label,
  count(*) filter (where at >= %(week)s) as week,
  count(*) filter (where at < %(week)s) as before
from coach.event
where kind = %(tap)s and at >= %(before)s and at < %(now)s
group by 1
order by week desc, before desc, label
"""
_SPEND = """
select split_part(run, '-', 1) as part,
  coalesce(sum(cost_usd) filter (where at >= %(week)s), 0) as week,
  coalesce(sum(cost_usd) filter (where at < %(week)s), 0) as before
from coach.ai_spend
where at >= %(before)s and at < %(now)s
group by 1
order by week desc, before desc, part
"""
# Every logger with an error in the week, and the errors that were too many to be recorded one by one.
_ERRORS = """
select data ->> 'logger' as logger, count(*) as errors,
  coalesce(sum((data ->> 'skipped')::bigint), 0)::bigint as skipped
from coach.event
where kind = %(server_error)s and learner_id is null and at >= %(week)s and at < %(now)s
group by 1
order by errors desc, logger
"""
_CLAIM = """
insert into coach.event (learner_id, at, kind, data)
select null, %(now)s, 'founder_report', jsonb_build_object('week', %(week)s::text)
where not exists (
  select 1 from coach.event where learner_id is null and kind = 'founder_report' and data ->> 'week' = %(week)s::text
)
returning id
"""


@dataclass(frozen=True)
class Pair:
    """A number of the week, and the same number for the 7 days before it."""

    week: int = 0
    before: int = 0


@dataclass(frozen=True)
class Share:
    """``part`` of a group of ``of``."""

    part: int = 0
    of: int = 0


@dataclass(frozen=True)
class ExerciseLine:
    id: int
    theme_id: str
    sentence: str | None  # None for one written for an own topic
    hidden: bool  # no longer served to anyone
    answers: int
    right: int
    wrong_option: int | None = None  # how often its most chosen wrong option was chosen, in the list that asks it


@dataclass(frozen=True)
class ReportedLine:
    id: int
    theme_id: str
    sentence: str | None
    hidden: bool
    reports: Pair


@dataclass(frozen=True)
class Wanted:
    lang: str
    taps: Pair
    ever: int


@dataclass(frozen=True)
class Came:
    place: str  # invite, direct, link, or the place a link of the founder's names
    people: Pair


@dataclass(frozen=True)
class Tapped:
    label: str  # one of ``coach.bot.taps.LABELS``
    taps: Pair


@dataclass(frozen=True)
class Spend:
    part: str  # the run's name before its first "-"
    week: Decimal
    before: Decimal


@dataclass(frozen=True)
class Errors:
    """The errors the two processes recorded in the week."""

    total: int = 0
    loggers: tuple[tuple[str, int], ...] = ()  # every logger with its errors, the most first
    skipped: int = 0  # not recorded, for being too many or because the database failed


@dataclass(frozen=True)
class Numbers:
    now: datetime  # the end of the week
    learners: int = 0  # everyone who signed up and did not delete his data
    finished: int = 0
    paused: int = 0
    blocked: int = 0
    english: int = 0  # the learners whose interface is in English
    own_topic: int = 0
    signed_up: Pair = Pair()
    active: Pair = Pair()  # the learners with an answer
    came: tuple[Came, ...] = ()  # the week's most first; one who deleted his data since is not in it
    steps: Mapping[str, Pair] = field(default_factory=dict)  # by onboarding step; one nobody reached may be missing
    next_day: Share = Share()
    next_day_before: Share = Share()  # as it stood 7 days ago
    week_later: Share = Share()
    week_later_before: Share = Share()
    answers: Pair = Pair()
    right: Pair = Pair()
    wrong: Pair = Pair()
    dont_know: Pair = Pair()
    learner_days: Pair = Pair()
    median: float | None = None  # the answers on a learner-day; None in a week without any
    median_before: float | None = None
    low: tuple[ExerciseLine, ...] = ()
    misleading: tuple[ExerciseLine, ...] = ()
    reports: Pair = Pair()
    reported: tuple[ReportedLine, ...] = ()
    wanted: tuple[Wanted, ...] = ()
    events: Mapping[str, Pair] = field(default_factory=dict)  # by kind, of ``COUNTED_EVENTS``; a missing one is 0
    tapped: tuple[Tapped, ...] = ()  # every button and command tapped in either week, the week's most tapped first
    spend: tuple[Spend, ...] = ()
    errors: Errors = Errors()
    forwarded: Forwarded | None = None  # None: forwarding to PostHog is off


async def read(pool: Pool, now: datetime, *, posthog: bool = False) -> Numbers:
    """The numbers of the week that ends at ``now``; those of PostHog are read only when ``posthog``."""
    params: dict[str, Any] = {
        "now": now,
        "week": now - WEEK,
        "before": now - 2 * WEEK,
        "custom": CUSTOM,
        "min_answers": MIN_ANSWERS,
        "low": LOW_PERCENT,
        "most": MOST_LISTED,
        "kinds": list(COUNTED_EVENTS),
        "tap": TAP,
        "server_error": SERVER_ERROR,
    }
    async with pool.connection() as conn, conn.transaction():
        await conn.execute(_READ_ONLY)
        (people,) = await _rows(conn, _LEARNERS, params)
        steps = await _rows(conn, _STEPS, params)
        next_day, week_later = await _coming_back(conn, now)
        next_day_before, week_later_before = await _coming_back(conn, now - WEEK)
        activity = {row["this_week"]: row for row in await _rows(conn, _ACTIVITY, params)}
        days = {row["this_week"]: row for row in await _rows(conn, _DAYS, params)}
        low = await _rows(conn, _LOW, params)
        misleading = await _rows(conn, _MISLEADING, params)
        (reports,) = await _rows(conn, _REPORTS, params)
        reported = await _rows(conn, _REPORTED, params)
        wanted = await _rows(conn, _WANTED, params)
        events = await _rows(conn, _EVENTS, params)
        came = await _rows(conn, _CAME, params)
        tapped = await _rows(conn, _TAPS, params)
        spend = await _rows(conn, _SPEND, params)
        errors = await _rows(conn, _ERRORS, params)
        forwarded = await forward.counts(conn, now, WEEK) if posthog else None

    def both(rows: Mapping[bool, Mapping[str, Any]], column: str) -> Pair:
        return Pair(*(rows[this][column] if this in rows else 0 for this in (True, False)))

    return Numbers(
        now=now,
        learners=people["learners"],
        finished=people["finished"],
        paused=people["paused"],
        blocked=people["blocked"],
        english=people["english"],
        own_topic=people["own_topic"],
        signed_up=Pair(people["signed_up"], people["signed_up_before"]),
        active=both(activity, "learners"),
        came=tuple(Came(row["place"], Pair(row["week"], row["before"])) for row in came if row["place"]),
        steps={row["step"]: _pair(row) for row in steps},
        next_day=next_day,
        next_day_before=next_day_before,
        week_later=week_later,
        week_later_before=week_later_before,
        answers=both(activity, "answers"),
        right=both(activity, "right_answers"),
        wrong=both(activity, "wrong_answers"),
        dont_know=both(activity, "dont_know"),
        learner_days=both(days, "days"),
        median=days[True]["median"] if True in days else None,
        median_before=days[False]["median"] if False in days else None,
        low=tuple(_exercise(row) for row in low),
        misleading=tuple(_exercise(row) for row in misleading),
        reports=_pair(reports),
        reported=tuple(
            ReportedLine(row["id"], row["theme_id"], row["sentence"], row["hidden"], _pair(row)) for row in reported
        ),
        wanted=tuple(Wanted(row["lang"], _pair(row), row["ever"]) for row in wanted),
        events={row["kind"]: _pair(row) for row in events},
        tapped=tuple(Tapped(row["label"], _pair(row)) for row in tapped),
        spend=tuple(Spend(row["part"], row["week"], row["before"]) for row in spend),
        errors=Errors(
            total=sum(row["errors"] for row in errors),
            loggers=tuple((row["logger"], row["errors"]) for row in errors),
            skipped=sum(row["skipped"] for row in errors),
        ),
        forwarded=forwarded,
    )


async def claim_week(pool: Pool, week: str, now: datetime) -> bool:
    """Mark the report of the ISO week ``week`` as handled, committed before this returns: true only for the first call
    of the week, by any process."""
    async with pool.connection() as conn, conn.transaction():
        await conn.execute("select pg_advisory_xact_lock(%s)", (_REPORT_LOCK,))
        return await (await conn.execute(_CLAIM, {"now": now, "week": week})).fetchone() is not None


async def _rows(conn: Conn, query: str, params: Mapping[str, Any]) -> list[dict[str, Any]]:
    return await (await conn.execute(query, params)).fetchall()


async def _coming_back(conn: Conn, as_of: datetime) -> tuple[Share, Share]:
    """The learners who answered on the learner-day after their first answer's, and those who answered on any of the
    seventh to thirteenth learner-days after it, as known at ``as_of``; each of the learners whose first answer was
    then old enough for those days to be over, whether they still use the bot or not."""
    params = {"as_of": as_of, "next_day": as_of - NEXT_DAY_JUDGED, "week_later": as_of - WEEK_LATER_JUDGED}
    (row,) = await _rows(conn, _COMING_BACK, params)
    return Share(row["next_day"], row["next_day_of"]), Share(row["week_later"], row["week_later_of"])


def _pair(row: Mapping[str, Any]) -> Pair:
    return Pair(row["week"], row["before"])


def _exercise(row: Mapping[str, Any]) -> ExerciseLine:
    return ExerciseLine(
        id=row["id"],
        theme_id=row["theme_id"],
        sentence=row["sentence"],
        hidden=row["hidden"],
        answers=row["answers"],
        right=row["right_answers"],
        wrong_option=row["wrong_option"],
    )
