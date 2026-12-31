"""My words: the list behind the menu's button, and the review of the words due today as flashcards.

A review keeps no state of its own: a card's buttons carry the word, the ``due_day`` it was shown with, the card's
place and how many he knew so far. A card whose review was given already, here or on another device, no longer matches
its word, so an old button marks nothing."""

from datetime import datetime
from types import ModuleType

from coach.content.model import Exercise
from coach.flow import screens
from coach.flow.out import Edit, Out, Screen, Send, Toast
from coach.render import texts
from coach.render import words as render
from coach.render.callbacks import Wd
from coach.store import words
from coach.store.content import get_exercise
from coach.store.learners import LearnerTx
from coach.store.words import Word

PAGE_SIZE = 15
SESSION_SIZE = 10


async def show(tx: LearnerTx, message_id: int | None, page: int = 0) -> list[Out]:
    """The list, edited into the tapped message; a page past the last one shows the last."""
    counts = await words.counts(tx)
    pages = max(1, -(-counts.total // PAGE_SIZE))
    page = min(max(page, 0), pages - 1)
    shown = await words.page(tx, page, PAGE_SIZE)
    return [_in_place(render.list_screen(shown, counts, page, pages, _texts(tx)), message_id)]


async def choose(tx: LearnerTx, now: datetime, tapped: Wd, message_id: int | None) -> list[Out]:
    """A tap on a button of the list, of a card or of the day card, whose words open under it as a new message."""
    if tapped.k == "list":
        return await show(tx, message_id, tapped.i)
    if tapped.k == "menu":
        return [_in_place(out.screen, message_id) for out in await screens.menu(tx) if isinstance(out, Send)]
    if tapped.k == "go":
        return await _start(tx, message_id)
    if tapped.k == "day":
        return await _start(tx, None)
    if tapped.k == "show":
        word = await words.get_due(tx, tapped.w, tapped.d)
        if word is None:
            return await show(tx, message_id)
        return [_in_place(render.back_screen(word, tapped.i, tapped.n, tapped.y, _texts(tx)), message_id)]
    if tapped.k in ("know", "no"):
        return await _answer(tx, tapped, message_id)
    return [Toast(_texts(tx).TOAST_OLD_BUTTON)]


async def _start(tx: LearnerTx, message_id: int | None) -> list[Out]:
    """The first card of a review, or the list when nothing is due any more."""
    due = (await words.counts(tx)).due
    if not due:
        return await show(tx, message_id)
    return [_in_place(await _front(tx, 1, min(due, SESSION_SIZE), 0), message_id)]


async def _answer(tx: LearnerTx, tapped: Wd, message_id: int | None) -> list[Out]:
    """His answer on a card, then the next card or the end. A second tap on the same card gets the old-button toast
    and leaves the message alone: it may show the next card already."""
    word = await words.get_due(tx, tapped.w, tapped.d)
    if word is None:
        return [Toast(_texts(tx).TOAST_OLD_BUTTON)]
    knows = tapped.k == "know"
    await words.review(tx, word, knows)
    reviewed, known = tapped.i, tapped.y + knows
    due = (await words.counts(tx)).due
    n = min(tapped.n, reviewed + due)  # fewer cards are left when some were answered on another device
    if reviewed < n:
        return [_in_place(await _front(tx, reviewed + 1, n, known), message_id)]
    tx.event("words_review", reviewed=reviewed, known=known)
    return [_in_place(render.end_screen(reviewed, known, due, _texts(tx)), message_id)]


async def _front(tx: LearnerTx, i: int, n: int, known: int) -> Screen:
    """The front of card ``i`` of ``n``: the word that has waited longest."""
    word = await words.next_due(tx)
    assert word is not None, "a card is shown only while a word is due"
    return render.front_screen(word, await _exercise(tx, word), i, n, known, _texts(tx))


async def _exercise(tx: LearnerTx, word: Word) -> Exercise | None:
    """The exercise the word came from, taken out of the stock since or not; None once it no longer exists, and where
    it is not to be shown (``LearnerTx.hides``)."""
    if word.exercise_id is None:
        return None
    try:
        ex = await get_exercise(tx.conn, word.exercise_id)
    except KeyError:
        return None
    return None if tx.hides(ex) else ex


def _in_place(screen: Screen, message_id: int | None) -> Out:
    return Send(screen) if message_id is None else Edit(message_id, screen)


def _texts(tx: LearnerTx) -> ModuleType:
    """His texts, in his interface language."""
    return texts.of(tx.learner.language_code)
