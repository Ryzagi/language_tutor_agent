import json

from coach.flow.out import BLUE, MAX_TEXT, Button, Screen, Send, sends_from_json, sends_to_json
from tests.shell.telegram_html import assert_telegram_html


def test_sends_survive_the_outbox_json():
    sends = [
        Send(Screen("rule &amp; card")),
        Send(Screen("q", ((Button("A", "a:7:0"), Button("B", "a:7:1")), (Button("?", "a:7:9"),))), sent_serial=7),
        Send(Screen("day card"), marks={"day_card_day": 3, "offer_day": 3}),
    ]
    back = sends_from_json(json.loads(json.dumps(sends_to_json(sends))))
    assert back == tuple(sends)
    assert type(back[1].screen.rows) is tuple and type(back[1].screen.rows[0]) is tuple


def test_a_link_button_survives_the_outbox_json_and_rows_stored_before_links_still_load():
    sends = [Send(Screen("share", ((Button("Share", url="https://t.me/share/url?url=x"), Button("B", "b:1")),)))]
    data = sends_to_json(sends)
    assert sends_from_json(json.loads(json.dumps(data))) == tuple(sends)
    assert data[0]["rows"][0][1] == {"text": "B", "data": "b:1"}  # a callback button is stored as it always was
    old = [{"text": "q", "rows": [[{"text": "A", "data": "a:7:0"}]], "sent_serial": None, "marks": {}}]
    assert sends_from_json(old) == (Send(Screen("q", ((Button("A", "a:7:0"),),))),)


def test_a_coloured_button_survives_the_outbox_json_and_a_plain_one_is_stored_as_it_always_was():
    sends = [Send(Screen("q", ((Button("Next", "n", colour=BLUE), Button("B", "b:1")),)))]
    data = sends_to_json(sends)
    assert sends_from_json(json.loads(json.dumps(data))) == tuple(sends)
    assert data[0]["rows"][0] == [{"text": "Next", "data": "n", "colour": "primary"}, {"text": "B", "data": "b:1"}]


def test_a_silent_send_survives_the_outbox_json_and_rows_stored_before_it_load_with_sound():
    sends = [Send(Screen("joined"), silent=True), Send(Screen("nudge"))]
    data = sends_to_json(sends)
    assert sends_from_json(json.loads(json.dumps(data))) == tuple(sends)
    assert data[0]["silent"] is True
    assert "silent" not in data[1]  # a send with sound is stored as it always was
    old = [{"text": "q", "rows": [], "sent_serial": None, "marks": {}}]  # a row queued before sends could be silent
    assert sends_from_json(old) == (Send(Screen("q")),)
    assert sends_from_json(old)[0].silent is False


def test_a_long_text_is_cut_at_the_last_full_line_that_fits():
    lines = [f"{i:03d} " + "x" * 46 for i in range(200)]  # 50 characters each
    assert Screen("\n".join(lines)).text == "\n".join(lines[:80])  # 80 lines: 4,079 characters; 81: 4,130
    assert Screen("short\ntext").text == "short\ntext"


def test_a_cut_inside_the_folded_block_closes_it():
    lines = ["<blockquote expandable>head", *("y" * 99 for _ in range(60)), "tail</blockquote>"]
    assert Screen("\n".join(lines)).text == "\n".join(lines[:41]) + "</blockquote>"  # 4,027 + 13 characters


def test_a_cut_closes_every_tag_it_leaves_open_innermost_first():
    lines = ["<blockquote><b>head", *("y" * 99 for _ in range(60)), "tail</b></blockquote>", "<i>after</i>"]
    text = Screen("\n".join(lines)).text
    assert text == "\n".join(lines[:41]) + "</b></blockquote>"  # 4,019 + 17 characters
    assert_telegram_html(text)


def test_the_closing_tags_count_toward_the_limit():
    lines = ["<blockquote><b>x", *("y" * 99 for _ in range(40)), "z" * 75, *("y" * 99 for _ in range(10))]
    text = Screen("\n".join(lines)).text  # 42 lines make 4,092 characters, too many with the 17 that close them
    assert text == "\n".join(lines[:41]) + "</b></blockquote>"
    assert len(text) <= MAX_TEXT
    assert_telegram_html(text)


def test_a_cut_after_a_closed_tag_adds_nothing():
    lines = ["<b>title</b> &amp; <i>more</i>", *("y" * 99 for _ in range(60))]
    assert Screen("\n".join(lines)).text == "\n".join(lines[:41])


def test_a_first_line_too_long_is_cut_outside_tags_and_entities_and_closed():
    text = Screen("<blockquote><b>" + "x" * 4060 + "&amp;" + "x" * 100 + "</b></blockquote>").text
    assert text == "<blockquote><b>" + "x" * 4060 + "…</b></blockquote>"  # 4,093: the entity would cross the limit
    assert len(text) <= MAX_TEXT
    assert_telegram_html(text)
    assert Screen("x" * 5000).text == "x" * (MAX_TEXT - 1) + "…"


def test_a_reply_survives_the_outbox_and_a_plain_send_is_stored_as_before():
    sends = [Send(Screen("answer"), reply_to=17), Send(Screen("plain"))]
    stored = sends_to_json(sends)
    assert sends_from_json(stored) == tuple(sends) and "reply_to" not in stored[1]
