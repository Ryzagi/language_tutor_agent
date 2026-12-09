"""The demo pack: realistic exercises for a try-out in Telegram, written by seven writers as JSON files, and the first
exercises for Marvel Rivals and for chatting, two starter files written to the AI writer's rules. Every rule the
writers' checker enforced is checked here, on the files and on the content built from them, so these tests now guard
the data; the starter files keep the rules of their own set as well. The pack keeps the fixture's map, loads after it,
serves every theme and renders as HTML Telegram accepts."""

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
STARTER_INTERESTS = ("chatting", "marvel_rivals")  # the interests the writers left out, in the order of their files
STARTER_FILES = [demo.DATA / f"starter_{interest}.json" for interest in STARTER_INTERESTS]
WRITER_FILES = [path for path in FILES if path not in STARTER_FILES]  # one per writer, named by the levels it holds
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
WRITTEN = {theme_id: xs[:PER_THEME] for theme_id, xs in BY_THEME.items()}  # the writers' files sort first
STARTERS = {theme_id: xs[PER_THEME:] for theme_id, xs in BY_THEME.items()}
# The themes whose writers' tags cannot give each wrong option of a starter exercise a tag of its own, and the tags of
# easier themes their starter exercises borrow for it, each a real mistake in its sentence: a2-comparatives and
# a2-time-prepositions have one tag for two wrong options, b1-verb-patterns, b1-relative-clauses,
# c1-mixed-conditionals and c1-cleft two for three; c1-inversion has three, but did-past belongs to the inversion
# after a negative word and would-in-if to the inverted condition, which never meet in one sentence.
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


def test_the_files_have_the_writers_shape():
    assert len(WRITER_FILES) == 7  # one per writer
    assert FILES == WRITER_FILES + STARTER_FILES  # the starter files sort last, so the writers' keep their keys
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
        if level <= Level.A1:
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


def test_the_writers_exercises_keep_the_keys_they_had_before_the_starter_files():
    """Numbered alone, as the pack was before the starter files, the writers' 520 exercises get the keys they have in
    the whole pack: a changed key would make a load treat a stored exercise as a new one."""
    counts: Counter[str] = Counter()
    alone = []
    for path in WRITER_FILES:
        for item in json.loads(path.read_text(encoding="utf-8"))["exercises"]:
            counts[item["theme"]] += 1
            alone.append((f"demo-{item['theme']}-{counts[item['theme']]:02d}", item["theme"], item["sentence"]))
    assert len(alone) == 26 * PER_THEME == 520
    assert [(e.key, e.theme_id, e.sentence) for xs in WRITTEN.values() for e in xs] == sorted(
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
    per_theme = PER_THEME + STARTERS_PER_INTEREST * len(STARTER_INTERESTS)
    assert len(items) == len(EXERCISES) == 26 * per_theme == 624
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
        assert [e.key for e in xs] == [f"demo-{theme_id}-{n:02d}" for n in range(1, per_theme + 1)]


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
