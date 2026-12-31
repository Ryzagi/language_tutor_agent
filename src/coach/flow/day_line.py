"""The line that opens a learner's day: one thing of his own, over the day's first question, where his phone's
notification shows it (founder, 2026-12-29). A day with nothing to say has none.

It never names the theme, which would tell the answer. "Yesterday" is said only when he answered on yesterday's date by
his own clock: a set that comes in the evening is often answered the next morning, and one who chooses an evening hour
in the morning he joins has his second set the same day. Otherwise it is "last time"."""

from datetime import date, datetime, timedelta
from types import ModuleType
from zoneinfo import ZoneInfo

from coach.content.model import INTERESTS
from coach.engine.notebook import ExerciseRequest, Notebook, Purpose
from coach.engine.rules import RULES
from coach.render import day_tails, texts
from coach.store import stock
from coach.store.learners import LearnerTx

_STREAKS = frozenset({7, 14, 30, 50})  # the days in a row it speaks of, and every hundred
_ALMOST = 3  # right answers short of a learned theme from which it says so


async def day_line(tx: LearnerTx, req: ExerciseRequest, interest: str) -> str:
    """The line over his day's first question, which ``req`` asks with an exercise of ``interest``; the first that fits
    of: his second day, a round number of days in a row, a new theme after a learned one, the review of an old one, a
    theme almost learned, what he missed the last time. "" when none does. It ends in the words of one of his topics."""
    nb, t = tx.nb, texts.of(tx.learner.language_code)
    if nb is None or nb.day == 1:
        return ""
    last = await stock.day_answers(tx, nb.day - 1, tx.learner.lang)
    when = t.DAY_LINE_YESTERDAY if last.at is not None and _days_ago(tx, last.at) == 1 else t.DAY_LINE_LAST_TIME
    streak = nb.streak.current
    said: tuple[str, str] | None  # the fact, and the situation its ending is for
    if last.total and nb.day == 2:
        began = tx.learner.onboarding_at
        title = t.DAY_LINE_SAME_DATE if began is not None and _days_ago(tx, began) == 0 else t.DAY_LINE_SECOND_DAY
        text = t.DAY_LINE_SECOND.format(right=last.right, total=last.total, when=when)
        said = f"{title} {text if last.right else t.DAY_LINE_SECOND_NONE}", day_tails.SECOND
    elif last.total and _round(streak):
        said = t.DAY_LINE_STREAK.format(days=streak), day_tails.STREAK
    else:
        said = _of_theme(nb, req, t) or _of_missed(last.total - last.right, last.total, when, t)
    if said is None:
        return ""
    fact, situation = said
    return f"{fact} {day_tails.tail(_topic(tx, nb, interest), situation, nb.day, t, next=streak + 1)}"


def _topic(tx: LearnerTx, nb: Notebook, interest: str) -> str:
    """The topic whose words end the line: the question's own ``interest`` when he chose it, so the two go together;
    over a question of no topic of his, his topics in turn by the day. An own topic has no words here, nor have the
    games where their names are hidden: the general ones stand for them."""
    his, interest = tx.topics, tx.topic(interest)
    if interest in his or interest not in INTERESTS:
        topic = interest
    else:
        topic = his[nb.day % len(his)] if his else day_tails.GENERAL
    return topic if topic in day_tails.TAILS else day_tails.GENERAL


def _of_theme(nb: Notebook, req: ExerciseRequest, t: ModuleType) -> tuple[str, str] | None:
    """What the theme of ``req`` has to say: it is new and another was learned the day before, it was learned a week ago
    or more and is reviewed, or it is almost learned."""
    p = nb.progress.get(req.theme_id)
    if p is None:
        return None
    if req.purpose is Purpose.REVIEW and p.passed_on is not None and nb.day - p.passed_on >= 7:
        return t.DAY_LINE_REVIEW.format(weeks=texts.weeks((nb.day - p.passed_on) // 7, t)), day_tails.REVIEW
    if req.show_rule_card and any(other.passed_on == nb.day - 1 for other in nb.progress.values()):
        return t.DAY_LINE_NEW_THEME, day_tails.NEW_THEME
    left = RULES.pass_at - p.counter
    if req.purpose is Purpose.MAIN and len(p.answer_days) >= RULES.min_answer_days - 1 and 1 <= left <= _ALMOST:
        return t.DAY_LINE_ALMOST_ONE if left == 1 else t.DAY_LINE_ALMOST.format(n=left), day_tails.ALMOST
    return None


def _of_missed(missed: int, total: int, when: str, t: ModuleType) -> tuple[str, str] | None:
    if not missed:
        return None
    if total == 1:
        return t.DAY_LINE_MISSED_ONLY.format(when=when), day_tails.MISSED
    forms = (t.DAY_LINE_MISSED_ONE, t.DAY_LINE_MISSED_FEW, t.DAY_LINE_MISSED_MANY)
    return texts.counted(missed, t, forms, total=total, when=when), day_tails.MISSED


def _round(streak: int) -> bool:
    return streak in _STREAKS or (streak > 0 and streak % 100 == 0)


def _days_ago(tx: LearnerTx, at: datetime) -> int:
    """How many dates back ``at`` was, by his clock."""
    zone = ZoneInfo(tx.learner.zone or "UTC")
    today: date = tx.now.astimezone(zone).date()
    return (today - at.astimezone(zone).date()) // timedelta(days=1)
