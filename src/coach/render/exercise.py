"""The exercise screens: a question with its answer buttons, the explanation after an answer (§14), a question that
expired and a rule card. ``question_body`` and ``option_rows`` lay out any question, a placement question too.

Every content string is escaped once, by ``html.escape`` or a ``markup`` helper; button labels, ``header`` and
``counter_line`` are not. Parts of a screen are joined by a blank line, lines inside a part by a newline. A screen's
interface texts come from ``t``, the learner's texts module (``texts.of``); the content stays as it is: the sentence,
its options, its Russian translation, the explanations in ``explain_lang``, and the rule card, which is Russian
content through and through.

**Readings.** A Chinese text comes with its reading in pinyin, which other courses have none of. At A0 and A1, where
the translation is offered too, a question shows it openly (``reading_open``); above that it stands behind a spoiler,
which only a message can hide and a button cannot, so options with readings are listed with letters there. Once he has
answered, every reading is open."""

import html
import unicodedata
from collections.abc import Callable, Sequence
from types import ModuleType

from coach.content.model import Exercise, ExerciseKind, Option, RuleCard, ThemeInfo
from coach.content.tiles import Built, enough, joined, spare
from coach.engine.levels import Level
from coach.flow.out import BLUE, Button, Screen
from coach.render import markup, texts_ru
from coach.render.callbacks import Ans, Ask, Later, More, Next, Report, Rule, Tile

_DONT_KNOW = 9  # the option index of "I don't know"
_BUILT = 8  # the option index of the sentence he built
_USED = "·"  # the label of a word he has used: its button stays, so that the others do not move under his finger
_ROW_WIDTHS = (6, 9, 15)  # the widest word on a row of 4, 3 and 2 buttons; a wider one has a row of its own
_LETTERS = "ABCD"
_BUTTON_TEXT = 20  # an option wider than this is listed under the sentence and answered with letter buttons
_READING = " · "  # between a text and its reading on one line
_HINTS_UP_TO = Level.A1  # the last level at which a question shows its translation and its readings
_NO_HINT = {ExerciseKind.PICK_SENTENCE, ExerciseKind.PICK_MEANING}  # whose question, or answer, is the translation


def _kind_label(kind: ExerciseKind, t: ModuleType) -> str:
    """The label of ``kind`` in the texts ``t``."""
    labels: dict[ExerciseKind, str] = {
        ExerciseKind.FILL_GAP: t.KIND_FILL_GAP,
        ExerciseKind.PICK_WORD: t.KIND_PICK_WORD,
        ExerciseKind.PICK_SENTENCE: t.KIND_PICK_SENTENCE,
        ExerciseKind.PICK_REPLY: t.KIND_PICK_REPLY,
        ExerciseKind.PICK_MEANING: t.KIND_PICK_MEANING,
    }
    return labels[kind]


def reading_open(level: Level) -> bool:
    """Whether a question at ``level`` shows its readings openly and not behind a spoiler."""
    return level <= _HINTS_UP_TO


def translation_hint(ex: Exercise, level: Level) -> str | None:
    """The Russian translation a question at ``level`` offers; None above A1, where there is none, and where it would
    say what the question says itself or which answer is right."""
    if level > _HINTS_UP_TO or ex.kind in _NO_HINT:
        return None
    return ex.translation_ru or None


def term_beside(ex: Exercise, level: Level, title_lang: str) -> str | None:
    """The exercise's English term where it follows the theme's title: from B1, beside a Russian title. An English
    title is the term already."""
    return ex.term_en if level >= Level.B1 and ex.term_en and title_lang == "ru" else None


def unchosen(ex: Exercise, chosen: int | None) -> list[Option]:
    """The wrong options he did not choose, in their order."""
    return [o for i, o in enumerate(ex.options) if not o.right and i != chosen]


def _label(option: Option) -> str:
    """An option with its reading beside it, as plain text."""
    return option.text if option.reading is None else f"{option.text}{_READING}{option.reading}"


def _width(text: str) -> int:
    """How wide ``text`` is on a button, in letters: a Chinese character takes the place of two."""
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)


def _lettered(options: Sequence[Option], open_reading: bool) -> bool:
    hides = not open_reading and any(o.reading is not None for o in options)
    return hides or any(_width(_label(o)) > _BUTTON_TEXT for o in options)


def _reading(text: str, open_reading: bool) -> str:
    """A reading as HTML, its gaps drawn as a sentence's, behind a spoiler unless ``open_reading``."""
    shown = markup.sentence(text)
    return shown if open_reading else f"<tg-spoiler>{shown}</tg-spoiler>"


def _listed(letter: str, option: Option, open_reading: bool) -> str:
    line = f"<b>{letter}</b>  {html.escape(option.text)}"
    return line if option.reading is None else f"{line}{_READING}{_reading(option.reading, open_reading)}"


def question_body(
    sentence: str,
    options: Sequence[Option],
    *,
    reading: str | None = None,
    open_reading: bool = True,
    hidden: bool = False,
) -> list[str]:
    """The parts of a question under its title: the sentence in a quote, its gaps in bold, with its ``reading`` on a
    line under it, both behind a spoiler when ``hidden``, and, when an option does not fit a button, the options listed with bold letters A to D."""
    lines = [markup.sentence(sentence), *([] if reading is None else [_reading(reading, open_reading)])]
    shown = "\n".join(lines)
    parts = [markup.quote(f"<tg-spoiler>{shown}</tg-spoiler>" if hidden else shown)]
    if _lettered(options, open_reading):
        parts.append("\n".join(_listed(letter, o, open_reading) for letter, o in zip(_LETTERS, options)))
    return parts


def option_rows(
    options: Sequence[Option], data: Callable[[int], str], *, open_reading: bool = True
) -> list[tuple[Button, ...]]:
    """The buttons that answer a question, option ``i``'s carrying ``data(i)``: the letters on one row when the
    options are listed, else each option's text, with its reading, on a row of its own."""
    if _lettered(options, open_reading):
        return [tuple(Button(letter, data(i)) for i, letter in enumerate(_LETTERS[: len(options)]))]
    return [(Button(_label(o), data(i)),) for i, o in enumerate(options)]


def question_screen(
    ex: Exercise,
    serial: int,
    *,
    level: Level,
    rule_button: bool,
    t: ModuleType,
    header: str = "",
    heard: bool = False,
) -> Screen:
    """The question: ``header`` (interface text, placed as given) over the kind's label, the sentence, long options
    listed with letters and, at A0 and A1, the translation behind a spoiler. The theme is never named. ``heard``: the
    sentence is in the recording above, so its text is behind a spoiler, with a button for when he cannot listen."""
    shown = reading_open(level)
    title = "\n".join([*([header] if header else []), _kind_label(ex.kind, t)])
    parts = [title, *([t.LISTEN_FIRST] if heard else [])]
    parts += question_body(ex.sentence, ex.options, reading=ex.reading, open_reading=shown or heard, hidden=heard)
    translation = translation_hint(ex, level)
    if translation:
        parts.append(t.QUESTION_TRANSLATION.format(translation=html.escape(translation)))
    rows = option_rows(ex.options, lambda i: Ans(s=serial, o=i).pack(), open_reading=shown)
    last = [Button(t.BUTTON_DONT_KNOW, Ans(s=serial, o=_DONT_KNOW).pack())]
    if rule_button:
        last.append(Button(t.BUTTON_RULE, Rule(s=serial).pack()))
    cannot = [(Button(t.BUTTON_CANNOT_LISTEN, Tile(s=serial, i=-2).pack()),)] if heard else []
    return Screen("\n\n".join(parts), (*rows, tuple(last), *cannot))


def build_screen(
    ex: Exercise,
    serial: int,
    built: Sequence[int],
    *,
    rule_button: bool,
    t: ModuleType,
    header: str = "",
    heard: bool = False,
) -> Screen:
    """The question of a sentence to build: the cue in a quote, under it what he has built so far, and the words as
    buttons. Once he has tapped one he can take it back, and once the sentence is long enough hand it in. ``heard``: the
    sentence is in the recording above, so there is no cue, and a button for when he cannot listen."""
    title = "\n".join([*([header] if header else []), t.KIND_LISTEN if heard else t.KIND_BUILD])
    hints = (t.LISTEN_HINT, t.LISTEN_HINT_SPARE) if heard else (t.BUILD_HINT, t.BUILD_HINT_SPARE)
    hint = hints[spare(ex)]
    rows = [
        tuple(Button(_USED if i in built else ex.tiles[i], Tile(s=serial, i=i).pack()) for i in row)
        for row in tile_rows(ex.tiles)
    ]
    if built:
        hand_in = [Button(t.BUTTON_BUILD_UNDO, Tile(s=serial, i=-1).pack())]
        if enough(ex, built):
            hand_in.append(Button(t.BUTTON_BUILD_DONE, Ans(s=serial, o=_BUILT).pack(), colour=BLUE))
        rows.append(tuple(hand_in))
    last = [Button(t.BUTTON_DONT_KNOW, Ans(s=serial, o=_DONT_KNOW).pack())]
    if rule_button:
        last.append(Button(t.BUTTON_RULE, Rule(s=serial).pack()))
    rows.append(tuple(last))
    if heard:
        rows.append((Button(t.BUTTON_CANNOT_LISTEN, Tile(s=serial, i=-2).pack()),))
    return Screen("\n\n".join([title, *_build_body(ex, built, heard), hint]), tuple(rows))


def _build_body(ex: Exercise, built: Sequence[int], heard: bool = False) -> list[str]:
    """The cue in a quote, unless he ``heard`` the sentence, and under it what he has built, a gap while that is
    nothing."""
    so_far = html.escape(joined(ex.tiles, built)) if built else "_____"
    return [*([] if heard else [markup.quote(markup.sentence(ex.sentence))]), f"✍️ <b>{so_far}</b>"]


def meaning(ex: Exercise) -> str:
    """What the correct sentence says in Russian: its translation, or what its cue asks him to say, which is the last
    text the cue has in quotes; a cue without quotes as it is."""
    if ex.translation_ru:
        return ex.translation_ru
    said, depth, start = ex.sentence, 0, 0
    for i, ch in enumerate(ex.sentence):
        if ch == "«":
            start, depth = (i + 1 if depth == 0 else start), depth + 1
        elif ch == "»" and depth:
            depth -= 1
            said = ex.sentence[start:i] if depth == 0 else said
    return said


def tile_rows(tiles: Sequence[str]) -> list[tuple[int, ...]]:
    """The tiles by their index in rows of up to 4, in the order given: Telegram gives the buttons of a row the same
    width, so a row holds as many as its widest word lets it."""
    rows: list[tuple[int, ...]] = []
    row: tuple[int, ...] = ()
    for i in range(len(tiles)):
        if row and max(_width(tiles[j]) for j in (*row, i)) > _widest(len(row) + 1):
            rows.append(row)
            row = ()
        row = (*row, i)
    return [*rows, row]


def _widest(buttons: int) -> int:
    """The widest word a row of so many buttons takes; a fifth button never fits."""
    return _ROW_WIDTHS[4 - buttons] if buttons <= 4 else 0


def _why(option: Option, explain_lang: str) -> str:
    return html.escape(option.why_en if explain_lang == "en" else option.why_ru)


def _crossed(option: Option, why: str, t: ModuleType) -> str:
    """A wrong option in a quote of its own behind a cross, and ``why`` (HTML already) under it as plain text."""
    return "\n".join([markup.quote(t.EXPLAIN_WRONG_OPTION.format(option=html.escape(_label(option)))), why])


def _others(options: Sequence[Option], explain_lang: str, t: ModuleType, *, built: bool = False) -> str:
    """The wrong ``options`` he did not choose, folded into one quote that opens at a tap: its title, then each option
    in bold behind a bullet with why it is wrong under it, a blank line between two options. No cross stands in it.
    Where he ``built`` the sentence he saw no options, so they are called the mistakes people make."""
    title = t.EXPLAIN_MISTAKES if built else t.EXPLAIN_OTHERS if len(options) > 1 else t.EXPLAIN_OTHER
    items = [t.EXPLAIN_OTHER_OPTION.format(option=html.escape(_label(o)), why=_why(o, explain_lang)) for o in options]
    return markup.quote("\n".join([title, "\n\n".join(items)]), expandable=True)


def explanation_screen(
    ex: Exercise,
    chosen: int | None,
    *,
    theme_title: str,
    title_lang: str,
    explain_lang: str,
    level: Level,
    counter_line: str | None,
    serial: int,
    extras_due: bool,
    t: ModuleType,
    ask: bool = False,
    more: bool = False,
    carded: bool = False,
    built: Built | None = None,
    in_words: bool = False,
    heard: bool = False,
) -> Screen:
    """The explanation after an answer: ``counter_line`` (interface text, placed as given) over the theme; the
    verdict, the correct sentence in bold, the words that fill its gap underlined, its
    reading under it, and why it is right; his own wrong
    choice in a quote behind a cross, named as his, with why it is wrong under it; the wrong options he did not choose
    folded into one quote, in option order (``_others``); last a glossed word. The correct sentence is shown once, and
    the only cross on the card is on a wrong answer of his own: a right answer and "I don't know" show none (a learner
    took the crosses of the other options for her own mistake, 2026-12-23).
    ``chosen`` is the option index, None for "I don't know". ``built``: the sentence he built from words in place of
    picking an option. A wrong one that is an option's is explained as that option; any other wrong one is shown behind
    the cross with the advice to compare the two, and one that is right too is named under the correct sentence.
    ``in_words``: the question was one to build, whether he built it or said that he does not know. ``heard``: he built it from its
    recording, so its translation comes with the correct sentence, and a miss with the note that it costs him
    nothing. From B1 the exercise's English term follows a Russian
    ``theme_title`` (``title_lang`` "ru") in brackets; an English title is the term already, so it stands alone.
    ``ask`` adds the button that asks the coach a question, while that is switched on. ``more``: his day's set is done
    and a question outside it can be had, so the first button is One more in place of Next and practising on takes one
    tap (a learner whose day was done tapped Next eight times, 2026-12-23). ``carded``: the day card follows with that
    button, so this card has none that leads on: the two stood one over the other (founder, 2026-12-27)."""
    right = next(o for o in ex.options if o.right)
    if built is not None:
        chosen = built.option
    mine = None if chosen is None else ex.options[chosen]
    if mine is None:
        verdict = t.EXPLAIN_DONT_KNOW if built is None else t.EXPLAIN_WRONG
    elif mine.right:
        verdict = t.EXPLAIN_RIGHT
    else:
        verdict = t.EXPLAIN_WRONG
    title, term = html.escape(theme_title), term_beside(ex, level, title_lang)
    if term:
        theme = t.EXPLAIN_THEME_TERM.format(title=title, term=html.escape(term))
    else:
        theme = t.EXPLAIN_THEME.format(title=title)
    full = [markup.correct_sentence(ex.sentence, ex.full_sentence, right.text)]
    if ex.full_reading is not None:
        full.append(html.escape(ex.full_reading))
    correct = markup.quote("\n".join(full))
    parts = [
        "\n".join([*([counter_line] if counter_line else []), theme]),
        "\n".join([verdict, correct, _why(right, explain_lang)]),
    ]
    if heard:
        parts.append(t.EXPLAIN_TRANSLATION.format(translation=html.escape(meaning(ex))))
    if built is not None and built.also:
        also = t.EXPLAIN_HEARD_ALSO if heard else t.EXPLAIN_BUILT_ALSO
        parts.append(also.format(built=html.escape(built.text)))
    if built is not None and mine is None:
        wrong = markup.quote(t.EXPLAIN_WRONG_OPTION.format(option=html.escape(built.text)))
        parts.append(f"{wrong}\n{t.EXPLAIN_BUILT_OTHER}")
    if mine is not None and not mine.right:
        parts.append(_crossed(mine, t.EXPLAIN_YOUR_CHOICE.format(why=_why(mine, explain_lang)), t))
    if heard and not (mine is not None and mine.right):
        parts.append(t.EXPLAIN_HEARD_MISS)
    others = unchosen(ex, chosen)
    if others:
        parts.append(_others(others, explain_lang, t, built=in_words))
    if ex.gloss:
        parts.append(t.EXPLAIN_GLOSS.format(gloss=html.escape(ex.gloss)))
    on = (t.BUTTON_ONE_MORE, More().pack()) if more else (t.BUTTON_NEXT, Next().pack())
    first = [Button(*on, colour=BLUE)]
    if extras_due:
        first.append(Button(t.BUTTON_LATER, Later().pack()))
    rows: tuple[tuple[Button, ...], ...] = (
        *(() if carded else (tuple(first),)),
        (Button(t.BUTTON_RULE, Rule(s=serial).pack()), Button(t.BUTTON_REPORT, Report(s=serial).pack())),
    )
    if ask:
        rows += ((Button(t.BUTTON_ASK, Ask(k="ask", s=serial).pack()),),)
    return Screen("\n\n".join(parts), rows)


def expired_screen(ex: Exercise, *, t: ModuleType, built: Sequence[int] | None = None) -> Screen:
    """A question that expired: its label, sentence and listed options, with their readings, without header or
    spoiler, then a note in italics that it no longer counts; no buttons. ``built``: what he had built of a sentence he
    was to build."""
    if built is not None:
        return Screen("\n\n".join([t.KIND_BUILD, *_build_body(ex, built), t.QUESTION_EXPIRED]))
    body = question_body(ex.sentence, ex.options, reading=ex.reading)
    return Screen("\n\n".join([_kind_label(ex.kind, t), *body, t.QUESTION_EXPIRED]))


def option_html(option: Option) -> str:
    """An option with its reading, for a line of a message."""
    return html.escape(_label(option))


_BETWEEN_FORMS = " · "  # what a rule card's pattern has between two forms
_FORMS_IN_LINES = 8  # a pattern of more forms, such as the numbers from 1 to 10, stays running text


def rule_forms(card: RuleCard) -> tuple[list[str], bool]:
    """The forms of a rule card's pattern, none without one, and whether they are so many that they run on in a
    line."""
    forms = card.pattern.split(_BETWEEN_FORMS) if card.pattern else []
    return forms, len(forms) > _FORMS_IN_LINES


def rule_card_screen(info: ThemeInfo) -> Screen:
    """The theme's rule card, without buttons: its title, the summary in a quote, the pattern in code with
    each of its forms on a line of its own unless they are many, the examples in a quote of their own with the form
    taught in bold, and the trap. A card without a pattern, examples or a trap leaves that part out. The card is Russian
    content: its title and its trap's label are Russian in either interface language."""
    card = info.rule_card_ru
    parts = [texts_ru.RULE_CARD_TITLE.format(title=html.escape(info.title_ru)), markup.quote(html.escape(card.summary))]
    forms, inline = rule_forms(card)
    if forms:
        between = _BETWEEN_FORMS if inline else "\n"
        parts.append(f"<code>{html.escape(between.join(forms))}</code>")
    if card.examples:
        parts.append(markup.quote("\n".join(markup.example(e) for e in card.examples)))
    if card.trap:
        parts.append(texts_ru.RULE_CARD_TRAP.format(trap=html.escape(card.trap)))
    return Screen("\n\n".join(parts))
