"""The demo pack: realistic exercises for a try-out in Telegram, written by seven writers as JSON files; the first
exercises for Marvel Rivals and for chatting, two starter files written to the AI writer's rules; and the stock files,
series of exercises written by hand later, each series adding the same number to every theme it holds. Every rule the
writers' checker enforced is checked here, on the files and on the content built from them, so these tests now guard
the data; the starter and stock files keep the rules of their own sets as well. The pack keeps the fixture's map, loads
after it, serves every theme and renders as HTML Telegram accepts.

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
from typing import Any

import pytest

from coach.content import demo
from coach.content.demo import demo_exercises, demo_placement, demo_themes
from coach.content.fixture import fixture_placement, fixture_themes
from coach.content.model import INTERESTS, Exercise, ExerciseKind, Option, PlacementQuestion
from coach.engine.levels import Level
from coach.engine.notebook import ExerciseRequest, Purpose
from coach.engine.themes import build_map
from coach.flow import placement
from coach.pipeline.candidate import normalise, stock_key
from coach.pipeline.free_checks import faults
from coach.render import markup, texts_ru
from coach.render.exercise import explanation_screen, question_screen
from coach.store import stock
from coach.store.content import load_content, placement_pool, replace_content
from coach.store.learners import learner_tx
from tests.pipeline.samples import written
from tests.shell.conftest import T0, make_learner
from tests.shell.telegram_html import assert_telegram_html

SRC = Path(__file__).resolve().parents[2] / "src"
FILES = sorted(demo.DATA.glob("*.json"))
STARTER_INTERESTS = ("chatting", "marvel_rivals")  # the interests the writers left out, in the order of their files
STARTER_FILES = [demo.DATA / f"starter_{interest}.json" for interest in STARTER_INTERESTS]
STOCK_NAME = re.compile(
    r"stock\d+_.*\.json"
)  # a stock file: its series ("stock2"), "_", any name, as stock2_a0_a1.json
STOCK_FILES = [path for path in FILES if STOCK_NAME.fullmatch(path.name)]  # they sort after the starter files
WRITER_FILES = [path for path in FILES if path not in STARTER_FILES + STOCK_FILES]  # one a writer, named by its levels
THEMES, FAMILIES = demo_themes()
EXERCISES = demo_exercises(THEMES)
PLACEMENT = demo_placement(THEMES)
INFO = {info.theme.id: info for info in THEMES}
BY_THEME: dict[str, list[Exercise]] = defaultdict(list)
for _exercise in EXERCISES:
    BY_THEME[_exercise.theme_id].append(_exercise)

# The writers' checker: the shape of a file, and the limits of a theme's set.
EX_KEYS = {"theme", "kind", "interest", "contrast", "sentence", "full", "options", "translation_ru", "gloss"}
OPT_KEYS = {"text", "right", "tag", "ru", "en"}
PL_KEYS = {"theme", "sentence", "options"}
PER_THEME, PLACEMENT_PER_THEME, BUTTON = 20, 3, 20
STARTERS_PER_INTEREST = 2  # a theme's exercises in each starter file, numbered after the writers' PER_THEME
FIRST_STOCK = PER_THEME + STARTERS_PER_INTEREST * len(STARTER_INTERESTS)  # 24: a theme's exercises before its stock
WRITTEN = {theme_id: xs[:PER_THEME] for theme_id, xs in BY_THEME.items()}  # the writers' files sort first,
STARTERS = {theme_id: xs[PER_THEME:FIRST_STOCK] for theme_id, xs in BY_THEME.items()}  # the starter files next,
# and the stock files last, series after series. A series holds, on each theme it holds, as many exercises of each
# interest as its table here counts; the next series adds its own table.
SERIES_INTERESTS: dict[str, dict[str, int]] = {
    "stock2": {"lol": 2, "overwatch": 2, "marvel_rivals": 1, "chatting": 2, "general": 1},
    "stock3": {"lol": 1, "overwatch": 1, "marvel_rivals": 2, "chatting": 1, "general": 3},
}
WHOLE_SERIES = {
    "stock2",
    "stock3",
}  # the series whose files are all in the pack; one being written is added when it is merged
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


def right_option(where: str, options: tuple[Option, ...], counts: tuple[int, ...]) -> Option:
    """The one right option, once every option follows the checker's rules."""
    assert len(options) in counts, where
    for o in options:
        assert text_ok(o.text, 160) and text_ok(o.why_ru, 200) and text_ok(o.why_en, 200), (where, o)
        assert o.tag is None if o.right else o.tag in FAMILIES, (where, o)  # a tag some theme of the map owns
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


def stock_series() -> dict[str, dict[str, list[Exercise]]]:
    """The stock files' exercises as the pack numbers them, by series and by theme: series "stock2" holds those of
    every stock2_*.json, and a theme's come after its FIRST_STOCK in file order."""
    taken = Counter(dict.fromkeys(BY_THEME, FIRST_STOCK))
    series: dict[str, dict[str, list[Exercise]]] = defaultdict(lambda: defaultdict(list))
    for path in STOCK_FILES:
        for item in json.loads(path.read_text(encoding="utf-8"))["exercises"]:
            theme_id = item["theme"]
            series[series_of(path.name)][theme_id].append(BY_THEME[theme_id][taken[theme_id]])
            taken[theme_id] += 1
    return series


SERIES = stock_series()


def numbered_alone(paths: Sequence[Path]) -> list[tuple[str, str, str]]:
    """The exercises of ``paths`` as (key, theme, sentence), numbered as a pack of these files alone would number them."""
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
    order ("order"); its series has a table in SERIES_INTERESTS ("table"); a theme is in one file of a series at most
    ("shared"); and the series sort as the pack reads the files, by name, so that no series is numbered before an
    earlier one: stock10 would sort before stock2 ("series-order")."""
    rank = {theme_id: n for n, theme_id in enumerate(INFO)}
    found = []
    files_of: dict[tuple[str, str], list[str]] = defaultdict(list)
    numbers = []
    for name in sorted(files):
        series, data = series_of(name), files[name]
        numbers.append(int(series.removeprefix("stock")))
        if data.get("placement") != []:
            found.append(("placement", name))
        if series not in SERIES_INTERESTS:
            found.append(("table", name))
        themes = [item["theme"] for item in data["exercises"]]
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
    (2026-12-10). That the wrong options are different mistakes, each a real one, is for the readers to judge. The series holds as many exercises of each interest as ``interests`` counts ("interests"); at least
    two kinds, or the one the writers used, and none in more than half the series ("kinds"); the right option at no
    place in more than half of it ("right-place"). Nothing is written twice: no exercise of the series has the sentence
    or the full sentence of another exercise of the theme, one numbered before it or one of the series ("repeat")."""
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
    seen = {text: e.key for e in before for text in texts(e)}
    for e in series:
        found += [("repeat", f"{e.key} has {text!r} of {seen[text]}") for text in sorted(texts(e)) if text in seen]
        seen.update(dict.fromkeys(texts(e), e.key))
    return found


def free_faults(theme_id: str, exercises: Sequence[Exercise], first: int) -> list[tuple[str, list[str]]]:
    """The free checks of the bot's own writer (``free_checks.faults``) on the theme's ``exercises`` from the ``first``
    on, as (key, codes) for each that breaks one: each exercise as the draft of the order it answers (``written``),
    with 3 options at A0 to A2 and 3 or 4 above, and as the stock the theme's other exercises, as the pilot keys a
    theme's stock for the duplicate rule.

    No rule is left out, as none is foreign to a hand-written exercise; but as the order is the one the exercise
    answers, "tags" holds here only that the right option has none (``stock_faults`` holds which tags the wrong ones
    take, and that they differ)."""
    info = INFO[theme_id]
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
    assert FILES == WRITER_FILES + STARTER_FILES + STOCK_FILES  # in this order, so no file renumbers an earlier one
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
        assert Counter(themes) == dict.fromkeys(INFO, STARTERS_PER_INTEREST), path.name
        assert list(dict.fromkeys(themes)) == list(INFO), path.name  # in map order
    assert not [e.key for xs in WRITTEN.values() for e in xs if e.interest in STARTER_INTERESTS]


@pytest.mark.parametrize("theme_id", list(INFO))
def test_every_exercise_follows_the_checkers_rules(theme_id):
    """Every exercise keeps the checker's rules for one exercise; the writers' set of the theme keeps its limits too."""
    level = INFO[theme_id].theme.level
    for e in BY_THEME[theme_id]:
        where = e.key
        assert e.interest in INTERESTS and isinstance(e.contrast, bool), where
        assert text_ok(e.sentence, 220) and text_ok(e.full_sentence, 260), where
        right = right_option(where, e.options, (3, 4))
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


@pytest.mark.parametrize("theme_id", list(INFO))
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
    assert all(set(table) <= set(INTERESTS) for table in SERIES_INTERESTS.values())


@pytest.mark.parametrize("theme_id", list(INFO))
def test_the_stock_exercises_of_a_theme_keep_to_what_its_writers_used(theme_id):
    """Each series that holds the theme keeps the rules of ``stock_faults`` on it, numbered after the theme's exercises
    of the files before it; a theme no stock file holds yet has none to keep. Every stock exercise keeps the checker's
    rules for one exercise too, in ``test_every_exercise_follows_the_checkers_rules``."""
    before = BY_THEME[theme_id][:FIRST_STOCK]
    for series, themes in SERIES.items():
        exercises = themes.get(theme_id, [])
        if exercises:
            assert stock_faults(theme_id, SERIES_INTERESTS[series], before, exercises) == [], series
        before = [*before, *exercises]


def test_a_whole_stock_series_covers_every_theme():
    """Each file of a series is written on a branch of its own, where the series holds only that file's themes, so the
    rules of one theme pass without this; a series joins WHOLE_SERIES when its files are merged."""
    assert WHOLE_SERIES <= set(SERIES_INTERESTS)
    for series in sorted(WHOLE_SERIES):
        themes = SERIES[series]
        assert set(themes) == set(INFO), series
        assert sum(map(len, themes.values())) == len(INFO) * sum(SERIES_INTERESTS[series].values()), series


@pytest.mark.parametrize("theme_id", list(INFO))
def test_every_stock_exercise_passes_the_free_checks_of_the_bots_own_writer(theme_id):
    """As the starter exercises do (``tests/pipeline/test_free_checks.py``): see ``free_faults``."""
    assert free_faults(theme_id, BY_THEME[theme_id], FIRST_STOCK) == []


# In-memory stock series, which show that the stock rules bite before any stock file exists.
SAMPLE_THEME = "a1-present-simple"  # A1: three options and a translation; the writers used every kind
SAMPLE_BEFORE = BY_THEME[SAMPLE_THEME][:FIRST_STOCK]
SAMPLE_TAGS = sorted({o.tag for e in WRITTEN[SAMPLE_THEME] for o in e.options if o.tag is not None})
SAMPLE_INTERESTS = ("lol", "lol", "overwatch", "overwatch", "marvel_rivals", "chatting", "chatting", "general")
OTHER_TAG = INFO["c2-subjunctive"].theme.tags[0]  # a tag of another theme, which a1-present-simple does not borrow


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
SAMPLE_TABLE = SERIES_INTERESTS["stock2"]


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
        ({"stock9_a.json": stock_file("a0-to-be")}, {"table"}),
        (
            {"stock2_a.json": stock_file("a0-to-be"), "stock10_a.json": stock_file("a0-to-be")},
            {"table", "series-order"},
        ),
    ],
    ids=["good", "one-theme", "placement", "map-order", "theme-split", "theme-in-two-files", "no-table", "stock10"],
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


def test_the_writers_exercises_keep_the_keys_they_had_before_the_starter_files():
    """Numbered alone, as the pack was before the starter files, the writers' 520 exercises get the keys they have in
    the whole pack: a changed key would make a load treat a stored exercise as a new one."""
    alone = numbered_alone(WRITER_FILES)
    assert len(alone) == 26 * PER_THEME == 520
    assert [(e.key, e.theme_id, e.sentence) for xs in WRITTEN.values() for e in xs] == sorted(
        alone, key=lambda row: list(INFO).index(row[1])
    )
    assert [(e.key, e.theme_id, e.sentence) for e in EXERCISES[: len(alone)]] == alone


def test_the_writers_and_starter_exercises_keep_the_keys_they_had_before_the_stock_files():
    """Numbered alone, as the pack was before the stock files, the 624 exercises of the writers' and starter files get
    the keys they have in the whole pack, live for learners under them: the stock exercises come after them."""
    alone = numbered_alone(WRITER_FILES + STARTER_FILES)
    assert len(alone) == 26 * FIRST_STOCK == 624
    assert [(e.key, e.theme_id, e.sentence) for xs in BY_THEME.values() for e in xs[:FIRST_STOCK]] == sorted(
        alone, key=lambda row: list(INFO).index(row[1])
    )
    assert [(e.key, e.theme_id, e.sentence) for e in EXERCISES[: len(alone)]] == alone


@pytest.mark.parametrize("theme_id", list(INFO))
def test_every_placement_question_follows_the_checkers_rules(theme_id):
    questions = [q for q in PLACEMENT if q.item.theme_id == theme_id]
    assert len(questions) == (0 if INFO[theme_id].theme.level is Level.C2 else PLACEMENT_PER_THEME)
    for q in questions:
        assert text_ok(q.sentence, 220) and one_gap(q.sentence), q.item.id
        right_option(q.item.id, q.options, (4,))
        assert all(len(o.text) <= BUTTON for o in q.options), q.item.id
    if questions:
        assert len({right_at(q.options) for q in questions}) >= 2  # the right option moves


def test_the_exercises_are_the_files_in_the_content_model():
    items = raw("exercises")
    in_stock = sum(len(xs) for themes in SERIES.values() for xs in themes.values())
    assert len(items) == len(EXERCISES) == 26 * FIRST_STOCK + in_stock == 624 + in_stock
    made = {(e.theme_id, e.sentence): e for e in EXERCISES}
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
        assert e.term_en == INFO[e.theme_id].title_en
    for theme_id, xs in BY_THEME.items():  # numbered in file order within the theme
        assert [e.sentence for e in xs] == [item["sentence"] for item in items if item["theme"] == theme_id]
        assert [e.key for e in xs] == [f"demo-{theme_id}-{n:02d}" for n in range(1, len(xs) + 1)]
        assert xs[FIRST_STOCK:] == [e for themes in SERIES.values() for e in themes.get(theme_id, [])]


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


def test_the_demo_keeps_the_fixtures_map_and_cards_with_natural_titles():
    fixture, fixture_families = fixture_themes()
    assert [info.theme for info in THEMES] == [info.theme for info in fixture] and FAMILIES == fixture_families
    assert build_map([info.theme for info in THEMES], FAMILIES) == build_map(
        [info.theme for info in fixture], fixture_families
    )
    assert [info.rule_card_ru for info in THEMES] == [info.rule_card_ru for info in fixture]
    assert not [info.theme.id for info in THEMES if "&" in info.title_ru + info.title_en or info.retired]
    ru = set().union(*(changed_words(d.title_ru, f.title_ru) for d, f in zip(THEMES, fixture)))
    en = set().union(*(changed_words(d.title_en, f.title_en) for d, f in zip(THEMES, fixture)))
    assert en == {("&", "and")}
    assert len(ru) == 1 and next(iter(ru))[0] == "&"  # one Russian word for "and" in every title


async def test_the_pack_loads_after_the_fixture_and_serves_every_theme(pool, content, contents):
    async with pool.connection() as conn:
        loaded = await replace_content(conn, THEMES, FAMILIES, EXERCISES, PLACEMENT, T0)
        assert await placement_pool(conn) == sorted(PLACEMENT, key=lambda q: q.item.id)
        live = await (await conn.execute("select key from coach.exercise where status = 'live'")).fetchall()
    assert (loaded.version, loaded.map_version, loaded.tmap) == (content.version + 1, content.map_version, content.tmap)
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


@pytest.mark.parametrize("exercise", EXERCISES, ids=lambda e: e.key)
def test_every_exercise_renders_as_telegram_html(exercise):
    info = INFO[exercise.theme_id]
    level = info.theme.level
    texts = [question_screen(exercise, 7, level=level, rule_button=True).text]
    for lang in ("ru", "en"):
        for chosen in [*range(len(exercise.options)), None]:  # every option once, then "I don't know"
            screen = explanation_screen(
                exercise,
                chosen,
                theme_title=info.title_ru,
                explain_lang=lang,
                level=level,
                counter_line=COUNTER,
                serial=7,
                extras_due=False,
            )
            texts.append(screen.text)
    for text in texts:
        assert_telegram_html(text)


@pytest.mark.parametrize("question", PLACEMENT, ids=lambda q: q.item.id)
def test_every_placement_question_renders_as_telegram_html(question: PlacementQuestion):
    screen = placement._question_screen(1, 1, question)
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
        live = await (await conn.execute("select key from coach.exercise where status = 'live'")).fetchall()
        questions = await placement_pool(conn)
    assert (loaded.version, loaded.map_version, dict(loaded.themes)) == (content.version + 1, content.map_version, INFO)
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
    found = [(e.key, m.group(0)) for e in EXERCISES if (m := twice.search(e.full_sentence))]
    assert [(key, words) for key, words in found if words.lower() not in ("had had", "that that")] == []


def test_no_english_sentence_or_option_holds_a_long_dash():
    """The founder's eye (2026-12-08): a long dash inside an English sentence looks wrong in a question. Russian text
    keeps its dashes, so a text with Cyrillic letters (a cue, a meaning, a sentence with its translation) is left
    alone."""
    shown = [(e.key, text) for e in EXERCISES for text in (e.sentence, e.full_sentence, *(o.text for o in e.options))]
    shown += [(q.item.id, text) for q in PLACEMENT for text in (q.sentence, *(o.text for o in q.options))]
    english = [(key, text) for key, text in shown if not any("а" <= ch.lower() <= "я" or ch in "ёЁ" for ch in text)]
    assert [(key, text) for key, text in english if "—" in text or "–" in text] == []
