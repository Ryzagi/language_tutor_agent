from dataclasses import replace

import pytest

from coach.engine.levels import Level
from coach.engine.notebook import (
    Answer,
    AnswerKind,
    ExerciseRequest,
    FocusThread,
    LevelUpCheck,
    Outcome,
    Purpose,
    SideKind,
    ThemeProgress,
    ThemeState,
    progress_of,
    with_progress,
)
from coach.engine.plan import active
from coach.engine.requests import KIND_FOR
from coach.engine.session import (
    answer_level_up_offer,
    begin_day,
    extras_now,
    new_notebook,
    next_request,
    one_more,
    record_answer,
    set_questions,
    skip_open,
    start_test_out,
)
from coach.engine.side import pick_side
from coach.engine.slots import day_slots
from tests.fixtures.maps import tiny_map
from tests.fixtures.notebooks import plain_notebook

M = tiny_map()
PP, CO, PA, UT = "b1-present-perfect", "b1-conditionals", "b1-passive", "b1-used-to"
PS = "a2-past-simple"  # prerequisite of b1-present-perfect and b1-passive
B2_FIRST, B2_SECOND = "b2-third-conditional", "b2-wish"  # the level above B1, in map order
BELOW_B1 = [theme.id for theme in M.themes.values() if theme.level < Level.B1]


def learner(*progress, day=20, **fields):
    """B1 at 3 a day on day 20, past the first theme's week, b1-present-perfect active since day 1."""
    nb = plain_notebook(Level.B1, M)
    nb = with_progress(nb, ThemeProgress(PP, ThemeState.ACTIVE, counter=8, main_answers=10, started_on=1))
    for p in progress:
        nb = with_progress(nb, p)
    nb = replace(nb, day=day, first_theme=PP, **fields)
    return replace(nb, today=day_slots(nb))


def checking(**fields):
    """learner() with a level-up check offered."""
    return learner(**{"level_up_check": LevelUpCheck(), **fields})


def repeating(theme_id, due):
    return ThemeProgress(
        theme_id,
        ThemeState.PASSED_REPEATING,
        counter=15,
        passed_on=1,
        review_step=2,
        review_due=due,
        last_review_on=due - 14,
    )


def unservable(nb, *keys):
    return replace(nb, today=replace(nb.today, unservable=frozenset(keys)))


def right(nb, req):
    return record_answer(nb, M, Answer(req.theme_id, KIND_FOR[req.purpose], Outcome.RIGHT))[0]


def test_a_first_session_with_no_stock_asks_its_theme_once():
    nb, opened = new_notebook(Level.B1, M), []
    while True:
        nb, req = next_request(nb, M)
        if req is None:
            break
        opened.append(req.theme_id)
        nb = skip_open(nb)
    assert opened == [PP]  # was [PP, PP, PP]
    assert (nb.today.skipped, nb.today.unservable) == (3, frozenset({PP}))


def test_an_unservable_prerequisite_check_is_asked_once_a_day():
    nb = set_questions(new_notebook(Level.B1, M), 10)
    for _ in range(8):
        nb, _ = begin_day(nb, M)
    assert (nb.day, active(nb), nb.today.main_slots, nb.today.side_slots) == (9, [PP, CO, PA], 7, 3)
    served, skipped = [], []
    while True:
        nb, req = next_request(nb, M)
        if req is None:
            break
        if req.side_kind is None:  # every main question is in stock and answered right
            served.append((req.theme_id, req.show_rule_card))
            nb = right(nb, req)
        else:  # no check of any kind is in stock
            skipped.append(req.theme_id)
            nb = skip_open(nb)
    assert skipped == [PS, "a1-articles", "a2-comparatives", "a2-some-any"]  # was PS five times
    assert (PA, True) in served  # b1-passive starts without its prerequisite check


def test_a_skipped_one_more_turns_to_another_theme():
    nb = learner(ThemeProgress(CO, ThemeState.ACTIVE, counter=3, main_answers=3, started_on=10), repeating(UT, 15))
    nb = replace(nb, today=replace(nb.today, served_main=2, served_side=1, answered=3))  # the planned set is done
    asked = []
    for _ in range(4):
        nb, req = one_more(nb, M)
        if req is None:
            break
        asked.append((req.theme_id, req.purpose))
        nb = skip_open(nb)
    assert asked == [(UT, Purpose.REVIEW), (PP, Purpose.ONE_MORE), (CO, Purpose.ONE_MORE)]  # was UT four times


RETIRED = [
    ThemeProgress(theme.id, ThemeState.PASSED_RETIRED, counter=15, passed_on=5)
    for theme in M.themes.values()
    if theme.level >= Level.B1
]


@pytest.mark.parametrize(
    "nb, skipped, expected",
    [
        (
            learner(ThemeProgress(CO, ThemeState.ACTIVE, counter=3, main_answers=3, started_on=10)),
            PP,
            ExerciseRequest(CO, Purpose.MAIN),
        ),
        (learner(ThemeProgress(CO, ThemeState.IN_PLAN, entry_check=True)), CO, ExerciseRequest(PP, Purpose.MAIN)),
        (
            learner(ThemeProgress(PA, ThemeState.ACTIVE, started_on=21), day=21),
            PS,
            ExerciseRequest(PA, Purpose.MAIN, show_rule_card=True),
        ),
        (learner(repeating(UT, 15), repeating(CO, 17)), UT, ExerciseRequest(CO, Purpose.REVIEW)),
        (learner(*RETIRED, repeating(PA, 30), repeating(UT, 25)), UT, ExerciseRequest(PA, Purpose.REVIEW)),
    ],
    ids=["next-in-turn", "entry-check", "prerequisite-check", "overflow-review", "map-finished-review"],
)
def test_a_main_slot_passes_over_an_unservable_theme(nb, skipped, expected):
    assert next_request(nb, M)[1].theme_id == skipped  # what the slot asks while the theme is servable
    assert next_request(unservable(nb, skipped), M)[1] == expected


def test_a_main_slot_with_no_servable_active_theme_is_skipped():
    nb = unservable(learner(repeating(UT, 30)), PP)  # a review due on day 30 could be brought forward: it is not
    nb, req = next_request(nb, M)
    assert (nb.today.served_main, nb.today.skipped) == (2, 2)
    assert req == ExerciseRequest(PS, Purpose.SPOT_CHECK, side_kind=SideKind.PREREQ_CHECK)  # the side slot


def test_a_side_slot_with_only_unservable_candidates_becomes_a_main_slot():
    nb = unservable(learner(), *BELOW_B1)  # every check a side slot could ask today
    asked = []
    for _ in range(3):
        nb, req = next_request(nb, M)
        asked.append((req.theme_id, req.purpose, req.side_kind))
        nb = right(nb, req)
    assert asked == [(PP, Purpose.MAIN, None)] * 3
    assert (nb.today.served_side, nb.today.skipped) == (1, 0)


def test_a_skipped_focus_slot_is_not_asked_again_that_day():
    nb = learner(focus=FocusThread("tense", started_on=18), recent_side=(SideKind.SPOT_CHECK,))
    nb = replace(nb, today=replace(nb.today, served_main=2, answered=2))  # the side slot is next
    nb, req = next_request(nb, M)
    assert (req.purpose, req.family) == (Purpose.FOCUS, "tense")
    nb = skip_open(nb)
    assert nb.today.unservable == frozenset({"family:tense"})
    assert pick_side(nb, M) == (SideKind.PREREQ_CHECK, PS)  # the next step, not the family again


def test_extras_on_an_unservable_theme_are_dropped():
    nb = learner()
    nb = replace(nb, today=replace(nb.today, extras_theme=PP, extras_left=2, extras_avoid_kind="fill_gap"))
    nb, extra = extras_now(nb)
    nb = skip_open(nb)  # uses one extra up, as before
    assert (extra.purpose, nb.today.extras_left) == (Purpose.EXTRA, 1)
    nb, req = extras_now(nb)
    assert (req, nb.today.extras_left) == (None, 0)


def test_a_level_up_check_asks_around_an_unservable_theme():
    nb, first = answer_level_up_offer(checking(), M, True)
    nb = skip_open(nb)  # no exercise for it: the run ends unused and the check stands offered
    assert (first.theme_id, nb.level_up_check, nb.today.open) == (B2_FIRST, LevelUpCheck(), None)
    nb, req = answer_level_up_offer(nb, M, True)
    asked = []
    while req is not None and len(asked) < 5:
        asked.append(req.theme_id)
        nb = right(nb, req)
        req = nb.today.open
    assert asked == [B2_SECOND] * 3  # was B2_FIRST, B2_SECOND, B2_FIRST; 3 right pass the check (§13)
    assert nb.level is Level.B2


def test_a_level_up_check_with_nothing_servable_stays_offered():
    nb = checking()
    for _ in range(2):  # each theme of B2 is asked once and has no exercise
        nb, _ = answer_level_up_offer(nb, M, True)
        nb = skip_open(nb)
    assert nb.today.unservable == frozenset({B2_FIRST, B2_SECOND})
    again, req = answer_level_up_offer(nb, M, True)
    assert again is nb and req is None  # not a decline: no quiet days, the offer stands
    assert nb.level_up_check == LevelUpCheck()


def test_a_level_up_check_with_nothing_left_to_serve_ends_unused():
    # b2-wish has had a main answer since its check question opened; b2-third-conditional was skipped today
    nb = checking(level_up_check=LevelUpCheck(asked=1, right=1))
    nb = with_progress(nb, ThemeProgress(B2_SECOND, ThemeState.ACTIVE, main_answers=1, started_on=19))
    check = ExerciseRequest(B2_SECOND, Purpose.LEVEL_UP_CHECK, planned=False)
    nb = replace(nb, today=replace(nb.today, open=check, unservable=frozenset({B2_FIRST})))
    nb, effects = record_answer(nb, M, Answer(B2_SECOND, AnswerKind.LEVEL_UP_CHECK, Outcome.RIGHT))
    assert (effects, nb.today.open, nb.level_up_check) == ([], None, LevelUpCheck())  # offered again, not declined


def test_no_test_out_on_an_unservable_theme():
    nb, first = start_test_out(learner(), M, CO)
    nb = skip_open(nb)  # the run ends unused
    assert (first.purpose, progress_of(nb, CO).test_out_used, nb.test_out) == (Purpose.TEST_OUT, False, None)
    again, req = start_test_out(nb, M, CO)
    assert again is nb and req is None


def test_the_next_day_serves_the_theme_again():
    nb, _ = next_request(new_notebook(Level.B1, M), M)
    nb, _ = begin_day(skip_open(nb), M)
    assert nb.today.unservable == frozenset()
    assert next_request(nb, M)[1].theme_id == PP


def test_a_day_the_stock_could_not_serve_is_no_missed_day():
    nb = replace(new_notebook(Level.B1, M), missed_days=2, absent_days=2)
    unserved = replace(nb, today=replace(nb.today, served_main=3, skipped=3))  # every slot skipped, none answered
    after, _ = begin_day(unserved, M)
    assert (after.missed_days, after.absent_days) == (2, 2)  # the stock missed the day, not he
    silent = replace(nb, today=replace(nb.today, served_main=3, skipped=2))  # a question was served, none answered
    after, _ = begin_day(silent, M)
    assert (after.missed_days, after.absent_days) == (3, 3)
