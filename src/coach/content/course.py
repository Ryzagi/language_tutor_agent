"""The course pack: every theme of the written map, the fixture's 26 and the 211 new themes of A0 to C2, with its place
in the map and its writer's notes, read from ``course_data/`` relative to this module, as ``demo_data`` is read.

``course_data/`` holds a JSON file a level (B2 to C2 together), each ``{"themes": [...]}`` in map order, built once
from the founder's sources by ``docs/superpowers/content/tools/build_course_data.py``. A theme gives its ``id``,
``level``, ``order``, ``prerequisites`` (themes of the pack) and ``type``, and its ``notes`` in the shape of a notes
file (``coach.content.notes_load``): each mistake with its ``family`` and the ``owner`` its writer named. A new theme
also gives its ``title_ru``, ``title_en``, ``risk`` and ``rule_card``; the 26 keep theirs in ``fixture.py``, the one
place their cards are corrected. One of the 26 may give ``owners_later``: a tag its notes name as owned by a live theme
for now, and the theme that owns it once that theme is live. A theme may give ``cautions``, lines for the writers of
its exercises, which only this module's command shows.

A theme is live when it is one of the fixture's 26, or when it is on the pack's list of new themes gone live,
``course_data/live.json`` (``{"live": [...]}``), kept by hand: a theme goes on it, in a commit of its own series, once
the demo pack holds its first ``LIVE_STOCK`` exercises, and never comes off. The live themes make the map the bot
teaches:

- a live theme's prerequisites are its own, each one that is not live replaced by its live prerequisites,
  transitively, and then each one another of them already reaches through live prerequisites left out;
- a tag's true owner is the one theme its writers name, or the one ``owners_later`` names; its effective owner is its
  true owner while that theme is live, else the lowest live theme (level, then order) whose notes name the tag;
- a live theme's tags are the fixture's tags it has and every tag it effectively owns, each of the family its notes
give.

``python -m coach.content.course THEME_ID`` prints a theme's entry as JSON, for the writers of its exercises;
``python -m coach.content.course --order`` prints every theme in map order (id, level, order, live or not-live, and the
exercises the demo pack holds of it)."""

import argparse
import json
import sys
from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from types import MappingProxyType
from typing import Any

from coach.content.fixture import fixture_themes
from coach.content.model import MAIN_SLOT, Contrast, Mistake, RuleCard, ThemeInfo, ThemeType, WriterNotes
from coach.engine.levels import Level
from coach.engine.themes import Risk, Theme

DATA = Path(__file__).resolve().with_name("course_data")
LIVE_FILE = DATA / "live.json"  # the new themes gone live, in the order they went live
LIVE_STOCK = 24  # the exercises of a new theme the demo pack holds before the theme goes on the list of LIVE_FILE
_LEVELS = {level.label: level for level in Level}


class CourseError(ValueError):
    """A live set or pack data the course cannot make a map of; the message names the theme or the tag."""


@dataclass(frozen=True)
class Card:
    """A new theme's titles, risk and rule card."""

    title_ru: str
    title_en: str
    risk: Risk
    rule_card_ru: RuleCard


@dataclass(frozen=True)
class CourseTheme:
    id: str
    level: Level
    order: int
    prerequisites: tuple[str, ...]  # themes of the pack, as the map gives them
    notes: WriterNotes
    families: Mapping[str, str]  # each mistake's tag -> its family
    owners: Mapping[str, str]  # each mistake's tag -> the theme its writer named as the tag's owner
    owners_later: Mapping[str, str]  # one of the 26: tag -> the theme that owns it once that theme is live
    card: Card | None  # a new theme's; None for the fixture's 26


@cache
def _entries() -> tuple[Mapping[str, Any], ...]:
    """The pack's raw entries in map order."""
    paths = [path for path in sorted(DATA.glob("*.json")) if path.name != LIVE_FILE.name]
    entries = [entry for path in paths for entry in _read(path)["themes"]]
    return tuple(sorted(entries, key=lambda entry: (_LEVELS[entry["level"]], entry["order"])))


def _entry(theme_id: str) -> Mapping[str, Any]:
    """The raw entry of ``theme_id``; raises KeyError for a theme the pack does not hold."""
    for entry in _entries():
        if entry["id"] == theme_id:
            return entry
    raise KeyError(theme_id)


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


@cache
def course_themes() -> tuple[CourseTheme, ...]:
    """Every theme of the pack in map order: by level, then order."""
    return tuple(read_theme(entry) for entry in _entries())


@cache
def _by_id() -> Mapping[str, CourseTheme]:
    return MappingProxyType({theme.id: theme for theme in course_themes()})


def owner_claims() -> dict[str, set[str]]:
    """Each tag the notes name -> the themes its writers name as its true owner: a mistake's owner, or, for a mistake
    of one of the 26 whose tag its ``owners_later`` names, the theme named there. One theme for every tag."""
    claims: dict[str, set[str]] = defaultdict(set)
    for theme in course_themes():
        for tag, owner in theme.owners.items():
            claims[tag].add(theme.owners_later.get(tag, owner))
    return dict(claims)


@cache
def _true_owners() -> Mapping[str, str]:
    owners = {}
    for tag, claimed in owner_claims().items():
        if len(claimed) != 1:
            raise CourseError(f"tag {tag!r} has two true owners: {sorted(claimed)}")
        owners[tag] = next(iter(claimed))
    return MappingProxyType(owners)


def true_owners() -> dict[str, str]:
    """Each tag the notes name -> its true owner, the theme that owns it once live; raises ``CourseError`` for a tag
    whose writers name two."""
    return dict(_true_owners())


def gone_live() -> tuple[str, ...]:
    """The new themes gone live, as the pack lists them in ``LIVE_FILE``, in the order they went live."""
    return tuple(_read(LIVE_FILE)["live"])


def live_ids() -> frozenset[str]:
    """The live themes: the fixture's 26 and the new themes gone live. Raises ``CourseError`` for a listed theme that
    is not a new theme of the pack, or one listed twice."""
    listed = gone_live()
    wrong = [t for t in listed if t not in _by_id() or _by_id()[t].card is None or listed.count(t) > 1]
    if wrong:
        raise CourseError(f"{LIVE_FILE.name} lists {wrong}, which are not new themes of the course listed once")
    return frozenset(theme.id for theme in course_themes() if theme.card is None or theme.id in listed)


def effective_owners(live: Collection[str]) -> dict[str, str]:
    """Each tag a live theme's notes name -> its effective owner: its true owner while that theme is live, else the
    lowest live theme, by level then order, whose notes name it."""
    _check_live(live)
    owners = _true_owners()
    return owners_while_live(course_themes(), owners, live)


def owners_while_live(
    themes: Iterable[CourseTheme], owners: Mapping[str, str], live: Collection[str]
) -> dict[str, str]:
    """Each tag the notes of a live theme of ``themes`` name -> its owner while only ``live`` themes are taught, from
    its true one in ``owners``. ``themes`` come in map order, so the first live theme naming a tag is the lowest."""
    effective: dict[str, str] = {}
    for theme in themes:
        if theme.id in live:
            for tag in theme.owners:
                effective.setdefault(tag, owners[tag] if owners[tag] in live else theme.id)
    return effective


def live_themes(live: Collection[str]) -> tuple[list[ThemeInfo], dict[str, str]]:
    """The live themes in map order, with the families of their tags. A theme takes its level and order from the pack,
    and its prerequisites as ``live_prerequisites`` gives them; one of the 26 its titles, risk and rule card from the
    fixture, a new one from the pack; and its tags are its fixture tags and every tag it effectively owns, sorted.
    Raises ``CourseError`` for a live set without every one of the 26 or with a theme the pack does not hold."""
    effective = effective_owners(live)
    fixture, fixture_families = fixture_themes()
    by_fixture = {info.theme.id: info for info in fixture}
    owned: dict[str, set[str]] = defaultdict(set)
    for tag, owner in effective.items():
        owned[owner].add(tag)
    families = {tag: family for theme in course_themes() for tag, family in theme.families.items()}
    prerequisites_of = live_prerequisites({theme.id: theme.prerequisites for theme in course_themes()}, live)
    infos = []
    for theme in course_themes():
        if theme.id not in live:
            continue
        info = by_fixture.get(theme.id)
        tags = tuple(sorted(owned[theme.id] | set(info.theme.tags if info else ())))
        if theme.card is None:
            assert info is not None
            risk, title_ru, title_en, card = info.theme.risk, info.title_ru, info.title_en, info.rule_card_ru
        else:
            risk, title_ru, title_en = theme.card.risk, theme.card.title_ru, theme.card.title_en
            card = theme.card.rule_card_ru
        prerequisites = prerequisites_of[theme.id]
        infos.append(
            ThemeInfo(Theme(theme.id, theme.level, theme.order, prerequisites, risk, tags), title_ru, title_en, card)
        )
    tag_families = {**families, **fixture_families}
    return infos, {tag: tag_families[tag] for info in infos for tag in info.theme.tags}


def notes_entries(live: Collection[str]) -> list[dict[str, Any]]:
    """The notes of the live themes in map order, as entries of a notes file (``coach.content.notes_load``): each
    mistake's owner its effective owner."""
    effective = effective_owners(live)
    entries = []
    for entry in _entries():
        if entry["id"] in live:
            notes = entry["notes"]
            mistakes = [{**mistake, "owner": effective[mistake["tag"]]} for mistake in notes["mistakes"]]
            entries.append({"id": entry["id"], "type": entry["type"], "notes": {**notes, "mistakes": mistakes}})
    return entries


def _check_live(live: Collection[str]) -> None:
    missing = sorted(theme.id for theme in course_themes() if theme.card is None and theme.id not in live)
    unknown = sorted(set(live) - set(_by_id()))
    if missing or unknown:
        raise CourseError(f"a live set needs every one of the 26 and only themes of the course: {missing} {unknown}")


def live_prerequisites(given: Mapping[str, tuple[str, ...]], live: Collection[str]) -> dict[str, tuple[str, ...]]:
    """Each live theme's prerequisites, from those every theme of a course is ``given``: closed over the themes that are
    not live, without one another of them already reaches through live prerequisites: a stuck learner gets an urgent
    check on each prerequisite of his theme."""
    closed = {theme_id: _closed(own, given, live) for theme_id, own in given.items() if theme_id in live}
    reached: dict[str, set[str]] = {}

    def reach(theme_id: str) -> set[str]:
        """Every live theme ``theme_id`` reaches through live prerequisites, itself left out."""
        if theme_id not in reached:
            reached[theme_id] = set()
            for prerequisite in closed[theme_id]:
                reached[theme_id] |= {prerequisite, *reach(prerequisite)}
        return reached[theme_id]

    return {
        theme_id: tuple(p for p in own if not any(p in reach(q) for q in own if q != p))
        for theme_id, own in closed.items()
    }


def _closed(
    prerequisites: tuple[str, ...], given: Mapping[str, tuple[str, ...]], live: Collection[str]
) -> tuple[str, ...]:
    """``prerequisites`` with each that is not live replaced by its own live prerequisites, transitively."""
    found: list[str] = []
    seen: set[str] = set()
    waiting = list(prerequisites)
    while waiting:
        theme_id = waiting.pop(0)
        if theme_id in seen:
            continue
        seen.add(theme_id)
        if theme_id in live:
            found.append(theme_id)
        else:
            waiting[:0] = given[theme_id]
    return tuple(found)


def read_theme(entry: Mapping[str, Any]) -> CourseTheme:
    """A theme of a course from its entry in a course file."""
    notes = entry["notes"]
    mistakes = notes["mistakes"]
    card = None
    if "rule_card" in entry:
        data = entry["rule_card"]
        card = Card(
            entry["title_ru"],
            entry["title_en"],
            Risk(entry["risk"]),
            RuleCard(data["summary"], data["pattern"], tuple(data["examples"]), data["trap"]),
        )
    return CourseTheme(
        entry["id"],
        _LEVELS[entry["level"]],
        entry["order"],
        tuple(entry["prerequisites"]),
        WriterNotes(
            ThemeType(entry["type"]),
            notes["tests"],
            tuple(
                Mistake(
                    m["tag"],
                    m["what_ru"],
                    m["what_en"],
                    m["wrong"],
                    m["right"],
                    m["from_russian"],
                    m.get("slot") or MAIN_SLOT,
                )
                for m in mistakes
            ),
            tuple(Contrast(c["form"], c["tag"]) for c in notes["contrast"]),
            tuple(notes["both_fine"]),
        ),
        MappingProxyType({m["tag"]: m["family"] for m in mistakes}),
        MappingProxyType({m["tag"]: m["owner"] for m in mistakes}),
        MappingProxyType(dict(entry.get("owners_later", {}))),
        card,
    )


def main(argv: list[str]) -> int:
    """The command of the module's docstring; 1 for a theme the course does not hold."""
    from coach.content.demo import demo_counts, demo_themes  # demo builds on this module

    parser = argparse.ArgumentParser(prog="python -m coach.content.course", description="Show the course pack.")
    shown = parser.add_mutually_exclusive_group(required=True)
    shown.add_argument("theme", nargs="?", help="a theme's id: print its entry as JSON")
    shown.add_argument("--order", action="store_true", help="print every theme in map order, live or not")
    args = parser.parse_args(argv)
    counts = demo_counts()
    live = live_ids()
    if args.order:
        for theme in course_themes():
            mark = "live" if theme.id in live else "not-live"
            print(f"{theme.id} {theme.level.label} {theme.order} {mark} {counts.get(theme.id, 0)} exercises")
        return 0
    try:
        entry = _entry(args.theme)
    except KeyError:
        print(f"the course holds no theme {args.theme!r}", file=sys.stderr)
        return 1
    shown_entry = {
        **entry,
        "live": entry["id"] in live,
        "exercises": counts.get(entry["id"], 0),
        "cautions": list(entry.get("cautions", [])),
    }
    if "rule_card" not in entry:  # one of the 26: its titles, risk and card as the demo pack shows them
        info = {info.theme.id: info for info in demo_themes()[0]}[entry["id"]]
        card = info.rule_card_ru
        shown_entry |= {
            "title_ru": info.title_ru,
            "title_en": info.title_en,
            "risk": info.theme.risk.value,
            "rule_card": {
                "summary": card.summary,
                "pattern": card.pattern,
                "examples": list(card.examples),
                "trap": card.trap,
            },
        }
    print(json.dumps(shown_entry, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
