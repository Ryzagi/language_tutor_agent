import html

import pytest

from coach.content.model import Exercise, ExerciseKind, Option, ThemeInfo
from coach.engine.levels import Level
from coach.engine.themes import Theme
from coach.render import texts_ru
from coach.render.exercise import expired_screen, explanation_screen, question_screen, rule_card_screen

SENTENCE, FULL = "I ___ here since May & <then>.", "I have lived here since May & <then>."


def opt(text: str, right: bool = False, n: int = 0) -> Option:
    return Option(text, right, None if right else f"tag-{n}", f"ru why {text} <{n}>", f"en why {text}")


SHORT = (opt("have lived", True), opt("live", n=1), opt("am living", n=2), opt("lived", n=3))
LONG = (
    opt("I have lived here since May", True),
    opt("I live here since May & since June", n=1),
    opt("I am living here since May, I think", n=2),
    opt("I lived here since <May> or so", n=3),
)


def ex(options=SHORT, *, translation: str | None = "ru translation <i>", gloss: str | None = None) -> Exercise:
    return Exercise(
        id=1,
        key="k1",
        theme_id="b1-present-perfect",
        kind=ExerciseKind.FILL_GAP,
        interest="general",
        contrast=False,
        sentence=SENTENCE,
        full_sentence=FULL,
        options=options,
        translation_ru=translation,
        gloss=gloss,
        term_en="present perfect",
    )


def buttons(screen) -> list[list[tuple[str, str]]]:
    return [[(b.data, b.text) for b in row] for row in screen.rows]


def explain(chosen: int | None, exercise: Exercise | None = None, **overrides) -> str:
    kwargs = {
        "theme_title": "Present Perfect <since>",
        "explain_lang": "ru",
        "level": Level.B1,
        "counter_line": None,
        "serial": 7,
        "extras_due": False,
    } | overrides
    return explanation_screen(exercise or ex(), chosen, **kwargs).text


def folded(text: str) -> str:
    return text.split("<blockquote expandable>")[1].split("</blockquote>")[0]


def why(o: Option, lang: str) -> str:
    return html.escape(o.why_ru if lang == "ru" else o.why_en)


def line(o: Option, lang: str = "ru") -> str:
    return texts_ru.EXPLAIN_OPTION_LINE.format(option=html.escape(o.text), why=why(o, lang))


def choice(o: Option, lang: str = "ru") -> str:
    return texts_ru.EXPLAIN_YOUR_CHOICE.format(option=html.escape(o.text), why=why(o, lang))


@pytest.mark.parametrize("rule_button", [True, False])
def test_short_options_are_buttons_one_per_row(rule_button):
    screen = question_screen(ex(), 7, level=Level.B1, rule_button=rule_button)
    last = [("a:7:9", texts_ru.BUTTON_DONT_KNOW)] + ([("r:7", texts_ru.BUTTON_RULE)] if rule_button else [])
    assert buttons(screen) == [
        [("a:7:0", "have lived")],
        [("a:7:1", "live")],
        [("a:7:2", "am living")],
        [("a:7:3", "lived")],
        last,
    ]


@pytest.mark.parametrize("length, letters", [(20, False), (21, True)])
def test_one_option_over_20_characters_lists_all_three_with_letters(length, letters):
    options = (opt("x" * length, True), opt("live", n=1), opt("lived", n=2))  # 3 options, as preferred at A0 to A2
    screen = question_screen(ex(options), 7, level=Level.A2, rule_button=False)
    if letters:
        assert buttons(screen) == [
            [("a:7:0", "A"), ("a:7:1", "B"), ("a:7:2", "C")],
            [("a:7:9", texts_ru.BUTTON_DONT_KNOW)],
        ]
        assert screen.text.split("\n")[2:] == [f"{letter}) {o.text}" for letter, o in zip("ABC", options)]
    else:
        assert [[d for d, _ in row] for row in buttons(screen)] == [["a:7:0"], ["a:7:1"], ["a:7:2"], ["a:7:9"]]
        assert screen.text == html.escape(SENTENCE)


def test_long_options_are_listed_escaped_under_the_sentence():
    screen = question_screen(ex(LONG), 7, level=Level.B1, rule_button=True)
    assert [[d for d, _ in row] for row in buttons(screen)] == [["a:7:0", "a:7:1", "a:7:2", "a:7:3"], ["a:7:9", "r:7"]]
    assert screen.text.split("\n") == [
        html.escape(SENTENCE),
        "",
        *(f"{letter}) {html.escape(o.text)}" for letter, o in zip("ABCD", LONG)),
    ]


def test_buttons_carry_the_option_text_unescaped():
    options = (opt("A & B", True), opt("<b>", n=1), opt("C", n=2))
    screen = question_screen(ex(options), 7, level=Level.B1, rule_button=False)
    assert [row[0].text for row in screen.rows[:3]] == ["A & B", "<b>", "C"]


@pytest.mark.parametrize("level, spoiler", [(Level.A0, True), (Level.A1, True), (Level.A2, False), (Level.B1, False)])
def test_the_translation_hides_behind_a_spoiler_at_a0_and_a1_only(level, spoiler):
    text = question_screen(ex(), 7, level=level, rule_button=True).text
    assert text == html.escape(SENTENCE) + ("\n\n<tg-spoiler>ru translation &lt;i&gt;</tg-spoiler>" if spoiler else "")
    assert question_screen(ex(translation=None), 7, level=level, rule_button=True).text == html.escape(SENTENCE)


def test_the_header_goes_above_the_sentence_and_the_theme_is_never_named():
    text = question_screen(ex(), 7, level=Level.A1, rule_button=True, header="3/5").text
    assert text.startswith("3/5\n\n" + html.escape(SENTENCE))
    assert "present" not in text.lower()  # neither the theme id nor the English term (§11)


@pytest.mark.parametrize("chosen, verdict", [(0, texts_ru.EXPLAIN_RIGHT), (None, texts_ru.EXPLAIN_DONT_KNOW)])
def test_right_and_dont_know_show_every_wrong_option_folded(chosen, verdict):
    text = explain(chosen)
    assert text.split("\n")[:3] == [verdict, f"<b>{html.escape(FULL)}</b>", why(SHORT[0], "ru")]
    assert not any(choice(o) in text for o in SHORT)
    assert folded(text) == "\n".join([texts_ru.EXPLAIN_OTHERS, *(line(o) for o in SHORT[1:])])


def test_a_wrong_answer_says_which_rule_his_choice_breaks():
    text = explain(2)
    assert text.split("\n")[:3] == [texts_ru.EXPLAIN_WRONG, f"<b>{html.escape(FULL)}</b>", why(SHORT[0], "ru")]
    assert choice(SHORT[2]) in text.split("\n")
    assert folded(text) == "\n".join([texts_ru.EXPLAIN_OTHERS, line(SHORT[1]), line(SHORT[3])])


def test_english_explanations_take_the_english_lines():
    text = explain(1, explain_lang="en")
    assert why(SHORT[0], "en") in text.split("\n") and choice(SHORT[1], "en") in text.split("\n")
    assert folded(text) == "\n".join([texts_ru.EXPLAIN_OTHERS, line(SHORT[2], "en"), line(SHORT[3], "en")])
    assert "ru why" not in text


@pytest.mark.parametrize("counter", ["+1 → 9/15", None])
def test_the_correct_sentence_comes_again_and_the_counter_last(counter):
    lines = explain(0, counter_line=counter).split("\n")
    tail = [html.escape(FULL), *([counter] if counter else [])]
    assert lines[-len(tail) :] == tail
    assert lines.count(html.escape(FULL)) == 1 and lines.count(f"<b>{html.escape(FULL)}</b>") == 1


@pytest.mark.parametrize("level, term", [(Level.A2, False), (Level.B1, True)])
def test_the_theme_is_named_once_with_the_english_term_from_b1(level, term):
    text = explain(0, level=level)
    title = html.escape("Present Perfect <since>")
    named = (
        texts_ru.EXPLAIN_THEME_TERM.format(title=title, term="present perfect")
        if term
        else texts_ru.EXPLAIN_THEME.format(title=title)
    )
    assert named in text.split("\n") and text.count(title) == 1


def test_a_glossed_word_is_explained():
    text = explain(0, ex(gloss="tenant - someone who rents <a flat>"))
    assert texts_ru.EXPLAIN_GLOSS.format(gloss="tenant - someone who rents &lt;a flat&gt;") in text.split("\n")


@pytest.mark.parametrize("extras_due", [False, True])
def test_the_explanation_buttons(extras_due):
    screen = explanation_screen(
        ex(),
        0,
        theme_title="t",
        explain_lang="ru",
        level=Level.B1,
        counter_line=None,
        serial=7,
        extras_due=extras_due,
    )
    first = [("n", texts_ru.BUTTON_NEXT)] + ([("l", texts_ru.BUTTON_LATER)] if extras_due else [])
    assert buttons(screen) == [first, [("r:7", texts_ru.BUTTON_RULE), ("rp:7", texts_ru.BUTTON_REPORT)]]


def test_an_expired_question_keeps_its_text_and_loses_its_buttons():
    screen = expired_screen(ex(LONG))
    assert screen.rows == ()
    assert screen.text == question_screen(ex(LONG), 7, level=Level.B1, rule_button=False).text + "\n\n" + (
        texts_ru.QUESTION_EXPIRED
    )


def test_the_rule_card():
    theme = Theme("b1-present-perfect", Level.B1, 1)
    info = ThemeInfo(theme, "Present Perfect <1>", "Present Perfect", "Rule & examples")
    screen = rule_card_screen(info)
    assert screen.text == texts_ru.RULE_CARD_TITLE.format(title="Present Perfect &lt;1&gt;") + "\n\nRule &amp; examples"
    assert screen.rows == ()
