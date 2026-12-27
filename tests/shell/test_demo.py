"""The demo pack: realistic exercises for a try-out in Telegram, written by seven writers as JSON files; the first
exercises for Marvel Rivals and for chatting, two starter files written to the AI writer's rules; and the stock files,
series of exercises written by hand later, each series adding the same number to every theme it holds. Every rule the
writers' checker enforced is checked here, on the files and on the content built from them, so these tests now guard
the data; the starter and stock files keep the rules of their own sets as well. The pack's map is the course's
(``coach.content.course``): the fixture's 26 themes with their rule cards, and each new theme of the course once a
first stock series gives it its 24 exercises. It loads after the fixture, serves every theme and renders as HTML
Telegram accepts.

A writer of a stock file checks it with ``uv run pytest tests/shell/test_demo.py``."""

import json
import os
import re
import subprocess
import sys
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import replace
from itertools import groupby
from pathlib import Path
from typing import Any, NamedTuple

import pytest

from coach.content import demo
from coach.content.course import LIVE_STOCK, CourseTheme, course_themes, gone_live, live_themes
from coach.content.demo import demo_counts, demo_exercises, demo_placement, demo_themes
from coach.content.fixture import fixture_placement, fixture_themes
from coach.content.model import INTERESTS, Exercise, ExerciseKind, Option, PlacementQuestion, ThemeInfo, ThemeType
from coach.engine.levels import Level
from coach.engine.notebook import ExerciseRequest, Purpose
from coach.engine.themes import build_map
from coach.flow import placement
from coach.pipeline.candidate import normalise, stock_key
from coach.pipeline.free_checks import faults
from coach.pipeline.orders import KINDS_FOR
from coach.render import markup, texts_ru
from coach.render.exercise import explanation_screen, question_screen
from coach.store import stock
from coach.store.content import load_content, placement_pool, replace_content
from coach.store.learners import learner_tx
from tests.pipeline.samples import written
from tests.shell import first_stock
from tests.shell.conftest import T0, make_learner
from tests.shell.telegram_html import assert_telegram_html
from tests.shell.wider import wider_faults

SRC = Path(__file__).resolve().parents[2] / "src"
FILES = sorted(demo.DATA.glob("*.json"))
STARTER_INTERESTS = ("chatting", "marvel_rivals")  # the interests the writers left out, in the order of their files
STARTER_FILES = [demo.DATA / f"starter_{interest}.json" for interest in STARTER_INTERESTS]
STOCK_NAME = re.compile(
    r"stock\d+_.*\.json"
)  # a stock file: its series ("stock2"), "_", any name, as stock2_a0_a1.json
STOCK_FILES = [path for path in FILES if STOCK_NAME.fullmatch(path.name)]  # they sort after the starter files
TRAVEL_FILES = [path for path in FILES if path.name.startswith("travel_")]  # they sort after the stock files
WIDER_FILES = [path for path in FILES if path.name.startswith("wider")]  # they sort last: more of the interests
WRITER_FILES = [  # one a writer, named by its levels
    path for path in FILES if path not in STARTER_FILES + STOCK_FILES + TRAVEL_FILES + WIDER_FILES
]
THEMES, FAMILIES = demo_themes()
EXERCISES = demo_exercises(THEMES)
PLACEMENT = demo_placement(THEMES)
INFO = {info.theme.id: info for info in THEMES}  # the live themes
PACK = {theme.id: theme for theme in course_themes()}  # every theme of the course, in map order
# The fixture's 26 in the fixture's order: the writers', the starter and the first stock files list them so.
FIXTURE_IDS = [info.theme.id for info in fixture_themes()[0]]
NEW_IDS = [theme_id for theme_id in PACK if theme_id not in FIXTURE_IDS]  # the course's new themes, in map order
# Every theme of the course as the pack would show it live, so the exercises of a theme not live yet are checked too.
ALL_INFO: dict[str, ThemeInfo] = {**{info.theme.id: info for info in live_themes(frozenset(PACK))[0]}, **INFO}
ALL_EXERCISES = demo_exercises(list(ALL_INFO.values()))  # every exercise of the files, live or waiting
BY_THEME: dict[str, list[Exercise]] = defaultdict(list)
for _exercise in ALL_EXERCISES:
    BY_THEME[_exercise.theme_id].append(_exercise)
WIDER = Counter(  # how many of a theme's exercises, its last ones, are of the wider files
    item["theme"] for path in WIDER_FILES for item in json.loads(path.read_text(encoding="utf-8"))["exercises"]
)
WITH_EXERCISES = [theme_id for theme_id in PACK if BY_THEME.get(theme_id)]  # the themes the files hold, in map order

# The writers' checker: the shape of a file, and the limits of a theme's set.
EX_KEYS = {"theme", "kind", "interest", "contrast", "sentence", "full", "options", "translation_ru", "gloss"}
OPT_KEYS = {"text", "right", "tag", "ru", "en"}
PL_KEYS = {"theme", "sentence", "options"}
PER_THEME, PLACEMENT_PER_THEME, BUTTON = 20, 3, 20
STARTERS_PER_INTEREST = 2  # a theme's exercises in each starter file, numbered after the writers' PER_THEME
FIRST_STOCK = PER_THEME + STARTERS_PER_INTEREST * len(STARTER_INTERESTS)  # 24: a theme's exercises before its stock
WRITTEN = {theme_id: BY_THEME[theme_id][:PER_THEME] for theme_id in FIXTURE_IDS}  # the writers' files sort first,
STARTERS = {theme_id: BY_THEME[theme_id][PER_THEME:FIRST_STOCK] for theme_id in FIXTURE_IDS}  # the starter files next,
# and the stock files last, series after series: a fixture theme's after its FIRST_STOCK, a new theme's from its first.


class SeriesRule(NamedTuple):
    """What a stock series holds on each theme it holds, by its table in SERIES_RULES."""

    new: bool  # True: new themes of the course only, their first stock; False: the fixture's 26 only
    per_theme: int  # the exercises of each theme it holds
    interests: Mapping[str, int]  # how many of them in each interest


# The first stock of a new theme: its LIVE_STOCK, half of them general, after which the theme goes live.
FIRST_STOCK_INTERESTS = {
    "general": 12,
    "tech": 2,
    "medicine": 2,
    "interviews": 2,
    "chatting": 2,
    "marvel_rivals": 2,
    "lol": 1,
    "overwatch": 1,
}
# A series of the fixture's 26 keeps the rules of ``stock_faults``; a series of new themes, each theme's first stock,
# those of ``first_stock_faults``, which hold for a theme's first LIVE_STOCK only: a later series of a new theme gets
# its own entry here and rules of its own. The next series adds its own table here.
SERIES_RULES: dict[str, SeriesRule] = {
    "stock2": SeriesRule(False, 8, {"lol": 2, "overwatch": 2, "marvel_rivals": 1, "chatting": 2, "general": 1}),
    "stock3": SeriesRule(False, 8, {"lol": 1, "overwatch": 1, "marvel_rivals": 2, "chatting": 1, "general": 3}),
    "stock4": SeriesRule(True, LIVE_STOCK, FIRST_STOCK_INTERESTS),
    "stock5": SeriesRule(True, LIVE_STOCK, FIRST_STOCK_INTERESTS),
    "stock6": SeriesRule(True, LIVE_STOCK, FIRST_STOCK_INTERESTS),
    "stock7": SeriesRule(True, LIVE_STOCK, FIRST_STOCK_INTERESTS),
    "stock8": SeriesRule(True, LIVE_STOCK, FIRST_STOCK_INTERESTS),
    "stock9": SeriesRule(True, LIVE_STOCK, FIRST_STOCK_INTERESTS),
}
WHOLE_SERIES = {
    "stock2",
    "stock3",
}  # the series of the 26 whose files are all in the pack; one being written is added when it is merged
# The themes whose writers' tags cannot give each wrong option of a starter exercise a tag of its own, and the tags of
# easier themes their starter exercises borrow for it, each a real mistake in its sentence (a stock exercise may borrow
# them too): a2-comparatives and a2-time-prepositions have one tag for two wrong options, b1-verb-patterns,
# b1-relative-clauses, c1-mixed-conditionals and c1-cleft two for three; c1-inversion has three, but did-past belongs to
# the inversion after a negative word and would-in-if to the inverted condition, which never meet in one sentence.
BORROWED: dict[str, set[str]] = {
    "a2-comparatives": {"be-omitted", "no-third-s"},
    "a2-time-prepositions": {"be-omitted", "no-article", "no-third-s"},
    "b1-verb-patterns": {"no-third-s", "past-form"},
    "b1-relative-clauses": {"no-third-s"},
    "c1-inversion": {"past-form", "pp-past-time"},
    "c1-mixed-conditionals": {"past-form"},
    "c1-cleft": {"no-third-s", "q-word-order"},
}
GAP = "___"
GAP_KINDS = (ExerciseKind.FILL_GAP, ExerciseKind.PICK_WORD)
LOW = (Level.A0, Level.A1, Level.A2)
COUNTER = texts_ru.COUNTER_UP.format(bar=markup.bar(9, 15), counter=9, top=15)


def text_ok(value: str | None, limit: int) -> bool:
    return value is not None and 0 < len(value.strip()) <= limit and "<" not in value and ">" not in value


def one_gap(sentence: str) -> bool:
    return sentence.count(GAP) == 1 and "____" not in sentence


def right_option(
    where: str, options: tuple[Option, ...], counts: tuple[int, ...], tags: Mapping[str, str] = FAMILIES
) -> Option:
    """The one right option, once every option follows the checker's rules: each wrong one on a tag of ``tags``, by
    default one some live theme of the map owns."""
    assert len(options) in counts, where
    for o in options:
        assert text_ok(o.text, 160) and text_ok(o.why_ru, 200) and text_ok(o.why_en, 200), (where, o)
        assert o.tag is None if o.right else o.tag in tags, (where, o)
    right = [o for o in options if o.right]
    assert len(right) == 1 and len({o.text for o in options}) == len(options), where
    return right[0]


def right_at(options: tuple[Option, ...]) -> int:
    return next(n for n, o in enumerate(options) if o.right)


def raw(part: str) -> list[dict]:
    return [item for path in FILES for item in json.loads(path.read_text(encoding="utf-8"))[part]]


def series_of(name: str) -> str:
    """The series of the stock file ``name``: "stock2" for stock2_a0_a1.json."""
    return name.split("_", 1)[0]


def before_stock(theme_id: str) -> int:
    """How many of the theme's exercises come before its stock: a fixture theme's FIRST_STOCK, a new theme's none."""
    return FIRST_STOCK if theme_id in FIXTURE_IDS else 0


def stock_series() -> dict[str, dict[str, list[Exercise]]]:
    """The stock files' exercises as the pack numbers them, by series and by theme: series "stock2" holds those of
    every stock2_*.json, and a theme's come after those before its stock, in file order. An exercise of a theme the
    course does not hold is left out here (``test_the_exercises_are_the_files_in_the_content_model`` finds it)."""
    taken = Counter({theme_id: before_stock(theme_id) for theme_id in PACK})
    series: dict[str, dict[str, list[Exercise]]] = defaultdict(lambda: defaultdict(list))
    for path in STOCK_FILES:
        for item in json.loads(path.read_text(encoding="utf-8"))["exercises"]:
            theme_id = item["theme"]
            if theme_id in PACK:
                series[series_of(path.name)][theme_id].append(BY_THEME[theme_id][taken[theme_id]])
                taken[theme_id] += 1
    return series


SERIES = stock_series()


def numbered_alone(paths: Sequence[Path]) -> list[tuple[str, str, str]]:
    """The exercises of ``paths`` as (key, theme, sentence), numbered as a pack of these files alone would number
    them."""
    counts: Counter[str] = Counter()
    alone = []
    for path in paths:
        for item in json.loads(path.read_text(encoding="utf-8"))["exercises"]:
            counts[item["theme"]] += 1
            alone.append((f"demo-{item['theme']}-{counts[item['theme']]:02d}", item["theme"], item["sentence"]))
    return alone


def stock_files_faults(files: Mapping[str, Mapping[str, Any]]) -> list[tuple[str, str]]:
    """The rules the stock files ``files``, parsed and by name, break as files, each as (rule, where); empty when they
    keep them all. A stock file holds exercises only ("placement"), all of a theme's together and the themes in map
    order ("order": the fixture's 26 in the fixture's order, the new themes in the course's); its series has a table in
    SERIES_RULES ("table"), and holds the themes its table names: the fixture's 26, or new themes of the course
    ("themes"); a theme is in one file of a series at most ("shared"); and the series sort as the pack reads the files,
    by name, so that no series is numbered before an earlier one: stock10 would sort before stock2 ("series-order")."""
    rank = {theme_id: n for n, theme_id in enumerate([*FIXTURE_IDS, *NEW_IDS])}
    found = []
    files_of: dict[tuple[str, str], list[str]] = defaultdict(list)
    numbers = []
    for name in sorted(files):
        series, data = series_of(name), files[name]
        numbers.append(int(series.removeprefix("stock")))
        if data.get("placement") != []:
            found.append(("placement", name))
        rule = SERIES_RULES.get(series)
        if rule is None:
            found.append(("table", name))
        themes = [item["theme"] for item in data["exercises"]]
        if rule is not None and not set(themes) <= set(NEW_IDS if rule.new else FIXTURE_IDS):
            found.append(("themes", name))
        if [theme_id for theme_id, _ in groupby(themes)] != sorted(set(themes), key=lambda t: rank.get(t, len(rank))):
            found.append(("order", name))
        for theme_id in dict.fromkeys(themes):
            files_of[series, theme_id].append(name)
    found += [("shared", f"{s} {theme_id}: {names}") for (s, theme_id), names in files_of.items() if len(names) > 1]
    if numbers != sorted(numbers):
        found.append(("series-order", ", ".join(sorted(files))))
    return found


def texts(exercise: Exercise) -> set[str]:
    """The sentence and the full sentence of ``exercise``, compared as the pipeline compares two sentences."""
    return {normalise(exercise.sentence), normalise(exercise.full_sentence)}


def stock_faults(
    theme_id: str, interests: Mapping[str, int], before: Sequence[Exercise], series: Sequence[Exercise]
) -> list[tuple[str, str]]:
    """The rules a stock series' exercises of the theme, ``series``, break, each as (rule, where); empty when they keep
    them all. ``before`` holds the theme's exercises numbered before them: the writers' PER_THEME, the starters' and
    those of earlier series.

    Each keeps to what the theme's writers used, as a starter exercise does: a kind they used ("kind"); 3 options at
    A0 to A2, and 3 or 4 above ("options"); each wrong option on a tag the writers' or the starters' wrong options
    carry or one the theme borrows, see BORROWED ("tags"); no contrast ("contrast"). At first a stock exercise was held
    to the starters' rule, four options above A2 and each wrong option on a tag of its own; but the map's tags are
    coarse, and a theme with one tag of its own then drags a second theme's mistake into every sentence (an article
    into each plural), and one with three has one shape for every exercise (each a reported question, each a passive).
    So, as in the writers' files, two wrong options may be two forms of one tag's mistake, and a tag may be left out
    (2026-12-10). That the wrong options are different mistakes, each a real one, is for the readers to judge. The
    series holds as many exercises of each interest as ``interests`` counts ("interests"); at least two kinds, or the
    one the writers used, and none in more than half the series ("kinds"); the right option at no place in more than
    half of it ("right-place"). Nothing is written twice: no exercise of the series has the sentence or the full
    sentence of another exercise of the theme, one numbered before it or one of the series ("repeat")."""
    level = INFO[theme_id].theme.level
    written, starters = before[:PER_THEME], before[PER_THEME:FIRST_STOCK]
    kinds = {e.kind for e in written}
    allowed = {o.tag for e in [*written, *starters] for o in e.options if not o.right} | BORROWED.get(theme_id, set())
    half = sum(interests.values()) // 2
    found = []
    for e in series:
        wrong = [o.tag for o in e.options if not o.right]
        if e.kind not in kinds:
            found.append(("kind", f"{e.key}: {e.kind}"))
        if len(e.options) not in ((3,) if level <= Level.A2 else (3, 4)):
            found.append(("options", e.key))
        if not set(wrong) <= allowed:
            found.append(("tags", f"{e.key}: {wrong}"))
        if e.contrast:
            found.append(("contrast", e.key))
    counted = Counter(e.interest for e in series)
    if counted != interests:
        found.append(("interests", str(dict(counted))))
    used = Counter(e.kind.value for e in series)
    if len(used) < min(2, len(kinds)) or max(used.values(), default=0) > half:
        found.append(("kinds", str(dict(used))))
    places = Counter(right_at(e.options) for e in series)
    if max(places.values(), default=0) > half:
        found.append(("right-place", str(dict(places))))
    return found + repeats(before, series)


def repeats(before: Sequence[Exercise], series: Sequence[Exercise]) -> list[tuple[str, str]]:
    """Each exercise of ``series`` with the sentence or the full sentence of another exercise of its theme, one of
    ``before`` or of the series, as ("repeat", where)."""
    found = []
    seen = {text: e.key for e in before for text in texts(e)}
    for e in series:
        found += [("repeat", f"{e.key} has {text!r} of {seen[text]}") for text in sorted(texts(e)) if text in seen]
        seen.update(dict.fromkeys(texts(e), e.key))
    return found


KIND_MOST = 12  # the exercises of one kind a new theme's first stock may hold
CONTRASTS = 4  # the contrast exercises of a first stock whose theme's notes hold a contrast entry
COVERAGE = 3  # the fewest exercises of a first stock that carry each mistake of the notes on a wrong option


def first_stock_faults(
    theme: CourseTheme, interests: Mapping[str, int], before: Sequence[Exercise], series: Sequence[Exercise]
) -> list[tuple[str, str]]:
    """The rules the first stock of a new theme of the course, its first LIVE_STOCK exercises ``series``, breaks, each
    as (rule, where); empty when it keeps them all. They follow the theme's notes in the course pack, as the writers'
    guide does; ``before`` holds the theme's exercises numbered before them, none for a first stock.

    Each exercise: 3 options at A0 to A2 and 3 or 4 from B1, exactly one right ("options"); the right option without a
    tag and each wrong one on a tag of the notes' mistakes, where two may carry the same tag, two forms of one mistake
    ("tags"); in a gap kind (fill_gap, pick_word) the wrong options all in one slot of the notes, but that a contrast
    exercise may add the tag of a contrast entry from another slot, while the whole-sentence kinds (pick_sentence,
    pick_reply, pick_meaning) may take them from different slots, which is where a mistake alone in its slot is tested
    ("slot"). The series: as many exercises of each interest as ``interests`` counts ("interests"); kinds the theme's
    type is written in (``KINDS_FOR``), at least two different ones (a third only where it fits the theme: a forced
    pick_meaning was the one exercise a reader threw out of a1-suggestions), and none in more than KIND_MOST exercises
    ("kinds"); the right option at no place in more than half of it
    ("right-place"); each mistake of the notes on a wrong option of at least COVERAGE exercises ("coverage");
    CONTRASTS contrast exercises when the notes hold a contrast entry and none when they hold none, each with a wrong
    option on a contrast entry's tag ("contrast"); nothing written twice ("repeat"). The text limits, the dash, the
    translation by level and the rest of a single exercise's shape are the checker's rules
    (``test_every_exercise_follows_the_checkers_rules``) and the free checks (``free_faults``)."""
    slot_of = {m.tag: m.slot for m in theme.notes.mistakes}
    contrast_tags = {c.tag for c in theme.notes.contrast}
    half = sum(interests.values()) // 2
    found = []
    for e in series:
        right = [o for o in e.options if o.right]
        wrong = [o.tag for o in e.options if not o.right]
        if len(e.options) not in ((3,) if theme.level <= Level.A2 else (3, 4)) or len(right) != 1:
            found.append(("options", e.key))
        if any(o.tag is not None for o in right) or not set(wrong) <= set(slot_of):
            found.append(("tags", f"{e.key}: {wrong}"))
        known = [tag for tag in wrong if tag in slot_of]
        if (
            e.kind in GAP_KINDS
            and len({slot_of[tag] for tag in known}) > 1
            and not (
                e.contrast
                and any(len({slot_of[t] for t in known if t != tag}) <= 1 for tag in set(known) & contrast_tags)
            )
        ):
            found.append(("slot", f"{e.key}: {wrong}"))
    counted = Counter(e.interest for e in series)
    if counted != interests:
        found.append(("interests", str(dict(counted))))
    kinds = KINDS_FOR[theme.notes.type]
    used = Counter(e.kind for e in series)
    if not set(used) <= set(kinds) or len(used) < min(2, len(kinds)) or max(used.values(), default=0) > KIND_MOST:
        found.append(("kinds", str({kind.value: n for kind, n in used.items()})))
    places = Counter(right_at(e.options) for e in series)
    if max(places.values(), default=0) > half:
        found.append(("right-place", str(dict(places))))
    carried = Counter(tag for e in series for tag in {o.tag for o in e.options if not o.right})
    few = {tag: carried[tag] for tag in slot_of if carried[tag] < COVERAGE}
    if few:
        found.append(("coverage", str(few)))
    contrasts = [e for e in series if e.contrast]
    if len(contrasts) != (CONTRASTS if contrast_tags else 0):
        found.append(("contrast", f"{len(contrasts)} contrast exercises"))
    found += [("contrast", e.key) for e in contrasts if not {o.tag for o in e.options if not o.right} & contrast_tags]
    return found + repeats(before, series)


TRAVEL_PER_THEME = 2  # a theme's exercises in the travel files


def travel_faults(theme_id: str, before: Sequence[Exercise], travel: Sequence[Exercise]) -> list[tuple[str, str]]:
    """The rules the theme's exercises of the travel files, ``travel``, break, each as (rule, where); empty when they
    keep them all. ``before`` holds the theme's exercises numbered before them.

    There are TRAVEL_PER_THEME of them ("count"), in the interest travel, with no contrast ("setting"), each of another
    kind when the theme's type is written in several ("kinds"), and of a kind the theme's earlier exercises used
    ("kind"); 3 options at A0 to A2, 3 or 4 above ("options"); each wrong option on a tag of the notes' mistakes
    ("tags"), in a gap all of one slot ("slot"); the right option at another place in each ("right-place"); nothing
    written twice ("repeat")."""
    theme = PACK[theme_id]
    slot_of = {m.tag: m.slot for m in theme.notes.mistakes}
    found = []
    if len(travel) != TRAVEL_PER_THEME:
        found.append(("count", str(len(travel))))
    for e in travel:
        wrong = [o.tag for o in e.options if not o.right]
        if e.interest != "travel" or e.contrast:
            found.append(("setting", e.key))
        if e.kind not in {b.kind for b in before}:
            found.append(("kind", f"{e.key}: {e.kind}"))
        if len(e.options) not in ((3,) if theme.level <= Level.A2 else (3, 4)):
            found.append(("options", e.key))
        if not set(wrong) <= set(slot_of):
            found.append(("tags", f"{e.key}: {wrong}"))
        elif e.kind in GAP_KINDS and len({slot_of[tag] for tag in wrong if tag is not None}) > 1:
            found.append(("slot", f"{e.key}: {wrong}"))
    if len({e.kind for e in travel}) < min(len(travel), len(KINDS_FOR[theme.notes.type])):
        found.append(("kinds", theme_id))
    if len({right_at(e.options) for e in travel}) < len(travel):
        found.append(("right-place", theme_id))
    return found + repeats(before, travel)


def free_faults(theme_id: str, exercises: Sequence[Exercise], first: int) -> list[tuple[str, list[str]]]:
    """The free checks of the bot's own writer (``free_checks.faults``) on the theme's ``exercises`` from the ``first``
    on, as (key, codes) for each that breaks one: each exercise as the draft of the order it answers (``written``),
    with 3 options at A0 to A2 and 3 or 4 above, and as the stock the theme's other exercises, as the pilot keys a
    theme's stock for the duplicate rule.

    No rule is left out, as none is foreign to a hand-written exercise; but as the order is the one the exercise
    answers, "tags" holds here only that the right option has none (``stock_faults`` holds which tags the wrong ones
    take, and that they differ)."""
    info = ALL_INFO[theme_id]
    keys = [stock_key(e.kind, e.sentence, e.full_sentence) for e in exercises]
    found = []
    for n in range(first, len(exercises)):
        order, draft = written(exercises[n])
        most = 3 if info.theme.level <= Level.A2 else 4  # above A2 a hand-written exercise may also have 3
        order = replace(order, options=min(max(len(exercises[n].options), 3), most))
        codes = faults(order, draft, info, {*keys[:n], *keys[n + 1 :]})
        if codes:
            found.append((exercises[n].key, codes))
    return found


def test_the_files_have_the_writers_shape():
    assert len(WRITER_FILES) == 7  # one per writer
    assert (
        FILES == WRITER_FILES + STARTER_FILES + STOCK_FILES + TRAVEL_FILES + WIDER_FILES
    )  # in this order, so no file renumbers an earlier one
    themes_of = []
    for path in FILES:
        data = json.loads(path.read_text(encoding="utf-8"))
        assert set(data) == {"exercises", "placement"}, path.name
        for item in data["exercises"]:
            assert set(item) == EX_KEYS and isinstance(item["contrast"], bool), (path.name, item)
        for item in data["placement"]:
            assert set(item) == PL_KEYS, (path.name, item)
        for item in data["exercises"] + data["placement"]:
            assert all(set(o) == OPT_KEYS and isinstance(o["right"], bool) for o in item["options"]), (path.name, item)
        sentences = Counter(item["sentence"] for item in data["exercises"])
        assert [s for s, n in sentences.items() if n > 1] == [], path.name
        if path in WRITER_FILES:
            themes_of.append({item["theme"] for item in data["exercises"] + data["placement"]})
    assert sum(map(len, themes_of)) == len(set().union(*themes_of)) == 26  # every theme written by one writer


def test_each_starter_file_holds_two_exercises_a_theme_in_its_interest_and_no_placement():
    for path, interest in zip(STARTER_FILES, STARTER_INTERESTS, strict=True):
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["placement"] == [], path.name
        assert {item["interest"] for item in data["exercises"]} == {interest}, path.name
        themes = [item["theme"] for item in data["exercises"]]
        assert Counter(themes) == dict.fromkeys(FIXTURE_IDS, STARTERS_PER_INTEREST), path.name
        assert list(dict.fromkeys(themes)) == FIXTURE_IDS, path.name  # in the fixture's map order
    assert not [e.key for xs in WRITTEN.values() for e in xs if e.interest in STARTER_INTERESTS]


@pytest.mark.parametrize("theme_id", WITH_EXERCISES)
def test_every_exercise_follows_the_checkers_rules(theme_id):
    """Every exercise keeps the checker's rules for one exercise, each wrong option on a tag a live theme owns, or, on
    a theme not live yet, on a tag of its notes; the writers' set of a fixture theme keeps its limits too."""
    level = ALL_INFO[theme_id].theme.level
    tags = FAMILIES if theme_id in INFO else PACK[theme_id].families
    for e in BY_THEME[theme_id]:
        where = e.key
        assert e.interest in INTERESTS and isinstance(e.contrast, bool), where
        assert text_ok(e.sentence, 220) and text_ok(e.full_sentence, 260), where
        right = right_option(where, e.options, (3, 4), tags)
        if e.kind in GAP_KINDS:
            assert one_gap(e.sentence) and e.full_sentence == e.sentence.replace(GAP, right.text), where
            assert all(len(o.text) <= BUTTON for o in e.options), where
        elif GAP in e.sentence:
            assert one_gap(e.sentence) and e.full_sentence == e.sentence.replace(GAP, right.text), where
        if level <= Level.A1 and e.kind is ExerciseKind.PICK_MEANING:  # the writers gave one; since 2026-12-09 none,
            assert e.translation_ru is None or text_ok(e.translation_ru, 220), where  # as it would give the answer
        elif level <= Level.A1:
            assert text_ok(e.translation_ru, 220), where
        else:
            assert e.translation_ru is None, where
        assert e.gloss is None or (text_ok(e.gloss, 80) and " — " in e.gloss), where
    if theme_id not in WRITTEN:
        return  # a new theme of the course: its stock keeps the rules of its series
    items = WRITTEN[theme_id]
    assert len(items) == PER_THEME
    kinds = Counter(e.kind for e in items)
    assert len(kinds) >= 3 and max(kinds.values()) <= 10, kinds
    assert not [a.key for a, b, c in zip(items, items[1:], items[2:]) if a.kind == b.kind == c.kind]
    interests = Counter(e.interest for e in items)
    assert interests["general"] >= 10 and len(set(interests) - {"general"}) >= 3, interests
    assert 2 <= sum(e.contrast for e in items) <= 6
    if level in LOW:
        assert sum(len(e.options) == 3 for e in items) >= 10
    assert sum(e.gloss is not None for e in items) <= 4
    assert max(Counter(right_at(e.options) for e in items).values()) <= 9


@pytest.mark.parametrize("theme_id", FIXTURE_IDS)
def test_the_starter_exercises_of_a_theme_keep_to_what_its_writers_used(theme_id):
    """Two starter exercises in each interest, in kinds the writers used on the theme and at least two of them; as many
    options as the pipeline gives the level; each wrong option on a tag of its own, one the writers' wrong options
    carry or one the theme borrows (see BORROWED); no contrast."""
    level = INFO[theme_id].theme.level
    written, starters = WRITTEN[theme_id], STARTERS[theme_id]
    assert Counter(e.interest for e in starters) == dict.fromkeys(STARTER_INTERESTS, STARTERS_PER_INTEREST)
    kinds = {e.kind for e in written}
    assert {e.kind for e in starters} <= kinds and len({e.kind for e in starters}) >= min(2, len(kinds))
    allowed = {o.tag for e in written for o in e.options if not o.right} | BORROWED.get(theme_id, set())
    for e in starters:
        wrong = [o.tag for o in e.options if not o.right]
        assert len(e.options) == (3 if level <= Level.A2 else 4), e.key
        assert len(set(wrong)) == len(wrong) and set(wrong) <= allowed, (e.key, wrong)
        assert not e.contrast, e.key
    used = {o.tag for e in starters for o in e.options if not o.right}
    assert BORROWED.get(theme_id, set()) <= used  # no borrowed tag stays in the table unused


def test_a_borrowed_tag_belongs_to_a_theme_no_harder_and_is_new_to_the_writers_set():
    owner = {tag: info.theme for info in THEMES for tag in info.theme.tags}
    for theme_id, tags in BORROWED.items():
        written = {o.tag for e in WRITTEN[theme_id] for o in e.options if not o.right}
        for tag in tags:
            assert owner[tag].level <= INFO[theme_id].theme.level and tag not in written, (theme_id, tag)


def test_the_stock_files_hold_exercises_only_in_map_order_and_a_theme_in_one_file_of_a_series():
    files = {path.name: json.loads(path.read_text(encoding="utf-8")) for path in STOCK_FILES}
    assert stock_files_faults(files) == []
    for rule in SERIES_RULES.values():
        assert set(rule.interests) <= set(INTERESTS) and sum(rule.interests.values()) == rule.per_theme
    assert sum(FIRST_STOCK_INTERESTS.values()) == LIVE_STOCK  # a first series makes its themes live


@pytest.mark.parametrize("theme_id", FIXTURE_IDS)
def test_the_stock_exercises_of_a_theme_keep_to_what_its_writers_used(theme_id):
    """Each series that holds the theme keeps the rules of ``stock_faults`` on it, numbered after the theme's exercises
    of the files before it; a theme no stock file holds yet has none to keep. Every stock exercise keeps the checker's
    rules for one exercise too, in ``test_every_exercise_follows_the_checkers_rules``."""
    before = BY_THEME[theme_id][:FIRST_STOCK]
    for series, themes in SERIES.items():
        exercises = themes.get(theme_id, [])
        if exercises:
            assert stock_faults(theme_id, SERIES_RULES[series].interests, before, exercises) == [], series
        before = [*before, *exercises]


def test_the_first_stock_of_each_new_theme_keeps_the_rules_of_its_series():
    """A new theme's exercises are all stock, from its first; the first series that holds it, one of new themes,
    keeps the rules of ``first_stock_faults`` on its first LIVE_STOCK. A later series of a new theme has no rules yet,
    so none may hold one: it gets its own entry in SERIES_RULES and rules of its own first. None is in the pack yet:
    ``test_the_first_stock_rules_bite`` shows the rules on a series written in the tests."""
    found: dict[tuple[str, str], Any] = {}
    for theme_id in NEW_IDS:
        holding = [series for series, themes in SERIES.items() if themes.get(theme_id)]
        for series in holding[1:]:
            found[theme_id, series] = "a later series of a new theme: give it its own entry and rules in SERIES_RULES"
        if holding:
            first = holding[0]
            faults_found = first_stock_faults(
                PACK[theme_id], SERIES_RULES[first].interests, [], SERIES[first][theme_id]
            )
            if faults_found:
                found[theme_id, first] = faults_found
        in_stock = sum(len(SERIES[series][theme_id]) for series in holding)
        others = (TRAVEL_PER_THEME if theme_id in BY_THEME else 0) + WIDER[theme_id]  # after the stock
        assert len(BY_THEME.get(theme_id, [])) == in_stock + others, theme_id
    assert found == {}


def test_the_travel_files_hold_two_exercises_of_every_theme():
    """The travel files hold every theme of the course, each in one file, and no placement."""
    files_of: Counter[str] = Counter()
    for path in TRAVEL_FILES:
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["placement"] == [], path.name
        files_of.update({item["theme"] for item in data["exercises"]})
    assert files_of == dict.fromkeys(PACK, 1)
    found = {}
    for theme_id in PACK:
        end = len(BY_THEME[theme_id]) - WIDER[theme_id]
        first = end - TRAVEL_PER_THEME
        if broken := travel_faults(theme_id, BY_THEME[theme_id][:first], BY_THEME[theme_id][first:end]):
            found[theme_id] = broken
    assert found == {}


def test_the_wider_files_keep_their_rules():
    """Each wider file holds exercises only, a theme's together, and keeps ``wider_faults`` on every theme it holds."""
    taken = {theme_id: len(xs) - WIDER[theme_id] for theme_id, xs in BY_THEME.items()}
    found = {}
    for path in WIDER_FILES:
        # one character, as wider10 would sort before wider2: after wider9 come widera (the 10th set), widerb, ...
        assert re.fullmatch(r"wider[\da-z]_\w+\.json", path.name), path.name
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["placement"] == [], path.name
        themes = [theme_id for theme_id, _ in groupby(item["theme"] for item in data["exercises"])]
        assert len(themes) == len(set(themes)), path.name
        counts = Counter(item["theme"] for item in data["exercises"])
        for theme_id in themes:
            first, end = taken[theme_id], taken[theme_id] + counts[theme_id]
            before, added = BY_THEME[theme_id][:first], BY_THEME[theme_id][first:end]
            if broken := wider_faults(PACK[theme_id], before, added) + repeats(before, added):
                found[path.name, theme_id] = broken
            taken[theme_id] = end
    assert found == {}


@pytest.mark.parametrize("theme_id", [theme_id for theme_id in PACK if WIDER[theme_id]])
def test_the_wider_exercises_pass_the_free_checks(theme_id):
    assert free_faults(theme_id, BY_THEME[theme_id], len(BY_THEME[theme_id]) - WIDER[theme_id]) == []


# The new themes that have gone live, in the order they went live: the pack's list (course_data/live.json), pinned
# here. A theme on it is never taken off; with each series that makes themes live, they are added there and here.
GONE_LIVE: tuple[str, ...] = (
    "a0-pronouns-it",
    "a0-this-these",
    "a0-to-be-negative",
    "a0-to-be-questions",
    "a0-question-words",
    "a0-please-thanks",
    "a0-possessive-adjectives",
    "a0-from-country",
    "a0-be-age-feelings",
    "a0-it-weather-time",
    "a0-have",
    "a0-place-prepositions",
    "a0-imperative",
    "a0-can",
    "a1-object-pronouns",
    "a1-possessive-s",
    "a1-irregular-plurals",
    "a1-be-or-verb",
    "a1-be-or-do",
    "a1-short-answers",
    "a1-have-questions",
    "a1-frequency-adverbs",
    "a1-like-doing",
    "a1-object-it",
    "a1-word-order-very-much",
    "a1-want-to",
    "a1-requests",
    "a1-suggestions",
    "a1-play-go-do",
    "a1-take-photo",
    "a1-people-suffixes",
    "a1-small-talk",
    "a1-connectors",
    "a1-everybody-is",
    "a1-there-or-it",
    "a1-uncountable-basic",
    "a1-some-any",
    "a1-much-many",
    "a1-how-questions",
    "a1-numbers-dates",
    "a1-telling-time",
    "a1-at-home-work",
    "a1-go-home",
    "a1-transport-prepositions",
    "a1-listen-to",
    "a1-see-look-watch",
    "a1-possessive-pronouns",
    "a1-present-continuous",
    "a1-simple-or-continuous",
    "a1-going-to",
    "a1-was-were",
    "a1-was-born",
    "a2-past-time-words",
    "a2-was-or-did",
    "a2-could-past",
    "a2-past-continuous",
    "a2-past-simple-or-continuous",
    "a2-sequencing",
    "a2-stative-verbs",
    "a2-will-future",
    "a2-future-arrangements",
    "a2-there-was-will-be",
    "a2-zero-conditional",
    "a2-subject-questions",
    "a2-word-questions",
    "a2-what-like",
    "a2-short-replies",
    "a2-much-bigger",
    "a2-superlatives",
    "a2-as-as-same",
    "a2-adverbs-manner",
    "a2-look-feel-adjective",
    "a2-ed-ing-adjectives",
    "a2-a-few-a-little",
    "a2-too-enough",
    "a2-zero-article-general",
    "a2-one-negative",
    "a2-also-too-either",
    "a2-reflexive",
    "a2-two-objects",
    "a2-have-to",
    "a2-should",
    "a2-must",
    "a2-it-is-easy-to",
    "a2-to-for-purpose",
    "a2-one-ones",
    "a2-other-another",
    "a2-place-prepositions-2",
    "a2-movement-prepositions",
    "a2-no-article-phrases",
    "a2-it-takes",
    "a2-make-do",
    "a2-say-tell",
    "a2-teach-learn-lend-borrow",
    "a2-come-go-bring-take",
    "b1-just-already-yet",
    "b1-for-since",
    "b1-perfect-continuous",
    "b1-still-anymore",
    "b1-past-perfect",
    "b1-when-future",
    "b1-second-conditional",
    "b1-by-with",
    "b1-might-may",
    "b1-be-able-to",
    "b1-mustnt-dont-have-to",
    "b1-allowed-supposed",
    "b1-want-someone-to",
    "b1-make-let-help",
    "b1-preposition-ing",
    "b1-so-that-purpose",
    "b1-where-whose",
    "b1-preposition-at-end",
    "b1-indirect-questions",
    "b1-question-word-to",
    "b1-question-tags",
    "b1-negative-questions",
    "b1-so-neither",
    "b1-uncountable-tricky",
    "b1-no-none",
    "b1-friend-of-mine",
    "b1-articles-names",
    "b1-all-every-whole",
    "b1-each-other",
    "b1-so-such",
    "b1-noun-noun",
    "b1-adjective-prepositions",
    "b1-verb-prepositions",
    "b1-answer-or-explain-to",
    "b1-until-by",
    "b1-although-but",
    "b1-arrive-in-at",
    "b1-during-while",
    "b1-like-as",
    "b1-make-do-more",
    "b1-phrasal-pronoun",
    "b1-negative-prefixes",
    "b2-future-continuous-perfect",
    "b2-past-perfect-continuous",
    "b2-would-past-habits",
    "b2-be-used-to",
    "b2-to-ing",
    "b2-gerund-infinitive-meaning",
    "b2-suggest-pattern",
    "b2-reported-questions",
    "b2-reported-commands",
    "b2-unless-in-case",
    "b2-wish-past",
    "b2-must-cant-present",
    "b2-likely-bound",
    "b2-modal-past-deduction",
    "b2-should-have",
    "b2-had-better-rather",
    "b2-passive-tenses",
    "b2-passive-two-objects",
    "b2-have-done",
    "b2-non-defining",
    "b2-participle-after-noun",
    "b2-whatever-however",
    "b2-both-either-neither",
    "b2-most-of",
    "b2-emphatic-do",
    "b2-dummy-it-object",
    "b2-adjective-prepositions-2",
    "b2-verb-prepositions-2",
    "b2-noun-prepositions",
    "b2-despite-because-of",
    "b2-linkers-formal",
    "b2-the-more-the-better",
    "b2-worth-no-point",
    "b2-would-you-mind",
    "b2-adjective-noun-collocations",
    "b2-verb-noun-collocations",
    "b2-confusable-verbs",
    "b2-actually-eventually",
    "b2-hard-hardly",
    "b2-except-besides",
    "b2-in-time-on-time",
    "b2-noun-suffixes",
    "b2-adjective-suffixes",
    "c1-only-inversion",
    "c1-conditional-inversion",
    "c1-if-alternatives",
    "c1-participle-clauses",
    "c1-impersonal-passive",
    "c1-reporting-verbs",
    "c1-neednt-have",
    "c1-could-have",
    "c1-as-if",
    "c1-articles-abstract",
    "c1-adverb-collocations",
    "c1-prefixes",
    "c1-modal-idioms",
    "c1-it-is-time",
    "c1-the-adjective-groups",
    "c1-comparison-advanced",
    "c1-future-in-past",
    "c1-be-to",
    "c1-quantifier-relatives",
    "c1-prepositional-phrases",
    "c2-absolute-constructions",
    "c2-nominal-relative",
    "c2-pseudo-cleft",
    "c2-hedging",
    "c2-were-to",
    "c2-fronting-concession",
    "c2-articles-proper-names",
    "c2-inversion-so-such",
    "c2-inversion-as-than",
    "c2-passive-prepositional",
    "c2-nouns-in-s",
)


def test_the_list_of_new_themes_gone_live_only_grows():
    assert gone_live() == GONE_LIVE, (
        "a theme on src/coach/content/course_data/live.json is never taken off it; a theme added there is added to"
        " GONE_LIVE in this test too"
    )
    assert set(INFO) == set(FIXTURE_IDS) | set(GONE_LIVE)


def test_a_new_theme_is_on_the_list_of_themes_gone_live_once_its_first_stock_is_in():
    """The list, not a count, makes a new theme live: each theme on it has its LIVE_STOCK exercises, and each new
    theme with them is on it."""
    counts = demo_counts()
    short = {theme_id: counts.get(theme_id, 0) for theme_id in gone_live() if counts.get(theme_id, 0) < LIVE_STOCK}
    assert short == {}, f"themes gone live hold fewer than {LIVE_STOCK} exercises"
    waiting = [t for t in NEW_IDS if counts.get(t, 0) >= LIVE_STOCK and t not in gone_live()]
    assert waiting == [], (
        f"{waiting} hold their first {LIVE_STOCK} exercises: add them to the end of the list in"
        " src/coach/content/course_data/live.json (and to GONE_LIVE in this test) to make them live"
    )


def test_a_whole_stock_series_covers_every_theme():
    """Each file of a series is written on a branch of its own, where the series holds only that file's themes, so the
    rules of one theme pass without this; a series of the 26 joins WHOLE_SERIES when its files are merged. A series of
    new themes covers the themes it was written for, each with its own exercises, so it has no whole to check."""
    assert WHOLE_SERIES <= {series for series, rule in SERIES_RULES.items() if not rule.new}
    for series in sorted(WHOLE_SERIES):
        themes = SERIES[series]
        assert set(themes) == set(FIXTURE_IDS), series
        assert sum(map(len, themes.values())) == len(FIXTURE_IDS) * SERIES_RULES[series].per_theme, series


@pytest.mark.parametrize("theme_id", WITH_EXERCISES)
def test_every_stock_exercise_passes_the_free_checks_of_the_bots_own_writer(theme_id):
    """As the starter exercises do (``tests/pipeline/test_free_checks.py``): see ``free_faults``."""
    assert free_faults(theme_id, BY_THEME[theme_id], before_stock(theme_id)) == []


# In-memory stock series, which show that the stock rules bite before any stock file exists.
SAMPLE_THEME = "a1-present-simple"  # A1: three options and a translation; the writers used every kind
SAMPLE_BEFORE = BY_THEME[SAMPLE_THEME][:FIRST_STOCK]
SAMPLE_TAGS = sorted({o.tag for e in WRITTEN[SAMPLE_THEME] for o in e.options if o.tag is not None})
SAMPLE_INTERESTS = ("lol", "lol", "overwatch", "overwatch", "marvel_rivals", "chatting", "chatting", "general")
OTHER_TAG = "should-subj"  # a tag of another theme, c2-subjunctive, which a1-present-simple does not borrow


def sample(n: int, interest: str, kind: ExerciseKind, right: int) -> Exercise:
    """The ``n``-th exercise of a good in-memory stock series on SAMPLE_THEME, keyed after its 24: three options, the
    right one at ``right``, the wrong ones on two of the writers' tags, a pair that changes with ``n``; its sentence is
    numbered, so no two are alike."""
    options = [
        Option(text, False, tag, f"Ошибка {tag}: не та форма.", f"The {tag} mistake: the wrong form.")
        for text, tag in zip(("play", "is play"), SAMPLE_TAGS[n % 3 : n % 3 + 2], strict=True)
    ]
    options.insert(right, Option("plays", True, None, "Так верно: он, она, оно + s.", "Right: he, she, it take -s."))
    sentence = f"Player {n} ___ ranked every evening."
    return Exercise(
        0,
        f"demo-{SAMPLE_THEME}-{FIRST_STOCK + n:02d}",
        SAMPLE_THEME,
        kind,
        interest,
        False,
        sentence,
        sentence.replace(GAP, "plays"),
        tuple(options),
        f"Игрок {n} играет в рейтинг каждый вечер.",
        None,
        INFO[SAMPLE_THEME].title_en,
    )


GOOD = [  # four exercises of each kind, the right option at each place two or three times
    sample(n, interest, GAP_KINDS[n % 2], n % 3) for n, interest in enumerate(SAMPLE_INTERESTS, start=1)
]
SAMPLE_TABLE = SERIES_RULES["stock2"].interests


def spoiled(n: int, **changes: Any) -> list[Exercise]:
    """GOOD with fields of its ``n``-th exercise, counted from 0, replaced."""
    return [replace(e, **changes) if k == n else e for k, e in enumerate(GOOD)]


def retagged(n: int, *tags: str) -> list[Exercise]:
    """GOOD with the wrong options of its ``n``-th exercise on ``tags`` in turn, as many as there are."""
    given = iter(tags)
    return spoiled(n, options=tuple(replace(o, tag=next(given, o.tag)) if o.tag else o for o in GOOD[n].options))


FOURTH = Option("are play", False, SAMPLE_TAGS[4], "Ошибка: are здесь лишнее.", "Wrong: are does not belong here.")
NO_PICK_WORD = [
    replace(e, kind=ExerciseKind.FILL_GAP) if e.kind is ExerciseKind.PICK_WORD else e for e in SAMPLE_BEFORE
]


@pytest.mark.parametrize(
    ("series", "before", "rules"),
    [
        (GOOD, SAMPLE_BEFORE, set()),
        (spoiled(0, interest="general"), SAMPLE_BEFORE, {"interests"}),
        (spoiled(2, sentence=SAMPLE_BEFORE[0].sentence), SAMPLE_BEFORE, {"repeat"}),
        (spoiled(3, full_sentence=SAMPLE_BEFORE[PER_THEME + 1].full_sentence), SAMPLE_BEFORE, {"repeat"}),
        (spoiled(5, full_sentence=GOOD[4].full_sentence), SAMPLE_BEFORE, {"repeat"}),
        (spoiled(6, sentence=GOOD[1].sentence.lower().removesuffix(".")), SAMPLE_BEFORE, {"repeat"}),
        (retagged(1, OTHER_TAG), SAMPLE_BEFORE, {"tags"}),
        (retagged(1, SAMPLE_TAGS[0], SAMPLE_TAGS[0]), SAMPLE_BEFORE, set()),
        (spoiled(4, options=(*GOOD[4].options, FOURTH)), SAMPLE_BEFORE, {"options"}),
        (spoiled(7, contrast=True), SAMPLE_BEFORE, {"contrast"}),
        ([replace(e, kind=ExerciseKind.FILL_GAP) for e in GOOD], SAMPLE_BEFORE, {"kinds"}),
        ([replace(e, options=GOOD[2].options) for e in GOOD], SAMPLE_BEFORE, {"right-place"}),
        (GOOD, NO_PICK_WORD, {"kind"}),
    ],
    ids=[
        "good",
        "an-interest-too-many",
        "a-writers-sentence",
        "a-starters-full-sentence",
        "a-full-sentence-of-the-series",
        "a-sentence-of-the-series-normalised",
        "a-tag-of-another-theme",
        "a-tag-twice",
        "a-fourth-option-at-a1",
        "a-contrast",
        "one-kind-only",
        "the-right-option-at-one-place",
        "a-kind-the-writers-did-not-use",
    ],
)
def test_the_stock_rules_bite(series, before, rules):
    assert {rule for rule, _where in stock_faults(SAMPLE_THEME, SAMPLE_TABLE, before, series)} == rules


def stock_file(*themes: str, placement: Sequence[object] = ()) -> dict[str, list]:
    return {"exercises": [{"theme": theme_id} for theme_id in themes], "placement": list(placement)}


@pytest.mark.parametrize(
    ("files", "rules"),
    [
        (
            {
                "stock2_a0_a1.json": stock_file("a0-to-be", "a0-to-be", "a1-the"),
                "stock2_b1.json": stock_file("b1-passive"),
            },
            set(),
        ),
        ({"stock2_a.json": stock_file("a0-to-be")}, set()),
        ({"stock2_a.json": stock_file("a0-to-be", placement=[{"theme": "a0-to-be"}])}, {"placement"}),
        ({"stock2_a.json": stock_file("a1-the", "a0-to-be")}, {"order"}),
        ({"stock2_a.json": stock_file("a0-to-be", "a1-the", "a0-to-be")}, {"order"}),
        ({"stock2_a.json": stock_file("a0-to-be"), "stock2_b.json": stock_file("a0-to-be", "a1-the")}, {"shared"}),
        ({"stock1_a.json": stock_file("a0-to-be")}, {"table"}),  # a series with no table: there never was a stock1
        (
            {"stock2_a.json": stock_file("a0-to-be"), "stock10_a.json": stock_file("a0-to-be")},
            {"table", "series-order"},
        ),
        ({"stock4_a.json": stock_file("a0-pronouns-it", "a0-this-these", "a1-object-pronouns")}, set()),
        ({"stock4_a.json": stock_file("a1-object-pronouns", "a0-pronouns-it")}, {"order"}),
        ({"stock4_a.json": stock_file("a1-present-simple", "a0-pronouns-it")}, {"themes"}),
        ({"stock2_a.json": stock_file("a0-to-be", "a0-pronouns-it")}, {"themes"}),
    ],
    ids=[
        "good",
        "one-theme",
        "placement",
        "map-order",
        "theme-split",
        "theme-in-two-files",
        "no-table",
        "stock10",
        "new-themes-good",
        "new-themes-out-of-the-courses-order",
        "a-fixture-theme-in-a-series-of-new-themes",
        "a-new-theme-in-a-series-of-the-26",
    ],
)
def test_the_stock_file_rules_bite(files, rules):
    assert {rule for rule, _where in stock_files_faults(files)} == rules


def test_the_free_checks_bite_on_a_stock_series():
    assert free_faults(SAMPLE_THEME, [*SAMPLE_BEFORE, *GOOD], FIRST_STOCK) == []
    dashed = [replace(e, sentence=f"Hey – {e.sentence}", full_sentence=f"Hey – {e.full_sentence}") for e in GOOD[:1]]
    again = replace(GOOD[1], key="demo-a1-present-simple-99")
    found = free_faults(SAMPLE_THEME, [*SAMPLE_BEFORE, *dashed, *GOOD[1:], again], FIRST_STOCK)
    assert found == [(GOOD[0].key, ["dash"]), (GOOD[1].key, ["duplicate"]), (again.key, ["duplicate"])]
    untranslated = free_faults(SAMPLE_THEME, [*SAMPLE_BEFORE, *spoiled(3, translation_ru=None)], FIRST_STOCK)
    assert untranslated == [(GOOD[3].key, ["translation"])]


# An in-memory first series of a new theme (tests/shell/first_stock.py), which shows that the first stock rules bite
# before any such file exists. Its exercise n, counted from 0: kind fill_gap, pick_sentence, pick_reply by n % 3 (the
# kinds of a grammar theme); the four contrast ones (0, 6, 12, 18) on both main mistakes; dative-to twice in 3, 9, 15,
# 19, 22 and 23; one main mistake twice in the others, subject-for-object in 1, 4, 7, 10, 13, 16, 20, his-for-him in
# the rest. A case the rules before 2026-12-11 judged otherwise says so: "refused" a good set, "passed" a bad one.


def as_the_series_was_written_for(theme: CourseTheme) -> CourseTheme:
    """The sample theme with ``dative-to`` in a slot of its own, as its notes stood when the tests' series was written:
    the pack's notes may be revised, and the rules are shown on a theme that has a mistake alone in a slot."""
    mistakes = tuple(replace(m, slot="dative") if m.tag == "dative-to" else m for m in theme.notes.mistakes)
    return replace(theme, notes=replace(theme.notes, mistakes=mistakes))


NEW_THEME = as_the_series_was_written_for(PACK[first_stock.THEME])
NEW_TABLE = SERIES_RULES["stock4"].interests


def exercise_of(item: Mapping[str, Any], n: int) -> Exercise:
    """A stock file's item as the pack makes it, the ``n``-th of its theme."""
    return Exercise(
        0,
        f"demo-{item['theme']}-{n:02d}",
        item["theme"],
        ExerciseKind(item["kind"]),
        item["interest"],
        item["contrast"],
        item["sentence"],
        item["full"],
        tuple(Option(o["text"], o["right"], o["tag"], o["ru"], o["en"]) for o in item["options"]),
        item["translation_ru"],
        item["gloss"],
        ALL_INFO[item["theme"]].title_en,
    )


NEW_GOOD = [exercise_of(item, n) for n, item in enumerate(first_stock.first_series(), start=1)]


def new_spoiled(changes: Mapping[int, Mapping[str, Any]]) -> list[Exercise]:
    """NEW_GOOD with fields of the exercises ``changes`` names, by number from 0, replaced."""
    return [replace(e, **changes.get(n, {})) for n, e in enumerate(NEW_GOOD)]


def wrong_on(n: int, *tags: str) -> dict[str, Any]:
    """The options of NEW_GOOD's ``n``-th exercise with its wrong options on ``tags`` in turn."""
    given = iter(tags)
    return {"options": tuple(o if o.right else replace(o, tag=next(given)) for o in NEW_GOOD[n].options)}


def right_first(e: Exercise) -> dict[str, Any]:
    return {"options": tuple(sorted(e.options, key=lambda o: not o.right))}


SFO, HFH, DAT = "subject-for-object", "his-for-him", "dative-to"
NO_CONTRAST = replace(NEW_THEME, notes=replace(NEW_THEME.notes, contrast=()))
COLLOCATIONS = replace(NEW_THEME, notes=replace(NEW_THEME.notes, type=ThemeType.COLLOCATIONS))  # pick_word, fill_gap
EXTRA = Option("hers", False, HFH, "Ошибка: hers здесь не подходит.", "Wrong: hers does not fit here.")
FILL, WORD, SENTENCE = ExerciseKind.FILL_GAP, ExerciseKind.PICK_WORD, ExerciseKind.PICK_SENTENCE
REPLIES = range(2, 24, 3)  # the pick_reply exercises of NEW_GOOD
SENTENCES = range(1, 24, 3)  # its pick_sentence ones


@pytest.mark.parametrize(
    ("series", "theme", "rules"),
    [
        (NEW_GOOD, NEW_THEME, set()),
        (new_spoiled({22: {"interest": "general"}}), NEW_THEME, {"interests"}),
        (new_spoiled({n: {"kind": WORD} for n in REPLIES}), NEW_THEME, {"kinds"}),  # passed
        (new_spoiled({n: {"kind": FILL if n < 12 else SENTENCE} for n in REPLIES}), NEW_THEME, set()),  # refused
        (new_spoiled({n: {"kind": SENTENCE} for n in (3, 9, 12, 15, 21)}), NEW_THEME, {"kinds"}),  # passed
        (new_spoiled({n: {"kind": FILL} for n in (1, 4, 7, 10, 13)}), NEW_THEME, {"kinds"}),
        (
            new_spoiled(
                {n: {"kind": FILL if n < 12 else WORD} for n in REPLIES} | {n: {"kind": WORD} for n in SENTENCES}
            ),
            COLLOCATIONS,
            set(),  # refused
        ),
        (new_spoiled({0: {"options": (*NEW_GOOD[0].options, EXTRA)}}), NEW_THEME, {"options"}),
        (
            new_spoiled({1: {"options": tuple(replace(o, right=True, tag=None) for o in NEW_GOOD[1].options)}}),
            NEW_THEME,
            {"options"},
        ),
        (new_spoiled({n: right_first(e) for n, e in enumerate(NEW_GOOD)}), NEW_THEME, {"right-place"}),
        (new_spoiled({1: wrong_on(1, "no-third-s", SFO)}), NEW_THEME, {"tags"}),
        (
            new_spoiled({2: {"options": tuple(replace(o, tag=HFH) if o.right else o for o in NEW_GOOD[2].options)}}),
            NEW_THEME,
            {"tags"},
        ),
        (new_spoiled({3: wrong_on(3, SFO, DAT)}), NEW_THEME, {"slot"}),
        (new_spoiled({1: wrong_on(1, SFO, DAT), 2: wrong_on(2, HFH, DAT)}), NEW_THEME, set()),  # refused
        (new_spoiled({0: wrong_on(0, SFO, DAT)}), NEW_THEME, set()),
        (
            new_spoiled({3: wrong_on(3, SFO, SFO), 9: wrong_on(9, SFO, SFO), 15: wrong_on(15, HFH, HFH)}),
            NEW_THEME,
            set(),
        ),
        (
            new_spoiled({n: wrong_on(n, SFO, SFO) if n < 10 else wrong_on(n, HFH, HFH) for n in (3, 9, 15, 19)}),
            NEW_THEME,
            {"coverage"},
        ),
        (new_spoiled({n: wrong_on(n, SFO, SFO) for n in (2, 5, 8, 11)}), NEW_THEME, set()),  # refused
        (new_spoiled({1: {"contrast": True}}), NEW_THEME, {"contrast"}),
        (new_spoiled({0: {"contrast": False}, 3: {"contrast": True}}), NEW_THEME, {"contrast"}),
        (NEW_GOOD, NO_CONTRAST, {"contrast"}),
        (new_spoiled({5: {"sentence": NEW_GOOD[4].sentence}}), NEW_THEME, {"repeat"}),
    ],
    ids=[
        "good",
        "an-interest-too-many",
        "a-kind-its-type-is-not-written-in",
        "two-kinds-of-three",
        "pick-sentence-thirteen-times",
        "fill-gap-thirteen-times",
        "a-collocations-theme-in-its-two-kinds",
        "a-fourth-option-at-a1",
        "three-right-options",
        "the-right-option-at-one-place",
        "a-tag-not-of-the-notes",
        "a-right-option-with-a-tag",
        "two-slots-in-a-gap-kind",
        "two-slots-in-whole-sentence-kinds",
        "a-contrast-gap-exercise-adds-its-contrast-tag",
        "a-mistake-alone-in-its-slot-in-three",
        "a-mistake-in-two",
        "a-mistake-in-fifteen",
        "five-contrast-exercises",
        "a-contrast-exercise-without-a-contrast-tag",
        "contrast-exercises-with-no-contrast-in-the-notes",
        "a-repeat",
    ],
)
def test_the_first_stock_rules_bite(series, theme, rules):
    assert {rule for rule, _where in first_stock_faults(theme, NEW_TABLE, [], series)} == rules


def test_the_free_checks_bite_on_a_first_stock_series():
    assert free_faults(first_stock.THEME, NEW_GOOD, 0) == []
    first = NEW_GOOD[0]
    dashed = new_spoiled({0: {"sentence": f"Hey – {first.sentence}", "full_sentence": f"Hey – {first.full_sentence}"}})
    assert free_faults(first_stock.THEME, dashed, 0) == [(first.key, ["dash"])]
    untranslated = free_faults(first_stock.THEME, new_spoiled({4: {"translation_ru": None}}), 0)
    assert untranslated == [(NEW_GOOD[4].key, ["translation"])]


def test_the_writers_exercises_keep_the_keys_they_had_before_the_starter_files():
    """Numbered alone, as the pack was before the starter files, the writers' 520 exercises get the keys they have in
    the whole pack: a changed key would make a load treat a stored exercise as a new one."""
    alone = numbered_alone(WRITER_FILES)
    assert len(alone) == 26 * PER_THEME == 520
    assert [(e.key, e.theme_id, e.sentence) for xs in WRITTEN.values() for e in xs] == sorted(
        alone, key=lambda row: FIXTURE_IDS.index(row[1])
    )
    assert [(e.key, e.theme_id, e.sentence) for e in EXERCISES[: len(alone)]] == alone


def test_the_writers_and_starter_exercises_keep_the_keys_they_had_before_the_stock_files():
    """Numbered alone, as the pack was before the stock files, the 624 exercises of the writers' and starter files get
    the keys they have in the whole pack, live for learners under them: the stock exercises come after them."""
    alone = numbered_alone(WRITER_FILES + STARTER_FILES)
    assert len(alone) == 26 * FIRST_STOCK == 624
    assert [(e.key, e.theme_id, e.sentence) for t in FIXTURE_IDS for e in BY_THEME[t][:FIRST_STOCK]] == sorted(
        alone, key=lambda row: FIXTURE_IDS.index(row[1])
    )
    assert [(e.key, e.theme_id, e.sentence) for e in EXERCISES[: len(alone)]] == alone


@pytest.mark.parametrize("theme_id", list(INFO))
def test_every_placement_question_follows_the_checkers_rules(theme_id):
    """Three questions for each fixture theme below C2; none for a new theme of the course, which is never placed."""
    questions = [q for q in PLACEMENT if q.item.theme_id == theme_id]
    placed = theme_id in FIXTURE_IDS and INFO[theme_id].theme.level is not Level.C2
    assert len(questions) == (PLACEMENT_PER_THEME if placed else 0)
    for q in questions:
        assert text_ok(q.sentence, 220) and one_gap(q.sentence), q.item.id
        right_option(q.item.id, q.options, (4,))
        assert all(len(o.text) <= BUTTON for o in q.options), q.item.id
    if questions:
        assert len({right_at(q.options) for q in questions}) >= 2  # the right option moves


def test_the_exercises_are_the_files_in_the_content_model():
    """Every exercise of the files is on a theme of the course and becomes an exercise of the content model; those of
    the live themes are the pack's, the others wait until their theme goes live."""
    items = raw("exercises")
    assert {item["theme"] for item in items} <= set(PACK)
    in_stock = sum(len(xs) for themes in SERIES.values() for xs in themes.values())
    travel = TRAVEL_PER_THEME * len(PACK)
    assert len(items) == len(ALL_EXERCISES) == 26 * FIRST_STOCK + in_stock + travel + WIDER.total()
    assert travel == 474
    assert EXERCISES == [e for e in ALL_EXERCISES if e.theme_id in INFO]
    made = {(e.theme_id, e.sentence): e for e in ALL_EXERCISES}
    for item in items:
        e = made[item["theme"], item["sentence"]]
        assert (e.id, e.kind, e.interest, e.contrast, e.full_sentence, e.translation_ru, e.gloss) == (
            0,
            ExerciseKind(item["kind"]),
            item["interest"],
            item["contrast"],
            item["full"],
            item["translation_ru"],
            item["gloss"],
        )
        assert e.options == tuple(Option(o["text"], o["right"], o["tag"], o["ru"], o["en"]) for o in item["options"])
        assert e.term_en == ALL_INFO[e.theme_id].title_en
    for theme_id, xs in BY_THEME.items():  # numbered in file order within the theme
        assert [e.sentence for e in xs] == [item["sentence"] for item in items if item["theme"] == theme_id]
        assert [e.key for e in xs] == [f"demo-{theme_id}-{n:02d}" for n in range(1, len(xs) + 1)]
        stock = [e for themes in SERIES.values() for e in themes.get(theme_id, [])]
        last = TRAVEL_PER_THEME + WIDER[theme_id]  # the travel files' and the wider files' come last
        assert xs[before_stock(theme_id) : -last] == stock


def test_the_placement_questions_take_the_fixtures_item_ids():
    fixture = fixture_placement(fixture_themes()[0])
    assert len(PLACEMENT) == len(fixture) == 25 * PLACEMENT_PER_THEME
    assert {(q.item, q.held_back) for q in PLACEMENT} == {(q.item, q.held_back) for q in fixture}
    items = raw("placement")
    assert len(items) == len(PLACEMENT)
    for theme_id in INFO:
        ours = [q for q in PLACEMENT if q.item.theme_id == theme_id]
        theirs = [item for item in items if item["theme"] == theme_id]
        assert [q.item.id for q in ours] == [f"pl-{theme_id}-{k}" for k in range(1, len(theirs) + 1)]
        assert [(q.sentence, q.options) for q in ours] == [
            (
                item["sentence"],
                tuple(Option(o["text"], o["right"], o["tag"], o["ru"], o["en"]) for o in item["options"]),
            )
            for item in theirs
        ]


def changed_words(demo_title: str, fixture_title: str) -> set[tuple[str, str]]:
    """The words where two titles of as many words differ, as (the fixture's word, the demo's word)."""
    ours, theirs = demo_title.split(" "), fixture_title.split(" ")
    assert len(ours) == len(theirs), (demo_title, fixture_title)
    return {(f, d) for d, f in zip(ours, theirs) if d != f}


def test_the_demo_keeps_the_fixtures_cards_with_natural_titles_on_the_courses_map():
    """The 26 keep the fixture's ids, levels, risks, rule cards and tags, with natural titles; their order and
    prerequisites, and every new live theme, are the course's (``coach.content.course``)."""
    fixture, fixture_families = fixture_themes()
    by_id = {info.theme.id: info for info in fixture}
    assert set(by_id) <= set(INFO) and set(INFO) - set(by_id) <= set(NEW_IDS)
    course, families = live_themes(frozenset(INFO))
    assert [info.theme for info in THEMES] == [info.theme for info in course] and FAMILIES == families
    assert {tag: FAMILIES[tag] for tag in fixture_families} == fixture_families
    build_map([info.theme for info in THEMES], FAMILIES)
    ours = [info for info in THEMES if info.theme.id in by_id]
    for info in ours:
        theirs = by_id[info.theme.id]
        assert (info.rule_card_ru, info.theme.level, info.theme.risk) == (
            theirs.rule_card_ru,
            theirs.theme.level,
            theirs.theme.risk,
        )
        assert set(theirs.theme.tags) <= set(info.theme.tags)
    assert not [info.theme.id for info in THEMES if "&" in info.title_ru + info.title_en or info.retired]
    pairs = [(info, by_id[info.theme.id]) for info in ours]
    ru = set().union(*(changed_words(d.title_ru, f.title_ru) for d, f in pairs))
    en = set().union(*(changed_words(d.title_en, f.title_en) for d, f in pairs))
    assert en == {("&", "and")}
    assert len(ru) == 1 and next(iter(ru))[0] == "&"  # one Russian word for "and" in every title


async def test_the_pack_loads_after_the_fixture_and_serves_every_theme(pool, content, contents):
    """On the course's map the 26 stand in another order, with other prerequisites and more tags than the fixture's,
    so the load raises the map version."""
    async with pool.connection() as conn:
        loaded = await replace_content(conn, THEMES, FAMILIES, EXERCISES, PLACEMENT, T0)
        assert await placement_pool(conn) == sorted(PLACEMENT, key=lambda q: q.item.id)
        live = await (await conn.execute("select key from coach.exercise where status = 'live'")).fetchall()
    assert (loaded.version, loaded.map_version) == (content.version + 1, content.map_version + 1)
    assert loaded.tmap == build_map([info.theme for info in THEMES], FAMILIES)
    assert dict(loaded.themes) == INFO
    assert sorted(row["key"] for row in live) == sorted(e.key for e in EXERCISES)  # the fixture's are hidden
    await make_learner(pool, loaded)
    made = {e.key: e for e in EXERCISES}
    async with learner_tx(pool, contents, 1001, T0) as tx:
        assert tx is not None
        for serial, theme_id in enumerate(loaded.tmap.themes, start=1):
            sent = await stock.reserve(tx, ExerciseRequest(theme_id, Purpose.MAIN, serial=serial))
            assert sent is not None, theme_id
            assert sent.exercise.theme_id == theme_id and replace(sent.exercise, id=0) == made[sent.exercise.key]


@pytest.mark.parametrize("exercise", ALL_EXERCISES, ids=lambda e: e.key)
def test_every_exercise_renders_as_telegram_html(exercise):
    info = ALL_INFO[exercise.theme_id]
    level = info.theme.level
    texts = [question_screen(exercise, 7, level=level, rule_button=True, t=texts_ru).text]
    for lang in ("ru", "en"):
        for chosen in [*range(len(exercise.options)), None]:  # every option once, then "I don't know"
            screen = explanation_screen(
                exercise,
                chosen,
                theme_title=info.title_ru,
                title_lang="ru",
                explain_lang=lang,
                level=level,
                counter_line=COUNTER,
                serial=7,
                extras_due=False,
                t=texts_ru,
            )
            texts.append(screen.text)
    for text in texts:
        assert_telegram_html(text)


@pytest.mark.parametrize("question", PLACEMENT, ids=lambda q: q.item.id)
def test_every_placement_question_renders_as_telegram_html(question: PlacementQuestion):
    screen = placement._question_screen(1, 1, question, texts_ru)
    assert_telegram_html(screen.text)
    assert [len(row) for row in screen.rows] == [1, 1, 1, 1, 1]  # an option a button, then "I don't know"


def run_loader(cwd: Path, *flags: str, **env: str) -> subprocess.CompletedProcess[str]:
    """The loader as a developer runs it, from a folder with no .env, given only these flags and variables."""
    return subprocess.run(
        [sys.executable, "-m", "coach.content.load", *flags],
        cwd=cwd,
        env={"PATH": os.environ["PATH"], "PYTHONPATH": str(SRC), **env},
        capture_output=True,
        text=True,
        check=False,
    )


async def test_the_loader_writes_the_demo_pack(pool, content, tmp_path):
    done = run_loader(tmp_path, "--demo", COACH_DATABASE_URL=pool.conninfo)
    assert done.returncode == 0, done.stderr
    async with pool.connection() as conn:
        loaded = await load_content(conn)
        query = "select key from coach.exercise where status = 'live' and lang = 'en'"  # the packs are loaded with it
        live = await (await conn.execute(query)).fetchall()
        questions = await placement_pool(conn, "en")
    assert (loaded.version, loaded.map_version) == (content.version + 1, content.map_version + 1)
    assert {theme_id: info for theme_id, info in loaded.themes.items() if info.lang == "en"} == INFO
    assert sorted(row["key"] for row in live) == sorted(e.key for e in EXERCISES)
    assert questions == sorted(PLACEMENT, key=lambda q: q.item.id)


@pytest.mark.parametrize("flags", [(), ("--demo", "--fixture")], ids=["neither", "both"])
async def test_the_loader_takes_exactly_one_pack(pool, content, tmp_path, flags):
    done = run_loader(tmp_path, *flags, COACH_DATABASE_URL=pool.conninfo)
    assert done.returncode == 2 and "--demo" in done.stderr and "--fixture" in done.stderr
    async with pool.connection() as conn:
        assert (await load_content(conn)).version == content.version  # nothing written


def test_the_loader_refuses_a_remote_database_for_the_demo_too(tmp_path):
    done = run_loader(tmp_path, "--demo", COACH_DATABASE_URL="postgresql://u@db.example.invalid:5432/postgres")
    assert done.returncode == 2 and "--allow-remote" in done.stderr  # refused before any connection


def test_no_right_sentence_says_a_word_twice_in_a_row():
    """A blind solver's find (2026-12-10): a gap that left its noun in the sentence while every option repeated it gave
    "Can we have the bill bill, please?", and the rule that the full sentence is the sentence with the right option in
    it held all the same. "had had" and "that that" are English."""
    twice = re.compile(r"\b([A-Za-z']+)\s+\1\b", re.IGNORECASE)
    found = [(e.key, m.group(0)) for e in ALL_EXERCISES if (m := twice.search(e.full_sentence))]
    assert [(key, words) for key, words in found if words.lower() not in ("had had", "that that")] == []


def test_no_english_sentence_or_option_holds_a_long_dash():
    """The founder's eye (2026-12-08): a long dash inside an English sentence looks wrong in a question. Russian text
    keeps its dashes, so a text with Cyrillic letters (a cue, a meaning, a sentence with its translation) is left
    alone."""
    shown = [
        (e.key, text) for e in ALL_EXERCISES for text in (e.sentence, e.full_sentence, *(o.text for o in e.options))
    ]
    shown += [(q.item.id, text) for q in PLACEMENT for text in (q.sentence, *(o.text for o in q.options))]
    english = [(key, text) for key, text in shown if not any("а" <= ch.lower() <= "я" or ch in "ёЁ" for ch in text)]
    assert [(key, text) for key, text in english if "—" in text or "–" in text] == []
