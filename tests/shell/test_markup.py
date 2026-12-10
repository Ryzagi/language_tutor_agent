import html

import pytest

from coach.render import markup
from tests.shell.telegram_html import assert_telegram_html


@pytest.mark.parametrize(
    "filled, total, shown",
    [(0, 3, "▱▱▱"), (1, 10, "▰▱▱▱▱▱▱▱▱▱"), (9, 15, "▰" * 9 + "▱" * 6), (15, 15, "▰" * 15)],
)
def test_a_bar_has_total_cells_the_first_filled(filled, total, shown):
    assert markup.bar(filled, total) == shown


@pytest.mark.parametrize(
    "given, shown",
    [
        ("I ___ here & <there>.", "I <b>_____</b> here &amp; &lt;there&gt;."),
        ("A ___ and ________ b.", "A <b>_____</b> and <b>_____</b> b."),  # two gaps; a longer run is one gap
        ("No gap & no__underline.", "No gap &amp; no__underline."),  # two underscores are no gap
        ("&amp; <b>", "&amp;amp; &lt;b&gt;"),  # escaped once: what looks like HTML is text
    ],
)
def test_a_sentence_is_escaped_and_each_gap_is_five_bold_underscores(given, shown):
    assert markup.sentence(given) == shown
    assert_telegram_html(shown)


@pytest.mark.parametrize(
    "given, shown",
    [
        (  # the question mark after the quotation marks belonged to the lead-in and goes with them
            "Как сказать: «Тимур сломал наушники, поэтому играл без звука»?",
            "Как сказать:\n<b>Тимур сломал наушники, поэтому играл без звука</b>",
        ),
        ("Как спросить: «Какой у тебя ник в League?»", "Как спросить:\n<b>Какой у тебя ник в League?</b>"),
        (  # a lead-in may say where it is said
            "Как написать в новости: «Жители призывают не вырубать деревья»?",
            "Как написать в новости:\n<b>Жители призывают не вырубать деревья</b>",
        ),
        (  # quotation marks inside what is said stay; the text is escaped once
            "Как сказать: «Он сказал: «Tom & <I>»»?",
            "Как сказать:\n<b>Он сказал: «Tom &amp; &lt;I&gt;»</b>",
        ),
    ],
)
def test_a_russian_cue_is_its_lead_in_and_on_a_new_line_what_to_say_in_bold_without_quotation_marks(given, shown):
    assert markup.sentence(given) == shown
    assert_telegram_html(shown)


@pytest.mark.parametrize(
    "given, shown",
    [
        ("He said «hello» and ___.", "He said «hello» and <b>_____</b>."),  # English that only holds quotation marks
        ("Как сказать: Тимур сломал наушники?", "Как сказать: Тимур сломал наушники?"),  # nothing in quotation marks
        ("«Как дела?»", "«Как дела?»"),  # no lead-in
    ],
)
def test_a_sentence_that_is_no_cue_is_shown_as_any_sentence(given, shown):
    assert markup.sentence(given) == shown


def test_the_correct_sentence_underlines_the_words_that_fill_the_one_gap():
    shown = markup.correct_sentence("I ___ here & <now>.", "I have <lived> here & <now>.", "have <lived>")
    assert shown == "<b>I <u>have &lt;lived&gt;</u> here &amp; &lt;now&gt;.</b>"
    assert_telegram_html(shown)


@pytest.mark.parametrize(
    "sentence, full, right",
    [
        ("Which one is right & why?", "I have lived <here>.", "I have lived <here>."),  # no gap
        ("I ___ here ___ May & <then>.", "I have lived here since May & <then>.", "have lived"),  # two gaps
        ("I ___ here & <then>.", "I have lived here & <then>.", "lived"),  # the right option fills it otherwise
    ],
)
def test_the_correct_sentence_is_plain_bold_unless_one_gap_filled_gives_it(sentence, full, right):
    shown = markup.correct_sentence(sentence, full, right)
    assert shown == f"<b>{html.escape(full)}</b>"
    assert_telegram_html(shown)


@pytest.mark.parametrize(
    "given, shown",
    [
        ("I *have been* to <London> & back.", "I <b>have been</b> to &lt;London&gt; &amp; back."),
        ("*Did* you *see* it?", "<b>Did</b> you <b>see</b> it?"),
        ("She *is* here, 2 * 3 is six.", "She <b>is</b> here, 2 * 3 is six."),  # an unpaired asterisk stays
        ("No marks & no <tags>.", "No marks &amp; no &lt;tags&gt;."),
        ("Two ** stars.", "Two ** stars."),  # nothing between them
    ],
)
def test_an_example_bolds_the_words_between_asterisks(given, shown):
    assert markup.example(given) == shown
    assert_telegram_html(shown)


def test_a_quote_wraps_html_as_given_plain_or_expandable():
    assert markup.quote("<b>A</b> &amp; b") == "<blockquote><b>A</b> &amp; b</blockquote>"
    assert markup.quote("x\ny", expandable=True) == "<blockquote expandable>x\ny</blockquote>"


@pytest.mark.parametrize("count, folded", [(1, False), (2, False), (3, True), (10, True)])
def test_a_section_is_folded_with_its_title_inside_once_it_has_more_lines_than_allowed(count, folded):
    lines = [f"• line {n} &amp; <i>more</i>" for n in range(count)]
    shown = markup.section("<b>Title</b>", lines, fold_over=2)
    body = "\n".join(["<b>Title</b>", *lines])  # given as HTML: nothing escaped again
    assert shown == (f"<blockquote expandable>{body}</blockquote>" if folded else body)
    assert_telegram_html(shown)


@pytest.mark.parametrize(
    "text",
    [
        "<span>x</span>",  # a tag Telegram does not know
        "<b>x",  # left open
        "<b><i>x</b></i>",  # closed out of order
        "<code><b>x</b></code>",  # a tag inside <code>
        "<blockquote>a<blockquote>b</blockquote></blockquote>",  # a blockquote inside a blockquote
        "a & b",  # an unescaped &
        "a < b",  # an unescaped <
        '<b class="x">x</b>',  # an attribute <b> does not take
    ],
)
def test_the_checker_refuses_what_telegram_refuses(text):
    with pytest.raises(AssertionError):
        assert_telegram_html(text)


def test_the_checker_accepts_every_tag_telegram_knows():
    assert_telegram_html(
        '<b>b</b> <i>i</i> <u>u</u> <s>s</s> <code>c &amp; d</code> <pre>p</pre> <a href="https://x.org">a</a>'
        " <tg-spoiler>t</tg-spoiler> <blockquote>q</blockquote> <blockquote expandable>e &#x27;</blockquote>"
    )
