import re
from collections import Counter, defaultdict

from coach.content.fixture import fixture_exercises, fixture_placement, fixture_themes
from coach.content.model import INTERESTS, ExerciseKind
from coach.engine import placement as P
from coach.engine.levels import Level
from coach.engine.notebook import Outcome
from coach.engine.themes import Risk, build_map
from coach.store.content import load_content

THEMES, FAMILIES = fixture_themes()
TMAP = build_map([t.theme for t in THEMES], FAMILIES)  # raises MapError if the fixture breaks a map rule
LEVEL = {t.theme.id: t.theme.level for t in THEMES}
EXERCISES = fixture_exercises(THEMES, per_theme=12)
BELOW_C2 = [t.theme.id for t in THEMES if t.theme.level < Level.C2]
CYRILLIC = re.compile("[а-яё]", re.IGNORECASE)


def owner_level(tag: str | None) -> Level:
    owner = TMAP.owner(tag) if tag is not None else None
    assert owner is not None, f"{tag!r} has no owner in the map"
    return LEVEL[owner]


def test_the_map_has_the_shape_the_flows_need():
    assert Counter(LEVEL.values()) == {
        Level.A0: 3,
        Level.A1: 4,
        Level.A2: 4,
        Level.B1: 7,
        Level.B2: 4,
        Level.C1: 3,
        Level.C2: 1,
    }
    assert {t.theme.risk for t in THEMES} == set(Risk)
    assert {1, 2, 3} <= {LEVEL[t.theme.id] - LEVEL[p] for t in THEMES for p in t.theme.prerequisites}  # §13 weights
    assert set(FAMILIES) == {tag for t in THEMES for tag in t.theme.tags}
    owners = defaultdict(set)
    for tag, family in FAMILIES.items():
        owners[family].add(TMAP.owner(tag))
    assert len(owners) >= 3 and max(len(o) for o in owners.values()) >= 2  # a focus thread spans 2 themes (§12)
    for t in THEMES:
        assert t.title_ru and t.title_en and not t.retired
        card = t.rule_card_ru  # §8: the rule, 2 to 4 examples and the trap, at most about 500 characters
        assert card.summary and card.trap and 2 <= len(card.examples) <= 4
        assert len(card.summary) + len(card.pattern or "") + sum(map(len, card.examples)) + len(card.trap) <= 500
        assert all(e.count("*") >= 2 and e.count("*") % 2 == 0 for e in card.examples)  # the form taught is marked
        assert "&" in t.title_ru and "&" in t.title_en  # a screen that forgets html.escape fails
        assert list(t.theme.tags) == sorted(t.theme.tags)  # the store gives tags back sorted


def test_a_rule_card_is_russian_and_its_examples_english_with_no_long_dash():
    """The founder's eye (2026-12-08) holds on a card too: an example is English, and a long dash between English words
    looks wrong there, as in a question (a2-past-simple's "go — went" read "go → went" from 2026-12-11). The summary and
    the trap, which say what is true of English and of Russian, are Russian."""
    for t in THEMES:
        card = t.rule_card_ru
        assert not [e for e in card.examples if "—" in e or "–" in e or CYRILLIC.search(e)], t.theme.id
        assert CYRILLIC.search(card.summary) and CYRILLIC.search(card.trap or ""), t.theme.id


def test_every_exercise_follows_the_stock_rules():  # §8, §14
    assert len({e.key for e in EXERCISES}) == len(EXERCISES) == 26 * 12
    for e in EXERCISES:
        right = [o for o in e.options if o.right]
        assert e.id == 0 and e.key.startswith(f"{e.theme_id}-") and e.theme_id in e.sentence
        assert {"<", ">", "&"} <= set(e.sentence)
        assert len(e.options) in (3, 4) and len(right) == 1 and right[0].tag is None and "right" in right[0].text
        assert len({o.text for o in e.options}) == len(e.options)
        for o in e.options:
            assert o.why_ru and o.why_en
            assert "&" in o.why_ru and "&" in o.why_en
            if not o.right:
                assert o.tag in o.text and owner_level(o.tag) <= LEVEL[e.theme_id]
        assert e.interest in INTERESTS and e.term_en
        assert (e.translation_ru is not None) == (LEVEL[e.theme_id] <= Level.A1)  # §8: A0 and A1 only
        if e.kind is ExerciseKind.FILL_GAP:
            assert e.full_sentence == e.sentence.replace("___", right[0].text) != e.sentence


def test_the_set_has_the_variety_the_shell_needs():
    by_theme = defaultdict(list)
    for e in EXERCISES:
        by_theme[e.theme_id].append(e)
    for theme_id, xs in by_theme.items():
        assert len({e.kind for e in xs}) >= 2, theme_id  # extras and confirming checks avoid a kind
        assert {e.interest for e in xs} > {"general"}, theme_id  # the stock ladder (§15)
        assert any(e.contrast for e in xs), theme_id
    assert len({e.interest for e in EXERCISES} - {"general"}) >= 2
    assert any(all(len(o.text) <= 20 for o in e.options) for e in EXERCISES)  # option buttons (§14)
    assert any(any(len(o.text) > 20 for o in e.options) for e in EXERCISES)  # listed A to D
    assert any(len(e.options) == 3 for e in EXERCISES if LEVEL[e.theme_id] <= Level.A2)
    assert any(owner_level(o.tag) < LEVEL[e.theme_id] for e in EXERCISES for o in e.options if not o.right)
    assert 0 < sum(e.gloss is not None for e in EXERCISES) <= len(EXERCISES) // 4


def test_the_fixture_is_deterministic_and_a_smaller_set_is_part_of_a_larger_one():
    assert fixture_themes() == (THEMES, FAMILIES)
    assert fixture_exercises(THEMES, per_theme=12) == EXERCISES
    small = fixture_exercises(THEMES, per_theme=3)
    assert len(small) == 26 * 3 and set(small) <= set(EXERCISES)


def test_the_placement_pool_has_three_questions_per_theme_below_c2():  # §10: a third held back
    pool = fixture_placement(THEMES)
    assert Counter(q.item.theme_id for q in pool) == {theme_id: 3 for theme_id in BELOW_C2}
    assert Counter(q.item.theme_id for q in pool if q.held_back) == {theme_id: 1 for theme_id in BELOW_C2}
    assert len({q.item.id for q in pool}) == len(pool)
    for q in pool:
        assert q.item.level == LEVEL[q.item.theme_id] and q.item.theme_id in q.sentence
        assert {"<", ">", "&"} <= set(q.sentence)
        assert len(q.options) == 4 and sum(o.right for o in q.options) == 1
        assert all(owner_level(o.tag) <= q.item.level for o in q.options if not o.right)
        assert any(TMAP.owner(o.tag) == q.item.theme_id for o in q.options if not o.right)  # §10: a hole at once


def test_a_first_run_asks_all_ten_questions_from_the_items_not_held_back():
    items = [q.item for q in fixture_placement(THEMES) if not q.held_back]
    pl = P.start(None)
    while (item := P.next_item(pl, items)) is not None:
        pl = P.record(pl, item, Outcome.RIGHT)
    assert len(pl.answers) == 10


async def test_every_test_database_holds_the_loaded_fixture(pool, content):
    async with pool.connection() as conn:
        assert await load_content(conn) == content
        counts = await (
            await conn.execute(
                "select (select count(*) from coach.exercise where status = 'live') as exercises,"
                " (select count(*) from coach.placement_item) as questions"
            )
        ).fetchone()
    assert (content.version, content.map_version, content.tmap) == (1, 1, TMAP)
    assert counts == {"exercises": 26 * 12, "questions": 25 * 3}
