"""The exercise screens: a question with its answer buttons, the explanation after an answer (§14), a question that
expired and a rule card.

Every content string goes through ``html.escape``; button labels, ``header`` and ``counter_line`` do not. Parts of a
screen are joined by a blank line, lines inside a part by a newline."""

import html

from coach.content.model import Exercise, Option, ThemeInfo
from coach.engine.levels import Level
from coach.flow.out import Button, Screen
from coach.render import texts_ru
from coach.render.callbacks import Ans, Later, Next, Report, Rule

_DONT_KNOW = 9  # the option index of "I don't know"
_LETTERS = "ABCD"
_BUTTON_TEXT = 20  # an option longer than this is listed under the sentence and answered with letter buttons


def _lettered(ex: Exercise) -> bool:
    return any(len(o.text) > _BUTTON_TEXT for o in ex.options)


def _question_parts(ex: Exercise) -> list[str]:
    """The sentence and, when the options are too long for buttons, the options listed A to D."""
    parts = [html.escape(ex.sentence)]
    if _lettered(ex):
        parts.append("\n".join(f"{letter}) {html.escape(o.text)}" for letter, o in zip(_LETTERS, ex.options)))
    return parts


def question_screen(ex: Exercise, serial: int, *, level: Level, rule_button: bool, header: str = "") -> Screen:
    """The question: ``header`` (interface text, placed as given), the sentence, long options listed with letters and,
    at A0 and A1, the translation behind a spoiler. The theme is never named."""
    parts = ([header] if header else []) + _question_parts(ex)
    if level <= Level.A1 and ex.translation_ru:
        parts.append(f"<tg-spoiler>{html.escape(ex.translation_ru)}</tg-spoiler>")
    if _lettered(ex):
        letters = _LETTERS[: len(ex.options)]
        rows = [tuple(Button(letter, Ans(s=serial, o=i).pack()) for i, letter in enumerate(letters))]
    else:
        rows = [(Button(o.text, Ans(s=serial, o=i).pack()),) for i, o in enumerate(ex.options)]
    last = [Button(texts_ru.BUTTON_DONT_KNOW, Ans(s=serial, o=_DONT_KNOW).pack())]
    if rule_button:
        last.append(Button(texts_ru.BUTTON_RULE, Rule(s=serial).pack()))
    return Screen("\n\n".join(parts), (*rows, tuple(last)))


def _why(option: Option, explain_lang: str) -> str:
    return html.escape(option.why_en if explain_lang == "en" else option.why_ru)


def explanation_screen(
    ex: Exercise,
    chosen: int | None,
    *,
    theme_title: str,
    explain_lang: str,
    level: Level,
    counter_line: str | None,
    serial: int,
    extras_due: bool,
) -> Screen:
    """The explanation after an answer: the verdict, the correct sentence and why it is right; for a wrong answer the
    rule his choice breaks; every other wrong option folded; the theme and a glossed word; the correct sentence again
    and ``counter_line`` (interface text, placed as given). ``chosen`` is the option index, None for "I don't know"."""
    right = next(o for o in ex.options if o.right)
    mine = None if chosen is None else ex.options[chosen]
    full = html.escape(ex.full_sentence)
    if mine is None:
        verdict = texts_ru.EXPLAIN_DONT_KNOW
    elif mine.right:
        verdict = texts_ru.EXPLAIN_RIGHT
    else:
        verdict = texts_ru.EXPLAIN_WRONG
    parts = ["\n".join([verdict, f"<b>{full}</b>", _why(right, explain_lang)])]
    if mine is not None and not mine.right:
        parts.append(texts_ru.EXPLAIN_YOUR_CHOICE.format(option=html.escape(mine.text), why=_why(mine, explain_lang)))
    others = [
        texts_ru.EXPLAIN_OPTION_LINE.format(option=html.escape(o.text), why=_why(o, explain_lang))
        for i, o in enumerate(ex.options)
        if not o.right and i != chosen
    ]
    parts.append("<blockquote expandable>" + "\n".join([texts_ru.EXPLAIN_OTHERS, *others]) + "</blockquote>")
    title = html.escape(theme_title)
    if level >= Level.B1 and ex.term_en:
        theme = [texts_ru.EXPLAIN_THEME_TERM.format(title=title, term=html.escape(ex.term_en))]
    else:
        theme = [texts_ru.EXPLAIN_THEME.format(title=title)]
    if ex.gloss:
        theme.append(texts_ru.EXPLAIN_GLOSS.format(gloss=html.escape(ex.gloss)))
    parts.append("\n".join(theme))
    parts.append("\n".join([full, *([counter_line] if counter_line else [])]))
    first = [Button(texts_ru.BUTTON_NEXT, Next().pack())]
    if extras_due:
        first.append(Button(texts_ru.BUTTON_LATER, Later().pack()))
    rows = (
        tuple(first),
        (Button(texts_ru.BUTTON_RULE, Rule(s=serial).pack()), Button(texts_ru.BUTTON_REPORT, Report(s=serial).pack())),
    )
    return Screen("\n\n".join(parts), rows)


def expired_screen(ex: Exercise) -> Screen:
    """A question that expired: its text without header or spoiler, a note that it no longer counts, no buttons."""
    return Screen("\n\n".join([*_question_parts(ex), texts_ru.QUESTION_EXPIRED]))


def rule_card_screen(info: ThemeInfo) -> Screen:
    """The theme's rule card, in Russian, without buttons."""
    title = texts_ru.RULE_CARD_TITLE.format(title=html.escape(info.title_ru))
    return Screen(f"{title}\n\n{html.escape(info.rule_card_ru)}")
