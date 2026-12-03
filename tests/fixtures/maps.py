"""Theme maps shared by the engine tests: a small hand-made one and a synthetic full-size one."""

import random

from coach.engine.levels import Level, below
from coach.engine.themes import Risk, Theme, ThemeMap, build_map

FULL_MAP_SIZES = {
    Level.A0: 20,
    Level.A1: 40,
    Level.A2: 40,
    Level.B1: 40,
    Level.B2: 40,
    Level.C1: 25,
    Level.C2: 15,
}


def tiny_map() -> ThemeMap:
    """Thirteen named themes from A1 to B2; later tests refer to them by id."""
    themes = [
        Theme("a1-be", Level.A1, 1, tags=("be-omitted",)),
        Theme("a1-articles", Level.A1, 2, risk=Risk.HIGH, tags=("article-omitted",)),
        Theme("a1-plural", Level.A1, 3, risk=Risk.LOW),
        Theme("a2-past-simple", Level.A2, 1, prerequisites=("a1-be",), tags=("past-form",)),
        Theme("a2-comparatives", Level.A2, 2, tags=("more-better",)),
        Theme("a2-some-any", Level.A2, 3, prerequisites=("a1-plural",)),
        Theme("b1-present-perfect", Level.B1, 1, prerequisites=("a2-past-simple",), tags=("ps-for-pp",)),
        Theme("b1-conditionals", Level.B1, 2),
        Theme("b1-passive", Level.B1, 3, prerequisites=("a2-past-simple",)),
        Theme("b1-used-to", Level.B1, 4),
        Theme("b1-reported", Level.B1, 5, prerequisites=("b1-present-perfect",)),
        Theme("b2-third-conditional", Level.B2, 1, prerequisites=("b1-conditionals",)),
        Theme("b2-wish", Level.B2, 2),
    ]
    families = {
        "be-omitted": "be",
        "article-omitted": "articles",
        "past-form": "tense",
        "ps-for-pp": "tense",
        "more-better": "comparatives",
    }
    return build_map(themes, families)


def full_map(seed: int = 0) -> ThemeMap:
    """A synthetic map of the full size, with random prerequisites drawn from ``seed``."""
    rng = random.Random(seed)
    ids: dict[Level, list[str]] = {}
    themes: list[Theme] = []
    families: dict[str, str] = {}
    index = 0
    for level, size in FULL_MAP_SIZES.items():
        lower = below(level)
        lower_ids = ids[lower] if lower is not None else []
        ids[level] = []
        for n in range(1, size + 1):
            theme_id = f"{level.label.lower()}-{n:02d}"
            tag = f"t-{theme_id}"
            pool = ids[level] + lower_ids
            count = rng.choices((0, 1, 2), weights=(0.4, 0.4, 0.2))[0]
            prerequisites = tuple(rng.sample(pool, min(count, len(pool))))
            risk = (Risk.HIGH, Risk.MEDIUM, Risk.LOW)[index % 3]
            themes.append(Theme(theme_id, level, n, prerequisites=prerequisites, risk=risk, tags=(tag,)))
            families[tag] = f"f{index % 13}"
            ids[level].append(theme_id)
            index += 1
    return build_map(themes, families)
