"""The level test's questions on the topics a learner picked (``coach.store.topic_questions``), in the bot and in the app."""

import html
from collections import defaultdict
from dataclasses import replace
from functools import cache
from typing import Any, NamedTuple

import pytest

from coach.content import level_test
from coach.content.demo import demo_exercises, demo_placement, demo_themes
from coach.content.fixture import fixture_exercises, fixture_placement, fixture_themes
from coach.content.level_test import left_out
from coach.content.model import GAMES, INTERESTS, Exercise, ExerciseKind
from coach.content.names import named, names_in
from coach.content.packs import pack_content, pack_languages, read_pack
from coach.content.topics import topic_key
from coach.engine.levels import Level
from coach.engine.notebook import Outcome
from coach.engine.placement import PlacementItem, next_level, record, start
from coach.engine.session import new_notebook
from coach.engine.themes import ThemeMap
from coach.flow import placement
from coach.flow.out import Edit, Toast
from coach.render import markup, texts_ru
from coach.render.callbacks import Plc
from coach.store import placement_runs, stock, topic_questions
from coach.store.content import STOCK, replace_content
from coach.store.learners import NewLearner, learner_tx
from tests.shell.conftest import FIXTURE_PER_THEME, T0, make_learner
from tests.shell.phone import App
from tests.shell.telegram_html import assert_telegram_html
from tests.shell.test_names import say
from tests.shell.test_placement import data, menu, open_run
from tests.shell.test_stock import drain, req, stage, theme

UID = 1001
LOL, TECH = {"interest": "lol"}, {"interest": "tech"}
TEN = "rr???r??rr"  # the answers of a test in which no level of the made-up content runs out of themes


class Asked(NamedTuple):
    item: str
    theme: str
    level: Level
    topic: str | None  # None: it is one of the test's own
    closest: Level  # the level closest to his when it was asked


async def begun(pool, contents, *interests: str, **columns: Any) -> None:
    """He picked these topics and is at the first question of his level test."""
    async with learner_tx(pool, contents, UID, T0, create=NewLearner(chat_id=UID, language_code="ru")) as tx:
        tx.update(onboarding_step="level", interests=interests, **columns)
        await placement.begin(tx, T0)


async def walk(pool, contents, answers: str) -> list[Asked]:
    """His open test answered a letter a question: r right, w wrong, ? "I don't know"."""
    seen = []
    for how in answers:
        async with learner_tx(pool, contents, UID, T0) as tx:
            run, asked = await placement_runs.open_run(tx), await placement.open_question(tx)
            assert asked.run_id == run.id and asked.n == len(run.pl.answers) + 1
            item, topic = asked.question.item, None
            if item.id.startswith(STOCK):
                row = await (await tx.conn.execute(PLAIN, (int(item.id[3:]),))).fetchone()
                topic = row["interest"]
            levels = {info.theme.level for info in tx.content.themes.values()} - {Level.C2}
            seen.append(Asked(item.id, item.theme_id, item.level, topic, next_level(run.pl, levels)))
            right = next(i for i, option in enumerate(asked.question.options) if option.right)
            option = {"r": right, "w": right + 1, "?": placement.DONT_KNOW}[how]
            await placement.answer(tx, T0, run.id, asked.n, option, 50)
    return seen


PLAIN = "select interest from coach.exercise where id = %s and kind = 'fill_gap' and not contrast and status = 'live'"


async def fetch(pool, query: str, *params: Any) -> list[Any]:
    async with pool.connection() as conn:
        return await (await conn.execute(query, params)).fetchall()


async def gaps_only(pool) -> None:
    """Every exercise is a plain gap, so that each theme has more than one on each of its topics."""
    async with pool.connection() as conn:
        await conn.execute("update coach.exercise set kind = 'fill_gap', contrast = false")


async def test_his_topics_take_turns_at_the_level_closest_to_his(pool, contents):
    """A bit of everything comes last, whichever he picked first, and on its turn the test asks its own question. A topic
    he typed himself has no turn."""
    await begun(pool, contents, "general", "custom", "tech", "lol", custom_interest="chess")
    seen = await walk(pool, contents, TEN)
    assert [asked.topic for asked in seen] == [*["tech", "lol", None] * 3, "tech"]
    assert all(asked.level is asked.closest for asked in seen) and len({asked.theme for asked in seen}) == 10


@pytest.mark.parametrize("interests", [["general"], ["custom"], ["custom", "general"]])
async def test_without_a_topic_of_the_stock_the_test_asks_its_own(pool, contents, interests):
    """What the night wrote for a topic he typed himself is not for a test."""
    async with pool.connection() as conn:
        night = "update coach.exercise set interest = %s, origin = 'pipeline' where id %% 2 = 0"
        await conn.execute(night, (topic_key("chess"),))
    await begun(pool, contents, *interests, custom_interest="chess")
    assert {asked.topic for asked in await walk(pool, contents, TEN)} == {None}


@pytest.mark.parametrize("interests", [["lol"], ["lol", "general"]])
async def test_a_level_without_a_question_on_his_topics_has_the_test_s_own(pool, contents, interests):
    async with pool.connection() as conn:
        await conn.execute(
            "update coach.exercise e set status = 'hidden' from coach.theme t"
            " where t.id = e.theme_id and t.level = 3 and e.interest = 'lol'"
        )
    await begun(pool, contents, *interests)
    seen = await walk(pool, contents, TEN)
    assert {asked.topic for asked in seen if asked.level is Level.B1} == {None}
    assert "lol" in {asked.topic for asked in seen if asked.level in (Level.A2, Level.B2)}


async def test_a_level_without_more_of_the_test_s_own_has_a_question_on_his_topics(pool, content, contents):
    """On the turn of a bit of everything too: a question at another level would say less of him."""
    only, *others = [info.id for info in content.tmap.at(Level.B1)]
    await gaps_only(pool)
    async with pool.connection() as conn:
        await conn.execute("delete from coach.placement_item where theme_id = any(%s)", (others,))
        three = "update coach.exercise set body = jsonb_set(body, '{options}', (body -> 'options') - 3) where theme_id = any(%s)"
        await conn.execute(three, (others,))  # so the first is on the theme the test's own question is on
    await begun(pool, contents, "general", "lol")
    first, _, third = await walk(pool, contents, "r?r")
    assert (first.theme, first.topic) == (only, "lol") and third.level is Level.B1
    async with learner_tx(pool, contents, UID, T0) as tx:
        fourth = (await placement.open_question(tx)).question.item
    assert fourth.level is Level.B1 and fourth.id.startswith("ex-") and fourth.theme_id in others


async def test_a_theme_whose_questions_are_all_held_back_is_none_of_a_first_test(pool, content, contents):
    """A test of so many questions is promised before it begins, and each is on another theme."""
    kept = [info.id for info in content.tmap.at(Level.B1)][:3]
    async with pool.connection() as conn:
        await conn.execute("delete from coach.placement_item where theme_id <> all(%s)", (kept,))
        await conn.execute("delete from coach.placement_item where theme_id = %s and not held_back", (kept[0],))
    await begun(pool, contents, "lol")
    async with learner_tx(pool, contents, UID, T0) as tx:
        assert await placement.length(tx) == (await placement.open_question(tx)).total == 2
    await walk(pool, contents, "rr")
    async with learner_tx(pool, contents, UID, T0) as tx:
        assert await placement_runs.open_run(tx) is None and tx.nb is not None
        await placement.begin(tx, T0, kind="retake")
        assert (await placement.open_question(tx)).total == 3


async def test_only_a_plain_gap_he_has_not_met_is_asked(pool, content, contents):
    await make_learner(pool, content, interests=["lol"])
    t = theme(content)
    await stage(pool, t, LOL, LOL)
    async with learner_tx(pool, contents, UID, T0) as tx:
        [sent] = [(await stock.reserve(tx, req(t, 1))).exercise.id]
    ids = await stage(pool, t, LOL, LOL, {**LOL, "contrast": True}, {**LOL, "kind": "pick_word"}, TECH, {}, LOL, LOL)
    async with pool.connection() as conn:
        await conn.execute("update coach.exercise set origin = 'pipeline' where id = %s", (ids[6],))
        await conn.execute("update coach.exercise set lang = 'es' where id = %s", (ids[7],))
    async with learner_tx(pool, contents, UID, T0) as tx:
        run = await placement_runs.create(tx, "retake", start(None))
        picked = await topic_questions.pick(tx, run.id, [t], "lol")
        assert picked.id == f"ex-{({*ids[:2]} - {sent}).pop()}" and picked.theme_id == t and picked.level is Level.B1
        await placement_runs.save(tx, run.id, run.pl, picked.id)  # the open question of a test is one he has met
        assert await topic_questions.pick(tx, run.id, [t], "lol") is None
        assert await topic_questions.pick(tx, run.id, [], "lol") is None


async def test_an_exercise_too_easy_for_its_level_is_not_asked(pool, content, contents, monkeypatch):
    """Nor is the version of it that a later load stored."""
    await make_learner(pool, content, interests=["lol"])
    t = theme(content)
    ids = await stage(pool, t, LOL, LOL, LOL)
    rows = await fetch(pool, "select key from coach.exercise where id = any(%s) order by id", ids[:2])
    easy = {t: [row["key"] for row in rows]}
    async with pool.connection() as conn:
        await conn.execute("update coach.exercise set key = key || '~7' where id = %s", (ids[1],))
    monkeypatch.setattr(topic_questions, "left_out", lambda themes: [key for name in themes for key in easy[name]])
    async with learner_tx(pool, contents, UID, T0) as tx:
        assert {(await topic_questions.pick(tx, run, [t], "lol")).id for run in range(20)} == {f"ex-{ids[2]}"}


async def test_four_options_come_before_three_his_turn_s_topic_first_and_the_rest_is_chance(pool, content, contents):
    await make_learner(pool, content, interests=["lol", "tech"])
    t = theme(content)
    ids = await stage(pool, t, TECH, LOL, LOL, *[TECH] * 5)
    async with pool.connection() as conn:
        three = "update coach.exercise set body = jsonb_set(body, '{options}', (body -> 'options') - 3) where id = %s"
        await conn.execute(three, (ids[1],))
    async with learner_tx(pool, contents, UID, T0) as tx:
        by_turn = {
            turn: [(await topic_questions.pick(tx, run, [t], turn)).id for run in range(40)] for turn in ("lol", "tech")
        }
        assert {*by_turn["lol"]} == {f"ex-{ids[2]}"}
        assert {*by_turn["tech"]} == {f"ex-{i}" for i in (ids[0], *ids[3:])}
        await tx.conn.execute("update coach.exercise set status = 'hidden' where id = %s", (ids[2],))
        assert (await topic_questions.pick(tx, 1, [t], "lol")).id == f"ex-{ids[1]}"
        await tx.conn.execute("update coach.exercise set status = 'hidden' where id = %s", (ids[1],))
        assert (await topic_questions.pick(tx, 1, [t], "lol")).id in by_turn["tech"]  # another topic of his


async def test_a_question_of_three_options_is_graded_as_one(pool, contents):
    async with pool.connection() as conn:
        await conn.execute("update coach.exercise set body = jsonb_set(body, '{options}', (body -> 'options') - 3)")
    await begun(pool, contents, "lol")
    async with learner_tx(pool, contents, UID, T0) as tx:
        asked = await placement.open_question(tx)
        [screen] = [(await placement.resume(tx, T0))[0].screen]
        assert len(asked.question.options) == 3 and screen.rows
        outs = await placement.answer(tx, T0, asked.run_id, 1, 3, 50)
        assert outs == [Toast(texts_ru.TOAST_OLD_BUTTON)]  # it has no fourth
        [edit] = await placement.answer(tx, T0, asked.run_id, 1, 1, 50)
    assert data(edit) == [Plc(r=asked.run_id, q=2, o=o).pack() for o in (0, 1, 2, 9)]
    wrong = asked.question.options[1]
    expected = record(start(None), asked.question.item, Outcome.WRONG, wrong.tag, options=3)
    assert (
        (await open_run(pool, contents)).pl
        == expected
        != record(start(None), asked.question.item, Outcome.WRONG, wrong.tag)
    )


@pytest.mark.parametrize("end", ["it is not over", "he leaves it", "it is dropped"])
async def test_practice_does_not_repeat_what_the_test_asked(pool, content, contents, end):
    """Neither what he answered nor the question he left open. To anyone else both are new."""
    for who in (UID, UID + 1):
        await make_learner(pool, content, tg_user_id=who, interests=["lol"])
    async with learner_tx(pool, contents, UID, T0) as tx:
        await placement.begin(tx, T0, kind="retake")
    [answered] = await walk(pool, contents, "r")
    left = await open_run(pool, contents)
    async with learner_tx(pool, contents, UID, T0) as tx:
        if end == "he leaves it":
            await placement.finish(tx, T0)
        elif end == "it is dropped":
            await placement.forget(tx)
        assert (await placement_runs.open_run(tx) is None) == (end != "it is not over")
        assert await placement_runs.seen_items(tx) == {answered.item, left.open_item}
    for item in (answered.item, left.open_item):
        asked = int(item.removeprefix("ex-"))
        [row] = await fetch(pool, "select theme_id from coach.exercise where id = %s", asked)
        others = "select id from coach.exercise where theme_id = %s and id <> %s limit 2"
        new = [other["id"] for other in await fetch(pool, others, row["theme_id"], asked)]
        async with pool.connection() as conn:
            hide = "update coach.exercise set status = 'hidden' where theme_id = %s and id <> all(%s)"
            await conn.execute(hide, (row["theme_id"], [asked, *new]))
        for who, served in ((UID, new), (UID + 1, [asked, *new])):
            async with learner_tx(pool, contents, who, T0) as tx:
                assert sorted(await drain(tx, row["theme_id"])) == sorted(served)
                await tx.conn.execute("delete from coach.sent")


async def test_the_share_of_his_topics_leaves_out_what_the_test_asked(pool, content, contents):
    """Past his first day exercises of his topics are spread over the theme by how many are left: the second of two
    would come sooner if the four he was asked were counted."""
    await make_learner(pool, content, interests=["lol"], nb=replace(new_notebook(Level.B1, content.tmap), day=2))
    t, pl = theme(content), start(None)
    ids = await stage(pool, t, *[LOL] * 6, *[{}] * 6)
    for asked in ids[2:6]:
        pl = record(pl, PlacementItem(f"ex-{asked}", t, Level.B1), Outcome.RIGHT)
    async with learner_tx(pool, contents, UID, T0) as tx:
        run = await placement_runs.create(tx, "retake", start(None))
        await placement_runs.save(tx, run.id, pl, None)
        got = [(await stock.reserve(tx, req(t, n))).exercise.interest for n in range(1, 9)]
    assert got == ["lol", *["general"] * 6, "lol"]


async def test_a_retake_asks_nothing_he_has_met(pool, content, contents):
    await gaps_only(pool)
    await begun(pool, contents, "lol", "tech")
    first = await walk(pool, contents, TEN)
    async with learner_tx(pool, contents, UID, T0) as tx:
        for serial, t in enumerate(content.tmap.at(Level.B1), start=1000):
            await stock.reserve(tx, req(t.id, serial))
        await placement.begin(tx, T0, kind="retake")
    again = await walk(pool, contents, TEN)
    sent = {f"ex-{row['exercise_id']}" for row in await fetch(pool, "select exercise_id from coach.sent")}
    assert len({asked.item for asked in first + again}) == 20 and sent.isdisjoint(asked.item for asked in again)
    assert {asked.topic for asked in again} == {"lol", "tech"}


async def test_the_menu_and_the_result_know_the_questions_on_his_topics(pool, contents):
    await begun(pool, contents, "lol")
    seen = await walk(pool, contents, "?w?")
    run = await open_run(pool, contents)
    async with pool.connection() as conn:  # a load may have taken them out of practice meanwhile
        await conn.execute(
            "update coach.exercise set status = 'hidden' where id = any(%s)", ([int(a.item[3:]) for a in seen],)
        )
    async with learner_tx(pool, contents, UID, T0) as tx:
        [offer] = await placement.resume(tx, T0)
        [back] = await placement.answer(tx, T0, run.id, 0, 0, 70)
        twice = await placement.answer(tx, T0, run.id, 3, 0, 70)
        result, *_ = await placement.answer(tx, T0, run.id, 0, 1, 70)
    assert data(offer) == menu(run.id, 0, 1) and "3 из 10" in offer.screen.text
    assert isinstance(back, Edit) and twice == [back]
    missed = []
    for asked in seen:
        [row] = await fetch(pool, "select body from coach.exercise where id = %s", int(asked.item[3:]))
        right = next(option for option in row["body"]["options"] if option["right"])
        sentence, answer, why = (
            markup.sentence(row["body"]["sentence"]),
            *map(html.escape, (right["text"], right["why_ru"])),
        )
        missed.append(texts_ru.PLACEMENT_MISSED_LINE.format(sentence=sentence, right=answer, why=why))
    assert markup.section(texts_ru.PLACEMENT_MISSED_HEADER, missed, fold_over=2) in result.screen.text
    assert_telegram_html(result.screen.text)


async def test_a_result_is_told_again_as_it_was_whatever_he_learns_now(pool, contents):
    """A theme may have left his course since, or he may have gone on to another language: why an answer is right stays
    true."""
    await begun(pool, contents, "lol")
    await walk(pool, contents, "??")
    async with learner_tx(pool, contents, UID, T0) as tx:
        run = await placement_runs.open_run(tx)
        await placement.answer(tx, T0, run.id, placement.MENU, placement.ESTIMATE, 50)
        ended = await placement_runs.ended(tx, run.id)
        told = await placement.result_again(tx, ended)
        tx.content = replace(tx.content, tmap=ThemeMap({}, {}))  # every theme ever stored is in ``themes``
        assert await placement.result_again(tx, ended) == told and told.count("•") == 2


@pytest.mark.parametrize("gone", ["its exercise", "its theme"])
async def test_a_test_whose_question_is_gone_is_dropped(pool, contents, gone):
    await begun(pool, contents, "lol")
    await walk(pool, contents, "r")
    run = await open_run(pool, contents)
    async with learner_tx(pool, contents, UID, T0) as tx:
        if gone == "its exercise":
            await placement_runs.save(tx, run.id, run.pl, "ex-999999999")
        else:
            theme_id = (await placement.open_question(tx)).question.item.theme_id
            tmap = tx.content.tmap
            kept = {name: theme for name, theme in tmap.themes.items() if name != theme_id}
            tx.content = replace(tx.content, tmap=ThemeMap(kept, tmap.families))
        assert await placement.open_question(tx) is None
        outs = await placement.answer(tx, T0, run.id, 2, 0, 50)
        assert await placement_runs.open_run(tx) is await placement_runs.ended(tx, run.id) is None and tx.nb is None
    assert texts_ru.PLACEMENT_DROPPED in outs[0].screen.text


async def test_a_load_leaves_what_an_open_test_asked_as_he_saw_it(pool, contents):
    """His tap is graded by the options on his screen, and his result explains the sentences he was asked. What a test
    that is over asked changes in place again, so that the changed one is still one he has met."""
    await begun(pool, contents, "lol")
    [answered] = await walk(pool, contents, "?")
    run, (themes, families) = await open_run(pool, contents), fixture_themes()
    keys = {
        row["key"]: f"ex-{row['id']}" for row in await fetch(pool, "select id, key from coach.exercise order by id")
    }

    async def load(version: str) -> dict[str, str]:
        """The sentence of each item after a load in which every exercise reads another way."""
        exercises = [
            replace(e, sentence=f"{e.sentence} {version}", options=e.options[1:] + e.options[:1])
            for e in fixture_exercises(themes, per_theme=FIXTURE_PER_THEME)
        ]
        async with pool.connection() as conn:
            await replace_content(conn, themes, families, exercises, fixture_placement(themes), T0)
        rows = await fetch(pool, "select id, status, body ->> 'sentence' as said from coach.exercise")
        return {f"ex-{row['id']}": (row["status"], row["said"][-3:]) for row in rows}

    stored = await load("(2)")
    changed = {item for item in keys.values() if stored[item] == ("live", "(2)")}
    assert {*keys.values()} - changed == {answered.item, run.open_item}
    assert stored[run.open_item][0] == "hidden" and [*stored.values()].count(("live", "(2)")) == len(keys)
    async with learner_tx(pool, contents, UID, T0) as tx:
        await placement.answer(tx, T0, run.id, 2, 0, 50)  # the first option was the right one when he was asked
        assert (await placement_runs.open_run(tx)).pl.answers[1].outcome is Outcome.RIGHT
        last = (await placement_runs.open_run(tx)).open_item
        await placement.answer(tx, T0, run.id, placement.MENU, placement.ESTIMATE, 50)
        await tx.conn.execute("delete from coach.sent")
    assert (await load("(3)"))[last] == ("live", "(3)")


# ------------------------------------------------------------------------------------------------- where names are hidden


async def name_what_is_asked(pool, contents) -> None:
    run = await open_run(pool, contents)
    await say(pool, int(run.open_item.removeprefix("ex-")), sentence="Ahri ___ the wave.")


@pytest.mark.parametrize("how", ["he goes on", "a second tap", "the app"])
async def test_an_open_question_that_names_a_game_gives_way_to_another(pool, contents, how):
    """Under a new number, so that what he taps under the old one counts for nothing."""
    await begun(pool, contents, "lol")
    await walk(pool, contents, "r")
    await name_what_is_asked(pool, contents)
    old = await open_run(pool, contents)
    async with learner_tx(pool, contents.hiding_names(), UID, T0) as tx:
        if how == "the app":
            shown = (await placement.open_question(tx)).question.sentence
        else:
            [edit] = await placement.answer(tx, T0, old.id, *((0, 0) if how == "he goes on" else (1, 0)), 50)
            shown = edit.screen.text
        now = await placement_runs.open_run(tx)
        assert await placement.answer(tx, T0, old.id, 2, 0, 50) == [Toast(texts_ru.TOAST_OLD_BUTTON)]
        again = await placement.open_question(tx)
    assert (
        "Ahri"
        in (await fetch(pool, "select body::text as said from coach.exercise where id = %s", int(old.open_item[3:])))[
            0
        ]["said"]
    )
    assert not names_in(shown) and now.id != old.id and now.open_item != old.open_item
    assert (now.pl, now.kind, now.started_at) == (old.pl, old.kind, old.started_at)
    async with learner_tx(pool, contents, UID, T0) as tx:  # where names are shown, he is not asked it once more
        met = f"select {placement_runs.ASKED} as ids"
        row = await (await tx.conn.execute(met, {"learner": tx.learner.id})).fetchone()
        assert {old.open_item, now.open_item} <= {f"ex-{i}" for i in row["ids"]} == await placement_runs.seen_items(tx)
    assert (again.run_id, again.n, again.question.item.id) == (now.id, 2, now.open_item)
    assert how == "the app" or data(edit)[0] == Plc(r=now.id, q=2, o=0).pack()


async def test_no_name_is_asked_or_told_where_names_are_hidden(pool, contents):
    """The games take one turn there, and the result leaves out the question that named one."""
    await gaps_only(pool)
    await begun(pool, contents, "lol", "tech")
    await walk(pool, contents, "?")
    async with pool.connection() as conn:  # every other exercise on the game names it, and the one he has answered too
        await conn.execute(
            """update coach.exercise set body = body || '{"sentence": "Ahri ___ the wave."}'"""
            " where interest = 'lol' and (id % 2 = 0 or id = (select substr(state #>> '{answers,0,item,id}', 4)::bigint"
            " from coach.placement_run))"
        )
    hiding = contents.hiding_names()
    async with learner_tx(pool, hiding, UID, T0) as tx:
        tx.update(interests=("lol", "overwatch", "tech"))
    seen = await walk(pool, hiding, "rrrr?rr?")
    assert [asked.topic for asked in seen[1:]] == ["lol", "tech"] * 3 + ["lol"]
    async with learner_tx(pool, hiding, UID, T0) as tx:
        run = await placement_runs.open_run(tx)
        result, *_ = await placement.answer(tx, T0, run.id, 10, placement.DONT_KNOW, 50)
        ended = await placement_runs.ended(tx, run.id)
        again = await placement.result_again(tx, ended)
    assert not names_in(result.screen.text) and not names_in(again)
    assert again.count("•") == sum(given.outcome is not Outcome.RIGHT for given in ended.pl.answers) - 1
    async with learner_tx(pool, contents, UID, T0) as tx:
        assert names_in(await placement.result_again(tx, ended))


# ------------------------------------------------------------------------------------------------- the app, and the real content


async def test_the_app_asks_on_his_topics_too(harness):
    await gaps_only(harness.pool)
    phone = App(harness).phone()
    await phone.sign_up()
    await phone.put("/start/language", {"language": "en"})
    await phone.put("/start/interests", {"interests": ["lol", "tech"]})
    answer, shown = await phone.post("/test"), []
    while answer["test"]:
        test = answer["test"]
        shown.append(test["sentence"])
        assert (test["n"], test["of"]) == (len(shown), 10)
        option = 0 if TEN[len(shown) - 1] == "r" else None  # the right one of the made-up content is its first
        answer = await phone.post("/test/answer", {"run": test["run"], "n": test["n"], "option": option})
    rows = await fetch(harness.pool, "select body ->> 'sentence' as said, interest from coach.exercise")
    topics = {row["said"]: row["interest"] for row in rows}
    assert [topics[sentence] for sentence in shown] == ["lol", "tech"] * 5
    assert (await phone.next())["sentence"] not in shown


@cache
def courses() -> dict[str, tuple[Any, ...]]:
    """The themes, the exercises and the test's own questions of every language taught, by language."""
    themes, _ = demo_themes()
    found = {"en": (themes, demo_exercises(themes), demo_placement(themes))}
    for lang in pack_languages():
        pack = pack_content(read_pack(lang))
        found[lang] = (pack.themes, pack.exercises, pack.placement)
    return found


def plain(exercise: Exercise) -> bool:
    """It looks like one of the test's own questions and is on a topic."""
    return exercise.kind is ExerciseKind.FILL_GAP and not exercise.contrast and exercise.interest != stock.GENERAL


@pytest.mark.parametrize("hidden", [False, True], ids=["names shown", "names hidden"])
def test_every_topic_has_questions_at_every_level_the_test_asks_at(hidden):
    """In every course, so that the test's own questions are the exception for whoever picked a topic. C2 is above every
    result, so less will do there."""
    topics = {topic: {topic} for topic in INTERESTS if topic != stock.GENERAL}
    if hidden:
        topics = {topic: own for topic, own in topics.items() if topic not in GAMES} | {"games": {*GAMES}}
    for lang, (infos, exercises, questions) in courses().items():
        level_of, found = {info.theme.id: info.theme.level for info in infos}, defaultdict(set)
        easy = {*left_out(level_of)}
        for exercise in exercises:
            if plain(exercise) and exercise.key not in easy and not (hidden and named(exercise)):
                found[exercise.interest].add(exercise.theme_id)
        for level in {question.item.level for question in questions}:
            for topic, own in topics.items():
                there = {t for interest in own for t in found[interest] if level_of[t] is level}
                assert len(there) >= (2 if level is Level.C2 else 3), (lang, level, topic)


def test_what_a_test_leaves_out_is_one_it_would_ask():
    """A number that names no such exercise is a slip of the list."""
    easy = [key for infos, *_ in courses().values() for key in left_out(info.theme.id for info in infos)]
    asked = {exercise.key for _, exercises, _ in courses().values() for exercise in exercises if plain(exercise)}
    assert len(easy) == len({*easy}) == sum(len(numbers) for numbers in level_test._LEFT_OUT.values())
    assert {*easy} <= asked
