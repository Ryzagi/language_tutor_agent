"""The screens of a learner's own words: the list, a review card's two sides and the end of a review. The words, their
translations and the sentence are content, escaped here; every other text comes from ``t``, his texts module."""

import html
from collections.abc import Sequence
from types import ModuleType

from coach.content.model import Exercise, ExerciseKind
from coach.flow.out import Button, Screen
from coach.render import markup
from coach.render.callbacks import Wd
from coach.store.words import Counts, Word


def list_screen(words: Sequence[Word], counts: Counts, page: int, pages: int, t: ModuleType) -> Screen:
    """Page ``page`` (from 0) of his words under their counts; with no words, where they come from."""
    menu = (Button(t.BUTTON_WORDS_MENU, Wd(k="menu").pack()),)
    if not counts.total:
        return Screen(t.WORDS_NONE, (menu,))
    template = t.WORDS_COUNTS if counts.due else t.WORDS_COUNTS_NONE_DUE
    parts = ["\n".join([t.WORDS_TITLE, template.format(total=counts.total, due=counts.due)])]
    parts.append("\n".join(_pair(word) + (t.WORDS_LEARNED if word.learned else "") for word in words))
    if pages > 1:
        parts.append(t.WORDS_PAGE.format(page=page + 1, pages=pages))
    turn = []
    if page > 0:
        turn.append(Button(t.BUTTON_WORDS_NEWER, Wd(k="list", i=page - 1).pack()))
    if page + 1 < pages:
        turn.append(Button(t.BUTTON_WORDS_OLDER, Wd(k="list", i=page + 1).pack()))
    rows = [_review_row(counts.due, t), tuple(turn), menu]
    return Screen("\n\n".join(parts), tuple(row for row in rows if row))


def front_screen(word: Word, ex: Exercise | None, i: int, n: int, known: int, t: ModuleType) -> Screen:
    """Card ``i`` of ``n``: the word, and the sentence it came from while its exercise ``ex`` exists."""
    parts = [t.WORDS_CARD.format(i=i, n=n), f"<b>{html.escape(word.word)}</b>"]
    if ex is not None:
        parts.append(markup.quote(_sentence(ex)))
    show = Button(t.BUTTON_WORDS_SHOW, _card_data("show", word, i, n, known))
    return Screen("\n\n".join(parts), ((show,),))


def back_screen(word: Word, i: int, n: int, known: int, t: ModuleType) -> Screen:
    """The card turned over: the word with its translation, and his two answers."""
    row = (
        Button(t.BUTTON_WORDS_KNOW, _card_data("know", word, i, n, known)),
        Button(t.BUTTON_WORDS_NOT_YET, _card_data("no", word, i, n, known)),
    )
    return Screen("\n\n".join([t.WORDS_CARD.format(i=i, n=n), _pair(word)]), (row,))


def end_screen(reviewed: int, known: int, due: int, t: ModuleType) -> Screen:
    """The end of a review, with a button to go on while more words are due."""
    back = (Button(t.BUTTON_WORDS_LIST, Wd(k="list").pack()),)
    rows = tuple(row for row in (_review_row(due, t), back) if row)
    return Screen(t.WORDS_DONE.format(reviewed=reviewed, known=known), rows)


def _review_row(due: int, t: ModuleType) -> tuple[Button, ...]:
    return (Button(t.BUTTON_WORDS_REVIEW.format(n=due), Wd(k="go").pack()),) if due else ()


def _card_data(key: str, word: Word, i: int, n: int, known: int) -> str:
    return Wd(k=key, w=word.id, d=word.due_day, i=i, n=n, y=known).pack()


def _pair(word: Word) -> str:
    """The word and its translation, written as the explanation writes them: the dash is the gloss's own."""
    return f"<b>{html.escape(word.word)}</b> — {html.escape(word.translation)}"


def example(kind: ExerciseKind, sentence: str, full: str) -> tuple[str, str]:
    """The sentence a word came from, of an exercise of ``kind`` with its question and its correct sentence, as plain
    text: what stands over it, "" for nothing, and the sentence. A reply stands under what it answers, where the word
    often is. A pick_meaning exercise's correct sentence ends in its own translation, which would give the word away,
    so only its English part is shown."""
    if kind is ExerciseKind.PICK_REPLY:
        return sentence, full
    return "", full.partition(" — ")[0] if kind is ExerciseKind.PICK_MEANING else full


def _sentence(ex: Exercise) -> str:
    """The ``example`` of ``ex``, its correct sentence as the explanation shows it."""
    over, full = example(ex.kind, ex.sentence, ex.full_sentence)
    right = next(option for option in ex.options if option.right)
    shown = markup.correct_sentence(ex.sentence, full, right.text)
    return f"{html.escape(over)}\n{shown}" if over else shown
