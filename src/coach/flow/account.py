"""Delete my data (spec §17), asked for from the profile and confirmed, in his interface language."""

from datetime import datetime

from coach.flow.out import RED, Button, Out, Screen, Send, Toast
from coach.render import texts
from coach.render.callbacks import Misc
from coach.store.learners import LearnerTx
from coach.store.topics import forget_own_topic


async def delete(tx: LearnerTx, now: datetime, step: str) -> list[Out]:
    """A step of deleting his data: ``ask`` asks him to confirm, ``no`` keeps everything, ``yes`` has the transaction
    delete him and every row of his on exit. Any other step is an old button."""
    t = texts.of(tx.learner.language_code)
    if step == "ask":
        yes = Button(t.BUTTON_DELETE_YES, Misc(k="del", v="yes").pack(), colour=RED)
        no = Button(t.BUTTON_DELETE_NO, Misc(k="del", v="no").pack())
        return [Send(Screen(t.DELETE_CONFIRM, rows=((yes, no),)))]
    if step == "no":
        return [Toast(t.TOAST_DELETE_KEPT)]
    if step == "yes":
        await forget_own_topic(tx)  # his own topic loses what he typed, unless another learner has it
        tx.delete()
        return [Send(Screen(t.DELETE_DONE))]
    return [Toast(t.TOAST_OLD_BUTTON)]
