import html
import re

import pytest

from coach.content.fixture import fixture_exercises, fixture_themes
from coach.content.model import Exercise, ExerciseKind, Option, RuleCard, ThemeInfo
from coach.engine.levels import Level
from coach.engine.themes import Theme
from coach.render import markup, texts_ru
from coach.render.exercise import expired_screen, explanation_screen, question_screen, rule_card_screen
from tests.shell.telegram_html import assert_telegram_html

SENTENCE, FULL = "I ___ here since May & <then>.", "I have lived here since May & <then>."
QUOTED = "<blockquote>I <b>_____</b> here since May &amp; &lt;then&gt;.</blockquote>"  # the gap in bold
CORRECT = "<blockquote><b>I <u>have lived</u> here since May &amp; &lt;then&gt;.</b></blockquote>"  # the gap filled
COUNTER = texts_ru.COUNTER_UP.format(bar=markup.bar(9, 15), counter=9, top=15)
TITLE = html.escape("Present Perfect <since>")
THEME = texts_ru.EXPLAIN_THEME_TERM.format(title=TITLE, term="present perfect")  # at B1, explain()'s default
KIND_LABELS = {
    ExerciseKind.FILL_GAP: texts_ru.KIND_FILL_GAP,
    ExerciseKind.PICK_WORD: texts_ru.KIND_PICK_WORD,
    ExerciseKind.PICK_SENTENCE: texts_ru.KIND_PICK_SENTENCE,
    ExerciseKind.PICK_REPLY: texts_ru.KIND_PICK_REPLY,
    ExerciseKind.PICK_MEANING: texts_ru.KIND_PICK_MEANING,
}


def opt(text: str, right: bool = False, n: int = 0) -> Option:
    return Option(text, right, None if right else f"tag-{n}", f"ru why {text} <{n}>", f"en why {text}")


SHORT = (opt("have lived", True), opt("live", n=1), opt("am living", n=2), opt("lived", n=3))
LONG = (
    opt("I have lived here since May", True),
    opt("I live here since May & since June", n=1),
    opt("I am living here since May, I think", n=2),
    opt("I lived here since <May> or so", n=3),
)


def ex(
    options=SHORT,
    *,
    kind: ExerciseKind = ExerciseKind.FILL_GAP,
    translation: str | None = "ru translation <i>",
    gloss: str | None = None,
) -> Exercise:
    return Exercise(
        id=1,
        key="k1",
        theme_id="b1-present-perfect",
        kind=kind,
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
        "title_lang": "ru",
        "explain_lang": "ru",
        "level": Level.B1,
        "counter_line": None,
        "serial": 7,
        "extras_due": False,
        "t": texts_ru,
    } | overrides
    return explanation_screen(exercise or ex(), chosen, **kwargs).text


def parts(text: str) -> list[str]:
    return text.split("\n\n")


def why(o: Option, lang: str) -> str:
    return html.escape(o.why_ru if lang == "ru" else o.why_en)


def crossed(o: Option) -> str:
    """A wrong option in its own quote behind a cross, with no «» around it."""
    return f"<blockquote>❌ {html.escape(o.text)}</blockquote>"


def folded(options, lang: str = "ru") -> str:
    """The part of the wrong options he did not choose: one quote that opens at a tap, its title, then each option in
    bold behind a bullet with its explanation under it and a blank line between two of them. No cross in it."""
    title = texts_ru.EXPLAIN_OTHERS if len(options) > 1 else texts_ru.EXPLAIN_OTHER
    items = "\n\n".join(f"• <b>{html.escape(o.text)}</b>\n{why(o, lang)}" for o in options)
    return f"<blockquote expandable>{title}\n{items}</blockquote>"


def choice(o: Option, lang: str = "ru") -> str:
    """The part of his own wrong choice: its quote, then why it is wrong, named as his."""
    return f"{crossed(o)}\n{texts_ru.EXPLAIN_YOUR_CHOICE.format(why=why(o, lang))}"


def visible(text: str) -> str:
    """The text a reader sees: the tags left out."""
    return re.sub(r"<[^>]+>", "", text)


def lettered(options) -> list[str]:
    return [f"<b>{letter}</b>  {html.escape(o.text)}" for letter, o in zip("ABCD", options)]


def spoiler() -> str:
    return texts_ru.QUESTION_TRANSLATION.format(translation="ru translation &lt;i&gt;")


@pytest.mark.parametrize("rule_button", [True, False])
def test_short_options_are_buttons_one_per_row(rule_button):
    screen = question_screen(ex(), 7, level=Level.B1, rule_button=rule_button, t=texts_ru)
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
    screen = question_screen(ex(options), 7, level=Level.A2, rule_button=False, t=texts_ru)
    if letters:
        assert buttons(screen) == [
            [("a:7:0", "A"), ("a:7:1", "B"), ("a:7:2", "C")],
            [("a:7:9", texts_ru.BUTTON_DONT_KNOW)],
        ]
        assert screen.text.split("\n\n")[2].split("\n") == lettered(options)
    else:
        assert [[d for d, _ in row] for row in buttons(screen)] == [["a:7:0"], ["a:7:1"], ["a:7:2"], ["a:7:9"]]
        assert screen.text == f"{texts_ru.KIND_FILL_GAP}\n\n{QUOTED}"


def test_long_options_are_listed_escaped_under_the_sentence():
    screen = question_screen(ex(LONG), 7, level=Level.B1, rule_button=True, t=texts_ru)
    assert [[d for d, _ in row] for row in buttons(screen)] == [["a:7:0", "a:7:1", "a:7:2", "a:7:3"], ["a:7:9", "r:7"]]
    assert screen.text.split("\n") == [texts_ru.KIND_FILL_GAP, "", QUOTED, "", *lettered(LONG)]


def test_buttons_carry_the_option_text_unescaped():
    options = (opt("A & B", True), opt("<b>", n=1), opt("C", n=2))
    screen = question_screen(ex(options), 7, level=Level.B1, rule_button=False, t=texts_ru)
    assert [row[0].text for row in screen.rows[:3]] == ["A & B", "<b>", "C"]


@pytest.mark.parametrize("level, spoiled", [(Level.A0, True), (Level.A1, True), (Level.A2, False), (Level.B1, False)])
def test_the_translation_hides_behind_a_spoiler_at_a0_and_a1_only(level, spoiled):
    text = question_screen(ex(), 7, level=level, rule_button=True, t=texts_ru).text
    bare = f"{texts_ru.KIND_FILL_GAP}\n\n{QUOTED}"
    assert text == bare + (f"\n\n{spoiler()}" if spoiled else "")
    assert question_screen(ex(translation=None), 7, level=level, rule_button=True, t=texts_ru).text == bare


def test_the_header_goes_above_the_sentence_and_the_theme_is_never_named():
    text = question_screen(ex(), 7, level=Level.A1, rule_button=True, t=texts_ru, header="3/5").text
    assert text.startswith(f"3/5\n{texts_ru.KIND_FILL_GAP}\n\n{QUOTED}")
    assert "present" not in text.lower()  # neither the theme id nor the English term (§11)


@pytest.mark.parametrize("kind", list(ExerciseKind))
@pytest.mark.parametrize("options", [SHORT, LONG], ids=["short", "long"])
@pytest.mark.parametrize("level", [Level.A1, Level.B1])
def test_the_question_of_every_kind_under_its_label(kind, options, level):
    screen = question_screen(ex(options, kind=kind), 7, level=level, rule_button=True, t=texts_ru)
    parts = [KIND_LABELS[kind], QUOTED]
    if options is LONG:
        parts.append("\n".join(lettered(LONG)))
    # what to say in English is said in Russian already, and what a sentence means is what he is asked
    if level is Level.A1 and kind not in (ExerciseKind.PICK_SENTENCE, ExerciseKind.PICK_MEANING):
        parts.append(spoiler())
    assert screen.text == "\n\n".join(parts)
    assert_telegram_html(screen.text)


@pytest.mark.parametrize("chosen, verdict", [(0, texts_ru.EXPLAIN_RIGHT), (None, texts_ru.EXPLAIN_DONT_KNOW)])
def test_right_and_dont_know_fold_the_wrong_options_into_one_quote_and_show_no_cross(chosen, verdict):
    text = explain(chosen)
    assert text == "\n\n".join([THEME, "\n".join([verdict, CORRECT, why(SHORT[0], "ru")]), folded(SHORT[1:])])
    # a learner saw the crosses of the other options first and took a right answer for a wrong one (2026-12-23)
    assert "❌" not in text
    assert text.count("<blockquote expandable>") == 1


@pytest.mark.parametrize("chosen, others", [(1, (2, 3)), (2, (1, 3)), (3, (1, 2))])
def test_a_wrong_answer_shows_his_choice_in_the_open_and_folds_the_other_wrong_options_in_order(chosen, others):
    text = explain(chosen)
    assert text == "\n\n".join(
        [
            THEME,
            "\n".join([texts_ru.EXPLAIN_WRONG, CORRECT, why(SHORT[0], "ru")]),
            choice(SHORT[chosen]),
            folded([SHORT[i] for i in others]),
        ]
    )
    assert text.count("❌") == 2  # the verdict's and his own choice's


def test_one_wrong_option_left_is_folded_under_a_title_in_the_singular_and_none_leaves_no_quote():
    three = SHORT[:3]  # 3 options, as preferred at A0 to A2
    text = explain(1, ex(three))
    assert text.endswith("\n\n" + folded([three[2]]))
    assert texts_ru.EXPLAIN_OTHER in text and texts_ru.EXPLAIN_OTHERS not in text
    assert "<blockquote expandable>" not in explain(1, ex(SHORT[:2]))  # his wrong choice was the only wrong option


def test_english_explanations_take_the_english_lines():
    text = explain(1, explain_lang="en")
    assert text == "\n\n".join(
        [
            THEME,
            "\n".join([texts_ru.EXPLAIN_WRONG, CORRECT, why(SHORT[0], "en")]),
            choice(SHORT[1], "en"),
            folded(SHORT[2:], "en"),
        ]
    )
    assert "ru why" not in text


@pytest.mark.parametrize("counter", [COUNTER, None])
def test_the_counter_line_is_the_first_row_and_the_theme_follows_it(counter):
    text = explain(2, counter_line=counter)
    assert parts(text)[0] == (f"{counter}\n{THEME}" if counter else THEME)  # with no counter, the theme opens it
    assert text.count(COUNTER) == (1 if counter else 0)


@pytest.mark.parametrize("chosen", [0, 2, None], ids=["right", "wrong", "dont_know"])
@pytest.mark.parametrize("options", [SHORT, LONG], ids=["short", "long"])
def test_the_correct_sentence_appears_exactly_once(options, chosen):
    text = explain(chosen, ex(options, gloss="tenant"), counter_line=COUNTER)
    assert visible(text).count(html.escape(FULL)) == 1  # in its quote, never repeated at the end
    assert "<i>" not in text


@pytest.mark.parametrize("level, term", [(Level.A2, False), (Level.B1, True)])
def test_the_theme_is_named_once_with_the_english_term_from_b1(level, term):
    text = explain(0, level=level)
    named = THEME if term else texts_ru.EXPLAIN_THEME.format(title=TITLE)
    assert named in text.split("\n") and text.count(TITLE) == 1


@pytest.mark.parametrize("chosen", [0, 2, None], ids=["right", "wrong", "dont_know"])
def test_a_glossed_word_is_explained_last(chosen):
    text = explain(chosen, ex(gloss="tenant - someone who rents <a flat>"))
    assert parts(text)[-1] == texts_ru.EXPLAIN_GLOSS.format(gloss="tenant - someone who rents &lt;a flat&gt;")
    last = "\n\n" + f"• <b>{html.escape(SHORT[3].text)}</b>\n{why(SHORT[3], 'ru')}</blockquote>"
    assert explain(chosen).endswith(last)  # without a gloss the folded options end the card, the last wrong one last


@pytest.mark.parametrize("kind", list(ExerciseKind))
@pytest.mark.parametrize("options", [SHORT, LONG], ids=["short", "long"])
@pytest.mark.parametrize("level", [Level.A1, Level.B1])
def test_the_explanation_of_every_kind_in_its_fixed_shape(kind, options, level):
    text = explain(2, ex(options, kind=kind, gloss="tenant <a flat>"), level=level, counter_line=COUNTER)
    # the right long option does not fill the gap to give the full sentence: it is shown bold, nothing underlined
    correct = CORRECT if options is SHORT else f"<blockquote><b>{html.escape(FULL)}</b></blockquote>"
    theme = THEME if level is Level.B1 else texts_ru.EXPLAIN_THEME.format(title=TITLE)
    assert text == "\n\n".join(
        [
            f"{COUNTER}\n{theme}",
            "\n".join([texts_ru.EXPLAIN_WRONG, correct, why(options[0], "ru")]),
            f"<blockquote>❌ {html.escape(options[2].text)}</blockquote>\n"
            + texts_ru.EXPLAIN_YOUR_CHOICE.format(why=why(options[2], "ru")),
            f"<blockquote expandable>{texts_ru.EXPLAIN_OTHERS}\n"
            + f"• <b>{html.escape(options[1].text)}</b>\n{why(options[1], 'ru')}\n\n"
            + f"• <b>{html.escape(options[3].text)}</b>\n{why(options[3], 'ru')}</blockquote>",
            texts_ru.EXPLAIN_GLOSS.format(gloss="tenant &lt;a flat&gt;"),
        ]
    )
    assert "«" not in text and "»" not in text
    assert_telegram_html(text)


@pytest.mark.parametrize("extras_due", [False, True])
def test_the_explanation_buttons(extras_due):
    screen = explanation_screen(
        ex(),
        0,
        theme_title="t",
        title_lang="ru",
        explain_lang="ru",
        level=Level.B1,
        counter_line=None,
        serial=7,
        extras_due=extras_due,
        t=texts_ru,
    )
    first = [("n", texts_ru.BUTTON_NEXT)] + ([("l", texts_ru.BUTTON_LATER)] if extras_due else [])
    assert buttons(screen) == [first, [("r:7", texts_ru.BUTTON_RULE), ("rp:7", texts_ru.BUTTON_REPORT)]]


def test_the_explanation_of_a_finished_day_offers_one_more_in_place_of_next():  # a learner kept tapping Next
    kwargs = {"theme_title": "t", "title_lang": "ru", "explain_lang": "ru", "level": Level.B1, "counter_line": None}
    screen = explanation_screen(ex(), 0, serial=7, extras_due=False, t=texts_ru, more=True, **kwargs)
    assert buttons(screen)[0] == [("m", texts_ru.BUTTON_ONE_MORE)]
    assert buttons(screen)[1] == [("r:7", texts_ru.BUTTON_RULE), ("rp:7", texts_ru.BUTTON_REPORT)]
    assert ("n", texts_ru.BUTTON_NEXT) not in [b for row in buttons(screen) for b in row]


def test_only_the_button_that_goes_on_is_coloured_and_no_answer_ever_is():  # a colour would hint at an answer
    question = question_screen(ex(), 7, level=Level.B1, rule_button=True, t=texts_ru)
    assert {b.colour for row in question.rows for b in row} == {None}
    kwargs = {"theme_title": "t", "title_lang": "ru", "explain_lang": "ru", "level": Level.B1, "counter_line": None}
    for more in (False, True):
        card = explanation_screen(ex(), 0, serial=7, extras_due=True, t=texts_ru, more=more, **kwargs)
        on = texts_ru.BUTTON_ONE_MORE if more else texts_ru.BUTTON_NEXT
        assert [b.text for row in card.rows for b in row if b.colour] == [on]


def test_an_expired_question_keeps_its_text_and_loses_its_buttons():
    screen = expired_screen(ex(LONG), t=texts_ru)
    assert screen.rows == ()
    assert screen.text == question_screen(ex(LONG), 7, level=Level.B1, rule_button=False, t=texts_ru).text + "\n\n" + (
        texts_ru.QUESTION_EXPIRED
    )
    assert QUOTED in screen.text.split("\n")
    assert_telegram_html(screen.text)


def card_screen(card: RuleCard) -> str:
    theme = Theme("b1-present-perfect", Level.B1, 1)
    screen = rule_card_screen(ThemeInfo(theme, "Present Perfect <1>", "Present Perfect", card))
    assert screen.rows == ()
    assert_telegram_html(screen.text)
    return screen.text


def test_each_form_of_a_rule_stands_on_a_line_of_its_own():
    """On one line the dots between the forms are lost among the slashes inside them (founder, 2026-12-27)."""
    pattern = "I — am · he/she/it — is · we/you/they — are"
    shown = "\n\n<code>I — am\nhe/she/it — is\nwe/you/they — are</code>"
    assert card_screen(RuleCard("Rule.", pattern, (), None)).endswith(shown)
    numbers = "1 uno · 2 dos · 3 tres · 4 cuatro · 5 cinco · 6 seis · 7 siete · 8 ocho · 9 nueve"
    assert card_screen(RuleCard("Rule.", numbers, (), None)).endswith(f"<code>{numbers}</code>")


def test_the_rule_card():
    card = RuleCard(
        "Rule & <why>.",
        "have / has + V3 <&>",
        ("I *have been* to <London>.", "She *has lost* her keys & phone."),
        "«I was in London» & <so on>.",
    )
    assert card_screen(card) == "\n\n".join(
        [
            texts_ru.RULE_CARD_TITLE.format(title="Present Perfect &lt;1&gt;"),
            "<blockquote>Rule &amp; &lt;why&gt;.</blockquote>",  # the rule itself in a quote (founder, 2026-12-24)
            "<code>have / has + V3 &lt;&amp;&gt;</code>",
            "<blockquote>I <b>have been</b> to &lt;London&gt;.\nShe <b>has lost</b> her keys &amp; phone.</blockquote>",
            texts_ru.RULE_CARD_TRAP.format(trap="«I was in London» &amp; &lt;so on&gt;."),
        ]
    )


def test_a_rule_card_without_a_pattern_or_a_trap():
    card = RuleCard("Rule.", None, ("One *a*.", "Two *b*.", "Three *c*."), None)
    assert card_screen(card) == "\n\n".join(
        [
            texts_ru.RULE_CARD_TITLE.format(title="Present Perfect &lt;1&gt;"),
            "<blockquote>Rule.</blockquote>",
            "<blockquote>One <b>a</b>.\nTwo <b>b</b>.\nThree <b>c</b>.</blockquote>",
        ]
    )


def test_a_card_converted_from_text_shows_its_title_and_summary():  # the migration leaves no examples
    card = RuleCard("The whole old card & its <examples>.", None, (), None)
    assert card_screen(card) == "\n\n".join(
        [
            texts_ru.RULE_CARD_TITLE.format(title="Present Perfect &lt;1&gt;"),
            "<blockquote>The whole old card &amp; its &lt;examples&gt;.</blockquote>",
        ]
    )


FIXTURE_THEMES = fixture_themes()[0]
SAMPLES = [  # every kind twice: at A1, with a translation, and at B1
    e
    for e in fixture_exercises(FIXTURE_THEMES, per_theme=5)
    if e.theme_id in ("a1-present-simple", "b1-present-perfect")
]


@pytest.mark.parametrize("info", FIXTURE_THEMES, ids=lambda info: info.theme.id)
def test_every_fixture_rule_card_is_telegram_html(info):
    assert_telegram_html(rule_card_screen(info).text)


@pytest.mark.parametrize("exercise", SAMPLES, ids=lambda e: e.key)
def test_every_fixture_kind_renders_as_telegram_html(exercise):
    assert {e.kind for e in SAMPLES} == set(ExerciseKind)
    level = Level.A1 if exercise.theme_id.startswith("a1") else Level.B1
    right = next(i for i, o in enumerate(exercise.options) if o.right)
    wrong = next(i for i, o in enumerate(exercise.options) if not o.right)
    texts = [
        question_screen(exercise, 7, level=level, rule_button=True, t=texts_ru).text,
        question_screen(
            exercise, 7, level=level, rule_button=False, t=texts_ru, header=texts_ru.RUN_COUNTER.format(n=2, total=5)
        ).text,
        expired_screen(exercise, t=texts_ru).text,
        *(explain(chosen, exercise, level=level, counter_line=COUNTER) for chosen in (right, wrong, None)),
    ]
    for text in texts:
        assert_telegram_html(text)
