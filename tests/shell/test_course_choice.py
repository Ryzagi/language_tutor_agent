"""Choosing a language to learn, and a level and a test in a course that is shorter than English."""

import re
from urllib.parse import unquote

import pytest
from aiogram.methods import EditMessageText, SendMessage

from coach.content.languages import level_label
from coach.content.model import INTERESTS
from coach.content.packs import read_pack
from coach.engine.effects import LevelChanged, LevelUpCheckOffer, MoveDownOffer, ThemePassed
from coach.engine.levels import Level
from coach.engine.session import new_notebook
from coach.flow import daily, onboarding
from coach.render import cards, texts_en, texts_ru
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


@pytest.mark.parametrize("code, other", [("ru", texts_en), ("en", texts_ru)])
async def test_the_greeting_promises_none_once_it_has_turned_into_the_other_interface_language(harness, code, other):
    await load_courses(harness.pool, T0, "es", "zh")
    await harness.say(UID, "/start", language_code=code)
    greeting = harness.last(UID)
    await tap(harness, onb("greeting", "go"))
    await harness.tap(UID, greeting.buttons[1], message_id=greeting.message_id)
    assert harness.chat(UID)[0].text == other.ONB_GREETING_LANGUAGES


async def test_with_english_alone_the_greeting_is_the_one_it_was(harness):
    await harness.say(UID, "/start")
    assert harness.last(UID).text == texts_ru.ONB_GREETING


@pytest.mark.parametrize("lang, of", [("en", "английского"), ("es", "испанского"), ("zh", "китайского")])
async def test_the_level_screen_names_his_language_and_the_levels_of_its_course(harness, lang, of):
    await load_courses(harness.pool, T0, "es", "zh")
    calls = await to_level(harness, lang)
    assert f"уровень {of}?" in harness.last(UID).text
    labels = {data: text for text, data in keyboard(calls)}
    named = {"en": "A1–C1", "es": "A1", "zh": "HSK 2"}[lang]
    assert labels[onb("level", "know")] == f"Я знаю свой уровень ({named})"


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


@pytest.mark.parametrize("lang", ["en", "es", "zh"])
async def test_the_sign_up_offers_the_interests_his_course_has_sentences_on(harness, lang):
    """Every pack holds sentences on travel, so every course offers that button."""
    await load_courses(harness.pool, T0, "es", "zh")
    await to_language(harness)
    await tap(harness, onb("language", lang))
    assert onb("interests", "travel") in harness.last(UID).buttons
    assert onb("interests", "medicine") in harness.last(UID).buttons


async def test_the_sign_up_hides_an_interest_his_course_has_no_sentences_on(harness, monkeypatch):
    """A pack with no sentence on an interest does not offer it: that button would change nothing for its learner."""
    monkeypatch.setattr(onboarding, "_PACK_UNWRITTEN", {"es": frozenset({"travel"})})
    await load_courses(harness.pool, T0, "es", "zh")
    await to_language(harness)
    await tap(harness, onb("language", "es"))
    travel = onb("interests", "travel")
    assert travel not in harness.last(UID).buttons
    assert onb("interests", "medicine") in harness.last(UID).buttons
    assert toast(await tap(harness, travel)) == texts_ru.TOAST_OLD_BUTTON
    assert (await learner(harness.pool))["interests"] == []


@pytest.mark.parametrize("lang", ["en", "es", "zh"])
async def test_the_profile_offers_the_interests_his_course_has_sentences_on(harness, lang):
    whole = await load_courses(harness.pool, T0, "es", "zh")
    nb = new_notebook(Level.A1, whole.of(lang).tmap)
    await make_learner(harness.pool, whole, nb=nb, lang=lang)
    before = (await learner(harness.pool))["interests"]
    await harness.say(UID, "/menu")
    await tap_profile(harness, "int", "menu")
    assert "travel" not in before
    assert Prof(k="int", v="travel").pack() in harness.last(UID).buttons
    assert Prof(k="int", v="medicine").pack() in harness.last(UID).buttons
    await tap_profile(harness, "int", "travel")
    assert "travel" in (await learner(harness.pool))["interests"]


async def test_the_profile_hides_an_interest_his_course_has_no_sentences_on(harness, monkeypatch):
    monkeypatch.setattr(onboarding, "_PACK_UNWRITTEN", {"es": frozenset({"travel"})})
    whole = await load_courses(harness.pool, T0, "es", "zh")
    nb = new_notebook(Level.A1, whole.of("es").tmap)
    await make_learner(harness.pool, whole, nb=nb, lang="es")
    before = (await learner(harness.pool))["interests"]
    await harness.say(UID, "/menu")
    await tap_profile(harness, "int", "menu")
    assert Prof(k="int", v="travel").pack() not in harness.last(UID).buttons
    assert Prof(k="int", v="medicine").pack() in harness.last(UID).buttons
    await tap_profile(harness, "int", "travel")
    assert (await learner(harness.pool))["interests"] == before


def test_a_pack_s_course_offers_the_interests_it_has_sentences_on():
    """What the screens offer for a pack is what its stock files hold sentences on, travel among them."""
    from coach.flow.onboarding import interests_offered

    class Of:
        def __init__(self, lang: str) -> None:
            self.lang = lang

    assert interests_offered(Of("en")) == INTERESTS  # type: ignore[arg-type]
    for lang in ("es", "zh"):
        held = {item["interest"] for item in read_pack(lang).items("exercises")}
        assert set(interests_offered(Of(lang))) == held  # type: ignore[arg-type]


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


HSK = ["HSK 1", "HSK 2", "HSK 3", "HSK 4", "HSK 5", "HSK 6", "HSK 7-9"]


@pytest.mark.parametrize("level, name", list(zip(Level, HSK, strict=True)))
def test_a_level_of_the_chinese_course_is_named_by_an_hsk_step(level, name):
    assert level_label("zh", level) == name
    assert level_label("en", level) == level_label("es", level) == level_label("de", level) == level.label


async def test_a_learner_of_chinese_names_his_level_and_is_told_it_in_hsk(harness):
    await load_courses(harness.pool, T0, "zh", levels=(Level.A0, Level.A1, Level.A2))
    await to_level(harness, "zh")
    await tap(harness, onb("level", "know"))
    shown = harness.last(UID)
    assert shown.labels == ["HSK 2", "HSK 3"] and shown.buttons == [onb("declared", "A1"), onb("declared", "A2")]
    await tap(harness, onb("declared", "A1"))
    assert harness.last(UID).text == texts_ru.ONB_CHECK_OFFER.format(level="HSK 2", questions="6 вопросов")
    await tap(harness, onb("check", "1"))
    await harness.say(UID, "/start")  # the test left open: its menu names the level he gave
    assert "HSK 2" in " ".join(harness.last(UID).labels) and "A1" not in " ".join(harness.last(UID).labels)
    pick = next(d for d, text in zip(harness.last(UID).buttons, harness.last(UID).labels) if "ыбрать" in text)
    await tap(harness, pick)
    assert harness.last(UID).labels == ["HSK 1", "HSK 2", "HSK 3"]
    await tap(harness, harness.last(UID).buttons[1])
    assert (await notebook(harness.pool)).level is Level.A1
    assert any(texts_ru.PLACEMENT_CHOSEN.format(level="HSK 2") in said.text for said in harness.chat(UID))


@pytest.mark.parametrize("lang, named", [("zh", "HSK 2"), ("es", "A1")])
async def test_the_result_of_the_test_names_the_level_as_his_course_does(harness, lang, named):
    await load_courses(harness.pool, T0, "es", "zh")
    await to_level(harness, lang)
    await tap(harness, onb("level", "unsure"))
    await run_test(harness, right=True)
    assert any(texts_ru.PLACEMENT_RESULT.format(level=named) in said.text for said in harness.chat(UID))
    (finished,) = await events(harness.pool, "placement_finished")
    assert finished["level"] == "A1"  # the analytics keep the level itself


@pytest.mark.parametrize("lang, now, other", [("zh", "HSK 2", "HSK 1"), ("es", "A1", "A0")])
async def test_the_profile_and_the_plan_name_the_level_as_his_course_does(harness, lang, now, other):
    whole = await load_courses(harness.pool, T0, "es", "zh")
    await make_learner(harness.pool, whole, nb=new_notebook(Level.A1, whole.of(lang).tmap), lang=lang)
    await harness.say(UID, "/menu")
    menu = harness.last(UID).message_id
    await harness.tap(UID, Menu(k="plan").pack(), message_id=menu)
    plan = harness.last(UID).text
    assert texts_ru.PLAN_LEVEL.format(level=now) in plan and f"{now}: тем освоено" in plan
    await harness.say(UID, "/menu")
    await harness.tap(UID, Menu(k="profile").pack(), message_id=harness.last(UID).message_id)
    assert f"<b>{now}</b>" in harness.last(UID).text
    await tap_profile(harness, "lvl", "menu")
    shown = harness.last(UID)
    assert texts_ru.PROFILE_LEVEL.format(level=now) in shown.text
    levels = {text: data for data, text in zip(shown.buttons, shown.labels) if data.startswith("pf:lvl:")}
    assert (
        levels[other] == Prof(k="lvl", v=f"{lang}-A0").pack()
    )  # the button says his course's name, its data the level


async def test_an_offer_and_a_change_of_level_name_it_as_his_course_does(pool, contents):
    whole = await load_courses(pool, T0, "es", "zh", levels=(Level.A0, Level.A1, Level.A2))
    await make_learner(pool, whole, nb=new_notebook(Level.A1, whole.of("zh").tmap), lang="zh")
    async with learner_tx(pool, contents, UID, T0) as tx:
        t = texts_ru
        down = cards.effect_screen(tx, MoveDownOffer(Level.A0), cause="day")
        assert down is not None and down.text == t.MOVE_DOWN_OFFER.format(to="HSK 1", level="HSK 2")
        up = cards.effect_screen(tx, LevelUpCheckOffer(Level.A2), cause="day")
        assert up is not None and up.text == t.LEVEL_UP_OFFER.format(to="HSK 3")
        moved = cards.effect_screen(tx, LevelChanged(Level.A1, Level.A2), cause="level_finished")
        assert moved is not None and moved.text == t.LEVEL_FINISHED.format(old="HSK 2", new="HSK 3")
