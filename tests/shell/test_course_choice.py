"""Choosing a language to learn, and a level and a test in a course that is shorter than English."""

import re
from urllib.parse import unquote

import pytest
from aiogram.methods import EditMessageText, SendMessage

from coach.engine.effects import ThemePassed
from coach.engine.levels import Level
from coach.engine.session import new_notebook
from coach.flow import daily
from coach.render import texts_en, texts_ru
from coach.render.callbacks import Menu, Prof
from coach.store.learners import learner_tx
from tests.shell.conftest import T0, make_learner
from tests.shell.courses import load_courses
from tests.shell.test_onboarding import UID, events, keyboard, layout, learner, notebook, onb, tap, toast

NAMED = re.compile(r"английск|испанск|китайск|English|Spanish|Chinese")


async def to_language(h, code="ru"):
    await h.say(UID, "/start", language_code=code)
    return await tap(h, onb("greeting", "go"))


async def to_level(h, lang):
    await to_language(h)
    await tap(h, onb("language", lang))
    await tap(h, onb("interests", "general"))
    return await tap(h, onb("interests", "done"))


async def to_end(h):
    """From the pace on: one question a day, a zone and a time."""
    await tap(h, onb("questions", "1"))
    await tap(h, onb("zone", "Europe/Moscow"))
    await tap(h, onb("time", "0900"))


async def test_a_language_is_offered_exactly_when_it_has_live_themes(harness):
    await load_courses(harness.pool, T0, "zh")
    assert layout(await to_language(harness)) == [
        [("English", onb("language", "en"))],
        [("中文", onb("language", "zh"))],
        [(texts_ru.BUTTON_LANGUAGE_ES, onb("language", "es")), (texts_ru.BUTTON_LANGUAGE_DE, onb("language", "de"))],
        [(texts_ru.BUTTON_LANGUAGE_FR, onb("language", "fr"))],
    ]
    assert toast(await tap(harness, onb("language", "es"))) == "Скоро. Пока учим английский и китайский."
    assert await events(harness.pool, "language_wanted") == [{"lang": "es"}]
    await tap(harness, onb("language", "zh"))
    row = await learner(harness.pool)
    assert (row["lang"], row["onboarding_step"]) == ("zh", "interests")


@pytest.mark.parametrize("code, module", [("ru", texts_ru), ("en", texts_en)])
async def test_nothing_before_the_choice_promises_one_language(harness, code, module):
    await load_courses(harness.pool, T0, "es", "zh")
    await harness.say(UID, "/start", language_code=code)
    assert harness.last(UID).text == module.ONB_GREETING_LANGUAGES
    assert not NAMED.search(harness.last(UID).text)
    await harness.say(UID, "/help", language_code=code)
    assert module.HELP.format(language=module.LANGUAGE_ANY_OF) == harness.last(UID).text


async def test_with_english_alone_the_greeting_is_the_one_it_was(harness):
    await harness.say(UID, "/start")
    assert harness.last(UID).text == texts_ru.ONB_GREETING


@pytest.mark.parametrize("lang, of", [("en", "английского"), ("es", "испанского"), ("zh", "китайского")])
async def test_the_level_screen_names_his_language_and_the_levels_of_its_course(harness, lang, of):
    await load_courses(harness.pool, T0, "es", "zh")
    calls = await to_level(harness, lang)
    assert f"уровень {of}?" in harness.last(UID).text
    labels = {data: text for text, data in keyboard(calls)}
    assert labels[onb("level", "know")] == f"Я знаю свой уровень ({'A1–C1' if lang == 'en' else 'A1'})"


async def test_one_level_to_name_is_his_without_a_screen_to_pick_it(harness):
    whole = await load_courses(harness.pool, T0, "es")
    await to_level(harness, "es")
    await tap(harness, onb("level", "know"))
    # four themes, so four questions
    assert harness.last(UID).text == texts_ru.ONB_CHECK_OFFER.format(level="A1", questions="4 вопроса")
    assert harness.last(UID).buttons == [onb("check", "1"), onb("check", "0")]
    await tap(harness, onb("check", "0"))
    await to_end(harness)
    nb = await notebook(harness.pool)
    assert nb.level is Level.A1 and set(nb.progress) <= set(whole.of("es").tmap.themes)


async def test_starting_without_the_test_starts_no_higher_than_the_course_ends(harness):
    await load_courses(harness.pool, T0, "es", levels=(Level.A0, Level.A1, Level.A2))
    await to_level(harness, "es")
    await tap(harness, onb("level", "know"))
    await tap(harness, onb("declared", "A2"))
    await load_courses(harness.pool, T0, "es")  # its A2 is gone
    await harness.say(UID, "/start")
    assert harness.last(UID).text == texts_ru.ONB_CHECK_OFFER.format(level="A1", questions="4 вопроса")
    await tap(harness, onb("check", "0"))
    assert (await notebook(harness.pool)).level is Level.A1


async def test_a_forged_level_above_the_course_is_an_old_button(harness):
    await load_courses(harness.pool, T0, "es", levels=(Level.A0, Level.A1, Level.A2))
    await to_level(harness, "es")
    await tap(harness, onb("level", "know"))
    assert harness.last(UID).buttons == [onb("declared", "A1"), onb("declared", "A2")]
    assert toast(await tap(harness, onb("declared", "B1"))) == texts_ru.TOAST_OLD_BUTTON
    assert (await learner(harness.pool))["declared_level"] is None


async def test_a_course_of_a0_alone_has_no_level_to_name(harness):
    await load_courses(harness.pool, T0, "es", levels=(Level.A0,))
    await to_level(harness, "es")
    assert harness.last(UID).buttons == [onb("level", "beginner"), onb("level", "unsure")]
    assert toast(await tap(harness, onb("level", "know"))) == texts_ru.TOAST_OLD_BUTTON


async def test_a_course_without_a_test_offers_none(harness):
    await load_courses(harness.pool, T0, "es", placement=False)
    await to_level(harness, "es")
    assert harness.last(UID).buttons == [onb("level", "beginner"), onb("level", "know")]
    assert toast(await tap(harness, onb("level", "unsure"))) == texts_ru.TOAST_OLD_BUTTON
    await tap(harness, onb("level", "know"))
    assert (await notebook(harness.pool)).level is Level.A1


async def test_the_profile_of_a_course_without_a_test_says_so(harness):
    whole = await load_courses(harness.pool, T0, "es", placement=False)
    await make_learner(harness.pool, whole, nb=new_notebook(Level.A1, whole.of("es").tmap), lang="es")
    await harness.say(UID, "/menu")
    await tap_profile(harness, "retake", "1")
    assert harness.last(UID).text == texts_ru.PROFILE_NO_TEST


async def tap_profile(h, k, v):
    return await h.tap(UID, Prof(k=k, v=v).pack(), message_id=h.last(UID).message_id)


async def run_test(h, *, right):
    """Answer the open test to its end; the questions' texts."""
    seen = []
    while (shown := h.last(UID)).text.startswith("🧭 <b>Калибровка</b>"):
        seen.append(shown.text)
        # the first option is the right one, the last "I don't know"
        await tap(h, shown.buttons[0 if right else -1])
    return seen


@pytest.mark.parametrize("lang", ["es", "zh"])
@pytest.mark.parametrize("right, level", [(True, Level.A1), (False, Level.A0)])
async def test_the_test_of_a_short_course_asks_its_own_questions_and_ends_within_it(harness, lang, right, level):
    await load_courses(harness.pool, T0, "es", "zh")
    await to_level(harness, lang)
    await tap(harness, onb("level", "unsure"))
    seen = await run_test(harness, right=right)
    assert len(seen) == 4 and all(f"· {n}/4" in text for n, text in enumerate(seen, 1)), seen
    assert all(f"{lang}-a" in text for text in seen)
    assert (await notebook(harness.pool)).level is level


async def test_a_short_course_can_be_tested_again_and_again(harness):
    whole = await load_courses(harness.pool, T0, "es")
    nb = new_notebook(Level.A1, whole.of("es").tmap)
    await make_learner(harness.pool, whole, nb=nb, lang="es")
    for _ in range(4):  # three questions a theme, so the fourth run has seen them all
        await harness.say(UID, "/menu")
        await tap_profile(harness, "retake", "1")
        assert len(await run_test(harness, right=True)) == 4
        harness.clock.now = harness.clock.now.replace(year=harness.clock.now.year + 1)


async def test_the_picker_of_the_resumed_test_ends_at_the_course_s_last_level(harness):
    await load_courses(harness.pool, T0, "es")
    await to_level(harness, "es")
    await tap(harness, onb("level", "unsure"))
    await harness.say(UID, "/start")
    pick = next(d for d, text in zip(harness.last(UID).buttons, harness.last(UID).labels) if "ыбрать" in text)
    await tap(harness, pick)
    assert harness.last(UID).labels == ["A0", "A1"]


@pytest.mark.parametrize("lang", ["en", "es"])
async def test_a_topic_of_his_own_is_for_english_only(harness, lang):
    await load_courses(harness.pool, T0, "es")
    await to_language(harness)
    await tap(harness, onb("language", lang))
    custom = onb("interests", "custom")
    assert (custom in harness.last(UID).buttons) is (lang == "en")
    if lang == "es":
        assert toast(await tap(harness, custom)) == texts_ru.TOAST_OLD_BUTTON
        assert (await learner(harness.pool))["waiting_for"] is None


@pytest.mark.parametrize("lang", ["en", "es"])
async def test_the_profile_offers_a_topic_of_his_own_in_english_only(harness, lang):
    whole = await load_courses(harness.pool, T0, "es")
    nb = new_notebook(Level.A1, whole.of(lang).tmap)
    await make_learner(harness.pool, whole, nb=nb, lang=lang)
    await harness.say(UID, "/menu")
    await tap_profile(harness, "int", "menu")
    custom = Prof(k="int", v="custom").pack()
    assert (custom in harness.last(UID).buttons) is (lang == "en")
    if lang == "es":
        await tap_profile(harness, "int", "custom")
        assert (await learner(harness.pool))["waiting_for"] is None


async def test_help_and_the_invitation_name_the_language_he_learns(harness):
    whole = await load_courses(harness.pool, T0, "zh")
    nb = new_notebook(Level.A0, whole.of("zh").tmap)
    await make_learner(harness.pool, whole, nb=nb, lang="zh")
    await harness.say(UID, "/help")
    assert "курс китайского" in harness.last(UID).text
    await harness.say(UID, "/menu")
    await harness.tap(UID, Menu(k="friends").pack(), message_id=harness.last(UID).message_id)
    invite = harness.calls[-1] if isinstance(harness.calls[-1], SendMessage | EditMessageText) else harness.calls[-2]
    urls = [b.url for row in invite.reply_markup.inline_keyboard for b in row if b.url]
    assert any("Тренирую китайский" in unquote(url) for url in urls)


async def test_the_offer_of_english_explanations_is_for_those_who_learn_english(pool, contents):
    whole = await load_courses(pool, T0, "es", levels=(Level.B2,))
    await make_learner(pool, whole, nb=new_notebook(Level.B2, whole.of("es").tmap), lang="es")
    async with learner_tx(pool, contents, UID, T0) as tx:
        await daily.present_effects(tx, [ThemePassed("es-b2-t1", None)], cause="level_finished")
        assert not tx.learner.english_offered
