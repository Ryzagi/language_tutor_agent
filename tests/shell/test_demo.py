"""The demo pack: realistic exercises for a try-out in Telegram, written by seven writers as JSON files. Every rule the
writers' checker enforced is checked here, on the files and on the content built from them, so these tests now guard
the data. The pack keeps the fixture's map, loads after it, serves every theme and renders as HTML Telegram accepts."""

import json
import os
import subprocess
import sys
from collections import Counter, defaultdict
from dataclasses import replace
from pathlib import Path

import pytest

from coach.content import demo
from coach.content.demo import demo_exercises, demo_placement, demo_themes
from coach.content.fixture import fixture_placement, fixture_themes
from coach.content.model import INTERESTS, Exercise, ExerciseKind, Option, PlacementQuestion
from coach.engine.levels import Level
from coach.engine.notebook import ExerciseRequest, Purpose
from coach.engine.themes import build_map
from coach.flow import placement
from coach.render import markup, texts_ru
from coach.render.exercise import explanation_screen, question_screen
from coach.store import stock
from coach.store.content import load_content, placement_pool, replace_content
from coach.store.learners import learner_tx
from tests.shell.conftest import T0, make_learner
from tests.shell.telegram_html import assert_telegram_html

SRC = Path(__file__).resolve().parents[2] / "src"
FILES = sorted(demo.DATA.glob("*.json"))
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


def test_the_files_have_the_writers_shape():
    assert len(FILES) == 7  # one per writer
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
        themes_of.append({item["theme"] for item in data["exercises"] + data["placement"]})
    assert sum(map(len, themes_of)) == len(set().union(*themes_of)) == 26  # every theme written by one writer


@pytest.mark.parametrize("theme_id", list(INFO))
def test_every_exercise_follows_the_checkers_rules(theme_id):
    level = INFO[theme_id].theme.level
    items = BY_THEME[theme_id]
    for e in items:
        where = e.key
        assert e.interest in INTERESTS and isinstance(e.contrast, bool), where
        assert text_ok(e.sentence, 220) and text_ok(e.full_sentence, 260), where
        right = right_option(where, e.options, (3, 4))
        if e.kind in GAP_KINDS:
            assert one_gap(e.sentence) and e.full_sentence == e.sentence.replace(GAP, right.text), where
            assert all(len(o.text) <= BUTTON for o in e.options), where
        elif GAP in e.sentence:
            assert one_gap(e.sentence) and e.full_sentence == e.sentence.replace(GAP, right.text), where
        if level <= Level.A1:
            assert text_ok(e.translation_ru, 220), where
        else:
            assert e.translation_ru is None, where
        assert e.gloss is None or (text_ok(e.gloss, 80) and " — " in e.gloss), where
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
    assert len(items) == len(EXERCISES) == 26 * PER_THEME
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
        assert [e.key for e in xs] == [f"demo-{theme_id}-{n:02d}" for n in range(1, PER_THEME + 1)]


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


def test_no_english_sentence_or_option_holds_a_long_dash():
    """The founder's eye (2026-12-08): a long dash inside an English sentence looks wrong in a question. Russian text
    keeps its dashes, so a text with Cyrillic letters (a cue, a meaning, a sentence with its translation) is left
    alone."""
    shown = [(e.key, text) for e in EXERCISES for text in (e.sentence, e.full_sentence, *(o.text for o in e.options))]
    shown += [(q.item.id, text) for q in PLACEMENT for text in (q.sentence, *(o.text for o in q.options))]
    english = [(key, text) for key, text in shown if not any("а" <= ch.lower() <= "я" or ch in "ёЁ" for ch in text)]
    assert [(key, text) for key, text in english if "—" in text or "–" in text] == []
