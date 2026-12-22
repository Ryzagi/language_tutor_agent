"""The Report button under an explanation (spec §14 Reports): his report of the question he answered, answered with a
toast in his interface language. No engine call is made, so his answer keeps counting."""

from datetime import datetime
from types import ModuleType

from coach.flow.out import Out, Toast
from coach.render import texts
from coach.store import stock
from coach.store.learners import LearnerTx
from coach.store.reports import add


def _toast(result: str, t: ModuleType) -> str:
    """The toast that answers a report by what became of it."""
    toasts: dict[str, str] = {"ok": t.TOAST_REPORT_TAKEN, "again": t.TOAST_REPORT_AGAIN, "cap": t.TOAST_REPORT_CAP}
    return toasts[result]


async def report(tx: LearnerTx, now: datetime, serial: int) -> list[Out]:
    """His report of the question with this serial, with the option he chose. A question he has no row for, or has
    not answered, is an old button: the Report button sits only on explanations."""
    t = texts.of(tx.learner.language_code)
    sent = await stock.get_sent(tx, serial)
    if sent is None or sent.answered_at is None:
        return [Toast(t.TOAST_OLD_BUTTON)]
    result = await add(tx, sent.exercise.id, sent.option_index)
    tx.event("report", exercise_id=sent.exercise.id, serial=serial, result=result)
    return [Toast(_toast(result, t))]
