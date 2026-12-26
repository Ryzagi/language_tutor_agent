"""Reports of faulty exercises, and the quality bar (spec §14): an exercise is hidden for everyone after a second
learner's report, or when 3 of its first 5 strong answers are wrong. A reporter never sees the exercise again either
way: ``stock.reserve`` skips any exercise he reported."""

from coach.engine.notebook import Outcome
from coach.store.learners import LearnerTx

REPORTS_PER_DAY = 3  # §14 Reports: the reports that take effect per learner-day
STRONG_COUNTER = 10  # §14 Quality bar (default): an answer given at this counter or above is strong
FIRST_STRONG = 5  # §14 Quality bar (default): the strong answers read
WRONG_TO_HIDE = 3  # §14 Quality bar (default): wrong answers among them that hide the exercise

_REPORTED = "select 1 from coach.report where learner_id = %(learner)s and exercise_id = %(exercise)s"
_LOCK_EXERCISE = "select id from coach.exercise where id = %(exercise)s for update"
_INSERT = (
    "insert into coach.report (learner_id, exercise_id, option_index, at)"
    " values (%(learner)s, %(exercise)s, %(option)s, %(now)s)"
)
_HIDE_REPORTED = (
    "update coach.exercise set status = 'hidden'"
    " where id = %(exercise)s and (select count(*) from coach.report where exercise_id = %(exercise)s) >= 2"
)
_STRONG_OUTCOMES = (  # each learner's first answer to it alone: one who missed it is sent it again
    "select outcome from coach.sent s"
    " where exercise_id = %s and answered_at is not null and built is null and (purpose = 'review' or counter_before >= %s)"
    " and not exists (select 1 from coach.sent b where b.learner_id = s.learner_id and b.exercise_id = s.exercise_id"
    " and b.serial < s.serial and b.answered_at is not null)"
    " order by answered_at, learner_id"
    " limit %s"
)
_HIDE = "update coach.exercise set status = 'hidden' where id = %s"


async def add(tx: LearnerTx, exercise_id: int, option_index: int | None) -> str:
    """His report of the exercise, with the option he chose (None for "I don't know"): "again" when he reported it
    before, "cap" when his reports of this learner-day are used up (neither writes anything), else "ok". A second
    report that takes effect hides the exercise for everyone."""
    assert tx.nb is not None, "a report names a question sent to him, so he has a notebook"
    params = {"learner": tx.learner.id, "exercise": exercise_id, "option": option_index, "now": tx.now}
    if await (await tx.conn.execute(_REPORTED, params)).fetchone() is not None:
        return "again"
    day = tx.nb.day
    taken = tx.learner.reports_count if tx.learner.reports_day == day else 0
    if taken >= REPORTS_PER_DAY:
        return "cap"
    await tx.conn.execute(_LOCK_EXERCISE, params)  # two learners reporting it at once are counted one after the other
    await tx.conn.execute(_INSERT, params)
    await tx.conn.execute(_HIDE_REPORTED, params)
    tx.update(reports_day=day, reports_count=taken + 1)
    return "ok"


async def auto_hide(tx: LearnerTx, exercise_id: int) -> None:
    """Hide the exercise for everyone when at least 3 of its first 5 strong answers (a review, or an answer at a
    counter of 10 or more) were not right; "I don't know" counts as wrong (§9). A learner's answers to a repeat of it are
    not read, nor is a sentence he built from its words, which is harder than picking it."""
    rows = await (await tx.conn.execute(_STRONG_OUTCOMES, (exercise_id, STRONG_COUNTER, FIRST_STRONG))).fetchall()
    if sum(row["outcome"] != Outcome.RIGHT.value for row in rows) >= WRONG_TO_HIDE:
        await tx.conn.execute(_HIDE, (exercise_id,))
