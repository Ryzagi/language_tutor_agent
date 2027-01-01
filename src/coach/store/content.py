"""The content store: ``replace_content`` stores a new version of the content in one transaction, ``load_content``
reads it back, and a ``ContentCache`` keeps one process's copy, reloaded only when the stored content moved on.

Nothing is ever deleted that a learner may still hold: a theme left out is retired, an exercise left out is hidden, and
an exercise a learner was sent, or is asked in a level test that is not over, is never changed in place (its new version
is stored under ``<key>~<version>``). A theme's writer notes and their doubts are written by ``coach.store.notes``; a
load leaves them as they are, and keeps the tags the notes added to the map while their theme is live and the load does
not name them.

A load manages only the exercises loads stored (origin 'load'). An exercise the content pipeline stored (origin
'pipeline', written by ``coach.store.pipeline``) is never hidden, replaced or re-keyed by a load, and a load that names
its key is refused. One on a theme a load retires stays live, and is not served while the map does not hold the
theme."""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from types import MappingProxyType
from typing import Any

from psycopg.types.json import Jsonb

from coach.content.model import (
    MAIN_SLOT,
    Content,
    Contrast,
    Doubt,
    Exercise,
    ExerciseKind,
    Mistake,
    Option,
    PlacementQuestion,
    RuleCard,
    ThemeInfo,
    ThemeType,
    WriterNotes,
)
from coach.engine.levels import Level
from coach.engine.placement import PlacementItem
from coach.engine.themes import Risk, Theme, ThemeMap, build_map
from coach.store.db import Conn

MAX_THEME_ID_BYTES = 40  # theme ids ride in callback data, which Telegram caps at 64 bytes (Task 14)
VERSION_MARK = "~"  # separates an exercise's key from the content version of a newer stored version
STOCK = "ex-"  # the item of a level test's question that is an exercise of the stock: this and the exercise's id
CARD_EXAMPLES = (2, 4)  # the fewest and the most examples on a rule card
MAX_CARD = 600  # the characters a rule card holds in all

_CURRENT_EXERCISES = (
    "select distinct on (split_part(key, '~', 1)) split_part(key, '~', 1) as base, id, theme_id, kind, interest,"
    " contrast, tags, families, status, body, lang"
    " from coach.exercise where origin = 'load' order by split_part(key, '~', 1), id desc"
)
_PIPELINE_KEYS = "select key from coach.exercise where origin = 'pipeline' and key = any(%s::text[]) order by key"
_SENT_EXISTS = "select to_regclass('coach.sent') is not null as present"
_SENT_IDS = "select distinct exercise_id from coach.sent where exercise_id = any(%s::bigint[])"
_RUN_EXISTS = "select to_regclass('coach.placement_run') is not null as present"
_RUN_IDS = (  # what a level test that is not over has asked, its open question included
    f"select id as exercise_id from unnest(%s::bigint[]) id where '{STOCK}' || id in ("
    "select asked.item from coach.placement_run run cross join lateral ("
    "select answer -> 'item' ->> 'id' as item from jsonb_array_elements(run.state -> 'answers') answer"
    " union all select run.open_item"
    ") asked where run.finished_at is null and asked.item is not null)"
)
_REPORT_EXISTS = "select to_regclass('coach.report') is not null as present"
_REPORTED_IDS = (  # by a learner with Telegram: a report of any other hides nothing from anyone but him
    "select distinct r.exercise_id from coach.report r join coach.learner l on l.id = r.learner_id"
    " where r.exercise_id = any(%s::bigint[]) and l.tg_user_id is not null"
)
_INSERT_EXERCISE = (
    "insert into coach.exercise (key, lang, theme_id, kind, interest, contrast, tags, families, body, origin)"
    " values (%(key)s, %(lang)s, %(theme_id)s, %(kind)s, %(interest)s, %(contrast)s, %(tags)s::text[], %(families)s::text[],"
    " %(body)s, 'load')"
)
_UPDATE_EXERCISE = (
    "update coach.exercise set lang = %(lang)s, theme_id = %(theme_id)s, kind = %(kind)s, interest = %(interest)s,"
    " contrast = %(contrast)s, tags = %(tags)s::text[], families = %(families)s::text[], body = %(body)s,"
    " status = 'live' where id = %(id)s"
)
_UPSERT_THEME = (
    "insert into coach.theme (id, lang, level, ord, prerequisites, risk, title_ru, title_en, rule_card_ru, retired)"
    " values (%s, %s, %s, %s, %s::text[], %s, %s, %s, %s, false)"
    " on conflict (id) do update set level = excluded.level, ord = excluded.ord,"
    " prerequisites = excluded.prerequisites, risk = excluded.risk, title_ru = excluded.title_ru,"
    " title_en = excluded.title_en, rule_card_ru = excluded.rule_card_ru, retired = false"
)
_UPSERT_PLACEMENT = (
    "insert into coach.placement_item (id, lang, theme_id, level, held_back, body) values (%s, %s, %s, %s, %s, %s)"
    " on conflict (id) do update set lang = excluded.lang, theme_id = excluded.theme_id, level = excluded.level,"
    " held_back = excluded.held_back, body = excluded.body"
)


class ContentError(ValueError):
    """Content that cannot be stored as given; the message names the theme at fault."""


async def replace_content(
    conn: Conn,
    themes: Sequence[ThemeInfo],
    families: Mapping[str, str],
    exercises: Sequence[Exercise],
    placement: Sequence[PlacementQuestion],
    now: datetime,
) -> Content:
    """Store this content as the next version, in one transaction, and return it as stored. A tag that writer notes
    added stays in the map while its theme is live in this content and this content does not name the same tag. The
    exercises are compared with, and replace, only those loads stored: the pipeline's stay as they are.
    Raises ``MapError`` for a map ``build_map`` refuses and ``ContentError`` for content the store refuses, such as an
    exercise with the key of one the pipeline stored; either way nothing is written."""
    async with conn.transaction():
        meta = (await _rows(conn, "select version, map_version from coach.content_meta for update"))[0]
        version = meta["version"] + 1
        tmap, kept = await _map_keeping_notes_tags(conn, themes, families)
        stored = await _rows(conn, "select id, lang, level, retired from coach.theme")
        _check(themes, exercises, placement, {row["id"]: (Level(row["level"]), row["lang"]) for row in stored})
        await _check_keys_free(conn, exercises)
        retired_before = {row["id"] for row in stored if row["retired"]}
        await _write_themes(conn, themes, tmap, kept)
        langs = {info.theme.id: info.lang for info in themes}
        await _write_placement(conn, placement, langs)
        await _write_exercises(conn, exercises, families, retired_before, version, langs)
        map_version = await _snapshot_if_changed(conn, tmap, meta["map_version"], now)
        await conn.execute("update coach.content_meta set version = %s, map_version = %s", (version, map_version))
        return await load_content(conn)


@dataclass(frozen=True)
class PooledItem:
    """A placement question as the choice of the next one sees it: without its texts."""

    item: PlacementItem
    held_back: bool


async def load_content(conn: Conn) -> Content:
    """The stored content of every language: the map of the live themes and every theme, live or retired."""
    # The versions are read first: should a load commit between these reads, the content is labelled older than it
    # is, and a ContentCache reloads it at its next get rather than keep it under the newer label.
    meta = (await _rows(conn, "select version, map_version from coach.content_meta"))[0]
    tag_rows = await _rows(conn, "select tag, family, theme_id from coach.tag order by tag")
    theme_rows = await _rows(
        conn,
        "select id, level, ord, prerequisites, risk, title_ru, title_en, rule_card_ru, retired, notes, doubts,"
        " lang from coach.theme order by id",
    )
    owned: dict[str, list[str]] = {}
    for row in tag_rows:
        owned.setdefault(row["theme_id"], []).append(row["tag"])
    infos = {row["id"]: _theme_info(row, owned.get(row["id"], [])) for row in theme_rows}
    live = [info.theme for info in infos.values() if not info.retired]
    tmap = build_map(live, {row["tag"]: row["family"] for row in tag_rows})
    return Content(meta["version"], meta["map_version"], tmap, MappingProxyType(infos))


async def load_course(conn: Conn, lang: str) -> Content:
    """The stored content with the map of one language, ``lang``, alone."""
    return (await load_content(conn)).of(lang)


async def get_exercise(conn: Conn, exercise_id: int) -> Exercise:
    """The exercise with this id, live or hidden; raises KeyError for an unknown id."""
    rows = await _rows(
        conn,
        "select id, key, theme_id, kind, interest, contrast, body from coach.exercise where id = %s",
        (exercise_id,),
    )
    if not rows:
        raise KeyError(exercise_id)
    return exercise_of(rows[0])


def exercise_of(row: Mapping[str, Any]) -> Exercise:
    """The exercise of a row with the columns ``get_exercise`` reads."""
    body = row["body"]
    return Exercise(
        row["id"],
        row["key"],
        row["theme_id"],
        ExerciseKind(row["kind"]),
        row["interest"],
        row["contrast"],
        body["sentence"],
        body["full_sentence"],
        tuple(_option(data) for data in body["options"]),
        body["translation_ru"],
        body["gloss"],
        body["term_en"],
        body.get("reading"),
        body.get("full_reading"),
        tuple(body.get("tiles", ())),
        tuple(body.get("also", ())),
        body.get("audio"),
        body.get("asked"),
    )


async def placement_pool(conn: Conn, lang: str | None = None) -> list[PlacementQuestion]:
    """Every placement question of the language ``lang``, or of every language, held back or not, ordered by id."""
    rows = await _rows(
        conn,
        "select id, theme_id, level, held_back, body from coach.placement_item"
        " where %(lang)s::text is null or lang = %(lang)s order by id",
        {"lang": lang},
    )
    return [_question(row) for row in rows]


async def placement_items(conn: Conn, lang: str) -> dict[str, PooledItem]:
    """The placement pool of the language ``lang`` without what its questions say, by item id in the order of the ids:
    all that choosing a question takes. The texts are some thirty times as long, and only one or two are shown."""
    rows = await _rows(
        conn, "select id, theme_id, level, held_back from coach.placement_item where lang = %s order by id", (lang,)
    )
    return {row["id"]: PooledItem(_item(row), row["held_back"]) for row in rows}


async def placement_questions(conn: Conn, ids: Collection[str]) -> dict[str, PlacementQuestion]:
    """The placement questions with these item ids, by id; an unknown id is left out."""
    rows = await _rows(
        conn,
        "select id, theme_id, level, held_back, body from coach.placement_item where id = any(%s::text[])",
        (sorted(ids),),
    )
    return {row["id"]: _question(row) for row in rows}


def _item(row: Mapping[str, Any]) -> PlacementItem:
    return PlacementItem(row["id"], row["theme_id"], Level(row["level"]))


def _question(row: Mapping[str, Any]) -> PlacementQuestion:
    body = row["body"]
    options = tuple(_option(data) for data in body["options"])
    return PlacementQuestion(_item(row), body["sentence"], options, row["held_back"], body.get("reading"))


@dataclass(frozen=True)
class ContentCache:
    """One process's copy of the content, reloaded only when the stored versions differ from the ones it holds."""

    names_hidden: bool = False  # whoever is served from it is shown no names of games (``coach.content.names``)
    _held: list[Content] = field(default_factory=list, repr=False)  # the copy, once it is loaded

    def hiding_names(self) -> "ContentCache":
        """The same copy for a place where the names are hidden."""
        return replace(self, names_hidden=True)

    async def get(self, conn: Conn) -> Content:
        meta = (await _rows(conn, "select version, map_version from coach.content_meta"))[0]
        for held in self._held:
            if (held.version, held.map_version) == (meta["version"], meta["map_version"]):
                return held
        loaded = await load_content(conn)
        self._held[:] = [loaded]
        return loaded


def _check(
    themes: Sequence[ThemeInfo],
    exercises: Sequence[Exercise],
    placement: Sequence[PlacementQuestion],
    stored: Mapping[str, tuple[Level, str]],  # theme id -> the level and the language it is stored with
) -> None:
    langs = {info.theme.id: info.lang for info in themes}
    for info in themes:
        theme = info.theme
        level, lang = stored.get(theme.id, (theme.level, info.lang))
        if level != theme.level:
            raise ContentError(f"theme {theme.id!r} is stored at {level.label} and cannot move to {theme.level.label}")
        if lang != info.lang:
            raise ContentError(
                f"theme {theme.id!r} is stored in the language {lang!r} and cannot move to {info.lang!r}"
            )
        for prerequisite in theme.prerequisites:
            if langs.get(prerequisite, info.lang) != info.lang:
                raise ContentError(f"theme {theme.id!r} has a prerequisite in another language: {prerequisite!r}")
        fault = _card_fault(info.rule_card_ru)
        if fault:
            raise ContentError(f"the rule card of theme {theme.id!r} {fault}")
    ids = {info.theme.id for info in themes}
    for exercise in exercises:
        if exercise.theme_id not in ids:
            raise ContentError(f"exercise {exercise.key!r} names theme {exercise.theme_id!r}, which is not in the map")
        if VERSION_MARK in exercise.key:
            raise ContentError(
                f"exercise {exercise.key!r} of theme {exercise.theme_id!r} has a {VERSION_MARK!r} in its key"
            )
    for question in placement:
        if question.item.theme_id not in ids:
            raise ContentError(
                f"placement question {question.item.id!r} names theme {question.item.theme_id!r},"
                " which is not in the map"
            )
    for theme_id in ids:
        if len(theme_id.encode()) > MAX_THEME_ID_BYTES or ":" in theme_id:
            raise ContentError(
                f"theme id {theme_id!r} cannot ride in callback data: at most {MAX_THEME_ID_BYTES} bytes and no ':'"
            )


async def _check_keys_free(conn: Conn, exercises: Sequence[Exercise]) -> None:
    """Raises ``ContentError`` for an exercise of the load with the key of an exercise the pipeline stored: a load
    never replaces, hides or re-keys one of those, and two exercises never share a key. Neither kind of key holds
    ``VERSION_MARK``, so the keys are compared whole."""
    by_key = {exercise.key: exercise for exercise in exercises}
    taken = await _rows(conn, _PIPELINE_KEYS, (list(by_key),))
    if taken:
        exercise = by_key[taken[0]["key"]]
        raise ContentError(
            f"exercise {exercise.key!r} of theme {exercise.theme_id!r} has the key of an exercise the pipeline stored"
        )


async def _map_keeping_notes_tags(
    conn: Conn, themes: Sequence[ThemeInfo], families: Mapping[str, str]
) -> tuple[ThemeMap, set[str]]:
    """The map of the loaded ``themes``, holding also the tags writer notes added that the load keeps: those whose theme
    is live in the load and that the load does not name. The kept tags come back with the map, each with the owner and
    family the notes gave it."""
    named = {tag for info in themes for tag in info.theme.tags}
    live = {info.theme.id for info in themes}
    rows = await _rows(conn, "select tag, family, theme_id from coach.tag where origin = 'notes' order by tag")
    kept = [row for row in rows if row["theme_id"] in live and row["tag"] not in named]
    added: dict[str, list[str]] = {}
    for row in kept:
        added.setdefault(row["theme_id"], []).append(row["tag"])
    tmap = build_map(
        [replace(info.theme, tags=(*info.theme.tags, *added.get(info.theme.id, ()))) for info in themes],
        {**families, **{row["tag"]: row["family"] for row in kept}},
    )
    return tmap, {row["tag"] for row in kept}


async def _write_themes(conn: Conn, themes: Sequence[ThemeInfo], tmap: ThemeMap, kept: set[str]) -> None:
    """Upsert the input themes, retire the stored live ones it leaves out, and replace every tag but the ``kept`` tags
    of writer notes with the load's own tags of the map."""
    async with conn.cursor() as cur:
        await cur.executemany(
            _UPSERT_THEME,
            [
                (
                    info.theme.id,
                    info.lang,
                    int(info.theme.level),
                    info.theme.order,
                    list(info.theme.prerequisites),
                    info.theme.risk.value,
                    info.title_ru,
                    info.title_en,
                    Jsonb(_card_json(info.rule_card_ru)),
                )
                for info in themes
            ],
        )
    retired = await _rows(
        conn,
        "update coach.theme set retired = true, ord = null where not retired and id <> all(%s::text[]) returning id",
        (list(tmap.themes),),
    )
    retired_ids = [row["id"] for row in retired]
    await conn.execute(  # the pipeline's exercises stay live, unserved while the map does not hold their theme
        "update coach.exercise set status = 'hidden' where origin = 'load' and theme_id = any(%s::text[])",
        (retired_ids,),
    )
    await conn.execute("delete from coach.placement_item where theme_id = any(%s::text[])", (retired_ids,))
    await conn.execute("delete from coach.tag where tag <> all(%s::text[])", (sorted(kept),))
    async with conn.cursor() as cur:
        await cur.executemany(
            "insert into coach.tag (tag, family, theme_id, origin) values (%s, %s, %s, 'load')",
            [
                (tag, tmap.families[tag], theme.id)
                for theme in tmap.themes.values()
                for tag in theme.tags
                if tag not in kept
            ],
        )


async def _write_placement(conn: Conn, placement: Sequence[PlacementQuestion], langs: Mapping[str, str]) -> None:
    """Upsert the questions, each in the language ``langs`` gives its theme, and delete every other."""
    async with conn.cursor() as cur:
        await cur.executemany(
            _UPSERT_PLACEMENT,
            [
                (
                    question.item.id,
                    langs[question.item.theme_id],
                    question.item.theme_id,
                    int(question.item.level),
                    question.held_back,
                    Jsonb(
                        {
                            "sentence": question.sentence,
                            "options": [_option_json(o) for o in question.options],
                            **_given(reading=question.reading),
                        }
                    ),
                )
                for question in placement
            ],
        )
    await conn.execute(
        "delete from coach.placement_item where id <> all(%s::text[])", ([question.item.id for question in placement],)
    )


def _only_dresses(row: Mapping[str, Any], columns: Mapping[str, Any]) -> bool:
    """Whether the load gives the stored exercise word buttons, which it had none of, or other recordings than it had,
    and changes nothing else. It then stays the exercise it is: hidden if it was hidden, and known to those who have
    answered it."""
    old, new = dict(row["body"]), dict(columns["body"])
    if old == new:
        return False
    for body in (old, new):
        for name in ("audio", "asked"):
            body.pop(name, None)
    if "tiles" not in old:
        for name in ("tiles", "also"):
            new.pop(name, None)
    return old == new and all(row[name] == value for name, value in columns.items() if name != "body")


async def _write_exercises(
    conn: Conn,
    exercises: Sequence[Exercise],
    families: Mapping[str, str],
    retired_before: set[str],
    version: int,
    langs: Mapping[str, str],
) -> None:
    """Insert new exercises, each in the language ``langs`` gives its theme, change in place those nobody was sent or is
    asked in an open level test, store the change of any other as a new version, and hide every live exercise of a load
    the input leaves out; the pipeline's exercises are neither read nor written."""
    current = {row["base"]: row for row in await _rows(conn, _CURRENT_EXERCISES)}
    current_ids = [row["id"] for row in current.values()]
    sent = await _named_ids(conn, _SENT_EXISTS, _SENT_IDS, current_ids)
    sent |= await _named_ids(conn, _RUN_EXISTS, _RUN_IDS, current_ids)
    reported = await _named_ids(conn, _REPORT_EXISTS, _REPORTED_IDS, current_ids)
    inserts: list[dict[str, Any]] = []
    dressed: list[tuple[Jsonb, int]] = []
    updates: list[dict[str, Any]] = []
    to_live: list[int] = []
    to_hide: list[int] = []
    for exercise in exercises:
        columns = {**_exercise_columns(exercise, families), "lang": langs[exercise.theme_id]}
        row = current.get(exercise.key)
        if row is None:
            inserts.append({**columns, "key": exercise.key})
            continue
        only_dresses = _only_dresses(row, columns)
        if only_dresses or all(row[name] == value for name, value in columns.items()):
            if only_dresses:  # what one that was sent asked is the same
                dressed.append((Jsonb(columns["body"]), row["id"]))
            if exercise.theme_id in retired_before and row["id"] not in reported:
                to_live.append(row["id"])  # its theme returns, and the stock it had returns with it
        elif row["id"] not in sent:
            updates.append({**columns, "id": row["id"]})
        else:
            to_hide.append(row["id"])
            inserts.append({**columns, "key": f"{exercise.key}{VERSION_MARK}{version}"})
    await conn.execute("update coach.exercise set status = 'hidden' where id = any(%s::bigint[])", (to_hide,))
    await conn.execute("update coach.exercise set status = 'live' where id = any(%s::bigint[])", (to_live,))
    async with conn.cursor() as cur:
        await cur.executemany("update coach.exercise set body = %s where id = %s", dressed)
        await cur.executemany(_UPDATE_EXERCISE, [{**update, "body": Jsonb(update["body"])} for update in updates])
        await cur.executemany(_INSERT_EXERCISE, [{**insert, "body": Jsonb(insert["body"])} for insert in inserts])
    await conn.execute(
        "update coach.exercise set status = 'hidden'"
        " where status = 'live' and origin = 'load' and split_part(key, '~', 1) <> all(%s::text[])",
        ([exercise.key for exercise in exercises],),
    )


async def _named_ids(conn: Conn, exists: str, query: str, ids: list[int]) -> set[int]:
    """The ids among ``ids`` that rows of a table name, or none while the table does not exist yet."""
    if not (await _rows(conn, exists))[0]["present"]:
        return set()
    return {row["exercise_id"] for row in await _rows(conn, query, (ids,))}


async def _snapshot_if_changed(conn: Conn, tmap: ThemeMap, map_version: int, now: datetime) -> int:
    """The map version after this load: raised, with a snapshot of the new map, when the map differs from the newest
    snapshot or there is none."""
    themes = [
        {
            "id": theme.id,
            "level": int(theme.level),
            "order": theme.order,
            "prerequisites": list(theme.prerequisites),
            "risk": theme.risk.value,
            "tags": sorted(theme.tags),
        }
        for theme in sorted(tmap.themes.values(), key=lambda theme: theme.id)
    ]
    families = {tag: tmap.families[tag] for theme in tmap.themes.values() for tag in theme.tags}
    newest = await _rows(conn, "select themes, families from coach.map_snapshot order by map_version desc limit 1")
    if newest and (newest[0]["themes"], newest[0]["families"]) == (themes, families):
        return map_version
    await conn.execute(
        "insert into coach.map_snapshot (map_version, themes, families, at) values (%s, %s, %s, %s)",
        (map_version + 1, Jsonb(themes), Jsonb(families), now),
    )
    return map_version + 1


def _exercise_columns(exercise: Exercise, families: Mapping[str, str]) -> dict[str, Any]:
    """The stored columns of an exercise that a load compares, as they come back from the database."""
    tags = sorted({option.tag for option in exercise.options if not option.right and option.tag is not None})
    return {
        "theme_id": exercise.theme_id,
        "kind": exercise.kind.value,
        "interest": exercise.interest,
        "contrast": exercise.contrast,
        "tags": tags,
        "families": sorted({families[tag] for tag in tags if tag in families}),
        "body": {
            "sentence": exercise.sentence,
            "full_sentence": exercise.full_sentence,
            "options": [_option_json(option) for option in exercise.options],
            "translation_ru": exercise.translation_ru,
            "gloss": exercise.gloss,
            "term_en": exercise.term_en,
            **_given(reading=exercise.reading, full_reading=exercise.full_reading),
            **({"tiles": list(exercise.tiles), "also": list(exercise.also)} if exercise.tiles else {}),
            **_given(audio=exercise.audio, asked=exercise.asked),
        },
    }


def _theme_info(row: Mapping[str, Any], tags: list[str]) -> ThemeInfo:
    retired = row["retired"]
    theme = Theme(
        row["id"],
        Level(row["level"]),
        0 if retired else row["ord"],
        tuple(row["prerequisites"]),
        Risk(row["risk"]),
        () if retired else tuple(sorted(tags)),
    )
    doubts = tuple(Doubt(data["item"], data["where"], data["why"]) for data in row["doubts"] or ())
    return ThemeInfo(
        theme, row["title_ru"], row["title_en"], _card(row["rule_card_ru"]), retired, _notes(row), doubts, row["lang"]
    )


def _notes(row: Mapping[str, Any]) -> WriterNotes | None:
    """The theme's writer notes as ``coach.store.notes`` stores them, or None while it has none. A mistake stored before
    mistakes had slots is in ``MAIN_SLOT``."""
    data = row["notes"]
    if data is None:
        return None
    mistakes = tuple(
        Mistake(
            m["tag"], m["what_ru"], m["what_en"], m["wrong"], m["right"], m["from_russian"], m.get("slot") or MAIN_SLOT
        )
        for m in data["mistakes"]
    )
    contrast = tuple(Contrast(c["form"], c["tag"]) for c in data["contrast"])
    return WriterNotes(ThemeType(data["type"]), data["tests"], mistakes, contrast, tuple(data["both_fine"]))


def _card_fault(card: RuleCard) -> str:
    """What makes ``card`` one the store refuses, or "" for a card in shape."""
    fewest, most = CARD_EXAMPLES
    if not card.summary.strip():
        return "has an empty summary"
    if not fewest <= len(card.examples) <= most:
        return f"has {len(card.examples)} examples, not {fewest} to {most}"
    odd = [e for e in card.examples if e.count("*") % 2]
    if odd:
        return f"has an example with an odd number of asterisks: {odd[0]!r}"
    size = len(card.summary) + len(card.pattern or "") + sum(len(e) for e in card.examples) + len(card.trap or "")
    if size > MAX_CARD:
        return f"holds {size} characters, more than {MAX_CARD}"
    return ""


def _card_json(card: RuleCard) -> dict[str, Any]:
    return {"summary": card.summary, "pattern": card.pattern, "examples": list(card.examples), "trap": card.trap}


def _card(data: Mapping[str, Any]) -> RuleCard:
    return RuleCard(data["summary"], data["pattern"], tuple(data["examples"]), data["trap"])


def _option_json(option: Option) -> dict[str, Any]:
    return {
        "text": option.text,
        "right": option.right,
        "tag": option.tag,
        "why_ru": option.why_ru,
        "why_en": option.why_en,
        **_given(reading=option.reading),
    }


def _given(**readings: str | None) -> dict[str, str]:
    """The readings that are there: a body without one has no key for it, so the bodies stored before there were
    readings are still the same, and a load of them changes nothing."""
    return {name: reading for name, reading in readings.items() if reading is not None}


def _option(data: Mapping[str, Any]) -> Option:
    return Option(data["text"], data["right"], data["tag"], data["why_ru"], data["why_en"], data.get("reading"))


async def _rows(
    conn: Conn, query: str, params: Sequence[Any] | Mapping[str, Any] | None = None
) -> list[dict[str, Any]]:
    return await (await conn.execute(query, params)).fetchall()
