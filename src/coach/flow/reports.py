"""The Report button under an explanation (spec §14 Reports): his report of the question he answered, answered with a
toast. No engine call is made, so his answer keeps counting."""

from datetime import datetime

from coach.flow.out import Out, Toast
from coach.render import texts_ru
from coach.store import stock
from coach.store.learners import LearnerTx
from coach.store.reports import add

_TOASTS = {
    "ok": texts_ru.TOAST_REPORT_TAKEN,
    "again": texts_ru.TOAST_REPORT_AGAIN,
    "cap": texts_ru.TOAST_REPORT_CAP,
}


async def report(tx: LearnerTx, now: datetime, serial: int) -> list[Out]:
    """His report of the question with this serial, with the option he chose. A question he has no row for, or has
    not answered, is an old button: the Report button sits only on explanations."""
    sent = await stock.get_sent(tx, serial)
    if sent is None or sent.answered_at is None:
        return [Toast(texts_ru.TOAST_OLD_BUTTON)]
    result = await add(tx, sent.exercise.id, sent.option_index)
    tx.event("report", exercise_id=sent.exercise.id, serial=serial, result=result)
    return [Toast(_TOASTS[result])]
