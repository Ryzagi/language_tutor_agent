"""A language left without a live theme while learners learn it, a notebook that holds the themes of other languages, and
a placement test whose questions or themes left the content."""

from dataclasses import replace
from datetime import timedelta

import pytest

from coach.content.fixture import fixture_exercises, fixture_placement, fixture_themes
from coach.engine.adopt import full, thin
from coach.engine.codec import notebook_from_json
from coach.engine.levels import Level
from coach.engine.notebook import ExerciseRequest, Purpose, SideKind, ThemeState, progress_of, with_progress
from coach.engine.session import begin_day, new_notebook, set_level
from coach.render import texts_en, texts_ru
from coach.render.callbacks import Easy, Hard, Later, Menu, Misc, More, Next, Prof
from coach.store.content import replace_content
from coach.store.learners import learner_tx
from tests.shell.conftest import T0, make_learner
from tests.shell.courses import course_families, course_placement, course_themes, load_courses
from tests.shell.test_course_choice import run_test, to_level
from tests.shell.test_onboarding import UID, learner, notebook, onb, tap, toast

ONE = "es-a0-t1"
AWAY = texts_ru.COURSE_AWAY.format(language="испанского")
GONE = texts_ru.ONB_COURSE_AWAY.format(language="испанского")


async def stored(pool):
    """His notebook as it is stored, and its map version."""
    async with pool.connection() as conn:
        query = "select n.body, n.map_version from coach.notebook n"
        row = await (await conn.execute(query)).fetchone()
    return notebook_from_json(row["body"]), row["map_version"]


async def spanish(pool):
    """The content with Spanish, and a learner of it with progress on its first theme."""
    whole = await load_courses(pool, T0, "es")
    nb = new_notebook(Level.A0, whole.of("es").tmap)
    nb = with_progress(nb, replace(progress_of(nb, ONE), counter=5, main_answers=9))
    await make_learner(pool, whole, nb=nb, lang="es")
    return whole, nb


# After onboarding


async def test_progress_outlives_a_load_without_the_language(pool, contents):
    whole, nb = await spanish(pool)
    await load_courses(pool, T0)
    async with learner_tx(pool, contents, UID, T0) as tx:
        assert tx.course_away and tx.nb == nb
    assert await stored(pool) == (nb, whole.map_version)
    back = await load_courses(pool, T0, "es", levels=(Level.A0, Level.A1, Level.A2))
    async with learner_tx(pool, contents, UID, T0) as tx:
        assert not tx.course_away and set(tx.nb.progress) == set(back.of("es").tmap.themes)
    held, version = await stored(pool)
    assert (progress_of(held, ONE).counter, progress_of(held, ONE).main_answers) == (5, 9)
    assert version == back.map_version


async def test_what_changes_while_the_language_is_away_is_kept_with_the_old_map_version(pool, contents):
    whole, nb = await spanish(pool)
    await load_courses(pool, T0)
    async with pool.connection() as conn:
        await conn.execute("update coach.learner set pending_freezes = 1")
    async with learner_tx(pool, contents, UID, T0):
        pass
    held, version = await stored(pool)
    assert held.streak.freezes == nb.streak.freezes + 1 and replace(held, streak=nb.streak) == nb
    assert version == whole.map_version


async def test_his_days_stand_still_while_the_language_is_away(harness):
    await spanish(harness.pool)
    await harness.tick()
    await harness.drain()
    question = harness.last(UID)
    before = (await stored(harness.pool))[0]
    await load_courses(harness.pool, T0)
    for _ in range(12):
        harness.clock.advance(timedelta(hours=20))
        assert (await harness.tick()).questions == 0
        assert await harness.drain() == 0  # no question, no reminder, no notice, no weekly note
    assert (await stored(harness.pool))[0] == before
    row = await learner(harness.pool)
    assert not row["quiet"] and row["next_boundary_at"] > harness.clock.now
    await tap(harness, question.buttons[0])
    assert harness.last(UID).text == AWAY and (await stored(harness.pool))[0] == before
    await load_courses(harness.pool, T0, "es")
    harness.clock.set(row["next_boundary_at"])
    assert (await harness.tick()).questions == 1
    held = (await stored(harness.pool))[0]
    assert (held.day, held.missed_days) == (before.day + 1, before.missed_days + 1)


@pytest.mark.parametrize(
    "data",
    [
        Menu(k="today").pack(),
        Menu(k="plan").pack(),
        Menu(k="stats").pack(),
        Misc(k="themes", v="0").pack(),
        Next().pack(),
        Later().pack(),
        More().pack(),
        Hard().pack(),
        Easy().pack(),
        *(Prof(k=k, v="menu").pack() for k in ("q", "lvl", "fin")),
        Prof(k="q", v="3").pack(),
        Prof(k="lvl", v="A1").pack(),
        Prof(k="retake", v="1").pack(),
        Misc(k="missed", v="fewer").pack(),
    ],
)
@pytest.mark.parametrize("quiet", [False, True])
async def test_whatever_needs_his_course_says_that_it_is_being_updated(harness, data, quiet):
    _, nb = await spanish(harness.pool)
    await load_courses(harness.pool, T0)
    if quiet:
        async with harness.pool.connection() as conn:
            await conn.execute("update coach.learner set quiet = true")
    harness.clock.advance(timedelta(days=2))
    await harness.say(UID, "/menu")
    await tap(harness, data)
    assert [shown.text for shown in harness.chat(UID)] == [texts_ru.MENU, AWAY]
    assert (await stored(harness.pool))[0] == nb


async def test_what_does_not_need_the_course_still_works(harness):
    await spanish(harness.pool)
    await load_courses(harness.pool, T0)
    await harness.say(UID, "/profile")
    assert harness.last(UID).text != AWAY
    for data in (Prof(k="pause", v="1"), Prof(k="time", v="1000"), Prof(k="lang", v="en"), Menu(k="words")):
        await tap(harness, data.pack())
        assert harness.last(UID).text != AWAY, data
    await tap(harness, Prof(k="pause", v="0").pack())
    assert [shown.text for shown in harness.chat(UID)][-2:] == [texts_ru.PROFILE_RESUMED, AWAY]
    await harness.say(UID, "/friends")
    assert harness.last(UID).text != AWAY


async def test_the_message_is_in_his_interface_language(harness):
    await spanish(harness.pool)
    await load_courses(harness.pool, T0)
    async with harness.pool.connection() as conn:
        await conn.execute("update coach.learner set language_code = 'en'")
    await harness.say(UID, "/today", language_code="en")
    assert harness.last(UID).text == texts_en.COURSE_AWAY.format(language="Spanish")


@pytest.mark.parametrize("step", ["interests", "level"])
async def test_a_switch_of_the_interface_on_the_greeting_tells_it_in_the_new_language(harness, step):
    await load_courses(harness.pool, T0, "es")
    await to_level(harness, "es")
    async with harness.pool.connection() as conn:
        await conn.execute("update coach.learner set onboarding_step = %s", (step,))
    await load_courses(harness.pool, T0)
    shown = len(harness.chat(UID))
    await harness.tap(UID, onb("greeting", "en"), message_id=harness.chat(UID)[0].message_id)
    told = texts_en.ONB_COURSE_AWAY.format(language="Spanish")
    assert [s.text for s in harness.chat(UID)][shown:] == [told, texts_en.ONB_LANGUAGE]
    assert (await learner(harness.pool))["onboarding_step"] == "language"


async def test_the_settings_can_be_told_while_the_language_is_away(harness):
    await load_courses(harness.pool, T0, "es")
    await to_level(harness, "es")
    await tap(harness, onb("level", "beginner"))
    nb = await notebook(harness.pool)
    async with harness.pool.connection() as conn:  # his first questions are done
        await conn.execute("update coach.learner set setup_step = 'questions'")
    await load_courses(harness.pool, T0)
    for key, value in (("questions", "3"), ("time", "0900"), ("zone", "Europe/Moscow")):
        await tap(harness, onb(key, value))
    assert harness.last(UID).text == texts_ru.ONB_DONE.format(time="09:00")
    assert (await learner(harness.pool))["setup_step"] is None
    assert set((await notebook(harness.pool)).progress) == set(nb.progress)


async def test_an_open_retake_waits_for_the_language(harness):
    await spanish(harness.pool)
    await harness.say(UID, "/profile")
    await tap(harness, Prof(k="retake", v="1").pack())
    question = harness.last(UID)
    await load_courses(harness.pool, T0)
    await tap(harness, question.buttons[0])
    assert harness.last(UID).text == AWAY
    await load_courses(harness.pool, T0, "es")
    await harness.tap(UID, question.buttons[0], message_id=question.message_id)
    shown = next(s for s in harness.chat(UID) if s.message_id == question.message_id)
    assert "· 2/4" in shown.text


# During onboarding


async def at_interests(h):
    await to_level(h, "es")
    async with h.pool.connection() as conn:
        await conn.execute("update coach.learner set onboarding_step = 'interests'")


async def at_level(h):
    await to_level(h, "es")


async def at_declared(h):
    await to_level(h, "es")
    await tap(h, onb("level", "know"))


async def in_the_test(h):
    await to_level(h, "es")
    await tap(h, onb("level", "unsure"))
    await tap(h, h.last(UID).buttons[0])


@pytest.mark.parametrize("arrive", [at_interests, at_level, at_declared, in_the_test])
@pytest.mark.parametrize("act", ["tap", "/start"])
async def test_before_his_notebook_he_picks_a_language_again(harness, arrive, act):
    await load_courses(harness.pool, T0, "es")
    await arrive(harness)
    await load_courses(harness.pool, T0)
    data = onb("interests", "done") if arrive is at_interests else harness.last(UID).buttons[0]
    await (tap(harness, data) if act == "tap" else harness.say(UID, "/start"))
    texts = [shown.text for shown in harness.chat(UID)]
    assert texts[-2:] == [GONE, texts_ru.ONB_LANGUAGE]
    row = await learner(harness.pool)
    assert (row["onboarding_step"], row["declared_level"]) == ("language", None)
    await tap(harness, onb("language", "en"))  # his interests stay picked
    await tap(harness, onb("interests", "done"))
    await tap(harness, onb("level", "unsure"))
    assert "· 1/10" in harness.last(UID).text  # a new test, of English


# A notebook of the same map version with other themes


async def test_an_english_notebook_that_holds_other_languages_themes_is_mended(pool, content, contents):
    whole = await load_courses(pool, T0, "es", "zh")
    nb = new_notebook(Level.B1, whole.tmap)  # what the code from before there were languages made of it
    mine = next(theme_id for theme_id in content.tmap.themes if progress_of(nb, theme_id).state is ThemeState.ACTIVE)
    nb = with_progress(nb, replace(progress_of(nb, mine), counter=4))
    nb = with_progress(nb, replace(progress_of(nb, "es-a1-t1"), state=ThemeState.ACTIVE, started_on=1))
    nb = begin_day(nb, whole.tmap)[0]
    await make_learner(pool, whole, nb=nb)
    async with learner_tx(pool, contents, UID, T0) as tx:
        assert set(tx.nb.progress) == set(content.tmap.themes) and progress_of(tx.nb, mine).counter == 4
        set_level(tx.nb, tx.content.tmap, Level.A2)
        mended = tx.nb
    assert await stored(pool) == (thin(mended, content.tmap), whole.map_version)
    async with learner_tx(pool, contents, UID, T0) as tx:
        assert tx.nb == mended and not tx._calls


async def test_a_notebook_that_lacks_a_theme_of_its_map_is_given_it(pool, content, contents):
    nb = new_notebook(Level.B1, content.tmap)
    lost = next(theme_id for theme_id, p in nb.progress.items() if p.state is ThemeState.ASSUMED_KNOWN)
    short = replace(nb, progress={theme_id: p for theme_id, p in nb.progress.items() if theme_id != lost})
    await make_learner(pool, content, nb=short)
    async with learner_tx(pool, contents, UID, T0) as tx:
        assert tx.nb == nb and not tx._calls
    assert full((await stored(pool))[0], content.tmap) == nb


async def test_an_open_question_on_an_untouched_theme_the_map_loses_gives_way_to_the_next(harness, content):
    """All that is known of the theme is that a question on it is open, so his stored notebook must name it: a load
    that retires it closes the question, and his day goes on."""
    nb = begin_day(new_notebook(Level.B1, content.tmap), content.tmap)[0]
    gone = next(theme_id for theme_id, p in nb.progress.items() if p.state is ThemeState.ASSUMED_KNOWN)
    check = ExerciseRequest(gone, Purpose.SPOT_CHECK, side_kind=SideKind.SPOT_CHECK, serial=nb.serial + 1)
    nb = replace(nb, serial=nb.serial + 1, today=replace(nb.today, served_side=1, open=check))
    await make_learner(harness.pool, content, nb=nb)
    async with learner_tx(harness.pool, harness.contents, UID, T0) as tx:
        tx.nb = replace(tx.nb, move_down_offered=True)  # any change stores it in the short form
    held, _ = await stored(harness.pool)
    assert gone in held.progress and len(held.progress) < len(nb.progress)
    await harness.say(UID, "/today")
    asked = harness.last(UID)
    themes, families = fixture_themes()
    kept = [
        replace(i, theme=replace(i.theme, prerequisites=tuple(p for p in i.theme.prerequisites if p != gone)))
        for i in themes
        if i.theme.id != gone
    ]
    exercises = [e for e in fixture_exercises(themes, per_theme=12) if e.theme_id != gone]
    placement = [q for q in fixture_placement(themes) if q.item.theme_id != gone]
    async with harness.pool.connection() as conn:
        await replace_content(conn, kept, families, exercises, placement, T0)
    assert toast(await harness.tap(UID, asked.buttons[0], message_id=asked.message_id)) == texts_ru.TOAST_EXPIRED
    after = (await stored(harness.pool))[0]
    assert gone not in after.progress and (after.today.open is None or after.today.open.theme_id != gone)
    assert after.today.skipped == 1


# A test whose questions left the content


async def load_changed(pool, lang, *, themes=False):
    """Load the content again with every placement question of ``lang`` under a new id, and with ``themes`` every theme
    of it as well: what a test under way names is gone, and there is a whole test to take instead."""
    held = {"en": fixture_themes()[0], "es": course_themes("es")}
    asked = {"en": fixture_placement(held["en"]), "es": course_placement(held["es"])}
    mark = "-n" if themes else ""
    if themes:
        held[lang] = [
            replace(i, theme=replace(i.theme, id=f"{i.theme.id}-n", prerequisites=(), tags=())) for i in held[lang]
        ]
    asked[lang] = [
        replace(q, item=replace(q.item, id=f"{q.item.id}-new", theme_id=f"{q.item.theme_id}{mark}"))
        for q in asked[lang]
    ]
    families = {**fixture_themes()[1], **course_families(course_themes("es"))}
    async with pool.connection() as conn:
        await replace_content(conn, [*held["en"], *held["es"]], families, [], [*asked["en"], *asked["es"]], T0)


@pytest.mark.parametrize("lang", ["en", "es"])
@pytest.mark.parametrize("themes", [False, True])
@pytest.mark.parametrize("answers", [0, 1])
@pytest.mark.parametrize("act", ["answer", "doubled", "/start", "continue", "second"])
async def test_a_first_test_whose_questions_are_gone_is_offered_again(harness, lang, themes, answers, act):
    await load_courses(harness.pool, T0, "es")
    await to_level(harness, lang)
    await tap(harness, onb("level", "unsure"))
    first = harness.last(UID).buttons[1]
    if answers:
        await tap(harness, first)
    await harness.say(UID, "/start")  # the resume menu
    menu = harness.last(UID).buttons
    question = next(s for s in harness.chat(UID) if s.text.startswith("🧭 <b>Калибровка</b>")).buttons[1]
    await load_changed(harness.pool, lang, themes=themes)
    # "second": the estimate so far after an answer, picking a level before one
    data = {"answer": question, "doubled": first, "continue": menu[0], "second": menu[1]}
    await (harness.say(UID, "/start") if act == "/start" else tap(harness, data[act]))
    texts = [shown.text for shown in harness.chat(UID)]
    assert texts_ru.PLACEMENT_DROPPED in texts
    assert harness.last(UID).buttons == [onb("level", v) for v in ("beginner", "know", "unsure")]
    row = await learner(harness.pool)
    assert (row["onboarding_step"], row["declared_level"]) == ("level", None)
    assert toast(await tap(harness, question)) == texts_ru.TOAST_OLD_BUTTON
    await tap(harness, onb("level", "unsure"))
    assert len(await run_test(harness, right=True)) == (10 if lang == "en" else 4)
    assert (await notebook(harness.pool)) is not None


@pytest.mark.parametrize("act", ["answer", "profile"])
async def test_a_retake_whose_questions_are_gone_is_offered_again(harness, act):
    await spanish(harness.pool)
    await harness.say(UID, "/profile")
    retake = Prof(k="retake", v="1").pack()
    await tap(harness, retake)
    await tap(harness, harness.last(UID).buttons[0])
    question = harness.last(UID).buttons[0]
    await load_changed(harness.pool, "es")
    if act == "answer":
        await tap(harness, question)
        assert (harness.last(UID).text, harness.last(UID).buttons) == (texts_ru.PLACEMENT_DROPPED, [retake])
    await tap(harness, retake)
    assert len(await run_test(harness, right=True)) == 4
