from dataclasses import FrozenInstanceError

import pytest

from coach.engine.rules import QUESTIONS_PER_DAY, RULES


def test_defaults_match_the_spec():
    assert (RULES.pass_at, RULES.min_answer_days) == (15, 5)
    assert (RULES.extras_per_mistake, RULES.max_extras_per_day) == (2, 2)
    assert (RULES.test_out_length, RULES.test_out_offer_after) == (5, 5)
    assert (RULES.stuck_from_answer, RULES.stuck_divisor) == (20, 4)
    assert RULES.review_gaps == (3, 7, 14, 30, 60, 120)
    assert (RULES.reopen_counter, RULES.signal_window, RULES.signal_fails_to_reopen) == (8, 3, 2)
    assert dict(RULES.active_themes) == {1: 1, 3: 2, 5: 2, 10: 3}
    assert dict(RULES.side_slots) == {1: 0, 3: 1, 5: 2, 10: 3}
    assert RULES.side_days_at_one == (3, 6)
    assert dict(RULES.down_threshold) == {1: 8, 3: 11, 5: 13, 10: 13}
    assert dict(RULES.up_threshold) == {1: 14, 3: 22, 5: 24, 10: 26}
    assert (RULES.first_offer_day, RULES.quiet_days, RULES.absence_reset_days) == (8, 14, 30)
    assert (RULES.level_up_check_length, RULES.level_up_check_pass) == (5, 3)
    assert (RULES.placement_questions, RULES.placement_tie_margin) == (10, 0.6)
    assert RULES.first_session_questions == 3
    assert (RULES.overflow_slots_at_one, RULES.overflow_slots_at_two, RULES.catch_up_slots) == (1, 2, 1)
    assert QUESTIONS_PER_DAY == (1, 3, 5, 10)


def test_rules_cannot_be_changed_in_place():
    with pytest.raises(FrozenInstanceError):
        RULES.pass_at = 14
    with pytest.raises(TypeError):
        RULES.active_themes[3] = 5
