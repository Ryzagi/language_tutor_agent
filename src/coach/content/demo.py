"""The demo pack: realistic exercises and placement questions for a try-out in Telegram, on the course's map
(``coach.content.course``): the fixture's 26 themes, and each new theme of the course on its list of themes gone live,
which a theme joins once the files hold its first ``LIVE_STOCK`` exercises.

Seven writers wrote them as JSON, one file per writer in ``demo_data/``, named by the levels it holds: 20 exercises a
theme of the 26. Two starter files, ``starter_chatting.json`` and ``starter_marvel_rivals.json``, add two exercises a
theme in the interest each is named for and no placement question; their names sort after the writers' files, so their
exercises are numbered after the writers' and no key of those changes. The stock files, the third family, add series of
exercises written by hand later, and no placement question: a file named ``stock<digits>_<anything>.json``, such as
``stock2_a0_a1.json``, belongs to the series ``stock<digits>``, whose files hold each theme of the series in one file.
Their names sort after the starter files', so their exercises are numbered after a theme's 24 and, series after series,
in the order of the names: a new series' number must sort after the last as text, so ``stock10`` cannot follow
``stock9``. A new theme of the course has stock only, numbered from 01, and no placement question. The travel files,
``travel_<n>.json``, the last family, add two exercises a theme of the whole course in the interest travel, numbered
after all the others. The files are read relative to this module, so the loader works from any working directory. ``tests/shell/test_demo.py`` holds the rules
every file keeps."""

import json
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from coach.content.course import live_ids, live_themes
from coach.content.fixture import PLACEMENT_PER_THEME
from coach.content.languages import ENGLISH
from coach.content.model import Exercise, ExerciseKind, Option, PlacementQuestion, ThemeInfo
from coach.content.recordings import with_recordings
from coach.content.tiles import with_tiles
from coach.engine.placement import PlacementItem

DATA = Path(__file__).resolve().with_name("demo_data")


def demo_counts() -> Counter[str]:
    """How many exercises the pack's files hold of each theme."""
    return Counter(item["theme"] for item in _items("exercises"))


def demo_themes() -> tuple[list[ThemeInfo], dict[str, str]]:
    """The live themes of the course pack (``coach.content.course``) in map order, and the family of each of their
    tags: the fixture's 26, with its rule cards, and each new theme the course lists as gone live. The titles are
    natural: the fixture's " & ", there to catch a screen that forgets ``html.escape``, reads " и " in Russian and
    " and " in English."""
    themes, families = live_themes(live_ids())
    natural = [
        replace(info, title_ru=info.title_ru.replace(" & ", " и "), title_en=info.title_en.replace(" & ", " and "))
        for info in themes
    ]
    return natural, families


def demo_exercises(themes: Sequence[ThemeInfo]) -> list[Exercise]:
    """Every exercise of the pack on one of ``themes``, in file order, keyed ``demo-<theme id>-<n>`` with ``n``
    counting from 01 within its theme; ``term_en`` is the theme's English title. The exercises of a theme that is not
    live yet wait in their files: they are left out, and their numbers are their own theme's."""
    titles = {info.theme.id: info.title_en for info in themes}
    counts: Counter[str] = Counter()
    exercises: list[Exercise] = []
    for item in _items("exercises"):
        theme_id = item["theme"]
        if theme_id not in titles:
            continue
        counts[theme_id] += 1
        exercises.append(
            Exercise(
                0,
                f"demo-{theme_id}-{counts[theme_id]:02d}",
                theme_id,
                ExerciseKind(item["kind"]),
                item["interest"],
                item["contrast"],
                item["sentence"],
                item["full"],
                _options(item["options"]),
                item["translation_ru"],
                item["gloss"],
                titles[theme_id],
            )
        )
    return with_recordings(with_tiles(exercises, ENGLISH), ENGLISH)


def demo_placement(themes: Sequence[ThemeInfo]) -> list[PlacementQuestion]:
    """The pack's placement questions, three for every theme below C2, under the fixture's item ids
    ``pl-<theme id>-<k>`` with ``k`` counting from 1 within the theme in file order; the third is held back."""
    levels = {info.theme.id: info.theme.level for info in themes}
    counts: Counter[str] = Counter()
    questions: list[PlacementQuestion] = []
    for item in _items("placement"):
        theme_id = item["theme"]
        counts[theme_id] += 1
        k = counts[theme_id]
        questions.append(
            PlacementQuestion(
                PlacementItem(f"pl-{theme_id}-{k}", theme_id, levels[theme_id]),
                item["sentence"],
                _options(item["options"]),
                held_back=k == PLACEMENT_PER_THEME,
            )
        )
    return questions


def _items(part: str) -> Iterator[dict[str, Any]]:
    """The items of ``part``, "exercises" or "placement", of every file in the order of their names, A0 first."""
    for path in sorted(DATA.glob("*.json")):
        yield from json.loads(path.read_text(encoding="utf-8"))[part]


def _options(items: Sequence[Mapping[str, Any]]) -> tuple[Option, ...]:
    return tuple(Option(o["text"], o["right"], o["tag"], o["ru"], o["en"]) for o in items)
