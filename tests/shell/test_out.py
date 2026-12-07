import json

from coach.flow.out import Button, Screen, Send, sends_from_json, sends_to_json


def test_sends_survive_the_outbox_json():
    sends = [
        Send(Screen("rule &amp; card")),
        Send(Screen("q", ((Button("A", "a:7:0"), Button("B", "a:7:1")), (Button("?", "a:7:9"),))), sent_serial=7),
        Send(Screen("day card"), marks={"day_card_day": 3, "offer_day": 3}),
    ]
    back = sends_from_json(json.loads(json.dumps(sends_to_json(sends))))
    assert back == tuple(sends)
    assert type(back[1].screen.rows) is tuple and type(back[1].screen.rows[0]) is tuple


def test_a_long_text_is_cut_at_the_last_full_line_that_fits():
    lines = [f"{i:03d} " + "x" * 46 for i in range(200)]  # 50 characters each
    assert Screen("\n".join(lines)).text == "\n".join(lines[:80])  # 80 lines: 4,079 characters; 81: 4,130
    assert Screen("short\ntext").text == "short\ntext"


def test_a_cut_inside_the_folded_block_closes_it():
    lines = ["<blockquote expandable>head", *("y" * 99 for _ in range(60)), "tail</blockquote>"]
    assert Screen("\n".join(lines)).text == "\n".join(lines[:41]) + "</blockquote>"  # 4,027 + 13 characters
