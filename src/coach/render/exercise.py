"""The exercise screens: a question with its answer buttons, the explanation after an answer (§14), a question that
expired and a rule card. ``question_body`` and ``option_rows`` lay out any question, a placement question too.

Every content string is escaped once, by ``html.escape`` or a ``markup`` helper; button labels, ``header`` and
``counter_line`` are not. Parts of a screen are joined by a blank line, lines inside a part by a newline."""

import html
from collections.abc import Callable, Sequence

from coach.content.model import Exercise, ExerciseKind, Option, ThemeInfo
from coach.engine.levels import Level
from coach.flow.out import Button, Screen
from coach.render import markup, texts_ru
from coach.render.callbacks import Ans, Later, Next, Report, Rule

_DONT_KNOW = 9  # the option index of "I don't know"
_LETTERS = "ABCD"
_BUTTON_TEXT = 20  # an option longer than this is listed under the sentence and answered with letter buttons
_KIND_LABELS = {
    ExerciseKind.FILL_GAP: texts_ru.KIND_FILL_GAP,
    ExerciseKind.PICK_WORD: texts_ru.KIND_PICK_WORD,
    ExerciseKind.PICK_SENTENCE: texts_ru.KIND_PICK_SENTENCE,
    ExerciseKind.PICK_REPLY: texts_ru.KIND_PICK_REPLY,
    ExerciseKind.PICK_MEANING: texts_ru.KIND_PICK_MEANING,
}


def _lettered(options: Sequence[Option]) -> bool:
    return any(len(o.text) > _BUTTON_TEXT for o in options)


def question_body(sentence: str, options: Sequence[Option]) -> list[str]:
    """The parts of a question under its title: the sentence in a quote, its gaps in bold, and, when an option is too
    long for a button, the options listed with bold letters A to D."""
    parts = [markup.quote(markup.sentence(sentence))]
    if _lettered(options):
        parts.append("\n".join(f"<b>{letter}</b>  {html.escape(o.text)}" for letter, o in zip(_LETTERS, options)))
    return parts


def option_rows(options: Sequence[Option], data: Callable[[int], str]) -> list[tuple[Button, ...]]:
    """The buttons that answer a question, option ``i``'s carrying ``data(i)``: the letters on one row when the
    options are listed, else each option's text on a row of its own."""
    if _lettered(options):
        return [tuple(Button(letter, data(i)) for i, letter in enumerate(_LETTERS[: len(options)]))]
    return [(Button(o.text, data(i)),) for i, o in enumerate(options)]


def question_screen(ex: Exercise, serial: int, *, level: Level, rule_button: bool, header: str = "") -> Screen:
    """The question: ``header`` (interface text, placed as given) over the kind's label, the sentence, long options
    listed with letters and, at A0 and A1, the translation behind a spoiler. The theme is never named."""
    title = "\n".join([*([header] if header else []), _KIND_LABELS[ex.kind]])
    parts = [title, *question_body(ex.sentence, ex.options)]
    if level <= Level.A1 and ex.translation_ru:
        parts.append(texts_ru.QUESTION_TRANSLATION.format(translation=html.escape(ex.translation_ru)))
    rows = option_rows(ex.options, lambda i: Ans(s=serial, o=i).pack())
    last = [Button(texts_ru.BUTTON_DONT_KNOW, Ans(s=serial, o=_DONT_KNOW).pack())]
    if rule_button:
        last.append(Button(texts_ru.BUTTON_RULE, Rule(s=serial).pack()))
    return Screen("\n\n".join(parts), (*rows, tuple(last)))


def _why(option: Option, explain_lang: str) -> str:
    return html.escape(option.why_en if explain_lang == "en" else option.why_ru)


def _crossed(option: Option, why: str) -> str:
    """A wrong option in a quote of its own behind a cross, and ``why`` (HTML already) under it as plain text."""
    return "\n".join([markup.quote(texts_ru.EXPLAIN_WRONG_OPTION.format(option=html.escape(option.text))), why])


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
    """The explanation after an answer: ``counter_line`` (interface text, placed as given) over the theme; the
    verdict, the correct sentence in bold, the words that fill its gap underlined, and why it is right; every wrong
    option in its own quote behind a cross with why it is wrong under it, his own wrong choice first and named as his,
    the others in option order; last a glossed word. The correct sentence is shown once and nothing is folded.
    ``chosen`` is the option index, None for "I don't know"."""
    right = next(o for o in ex.options if o.right)
    mine = None if chosen is None else ex.options[chosen]
    if mine is None:
        verdict = texts_ru.EXPLAIN_DONT_KNOW
    elif mine.right:
        verdict = texts_ru.EXPLAIN_RIGHT
    else:
        verdict = texts_ru.EXPLAIN_WRONG
    title = html.escape(theme_title)
    if level >= Level.B1 and ex.term_en:
        theme = texts_ru.EXPLAIN_THEME_TERM.format(title=title, term=html.escape(ex.term_en))
    else:
        theme = texts_ru.EXPLAIN_THEME.format(title=title)
    correct = markup.quote(markup.correct_sentence(ex.sentence, ex.full_sentence, right.text))
    parts = [
        "\n".join([*([counter_line] if counter_line else []), theme]),
        "\n".join([verdict, correct, _why(right, explain_lang)]),
    ]
    if mine is not None and not mine.right:
        parts.append(_crossed(mine, texts_ru.EXPLAIN_YOUR_CHOICE.format(why=_why(mine, explain_lang))))
    parts += [_crossed(o, _why(o, explain_lang)) for i, o in enumerate(ex.options) if not o.right and i != chosen]
    if ex.gloss:
        parts.append(texts_ru.EXPLAIN_GLOSS.format(gloss=html.escape(ex.gloss)))
    first = [Button(texts_ru.BUTTON_NEXT, Next().pack())]
    if extras_due:
        first.append(Button(texts_ru.BUTTON_LATER, Later().pack()))
    rows = (
        tuple(first),
        (Button(texts_ru.BUTTON_RULE, Rule(s=serial).pack()), Button(texts_ru.BUTTON_REPORT, Report(s=serial).pack())),
    )
    return Screen("\n\n".join(parts), rows)


def expired_screen(ex: Exercise) -> Screen:
    """A question that expired: its label, sentence and listed options without header or spoiler, then a note in
    italics that it no longer counts; no buttons."""
    return Screen(
        "\n\n".join([_KIND_LABELS[ex.kind], *question_body(ex.sentence, ex.options), texts_ru.QUESTION_EXPIRED])
    )


def rule_card_screen(info: ThemeInfo) -> Screen:
    """The theme's rule card, without buttons: its title, the summary, the pattern in code, the examples in a quote
    with the form taught in bold, and the trap. A card without a pattern, examples or a trap leaves that part out."""
    card = info.rule_card_ru
    parts = [texts_ru.RULE_CARD_TITLE.format(title=html.escape(info.title_ru)), html.escape(card.summary)]
    if card.pattern:
        parts.append(f"<code>{html.escape(card.pattern)}</code>")
    if card.examples:
        parts.append(markup.quote("\n".join(markup.example(e) for e in card.examples)))
    if card.trap:
        parts.append(texts_ru.RULE_CARD_TRAP.format(trap=html.escape(card.trap)))
    return Screen("\n\n".join(parts))
