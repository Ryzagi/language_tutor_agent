"""The recordings of exercises: ``audio``, the correct sentence, played once he has answered, and ``asked``, the sentence
of the question itself, which he hears with the question: the line he replies to, or the sentence whose meaning he picks.
The sentences he builds from word buttons name theirs beside their tiles (``coach.content.tiles``).

``recordings/<lang>.json`` beside this module holds them, ``{"recordings": {key: {"audio": name, "asked": name}}}``, a
name left out where there is no recording. The key is made of the question's sentence and the correct one (``key``), so
an exercise whose words change loses its recording and is never played with the old words."""

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path

from coach.content.model import Exercise

RECORDINGS = Path(__file__).resolve().with_name("recordings")


def key(sentence: str, full_sentence: str) -> str:
    """What an exercise's recordings are found by."""
    return hashlib.sha256(f"{sentence}\n{full_sentence}".encode()).hexdigest()[:16]


def with_recordings(exercises: Sequence[Exercise], lang: str) -> list[Exercise]:
    """``exercises`` of ``lang``, those with an entry in its file carrying the paths of their recordings."""
    entries = read_recordings(lang)
    return [_with(ex, entries.get(key(ex.sentence, ex.full_sentence), {}), lang) for ex in exercises]


def read_recordings(lang: str) -> Mapping[str, Mapping[str, str]]:
    """The entries of the language's file, none when it has no file."""
    path = RECORDINGS / f"{lang}.json"
    entries: Mapping[str, Mapping[str, str]] = (
        json.loads(path.read_text(encoding="utf-8"))["recordings"] if path.exists() else {}
    )
    return entries


def _with(ex: Exercise, entry: Mapping[str, str], lang: str) -> Exercise:
    paths = {name: f"{lang}/{file}.ogg" for name, file in entry.items()}
    return replace(ex, audio=ex.audio or paths.get("audio"), asked=paths.get("asked"))
