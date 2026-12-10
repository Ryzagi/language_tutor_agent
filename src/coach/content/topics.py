"""A learner's own topic ("Своя тема"), the one he typed himself: its normal form, its key and its text as a prompt
may quote it.

Learners whose topics have the same normal form share one topic: one key, under which the exercises written for it are
stored (as their interest) and served."""

import hashlib
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass

TOPIC_PREFIX = "own-"  # an own topic's key starts so; no built-in interest does
QUOTED_LENGTH = 40  # the most characters of a topic a prompt quotes
_KEY = re.compile(r"own-[0-9a-f]{16}")
_INVISIBLE = ("Cc", "Cf", "Cs")  # control and format characters (zero-width ones, direction marks), lone surrogates
# What a prompt never quotes besides the quotation marks: the apostrophe, backticks, angle and corner brackets.
_UNQUOTABLE = frozenset("'`<>「」『』")


@dataclass(frozen=True)
class OwnTopic:
    key: str  # topic_key of its text
    text: str  # the spelling the prompts quote: quoted_text of the text that first made it
    medical: bool  # the screening found it a medical topic, which the writer then treats as medicine


def normalise_topic(text: str) -> str:
    """The normal form of a typed topic: compatibility forms folded (NFKC), case folded, ё read as е, invisible
    characters dropped, every run of whitespace (line breaks and tabs too) made one space, and punctuation (all but "#")
    and spaces stripped at both ends. "" when nothing else is left.

    Unicode keeps the normalisation and the case folding of an assigned character the same in every later version, so a
    newer Python gives the same normal form."""
    folded = unicodedata.normalize("NFKC", unicodedata.normalize("NFKC", text).casefold()).replace("ё", "е")
    words = " ".join(_visible(folded, keep=lambda _: True).split())
    start, end = 0, len(words)
    while start < end and _at_edge(words[start]):
        start += 1
    while end > start and _at_edge(words[end - 1]):
        end -= 1
    return words[start:end]


def topic_key(text: str | None) -> str | None:
    """The key of a typed topic: "own-" and the first 16 hex digits of the SHA-256 of its normal form; None when there
    is no text or its normal form is empty.

    The key must never change: the exercises written for a topic are stored under it. A change to ``normalise_topic``
    or to this function gives topics new keys and orphans every exercise stored under the old ones."""
    if text is None:
        return None
    norm = normalise_topic(text)
    if not norm:
        return None
    return TOPIC_PREFIX + hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]


def is_topic_interest(interest: str) -> bool:
    """Whether ``interest`` is an own topic's key rather than a built-in interest."""
    return _KEY.fullmatch(interest) is not None


def quoted_text(text: str) -> str:
    """The topic as a prompt may put it between « and »: compatibility forms folded (NFKC); control and invisible
    characters, line breaks, «, », every other quotation mark, the apostrophe, < and >, backticks and corner brackets
    removed; every run of whitespace made one space; at most ``QUOTED_LENGTH`` characters, with no space at either end.
    Letters, digits and other punctuation keep their case and their place.

    This is all that stands between the text a learner typed and a model's prompt. A text made only of what it removes
    comes back as "": the caller must then quote nothing and write nothing for that topic (no screening, no order),
    and never put an empty «» in a prompt."""
    words = " ".join(_visible(unicodedata.normalize("NFKC", text), keep=_quotable).split())
    return words[:QUOTED_LENGTH].rstrip()


def _visible(text: str, keep: Callable[[str], bool]) -> str:
    """``text`` with each whitespace character made a space, and every other invisible character and every character
    ``keep`` refuses removed."""
    return "".join(
        " " if ch.isspace() else ch
        for ch in text
        if ch.isspace() or (unicodedata.category(ch) not in _INVISIBLE and keep(ch))
    )


def _quotable(ch: str) -> bool:
    """Whether a prompt may quote ``ch`` between « and »: no quotation mark of any script and no character of
    ``_UNQUOTABLE``."""
    quote = unicodedata.category(ch) in ("Pi", "Pf") or "QUOTATION" in unicodedata.name(ch, "")
    return not quote and ch not in _UNQUOTABLE


def _at_edge(ch: str) -> bool:
    """Whether ``normalise_topic`` strips ``ch`` at an end of the text: a space or punctuation, but not the "#" that
    ends a name such as C# or F#."""
    return ch == " " or (unicodedata.category(ch).startswith("P") and ch != "#")
