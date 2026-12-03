from dataclasses import replace

import pytest

from coach.engine.levels import Level
from coach.engine.notebook import AnswerKind, ExerciseRequest, Outcome, Purpose
from coach.engine.requests import KIND_FOR
from coach.sim.learner import LearnerModel, SimLearner
from tests.fixtures.maps import full_map

TMAP = full_map(0)
A0 = TMAP.at(Level.A0)[0].id
A2 = TMAP.at(Level.A2)[0].id
B1 = TMAP.at(Level.B1)[0].id
B2 = TMAP.at(Level.B2)[0].id
SEEDS = range(400)
# With idk 0.5 and 4 options: P(right) = 0.125 + 0.875 * s, s = sigmoid(slope * (ability - difficulty)).


def main(theme_id: str, **fields) -> ExerciseRequest:
    return ExerciseRequest(theme_id, Purpose.MAIN, **fields)


def share_right(model, theme_id, *, before=0, gap=0, seeds=SEEDS, **fields) -> float:
    """Share of learners (placed B1) right on one answer given on day 1 + gap,
    after `before` plain answers on day 1."""
    right = 0
    for seed in seeds:
        learner = SimLearner(model, TMAP, Level.B1, seed)
        for _ in range(before):
            learner.answer(main(theme_id), 1)
        right += learner.answer(main(theme_id, **fields), 1 + gap).outcome is Outcome.RIGHT
    return right / len(seeds)


def test_answer_echoes_the_request():
    learner = SimLearner(LearnerModel(ability=3.5), TMAP, Level.B1, 0)
    for purpose in Purpose:
        if purpose is Purpose.FOCUS:
            continue
        a = learner.answer(ExerciseRequest(B1, purpose), 1)
        assert (a.theme_id, a.kind) == (B1, KIND_FOR[purpose])


def test_a_focus_answer_uses_the_familys_last_wrong_theme():
    learner = SimLearner(LearnerModel(ability=-20.0, learn=0.0), TMAP, Level.B1, 0)
    tag = TMAP.get(B1).tags[0]
    while learner.answer(main(B1), 1).outcome is not Outcome.WRONG:
        pass
    focus = ExerciseRequest("", Purpose.FOCUS, family=TMAP.family(tag))
    answers = [learner.answer(focus, 1) for _ in range(40)]
    assert {(a.theme_id, a.kind) for a in answers} == {(B1, AnswerKind.FOCUS)}
    assert {a.chosen_tag for a in answers if a.outcome is Outcome.WRONG} == {tag}


def test_a_focus_answer_with_no_wrong_yet_uses_the_familys_first_theme():
    first = TMAP.at(Level.A0)[0]
    learner = SimLearner(LearnerModel(ability=-20.0, learn=0.0), TMAP, Level.B1, 0)
    focus = ExerciseRequest("", Purpose.FOCUS, family=TMAP.family(first.tags[0]))
    wrong = [a.chosen_tag for a in (learner.answer(focus, 1) for _ in range(40))
             if a.outcome is Outcome.WRONG]
    assert wrong and set(wrong) == {first.tags[0]}


def test_outcome_shares_when_he_cannot_answer():
    learner = SimLearner(LearnerModel(ability=-20.0, learn=0.0), TMAP, Level.B1, 0)
    answers = [learner.answer(main(B1), 1) for _ in range(4000)]
    share = {o: sum(a.outcome is o for a in answers) / 4000 for o in Outcome}
    # s ~ 0: right (1 - idk) / options = 0.125; "I don't know" idk = 0.5; wrong 0.375
    assert share[Outcome.RIGHT] == pytest.approx(0.125, abs=0.03)
    assert share[Outcome.DONT_KNOW] == pytest.approx(0.5, abs=0.03)
    assert share[Outcome.WRONG] == pytest.approx(0.375, abs=0.03)
    assert {a.chosen_tag for a in answers if a.outcome is Outcome.WRONG} == {TMAP.get(B1).tags[0]}
    assert {a.chosen_tag for a in answers if a.outcome is not Outcome.WRONG} == {None}


def test_a_strong_learner_is_always_right():
    learner = SimLearner(LearnerModel(ability=20.0), TMAP, Level.B1, 0)
    assert all(learner.answer(main(B2), 1).outcome is Outcome.RIGHT for _ in range(200))


def test_practice_lowers_difficulty_down_to_ability_minus_two():
    model = LearnerModel(ability=3.5)
    assert share_right(model, B2) < 0.45              # start ~4.5: 0.31 (s = sigmoid(-1.3))
    assert share_right(model, B2, before=29) > 0.85   # floor 3.5 - 2.0 = 1.5: 0.94 (s = sigmoid(2.6))
    # learn 1.0 would go far below the floor in 10 answers; at the floor he still misses 6%
    assert 0.88 < share_right(replace(model, learn=1.0), B2, before=10) < 0.98


def test_practice_never_raises_a_theme_below_the_floor():
    # A0 starts ~0.5, below the floor 5.5 - 2.0 = 3.5; slope 0.5 makes the gap visible:
    # kept at 0.5 -> 0.93 (s = sigmoid(2.5)); raised to 3.5 -> 0.76 (s = sigmoid(1.0))
    model = LearnerModel(ability=5.5, slope=0.5, hole_share=0.0)
    assert share_right(model, A0, before=5) > 0.85


def test_holes_are_harder_and_only_below_the_placed_level():
    no_holes = LearnerModel(ability=3.5, learn=0.0, hole_share=0.0)
    all_holes = LearnerModel(ability=3.5, learn=0.0, hole_share=1.0)
    assert share_right(no_holes, A2) > 0.70    # start 2.5: 0.81
    assert share_right(all_holes, A2) < 0.55   # start 2.5 + 1.5: 0.43
    assert share_right(all_holes, B1) > 0.45   # his own level is never a hole: 0.56 (not 0.23)


def test_the_rule_card_helps_once():
    model = LearnerModel(ability=3.5, learn=0.0)
    with_card = share_right(model, B1, seeds=range(1000), show_rule_card=True)   # 3.2: 0.65
    without = share_right(model, B1, seeds=range(1000))                         # 3.5: 0.56
    assert with_card - without > 0.04
    learner = SimLearner(model, TMAP, Level.B1, 0)
    answers = [learner.answer(main(B1, show_rule_card=True), 1) for _ in range(3000)]
    assert sum(a.outcome is Outcome.RIGHT for a in answers) / 3000 < 0.9   # every-time card -> 1.0


def test_contrast_is_harder():
    learner = SimLearner(LearnerModel(ability=3.5, learn=0.0), TMAP, Level.B1, 0)
    plain = contrast = 0
    for _ in range(5000):
        plain += learner.answer(main(B1), 1).outcome is Outcome.RIGHT
        contrast += learner.answer(main(B1, contrast=True), 1).outcome is Outcome.RIGHT
    assert (plain - contrast) / 5000 > 0.04    # +0.3: 0.56 -> 0.48


def test_forgetting_returns_to_the_start_and_no_further():
    model = LearnerModel(ability=3.5, learn=1.0, forget=0.01, hole_share=0.0)
    # B2 practised to 1.5 on day 1; +0.01 x 300 days brings it back to ~4.5: 0.31, not 0.94
    assert share_right(model, B2, before=10, gap=300) < 0.6
    # A2 practised to 1.5; 1000 days of drift stop at its start 2.5: 0.81, not 0.125
    assert share_right(model, A2, before=1, gap=1000) > 0.65


def test_the_same_seed_gives_the_same_answers():
    model = LearnerModel(ability=3.5, learn=0.0)

    def outcomes(seed):
        learner = SimLearner(model, TMAP, Level.B1, seed)
        return [learner.answer(main(B1), 1).outcome for _ in range(50)]

    assert outcomes(7) == outcomes(7)
    assert outcomes(7) != outcomes(8)
