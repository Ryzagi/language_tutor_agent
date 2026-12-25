from dataclasses import replace

import pytest

from coach.engine.effects import MoveDownOffer
from coach.engine.level_evidence import (
    WEIGHTS,
    Evidence,
    add_evidence,
    check_step,
    cleared,
    declined,
    evidence_for,
    offer_due,
    too_easy_allowed,
    too_hard_allowed,
)
from coach.engine.levels import Level
from coach.engine.notebook import (
    Answer,
    AnswerKind,
    LevelCounters,
    LevelUpCheck,
    Origin,
    Outcome,
    ThemeProgress,
    ThemeState,
)
from coach.engine.session import begin_day, set_questions
from tests.fixtures.maps import full_map, tiny_map
from tests.fixtures.notebooks import plain_notebook

S = ThemeState
B1 = Level.B1
MAIN, SPOT = AnswerKind.MAIN, AnswerKind.SPOT_CHECK
R, W, K = Outcome.RIGHT, Outcome.WRONG, Outcome.DONT_KNOW


def _nb(q=3, day=8, level=Level.B1, **counters):
    nb = plain_notebook(level, tiny_map(), questions_per_day=q)
    return replace(nb, day=day, counters=LevelCounters(**counters))


@pytest.mark.parametrize(
    "ev, right, down, up",
    [  # spec §13, the evidence table
        (Evidence.FIRST_ANSWER, True, -1, +1),
        (Evidence.FIRST_ANSWER, False, +1, -3),
        (Evidence.SPOT_ONE_BELOW, True, -1, +1),
        (Evidence.SPOT_ONE_BELOW, False, +2, -4),
        (Evidence.SPOT_TWO_BELOW, True, -1, 0),
        (Evidence.SPOT_TWO_BELOW, False, +2, -4),
        (Evidence.SPOT_FAR_BELOW, True, 0, 0),
        (Evidence.SPOT_FAR_BELOW, False, +2, -4),
    ],
)
def test_each_weight_from_the_spec_table(ev, right, down, up):
    assert WEIGHTS[(ev, right)] == (down, up)
    c = add_evidence(LevelCounters(down=5, up=5), ev, right)
    assert (c.down, c.up) == (5 + down, 5 + up)


def test_counters_never_go_below_zero_and_keep_other_fields():
    c = LevelCounters(down=0, up=2, down_quiet_until=30, up_quiet_until=40, too_easy_on=6)
    c = add_evidence(c, Evidence.SPOT_ONE_BELOW, True)
    assert (c.down, c.up) == (0, 3)
    c = add_evidence(c, Evidence.SPOT_ONE_BELOW, False)
    assert (c.down, c.up) == (2, 0)
    assert (c.down_quiet_until, c.up_quiet_until, c.too_easy_on) == (30, 40, 6)


@pytest.mark.parametrize(
    "level, theme_id, kind, before, expected",
    [
        (B1, "b1-passive", MAIN, {"state": S.ACTIVE}, Evidence.FIRST_ANSWER),
        (B1, "b1-passive", MAIN, {"state": S.ACTIVE, "main_answers": 1}, None),
        # back from a pause: answers_since_start restarted at 0, main_answers did not
        (B1, "b1-passive", MAIN, {"state": S.ACTIVE, "main_answers": 4}, None),
        (B1, "b1-passive", MAIN, {"state": S.ACTIVE, "origin": Origin.REOPENED}, None),
        (B1, "a1-be", MAIN, {"state": S.ACTIVE, "origin": Origin.HOLE}, None),
        (B1, "b2-wish", MAIN, {"state": S.ACTIVE}, None),  # above his level
        (B1, "b1-passive", AnswerKind.ONE_MORE, {"state": S.ACTIVE}, None),
        (B1, "b1-passive", AnswerKind.EXTRA, {"state": S.ACTIVE}, None),
        (B1, "a2-past-simple", SPOT, {"state": S.ASSUMED_KNOWN}, Evidence.SPOT_ONE_BELOW),
        (B1, "a1-be", SPOT, {"state": S.ASSUMED_KNOWN}, Evidence.SPOT_TWO_BELOW),
        (Level.B2, "a1-be", SPOT, {"state": S.ASSUMED_KNOWN}, Evidence.SPOT_FAR_BELOW),
        (Level.C2, "a1-be", SPOT, {"state": S.ASSUMED_KNOWN}, Evidence.SPOT_FAR_BELOW),
        (B1, "a2-past-simple", SPOT, {"state": S.CHECKED_ONCE}, None),  # confirming check
        (B1, "a2-past-simple", AnswerKind.SECOND_CHECK, {"state": S.SUSPECT}, None),
        (B1, "b1-passive", SPOT, {"state": S.IN_PLAN, "entry_check": True}, None),
    ],
)
def test_evidence_for(level, theme_id, kind, before, expected):
    nb = plain_notebook(level, tiny_map())
    answer = Answer(theme_id, kind, W)  # the outcome does not choose the evidence
    assert evidence_for(nb, tiny_map(), answer, ThemeProgress(theme_id, **before)) is expected


@pytest.mark.parametrize("q, down_at, up_at", [(1, 8, 14), (3, 11, 22), (5, 13, 24), (10, 13, 26)])
def test_thresholds_per_setting(q, down_at, up_at):
    assert offer_due(_nb(q, down=down_at - 1)) is None
    assert offer_due(_nb(q, down=down_at)) == "down"
    assert offer_due(_nb(q, up=up_at - 1)) is None
    assert offer_due(_nb(q, up=up_at)) == "up"


def test_no_offer_before_day_8_and_a_counter_over_the_line_fires_on_day_8():
    assert offer_due(_nb(day=7, down=20, up=30)) is None
    assert offer_due(_nb(day=8, down=20)) == "down"
    assert offer_due(_nb(day=8, up=30)) == "up"


def test_down_comes_before_up():
    assert offer_due(_nb(down=11, up=22)) == "down"


def test_changing_the_setting_keeps_the_points_and_uses_the_new_line():
    # spec §13: the points stay and the new line applies, from the day the setting takes effect
    nb = _nb(q=3, down=11)  # 3 a day: line 11
    assert offer_due(nb) == "down"
    five = set_questions(nb, 5)
    assert offer_due(five) == "down"  # the day he taps it, the old line still applies
    five, effects = begin_day(five, tiny_map())
    assert (five.questions_per_day, five.counters.down) == (5, 11)  # 5 a day: line 13
    assert MoveDownOffer(Level.A2) not in effects and offer_due(five) is None
    one, effects = begin_day(set_questions(nb, 1), tiny_map())
    assert (one.questions_per_day, one.counters.down) == (1, 11)  # 1 a day: line 8
    assert MoveDownOffer(Level.A2) in effects and one.move_down_offered


def test_quiet_period_blocks_only_its_own_kind():
    assert offer_due(_nb(day=23, down=11, down_quiet_until=24)) is None
    assert offer_due(_nb(day=24, down=11, down_quiet_until=24)) == "down"
    assert offer_due(_nb(day=23, down=11, up=22, down_quiet_until=24)) == "up"


def test_no_move_down_from_a0_and_no_check_from_c1_or_c2():
    assert offer_due(_nb(level=Level.A0, down=11)) is None
    assert offer_due(_nb(level=Level.A0, down=11, up=22)) == "up"
    assert offer_due(_nb(level=Level.C1, up=22)) is None
    assert offer_due(_nb(level=Level.C2, up=22)) is None
    assert offer_due(_nb(level=Level.C1, down=11)) == "down"


def test_no_second_offer_while_one_is_open():
    assert offer_due(replace(_nb(down=11), move_down_offered=True)) is None
    assert offer_due(replace(_nb(up=22), level_up_check=LevelUpCheck())) is None


def test_declined_zeroes_that_counter_and_starts_14_quiet_days():
    c = LevelCounters(down=12, up=7, too_easy_on=3)
    d = declined(c, "down", 10)
    assert (d.down, d.up, d.down_quiet_until, d.up_quiet_until, d.too_easy_on) == (0, 7, 24, 0, 3)
    u = declined(c, "up", 10)
    assert (u.down, u.up, u.down_quiet_until, u.up_quiet_until) == (12, 0, 0, 24)


def test_cleared_zeroes_both_counters_and_keeps_the_rest():
    c = LevelCounters(down=5, up=9, down_quiet_until=20, up_quiet_until=30, too_easy_on=4)
    assert cleared(c) == LevelCounters(down=0, up=0, down_quiet_until=20, up_quiet_until=30, too_easy_on=4)


def test_too_hard_on_any_day_above_a0():
    assert not too_hard_allowed(_nb(level=Level.A0), tiny_map())
    assert too_hard_allowed(_nb(level=Level.A1, day=1), tiny_map())
    assert too_hard_allowed(_nb(day=3, down_quiet_until=17), tiny_map())  # after "Stay": still allowed (§12)


def test_too_easy_once_in_14_days_and_not_from_c1():
    assert too_easy_allowed(_nb(day=1), tiny_map())
    assert not too_easy_allowed(_nb(day=18, too_easy_on=5), tiny_map())
    assert too_easy_allowed(_nb(day=19, too_easy_on=5), tiny_map())
    assert not too_easy_allowed(_nb(level=Level.C1), full_map())
    assert not too_easy_allowed(_nb(level=Level.C2), full_map())


@pytest.mark.parametrize(
    "outcomes, verdicts",
    [  # 3 right of 5 moves him up (§13; 4 of 5 was rejected by simulation)
        ((R, R, R), (None, None, True)),
        ((R, W, R, W, R), (None, None, None, None, True)),
        ((W, R, W, R, W), (None, None, None, None, False)),
        ((W, W, W), (None, None, False)),
        ((K, R, K, K), (None, None, None, False)),
    ],
)
def test_level_up_check_passes_at_3_of_5(outcomes, verdicts):
    chk, got = LevelUpCheck(), []
    for o in outcomes:
        chk, verdict = check_step(chk, o)
        got.append(verdict)
    assert tuple(got) == verdicts
    assert chk.asked == len(outcomes)
