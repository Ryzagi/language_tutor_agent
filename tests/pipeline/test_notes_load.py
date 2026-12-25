"""A hand-written notes file is stored as the themes' settled notes: whole or not at all, idempotent, with a dry run,
and never into another machine's database without being told."""

import copy
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import psycopg
import pytest

from coach.content import notes_load
from coach.content.course import course_themes
from coach.content.fixture import fixture_exercises, fixture_placement, fixture_themes
from coach.content.languages import ENGLISH
from coach.content.model import MAIN_SLOT, Contrast, Mistake, ThemeType, WriterNotes
from coach.content.notes_load import NotesFileError, load_notes, main, parse_notes_file
from coach.store.content import load_content, load_course, replace_content
from coach.store.db import Conn
from coach.store.notes import NotesError, audit_pending
from tests.shell.conftest import FIXTURE_PER_THEME, T0

SRC = Path(__file__).resolve().parents[2] / "src"
LATER = T0.replace(hour=9)
RETIRED = "c2-subjunctive"  # the last theme of the map, and no theme's prerequisite


def mistake(tag: str, family: str, owner: str = "this", **fields: Any) -> dict[str, Any]:
    return {
        "tag": tag,
        "family": family,
        "owner": owner,
        "what_ru": f"Ошибка {tag}.",
        "what_en": f"The {tag} mistake.",
        "wrong": f"She go there ({tag}).",
        "right": f"She goes there ({tag}).",
        "from_russian": None,
        **fields,
    }


def entry(theme_id: str, *mistakes: dict[str, Any], **fields: Any) -> dict[str, Any]:
    return {
        "id": theme_id,
        "notes": {
            "tests": f"Whether the learner picks the form of {theme_id}.",
            "mistakes": list(mistakes),
            "contrast": [],
            "both_fine": [],
        },
        **fields,
    }


def notes_file() -> list[dict[str, Any]]:
    """Three entries, out of map order: the A1 theme first, then the second A0 theme, which uses a new tag the first A0
    theme brings in. The people's fields (rule card, titles, doubts) are there to be ignored."""
    a1 = entry(
        "a1-present-simple",
        mistake("no-third-s", "agreement", slot="third-s"),
        mistake("do-for-does", "auxiliary-do", slot="third-s"),
        mistake("be-omitted", "be", "a0-to-be", slot="be", from_russian="В русском «быть» не говорят."),
        doubts=["TAKES OVER be-omitted from a0-to-be", "Is this too wide?"],
        rule_card={"summary": "Не читается.", "pattern": None, "examples": [], "trap": None},
        title_en="Not read",
    )
    a1["notes"]["contrast"] = [{"form": "the present continuous", "tag": "no-third-s"}]
    a1["notes"]["both_fine"] = ["I have got / I have"]
    an = entry(
        "a0-a-an",
        mistake("a-for-an", "articles"),
        mistake("no-article", "articles", "a0-a-an"),
        mistake("be-wrong-form", "be", "a0-to-be"),
        type="set phrases",
    )
    be = entry("a0-to-be", mistake("be-omitted", "be"), mistake("be-wrong-form", "be"), type="grammar")
    return [a1, an, be]


EXPECTED_LINES = [
    "a0-to-be: stored, new tags: be-wrong-form",
    "a0-a-an: stored",
    "a1-present-simple: stored, new tags: do-for-does",
]


async def one(conn: Conn, query: str, *args: Any) -> Any:
    row = await (await conn.execute(query, args or None)).fetchone()
    return next(iter(row.values()))


async def state(conn: Conn) -> tuple[Any, ...]:
    """What a load may change: the content, each theme's notes, doubts and their time, the tags and the snapshots."""
    return (
        await load_content(conn),
        await (await conn.execute("select id, notes, doubts, notes_at from coach.theme order by id")).fetchall(),
        await (await conn.execute("select tag, family, theme_id, origin from coach.tag order by tag")).fetchall(),
        await one(conn, "select count(*) from coach.map_snapshot"),
    )


async def load(conn: Conn, data: Any, *, dry_run: bool = False) -> list[str]:
    return await load_notes(conn, parse_notes_file(data, await load_content(conn)), LATER, dry_run=dry_run)


def test_the_entries_are_read_in_map_order_with_their_new_tags_and_slots(content):
    entries = parse_notes_file(notes_file(), content)
    assert [e.theme_id for e in entries] == ["a0-to-be", "a0-a-an", "a1-present-simple"]
    assert [dict(e.new_tags) for e in entries] == [{"be-wrong-form": "be"}, {}, {"do-for-does": "auxiliary-do"}]
    be, an, a1 = (e.notes for e in entries)
    assert (be.type, an.type, a1.type) == (ThemeType.GRAMMAR, ThemeType.SET_PHRASES, ThemeType.GRAMMAR)
    assert [m.slot for m in a1.mistakes] == ["third-s", "third-s", "be"]
    assert [m.slot for m in be.mistakes] == [MAIN_SLOT, MAIN_SLOT]
    assert a1.mistakes[2] == Mistake(
        "be-omitted",
        "Ошибка be-omitted.",
        "The be-omitted mistake.",
        "She go there (be-omitted).",
        "She goes there (be-omitted).",
        "В русском «быть» не говорят.",
        "be",
    )
    assert a1.contrast == (Contrast("the present continuous", "no-third-s"),)
    assert a1.both_fine == ("I have got / I have",)
    assert a1.tests == "Whether the learner picks the form of a1-present-simple."


@pytest.mark.parametrize(
    ("named", "theme_type"),
    [("usage pattern", ThemeType.USAGE), ("word formation", ThemeType.WORD_FORMATION), ("usage", ThemeType.USAGE)],
)
def test_a_type_is_read_by_its_value_or_by_the_name_the_cards_give_it(content, named, theme_type):
    [read] = parse_notes_file([entry("a0-to-be", mistake("be-omitted", "be"), type=named)], content)
    assert read.notes.type is theme_type


def spoiled(change: Any) -> list[dict[str, Any]]:
    data = notes_file()
    change(data)
    return data


def set_mistake(index: int, number: int, **fields: Any) -> Any:
    def change(data: list[dict[str, Any]]) -> None:
        data[index]["notes"]["mistakes"][number].update(fields)

    return change


def drop_field(index: int, number: int, name: str) -> Any:
    def change(data: list[dict[str, Any]]) -> None:
        del data[index]["notes"]["mistakes"][number][name]

    return change


REFUSED: dict[str, tuple[str, Any]] = {  # what the error says, and the spoiled file
    "not-a-list": ("not a JSON list", {"id": "a0-to-be"}),
    "no-id": ("entry 2 of the notes file has no theme id", spoiled(lambda d: d[1].pop("id"))),
    "unknown-theme": (
        "theme 'zz-no-such-theme': the database holds no such theme",
        spoiled(lambda d: d.append(entry("zz-no-such-theme", mistake("be-omitted", "be", "a0-to-be")))),
    ),
    "twice": ("theme 'a0-to-be': the file holds it twice", spoiled(lambda d: d.append(copy.deepcopy(d[2])))),
    "unknown-family": (
        "theme 'a0-to-be': notes.mistakes[1].family 'spelling' is not a family of mistakes",
        spoiled(set_mistake(2, 1, family="spelling")),
    ),
    "family-change": (
        "theme 'a1-present-simple': notes.mistakes[0].family 'tense', but the tag 'no-third-s' has the family 'agree",
        spoiled(set_mistake(0, 0, family="tense")),
    ),
    "family-change-of-an-earlier-new-tag": (
        "theme 'a0-a-an': notes.mistakes[2].family 'tense', but the tag 'be-wrong-form' has the family 'be'",
        spoiled(set_mistake(1, 2, family="tense")),
    ),
    "this-for-a-tag-of-another-theme": (
        "theme 'a0-a-an': notes.mistakes[0].owner 'this', but the tag 'no-third-s' is owned by 'a1-present-simple'",
        spoiled(set_mistake(1, 0, tag="no-third-s", family="agreement")),
    ),
    "this-for-a-new-tag-of-an-earlier-theme": (
        "theme 'a0-a-an': notes.mistakes[2].owner 'this', but the tag 'be-wrong-form' is owned by 'a0-to-be'",
        spoiled(set_mistake(1, 2, owner="this")),
    ),
    "owner-that-does-not-own-it": (
        "theme 'a1-present-simple': notes.mistakes[2].owner 'a0-a-an', but the tag 'be-omitted' is owned by 'a0-to-be'",
        spoiled(set_mistake(0, 2, owner="a0-a-an")),
    ),
    "owner-of-a-tag-a-later-theme-brings-in": (
        "theme 'a0-to-be': notes.mistakes[1].owner 'a1-present-simple' owns no tag 'do-for-does'",
        spoiled(set_mistake(2, 1, tag="do-for-does", family="auxiliary-do", owner="a1-present-simple")),
    ),
    "missing-field": ("theme 'a0-a-an': notes.mistakes[1].what_en is missing", spoiled(drop_field(1, 1, "what_en"))),
    "field-of-the-wrong-kind": (
        "theme 'a0-to-be': notes.mistakes[0].from_russian is not text or null",
        spoiled(set_mistake(2, 0, from_russian=7)),
    ),
    "unknown-type": (
        "theme 'a0-a-an': type 'phrases' is not a type of theme",
        spoiled(lambda d: d[1].update(type="phrases")),
    ),
    "no-notes": ("theme 'a0-to-be': notes is missing", spoiled(lambda d: d[2].pop("notes"))),
}


@pytest.mark.parametrize("case", list(REFUSED))
async def test_a_file_with_a_faulty_entry_is_refused_whole_and_nothing_is_written(pool, content, case):
    reason, data = REFUSED[case]
    with pytest.raises(NotesFileError) as refused:
        parse_notes_file(data, content)
    assert reason in str(refused.value)
    async with pool.connection() as conn:
        before = await state(conn)
        with pytest.raises(NotesFileError):
            await load(conn, data)
        assert await state(conn) == before


async def test_an_entry_on_a_retired_theme_is_refused(pool, content):
    themes, families = fixture_themes()
    kept = [info for info in themes if info.theme.id != RETIRED]
    async with pool.connection() as conn:
        await replace_content(
            conn, kept, families, fixture_exercises(kept, FIXTURE_PER_THEME), fixture_placement(kept), T0
        )
        retired = await load_content(conn)
    with pytest.raises(NotesFileError, match=f"theme '{RETIRED}': the theme is retired"):
        parse_notes_file([*notes_file(), entry(RETIRED, mistake("be-omitted", "be", "a0-to-be"))], retired)


async def test_the_file_is_stored_as_settled_notes(pool, content):
    async with pool.connection() as conn:
        lines = await load(conn, notes_file())
        stored = await load_content(conn)
        pending = [await audit_pending(conn, theme_id) for theme_id in ("a0-to-be", "a0-a-an", "a1-present-simple")]
        notes_at = await one(conn, "select array_agg(distinct notes_at) from coach.theme where notes is not null")
        origins = await (
            await conn.execute("select tag, origin from coach.tag where origin = 'notes' order by tag")
        ).fetchall()
    assert lines == EXPECTED_LINES
    for read in parse_notes_file(notes_file(), content):
        info = stored.themes[read.theme_id]
        assert info.notes == read.notes and info.doubts == ()
    assert stored.tmap.owner("be-wrong-form") == "a0-to-be" and stored.tmap.family("be-wrong-form") == "be"
    assert (
        stored.tmap.owner("do-for-does") == "a1-present-simple" and stored.tmap.family("do-for-does") == "auxiliary-do"
    )
    assert [m.slot for m in stored.themes["a1-present-simple"].notes.mistakes] == ["third-s", "third-s", "be"]
    assert len(stored.themes["a0-to-be"].notes.mistakes) == 2  # the fewest mistakes a theme's notes may hold
    assert pending == [False, False, False]  # stored as audited, with no doubt: the pilot writes from them as they are
    assert notes_at == [LATER]
    assert [row["tag"] for row in origins] == ["be-wrong-form", "do-for-does"]
    assert all(info.notes is None for tid, info in stored.themes.items() if tid not in {e["id"] for e in notes_file()})


async def test_loading_the_same_file_again_changes_nothing(pool):
    async with pool.connection() as conn:
        await load(conn, notes_file())
        before = await state(conn)
        lines = await load_notes(
            conn, parse_notes_file(notes_file(), await load_content(conn)), LATER.replace(hour=11), dry_run=False
        )
        assert await state(conn) == before  # the versions, the notes' time, the tags and the snapshots stay
    assert lines == ["a0-to-be: unchanged", "a0-a-an: unchanged", "a1-present-simple: unchanged"]


async def test_notes_that_changed_are_stored_again_and_the_others_are_unchanged(pool):
    changed = notes_file()
    changed[1]["notes"]["tests"] = "Whether the learner picks a or an by the sound that follows."
    async with pool.connection() as conn:
        await load(conn, notes_file())
        lines = await load(conn, changed)
        stored = await load_content(conn)
    assert lines == ["a0-to-be: unchanged", "a0-a-an: stored", "a1-present-simple: unchanged"]
    assert stored.themes["a0-a-an"].notes.tests == "Whether the learner picks a or an by the sound that follows."


async def test_equal_notes_awaiting_their_audit_or_holding_a_doubt_are_stored_again_as_settled(pool, content):
    [read] = parse_notes_file([notes_file()[2]], content)
    async with pool.connection() as conn:
        await load(conn, [notes_file()[2]])
        await conn.execute("update coach.theme set doubts = null where id = 'a0-to-be'")  # as set_notes leaves them
        again = await load(conn, [notes_file()[2]])
        await conn.execute(
            'update coach.theme set doubts = \'[{"item": "level", "where": "tests", "why": "?"}]\'::jsonb'
            " where id = 'a0-to-be'"
        )
        doubted = await load(conn, [notes_file()[2]])
        pending = await audit_pending(conn, "a0-to-be")
        stored = await load_content(conn)
    assert again == doubted == ["a0-to-be: stored"]
    assert not pending and stored.themes["a0-to-be"].doubts == () and stored.themes["a0-to-be"].notes == read.notes


async def test_a_dry_run_changes_nothing_and_says_what_a_load_would_do(pool):
    async with pool.connection() as conn:
        before = await state(conn)
        lines = await load(conn, notes_file(), dry_run=True)
        assert await state(conn) == before
    assert lines == EXPECTED_LINES


async def test_notes_the_store_refuses_refuse_the_whole_file(pool):
    data = notes_file()
    for number, mistake_data in enumerate(data[0]["notes"]["mistakes"]):
        mistake_data["slot"] = f"slot-{number}"  # every slot holds one mistake: no exercise can offer two together
    async with pool.connection() as conn:
        before = await state(conn)
        with pytest.raises(NotesError, match="no slot of the notes of theme 'a1-present-simple'"):
            await load(conn, data)
        assert await state(conn) == before  # the two A0 themes stored before it are gone with it


async def test_a_later_content_load_keeps_the_loaded_notes_and_their_new_tags(pool):
    themes, families = fixture_themes()
    async with pool.connection() as conn:
        await load(conn, notes_file())
        loaded = await load_content(conn)
        reloaded = await replace_content(
            conn, themes, families, fixture_exercises(themes, FIXTURE_PER_THEME), fixture_placement(themes), T0
        )
        lines = await load(conn, notes_file())
    for theme_id in ("a0-to-be", "a0-a-an", "a1-present-simple"):
        assert reloaded.themes[theme_id].notes == loaded.themes[theme_id].notes
    assert (
        reloaded.tmap.owner("be-wrong-form") == "a0-to-be" and reloaded.tmap.owner("do-for-does") == "a1-present-simple"
    )
    assert lines == ["a0-to-be: unchanged", "a0-a-an: unchanged", "a1-present-simple: unchanged"]


def no_connection(*args: Any, **kwargs: Any) -> Any:
    raise AssertionError("the loader connected to a database")


@pytest.mark.parametrize(
    "dsn", ["postgresql://u@db.example.invalid:5432/postgres", "postgresql://u@aws-0-eu.pooler.supabase.com/postgres"]
)
def test_a_remote_database_is_refused_before_any_connection(dsn, monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(psycopg.AsyncConnection, "connect", no_connection)
    absent = tmp_path / "absent.json"  # not even read
    assert main(["--file", str(absent)], env={"COACH_DATABASE_URL": dsn}) == notes_load.EXIT_REMOTE == 2
    assert "--allow-remote" in capsys.readouterr().err
    assert main(["--pack"], env={"COACH_DATABASE_URL": dsn}) == notes_load.EXIT_REMOTE
    assert "--allow-remote" in capsys.readouterr().err


@pytest.mark.parametrize("args", [[], ["--pack", "--file", "notes.json"]], ids=["neither", "both"])
def test_the_notes_come_from_a_file_or_from_the_pack(args, monkeypatch, capsys):
    monkeypatch.setattr(psycopg.AsyncConnection, "connect", no_connection)
    with pytest.raises(SystemExit) as refused:
        main(args, env={"COACH_DATABASE_URL": "postgresql://u@127.0.0.1/x"})
    assert refused.value.code == 2 and "--file" in capsys.readouterr().err


def test_a_missing_or_malformed_database_url_is_refused_and_never_printed(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(psycopg.AsyncConnection, "connect", no_connection)
    path = tmp_path / "notes.json"
    path.write_text(json.dumps(notes_file()))
    assert main(["--file", str(path)], env={}) == 1
    assert "COACH_DATABASE_URL" in capsys.readouterr().err
    assert main(["--file", str(path)], env={"COACH_DATABASE_URL": "postgresql://u:s3cret@[db.example.invalid/x"}) == 1
    shown = capsys.readouterr()
    assert "COACH_DATABASE_URL" in shown.err and "s3cret" not in shown.err + shown.out


def test_a_file_that_cannot_be_read_is_refused_before_any_connection(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(psycopg.AsyncConnection, "connect", no_connection)
    broken = tmp_path / "broken.json"
    broken.write_text("[{")
    for path in (broken, tmp_path / "absent.json"):
        assert main(["--file", str(path)], env={"COACH_DATABASE_URL": "postgresql://u@127.0.0.1/x"}) == 1
        assert "cannot read the notes file" in capsys.readouterr().err


def run_loader(
    cwd: Path, *args: str, module: str = "coach.content.notes_load", **env: str
) -> subprocess.CompletedProcess[str]:
    """The loader (or ``module``) as a developer runs it, from a folder with no .env, given only these variables."""
    return subprocess.run(
        [sys.executable, "-m", module, *args],
        cwd=cwd,
        env={"PATH": os.environ["PATH"], "PYTHONPATH": str(SRC), **env},
        capture_output=True,
        text=True,
        check=False,
    )


async def test_the_command_loads_a_file_after_a_dry_run_and_refuses_a_faulty_one(pool, tmp_path):
    path, faulty = tmp_path / "notes.json", tmp_path / "faulty.json"
    path.write_text(json.dumps(notes_file(), ensure_ascii=False), encoding="utf-8")
    faulty.write_text(json.dumps(REFUSED["family-change"][1]), encoding="utf-8")
    async with pool.connection() as conn:
        before = await state(conn)
    dry = run_loader(tmp_path, "--file", str(path), "--dry-run", COACH_DATABASE_URL=pool.conninfo)
    refused = run_loader(tmp_path, "--file", str(faulty), COACH_DATABASE_URL=pool.conninfo)
    async with pool.connection() as conn:
        assert await state(conn) == before
    done = run_loader(tmp_path, "--file", str(path), COACH_DATABASE_URL=pool.conninfo)
    async with pool.connection() as conn:
        stored = await load_content(conn)
    assert dry.returncode == 0, dry.stderr
    assert dry.stdout.splitlines() == [*EXPECTED_LINES, "3 themes stored, 0 unchanged (dry run: nothing was written)"]
    assert (
        refused.returncode == 1 and "'a1-present-simple'" in refused.stderr and "nothing was written" in refused.stderr
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == [*EXPECTED_LINES, "3 themes stored, 0 unchanged"]
    assert stored.themes["a0-to-be"].notes == WriterNotes(
        ThemeType.GRAMMAR,
        "Whether the learner picks the form of a0-to-be.",
        tuple(
            Mistake(
                tag, f"Ошибка {tag}.", f"The {tag} mistake.", f"She go there ({tag}).", f"She goes there ({tag}).", None
            )
            for tag in ("be-omitted", "be-wrong-form")
        ),
        (),
        (),
    )


async def test_the_command_stores_the_notes_of_the_packs_live_themes_after_the_content_and_once(pool, tmp_path):
    """``--pack``: after the demo pack's content, the notes of each live theme of the English course, from the course
    pack; run again, it writes nothing. The themes of the other languages' packs, loaded with it, are not its to
    store: nothing writes from their notes yet."""
    loaded = run_loader(tmp_path, "--demo", module="coach.content.load", COACH_DATABASE_URL=pool.conninfo)
    assert loaded.returncode == 0, loaded.stderr
    async with pool.connection() as conn:
        live = list((await load_course(conn, ENGLISH)).tmap.themes)
    done = run_loader(tmp_path, "--pack", COACH_DATABASE_URL=pool.conninfo)
    async with pool.connection() as conn:
        stored = await load_content(conn)
        before = await state(conn)
    again = run_loader(tmp_path, "--pack", COACH_DATABASE_URL=pool.conninfo)
    async with pool.connection() as conn:
        assert await state(conn) == before
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines()[-1] == f"{len(live)} themes stored, 0 unchanged"
    pack = {theme.id: theme for theme in course_themes()}
    for theme_id in live:
        assert stored.themes[theme_id].notes == pack[theme_id].notes and stored.themes[theme_id].doubts == ()
    assert again.returncode == 0 and again.stdout.splitlines()[-1] == f"0 themes stored, {len(live)} unchanged"
