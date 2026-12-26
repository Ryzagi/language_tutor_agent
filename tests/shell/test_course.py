"""The course pack: the whole written map (the fixture's 26 live themes and the 180 new themes of A0 to B2) with its
rule cards and writer's notes, and the rules that make a theme live and give the live map its prerequisites and tags.

Every rule card and every theme's notes pass the store's own checks; each tag has one family and one true owner; the
pack with every theme live builds a valid map. A case where the written content broke one of these would be a finding
for the founder, not content to rewrite here; there is none.

A load of the pack, with no new stock or with a first series that makes a theme live, is shown on a database holding
the content the bot has now: the fixture's map with natural titles, the same exercises, and the 26's notes."""

import json
import os
import shutil
import subprocess
import sys
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from coach.content import course, demo
from coach.content.course import (
    CourseError,
    course_themes,
    effective_owners,
    gone_live,
    live_ids,
    live_themes,
    notes_entries,
    owner_claims,
    true_owners,
)
from coach.content.demo import demo_exercises, demo_placement, demo_themes
from coach.content.fixture import fixture_themes
from coach.content.model import FAMILIES as FAMILY_NAMES
from coach.content.model import Content
from coach.content.notes_load import load_notes, pack_notes, parse_notes_file
from coach.engine.adopt import thin
from coach.engine.codec import notebook_from_json, notebook_to_json
from coach.engine.levels import Level
from coach.engine.notebook import Answer, AnswerKind, Notebook, Outcome, TagHit, ThemeState, progress_of
from coach.engine.session import new_notebook, next_request, record_answer
from coach.engine.themes import build_map
from coach.store.content import _card_fault, load_content, replace_content
from coach.store.db import Conn, Pool
from coach.store.learners import learner_tx
from coach.store.notes import _check as notes_fault
from tests.shell import first_stock
from tests.shell.conftest import T0, make_learner

SRC = Path(__file__).resolve().parents[2] / "src"
PACK = {theme.id: theme for theme in course_themes()}
FIXTURE, FIXTURE_FAMILIES = fixture_themes()
FIXTURE_INFO = {info.theme.id: info for info in FIXTURE}
NEW = [theme_id for theme_id, theme in PACK.items() if theme.card is not None]
ALL = frozenset(PACK)
ONLY_26 = frozenset(FIXTURE_INFO)
NEW_THEME = first_stock.THEME  # A1; its prerequisite a0-pronouns-it is not live; it owns dative-to once live
LATER = T0.replace(hour=9)


def content_of(live: frozenset[str]) -> Content:
    """The content the store would hold with these themes live: their map and their infos, no notes."""
    infos, families = live_themes(live)
    return Content(1, 1, build_map([info.theme for info in infos], families), {i.theme.id: i for i in infos})


def reached(theme_id: str, prerequisites: dict[str, tuple[str, ...]]) -> set[str]:
    """Every theme ``theme_id`` reaches through ``prerequisites`` (theme -> its prerequisites), itself left out."""
    found: set[str] = set()
    waiting = list(prerequisites[theme_id])
    while waiting:
        theme = waiting.pop()
        if theme not in found:
            found.add(theme)
            waiting += prerequisites[theme]
    return found


def redundant(prerequisites: dict[str, tuple[str, ...]]) -> dict[str, list[str]]:
    """Each theme's prerequisites that another of its prerequisites reaches, for each theme that has one."""
    found = {}
    for theme_id, own in prerequisites.items():
        extra = [p for p in own if any(p in reached(q, prerequisites) for q in own if q != p)]
        if extra:
            found[theme_id] = extra
    return found


def test_the_pack_holds_the_26_and_the_211_new_themes_of_a0_to_c2_in_map_order():
    assert len(PACK) == 237 and len(NEW) == 211
    assert set(PACK) - set(NEW) == ONLY_26
    assert {PACK[theme_id].level for theme_id in NEW} == {
        Level.A0,
        Level.A1,
        Level.A2,
        Level.B1,
        Level.B2,
        Level.C1,
        Level.C2,
    }
    assert list(PACK) == [t.id for t in sorted(PACK.values(), key=lambda t: (t.level, t.order))]
    for theme_id, info in FIXTURE_INFO.items():
        assert PACK[theme_id].level == info.theme.level, theme_id  # a stored theme never changes its level
    for theme in PACK.values():
        assert set(theme.prerequisites) <= set(PACK), theme.id
        assert all(PACK[p].level <= theme.level for p in theme.prerequisites), theme.id


@pytest.mark.parametrize("theme_id", NEW)
def test_every_new_themes_rule_card_passes_the_stores_check(theme_id):
    card = PACK[theme_id].card
    assert card is not None and _card_fault(card.rule_card_ru) == ""
    assert card.title_ru.strip() and card.title_en.strip()


@pytest.mark.parametrize("theme_id", list(PACK))
def test_every_themes_notes_pass_the_stores_check_with_every_theme_live(theme_id):
    notes_fault(content_of(ALL), theme_id, PACK[theme_id].notes, {})


def test_the_notes_of_the_26_pass_the_stores_check_with_only_the_26_live():
    content = content_of(ONLY_26)
    for theme_id in ONLY_26:
        notes_fault(content, theme_id, PACK[theme_id].notes, {})


def test_a_tag_has_one_family_and_one_true_owner_in_the_whole_pack():
    families: dict[str, set[str]] = defaultdict(set)
    for theme in PACK.values():
        for tag, family in theme.families.items():
            families[tag].add(family)
            assert family in FAMILY_NAMES, (theme.id, tag)
    assert {tag: f for tag, f in families.items() if len(f) > 1} == {}
    assert {tag: owners for tag, owners in owner_claims().items() if len(owners) != 1} == {}
    owners = true_owners()
    assert set(owners) == set(families) and set(owners.values()) <= set(PACK)
    for tag, owner in owners.items():
        assert tag in PACK[owner].families, (tag, owner)  # a tag's true owner teaches its mistake


def test_a_tag_a_live_theme_took_over_is_its_own_for_good():
    """The founder's ruling (2026-12-11): in each case the live theme comes earlier in the map and took the tag over
    on purpose, so it is the tag's one true owner, and the new theme's notes name it as owner."""
    taken = {
        "is-for-are": ("a0-to-be", "a0-this-these"),
        "there-dropped": ("a1-there-is", "a1-there-or-it"),
        "present-helper-past": ("a2-past-questions", "a2-was-or-did"),
        "object-first-active": ("b1-passive", "b1-by-with"),
    }
    order = list(PACK)
    for tag, (live, new) in taken.items():
        assert true_owners()[tag] == live and PACK[new].owners[tag] == live, tag
        assert order.index(live) < order.index(new), tag


def test_a_tags_true_owner_is_its_own_theme_or_a_live_themes_move_later():
    """A live theme's notes name a tag whose true owner is not live yet as owned by a live theme, and say in
    ``owners_later`` which theme owns it once live; that theme's card names the tag as its own."""
    for theme in PACK.values():
        for tag, later in theme.owners_later.items():
            assert theme.card is None and tag in theme.families, (theme.id, tag)
            assert later in NEW and PACK[later].owners[tag] == later, (theme.id, tag)
            assert true_owners()[tag] == later


def test_every_fixture_tag_is_its_fixture_themes_own_with_the_fixtures_family():
    owners = true_owners()
    for info in FIXTURE:
        for tag in info.theme.tags:
            assert owners[tag] == info.theme.id and PACK[info.theme.id].families.get(tag) in (
                None,
                FIXTURE_FAMILIES[tag],
            ), tag
    named = {tag: family for theme in PACK.values() for tag, family in theme.families.items()}
    assert all(named[tag] == family for tag, family in FIXTURE_FAMILIES.items())


def test_with_every_theme_live_the_pack_builds_a_valid_map_with_its_own_prerequisites():
    """Its own, but those another of the same theme's already reaches."""
    infos, families = live_themes(ALL)
    tmap = build_map([info.theme for info in infos], families)
    assert set(tmap.themes) == ALL
    own = {theme_id: theme.prerequisites for theme_id, theme in PACK.items()}
    extra = redundant(own)
    for info in infos:
        theme_id = info.theme.id
        assert info.theme.prerequisites == tuple(p for p in own[theme_id] if p not in extra.get(theme_id, []))
    assert {tag: tmap.owner(tag) for tag in tmap.families} == true_owners()


def test_with_only_the_26_live_the_effective_owners_are_those_the_live_notes_name():
    effective = effective_owners(ONLY_26)
    for theme_id in ONLY_26:
        for tag, named in PACK[theme_id].owners.items():
            assert effective[tag] == named, (theme_id, tag)


def test_with_only_the_26_live_a_theme_holds_its_fixture_tags_and_those_it_effectively_owns():
    infos, families = live_themes(ONLY_26)
    effective = effective_owners(ONLY_26)
    assert [info.theme.id for info in infos] == [t for t in PACK if t in ONLY_26]
    for info in infos:
        fixture = FIXTURE_INFO[info.theme.id]
        owned = {tag for tag, owner in effective.items() if owner == info.theme.id}
        assert info.theme.tags == tuple(sorted(set(fixture.theme.tags) | owned))
        assert (info.title_ru, info.title_en, info.rule_card_ru) == (
            fixture.title_ru,
            fixture.title_en,
            fixture.rule_card_ru,
        )
        assert (info.theme.level, info.theme.risk, info.theme.order) == (
            fixture.theme.level,
            fixture.theme.risk,
            PACK[info.theme.id].order,
        )
    assert set(families) == {tag for info in infos for tag in info.theme.tags} == set(effective)
    assert {tag: families[tag] for tag in FIXTURE_FAMILIES} == FIXTURE_FAMILIES


def test_a_prerequisite_that_is_not_live_is_replaced_by_its_live_prerequisites_transitively():
    themes = {info.theme.id: info.theme for info in live_themes(ONLY_26)[0]}
    # b1-relative-clauses needs a1-object-pronouns, which needs a0-pronouns-it, which needs a0-to-be; and
    # a1-present-simple needs a0-to-be already
    assert PACK["b1-relative-clauses"].prerequisites == ("a1-present-simple", "a1-object-pronouns")
    assert themes["b1-relative-clauses"].prerequisites == ("a1-present-simple",)
    with_pronouns = {info.theme.id: info.theme for info in live_themes(ONLY_26 | {"a1-object-pronouns"})[0]}
    assert with_pronouns["b1-relative-clauses"].prerequisites == ("a1-present-simple", "a1-object-pronouns")
    assert with_pronouns["a1-object-pronouns"].prerequisites == ("a0-to-be",)
    for theme in themes.values():
        assert set(theme.prerequisites) <= ONLY_26


# The 26's prerequisites with only the 26 live: closed over the themes that are not live, none reached by another.
PREREQUISITES_OF_THE_26 = {
    "a0-to-be": (),
    "a0-a-an": (),
    "a0-plural-s": (),
    "a1-present-simple": ("a0-to-be",),
    "a1-do-questions": ("a1-present-simple",),
    "a1-the": ("a0-a-an",),
    "a1-there-is": ("a0-to-be", "a0-plural-s"),
    "a2-past-simple": ("a1-present-simple",),
    "a2-time-prepositions": ("a0-to-be",),
    "a2-past-questions": ("a2-past-simple", "a1-do-questions"),
    "a2-comparatives": (),
    "b1-present-perfect": ("a2-past-simple",),
    "b1-perfect-or-past": ("b1-present-perfect", "a2-time-prepositions"),
    "b1-used-to": ("a2-past-questions",),
    "b1-first-conditional": ("a1-present-simple",),
    "b1-passive": ("b1-present-perfect",),
    "b1-verb-patterns": ("a1-present-simple",),
    "b1-relative-clauses": ("a1-present-simple",),
    "b2-reported-speech": ("b1-perfect-or-past",),
    "b2-third-conditional": ("b1-first-conditional", "b1-present-perfect"),
    "b2-wish": ("b1-first-conditional", "a2-past-simple"),
    "b2-general-articles": ("a1-the", "a0-plural-s"),
    "c1-inversion": ("b1-present-perfect", "a2-past-questions"),
    "c1-mixed-conditionals": ("b2-third-conditional",),
    "c1-cleft": ("b1-relative-clauses",),
    "c2-subjunctive": ("b1-verb-patterns",),
}


def test_with_only_the_26_live_no_prerequisite_of_a_theme_is_reached_by_another_of_its_own():
    """A stuck learner gets an urgent check on each prerequisite of his theme, so none is one another already
    implies (b2-reported-speech had four, a0-to-be among them)."""
    prerequisites = {info.theme.id: info.theme.prerequisites for info in live_themes(ONLY_26)[0]}
    assert redundant(prerequisites) == {}
    assert prerequisites == PREREQUISITES_OF_THE_26


def test_with_only_the_26_live_each_levels_first_theme_is_the_one_a_new_learner_starts_with():
    """The map order of the course: a new A1 learner starts with a1-present-simple, as before it (the founder moved
    a1-the after the present simple's block, 2026-12-11)."""
    tmap = content_of(ONLY_26).tmap
    first = {level.label: tmap.at(level)[0].id for level in Level}
    assert first == {
        "A0": "a0-to-be",
        "A1": "a1-present-simple",
        "A2": "a2-past-simple",
        "B1": "b1-present-perfect",
        "B2": "b2-reported-speech",
        "C1": "c1-inversion",
        "C2": "c2-subjunctive",
    }
    assert {level.label: new_notebook(level, tmap).first_theme for level in Level} == first


def test_the_live_themes_are_the_26_and_the_new_themes_the_pack_lists_as_gone_live(tmp_path, monkeypatch):
    assert live_ids() == ONLY_26 | set(gone_live())
    listed = tmp_path / "live.json"
    monkeypatch.setattr(course, "LIVE_FILE", listed)
    listed.write_text(json.dumps({"live": [NEW_THEME]}), encoding="utf-8")
    assert gone_live() == (NEW_THEME,) and live_ids() == ONLY_26 | {NEW_THEME}
    for wrong in (["zz-unknown"], ["a0-to-be"], [NEW_THEME, NEW_THEME]):
        listed.write_text(json.dumps({"live": wrong}), encoding="utf-8")
        with pytest.raises(CourseError, match=wrong[0]):
            live_ids()


def test_the_live_set_must_hold_the_26_and_only_pack_themes():
    with pytest.raises(CourseError):
        live_themes(ONLY_26 - {"a0-to-be"})
    with pytest.raises(CourseError):
        live_themes(ONLY_26 | {"zz-unknown"})


def test_when_a_tags_true_owner_goes_live_the_tag_moves_to_it():
    before = effective_owners(ONLY_26)
    after = effective_owners(ONLY_26 | {"a1-object-pronouns"})
    assert before["dative-to"] == "b2-reported-speech" and after["dative-to"] == "a1-object-pronouns"
    assert {tag for tag in after if after[tag] != before.get(tag)} == {
        "dative-to",
        "subject-for-object",
        "his-for-him",
    }
    infos = {info.theme.id: info.theme for info in live_themes(ONLY_26 | {"a1-object-pronouns"})[0]}
    assert infos["a1-object-pronouns"].tags == ("dative-to", "his-for-him", "subject-for-object")
    assert "dative-to" not in infos["b2-reported-speech"].tags


def test_the_notes_entries_of_the_live_themes_read_as_a_notes_file_with_their_effective_owners():
    live = ONLY_26 | {"a1-object-pronouns"}
    content = content_of(live)
    entries = parse_notes_file(notes_entries(live), content)
    assert [e.theme_id for e in entries] == [t for t in PACK if t in live]
    for entry in entries:
        assert entry.notes == PACK[entry.theme_id].notes and dict(entry.new_tags) == {}
    effective = effective_owners(live)
    for data in notes_entries(live):
        for mistake in data["notes"]["mistakes"]:
            assert mistake["owner"] == effective[mistake["tag"]]


def run_course(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "coach.content.course", *args],
        env={"PATH": os.environ["PATH"], "PYTHONPATH": str(SRC)},
        capture_output=True,
        text=True,
        check=False,
    )


def test_the_command_prints_a_themes_entry_for_the_writers():
    done = run_course("a1-object-pronouns")
    assert done.returncode == 0, done.stderr
    entry = json.loads(done.stdout)
    assert (entry["id"], entry["level"], entry["live"]) == ("a1-object-pronouns", "A1", True)  # live since stock5
    assert entry["rule_card"]["examples"] and [m["tag"] for m in entry["notes"]["mistakes"]] == [
        "subject-for-object",
        "his-for-him",
        "dative-to",
    ]
    assert entry["notes"]["mistakes"][0].get("slot", "main") == "main" and entry["notes"]["contrast"]
    assert all(isinstance(line, str) for line in entry["cautions"])  # for the writers of exercises only
    live = json.loads(run_course("a0-to-be").stdout)
    assert live["live"] is True and live["rule_card"]["summary"] == FIXTURE_INFO["a0-to-be"].rule_card_ru.summary
    assert live["title_en"] == "To be: am, is and are"  # as the demo shows it
    unknown = run_course("zz-unknown")
    assert unknown.returncode == 1 and "zz-unknown" in unknown.stderr


def test_the_command_prints_the_cautions_for_the_writers_and_nothing_else_reads_them():
    """``cautions``, an optional key of a theme's pack data, is for the writers of its exercises: the command prints
    it, and it is neither in the theme's notes nor in what ``notes_load --pack`` stores."""
    cautioned = [theme_id for theme_id in PACK if course._entry(theme_id).get("cautions")]
    assert cautioned, "the pack holds no caution to show"
    for theme_id in cautioned:
        shown = json.loads(run_course(theme_id).stdout)["cautions"]
        assert shown == course._entry(theme_id)["cautions"] and all(isinstance(c, str) and c for c in shown)
    entries = notes_entries(ALL)
    assert not [e for e in entries if "cautions" in e or "cautions" in e["notes"]]


def test_the_command_lists_every_theme_in_map_order_marked_live_or_not():
    done = run_course("--order")
    assert done.returncode == 0, done.stderr
    lines = done.stdout.splitlines()
    assert [line.split()[0] for line in lines] == list(PACK)
    marks = {line.split()[0]: line.split()[3] for line in lines}
    assert {theme_id for theme_id, mark in marks.items() if mark == "live"} == live_ids()
    assert lines[0].split()[:4] == ["a0-to-be", "A0", "1", "live"]
    assert lines[1].split()[:4] == ["a0-pronouns-it", "A0", "2", "live"]  # gone live with its first stock
    assert lines[154].split()[:4] == ["b1-negative-prefixes", "B1", "155", "live"]  # the last new theme of B1
    assert lines[201].split()[:4] == ["b2-adjective-suffixes", "B2", "202", "live"]  # the last new theme of B2
    assert lines[203].split()[:4] == ["c1-only-inversion", "C1", "204", "live"]  # the first new theme of C1
    assert lines[224].split()[:4] == ["c1-prepositional-phrases", "C1", "225", "live"]  # the last new theme of C1
    assert lines[226].split()[:4] == ["c2-were-to", "C2", "227", "live"]  # the first new theme of C2
    assert lines[234].split()[:4] == ["c2-articles-proper-names", "C2", "235", "live"]  # the last new theme of C2
    assert lines[236].split()[:4] == ["c2-nouns-in-s", "C2", "237", "live"]  # the last theme of the map
    assert set(marks.values()) == {"live"}  # every theme of the pack has its stock


def test_the_pack_data_is_read_relative_to_the_module():
    assert course.DATA == Path(course.__file__).resolve().with_name("course_data")
    assert course.LIVE_FILE == course.DATA / "live.json"
    assert sorted(path.name for path in course.DATA.glob("*.json")) == [
        "a0.json",
        "a1.json",
        "a2.json",
        "b1.json",
        "b2_c2.json",
        "live.json",
    ]


@pytest.fixture
def data_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """``demo.DATA`` moved to a copy of the pack's files that hold exercises of the 26 only, and the course's list of
    new themes gone live to an empty one in the same folder: the demo pack with no new stock, as the bot had it before
    the course, to which a test may add a stock file. The wider files came long after it and use mistakes the fixture
    does not know, so they are left out whatever themes they hold."""
    folder = tmp_path / "demo_data"
    folder.mkdir()
    for path in demo.DATA.glob("*.json"):
        if path.name.startswith("wider"):
            continue
        if all(item["theme"] in ONLY_26 for item in json.loads(path.read_text(encoding="utf-8"))["exercises"]):
            shutil.copy(path, folder / path.name)
    monkeypatch.setattr(demo, "DATA", folder)
    listed = tmp_path / "live.json"
    listed.write_text(json.dumps({"live": []}), encoding="utf-8")
    monkeypatch.setattr(course, "LIVE_FILE", listed)
    yield folder


def add_first_series(folder: Path) -> None:
    """A first stock series of NEW_THEME, its 24 exercises, as a stock file of the pack, and the theme on the list of
    new themes gone live, as the series' merge puts it."""
    data = {"exercises": first_stock.first_series(), "placement": []}
    (folder / first_stock.SERIES_FILE).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    listed = json.loads(course.LIVE_FILE.read_text(encoding="utf-8"))
    course.LIVE_FILE.write_text(json.dumps({"live": [*listed["live"], NEW_THEME]}), encoding="utf-8")


async def load_present(conn: Conn, *, with_notes: bool) -> Content:
    """The content the bot holds now: the fixture's map with natural titles, the demo files' exercises and placement
    questions, and, ``with_notes``, the 26's notes as ``notes_load --file live-notes.json`` stores them (the pack's
    notes of the 26 are that file's, and their owners its owners)."""
    themes = [
        replace(info, title_ru=info.title_ru.replace(" & ", " и "), title_en=info.title_en.replace(" & ", " and "))
        for info in FIXTURE
    ]
    await replace_content(conn, themes, FIXTURE_FAMILIES, demo_exercises(themes), demo_placement(themes), T0)
    if with_notes:
        await load_notes(conn, parse_notes_file(notes_entries(ONLY_26), await load_content(conn)), T0, dry_run=False)
    return await load_content(conn)


async def load_pack(conn: Conn) -> tuple[Content, list[str]]:
    """The demo pack loaded as ``python -m coach.content.load --demo`` loads it, then its notes as
    ``python -m coach.content.notes_load --pack`` stores them; the content as stored, and the notes' lines."""
    themes, families = demo_themes()
    await replace_content(conn, themes, families, demo_exercises(themes), demo_placement(themes), LATER)
    lines = await load_notes(conn, parse_notes_file(pack_notes(), await load_content(conn)), LATER, dry_run=False)
    return await load_content(conn), lines


LEVELS = (Level.A0, Level.A1, Level.A2, Level.B1, Level.B2)


async def make_learners(pool: Pool, content: Content) -> dict[int, Level]:
    """A learner at each of LEVELS (Telegram ids from 1001), each with one wrong answer on his first theme."""
    made = {}
    for n, level in enumerate(LEVELS, start=1001):
        nb = new_notebook(level, content.tmap)
        nb, request = next_request(nb, content.tmap)
        assert request is not None
        tag = content.tmap.get(request.theme_id).tags[0]
        answer = Answer(request.theme_id, AnswerKind.MAIN, Outcome.WRONG, chosen_tag=tag, exercise_kind="fill_gap")
        nb, _ = record_answer(nb, content.tmap, replace(answer, serial=request.serial))
        await make_learner(pool, content, tg_user_id=n, nb=nb)
        made[n] = level
    return made


async def rows(pool: Pool, query: str) -> list[dict[str, Any]]:
    async with pool.connection() as conn:
        return await (await conn.execute(query)).fetchall()


async def stored(pool: Pool) -> dict[str, Any]:
    """What a load may change, but the content version: the themes, tags, exercises, placement, snapshots, notebooks
    and the map version."""
    return {
        "themes": await rows(pool, "select * from coach.theme order by id"),
        "tags": await rows(pool, "select tag, family, theme_id, origin from coach.tag order by tag"),
        "exercises": await rows(
            pool, "select key, status, theme_id, tags, families, body from coach.exercise order by key"
        ),
        "placement": await rows(pool, "select * from coach.placement_item order by id"),
        "snapshots": await rows(pool, "select map_version, themes, families from coach.map_snapshot order by 1"),
        "notebooks": await rows(pool, "select learner_id, body, map_version from coach.notebook order by 1"),
        "map_version": (await rows(pool, "select map_version from coach.content_meta"))[0]["map_version"],
    }


async def open_each(pool: Pool, contents: Any, learners: dict[int, Level]) -> dict[Level, Notebook]:
    """Each learner's notebook as his next transaction holds it, the map adopted."""
    held = {}
    for tg_user_id, level in learners.items():
        async with learner_tx(pool, contents, tg_user_id, LATER) as tx:
            assert tx is not None and tx.nb is not None
            held[level] = tx.nb
    return held


@pytest.mark.parametrize("with_notes", [True, False], ids=["the-26s-notes-loaded", "no-notes-loaded"])
async def test_with_no_new_stock_a_load_changes_the_26s_order_and_prerequisites_and_no_notebook(
    pool, contents, data_folder, with_notes
):
    """With no new stock the pack is the 26, with the same exercises under the same keys. Its load raises the map
    version, as the 26 take the course's order and prerequisites (and, if the notes were never loaded, the notes'
    tags); every learner's notebook adopts the new map as it is."""
    themes, _families = demo_themes()
    assert [info.theme.id for info in themes] == [theme_id for theme_id in PACK if theme_id in ONLY_26]
    course_map = {info.theme.id: info.theme for info in live_themes(ONLY_26)[0]}
    async with pool.connection() as conn:
        present = await load_present(conn, with_notes=with_notes)
    learners = await make_learners(pool, present)
    before = await stored(pool)
    async with pool.connection() as conn:
        loaded, lines = await load_pack(conn)
    after = await stored(pool)
    assert lines == [f"{t}: {'unchanged' if with_notes else 'stored'}" for t in PACK if t in ONLY_26]
    assert after["exercises"] == before["exercises"] and after["placement"] == before["placement"]
    assert after["notebooks"] == before["notebooks"]  # untouched until each learner's next transaction
    assert loaded.map_version == present.map_version + 1
    for theme_id in ONLY_26:
        old, new = present.tmap.get(theme_id), loaded.tmap.get(theme_id)
        assert (new.level, new.risk) == (old.level, old.risk)
        assert (new.order, new.prerequisites) == (course_map[theme_id].order, course_map[theme_id].prerequisites)
        assert set(old.tags) <= set(new.tags) and (new.tags == old.tags or not with_notes)
    assert (dict(loaded.tmap.families) == dict(present.tmap.families)) is with_notes
    held = await open_each(pool, contents, learners)
    adopted = await stored(pool)
    assert [row["body"] for row in adopted["notebooks"]] == [
        notebook_to_json(thin(notebook_from_json(row["body"]), loaded.tmap)) for row in before["notebooks"]
    ]
    assert {row["map_version"] for row in adopted["notebooks"]} == {loaded.map_version}
    assert sorted(notebook_from_json(row["body"]).level for row in adopted["notebooks"]) == sorted(held)


async def test_a_first_series_makes_its_theme_live_for_learners_below_at_and_above_its_level(
    pool, contents, data_folder
):
    async with pool.connection() as conn:
        present = await load_present(conn, with_notes=True)
    learners = await make_learners(pool, present)
    add_first_series(data_folder)
    themes, _families = demo_themes()
    info = {i.theme.id: i for i in themes}
    assert set(info) == ONLY_26 | {NEW_THEME}
    new, card = info[NEW_THEME], PACK[NEW_THEME].card
    assert card is not None
    assert (new.title_ru, new.title_en, new.rule_card_ru, new.theme.risk) == (
        card.title_ru,
        card.title_en,
        card.rule_card_ru,
        card.risk,
    )
    assert (new.theme.level, new.theme.order) == (Level.A1, PACK[NEW_THEME].order)
    assert PACK[NEW_THEME].prerequisites == ("a0-pronouns-it",)  # not live: its own prerequisite stands in
    assert new.theme.prerequisites == ("a0-to-be",)
    assert info["b1-relative-clauses"].theme.prerequisites == ("a1-present-simple", NEW_THEME)
    assert new.theme.tags == ("dative-to", "his-for-him", "subject-for-object")
    assert "dative-to" not in info["b2-reported-speech"].theme.tags
    exercises = demo_exercises(themes)
    assert [e.key for e in exercises if e.theme_id == NEW_THEME] == [f"demo-{NEW_THEME}-{n:02d}" for n in range(1, 25)]
    assert not [q for q in demo_placement(themes) if q.item.theme_id == NEW_THEME]  # never placed
    async with pool.connection() as conn:
        loaded, lines = await load_pack(conn)
    assert loaded.map_version == present.map_version + 1 and loaded.tmap.owner("dative-to") == NEW_THEME
    assert loaded.themes[NEW_THEME].notes == PACK[NEW_THEME].notes and loaded.themes[NEW_THEME].doubts == ()
    assert lines == [f"{t}: {'stored' if t == NEW_THEME else 'unchanged'}" for t in PACK if t in info]
    held = await open_each(pool, contents, learners)
    assert {level: progress_of(nb, NEW_THEME).state for level, nb in held.items()} == {
        Level.A0: ThemeState.IN_PLAN,
        Level.A1: ThemeState.IN_PLAN,
        Level.A2: ThemeState.ASSUMED_KNOWN,
        Level.B1: ThemeState.ASSUMED_KNOWN,
        Level.B2: ThemeState.ASSUMED_KNOWN,
    }
    before = await stored(pool)
    async with pool.connection() as conn:
        again, lines = await load_pack(conn)
    assert await stored(pool) == before and again.map_version == loaded.map_version  # the same pack changes nothing
    assert lines == [f"{t}: unchanged" for t in PACK if t in info]


async def test_a_tag_moves_to_its_true_owner_and_a_learner_holding_hits_on_it_goes_on(pool, contents, data_folder):
    async with pool.connection() as conn:
        present = await load_present(conn, with_notes=True)
    assert present.tmap.owner("dative-to") == "b2-reported-speech"
    family = present.tmap.family("dative-to")
    assert family is not None
    nb = new_notebook(Level.B2, present.tmap)
    hits = (TagHit("dative-to", family, "b2-reported-speech", "b2-reported-speech", nb.day),) * 2
    await make_learner(pool, present, tg_user_id=2001, nb=replace(nb, tag_hits=hits))
    add_first_series(data_folder)
    async with pool.connection() as conn:
        loaded, _lines = await load_pack(conn)
    async with learner_tx(pool, contents, 2001, LATER) as tx:
        assert tx is not None and tx.nb is not None and tx.nb.tag_hits == hits
        nb, request = next_request(tx.nb, tx.content.tmap)
        assert request is not None
        answer = Answer(
            request.theme_id, AnswerKind.MAIN, Outcome.WRONG, chosen_tag="dative-to", exercise_kind="fill_gap"
        )
        nb, _ = record_answer(nb, tx.content.tmap, replace(answer, serial=request.serial))
        tx.nb = nb
    assert nb.tag_hits == (*hits, TagHit("dative-to", family, NEW_THEME, request.theme_id, nb.day))
    async with learner_tx(pool, contents, 2001, LATER) as tx:
        assert tx is not None and tx.nb == nb and tx.content.map_version == loaded.map_version
