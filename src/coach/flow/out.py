"""What a flow returns for the shell to deliver: messages to send, messages to edit and the answer to a tap.

A ``Screen`` cuts its own text to Telegram's limit, so no flow or render function cuts text itself. A ``Send`` also
travels through the outbox as JSON, which ``sends_to_json`` and ``sends_from_json`` write and read without loss."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

MAX_TEXT = 4096  # Telegram's limit on a message text
_OPEN, _CLOSE = "<blockquote", "</blockquote>"


def _cut(text: str) -> str:
    """The longest run of whole lines of ``text`` that fits ``MAX_TEXT``, closing a ``<blockquote>`` the cut left
    open. Measured on the HTML as written, which is never shorter than what Telegram counts after parsing."""
    lines = text.split("\n")
    kept, size = 0, -1  # size of the run of the first ``kept`` lines with their newlines
    while kept < len(lines) and size + 1 + len(lines[kept]) <= MAX_TEXT:
        size += 1 + len(lines[kept])
        kept += 1
    for n in range(kept, 0, -1):
        run = "\n".join(lines[:n])
        if run.count(_OPEN) <= run.count(_CLOSE):
            return run
        if len(run) + len(_CLOSE) <= MAX_TEXT:
            return run + _CLOSE
    return lines[0][: MAX_TEXT - 1] + "…"


@dataclass(frozen=True)
class Button:
    text: str
    data: str


@dataclass(frozen=True)
class Screen:
    text: str
    rows: tuple[tuple[Button, ...], ...] = ()

    def __post_init__(self) -> None:
        if len(self.text) > MAX_TEXT:
            object.__setattr__(self, "text", _cut(self.text))


@dataclass(frozen=True)
class Send:
    screen: Screen
    sent_serial: int | None = None  # record the message id on this sent row
    marks: Mapping[str, int] = field(default_factory=dict)  # learners.mark_shown(**marks) once Telegram accepted it


@dataclass(frozen=True)
class Edit:
    message_id: int
    screen: Screen


@dataclass(frozen=True)
class Toast:
    text: str = ""  # the answerCallbackQuery text


Out = Send | Edit | Toast


def sends_to_json(sends: Sequence[Send]) -> list[dict[str, Any]]:
    """The JSON form of ``sends``, as the outbox stores them."""
    return [
        {
            "text": send.screen.text,
            "rows": [[{"text": button.text, "data": button.data} for button in row] for row in send.screen.rows],
            "sent_serial": send.sent_serial,
            "marks": dict(send.marks),
        }
        for send in sends
    ]


def sends_from_json(data: Sequence[Mapping[str, Any]]) -> tuple[Send, ...]:
    """The sends ``sends_to_json`` wrote, rows rebuilt as tuples of tuples."""
    return tuple(
        Send(
            Screen(
                item["text"],
                tuple(tuple(Button(button["text"], button["data"]) for button in row) for row in item["rows"]),
            ),
            sent_serial=item["sent_serial"],
            marks=dict(item["marks"]),
        )
        for item in data
    )
