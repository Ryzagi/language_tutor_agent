"""The small pieces of Telegram HTML every screen is built from, so no screen writes the same tags twice.

A helper given text escapes it with ``html.escape`` exactly once and then adds its tags; ``quote`` and ``section`` are
given HTML and escape nothing."""

import html
import re
from collections.abc import Sequence

FILLED, EMPTY = "▰", "▱"  # the cells of a progress bar
_GAP = re.compile(r"_{3,}")  # a gap in a sentence: three or more underscores
_SHOWN_GAP = "<b>_____</b>"
_MARKED = re.compile(r"\*([^*]+)\*")  # words between a pair of asterisks in a rule card's example
# a Russian cue: a lead-in, a colon, and what to say in quotation marks, with or without a question mark after them
_CUE = re.compile(r"^([А-ЯЁ][^«»\n]*?):\s*«(.+)»\s*\??$", re.DOTALL)


def bar(filled: int, total: int) -> str:
    """A progress bar of ``total`` cells, the first ``filled`` of them filled."""
    return FILLED * filled + EMPTY * (total - filled)


def sentence(text: str) -> str:
    """A sentence to answer: escaped, each gap shown as five bold underscores. A Russian cue that holds what to say in
    quotation marks, such as «Как сказать: «…»?», is shown as its lead-in with the colon and, on a new line, what to
    say in bold and without the quotation marks (founder, 2026-12-10)."""
    cue = _CUE.match(text)
    if cue:
        lead, said = cue.groups()
        return f"{html.escape(lead)}:\n<b>{html.escape(said)}</b>"
    return _GAP.sub(_SHOWN_GAP, html.escape(text))


def correct_sentence(sentence: str, full: str, right: str) -> str:
    """The correct sentence ``full`` in bold. When ``sentence`` has exactly one gap and filling it with ``right``, the
    right option's text, gives ``full``, the words that fill the gap are underlined."""
    pieces = _GAP.split(sentence)
    if len(pieces) == 2 and pieces[0] + right + pieces[1] == full:
        before, after = pieces
        return f"<b>{html.escape(before)}<u>{html.escape(right)}</u>{html.escape(after)}</b>"
    return f"<b>{html.escape(full)}</b>"


def example(text: str) -> str:
    """A rule card's example: escaped, the words between a pair of asterisks in bold; an unpaired asterisk stays."""
    return _MARKED.sub(r"<b>\1</b>", html.escape(text))


def quote(body: str, *, expandable: bool = False) -> str:
    """``body``, which is HTML already, in a blockquote, folded when ``expandable``."""
    opening = "<blockquote expandable>" if expandable else "<blockquote>"
    return f"{opening}{body}</blockquote>"


def section(title: str, lines: Sequence[str], *, fold_over: int) -> str:
    """``title`` over ``lines``, all HTML already, one to a line; folded into an expandable quote, the title its first
    line, once there are more than ``fold_over`` lines."""
    body = "\n".join([title, *lines])
    return quote(body, expandable=True) if len(lines) > fold_over else body
