"""How a Chinese question, its explanation and a placement question draw their readings."""

from dataclasses import replace

import pytest

from coach.content.model import Exercise, ExerciseKind, Option, PlacementQuestion
from coach.engine.levels import Level
from coach.engine.placement import PlacementItem
from coach.flow import placement
from coach.render import texts_ru
from coach.render.exercise import expired_screen, explanation_screen, question_screen
from tests.shell.telegram_html import assert_telegram_html


def opt(text, reading, tag=None):
    return Option(text, tag is None, tag, f"почему {text}", f"why {text}", reading)


SHORT = (opt("是", "shì"), opt("有", "yǒu", "zh-a"), opt("在", "zài", "zh-b"))
LONG = (opt("我是学生。", "Wǒ shì xuésheng."), opt("我有学生。", "Wǒ yǒu xuésheng.", "zh-a"))
EX = Exercise(
    id=1,
    key="k",
    theme_id="zh-a0-t1",
    kind=ExerciseKind.FILL_GAP,
    interest="general",
    contrast=False,
    sentence="我___学生。",
    full_sentence="我是学生。",
    options=SHORT,
    translation_ru="Я студент.",
    gloss="学生 xuésheng — студент",
    term_en=None,
    reading="Wǒ ___ xuésheng.",
    full_reading="Wǒ shì xuésheng.",
)


def question(ex, level):
    screen = question_screen(ex, 1, level=level, rule_button=False, t=texts_ru)
    assert_telegram_html(screen.text)
    return screen


def labels(screen):
    return [[b.text for b in row] for row in screen.rows]


@pytest.mark.parametrize("level", [Level.A0, Level.A1])
def test_a_beginner_s_question_shows_the_reading_under_the_sentence_and_beside_each_option(level):
    screen = question(EX, level)
    assert "<blockquote>我<b>_____</b>学生。\nWǒ <b>_____</b> xuésheng.</blockquote>" in screen.text
    assert labels(screen)[:3] == [["是 · shì"], ["有 · yǒu"], ["在 · zài"]]


def test_an_option_too_wide_for_a_button_with_its_reading_is_listed():
    screen = question(replace(EX, options=LONG), Level.A0)
    assert "<b>A</b>  我是学生。 · Wǒ shì xuésheng.\n<b>B</b>  我有学生。 · Wǒ yǒu xuésheng." in screen.text
    assert labels(screen)[0] == ["A", "B"]


@pytest.mark.parametrize("reading, listed", [("abcdefghijk", False), ("abcdefghijkl", True)])
def test_a_character_takes_the_place_of_two_letters_on_a_button(reading, listed):
    options = (opt("是是是", reading), opt("有", "yǒu", "zh-a"))  # 6 + 3 + 11 = 20
    assert (labels(question(replace(EX, options=options), Level.A0))[0] == ["A", "B"]) is listed


def test_from_a2_the_question_hides_every_reading_and_the_options_are_listed():
    screen = question(EX, Level.A2)
    assert "学生。\n<tg-spoiler>Wǒ <b>_____</b> xuésheng.</tg-spoiler></blockquote>" in screen.text
    assert "<b>A</b>  是 · <tg-spoiler>shì</tg-spoiler>" in screen.text
    assert labels(screen)[0] == ["A", "B", "C"]


def test_a_question_whose_options_are_russian_keeps_them_on_buttons_at_any_level():
    russian = (Option("Я студент", True, None, "да", "yes"), Option("Я врач", False, "zh-a", "нет", "no"))
    assert labels(question(replace(EX, options=russian), Level.B1))[:2] == [["Я студент"], ["Я врач"]]


@pytest.mark.parametrize("level", [Level.A0, Level.B1])
def test_the_explanation_shows_the_readings_openly(level):
    text = explanation_screen(
        EX,
        1,
        theme_title="是",
        title_lang="ru",
        explain_lang="ru",
        level=level,
        counter_line=None,
        serial=1,
        extras_due=False,
        t=texts_ru,
    ).text
    assert_telegram_html(text)
    assert "<blockquote><b>我<u>是</u>学生。</b>\nWǒ shì xuésheng.</blockquote>" in text
    assert "<blockquote>❌ 有 · yǒu</blockquote>" in text and "• <b>在 · zài</b>" in text
    assert "tg-spoiler" not in text


def test_an_expired_question_keeps_its_reading():
    assert "\nWǒ <b>_____</b> xuésheng.</blockquote>" in expired_screen(EX, t=texts_ru).text


@pytest.mark.parametrize("level, hidden", [(Level.A1, False), (Level.A2, True)])
def test_a_placement_question_draws_readings_as_an_exercise_does(level, hidden):
    item = PlacementQuestion(PlacementItem("p", "zh-a0-t1", level), EX.sentence, SHORT, False, EX.reading)
    screen = placement._question_screen(1, 1, item, texts_ru, 4)
    assert_telegram_html(screen.text)
    assert ("<tg-spoiler>Wǒ" in screen.text) is hidden and "Wǒ <b>" in screen.text
    assert (labels(screen)[0] == ["是 · shì"]) is not hidden
