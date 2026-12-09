"""The blind solve and the pairwise check: what the checker model sees, and how its answers become a verdict."""

import re
from collections.abc import Sequence

import pytest

from coach.ai.api import AiError, AiRefused, Step, Usage
from coach.content.model import ExerciseKind, ThemeInfo
from coach.pipeline.candidate import CandidateDraft
from coach.pipeline.checks import (
    BOTH_COUNT,
    KIND_TASKS,
    PAIR_INSTRUCTIONS,
    SOLVE_INSTRUCTIONS,
    Fit,
    Pick,
    Verdict,
    blind_solve,
    pair_prompt,
    pairwise,
    solve_prompt,
)
from coach.pipeline.orders import Order
from tests.pipeline.fake_ai import ScriptedAi
from tests.pipeline.samples import draft_for, info_with_notes, order_for

THEME = "b1-present-perfect"  # B1: four options
SEEDS = range(20)
FILL_GAP = ExerciseKind.FILL_GAP


def sample(content, theme: str = THEME, kind: ExerciseKind = FILL_GAP) -> tuple[ThemeInfo, Order, CandidateDraft]:
    """A theme with notes, an order of ``kind`` on it and a good draft for the order, the right option first."""
    info = info_with_notes(content, theme)
    order = order_for(info, kind)
    return info, order, draft_for(order, info)


def texts(draft: CandidateDraft) -> list[str]:
    return [option.text for option in draft.options]


def numbered(prompt: str) -> list[str]:
    """The option texts a solve prompt shows, in their numbered order."""
    found = re.findall(r"^(\d+)\. (.+)$", prompt, flags=re.MULTILINE)
    assert [int(number) for number, _text in found] == list(range(1, len(found) + 1))
    return [text for _number, text in found]


def paired(prompt: str) -> tuple[str, str]:
    """The two option texts a pair prompt shows, first and second."""
    lines = prompt.splitlines()
    [first] = [line.removeprefix("first: ") for line in lines if line.startswith("first: ")]
    [second] = [line.removeprefix("second: ") for line in lines if line.startswith("second: ")]
    return first, second


def pick(choice: int, more: bool = False) -> Pick:
    return Pick(choice=choice, more_than_one_fits=more)


async def shown(kind: ExerciseKind, sentence: str, options: Sequence[str], right: int, seed: int) -> list[list[str]]:
    """The options as the two calls of a blind solve with these parts show them, read from the prompts of two runs: one
    that ends at its first call, then one whose first pick is right, so that the second call is made."""
    first_only = ScriptedAi()
    first_only.push(Step.SOLVE, pick(0))
    await blind_solve(first_only, kind, sentence, options, right, seed)
    first = numbered(first_only.calls[0].prompt)
    both = ScriptedAi()
    both.push(Step.SOLVE, pick(first.index(options[right]) + 1), pick(0))
    await blind_solve(both, kind, sentence, options, right, seed)
    assert len(both.calls) == 2 and numbered(both.calls[0].prompt) == first
    return [first, numbered(both.calls[1].prompt)]


async def right_picks(kind: ExerciseKind, sentence: str, options: Sequence[str], right: int, seed: int) -> list[Pick]:
    """The two picks that pass a blind solve with these parts."""
    return [pick(order.index(options[right]) + 1) for order in await shown(kind, sentence, options, right, seed)]


async def right_sides(kind: ExerciseKind, sentence: str, right: str, wrong: Sequence[str], seed: int) -> list[str]:
    """The side, "first" or "second", on which each call of a pairwise check with these parts shows the right option,
    read from runs that answer every call before it rightly and end on "both"."""
    sides: list[str] = []
    for _other in wrong:
        probe = ScriptedAi()
        probe.push(Step.PAIRWISE, *(Fit(fits=side) for side in sides), Fit(fits="both"))
        await pairwise(probe, kind, sentence, right, wrong, seed)
        sides.append("first" if paired(probe.calls[-1].prompt)[0] == right else "second")
    return sides


async def right_fits(kind: ExerciseKind, sentence: str, right: str, wrong: Sequence[str], seed: int) -> list[Fit]:
    """The answers that pass a pairwise check with these parts."""
    return [Fit(fits=side) for side in await right_sides(kind, sentence, right, wrong, seed)]


def test_the_solver_sees_the_sentence_and_the_option_texts_and_nothing_else(content):
    info, order, draft = sample(content)
    prompt = solve_prompt(order.kind, draft.sentence, [o.text for o in draft.options])
    assert draft.sentence in prompt and all(o.text in prompt for o in draft.options)
    for hidden in [
        draft.full_sentence,
        info.title_en,
        *order.mistakes,
        *(o.why_en for o in draft.options),
        *(o.why_ru for o in draft.options),
    ]:
        assert hidden not in prompt
    assert KIND_TASKS[order.kind].fits in prompt
    assert numbered(prompt) == texts(draft)


@pytest.mark.parametrize("kind", list(ExerciseKind))
async def test_neither_check_tells_which_option_was_marked_right(content, kind):
    info, order, draft = sample(content, kind=kind)
    assert info.notes is not None
    options = texts(draft)
    # the full sentence is hidden unless it is the right option's text, as in pick_sentence and pick_reply
    hidden = [
        info.title_en,
        info.title_ru,
        *order.mistakes,
        *(text for o in draft.options for text in (o.why_ru, o.why_en)),
        *(text for m in info.notes.mistakes for text in (m.what_en, m.what_ru)),
        *([draft.full_sentence] if draft.full_sentence not in options else []),
        *([draft.translation_ru] if draft.translation_ru is not None else []),
        *([draft.gloss] if draft.gloss is not None else []),
    ]
    solves, pairs = ScriptedAi(), ScriptedAi()  # every run passes, so that every call is made
    for right in range(len(options)):  # every option in turn marked right, and every seed
        for seed in SEEDS:
            solves.push(Step.SOLVE, *await right_picks(kind, draft.sentence, options, right, seed))
            assert (await blind_solve(solves, kind, draft.sentence, options, right, seed)).passed
            others = [text for index, text in enumerate(options) if index != right]
            pairs.push(Step.PAIRWISE, *await right_fits(kind, draft.sentence, options[right], others, seed))
            assert (await pairwise(pairs, kind, draft.sentence, options[right], others, seed)).passed
    per_right = len(SEEDS) * 2
    assert len(options) == 4 and len(solves.calls) == 4 * per_right and len(pairs.calls) == 4 * len(SEEDS) * 3
    assert {call.instructions for call in solves.calls} == {SOLVE_INSTRUCTIONS}
    assert {call.instructions for call in pairs.calls} == {PAIR_INSTRUCTIONS}
    for call in solves.calls:
        assert call.prompt == solve_prompt(kind, draft.sentence, numbered(call.prompt))
    for call in pairs.calls:
        assert call.prompt == pair_prompt(kind, draft.sentence, *paired(call.prompt))
    for call in [*solves.calls, *pairs.calls]:
        assert "right" not in call.prompt.lower()
        for text in hidden:
            assert text not in call.prompt, text
    # four options: whichever one is marked right, a seed shows the same prompts
    runs = [
        [call.prompt for call in solves.calls[start : start + per_right]]
        for start in range(0, 4 * per_right, per_right)
    ]
    assert all(run == runs[0] for run in runs)


async def test_a_pair_looks_the_same_whichever_of_the_two_is_right(content):
    _info, order, draft = sample(content)
    one, other = texts(draft)[:2]
    seen: dict[str, set[str]] = {}
    for right, wrong in ((one, other), (other, one)):
        ai = ScriptedAi()
        for seed in SEEDS:
            ai.push(Step.PAIRWISE, Fit(fits="first"))
            await pairwise(ai, order.kind, draft.sentence, right, [wrong], seed)
        seen[right] = {call.prompt for call in ai.calls}
    assert seen[one] == seen[other] and len(seen[one]) == 2


async def test_two_right_picks_pass(content):
    _info, order, draft = sample(content)
    options = texts(draft)
    first, second = await shown(order.kind, draft.sentence, options, 0, seed=7)
    ai = ScriptedAi()
    ai.push(Step.SOLVE, pick(first.index(options[0]) + 1), pick(second.index(options[0]) + 1))
    verdict = await blind_solve(ai, order.kind, draft.sentence, options, 0, seed=7)
    assert verdict == Verdict("solve", True, "", Usage(200, 100))
    assert [(call.step, call.schema, call.instructions) for call in ai.calls] == [
        (Step.SOLVE, Pick, SOLVE_INSTRUCTIONS)
    ] * 2
    assert [call.prompt for call in ai.calls] == [solve_prompt(order.kind, draft.sentence, o) for o in (first, second)]


@pytest.mark.parametrize("count", [2, 3, 4])
async def test_the_two_calls_show_the_options_in_opposite_orders(content, count):
    _info, order, draft = sample(content)
    options = texts(draft)[:count]
    firsts = set()
    for right in range(count):
        for seed in SEEDS:
            first, second = await shown(order.kind, draft.sentence, options, right, seed)
            assert sorted(first) == sorted(options) and second == first[::-1]
            assert first.index(options[right]) != second.index(options[right])
            assert [first, second] == await shown(order.kind, draft.sentence, options, right, seed)  # the seed decides
            firsts.add(tuple(first))
    assert len(firsts) > 1  # the seed mixes the options


async def test_one_wrong_pick_fails_and_the_detail_says_which(content):
    _info, order, draft = sample(content)
    options = texts(draft)
    first, second = await shown(order.kind, draft.sentence, options, 0, seed=3)
    ai = ScriptedAi()
    ai.push(Step.SOLVE, pick(first.index(options[0]) + 1), pick(second.index(options[2]) + 1))
    verdict = await blind_solve(ai, order.kind, draft.sentence, options, 0, seed=3)
    assert verdict.check == "solve" and not verdict.passed
    assert verdict.detail == f'in the reversed order the solver picked "{options[2]}", not "{options[0]}"'
    assert len(ai.calls) == 2 and verdict.usage == Usage(200, 100)  # a failed second pick: both calls were made


FIRST_PICKS = {  # a first pick that fails -> the pick, made from the options as the first call shows them
    "a wrong option": lambda options, first: pick(first.index(options[1]) + 1),
    "more than one fits": lambda options, first: pick(first.index(options[0]) + 1, more=True),
    "no option fits": lambda options, first: pick(0),
    "no option's number": lambda options, first: pick(5),
}


@pytest.mark.parametrize("failed", list(FIRST_PICKS))
async def test_a_failed_first_pick_ends_the_solve_without_the_second_call(content, failed):
    _info, order, draft = sample(content)
    options = texts(draft)
    first, second = await shown(order.kind, draft.sentence, options, 0, seed=6)
    ai = ScriptedAi()
    ai.push(Step.SOLVE, FIRST_PICKS[failed](options, first), pick(second.index(options[0]) + 1))
    verdict = await blind_solve(ai, order.kind, draft.sentence, options, 0, seed=6)
    assert not verdict.passed and verdict.detail.startswith("in the first order ")
    assert len(ai.calls) == 1 and verdict.usage == Usage(100, 50)


async def test_a_pick_that_says_more_than_one_fits_fails_even_when_it_is_right(content):
    _info, order, draft = sample(content)
    options = texts(draft)
    first, second = await shown(order.kind, draft.sentence, options, 0, seed=5)
    ai = ScriptedAi()
    ai.push(Step.SOLVE, pick(first.index(options[0]) + 1), pick(second.index(options[0]) + 1, more=True))
    verdict = await blind_solve(ai, order.kind, draft.sentence, options, 0, seed=5)
    assert not verdict.passed and len(ai.calls) == 2
    assert (
        verdict.detail == f'in the reversed order the solver picked "{options[0]}" but said more than one option fits'
    )


async def test_a_wrong_pick_that_says_more_than_one_fits_says_both(content):
    _info, order, draft = sample(content)
    options = texts(draft)
    first, _second = await shown(order.kind, draft.sentence, options, 0, seed=5)
    ai = ScriptedAi()
    ai.push(Step.SOLVE, pick(first.index(options[1]) + 1, more=True))
    verdict = await blind_solve(ai, order.kind, draft.sentence, options, 0, seed=5)
    assert not verdict.passed and verdict.detail == (
        f'in the first order the solver picked "{options[1]}", not "{options[0]}", and said more than one option fits'
    )


@pytest.mark.parametrize("choice", [0, 5, -1])
async def test_a_pick_outside_the_options_fails(content, choice):
    _info, order, draft = sample(content)
    options = texts(draft)
    ai = ScriptedAi()
    ai.push(Step.SOLVE, pick(choice))
    verdict = await blind_solve(ai, order.kind, draft.sentence, options, 0, seed=1)
    assert not verdict.passed and len(ai.calls) == 1
    if choice == 0:  # the solver is told to answer 0 when no option fits
        assert verdict.detail == "in the first order the solver found no option that fits"
    else:
        assert (
            verdict.detail == f"in the first order the solver answered {choice}, which is no option's number (1 to 4)"
        )


async def test_the_verdict_s_usage_is_the_sum_of_its_calls(content):
    _info, order, draft = sample(content)
    right, *wrong = options = texts(draft)
    ai = ScriptedAi(usage=Usage(100, 50))
    ai.push(Step.SOLVE, *await right_picks(order.kind, draft.sentence, options, 0, seed=0))
    assert (await blind_solve(ai, order.kind, draft.sentence, options, 0, seed=0)).usage == Usage(200, 100)
    ai.push(Step.SOLVE, pick(0))
    assert (await blind_solve(ai, order.kind, draft.sentence, options, 0, seed=0)).usage == Usage(100, 50)
    fits = await right_fits(order.kind, draft.sentence, right, wrong, seed=0)
    cached = ScriptedAi(usage=Usage(100, 50, 30))
    cached.push(Step.PAIRWISE, *fits)
    assert (await pairwise(cached, order.kind, draft.sentence, right, wrong, seed=0)).usage == Usage(300, 150, 90)
    cached.push(Step.PAIRWISE, fits[0], Fit(fits="both"))
    assert (await pairwise(cached, order.kind, draft.sentence, right, wrong, seed=0)).usage == Usage(200, 100, 60)


async def test_pairwise_asks_once_for_each_wrong_option_and_passes_when_the_right_one_wins(content):
    _info, order, draft = sample(content)
    right, *wrong = texts(draft)
    ai = ScriptedAi()
    ai.push(Step.PAIRWISE, *await right_fits(order.kind, draft.sentence, right, wrong, seed=4))
    verdict = await pairwise(ai, order.kind, draft.sentence, right, wrong, seed=4)
    assert verdict == Verdict("pairwise", True, "", Usage(300, 150))
    assert len(ai.calls) == len(wrong) == 3
    for call, other in zip(ai.calls, wrong, strict=True):
        assert (call.step, call.schema, call.instructions) == (Step.PAIRWISE, Fit, PAIR_INSTRUCTIONS)
        assert set(paired(call.prompt)) == {right, other}
        assert call.prompt == pair_prompt(order.kind, draft.sentence, *paired(call.prompt))


async def test_both_fit_fails_and_names_the_option(content):
    _info, order, draft = sample(content)
    right, *wrong = texts(draft)
    fits = await right_fits(order.kind, draft.sentence, right, wrong, seed=2)
    ai = ScriptedAi()
    ai.push(Step.PAIRWISE, fits[0], Fit(fits="both"), fits[2])
    verdict = await pairwise(ai, order.kind, draft.sentence, right, wrong, seed=2)
    assert verdict.check == "pairwise" and not verdict.passed
    assert verdict.detail == f'the judge said both "{right}" and "{wrong[1]}" fit'
    assert len(ai.calls) == 2 and verdict.usage == Usage(200, 100)  # the third wrong option is not asked about


async def test_the_wrong_option_winning_fails(content):
    _info, order, draft = sample(content)
    right, *wrong = texts(draft)
    sides = await right_sides(order.kind, draft.sentence, right, wrong, seed=2)
    other_side = {"first": "second", "second": "first"}
    ai = ScriptedAi()
    ai.push(Step.PAIRWISE, Fit(fits=other_side[sides[0]]), Fit(fits=sides[1]), Fit(fits=sides[2]))
    verdict = await pairwise(ai, order.kind, draft.sentence, right, wrong, seed=2)
    assert not verdict.passed and verdict.detail == f'the judge said "{wrong[0]}" fits, not "{right}"'
    assert len(ai.calls) == 1 and verdict.usage == Usage(100, 50)  # the first pair failed: no other was asked about


def test_the_pair_prompt_says_both_dialects_count_and_hides_tags_and_explanations(content):
    info, order, draft = sample(content)
    right, wrong = draft.options[0], draft.options[1]
    prompt = pair_prompt(order.kind, draft.sentence, wrong.text, right.text)
    assert BOTH_COUNT in prompt and draft.sentence in prompt and KIND_TASKS[order.kind].fits in prompt
    assert paired(prompt) == (wrong.text, right.text)
    for hidden in [
        draft.full_sentence,
        info.title_en,
        *order.mistakes,
        *(o.why_en for o in draft.options),
        *(o.why_ru for o in draft.options),
    ]:
        assert hidden not in prompt


async def test_the_right_option_is_sometimes_first_and_sometimes_second(content):
    _info, order, draft = sample(content)
    right, wrong, *_rest = texts(draft)
    sides = [(await right_sides(order.kind, draft.sentence, right, [wrong], seed))[0] for seed in SEEDS]
    assert set(sides) == {"first", "second"}
    assert sides == [(await right_sides(order.kind, draft.sentence, right, [wrong], seed))[0] for seed in SEEDS]


async def test_the_right_option_changes_sides_from_one_wrong_option_to_the_next(content):
    _info, order, draft = sample(content)
    right, *wrong = texts(draft)
    runs = {tuple(await right_sides(order.kind, draft.sentence, right, wrong, seed)) for seed in SEEDS}
    assert runs == {("first", "second", "first"), ("second", "first", "second")}


@pytest.mark.parametrize("error", [AiRefused("the answer does not fit Pick"), AiError("busy", retryable=True)])
async def test_an_ai_error_passes_through(content, error):
    _info, order, draft = sample(content)
    right, *wrong = options = texts(draft)
    picks = await right_picks(order.kind, draft.sentence, options, 0, seed=0)
    fits = await right_fits(order.kind, draft.sentence, right, wrong, seed=0)
    ai = ScriptedAi()
    ai.push(Step.SOLVE, picks[0], error)  # the error comes after a call that passed
    with pytest.raises(AiError) as raised:
        await blind_solve(ai, order.kind, draft.sentence, options, 0, seed=0)
    assert raised.value is error and len(ai.calls) == 2
    ai.push(Step.PAIRWISE, fits[0], error)
    with pytest.raises(AiError) as raised:
        await pairwise(ai, order.kind, draft.sentence, right, wrong, seed=0)
    assert raised.value is error and [call.step for call in ai.calls] == [Step.SOLVE] * 2 + [Step.PAIRWISE] * 2


async def test_parts_that_cannot_be_checked_are_refused_before_any_call(content):
    _info, order, draft = sample(content)
    options = texts(draft)
    ai = ScriptedAi()
    for parts, right in ((options, -1), (options, len(options)), (options[:1], 0), ([], 0)):
        with pytest.raises(ValueError):
            await blind_solve(ai, order.kind, draft.sentence, parts, right, seed=0)
    with pytest.raises(ValueError):
        await pairwise(ai, order.kind, draft.sentence, options[0], [], seed=0)
    assert ai.calls == []


def test_every_kind_has_its_task_and_the_instructions_invite_an_honest_answer():
    assert set(KIND_TASKS) == set(ExerciseKind)
    assert BOTH_COUNT in SOLVE_INSTRUCTIONS and BOTH_COUNT in PAIR_INSTRUCTIONS
    assert "more than one" in SOLVE_INSTRUCTIONS and "when none fits, 0" in SOLVE_INSTRUCTIONS
    assert '"both" is a normal, expected answer' in PAIR_INSTRUCTIONS
    for text in (SOLVE_INSTRUCTIONS, PAIR_INSTRUCTIONS, *(task.fits for task in KIND_TASKS.values())):
        assert "—" not in text and "–" not in text
