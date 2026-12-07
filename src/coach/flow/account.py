"""Delete my data (spec §17), asked for from the profile and confirmed, and the closed beta's limit on new learners
(§21)."""

from datetime import datetime

from coach.flow.out import Button, Out, Screen, Send, Toast
from coach.render import texts_ru
from coach.render.callbacks import Misc
from coach.settings import Settings
from coach.store import learners
from coach.store.db import Conn
from coach.store.learners import LearnerTx


async def delete(tx: LearnerTx, now: datetime, step: str) -> list[Out]:
    """A step of deleting his data: ``ask`` asks him to confirm, ``no`` keeps everything, ``yes`` has the transaction
    delete him and every row of his on exit. Any other step is an old button."""
    if step == "ask":
        yes = Button(texts_ru.BUTTON_DELETE_YES, Misc(k="del", v="yes").pack())
        no = Button(texts_ru.BUTTON_DELETE_NO, Misc(k="del", v="no").pack())
        return [Send(Screen(texts_ru.DELETE_CONFIRM, rows=((yes, no),)))]
    if step == "no":
        return [Toast(texts_ru.TOAST_DELETE_KEPT)]
    if step == "yes":
        tx.delete()
        return [Send(Screen(texts_ru.DELETE_DONE))]
    return [Toast(texts_ru.TOAST_OLD_BUTTON)]


async def beta_full(conn: Conn, settings: Settings) -> bool:
    """The closed beta has no free place: as many learners as its limit, or more."""
    return await learners.count(conn) >= settings.beta_limit
