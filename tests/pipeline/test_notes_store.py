"""A theme's writer notes and the audit's doubts about them: stored with the theme, read back with the content, and
refused when the map cannot hold them."""

from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import timedelta
from typing import Any

import pytest

from coach.content.fixture import fixture_exercises, fixture_placement, fixture_themes
from coach.content.model import FAMILIES, MAIN_SLOT, Content, Contrast, Doubt, ThemeInfo, WriterNotes
from coach.store import notes as notes_store
from coach.store.content import load_content, replace_content
from coach.store.db import Conn
from coach.store.notes import (
    MAX_TAG_CHARS,
    MISTAKES,
    SLOT_FEWEST,
    NotesError,
    audit_pending,
    set_doubts,
    set_notes,
    store_settled,
    usable_tags,
)
from tests.pipeline.samples import notes_for
from tests.shell.conftest import FIXTURE_PER_THEME, T0, make_learner

THEME = "b1-present-perfect"  # B1; owns the tag "ps-for-pp" (family "tense")
HIGHER_TAG = "would-in-if"  # owned by b2-third-conditional
LAST_THEME = "c2-subjunctive"  # the last theme of the map, and no theme's prerequisite
NEW_TAG = "pp-since-for"
LONG_TAG = "pp-" + "x" * (MAX_TAG_CHARS - 2)  # one character too many
UID = 1001
CARD_DOUBT = Doubt("card", "rule card: trap", "The trap is not among the mistakes.")

Case = tuple[str, WriterNotes, Mapping[str, str]]  # the theme, its notes, the new tags


def with_tags(notes: WriterNotes, *tags: str) -> WriterNotes:
    """The notes with one more mistake for each of ``tags``."""
    return replace(notes, mistakes=(*notes.mistakes, *(replace(notes.mistakes[0], tag=tag) for tag in tags)))


def adding(content: Content, tag: str, family: str | None = None) -> Case:
    """The theme's notes with one more mistake on ``tag``, which is given as a new tag of ``family`` unless it is None."""
    return THEME, with_tags(notes_for(content, THEME), tag), {} if family is None else {tag: family}


def counting(content: Content, count: int) -> Case:
    """The theme's notes with ``count`` mistakes, on different usable tags."""
    notes = notes_for(content, THEME)
    tags = list(usable_tags(content, THEME))[:count]
    assert len(tags) == count
    return THEME, replace(notes, mistakes=tuple(replace(notes.mistakes[0], tag=tag) for tag in tags)), {}


def slotted(content: Content, *slots: str) -> Case:
    """The theme's notes with one mistake in each of ``slots``, in turn, on different usable tags."""
    _theme_id, notes, new_tags = counting(content, len(slots))
    mistakes = tuple(replace(mistake, slot=slot) for mistake, slot in zip(notes.mistakes, slots, strict=True))
    return THEME, replace(notes, mistakes=mistakes, contrast=()), new_tags


def contrasting(content: Content, *tags: str) -> Case:
    """The theme's notes with a contrast entry tied to each of ``tags``."""
    entries = tuple(Contrast(f"form {n}", tag) for n, tag in enumerate(tags, 1))
    return THEME, replace(notes_for(content, THEME), contrast=entries), {}


def unused_tag(content: Content) -> str:
    """A tag the theme may use that none of its sample notes' mistakes carries."""
    carried = {mistake.tag for mistake in notes_for(content, THEME).mistakes}
    return next(tag for tag in usable_tags(content, THEME) if tag not in carried)


REFUSED: dict[str, tuple[str, Callable[[Content], Case]]] = {  # what the error says, and the case
    "unknown-tag": ("'pp-nowhere', which is not a tag of the map", lambda c: adding(c, "pp-nowhere")),
    "tag-of-a-higher-theme": ("owned by 'b2-third-conditional'", lambda c: adding(c, HIGHER_TAG)),
    "new-tag-unknown-family": ("family 'no-such-family'", lambda c: adding(c, NEW_TAG, "no-such-family")),
    "new-tag-already-in-the-map": ("already a tag of the map", lambda c: adding(c, HIGHER_TAG, "tense")),
    "new-tag-badly-named": ("joined by hyphens", lambda c: adding(c, "PP_since", "tense")),
    "new-tag-too-long": (f"at most {MAX_TAG_CHARS} characters", lambda c: adding(c, LONG_TAG, "tense")),
    "new-tag-unused": ("no mistake names it", lambda c: (THEME, notes_for(c, THEME), {NEW_TAG: "tense"})),
    "too-few-mistakes": (f"hold {MISTAKES[0] - 1} mistakes", lambda c: counting(c, MISTAKES[0] - 1)),
    "nine-mistakes": ("hold 9 mistakes", lambda c: counting(c, MISTAKES[1] + 1)),
    "same-tag-twice": ("'ps-for-pp' twice", lambda c: adding(c, "ps-for-pp")),
    "every-slot-one-mistake": (
        f"no slot of the notes of theme {THEME!r} holds {SLOT_FEWEST}",
        lambda c: slotted(c, "question", "answer", "at-time"),
    ),
    "slot-badly-named": ("the slot 'Main Slot'", lambda c: slotted(c, "Main Slot", "Main Slot")),
    "slot-too-long": (
        f"at most {MAX_TAG_CHARS} characters",
        lambda c: slotted(c, "s" * (MAX_TAG_CHARS + 1), "s" * (MAX_TAG_CHARS + 1)),
    ),
    "contrast-tag-not-a-mistake": ("which none of its mistakes carries", lambda c: contrasting(c, unused_tag(c))),
    "two-contrasts-one-tag": (
        "two contrast entries to the tag 'ps-for-pp'",
        lambda c: contrasting(c, "ps-for-pp", "ps-for-pp"),
    ),
    "empty-contrast-form": (
        "a contrast entry with an empty form",
        lambda c: (THEME, replace(notes_for(c, THEME), contrast=(Contrast("  ", "ps-for-pp"),)), {}),
    ),
    "retired-theme": ("not a live theme", lambda c: (LAST_THEME, notes_for(c, LAST_THEME), {})),
    "no-such-theme": ("not a live theme", lambda c: ("zz-no-such-theme", notes_for(c, THEME), {})),
}


Fixture = tuple[list[ThemeInfo], dict[str, str]]  # the fixture's themes and families, perhaps changed


def fixture_without(theme_id: str) -> Fixture:
    themes, families = fixture_themes()
    return [info for info in themes if info.theme.id != theme_id], families


def fixture_naming(tag: str, owner: str, family: str) -> Fixture:
    """The fixture with one more tag, of ``family``, owned by theme ``owner``."""
    themes, families = fixture_themes()
    grown = [
        replace(info, theme=replace(info.theme, tags=(*info.theme.tags, tag))) if info.theme.id == owner else info
        for info in themes
    ]
    return grown, {**families, tag: family}


async def fixture_load(conn: Conn, fixture: Fixture | None = None) -> Content:
    """Load the fixture content again, or the changed fixture given."""
    themes, families = fixture_themes() if fixture is None else fixture
    exercises = fixture_exercises(themes, per_theme=FIXTURE_PER_THEME)
    return await replace_content(conn, themes, families, exercises, fixture_placement(themes), T0)


async def one(conn: Conn, query: str, *args: Any) -> Any:
    row = await (await conn.execute(query, args or None)).fetchone()
    return next(iter(row.values()))


def test_a_theme_may_use_its_own_tags_and_those_of_its_level_or_lower(content):
    level = content.tmap.get(THEME).level
    usable = usable_tags(content, THEME)
    easier = [theme for theme in content.tmap.themes.values() if theme.level <= level]
    assert usable == {tag: content.tmap.families[tag] for theme in easier for tag in theme.tags}
    assert "ps-for-pp" in usable and HIGHER_TAG not in usable


async def test_notes_are_stored_and_read_back_with_the_content(pool, content):
    theme_id = THEME
    notes = notes_for(content, theme_id)
    async with pool.connection() as conn:
        stored = await set_notes(conn, theme_id, notes, {}, T0)
        again = await load_content(conn)
        notes_at = await one(conn, "select notes_at from coach.theme where id = %s", theme_id)
    assert stored.themes[theme_id].notes == notes == again.themes[theme_id].notes
    assert all(info.notes is None for tid, info in again.themes.items() if tid != theme_id)
    assert again.map_version == content.map_version  # no new tag, no new map
    assert again.version == content.version
    assert notes_at == T0


async def test_notes_of_the_fewest_mistakes_are_stored(pool, content):
    assert MISTAKES == (2, 8)
    _theme_id, counted, _new_tags = counting(content, MISTAKES[0])
    notes = replace(counted, contrast=())  # the sample's contrast entry is on a tag these two mistakes do not carry
    async with pool.connection() as conn:
        stored = await set_notes(conn, THEME, notes, {}, T0)
    assert stored.themes[THEME].notes == notes and len(notes.mistakes) == 2


async def test_slots_are_stored_and_read_back(pool, content):
    _theme_id, notes, _new_tags = slotted(content, "question", "question", "answer", "answer", "at-time")
    async with pool.connection() as conn:
        stored = await set_notes(conn, THEME, notes, {}, T0)
        again = await load_content(conn)
        kept = await one(conn, "select notes -> 'mistakes' -> 4 ->> 'slot' from coach.theme where id = %s", THEME)
    assert stored.themes[THEME].notes == notes == again.themes[THEME].notes
    assert [m.slot for m in again.themes[THEME].notes.mistakes] == [
        "question",
        "question",
        "answer",
        "answer",
        "at-time",
    ]
    assert kept == "at-time"


async def test_notes_stored_before_slots_read_as_the_main_slot(pool, content):
    notes = notes_for(content, THEME)
    async with pool.connection() as conn:
        await set_notes(conn, THEME, notes, {}, T0)
        await conn.execute(  # as notes stored before a mistake had a slot: no "slot" key, or a null one
            "update coach.theme set notes = jsonb_set(notes, '{mistakes}', (select jsonb_agg(case when n = 1"
            " then m || '{\"slot\": null}' else m - 'slot' end order by n)"
            " from jsonb_array_elements(notes -> 'mistakes') with ordinality as e(m, n))) where id = %s",
            (THEME,),
        )
        slots = await one(conn, "select notes -> 'mistakes' -> 1 ? 'slot' from coach.theme where id = %s", THEME)
        again = await load_content(conn)
    assert slots is False
    assert again.themes[THEME].notes == notes
    assert {mistake.slot for mistake in again.themes[THEME].notes.mistakes} == {MAIN_SLOT}


async def test_a_new_tag_may_take_any_family_of_mistakes_even_one_the_map_does_not_hold_yet(pool, content):
    family = "modals"
    assert family in FAMILIES and family not in set(content.tmap.families.values())
    theme_id, notes, new_tags = adding(content, NEW_TAG, family)
    async with pool.connection() as conn:
        stored = await set_notes(conn, theme_id, notes, new_tags, T0)
    assert stored.tmap.family(NEW_TAG) == family and stored.tmap.owner(NEW_TAG) == THEME


async def test_contrast_entries_are_stored_and_read_back_with_their_tags(pool, content):
    notes = notes_for(content, THEME)
    first, _second, third, *_rest = (mistake.tag for mistake in notes.mistakes)
    entries = (Contrast("the past simple", first), Contrast("the present simple", third))
    notes = replace(notes, contrast=entries)
    async with pool.connection() as conn:
        stored = await set_notes(conn, THEME, notes, {}, T0)
        again = await load_content(conn)
        kept = await one(conn, "select notes -> 'contrast' from coach.theme where id = %s", THEME)
    assert stored.themes[THEME].notes == notes == again.themes[THEME].notes
    assert again.themes[THEME].notes.contrast == entries
    assert kept == [{"form": "the past simple", "tag": first}, {"form": "the present simple", "tag": third}]


async def test_a_new_tag_joins_the_map_under_the_theme_and_raises_the_map_version(pool, content):
    family = content.tmap.family("ps-for-pp")
    assert family is not None
    notes = with_tags(notes_for(content, THEME), NEW_TAG)
    async with pool.connection() as conn:
        stored = await set_notes(conn, THEME, notes, {NEW_TAG: family}, T0)
        again = await load_content(conn)
        snapshot = await (
            await conn.execute(
                "select themes, families, at from coach.map_snapshot where map_version = %s", (stored.map_version,)
            )
        ).fetchone()
    assert stored.tmap.owner(NEW_TAG) == THEME and stored.tmap.family(NEW_TAG) == family
    assert NEW_TAG in stored.tmap.get(THEME).tags and stored.themes[THEME].notes == notes
    assert (stored.version, stored.map_version) == (content.version + 1, content.map_version + 1)
    assert again == stored
    assert snapshot is not None and snapshot["at"] == T0
    assert snapshot["families"][NEW_TAG] == family
    assert NEW_TAG in next(theme for theme in snapshot["themes"] if theme["id"] == THEME)["tags"]


@pytest.mark.parametrize("case", list(REFUSED))
async def test_notes_the_map_cannot_hold_are_refused_and_nothing_is_written(pool, content, case):
    reason, build = REFUSED[case]
    theme_id, notes, new_tags = build(content)
    async with pool.connection() as conn:
        if case == "retired-theme":
            await fixture_load(conn, fixture_without(LAST_THEME))
        before = await load_content(conn)
        snapshots = await one(conn, "select count(*) from coach.map_snapshot")
        with pytest.raises(NotesError, match=reason):
            await set_notes(conn, theme_id, notes, new_tags, T0)
        assert await load_content(conn) == before
        assert await one(conn, "select count(*) from coach.map_snapshot") == snapshots
        assert await one(conn, "select count(*) from coach.theme where notes_at is not null") == 0


async def test_a_content_load_keeps_the_notes(pool, content):
    notes = notes_for(content, THEME)
    doubts = (Doubt("level", "tests", "Is this above B1?"),)
    async with pool.connection() as conn:
        await set_notes(conn, THEME, notes, {}, T0)
        await set_doubts(conn, THEME, doubts, T0)
        reloaded = await fixture_load(conn)
    assert reloaded.version == content.version + 1
    assert reloaded.themes[THEME].notes == notes and reloaded.themes[THEME].doubts == doubts


async def test_a_content_load_keeps_the_tags_the_notes_added(pool, content):
    notes = with_tags(notes_for(content, THEME), NEW_TAG)
    async with pool.connection() as conn:
        stored = await set_notes(conn, THEME, notes, {NEW_TAG: "tense"}, T0)
        reloaded = await fixture_load(conn)
        origin = await one(conn, "select origin from coach.tag where tag = %s", NEW_TAG)
    assert reloaded.tmap.owner(NEW_TAG) == THEME and reloaded.tmap.family(NEW_TAG) == "tense"
    assert (reloaded.version, reloaded.map_version) == (stored.version + 1, stored.map_version)  # the same map
    assert reloaded.themes[THEME].notes == notes and origin == "notes"


async def test_a_tag_the_load_names_becomes_the_load_s(pool, content):
    owner, family = "a2-past-simple", "verb-patterns"
    async with pool.connection() as conn:
        stored = await set_notes(conn, THEME, with_tags(notes_for(content, THEME), NEW_TAG), {NEW_TAG: "tense"}, T0)
        named = await fixture_load(conn, fixture_naming(NEW_TAG, owner, family))
        origin = await one(conn, "select origin from coach.tag where tag = %s", NEW_TAG)
        left_out = await fixture_load(conn)  # the load's own tag, so a load that leaves it out removes it
    assert named.tmap.owner(NEW_TAG) == owner and named.tmap.family(NEW_TAG) == family
    assert NEW_TAG not in named.tmap.get(THEME).tags
    assert named.map_version == stored.map_version + 1 and origin == "load"
    assert left_out.tmap.owner(NEW_TAG) is None


async def test_a_tag_the_notes_added_goes_with_its_theme_when_a_load_retires_it(pool, content):
    notes = with_tags(notes_for(content, LAST_THEME), NEW_TAG)
    async with pool.connection() as conn:
        await set_notes(conn, LAST_THEME, notes, {NEW_TAG: "tense"}, T0)
        retired = await fixture_load(conn, fixture_without(LAST_THEME))
        returned = await fixture_load(conn)
        rows = await one(conn, "select count(*) from coach.tag where tag = %s", NEW_TAG)
    assert retired.tmap.owner(NEW_TAG) is None and returned.tmap.owner(NEW_TAG) is None and rows == 0
    assert returned.tmap.get(LAST_THEME).tags == content.tmap.get(LAST_THEME).tags  # its load tags came back


async def test_doubts_are_stored_and_read_back(pool, content):
    doubts = (
        Doubt("mistake-real", "ps-for-pp", "Is the wrong example wrong in British English too?"),
        Doubt("russian", "be-omitted", "Причина «из русского» здесь неточна."),
    )
    later = T0 + timedelta(hours=1)
    async with pool.connection() as conn:
        await set_notes(conn, THEME, notes_for(content, THEME), {}, T0)
        await set_doubts(conn, THEME, doubts, later)
        again = await load_content(conn)
        notes_at = await one(conn, "select notes_at from coach.theme where id = %s", THEME)
        await set_doubts(conn, THEME, (), later)
        cleared = await load_content(conn)
    assert again.themes[THEME].doubts == doubts
    assert all(info.doubts == () for tid, info in again.themes.items() if tid != THEME)
    assert notes_at == later
    assert cleared.themes[THEME].doubts == ()
    assert again.version == content.version  # doubts change no version


async def test_setting_notes_again_clears_the_doubts(pool, content):
    notes = notes_for(content, THEME)
    async with pool.connection() as conn:
        await set_notes(conn, THEME, notes, {}, T0)
        await set_doubts(conn, THEME, (Doubt("level", "tests", "Is this above B1?"),), T0)
        stored = await set_notes(conn, THEME, replace(notes, tests="Which tense a finished action takes."), {}, T0)
        doubts = await one(conn, "select doubts from coach.theme where id = %s", THEME)
    assert stored.themes[THEME].notes == replace(notes, tests="Which tense a finished action takes.")
    assert stored.themes[THEME].doubts == () and doubts is None


async def test_notes_await_their_audit_until_doubts_are_stored_even_none(pool, content):
    notes = notes_for(content, THEME)
    async with pool.connection() as conn:
        without_notes = await audit_pending(conn, THEME)
        unknown = await audit_pending(conn, "zz-no-such-theme")
        await set_notes(conn, THEME, notes, {}, T0)
        noted = await audit_pending(conn, THEME)
        await set_doubts(conn, THEME, (), T0)
        audited = await audit_pending(conn, THEME)  # an audit that doubted nothing is an audit stored
        await set_notes(conn, THEME, replace(notes, tests="Which tense a finished action takes."), {}, T0)
        noted_again = await audit_pending(conn, THEME)
        others = [await audit_pending(conn, theme_id) for theme_id in content.tmap.themes if theme_id != THEME]
    assert (without_notes, unknown, noted, audited, noted_again) == (False, False, True, False, True)
    assert not any(others)


@pytest.mark.parametrize("doubts", [(), (CARD_DOUBT,)], ids=["no-doubts", "a-doubt"])
async def test_settled_notes_and_their_doubts_are_stored_together(pool, content, doubts):
    notes = with_tags(notes_for(content, THEME), NEW_TAG)
    later = T0 + timedelta(hours=1)
    async with pool.connection() as conn:
        stored = await store_settled(conn, THEME, notes, {NEW_TAG: "tense"}, doubts, later)
        again = await load_content(conn)
        pending = await audit_pending(conn, THEME)
        notes_at = await one(conn, "select notes_at from coach.theme where id = %s", THEME)
    assert stored == again  # the content as stored, its doubts included
    assert again.themes[THEME].notes == notes and again.themes[THEME].doubts == doubts
    assert again.tmap.owner(NEW_TAG) == THEME and again.map_version == content.map_version + 1
    assert not pending  # stored doubts, even none, are an audit stored
    assert notes_at == later


async def stored_before(conn: Conn, content: Content) -> Content:
    """Store the notes of THEME with a doubt, as an earlier run would have; the content as stored."""
    await set_notes(conn, THEME, notes_for(content, THEME), {}, T0)
    await set_doubts(conn, THEME, (CARD_DOUBT,), T0)
    return await load_content(conn)


async def test_nothing_is_stored_when_the_notes_are_refused(pool, content):
    _theme_id, refused, new_tags = adding(content, HIGHER_TAG)
    async with pool.connection() as conn:
        before = await stored_before(conn, content)
        with pytest.raises(NotesError, match="owned by 'b2-third-conditional'"):
            await store_settled(conn, THEME, refused, new_tags, (), T0 + timedelta(hours=1))
        after = await load_content(conn)
        notes_at = await one(conn, "select notes_at from coach.theme where id = %s", THEME)
    assert after == before  # neither the notes nor their doubts changed
    assert after.themes[THEME].doubts == (CARD_DOUBT,) and notes_at == T0


async def test_settled_notes_are_not_stored_without_their_doubts(pool, content, monkeypatch):
    def failing(*args: Any) -> Any:
        raise RuntimeError("the doubts could not be written")

    monkeypatch.setattr(notes_store, "set_doubts", failing)
    notes = with_tags(notes_for(content, THEME), NEW_TAG)
    async with pool.connection() as conn:
        before = await stored_before(conn, content)
        with pytest.raises(RuntimeError):
            await store_settled(conn, THEME, notes, {NEW_TAG: "tense"}, (), T0 + timedelta(hours=1))
        after = await load_content(conn)
    assert after == before and NEW_TAG not in after.tmap.families  # one transaction: the notes and their new tag too


@pytest.mark.parametrize("theme_id", [THEME, "zz-no-such-theme"], ids=["theme-without-notes", "no-such-theme"])
async def test_doubts_need_a_theme_with_notes(pool, theme_id):
    async with pool.connection() as conn:
        with pytest.raises(NotesError):
            await set_doubts(conn, theme_id, (Doubt("level", "tests", "Why?"),), T0)
        assert await one(conn, "select count(*) from coach.theme where doubts is not null or notes_at is not null") == 0


async def test_a_learner_keeps_going_after_a_tag_is_added(harness, content):
    await make_learner(harness.pool, content, tg_user_id=UID)
    async with harness.pool.connection() as conn:
        stored = await set_notes(conn, THEME, with_tags(notes_for(content, THEME), NEW_TAG), {NEW_TAG: "tense"}, T0)
    assert stored.map_version == content.map_version + 1
    await harness.say(UID, "/today")
    questions = [shown for shown in harness.chat(UID) if any(data.startswith("a:") for data in shown.buttons)]
    assert len(questions) == 1
    async with harness.pool.connection() as conn:
        assert await one(conn, "select map_version from coach.notebook") == stored.map_version
