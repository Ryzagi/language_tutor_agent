"""What a flow returns for the shell to deliver: messages to send, messages to edit and the answer to a tap.

A ``Screen`` cuts its own text to Telegram's limit, closing every tag the cut leaves open, so no flow or render
function cuts text itself. A ``Send`` also travels through the outbox as JSON, which ``sends_to_json`` and
``sends_from_json`` write and read without loss.

The phone app (``coach.api``) runs the same flows and draws the screens of its own from his state. A flow says which of
its messages those are (``Send.about``); every other one is news, which the app shows as a card."""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

MAX_TEXT = 4096  # Telegram's limit on a message text
_TAG = re.compile(r"<(/?)([a-z-]+)[^>]*>")
_TOKEN = re.compile(r"<[^>]*>|&#?\w+;|.")  # a tag, an entity or one character: a cut falls between two of them
_MORE = "…"


def _still_open(open_tags: tuple[str, ...], html: str) -> tuple[str, ...]:
    """The names of the tags open after ``html``, outermost first, given those open before it."""
    for tag in _TAG.finditer(html):
        closing, name = tag.groups()
        if not closing:
            open_tags = (*open_tags, name)
        elif open_tags and open_tags[-1] == name:
            open_tags = open_tags[:-1]
    return open_tags


def _closing(open_tags: tuple[str, ...]) -> str:
    """The tags that close ``open_tags``, innermost first."""
    return "".join(f"</{name}>" for name in reversed(open_tags))


def _cut(text: str) -> str:
    """The longest run of whole lines of ``text`` that fits ``MAX_TEXT`` together with the tags that close what it
    leaves open. When not even the first line fits, as much of it as fits, cut between tags, entities and characters,
    then "…" and the closing tags. Measured on the HTML as written, which is never shorter than what Telegram counts
    after parsing."""
    lines = text.split("\n")
    runs: list[tuple[int, tuple[str, ...]]] = []  # runs[n - 1]: the size of the first n lines and the tags left open
    size = -1
    open_tags: tuple[str, ...] = ()
    for line in lines:
        size += 1 + len(line)
        if size > MAX_TEXT:
            break
        open_tags = _still_open(open_tags, line)
        runs.append((size, open_tags))
    for n in range(len(runs), 0, -1):
        size, open_tags = runs[n - 1]
        closing = _closing(open_tags)
        if size + len(closing) <= MAX_TEXT:
            return "\n".join(lines[:n]) + closing
    return _cut_line(lines[0])


def _cut_line(line: str) -> str:
    """The longest start of ``line`` that fits ``MAX_TEXT`` with "…" and the tags that close what it leaves open."""
    open_tags: tuple[str, ...] = ()
    end = 0
    for token in _TOKEN.finditer(line):
        after = _still_open(open_tags, token.group())
        if token.end() + len(_MORE) + len(_closing(after)) > MAX_TEXT:
            break
        open_tags, end = after, token.end()
    return line[:end] + _MORE + _closing(open_tags)


# What a message is about when the phone app draws it itself, from the state it leaves behind (``Send.about``).
QUESTION = "question"  # a question, one of the level test, or the explanation of an answer
RULE = "rule"  # a theme's rule card
DAY = "day"  # the day's end
SETTING = "setting"  # what he is asked after his first questions

BLUE = "primary"  # Telegram's names of the colours: the one button of a message that goes on
GREEN = "success"  # his own topic, the one interest he writes himself
RED = "danger"  # a button that deletes


@dataclass(frozen=True)
class Button:
    text: str
    data: str = ""  # the callback data a tap sends
    url: str | None = None  # a link button opens this instead and sends nothing
    colour: str | None = None  # one of the three above, never on an answer; an old app shows the button plain


@dataclass(frozen=True)
class Screen:
    text: str
    rows: tuple[tuple[Button, ...], ...] = ()

    def __post_init__(self) -> None:
        if len(self.text) > MAX_TEXT:
            object.__setattr__(self, "text", _cut(self.text))


@dataclass(frozen=True)
class Voice:
    """A recording sent as a voice message right before its message."""

    path: str  # in the storage bucket
    unheard: Screen  # what the message shows when the recording could not be sent


@dataclass(frozen=True)
class Send:
    screen: Screen
    sent_serial: int | None = None  # record the message id on this sent row
    marks: Mapping[str, int] = field(default_factory=dict)  # learners.mark_shown(**marks) once Telegram accepted it
    silent: bool = False  # sent without sound (Telegram's disable_notification): a friend's notice wakes nobody
    reply_to: int | None = None  # his message this one answers, shown above it; sent all the same when it is gone
    voice: Voice | None = None
    # One of the four above, None for news. It changes nothing in the bot: not stored in the outbox, nor compared.
    about: str | None = field(default=None, compare=False)


@dataclass(frozen=True)
class Edit:
    message_id: int
    screen: Screen
    sound: str | None = None  # a recording to play inside the message, by its path in the storage bucket


@dataclass(frozen=True)
class Toast:
    text: str = ""  # the answerCallbackQuery text


Out = Send | Edit | Toast


def sends_to_json(sends: Sequence[Send]) -> list[dict[str, Any]]:
    """The JSON form of ``sends``, as the outbox stores them; a button's URL only when it has one, and ``silent``,
    ``reply_to`` and ``voice`` only on a send that has them, so every other send is stored as it always was."""
    return [_send_to_json(send) for send in sends]


def sends_from_json(data: Sequence[Mapping[str, Any]]) -> tuple[Send, ...]:
    """The sends ``sends_to_json`` wrote, rows rebuilt as tuples of tuples; a button stored without a URL has none, and
    a send stored without ``silent``, as every row queued before sends could be silent, goes with sound."""
    return tuple(
        Send(
            _screen_from_json(item),
            sent_serial=item["sent_serial"],
            marks=dict(item["marks"]),
            silent=bool(item.get("silent", False)),
            reply_to=item.get("reply_to"),
            voice=Voice(voice["path"], _screen_from_json(voice)) if (voice := item.get("voice")) else None,
        )
        for item in data
    )


def _screen_from_json(data: Mapping[str, Any]) -> Screen:
    rows = (tuple(Button(b["text"], b["data"], b.get("url"), b.get("colour")) for b in row) for row in data["rows"])
    return Screen(data["text"], tuple(rows))


def _screen_to_json(screen: Screen) -> dict[str, Any]:
    return {"text": screen.text, "rows": [[_button_to_json(button) for button in row] for row in screen.rows]}


def _send_to_json(send: Send) -> dict[str, Any]:
    stored = {
        **_screen_to_json(send.screen),
        "sent_serial": send.sent_serial,
        "marks": dict(send.marks),
    }
    if send.silent:
        stored["silent"] = True
    if send.reply_to is not None:
        stored["reply_to"] = send.reply_to
    if send.voice is not None:
        stored["voice"] = {"path": send.voice.path, **_screen_to_json(send.voice.unheard)}
    return stored


def _button_to_json(button: Button) -> dict[str, str]:
    stored = {"text": button.text, "data": button.data}
    if button.url is not None:
        stored["url"] = button.url
    if button.colour is not None:
        stored["colour"] = button.colour
    return stored
