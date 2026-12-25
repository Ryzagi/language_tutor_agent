"""The mechanical rules of a pack (``coach.content.packs``): what a program can tell about its map, its exercises and
its placement questions without knowing the language. They find what the readers of the texts should not have to look
for, and every one of them is reported at once, so a writer mends a file in one go.

A pack with any fault is never loaded. ``course_faults`` holds the rules of the map. ``stock_faults`` holds those of
the exercises and questions, modelled on the rules of an English theme's first stock (``first_stock_faults`` of
``tests/shell/test_demo.py``) and on the free checks of the bot's own writer (``coach.pipeline.free_checks``), read for
another language than English. ``pack_faults`` is both; ``file_faults`` is what a writer runs on his own stock file,
which may lie anywhere: it is read as if it stood among the stock files of its pack, in place of one of its name."""

import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from types import MappingProxyType
from typing import Any

from coach.content.course import LIVE_STOCK, CourseTheme, read_theme
from coach.content.fixture import PLACEMENT_PER_THEME
from coach.content.languages import LANGUAGES, ORDERS
from coach.content.model import FAMILIES, INTERESTS, ExerciseKind, RuleCard, ThemeType
from coach.content.packs import Pack, PackError, in_order, pack_languages, read_pack, read_stock
from coach.engine.levels import Level
from coach.engine.themes import MapError, Risk, Theme, build_map
from coach.pipeline.candidate import GAP, normalise
from coach.pipeline.orders import KINDS_FOR
from coach.store.content import MAX_THEME_ID_BYTES, _card_fault
from coach.store.notes import MAX_TAG_CHARS, MISTAKES, SLOT_FEWEST, TAG_NAME

CHINESE = "zh"  # the course whose texts carry readings
FIRST_STOCK_INTERESTS: Mapping[str, int] = MappingProxyType(  # of a theme's first LIVE_STOCK exercises
    {
        "general": 12,
        "tech": 2,
        "medicine": 2,
        "interviews": 2,
        "chatting": 2,
        "marvel_rivals": 2,
        "lol": 1,
        "overwatch": 1,
    }
)
KIND_MOST = 12  # the exercises of one kind a first stock may hold
KINDS_FEWEST = 2  # the different kinds it holds at least
PLACE_MOST = 12  # the exercises of a first stock with the right option at one place: half of them
COVERAGE = 3  # the exercises of a first stock that offer each mistake of the notes, at least
CONTRASTS = 4  # its contrast exercises, when the notes hold a contrast entry

# The most characters of a text. "taught": in the taught language; "russian": a cue or an option in Russian.
WHY, TRANSLATION, GLOSS = 200, 200, 80
RUSSIAN = MappingProxyType({"sentence": 160, "option": 90})
LATIN_LIMITS = MappingProxyType({"sentence": 160, "button": 20, "option": 90})  # as in English
# A character takes the room of two letters and its pinyin that of about three more, on a line of its own: 40 characters
# are two lines of a phone and four of pinyin. An option on a button is 8 characters, which with its reading may already
# be listed under the sentence instead.
# Above A1 the readings stand behind a spoiler and the options are always listed, so one of a gap may be 12 there
# ("listed"); a placement question keeps to the button.
CHINESE_LIMITS = MappingProxyType({"sentence": 40, "button": 8, "listed": 12, "option": 30})
READING_LIMITS = MappingProxyType({"sentence": 160, "button": 32, "listed": 48, "option": 120})

GAP_KINDS = frozenset({ExerciseKind.FILL_GAP, ExerciseKind.PICK_WORD})
MEANING = " — "  # between a sentence and its meaning, and between a glossed word and its meaning
_LONG_DASHES = ("—", "–")
_CYRILLIC = re.compile("[Ѐ-ӿ]")
_LATIN = re.compile("[A-Za-zÀ-ɏ]")
_HAN = re.compile("[㐀-䶿一-鿿]")
_CHARACTERS = re.compile(r".*[㐀-䶿一-鿿]\S*", re.DOTALL)  # to the space after the last character, a name before it too
_UNDERSCORES = re.compile("_+")
_ANGLES = re.compile("[<>]")
_VOWELS = "aāáǎàeēéěèiīíǐìoōóǒòuūúǔùüǖǘǚǜ"
_TONE = re.compile("[āáǎàēéěèīíǐìōóǒòūúǔùǖǘǚǜńňǹ]", re.IGNORECASE)
_TONE_DIGIT = re.compile("[a-zü][1-5](?![0-9])")  # after a small letter: T1, MP3 and CS2 are names
_BREVE = re.compile("[ăĕĭŏŭ]", re.IGNORECASE)
_FULL_WIDTH = re.compile("[。，、？！：；“”（）《》…]")
_FULL_TO_LATIN = str.maketrans("。，、？！：；（）", ".,,?!:;()")
# The syllables 一 and 不 (see _same_reading). An n that no vowel follows belongs to the syllable: yīn, yīng.
_SPOKEN = ((re.compile(f"y[īíì](?!n(?![{_VOWELS}]))"), "yi"), (re.compile("b[úù]"), "bu"))
_WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)*")  # of pinyin: an apostrophe stands inside a word
_LETTERS = re.compile(r"[A-Za-zÀ-ɏ0-9]+(?:['’][A-Za-zÀ-ɏ0-9]+)*")  # the same among characters, which are letters too
# The words pinyin writes without a tone mark: the particles, the suffixes and measure word said in the neutral tone, the
# places after a noun (shang, li), and yi and bu between two halves of a verb (kàn yi kàn, qù bu qù).
TONELESS = frozenset(
    ("de", "le", "ma", "ne", "ba", "men", "ge", "a", "ya", "la", "zhe", "guo")
    + ("shang", "li", "bu", "yi", "me", "zi", "r")
)


@dataclass(frozen=True)
class Fault:
    where: str  # a file, a theme, or an exercise by its key and the start of its sentence
    rule: str
    detail: str

    def __str__(self) -> str:
        return f"{self.where}: {self.rule}: {self.detail}"


# The shapes of a pack's JSON: a type, a list of one shape, or an object of named shapes, each of which must be there
# and nothing else, but for those in ``Maybe``.
@dataclass(frozen=True)
class Maybe:
    """A field that may be left out."""

    shape: Any


_NULLABLE = (str, type(None))
_THEME = {
    "id": str,
    "level": str,
    "order": int,
    "prerequisites": [str],
    "type": str,
    "title_ru": str,
    "title_en": str,
    "risk": str,
    "rule_card": {"summary": str, "pattern": _NULLABLE, "examples": [str], "trap": _NULLABLE},
    "notes": {
        "tests": str,
        "mistakes": [
            {
                "tag": str,
                "family": str,
                "owner": str,
                "slot": Maybe(str),
                "what_ru": str,
                "what_en": str,
                "wrong": str,
                "right": str,
                "from_russian": _NULLABLE,
            }
        ],
        "contrast": [{"form": str, "tag": str}],
        "both_fine": [str],
    },
    "cautions": Maybe([str]),
}
_OPTION = {"text": str, "right": bool, "tag": _NULLABLE, "ru": str, "en": str}
_EXERCISE = {
    "theme": str,
    "kind": str,
    "interest": str,
    "contrast": bool,
    "sentence": str,
    "full": str,
    "options": [_OPTION],
    "translation_ru": _NULLABLE,
    "gloss": _NULLABLE,
}
_QUESTION = {"theme": str, "sentence": str, "options": [_OPTION]}
_READING = Maybe(_NULLABLE)  # whether it must be there is the rule "reading", which says it plainer


def _with_readings(shape: Mapping[str, Any]) -> dict[str, Any]:
    own = {"reading": _READING, **({"full_reading": _READING} if "full" in shape else {})}
    return {**shape, **own, "options": [{**_OPTION, "reading": _READING}]}


def shape_faults(value: Any, shape: Any, path: str = "") -> list[str]:
    """Where ``value`` is not of ``shape``, each as a line naming the field."""
    if isinstance(shape, Maybe):
        shape = shape.shape
    if isinstance(shape, Mapping):
        if not isinstance(value, dict):
            return [f"{path or 'it'} is not an object"]
        needed = {name for name, inner in shape.items() if not isinstance(inner, Maybe)}
        found = [f"{_at(path, name)} is missing" for name in sorted(needed - set(value))]
        found += [f"{_at(path, name)} is not a field" for name in sorted(set(value) - set(shape))]
        for name, inner in shape.items():
            if name in value:
                found += shape_faults(value[name], inner, _at(path, name))
        return found
    if isinstance(shape, list):
        if not isinstance(value, list):
            return [f"{path} is not a list"]
        return [line for n, item in enumerate(value) for line in shape_faults(item, shape[0], f"{path}[{n}]")]
    kinds = shape if isinstance(shape, tuple) else (shape,)
    if type(value) not in kinds:  # not isinstance: a bool is an int
        return [f"{path} is {type(value).__name__}, not {' or '.join(kind.__name__ for kind in kinds)}"]
    return []


def _at(path: str, name: str) -> str:
    return f"{path}.{name}" if path else name


def pack_faults(pack: Pack) -> list[Fault]:
    """Every fault of ``pack``; its exercises are judged only once its map is whole."""
    return course_faults(pack) or stock_faults(pack)


# The map


def course_faults(pack: Pack) -> list[Fault]:
    """The rules of the map ``pack`` breaks."""
    found: list[Fault] = []
    for name, entries in pack.course.items():
        for n, entry in enumerate(entries, 1):
            where = entry["id"] if isinstance(entry, dict) and isinstance(entry.get("id"), str) else f"{name} no. {n}"
            found += [Fault(where, "shape", line) for line in shape_faults(entry, _THEME)]
    found += [Fault("live.json", "shape", f"{t!r} is not a theme's id") for t in pack.live if not isinstance(t, str)]
    if found:
        return found  # nothing below can be asked of an entry without its fields
    for name, entries in pack.course.items():
        for entry in entries:
            found += _entry_faults(pack.lang, name, entry)
    found += _whole_faults(pack)
    return found


def _entry_faults(lang: str, file_name: str, entry: Mapping[str, Any]) -> list[Fault]:
    """The rules one theme's entry breaks by itself."""
    theme_id, level, notes = entry["id"], entry["level"], entry["notes"]
    found: list[tuple[str, str]] = []
    if level not in {known.label for known in Level}:
        found.append(("level", f"{level!r} is no level"))
    if f"{level.lower()}.json" != file_name:
        found.append(("level", f"a theme of {level} stands in {file_name}"))
    if not theme_id.startswith(f"{lang}-{level.lower()}-") or not TAG_NAME.fullmatch(theme_id):
        found.append(("id", f"it is not {lang}-{level.lower()}- and lowercase words and digits joined by hyphens"))
    if len(theme_id.encode()) > MAX_THEME_ID_BYTES:
        found.append(("id", f"it is longer than {MAX_THEME_ID_BYTES} bytes"))
    if entry["type"] not in set(ThemeType):
        found.append(("type", f"{entry['type']!r} is none of {', '.join(ThemeType)}"))
    if entry["risk"] not in set(Risk):
        found.append(("risk", f"{entry['risk']!r} is none of {', '.join(Risk)}"))
    if not entry["title_ru"].strip() or not entry["title_en"].strip():
        found.append(("title", "a title is empty"))
    found += _card_faults(lang, entry["rule_card"])
    mistakes = notes["mistakes"]
    fewest, most = MISTAKES
    if not fewest <= len(mistakes) <= most:
        found.append(("mistakes", f"the notes hold {len(mistakes)}, not {fewest} to {most}"))
    tags = [m["tag"] for m in mistakes]
    found += [("tag", f"{tag} is on {n} mistakes") for tag, n in Counter(tags).items() if n > 1]
    for m in mistakes:
        tag = m["tag"]
        if not tag.startswith(f"{lang}-") or not TAG_NAME.fullmatch(tag) or len(tag) > MAX_TAG_CHARS:
            found.append(
                ("tag", f"{tag!r} is not {lang}- and lowercase words joined by hyphens, at most {MAX_TAG_CHARS} long")
            )
        if m["family"] not in (*FAMILIES, *LANGUAGES[lang].families):
            found.append(
                ("family", f"{tag}: {m['family']!r} is no family of FAMILIES (coach.content.model) or of the language")
            )
        slot = m.get("slot") or "main"
        if not TAG_NAME.fullmatch(slot) or len(slot) > MAX_TAG_CHARS:
            found.append(("slot", f"{tag}: {slot!r} is not lowercase words joined by hyphens"))
    if mistakes and max(Counter(m.get("slot") or "main" for m in mistakes).values()) < SLOT_FEWEST:
        found.append(("slot", f"no slot holds {SLOT_FEWEST} mistakes an exercise could offer together"))
    tied = Counter(c["tag"] for c in notes["contrast"])
    for c in notes["contrast"]:
        if not c["form"].strip() or c["tag"] not in tags:
            found.append(("contrast", f"{c['form']!r} is not tied to a mistake of the notes: {c['tag']!r}"))
    found += [("contrast", f"{n} entries are tied to {tag}") for tag, n in tied.items() if n > 1]
    english = [
        entry["title_en"],
        notes["tests"],
        *(m["what_en"] for m in mistakes),
        *(c["form"] for c in notes["contrast"]),
    ]
    if lang != CHINESE:  # Chinese has a dash of its own
        english += [text for m in mistakes for text in (m["wrong"], m["right"])]
    found += [("dash", f"a long dash in {text!r}") for text in english if _long_dash(text)]
    return [Fault(theme_id, rule, detail) for rule, detail in found]


def _card_faults(lang: str, data: Mapping[str, Any]) -> list[tuple[str, str]]:
    fault = _card_fault(RuleCard(data["summary"], data["pattern"], tuple(data["examples"]), data["trap"]))
    found = [("card", f"the rule card {fault}")] if fault else []
    if not any("*" in example for example in data["examples"]):
        found.append(("card", "no example of the rule card marks the form with *asterisks*"))
    for example in data["examples"] if lang == CHINESE else ():
        pinyin = _FULL_WIDTH.sub("", _HAN.sub("", example.partition(MEANING)[0]))
        if not _HAN.search(example) or not _TONE.search(pinyin):
            found.append(("card", f"an example is the characters, then the pinyin, then the meaning: {example!r}"))
        elif fault := _after_characters_fault(example.partition(MEANING)[0].replace("*", "")):
            found.append(("card", f"the pinyin of an example {fault}: {example!r}"))
    return found


def _whole_faults(pack: Pack) -> list[Fault]:
    """The rules the themes of ``pack`` break together."""
    found: list[Fault] = []
    entries = pack.entries
    ids = [entry["id"] for entry in entries]
    by_id = {entry["id"]: entry for entry in entries}
    found += [Fault(theme_id, "id", f"{n} themes have it") for theme_id, n in Counter(ids).items() if n > 1]
    if [entry["order"] for entry in entries] != list(range(1, len(entries) + 1)):
        wrong = next(e for n, e in enumerate(entries, 1) if e["order"] != n)
        place = [e["id"] for e in entries].index(wrong["id"]) + 1
        found.append(Fault(wrong["id"], "order", f"it is number {place} of the pack, and its order {wrong['order']}"))
    if len(entries) >= ORDERS:
        found.append(Fault(pack.lang, "order", f"{len(entries)} themes: a language has room for {ORDERS - 1}"))
    levels = {level.label: level for level in Level}
    rank = {entry["id"]: levels.get(entry["level"], Level.A0) for entry in entries}
    holders: dict[str, list[str]] = defaultdict(list)
    for entry in entries:
        for m in entry["notes"]["mistakes"]:
            holders[m["tag"]].append(entry["id"])
    owners: dict[str, dict[str, str]] = defaultdict(dict)  # tag -> each owner named -> a theme that names it
    families: dict[str, dict[str, str]] = defaultdict(dict)
    for entry in entries:
        theme_id = entry["id"]
        for prerequisite in entry["prerequisites"]:
            if prerequisite not in by_id:
                found.append(Fault(theme_id, "prerequisites", f"{prerequisite!r} is no theme of the pack"))
            elif rank[prerequisite] > rank[theme_id]:
                found.append(Fault(theme_id, "prerequisites", f"{prerequisite} is of a higher level"))
        own = [m["tag"] for m in entry["notes"]["mistakes"] if m["owner"] == theme_id]
        if not own:
            found.append(Fault(theme_id, "owner", "it owns none of the tags of its notes"))
        for m in entry["notes"]["mistakes"]:
            tag, owner = m["tag"], m["owner"]
            owners[tag].setdefault(owner, theme_id)
            families[tag].setdefault(m["family"], theme_id)
            if owner not in by_id:
                found.append(Fault(theme_id, "owner", f"{tag}: its owner {owner!r} is no theme of the pack"))
            elif rank[owner] > rank[theme_id]:
                found.append(Fault(theme_id, "owner", f"{tag}: its owner {owner} is of a higher level"))
            elif owner not in holders[tag]:
                found.append(Fault(theme_id, "owner", f"{tag}: its owner {owner} does not list it"))
    for tag, named in owners.items():
        if len(named) > 1:
            found.append(Fault(tag, "owner", f"it has {len(named)} owners: {', '.join(sorted(named))}"))
    for tag, named in families.items():
        if len(named) > 1:
            given = ", ".join(f"{family} in {theme_id}" for family, theme_id in sorted(named.items()))
            found.append(Fault(tag, "family", f"it has {len(named)} families: {given}"))
    for theme_id, n in Counter(pack.live).items():
        if theme_id not in by_id:
            found.append(Fault("live.json", "live", f"{theme_id!r} is no theme of the pack"))
        if n > 1:
            found.append(Fault("live.json", "live", f"{theme_id} is listed {n} times"))
    if not found:  # what is left is what only the map itself tells, such as a cycle of prerequisites
        try:
            build_map([Theme(e["id"], rank[e["id"]], e["order"], tuple(e["prerequisites"])) for e in entries], {})
        except MapError as error:
            found.append(Fault(pack.lang, "map", str(error)))
    return found


# The stock


def stock_faults(pack: Pack, only: Collection[str] | None = None) -> list[Fault]:
    """The rules the stock of ``pack`` breaks, whose map is whole: on the themes ``only``, or on every one of them. A
    theme that is live, or named by ``only``, must hold a first stock; another may still be growing."""
    themes = {entry["id"]: read_theme(entry) for entry in pack.entries}
    tags = {tag for theme in themes.values() for tag in theme.owners}
    exercises: dict[str, list[tuple[str, Mapping[str, Any]]]] = defaultdict(list)  # theme -> (where, item) in order
    questions: dict[str, list[tuple[str, Mapping[str, Any]]]] = defaultdict(list)
    found: list[Fault] = []
    for part, held in (("exercises", exercises), ("placement", questions)):
        for name, data in pack.stock.items():
            for n, item in enumerate(data[part], 1):
                theme_id = item.get("theme") if isinstance(item, dict) else None
                if not isinstance(theme_id, str) or theme_id not in themes:
                    if only is None or not isinstance(theme_id, str) or theme_id in only:
                        found.append(Fault(f"{name}, {part} no. {n}", "theme", f"{theme_id!r} is no theme of the pack"))
                    continue
                head = "demo" if part == "exercises" else "pl"
                held[theme_id].append((_where(head, theme_id, len(held[theme_id]) + 1, item), item))
    for theme_id, theme in themes.items():
        if only is not None and theme_id not in only:
            continue
        stock = exercises[theme_id]
        found += _theme_faults(pack.lang, theme, stock, whole=only is not None or theme_id in pack.live)
        found += _placement_faults(pack.lang, theme, tags, questions[theme_id])
    return found


def file_faults(path: Path) -> list[Fault]:
    """The rules the stock file at ``path`` breaks, on the themes it holds, read among the stock files of its pack in
    the place its name gives it. Raises ``PackError`` for a file that is no stock file or names no pack's theme."""
    data = read_stock(path)
    named = [item.get("theme") for part in ("exercises", "placement") for item in data[part] if isinstance(item, dict)]
    ids = {theme_id for theme_id in named if isinstance(theme_id, str)}
    langs = sorted({theme_id.partition("-")[0] for theme_id in ids} & set(LANGUAGES))
    if len(langs) != 1 or langs[0] not in pack_languages():
        raise PackError(f"{path}: its themes are not of one pack: {', '.join(sorted(ids)) or 'none'}")
    pack = read_pack(langs[0])
    faults = course_faults(pack)
    if faults:
        return faults
    return stock_faults(replace(pack, stock=in_order({**pack.stock, path.name: data})), ids)


def _where(head: str, theme_id: str, n: int, item: Mapping[str, Any]) -> str:
    """An item as a writer finds it: its key, and its sentence when it has one."""
    sentence = item.get("sentence")
    number = f"{n:02d}" if head == "demo" else str(n)
    return f"{head}-{theme_id}-{number}" + (f" «{sentence}»" if isinstance(sentence, str) else "")


def _theme_faults(
    lang: str, theme: CourseTheme, items: Sequence[tuple[str, Mapping[str, Any]]], *, whole: bool
) -> list[Fault]:
    """The rules a theme's exercises break, each by itself and together. ``whole``: they must hold a first stock."""
    found = []
    good = []
    for where, item in items:
        shape = _with_readings(_EXERCISE) if lang == CHINESE else _EXERCISE
        lines = [("shape", line) for line in shape_faults(item, shape)]
        lines = lines or _exercise_faults(lang, theme, item)
        found += [Fault(where, rule, detail) for rule, detail in lines]
        if not any(rule in ("shape", "kind", "options") for rule, _ in lines):
            good.append((where, item))
    seen: dict[str, str] = {}
    for where, item in good:
        for text in sorted({_said(item, "sentence"), _said(item, "full")}):
            if text in seen:
                found.append(Fault(where, "repeat", f"it repeats {seen[text]}"))
        seen.update(dict.fromkeys((_said(item, "sentence"), _said(item, "full")), where))
    if len(good) == len(items) and (whole or len(items) >= LIVE_STOCK):
        found += [Fault(theme.id, rule, line) for rule, line in _first_stock_faults(theme, [i for _, i in good])]
    return found


def _said(item: Mapping[str, Any], part: str) -> str:
    return normalise(item[part].rstrip("。！？"))


def _first_stock_faults(theme: CourseTheme, items: Sequence[Mapping[str, Any]]) -> list[tuple[str, str]]:
    """The rules a theme's first ``LIVE_STOCK`` exercises break as a set; ``items`` are all it holds.

    How many there are ("count"); the interests, ``FIRST_STOCK_INTERESTS`` ("interests"); at least ``KINDS_FEWEST``
    kinds, none in more than ``KIND_MOST`` ("kinds"), and each a kind the theme's type is written in ("kind-of-type");
    the right option at no place more than ``PLACE_MOST`` times ("right-place"); each mistake of the notes offered in
    ``COVERAGE`` exercises or more ("coverage"); ``CONTRASTS`` contrast exercises when the notes hold a contrast entry
    and none when they hold none, each offering an entry's mistake ("contrast")."""
    first = items[:LIVE_STOCK]
    if len(first) < LIVE_STOCK:
        return [("count", f"{len(first)} exercises, not the {LIVE_STOCK} a theme goes live with")]
    found = []
    interests = Counter(item["interest"] for item in first)
    if interests != Counter(FIRST_STOCK_INTERESTS):
        off = {
            name: f"{interests[name]} for {FIRST_STOCK_INTERESTS.get(name, 0)}"
            for name in sorted({*interests, *FIRST_STOCK_INTERESTS})
            if interests[name] != FIRST_STOCK_INTERESTS.get(name, 0)
        }
        found.append(("interests", ", ".join(f"{name} {line}" for name, line in off.items())))
    kinds = Counter(item["kind"] for item in first)
    if len(kinds) < KINDS_FEWEST or max(kinds.values()) > KIND_MOST:
        found.append(("kinds", f"{dict(kinds)}: at least {KINDS_FEWEST}, each at most {KIND_MOST} times"))
    fit = KINDS_FOR[theme.notes.type]
    strange = sorted(set(kinds) - set(fit))
    if strange:
        found.append(("kind-of-type", f"{', '.join(strange)}: a theme of {theme.notes.type} has {', '.join(fit)}"))
    places = Counter(next(n for n, o in enumerate(item["options"], 1) if o["right"]) for item in first)
    if max(places.values()) > PLACE_MOST:
        found.append(("right-place", f"the right option's places are {dict(sorted(places.items()))}"))
    offered = Counter(tag for item in first for tag in {o["tag"] for o in item["options"] if not o["right"]})
    few = {m.tag: offered[m.tag] for m in theme.notes.mistakes if offered[m.tag] < COVERAGE}
    if few:
        found.append(("coverage", f"offered in fewer than {COVERAGE} exercises: {few}"))
    tied = {c.tag for c in theme.notes.contrast}
    contrasts = [item for item in first if item["contrast"]]
    if len(contrasts) != (CONTRASTS if tied else 0):
        found.append(("contrast", f"{len(contrasts)} contrast exercises, not {CONTRASTS if tied else 0}"))
    if any(not {o["tag"] for o in item["options"]} & tied for item in contrasts):
        found.append(("contrast", "a contrast exercise offers no form of the notes' contrast list"))
    return found


def _exercise_faults(lang: str, theme: CourseTheme, item: Mapping[str, Any]) -> list[tuple[str, str]]:
    """The rules one exercise in shape breaks."""
    found: list[tuple[str, str]] = []
    if item["interest"] not in INTERESTS:
        found.append(("interest", f"{item['interest']!r} is none of {', '.join(INTERESTS)}"))
    if item["kind"] not in set(ExerciseKind):
        return [*found, ("kind", f"{item['kind']!r} is none of {', '.join(ExerciseKind)}")]
    kind = ExerciseKind(item["kind"])
    slots = {m.tag: m.slot for m in theme.notes.mistakes}
    counts = (3,) if theme.level <= Level.A2 else (3, 4)
    faults = _options_faults(item["options"], counts, slots, "of its theme's notes")
    if any(rule == "options" for rule, _ in faults):
        return found + faults
    found += faults
    right = next(o for o in item["options"] if o["right"])
    sentence, full = item["sentence"], item["full"]
    if kind in GAP_KINDS:
        if _UNDERSCORES.findall(sentence) != [GAP]:
            found.append(("gap", f"a {kind} sentence has one gap, written {GAP}"))
        elif full != sentence.replace(GAP, right["text"]):
            found.append(("full", "it is not the sentence with the right option in its gap"))
        found += _slot_faults(item, slots, {c.tag for c in theme.notes.contrast})
    else:
        if "_" in sentence:
            found.append(("gap", f"a {kind} sentence has no gap"))
        if full != (sentence + MEANING + right["text"] if kind is ExerciseKind.PICK_MEANING else right["text"]):
            found.append(("full", "it is not what its kind asks for"))
    listed = lang == CHINESE and theme.level > Level.A1
    found += _text_faults(lang, item, kind in GAP_KINDS, kind is ExerciseKind.PICK_SENTENCE, kind, listed=listed)
    found += _reading_faults(lang, item, right, kind, listed=listed) if lang == CHINESE else []
    translation = item["translation_ru"]
    if kind is ExerciseKind.PICK_MEANING or theme.level > Level.A1:
        if translation is not None:
            found.append(("translation", "it is null here: at A2 and above, and where the options are the meanings"))
    elif translation is None or not _CYRILLIC.search(translation) or len(translation) > TRANSLATION:
        found.append(("translation", f"a Russian translation of at most {TRANSLATION} characters is needed"))
    if item["gloss"] is not None:
        found += _gloss_faults(lang, item["gloss"])
    angled = [text for text in (sentence, full, translation, item["gloss"]) if text and _ANGLES.search(text)]
    return found + [("angle", f"a < or > in {text!r}") for text in angled]


def _options_faults(
    options: Sequence[Mapping[str, Any]], counts: tuple[int, ...], tags: Collection[str], whose: str
) -> list[tuple[str, str]]:
    """The rules a question's options break by themselves: their number and the one right among them ("options"), two
    alike ("distinct"), their tags ("tags") and the explanation lines."""
    found = []
    right = [o for o in options if o["right"]]
    if len(options) not in counts or len(right) != 1:
        wanted = " or ".join(map(str, counts))
        found.append(("options", f"{len(options)} options, {len(right)} of them right: {wanted} and 1 are needed"))
    if len({normalise(o["text"]) for o in options}) != len(options):
        found.append(("distinct", "two options are the same"))
    for o in options:
        text = o["text"]
        if not text.strip():
            found.append(("empty", "an option is empty"))
        if o["right"] and o["tag"] is not None:
            found.append(("tags", f"the right option {text!r} has the tag {o['tag']}"))
        if not o["right"] and o["tag"] not in tags:
            found.append(("tags", f"{text!r}: {o['tag']!r} is not a tag {whose}"))
        why_ru, why_en = o["ru"], o["en"]
        if not _CYRILLIC.search(why_ru):
            found.append(("why", f"{text!r}: its line «ru» is not Russian"))
        if len(_LATIN.findall(why_en)) <= len(_CYRILLIC.findall(why_en)):
            found.append(("why", f"{text!r}: its line «en» is not English"))
        if max(len(why_ru), len(why_en)) > WHY:
            found.append(("length", f"{text!r}: an explanation line is longer than {WHY}"))
        if _long_dash(why_en):
            found.append(("dash", f"{text!r}: a long dash in its English line"))
        found += [("angle", f"a < or > in {line!r}") for line in (text, why_ru, why_en) if _ANGLES.search(line)]
    return found


def _slot_faults(item: Mapping[str, Any], slots: Mapping[str, str], tied: Collection[str]) -> list[tuple[str, str]]:
    """Whether the wrong options of a gap stand together in one slot of the notes; a contrast exercise may add the
    mistake of a contrast entry from another."""
    known = [o["tag"] for o in item["options"] if not o["right"] and o["tag"] in slots]
    if len({slots[tag] for tag in known}) <= 1:
        return []
    if item["contrast"] and any(len({slots[t] for t in known if t != tag}) <= 1 for tag in set(known) & set(tied)):
        return []
    return [("slot", f"the wrong options of one gap are of different slots: {', '.join(known)}")]


def _text_faults(
    lang: str,
    item: Mapping[str, Any],
    button: bool,
    russian_cue: bool,
    kind: ExerciseKind | None,
    *,
    listed: bool = False,
) -> list[tuple[str, str]]:
    """The script, the length and the dash of a sentence and its options; ``listed``: those of a gap stand in a list, not
    on buttons."""
    limits = CHINESE_LIMITS if lang == CHINESE else LATIN_LIMITS
    russian_options = kind is ExerciseKind.PICK_MEANING
    place = ("listed" if listed else "button") if button else "option"
    texts = [("the sentence", item["sentence"], russian_cue, "sentence")]
    texts += [("an option", o["text"], russian_options, place) for o in item["options"]]
    found = []
    for name, text, russian, limit in texts:
        if not (bool(_CYRILLIC.search(text)) if russian else _taught(lang, text.replace(GAP, ""))):
            found.append(("script", f"{name} {text!r} is not {'Russian' if russian else LANGUAGES[lang].name}"))
        most = RUSSIAN[limit] if russian else limits[limit]
        if len(text) > most:
            found.append(("length", f"{name} {text!r} is {len(text)} characters: {most} at most"))
        if not russian and lang != CHINESE and _long_dash(text):
            found.append(("dash", f"a long dash in {text!r}"))
    return found


def _taught(lang: str, text: str) -> bool:
    """``text`` looks like the taught language: no Cyrillic, and characters in Chinese, letters and no characters
    elsewhere."""
    if _CYRILLIC.search(text):
        return False
    return bool(_HAN.search(text)) if lang == CHINESE else bool(_LATIN.search(text)) and not _HAN.search(text)


def _gloss_faults(lang: str, gloss: str) -> list[tuple[str, str]]:
    """A gloss is a word of the taught language, " — " and its Russian meaning; a Chinese word with its pinyin."""
    word, _, meaning = gloss.partition(MEANING)
    if (
        gloss.count(MEANING) != 1
        or not _taught(lang, word)
        or _long_dash(word)
        or not _CYRILLIC.search(meaning)
        or len(gloss) > GLOSS
        or (lang == CHINESE and (not _LATIN.search(word) or _after_characters_fault(word)))
    ):
        shape = "слово — значение" if lang != CHINESE else "汉字 hànzì — значение"
        return [("gloss", f"{gloss!r} is not «{shape}» in {GLOSS} characters")]
    return []


# Readings


def pinyin_fault(text: str) -> str:
    """What makes ``text`` no pinyin of the packs, or "": letters with tone marks, no digit for a tone, no character, no
    Russian letter, Latin punctuation, and every marked letter one code point, as a phone and a comparison want it."""
    if _HAN.search(text) or _FULL_WIDTH.search(text):
        return "holds a character or a Chinese punctuation mark"
    if _CYRILLIC.search(text):
        return "holds a Russian letter"
    if _TONE_DIGIT.search(text):
        return "writes a tone as a digit"
    if _BREVE.search(text):
        return "writes the third tone with a round mark (ă), not a hooked one (ǎ)"
    if unicodedata.normalize("NFC", text) != text:
        return "writes a marked letter as two code points"
    return ""


def toneless(pinyin: str, text: str) -> str:
    """The first word of ``pinyin`` without a tone mark that has to carry one, or "": one of ``TONELESS`` need not, nor
    a number, nor a name in Latin letters that stands the same in ``text``, the characters it reads (T1, WiFi)."""
    names = set(_LETTERS.findall(text))
    words: list[str] = _WORD.findall(pinyin.replace(GAP, " "))
    for word in words:
        if not (_TONE.search(word) or word.isdigit() or word.casefold() in TONELESS or word in names):
            return word
    return ""


def _reading_fault(pinyin: str, text: str) -> str:
    """What makes ``pinyin`` no reading of ``text``, or ""."""
    word = "" if (fault := pinyin_fault(pinyin)) else toneless(pinyin, text)
    return f"has no tone mark on {word!r}" if word else fault


def _after_characters_fault(line: str) -> str:
    """What makes the pinyin of ``line`` wrong, or "": a line of characters with their pinyin after them, as a gloss and
    a card's example hold them."""
    characters = _CHARACTERS.match(line)
    end = characters.end() if characters else 0
    return _reading_fault(line[end:], line[:end])


def _reading_faults(
    lang: str, item: Mapping[str, Any], right: Mapping[str, Any], kind: ExerciseKind | None, *, listed: bool = False
) -> list[tuple[str, str]]:
    """The rules the readings of a Chinese exercise or placement question (``kind`` None) break: one for every text in
    characters and none for one without them, Russian or a name ("reading"), in pinyin ("pinyin"), of a length
    ("length"), and that of the full sentence the one of the sentence with the right option's in its gap
    ("full-reading"), where a text without characters is read as it is written."""
    gap = "listed" if listed else "button"
    place = gap if kind is None or kind in GAP_KINDS else "option"
    named = [("the sentence", item["sentence"], item.get("reading"), "sentence", True)]
    named += [(f"the option {o['text']!r}", o["text"], o.get("reading"), place, False) for o in item["options"]]
    if kind is not None:
        named.append(("the full sentence", item["full"], item.get("full_reading"), "sentence", True))
    found = []
    for name, text, reading, limit, sentence in named:
        if not _HAN.search(text):
            if reading is not None:
                found.append(("reading", f"{name} has no characters: its reading is null or left out"))
            continue
        if reading is None or not reading.strip():
            found.append(("reading", f"{name} has no reading"))
            continue
        fault = _reading_fault(reading, text)
        if not fault and sentence and not reading.startswith(GAP) and reading[:1] != reading[:1].upper():
            fault = "does not begin with a capital letter"
        if fault:
            found.append(("pinyin", f"{name}: {reading!r} {fault}"))
        if len(reading) > READING_LIMITS[limit]:
            found.append(("length", f"{name}: its reading is {len(reading)}: {READING_LIMITS[limit]} at most"))
        if sentence and _UNDERSCORES.findall(reading) != _UNDERSCORES.findall(text):
            found.append(("gap", f"{name}: its reading does not keep the gap as {GAP}"))
        if _ANGLES.search(reading):
            found.append(("angle", f"a < or > in {reading!r}"))
    if kind is not None and not found and _HAN.search(item["full"]):
        cue, answer = _spoken(item["sentence"], item.get("reading")), _spoken(right["text"], right.get("reading"))
        if kind in GAP_KINDS:
            whole = cue.replace(GAP, answer)
        else:
            whole = cue if kind is ExerciseKind.PICK_MEANING else answer
        if not _same_reading(whole, item["full_reading"]):
            found.append(("full-reading", f"{item['full_reading']!r} is not {whole!r}"))
    return found


def _spoken(text: str, reading: str | None) -> str:
    """The reading of ``text``: a text without characters has none and is read as it is written."""
    return text.translate(_FULL_TO_LATIN) if reading is None else reading


def _same_reading(one: str, other: str) -> bool:
    """The two readings are of the same words: case, spaces, apostrophes and the last stop aside, for a particle joins
    the word before it and a sentence begins with a capital; and the tones of 一 and 不 aside, the syllables yi and bu
    alone, which depend on the word after them, so on what fills the gap."""

    def bare(text: str) -> str:
        text = text.casefold()
        for pattern, plain in _SPOKEN:  # before the spaces go: they end a syllable
            text = pattern.sub(plain, text)
        return re.sub(r"[\s'’.!?]", "", text)

    return bare(one) == bare(other)


# Placement


def _placement_faults(
    lang: str, theme: CourseTheme, tags: Collection[str], items: Sequence[tuple[str, Mapping[str, Any]]]
) -> list[Fault]:
    """The rules a theme's placement questions break: ``PLACEMENT_PER_THEME`` of them or none, each a sentence with one
    gap and four options that fit a button, the right one not at one place in all."""
    if not items:
        return []
    found = []
    if len(items) != PLACEMENT_PER_THEME:
        found.append(
            Fault(theme.id, "placement", f"{len(items)} questions: a theme has {PLACEMENT_PER_THEME} or none at all")
        )
    places = set()
    seen: dict[str, str] = {}
    for where, item in items:
        lines = [
            ("shape", line) for line in shape_faults(item, _with_readings(_QUESTION) if lang == CHINESE else _QUESTION)
        ]
        if not lines:
            lines = _options_faults(item["options"], (4,), tags, "of the pack")
            if _UNDERSCORES.findall(item["sentence"]) != [GAP]:
                lines.append(("gap", f"a placement question has one gap, written {GAP}"))
            lines += _text_faults(lang, item, True, False, None)
            if _ANGLES.search(item["sentence"]):
                lines.append(("angle", f"a < or > in {item['sentence']!r}"))
            if not any(rule == "options" for rule, _ in lines):
                right = next(o for o in item["options"] if o["right"])
                places.add(item["options"].index(right))
                lines += _reading_faults(lang, item, right, None) if lang == CHINESE else []
            said = normalise(item["sentence"])
            if said in seen:
                lines.append(("repeat", f"it repeats {seen[said]}"))
            seen[said] = where
        found += [Fault(where, rule, detail) for rule, detail in lines]
    if len(places) == 1 and len(items) > 1 and not found:
        found.append(Fault(theme.id, "right-place", "the right option stands at one place in all its questions"))
    return found


def _long_dash(text: str) -> bool:
    return any(dash in text for dash in _LONG_DASHES)
