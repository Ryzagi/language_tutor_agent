"""The code that lets a learner of the bot into the phone app (``coach.api``), as one message of the bot. The app opens
the bot on a link of its own, whose /start then asks for the code; /app asks for it too.

He is told in the chat of each phone that signs in with a code of his, since somebody else may have come by it. Under
that line, and under a new code while a phone is signed in, stands the button that signs all of them out."""

from datetime import datetime, timedelta
from types import ModuleType

from coach.flow.out import Button, Edit, Out, Screen, Send
from coach.render import texts
from coach.render.callbacks import Misc
from coach.store import app_sessions, outbox
from coach.store.learners import LearnerTx

PAYLOAD = "app"  # what /start carries when the app has opened the bot
_TOLD_WITHIN = timedelta(days=7)  # how long the line on a phone that signed in waits for Telegram


async def show(tx: LearnerTx, now: datetime) -> list[Out]:
    """A new code, in place of the one before it. It is shown here and nowhere else: only its hash is stored."""
    t, signed_in = _texts(tx), await app_sessions.phones(tx)
    text = t.APP_CODE.format(code=await app_sessions.new_code(tx))
    if signed_in == 0:
        return [Send(Screen(text))]
    return [Send(Screen(f"{text}\n\n{t.APP_PHONES.format(n=signed_in)}", _sign_out(t)))]


async def tell(tx: LearnerTx) -> None:
    """Queue the line that a phone has signed in as him."""
    t = _texts(tx)
    await outbox.enqueue(
        tx.conn,
        tx.learner.id,
        "notice",
        [Send(Screen(t.APP_SIGNED_IN, _sign_out(t)))],
        learner_day=tx.learner.day,
        due_at=tx.now,
        expires_at=tx.now + _TOLD_WITHIN,
    )


async def sign_out(tx: LearnerTx, message_id: int | None) -> list[Out]:
    """A tap on the button in the message ``message_id``: every phone of his is signed out."""
    await app_sessions.close_all(tx)
    screen = Screen(_texts(tx).APP_SIGNED_OUT)
    return [Send(screen) if message_id is None else Edit(message_id, screen)]


def _sign_out(t: ModuleType) -> tuple[tuple[Button, ...], ...]:
    return ((Button(t.BUTTON_APP_SIGN_OUT, Misc(k="phones", v="out").pack()),),)


def _texts(tx: LearnerTx) -> ModuleType:
    """His texts, in his interface language."""
    return texts.of(tx.learner.language_code)
