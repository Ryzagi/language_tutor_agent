import pytest

from coach.content.fixture import fixture_themes
from coach.render.callbacks import (
    Ans,
    Ask,
    Down,
    Easy,
    Fr,
    Hard,
    Later,
    Misc,
    More,
    Next,
    Onb,
    PassChoice,
    Plc,
    Prof,
    Report,
    Rule,
    TestOut,
    Up,
    Wd,
)

INT4, BIGINT = 2_147_483_647, 9_223_372_036_854_775_807  # sent.serial is int; placement_run.id is bigint
ZONE = "America/Argentina/Buenos_Aires"  # upper bound for the zone lists of Tasks 23 and 26
KEY = "k" * 16  # the longest onboarding step or profile item allowed
THEME_IDS = [info.theme.id for info in fixture_themes()[0]]
LONGEST_THEME = max(THEME_IDS, key=lambda th: len(th.encode()))


@pytest.mark.parametrize(
    "data, packed",
    [
        (Ans(s=7, o=9), "a:7:9"),
        (Next(), "n"),
        (Later(), "l"),
        (Rule(s=7), "r:7"),
        (Report(s=7), "rp:7"),
        (More(), "m"),
        (Hard(), "h"),
        (Easy(), "e"),
        (Down(v=1), "d:1"),
        (Up(v=0), "u:0"),
        (TestOut(th="b1-x", v=1), "t:b1-x:1"),
        (PassChoice(th="b1-x", v=0), "p:b1-x:0"),
        (Onb(k="time", v="2130"), "o:time:2130"),
        (Plc(r=3, q=10, o=9), "pl:3:10:9"),
        (Prof(k="zone", v="Europe/Berlin"), "pf:zone:Europe/Berlin"),
        (Misc(k="del", v="ask"), "x:del:ask"),
        (Fr(k="rm", v=7), "fr:rm:7"),
        (Wd(k="know", w=7, d=3, i=2, n=10, y=1), "wd:know:7:3:2:10:1"),
        (Ask(k="ask", s=7), "q:ask:7"),
    ],
)
def test_the_packed_form(data, packed):
    assert data.pack() == packed
    assert type(data).unpack(packed) == data


@pytest.mark.parametrize(
    "data",
    [
        Ans(s=INT4, o=9),
        Next(),
        Later(),
        Rule(s=INT4),
        Report(s=INT4),
        More(),
        Hard(),
        Easy(),
        Down(v=1),
        Up(v=1),
        TestOut(th=LONGEST_THEME, v=1),
        PassChoice(th=LONGEST_THEME, v=1),
        Onb(k=KEY, v=ZONE),
        Plc(r=BIGINT, q=10, o=9),
        Prof(k=KEY, v=ZONE),
        Prof(k="drop", v=LONGEST_THEME),
        Misc(k="credits", v="pause"),
        Fr(k="nudge", v=BIGINT),  # a learner id is bigint
        Wd(k="know", w=BIGINT, d=INT4, i=10, n=10, y=10),
    ],
    ids=lambda data: type(data).__name__,
)
def test_every_class_fits_64_bytes_with_its_longest_value(data):
    packed = data.pack()  # aiogram raises ValueError past 64 bytes, or for a ':' inside a value
    assert len(packed.encode()) <= 64
    assert type(data).unpack(packed) == data


def test_every_fixture_theme_id_packs():
    for th in THEME_IDS:
        assert TestOut.unpack(TestOut(th=th, v=0).pack()).th == th
