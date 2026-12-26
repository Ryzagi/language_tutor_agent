"""The packs: the courses of every language but English, each read from a folder of its own, ``packs/<lang>/``, beside
this module.

``course/<level>.json`` holds the themes of a level (``{"themes": [...]}``) in map order, each entry in the shape of a
new theme of the English course (``coach.content.course``); their ``order`` counts 1, 2, 3 through the whole pack.
``course/live.json`` (``{"live": [...]}``) lists the themes gone live: a theme joins it once the pack holds its first
``LIVE_STOCK`` exercises. ``stock/<name>.json`` (``{"exercises": [...], "placement": [...]}``) holds the exercises and
the placement questions, read in the order of the files' names without ``.json`` (``in_order``), so that ``a0-2`` comes
after ``a0``: an exercise's key is ``demo-<theme id>-<nn>``, counted from 01 within its theme in that order, and a
placement question's ``pl-<theme id>-<k>``, the third held back. More exercises of a theme go after those it has, in the
same file or in one whose name sorts after it: a load refuses to give a stored exercise another key. A Chinese text
comes with its ``reading``, the pinyin.

The live themes of a pack make its map by the rules of the English one: a prerequisite that is not live is replaced by
its own live prerequisites, and a tag whose owner is not live belongs to the lowest live theme that names it. What waits
for a theme to go live stays in the files. The orders are stored in the language's own range (``languages``), and every
theme id and tag begins with the language's code, so no two courses meet in the one map they share.

A pack is read afresh at every call; ``PACKS`` is the folder of the packs, which a test points at its own. A language
without a folder, or without a live theme, is not taught.

``python -m coach.content.packs THEME_ID`` prints a theme's entry as JSON, for the writers of its exercises;
``--order LANG`` prints a pack's themes in map order (id, level, order, live or not-live, and the exercises the pack
holds of it); ``--check LANG`` reports every fault of a pack, and ``--check FILE`` those of one stock file, wherever it
lies (``coach.content.pack_checks``)."""

import argparse
import json
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any

from coach.content.course import CourseTheme, live_prerequisites, owners_while_live, read_theme
from coach.content.fixture import PLACEMENT_PER_THEME
from coach.content.languages import ENGLISH, LANGUAGES
from coach.content.model import Exercise, ExerciseKind, Option, PlacementQuestion, ThemeInfo
from coach.content.recordings import with_recordings
from coach.content.tiles import with_tiles
from coach.engine.placement import PlacementItem
from coach.engine.themes import Theme

PACKS = Path(__file__).resolve().with_name("packs")
LIVE_NAME = "live.json"


class PackError(ValueError):
    """A pack that cannot be read or is refused; the message names the file, the theme or the exercise."""


@dataclass(frozen=True)
class Pack:
    """A pack's files as they are written, nothing in them checked yet."""

    lang: str
    course: Mapping[str, tuple[Any, ...]]  # course file name -> its entries, in the order of the names
    live: tuple[Any, ...]  # the themes gone live, in the order they went live
    stock: Mapping[str, Mapping[str, Any]]  # stock file name -> {"exercises": [...], "placement": [...]}

    @property
    def entries(self) -> tuple[Any, ...]:
        """The entries of the course's themes, file after file: A0 first."""
        return tuple(entry for entries in self.course.values() for entry in entries)

    def items(self, part: str) -> tuple[Any, ...]:
        """The items of ``part``, "exercises" or "placement", of the stock files in the order of their names."""
        return tuple(item for data in self.stock.values() for item in data[part])

    def counts(self) -> Counter[str]:
        """How many exercises the pack holds of each theme."""
        return Counter(item["theme"] for item in self.items("exercises"))


@dataclass(frozen=True)
class PackContent:
    """What a pack gives the store: its live themes, the families of their tags, and what is asked on them."""

    themes: list[ThemeInfo]
    families: dict[str, str]
    exercises: list[Exercise]
    placement: list[PlacementQuestion]


def pack_languages() -> tuple[str, ...]:
    """The languages with a pack, by code. Raises ``PackError`` for a folder of no language the coach knows."""
    if not PACKS.is_dir():
        return ()
    found = sorted(path.name for path in PACKS.iterdir() if path.is_dir() and not path.name.startswith(("_", ".")))
    for name in found:
        if name not in LANGUAGES or name == ENGLISH:
            raise PackError(f"{PACKS / name}: no language of a pack is called {name!r}")
    return tuple(found)


def read_pack(lang: str) -> Pack:
    """The pack of ``lang`` as its files hold it. Raises ``PackError`` for a file that is not JSON of its shape, or a
    language without a pack."""
    folder = PACKS / lang
    if lang not in pack_languages():
        raise PackError(f"{folder}: there is no pack of {lang!r}")
    course_files = sorted(path for path in (folder / "course").glob("*.json") if path.name != LIVE_NAME)
    live = folder / "course" / LIVE_NAME
    return Pack(
        lang,
        MappingProxyType({path.name: tuple(_read(path, ("themes",))["themes"]) for path in course_files}),
        tuple(_read(live, ("live",))["live"]) if live.exists() else (),
        MappingProxyType(in_order({path.name: read_stock(path) for path in (folder / "stock").glob("*.json")})),
    )


def in_order(stock: Mapping[str, Mapping[str, Any]]) -> dict[str, Mapping[str, Any]]:
    """The stock files by name, in the order their exercises are numbered in: that of the names without the extension,
    for with it ``a0-2.json`` would come before ``a0.json``."""
    return {name: stock[name] for name in sorted(stock, key=lambda name: (Path(name).stem, name))}


def read_stock(path: Path) -> Mapping[str, Any]:
    """A stock file: its exercises and its placement questions."""
    return _read(path, ("exercises", "placement"))


def _read(path: Path, lists: Sequence[str]) -> Mapping[str, Any]:
    """The JSON object of ``path``, holding a list under each name of ``lists`` and nothing else."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise PackError(f"{path}: {error}") from None
    if not isinstance(data, dict) or set(data) != set(lists) or not all(isinstance(data[name], list) for name in lists):
        raise PackError(f"{path}: it is not an object of the lists {', '.join(lists)}")
    return data


def pack_themes(pack: Pack) -> tuple[CourseTheme, ...]:
    """The themes of ``pack``, live or not, in map order."""
    themes = [read_theme(entry) for entry in pack.entries]
    return tuple(sorted(themes, key=lambda theme: (theme.level, theme.order)))


def pack_content(pack: Pack) -> PackContent:
    """The content of ``pack`` for the store: its live themes, and the exercises and placement questions on them. The
    pack must keep the rules of ``pack_checks.course_faults``. Raises ``PackError`` for an exercise or a question that
    is not in shape."""
    themes, families = _live_themes(pack)
    levels = {info.theme.id: info.theme.level for info in themes}
    exercises = []
    counts: Counter[str] = Counter()
    for item in pack.items("exercises"):
        try:
            theme_id = item["theme"]
            counts[theme_id] += 1
            if theme_id in levels:
                exercises.append(_exercise(item, f"demo-{theme_id}-{counts[theme_id]:02d}"))
        except (KeyError, TypeError, ValueError) as error:
            raise PackError(f"an exercise of the pack {pack.lang!r} is not in shape: {error!r} in {item!r}") from None
    placement = []
    asked: Counter[str] = Counter()
    for item in pack.items("placement"):
        try:
            theme_id = item["theme"]
            asked[theme_id] += 1
            if theme_id in levels:
                k = asked[theme_id]
                placement.append(
                    PlacementQuestion(
                        PlacementItem(f"pl-{theme_id}-{k}", theme_id, levels[theme_id]),
                        item["sentence"],
                        _options(item["options"]),
                        k == PLACEMENT_PER_THEME,
                        item.get("reading"),
                    )
                )
        except (KeyError, TypeError, ValueError) as error:
            raise PackError(f"a question of the pack {pack.lang!r} is not in shape: {error!r} in {item!r}") from None
    return PackContent(themes, families, with_recordings(with_tiles(exercises, pack.lang), pack.lang), placement)


def _live_themes(pack: Pack) -> tuple[list[ThemeInfo], dict[str, str]]:
    """The live themes of ``pack`` in map order, as the store holds them, and the family of each of their tags."""
    themes = pack_themes(pack)
    live = frozenset(pack.live)
    base = LANGUAGES[pack.lang].order_base
    owners = owners_while_live(themes, {tag: owner for theme in themes for tag, owner in theme.owners.items()}, live)
    families = {tag: family for theme in themes for tag, family in theme.families.items() if tag in owners}
    prerequisites = live_prerequisites({theme.id: theme.prerequisites for theme in themes}, live)
    infos = []
    for theme in themes:
        if theme.id not in live:
            continue
        assert theme.card is not None  # course_faults refuses an entry without one
        tags = tuple(sorted(tag for tag, owner in owners.items() if owner == theme.id))
        infos.append(
            ThemeInfo(
                Theme(theme.id, theme.level, base + theme.order, prerequisites[theme.id], theme.card.risk, tags),
                theme.card.title_ru,
                theme.card.title_en,
                theme.card.rule_card_ru,
                lang=pack.lang,
            )
        )
    return infos, families


def _exercise(item: Mapping[str, Any], key: str) -> Exercise:
    """The exercise of ``item``. It has no English term: that is the form's name in the language he learns, shown beside
    a Russian title, which only the English course has."""
    return Exercise(
        0,
        key,
        item["theme"],
        ExerciseKind(item["kind"]),
        item["interest"],
        item["contrast"],
        item["sentence"],
        item["full"],
        _options(item["options"]),
        item["translation_ru"],
        item["gloss"],
        None,
        item.get("reading"),
        item.get("full_reading"),
    )


def _options(items: Sequence[Mapping[str, Any]]) -> tuple[Option, ...]:
    return tuple(Option(o["text"], o["right"], o["tag"], o["ru"], o["en"], o.get("reading")) for o in items)


def main(argv: list[str]) -> int:
    """The command of the module's docstring: 0; 1 for a fault found, a theme no pack holds or a pack that cannot be
    read."""
    parser = argparse.ArgumentParser(
        prog="python -m coach.content.packs", description="Show or check the pack of a language."
    )
    shown = parser.add_mutually_exclusive_group(required=True)
    shown.add_argument("theme", nargs="?", help="a theme's id: print its entry as JSON")
    shown.add_argument("--order", metavar="LANG", help="print the themes of a language in map order, live or not")
    shown.add_argument(
        "--check", metavar="LANG|FILE", help="report every fault of a language's pack or of a stock file"
    )
    args = parser.parse_args(argv)
    try:
        if args.check:
            return _check(args.check)
        if args.order:
            return _order(read_pack(args.order))
        return _show(args.theme)
    except ValueError as error:  # a PackError, also one of the module's copy that the checks import
        print(error, file=sys.stderr)
        return 1


def _order(pack: Pack) -> int:
    counts = pack.counts()
    for theme in pack_themes(pack):
        mark = "live" if theme.id in pack.live else "not-live"
        print(f"{theme.id} {theme.level.label} {theme.order} {mark} {counts[theme.id]} exercises")
    return 0


def _show(theme_id: str) -> int:
    for lang in pack_languages():
        pack = read_pack(lang)
        for entry in pack.entries:
            if entry["id"] == theme_id:
                shown = {
                    **entry,
                    "live": theme_id in pack.live,
                    "exercises": pack.counts()[theme_id],
                    "cautions": list(entry.get("cautions", [])),
                }
                print(json.dumps(shown, ensure_ascii=False, indent=1))
                return 0
    raise PackError(f"no pack holds a theme {theme_id!r}")


def _check(target: str) -> int:
    from coach.content.pack_checks import file_faults, pack_faults  # the checks build on this module

    faults = pack_faults(read_pack(target)) if target in LANGUAGES else file_faults(Path(target))
    for fault in faults:
        print(fault)
    print(f"{target}: {len(faults)} faults" if faults else f"{target}: no fault")
    return 1 if faults else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
