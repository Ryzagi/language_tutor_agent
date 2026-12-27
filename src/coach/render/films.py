"""The short films without sound a message may carry above its text (``Screen.film``): MP4 files in ``films/``, which
Telegram plays by themselves over and over, as it does a GIF. One film for each interface language."""

import hashlib
from functools import cache
from pathlib import Path

FILMS = Path(__file__).with_name("films")
WIDTH, HEIGHT = 1056, 792  # of every film; Telegram is told, so that it draws the frame right before the film is there
CAPTION_MOST = 1024  # the characters Telegram takes as the text under a film, counted without the tags


def start(lang: str) -> str:
    """The film of the greeting in the interface language ``lang``: this chat, with a question, a sentence to hear and
    the end of a day in the bot's own words."""
    return f"start_{lang}.mp4"


@cache
def key(film: str) -> str:
    """What the bot's own copy of ``film`` is stored under (``coach.recording``): its name and a mark of its content, so
    that a film changed is sent anew."""
    return f"films/{hashlib.sha256((FILMS / film).read_bytes()).hexdigest()[:12]}/{film}"
