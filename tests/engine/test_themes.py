import pytest

from coach.engine.levels import Level
from coach.engine.themes import MapError, Theme, build_map
from tests.fixtures.maps import full_map, tiny_map


def test_at_returns_a_level_in_map_order():
    assert [t.id for t in tiny_map().at(Level.B1)] == [
        "b1-present-perfect",
        "b1-conditionals",
        "b1-passive",
        "b1-used-to",
        "b1-reported",
    ]
    assert tiny_map().at(Level.C2) == ()


def test_tag_owner_and_family():
    m = tiny_map()
    assert m.owner("article-omitted") == "a1-articles"
    assert m.family("ps-for-pp") == "tense"
    assert m.owner("no-such-tag") is None


def test_full_map_has_the_spec_sizes():
    m = full_map()
    assert [len(m.at(lv)) for lv in Level] == [20, 40, 40, 40, 40, 25, 15]
    assert full_map(0).themes == full_map(0).themes


@pytest.mark.parametrize(
    "themes, families, message",
    [
        ([Theme("x", Level.A1, 1), Theme("x", Level.A1, 2)], {}, "duplicate id"),
        ([Theme("x", Level.A1, 1), Theme("y", Level.A1, 1)], {}, "duplicate order"),
        ([Theme("x", Level.A1, 1, prerequisites=("nope",))], {}, "unknown prerequisite"),
        ([Theme("x", Level.A1, 1, prerequisites=("y",)), Theme("y", Level.A2, 1)], {}, "higher level"),
        (
            [Theme("x", Level.A1, 1, prerequisites=("y",)), Theme("y", Level.A1, 2, prerequisites=("x",))],
            {},
            "cycle",
        ),
        ([Theme("x", Level.A1, 1, tags=("t",)), Theme("y", Level.A1, 2, tags=("t",))], {"t": "f"}, "two owners"),
        ([Theme("x", Level.A1, 1, tags=("t",))], {}, "no family"),
    ],
)
def test_build_map_rejects_a_broken_map(themes, families, message):
    with pytest.raises(MapError, match=message):
        build_map(themes, families)
