"""Sentences built from word buttons. An exercise of the kind "pick the correct sentence" may carry ``tiles``: the words
that make the correct sentence and wrong ones of its options, in the order the buttons show them. What a learner builds is
compared with those sentences by its words alone, so capital letters, commas and the final stop are never his to place;
a wrong sentence of the exercise he builds himself keeps its mistake's tag and its explanation. ``also`` holds the other
sentences the same words make that are right too. ``audio`` names the recording of the correct sentence, which he may be
asked to build by ear.

``tiles/<lang>.json`` beside this module holds them, ``{"tiles": [{"theme", "full", "tiles", "also", "audio"}, ...]}``,
``audio`` left out where there is no recording, each entry naming its exercise by its theme and its correct sentence. ``with_tiles`` puts them on the exercises; an entry
whose exercise is not there is left out, and ``tile_faults`` names what is wrong with an entry."""

import json
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import lru_cache
from itertools import accumulate
from pathlib import Path
from typing import Any

from coach.content.model import Exercise, ExerciseKind

TILES = Path(__file__).resolve().with_name("tiles")
FEWEST, MOST = 4, 9  # buttons under one question
WIDEST = 22  # characters on one button
_AUDIO = re.compile(r"[a-z]{2}/[0-9a-f]{20}\.ogg")  # a recording's path in the storage bucket
_CJK = r"\u3400-\u9fff"
_WORD = re.compile(rf"[{_CJK}]|[^\W_{_CJK}]+(?:['.:,-][^\W_{_CJK}]+)*")  # a Chinese character is a word of its own


@dataclass(frozen=True)
class Built:
    """What he built: its text, the option it is (the right one for a sentence of ``also``), None for no known one, and
    whether it is right though it is not the exercise's own sentence."""

    text: str
    option: int | None
    also: bool


@lru_cache(maxsize=4096)
def words(text: str) -> tuple[str, ...]:
    """The words of ``text`` as two sentences are compared: small letters, one kind of apostrophe, no punctuation."""
    return tuple(_WORD.findall(text.casefold().replace("’", "'")))


def joined(tiles: Sequence[str], order: Sequence[int]) -> str:
    """The tiles in ``order`` as one line, its first letter a capital; no space between Chinese words."""
    gap = "" if any(re.match(f"[{_CJK}]", tile) for tile in tiles) else " "
    line = gap.join(tiles[i] for i in order)
    return line[:1].upper() + line[1:]


def judge(ex: Exercise, order: Sequence[int]) -> Built:
    """What the tiles of ``ex`` in ``order`` make."""
    text = joined(ex.tiles, order)
    said = words(text)
    for i, option in enumerate(ex.options):
        if words(option.text) == said:
            return Built(text, i, False)
    if any(words(other) == said for other in ex.also):
        return Built(text, next(i for i, option in enumerate(ex.options) if option.right), True)
    return Built(text, None, False)


def enough(ex: Exercise, order: Sequence[int]) -> bool:
    """Whether what he built has as many words as the shortest sentence it may be, ``also`` among them: before that it is
    unfinished whatever it says, and cannot be handed in by a slip of the finger."""
    return len(words(joined(ex.tiles, order))) >= _shortest(ex)


def fewest(ex: Exercise) -> int:
    """The fewest tiles that hold as many words as that, whatever they say: with fewer he cannot be finished."""
    held = accumulate(sorted((len(words(tile)) for tile in ex.tiles), reverse=True))
    return next((n for n, so_far in enumerate(held, start=1) if so_far >= _shortest(ex)), len(ex.tiles))


def _shortest(ex: Exercise) -> int:
    """The words of the shortest sentence he may be building."""
    return min(len(words(text)) for text in (*(option.text for option in ex.options), *ex.also))


def spare(ex: Exercise) -> bool:
    """Whether the correct sentence leaves some of the tiles over."""
    right = next(option.text for option in ex.options if option.right)
    return sum(len(words(tile)) for tile in ex.tiles) > len(words(right))


def makes(tiles: Sequence[str], text: str) -> bool:
    """Whether some of the tiles, each used once, make ``text``."""
    pieces = [words(tile) for tile in tiles]

    def fits(rest: tuple[str, ...], left: tuple[int, ...]) -> bool:
        if not rest:
            return True
        return any(
            rest[: len(pieces[i])] == pieces[i] and fits(rest[len(pieces[i]) :], tuple(j for j in left if j != i))
            for i in left
        )

    return fits(words(text), tuple(range(len(tiles))))


def with_tiles(exercises: Sequence[Exercise], lang: str) -> list[Exercise]:
    """``exercises`` of ``lang``, those with an entry in its file carrying their tiles."""
    entries = {(item["theme"], item["full"]): item for item in read_tiles(lang)}
    return [
        replace(ex, tiles=tuple(entry["tiles"]), also=tuple(entry["also"]), audio=entry.get("audio"))
        if ex.kind is ExerciseKind.PICK_SENTENCE and (entry := entries.get((ex.theme_id, ex.full_sentence)))
        else ex
        for ex in exercises
    ]


def read_tiles(lang: str) -> Sequence[Mapping[str, Any]]:
    """The entries of the language's file, none when it has no file."""
    path = TILES / f"{lang}.json"
    entries: Sequence[Mapping[str, Any]] = (
        json.loads(path.read_text(encoding="utf-8"))["tiles"] if path.exists() else ()
    )
    return entries


def tile_faults(entry: Mapping[str, Any], ex: Exercise | None) -> Iterator[str]:
    """What is wrong with ``entry`` as the tiles of ``ex``, the exercise it names; None when there is none."""
    if ex is None:
        yield "no exercise that asks for the correct sentence has this sentence in this theme"
        return
    tiles, also = entry["tiles"], entry["also"]
    if not FEWEST <= len(tiles) <= MOST:
        yield f"{len(tiles)} tiles, not {FEWEST} to {MOST}"
    for tile in tiles:
        if not words(tile) or len(tile) > WIDEST or tile != tile.strip():
            yield f"the tile {tile!r} is empty, too wide or has a space at its edge"
    sentences = [words(option.text) for option in ex.options]
    if len(set(sentences)) != len(sentences):
        yield "two of its sentences have the same words in the same order"
    for text in (*(option.text for option in ex.options if option.right), *also):
        if not makes(tiles, text):
            yield f"the tiles do not make {text!r}"
    if not any(makes(tiles, option.text) for option in ex.options if not option.right):
        yield "the tiles make none of the wrong sentences, so there is no mistake to be made with them"
    for other in also:
        if words(other) in sentences:
            yield f"{other!r} is one of its options already"
    if "audio" in entry and not _AUDIO.fullmatch(entry["audio"]):
        yield f"{entry['audio']!r} is no path of a recording"
    if judge(ex, range(len(tiles))).option is not None:
        yield "the tiles, as they are shown, already stand in the order of one of its sentences"
