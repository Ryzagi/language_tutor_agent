"""A message of Telegram HTML as the HTML of a rich message (Bot API 10.1), which can hold a recording's player."""

import re

SOUND = "sound"  # the player's tag names its recording by this id
_PLAYER = f'<audio src="tg://audio?id={SOUND}"></audio>'
_QUOTE = re.compile(r"(<blockquote(?: expandable)?>)(.*?)</blockquote>", re.DOTALL)


def with_sound(text: str) -> str:
    """``text`` with a player right under its first quote, which in an explanation is the correct sentence, or under
    all of it when it has none. A rich message ignores the ends of lines: a blank line outside a quote starts a
    paragraph here, and any other end of a line is a ``<br>``."""
    blocks: list[str] = []
    placed, end = False, 0
    for quote in _QUOTE.finditer(text):
        blocks += [*_paragraphs(text[end : quote.start()]), f"{quote[1]}{_lines(quote[2])}</blockquote>"]
        if not placed:
            blocks.append(_PLAYER)
            placed = True
        end = quote.end()
    blocks += _paragraphs(text[end:])
    return "".join(blocks if placed else [*blocks, _PLAYER])


def _paragraphs(text: str) -> list[str]:
    return [f"<p>{_lines(part)}</p>" for part in text.split("\n\n") if part.strip()]


def _lines(text: str) -> str:
    return text.strip().replace("\n", "<br>")
