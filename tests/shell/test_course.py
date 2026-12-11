"""The course pack: the whole written map (the fixture's 26 live themes and the 137 new themes of A0 to B1) with its
rule cards and writer's notes, and the rules that make a theme live and give the live map its prerequisites and tags.

Every rule card and every theme's notes pass the store's own checks; each tag has one family and one true owner; the
pack with every theme live builds a valid map. A case where the written content breaks one of these is a finding for
the founder, not content to rewrite here: it is listed below with its reason, and skipped by exactly that list."""

import json
import os
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

import pytest

from coach.content import course
from coach.content.course import (
    LIVE_STOCK,
    TWO_TRUE_OWNERS,
    CourseError,
    course_themes,
    effective_owners,
    live_ids,
    live_themes,
    notes_entries,
    owner_claims,
    true_owners,
)
from coach.content.fixture import fixture_themes
from coach.content.model import FAMILIES as FAMILY_NAMES
from coach.content.model import Content
from coach.content.notes_load import parse_notes_file
from coach.engine.levels import Level
from coach.engine.themes import build_map
from coach.store.content import _card_fault
from coach.store.notes import _check as notes_fault

SRC = Path(__file__).resolve().parents[2] / "src"
PACK = {theme.id: theme for theme in course_themes()}
FIXTURE, FIXTURE_FAMILIES = fixture_themes()
FIXTURE_INFO = {info.theme.id: info for info in FIXTURE}
NEW = [theme_id for theme_id, theme in PACK.items() if theme.card is not None]
ALL = frozenset(PACK)
ONLY_26 = frozenset(FIXTURE_INFO)

# The findings: what the written content breaks, each with its reason. A card or notes the store refuses would be
# listed in CARD_FAULTS or NOTES_FAULTS; none is. The tags whose writers name two true owners are TWO_TRUE_OWNERS of
# coach.content.course, which says who stands in for now. Where the effective-owner rule, with only the 26 live, does
# not give the owner the live notes name, the tag would be in OWNER_STAND_INS; it gives it for every tag.
CARD_FAULTS: dict[str, str] = {}
NOTES_FAULTS: dict[str, str] = {}
OWNER_STAND_INS: dict[str, str] = {}


def content_of(live: frozenset[str]) -> Content:
    """The content the store would hold with these themes live: their map and their infos, no notes."""
    infos, families = live_themes(live)
    return Content(1, 1, build_map([info.theme for info in infos], families), {i.theme.id: i for i in infos})


def test_the_pack_holds_the_26_and_the_137_new_themes_of_a0_to_b1_in_map_order():
    assert len(PACK) == 163 and len(NEW) == 137
    assert set(PACK) - set(NEW) == ONLY_26
    assert {PACK[theme_id].level for theme_id in NEW} == {Level.A0, Level.A1, Level.A2, Level.B1}
    assert list(PACK) == [t.id for t in sorted(PACK.values(), key=lambda t: (t.level, t.order))]
    for theme_id, info in FIXTURE_INFO.items():
        assert PACK[theme_id].level == info.theme.level, theme_id  # a stored theme never changes its level
    for theme in PACK.values():
        assert set(theme.prerequisites) <= set(PACK), theme.id
        assert all(PACK[p].level <= theme.level for p in theme.prerequisites), theme.id


@pytest.mark.parametrize("theme_id", NEW)
def test_every_new_themes_rule_card_passes_the_stores_check(theme_id):
    if theme_id in CARD_FAULTS:
        pytest.skip(CARD_FAULTS[theme_id])
    card = PACK[theme_id].card
    assert card is not None and _card_fault(card.rule_card_ru) == ""
    assert card.title_ru.strip() and card.title_en.strip()


@pytest.mark.parametrize("theme_id", list(PACK))
def test_every_themes_notes_pass_the_stores_check_with_every_theme_live(theme_id):
    if theme_id in NOTES_FAULTS:
        pytest.skip(NOTES_FAULTS[theme_id])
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
    claims = owner_claims()
    two = {tag: owners for tag, owners in claims.items() if len(owners) > 1}
    assert set(two) == set(TWO_TRUE_OWNERS)  # exactly the listed findings
    owners = true_owners()
    for tag, stand_in in TWO_TRUE_OWNERS.items():
        assert stand_in in two[tag] and stand_in in ONLY_26 and owners[tag] == stand_in, tag
    assert set(owners) == set(families) and set(owners.values()) <= set(PACK)
    for tag, owner in owners.items():
        assert tag in PACK[owner].families, (tag, owner)  # a tag's true owner teaches its mistake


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
    infos, families = live_themes(ALL)
    tmap = build_map([info.theme for info in infos], families)
    assert set(tmap.themes) == ALL
    for info in infos:
        assert info.theme.prerequisites == PACK[info.theme.id].prerequisites
    assert {tag: tmap.owner(tag) for tag in tmap.families} == true_owners()


def test_with_only_the_26_live_the_effective_owners_are_those_the_live_notes_name():
    effective = effective_owners(ONLY_26)
    for theme_id in ONLY_26:
        for tag, named in PACK[theme_id].owners.items():
            if tag in OWNER_STAND_INS:
                continue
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
    # b1-relative-clauses needs a1-object-pronouns, which needs a0-pronouns-it, which needs a0-to-be
    assert PACK["b1-relative-clauses"].prerequisites == ("a1-present-simple", "a1-object-pronouns")
    assert themes["b1-relative-clauses"].prerequisites == ("a1-present-simple", "a0-to-be")
    with_pronouns = {info.theme.id: info.theme for info in live_themes(ONLY_26 | {"a1-object-pronouns"})[0]}
    assert with_pronouns["b1-relative-clauses"].prerequisites == ("a1-present-simple", "a1-object-pronouns")
    assert with_pronouns["a1-object-pronouns"].prerequisites == ("a0-to-be",)
    for theme in themes.values():
        assert set(theme.prerequisites) <= ONLY_26


def test_a_new_theme_is_live_from_its_live_stock():
    some = NEW[0]
    assert live_ids({}) == ONLY_26
    assert live_ids({some: LIVE_STOCK - 1, "a0-to-be": 3}) == ONLY_26
    assert live_ids({some: LIVE_STOCK}) == ONLY_26 | {some}
    assert LIVE_STOCK == 24
    with pytest.raises(CourseError, match="zz-unknown"):
        live_ids({"zz-unknown": LIVE_STOCK})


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
    assert (entry["id"], entry["level"], entry["live"]) == ("a1-object-pronouns", "A1", False)
    assert entry["rule_card"]["examples"] and [m["tag"] for m in entry["notes"]["mistakes"]] == [
        "subject-for-object",
        "his-for-him",
        "dative-to",
    ]
    assert entry["notes"]["mistakes"][2]["slot"] == "dative" and entry["notes"]["contrast"]
    live = json.loads(run_course("a0-to-be").stdout)
    assert live["live"] is True and live["rule_card"]["summary"] == FIXTURE_INFO["a0-to-be"].rule_card_ru.summary
    assert live["title_en"] == "To be: am, is and are"  # as the demo shows it
    unknown = run_course("zz-unknown")
    assert unknown.returncode == 1 and "zz-unknown" in unknown.stderr


def test_the_command_lists_every_theme_in_map_order_marked_live_or_not():
    done = run_course("--order")
    assert done.returncode == 0, done.stderr
    lines = done.stdout.splitlines()
    assert [line.split()[0] for line in lines] == list(PACK)
    marks = {line.split()[0]: line.split()[3] for line in lines}
    assert {theme_id for theme_id, mark in marks.items() if mark == "live"} == ONLY_26
    assert lines[0].split()[:4] == ["a0-to-be", "A0", "1", "live"]
    assert lines[1].split()[:4] == ["a0-pronouns-it", "A0", "2", "not-live"]


def test_the_pack_data_is_read_relative_to_the_module():
    assert course.DATA == Path(course.__file__).resolve().with_name("course_data")
    assert sorted(path.name for path in course.DATA.glob("*.json")) == [
        "a0.json",
        "a1.json",
        "a2.json",
        "b1.json",
        "b2_c2.json",
    ]
