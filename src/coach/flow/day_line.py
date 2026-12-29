"""The line that opens a learner's day: one thing of his own, over the day's first question, where his phone's
notification shows it (founder, 2026-12-29). A day with nothing to say has none.

It never names the theme, which would tell the answer. "Yesterday" is said only when he answered on yesterday's date by
his own clock: a set that comes in the evening is often answered the next morning, and one who chooses an evening hour
in the morning he joins has his second set the same day. Otherwise it is "last time"."""

from datetime import date, datetime, timedelta
from types import ModuleType
from zoneinfo import ZoneInfo

from coach.engine.notebook import ExerciseRequest, Notebook, Purpose
from coach.engine.rules import RULES
from coach.render import texts
from coach.store import stock
from coach.store.learners import LearnerTx

_STREAKS = frozenset({7, 14, 30, 50})  # the days in a row it speaks of, and every hundred
_ALMOST = 3  # right answers short of a learned theme from which it says so


async def day_line(tx: LearnerTx, req: ExerciseRequest) -> str:
    """The line over his day's first question, which ``req`` asks; the first that fits of: his second day, a round
    number of days in a row, a new theme after a learned one, the review of an old one, a theme almost learned, what he
    missed the last day. "" when none does."""
    nb, t = tx.nb, texts.of(tx.learner.language_code)
    if nb is None or nb.day == 1:
        return ""
    last = await stock.day_answers(tx, nb.day - 1, tx.learner.lang)
    when = t.DAY_LINE_YESTERDAY if last.at is not None and _days_ago(tx, last.at) == 1 else t.DAY_LINE_LAST_TIME
    if last.total and nb.day == 2:
        began = tx.learner.onboarding_at
        title = t.DAY_LINE_SAME_DATE if began is not None and _days_ago(tx, began) == 0 else t.DAY_LINE_SECOND_DAY
        text = t.DAY_LINE_SECOND.format(right=last.right, total=last.total, when=when)
        return f"{title} {text if last.right else t.DAY_LINE_SECOND_NONE}"
    if last.total and _round(nb.streak.current):
        streak: str = t.DAY_LINE_STREAK.format(days=nb.streak.current, next=nb.streak.current + 1)
        return streak
    return _theme_line(nb, req, t) or _missed_line(last.total - last.right, last.total, when, t)


def _theme_line(nb: Notebook, req: ExerciseRequest, t: ModuleType) -> str:
    """What the theme of ``req`` has to say: it is new and another was learned the day before, it was learned a week ago
    or more and is reviewed, or it is almost learned."""
    line, p = "", nb.progress.get(req.theme_id)
    if p is None:
        return line
    if req.purpose is Purpose.REVIEW and p.passed_on is not None and nb.day - p.passed_on >= 7:
        line = t.DAY_LINE_REVIEW.format(weeks=texts.weeks((nb.day - p.passed_on) // 7, t))
    elif req.show_rule_card and any(other.passed_on == nb.day - 1 for other in nb.progress.values()):
        line = t.DAY_LINE_NEW_THEME
    elif req.purpose is Purpose.MAIN and len(p.answer_days) >= RULES.min_answer_days - 1:
        left = RULES.pass_at - p.counter
        if 1 <= left <= _ALMOST:
            line = t.DAY_LINE_ALMOST_ONE if left == 1 else t.DAY_LINE_ALMOST.format(n=left)
    return line


def _missed_line(missed: int, total: int, when: str, t: ModuleType) -> str:
    if not missed:
        return ""
    if total == 1:
        only: str = t.DAY_LINE_MISSED_ONLY.format(when=when)
        return only
    forms = (t.DAY_LINE_MISSED_ONE, t.DAY_LINE_MISSED_FEW, t.DAY_LINE_MISSED_MANY)
    return texts.counted(missed, t, forms, total=total, when=when)


def _round(streak: int) -> bool:
    return streak in _STREAKS or (streak > 0 and streak % 100 == 0)


def _days_ago(tx: LearnerTx, at: datetime) -> int:
    """How many dates back ``at`` was, by his clock."""
    zone = ZoneInfo(tx.learner.zone or "UTC")
    today: date = tx.now.astimezone(zone).date()
    return (today - at.astimezone(zone).date()) // timedelta(days=1)
