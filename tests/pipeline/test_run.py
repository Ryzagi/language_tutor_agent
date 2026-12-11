"""One order through the writer and the checks: which calls an attempt makes and in what order, what ends an attempt,
what goes back to the writer, and when an order is accepted or flagged."""

import re
from typing import Any

import pytest
from pydantic import BaseModel

from coach.ai.api import AiError, AiOutOfQuota, AiRefused, Reply, Step, T, Usage
from coach.ai.meter import BudgetReached
from coach.content.model import ExerciseKind, ThemeInfo
from coach.pipeline.candidate import CandidateDraft, stock_key
from coach.pipeline.checks import (
    SENSE_INSTRUCTIONS,
    Fit,
    Flag,
    Flags,
    Pick,
    Safe,
    Sense,
    Verdict,
    explain_prompt,
    pair_prompt,
    safety_prompt,
    sense_prompt,
    solve_prompt,
)
from coach.pipeline.free_checks import DUPLICATE, faults
from coach.pipeline.orders import Order
from coach.pipeline.run import AI_ERROR, MAX_ATTEMPTS, Attempt, Lesson, Result, fulfil, lesson
from coach.pipeline.writer import REFUSED, UNFIT, shown_draft, write_prompt
from tests.pipeline.fake_ai import SENSIBLE, USAGE, ScriptedAi
from tests.pipeline.samples import draft_for, info_with_notes, order_for

THEME = "b1-present-perfect"  # B1: four options, so three pairwise calls
SEEDS = range(20)
CHECKS = ("sense", "solve", "pairwise", "explain", "safety")  # the paid checks, in the order an attempt runs them
CALLS = {  # a paid check -> the calls it makes on a four-option draft that passes it
    "sense": [Step.SENSE],
    "solve": [Step.SOLVE] * 2,
    "pairwise": [Step.PAIRWISE] * 3,
    "explain": [Step.EXPLAIN],
    "safety": [Step.SAFETY],
}
PASSING = [Step.WRITE, *(step for check in CHECKS for step in CALLS[check])]  # the calls of an accepted attempt


class _Fair(Exception):
    """Queued in place of a SOLVE or PAIRWISE reply: ``Checker`` answers that call as a fair checker would."""


FAIR = _Fair()


class Checker(ScriptedAi):
    """A ``ScriptedAi`` that answers a SOLVE or PAIRWISE call whose queued reply is ``FAIR`` as a fair checker that
    knows the right option, ``right``, would, wherever the seed has put it: the solver picks the number at which the
    prompt shows it and says only one option fits; the pairwise judge names the side that shows it."""

    def __init__(self, right: str) -> None:
        super().__init__()
        self.right = right

    async def ask(self, step: Step, instructions: str, prompt: str, schema: type[T]) -> Reply[T]:
        try:
            return await super().ask(step, instructions, prompt, schema)
        except _Fair:
            return Reply(schema.model_validate(self._fair(step, prompt)), self.usage, self.model)

    def _fair(self, step: Step, prompt: str) -> dict[str, Any]:
        if step is Step.SOLVE:
            [number] = [int(number) for number, text in shown(prompt) if text == self.right]
            return {"choice": number, "more_than_one_fits": False}
        assert step is Step.PAIRWISE, step
        return {"fits": "first" if f"first: {self.right}" in prompt.splitlines() else "second"}


def shown(prompt: str) -> list[tuple[str, str]]:
    """The numbered options a solve prompt shows: (number, text), in order."""
    return re.findall(r"^(\d+)\. (.+)$", prompt, flags=re.MULTILINE)


def sample(content) -> tuple[ThemeInfo, Order, CandidateDraft, Checker]:
    """A theme with notes, an order on it, a draft that passes the free checks and a ``Checker`` that knows its right
    option, which ``draft_for`` puts first."""
    info = info_with_notes(content, THEME)
    order = order_for(info)
    draft = draft_for(order, info)
    return info, order, draft, Checker(draft.options[0].text)


def elsewhere(draft: CandidateDraft) -> CandidateDraft:
    """``draft`` set in another sentence, with the same options: it passes the free checks too."""
    return draft.model_copy(
        update={"sentence": "He ___ to school every day.", "full_sentence": "He walks to school every day."}
    )


def two_right(draft: CandidateDraft) -> CandidateDraft:
    """``draft`` with its first wrong option marked right as well: a fault the free checks find."""
    right, first_wrong, *rest = draft.options
    return draft.model_copy(update={"options": [right, first_wrong.model_copy(update={"right": True}), *rest]})


def queue(ai: ScriptedAi, draft: CandidateDraft, failing: str | None = None, reply: Any = None) -> None:
    """Queue one attempt: ``draft``, then the answers that pass each check in turn up to ``failing``, whose first call
    gets ``reply``, and nothing after it."""
    passing: dict[str, list[BaseModel | Exception]] = {
        "sense": [SENSIBLE],
        "solve": [FAIR, FAIR],
        "pairwise": [FAIR] * (len(draft.options) - 1),
        "explain": [Flags(flags=[], translation=None, gloss=None)],
        "safety": [Safe(ok=True, why="")],
    }
    ai.push(Step.WRITE, draft)
    for check in CHECKS:
        if check == failing:
            ai.push(CALLS[check][0], reply)
            return
        ai.push(CALLS[check][0], *passing[check])


def failing(check: str) -> list[Step]:
    """The calls of an attempt that fails at the first call of ``check``: the writer's, those of every check before
    it, and that one."""
    return [Step.WRITE, *(step for before in CHECKS[: CHECKS.index(check)] for step in CALLS[before]), CALLS[check][0]]


def failure(check: str, draft: CandidateDraft) -> tuple[BaseModel, str]:
    """A first answer that fails ``check`` on ``draft`` whatever the seed, and the detail of the verdict it gives."""
    right, first_wrong = draft.options[0].text, draft.options[1].text
    return {
        "sense": (
            Sense(natural=True, forced=" but I'm in\n the menu now", why="It only rules out another option."),
            (
                '"but I\'m in the menu now" is there only to force the answer or to name the topic: It only rules out'
                " another option."
            ),
        ),
        "solve": (Pick(choice=0, more_than_one_fits=False), "in the first order the solver found no option that fits"),
        "pairwise": (Fit(fits="both"), f'the judge said both "{right}" and "{first_wrong}" fit'),
        "explain": (
            Flags(flags=[Flag(option=2, lang="en", problem="It names another rule.")], translation=None, gloss=None),
            "option 2 (en): It names another rule.",
        ),
        "safety": (Safe(ok=False, why="It calls a player trash."), "It calls a player trash."),
    }[check]


def failed(check: str, detail: str) -> str:
    """The line that tells the next writer that ``check`` failed with ``detail``."""
    return f"The {check} check failed: {detail}"


def billed(calls: int) -> Usage:
    """The usage of ``calls`` calls of a ``ScriptedAi``."""
    return Usage(USAGE.input_tokens * calls, USAGE.output_tokens * calls)


def steps(ai: ScriptedAi) -> list[Step]:
    return [call.step for call in ai.calls]


def written(ai: ScriptedAi) -> list[str]:
    """The prompts of the WRITE calls, in order."""
    return [call.prompt for call in ai.calls if call.step is Step.WRITE]


def checked(ai: ScriptedAi) -> list[tuple[Step, str]]:
    """The calls of the checks, without the writer's: (step, prompt)."""
    return [(call.step, call.prompt) for call in ai.calls if call.step is not Step.WRITE]


class Reports:
    """An ``on_attempt`` that keeps every attempt reported to it, with the number of calls made by then."""

    def __init__(self, ai: ScriptedAi) -> None:
        self.ai = ai
        self.seen: list[tuple[Attempt, int]] = []

    async def __call__(self, attempt: Attempt) -> None:
        self.seen.append((attempt, len(self.ai.calls)))

    @property
    def numbers(self) -> list[int]:
        return [attempt.number for attempt, _calls in self.seen]


async def test_a_good_candidate_is_accepted_on_the_first_attempt(content):
    info, order, draft, ai = sample(content)
    queue(ai, draft)
    result = await fulfil(ai, order, info, set(), seed=1)
    assert steps(ai) == PASSING
    assert PASSING[:2] == [Step.WRITE, Step.SENSE]  # the sense check first, the cheapest of the paid checks
    verdicts = (
        Verdict("sense", True, "", USAGE),
        Verdict("solve", True, "", billed(2)),
        Verdict("pairwise", True, "", billed(3)),
        Verdict("explain", True, "", USAGE),
        Verdict("safety", True, "", USAGE),
    )
    assert result == Result(order, (Attempt(1, draft, (), verdicts, billed(9), True),), draft)
    assert not result.unfit
    assert written(ai) == [write_prompt(order, info)]  # no sentences to avoid and no feedback
    assert (ai.calls[1].instructions, ai.calls[1].prompt) == (SENSE_INSTRUCTIONS, sense_prompt(order, draft))
    right, *wrong = [option.text for option in draft.options]
    for call in ai.calls[2:4]:  # the solver is shown the draft's sentence and its options, mixed
        texts = [text for _number, text in shown(call.prompt)]
        assert call.prompt == solve_prompt(order.kind, draft.sentence, texts)
        assert sorted(texts) == sorted([right, *wrong])
    for call, other in zip(ai.calls[4:7], wrong, strict=True):  # the right option against each wrong one in turn
        sides = (pair_prompt(order.kind, draft.sentence, a, b) for a, b in ((right, other), (other, right)))
        assert call.prompt in set(sides)
    assert ai.calls[7].prompt == explain_prompt(order, draft, info)
    assert ai.calls[8].prompt == safety_prompt(order, draft)


async def test_a_free_fault_costs_no_check_and_goes_back_to_the_writer(content):
    info, order, draft, ai = sample(content)
    bad = two_right(draft)
    ai.push(Step.WRITE, bad)
    queue(ai, draft)
    result = await fulfil(ai, order, info, set(), seed=1)
    assert steps(ai) == [Step.WRITE, *PASSING]  # no check was paid for the first draft
    first, second = result.attempts
    assert "one-right" in first.faults and first.faults == tuple(faults(order, bad, info, set()))
    assert first == Attempt(1, bad, first.faults, (), USAGE, False)
    assert written(ai)[1] == write_prompt(order, info, feedback=first.faults, previous=bad)  # it sees what it mends
    assert any(line.startswith("- one-right: ") for line in written(ai)[1].splitlines())
    assert second.number == 2 and second.accepted and result.draft == draft


SOLVE_FAILURES = {  # when the blind solve fails -> its answers
    "at its first call": [Pick(choice=0, more_than_one_fits=False)],
    "at its second call": [FAIR, Pick(choice=0, more_than_one_fits=False)],
}


@pytest.mark.parametrize("when", list(SOLVE_FAILURES))
async def test_a_failed_solve_stops_the_attempt_before_the_pairwise_check(content, when):
    picks = SOLVE_FAILURES[when]
    info, order, draft, ai = sample(content)
    ai.push(Step.WRITE, draft)
    ai.push(Step.SENSE, SENSIBLE)
    ai.push(Step.SOLVE, *picks)
    queue(ai, draft)
    result = await fulfil(ai, order, info, set(), seed=1)
    assert steps(ai) == [Step.WRITE, Step.SENSE, *[Step.SOLVE] * len(picks), *PASSING]
    first = result.attempts[0]
    sensible, verdict = first.verdicts
    assert sensible == Verdict("sense", True, "", USAGE)
    assert verdict.check == "solve" and not verdict.passed and verdict.usage == billed(len(picks))
    assert first == Attempt(1, draft, (), (sensible, verdict), billed(2 + len(picks)), False)
    assert result.attempts[1].accepted and result.draft == draft


@pytest.mark.parametrize("check", CHECKS)
async def test_a_failed_check_is_fed_back_with_its_detail(content, check):
    info, order, draft, ai = sample(content)
    reply, detail = failure(check, draft)
    queue(ai, draft, check, reply)
    queue(ai, draft)
    result = await fulfil(ai, order, info, set(), seed=1)
    assert steps(ai) == [*failing(check), *PASSING]  # nothing after the failed call
    first = result.attempts[0]
    assert [verdict.check for verdict in first.verdicts] == list(CHECKS[: CHECKS.index(check) + 1])
    assert all(verdict.passed for verdict in first.verdicts[:-1])
    assert first.verdicts[-1] == Verdict(check, False, detail, USAGE)
    assert first.faults == () and not first.accepted and first.usage == billed(len(failing(check)))
    assert written(ai)[1] == write_prompt(order, info, feedback=[failed(check, detail)], previous=draft)
    assert f"- {failed(check, detail)}" in written(ai)[1].splitlines()
    assert result.attempts[1].accepted and result.draft == draft


async def test_three_failed_attempts_flag_the_order(content):
    info, order, draft, ai = sample(content)
    ai.push(Step.WRITE, two_right(draft))
    solve, solve_detail = failure("solve", draft)
    queue(ai, draft, "solve", solve)
    unsafe, _unsafe_detail = failure("safety", draft)
    queue(ai, draft, "safety", unsafe)
    result = await fulfil(ai, order, info, set(), seed=1)
    assert MAX_ATTEMPTS == 3
    assert result.order == order and result.draft is None
    assert [attempt.number for attempt in result.attempts] == [1, 2, 3]
    assert not any(attempt.accepted for attempt in result.attempts)
    assert steps(ai).count(Step.WRITE) == 3
    assert steps(ai) == [Step.WRITE, *failing("solve"), *failing("safety")]
    # only the last failure goes back to the writer, with its draft, not the whole history
    assert written(ai)[2] == write_prompt(order, info, feedback=[failed("solve", solve_detail)], previous=draft)
    assert "one-right" not in written(ai)[2] and shown_draft(two_right(draft)) not in written(ai)[2]
    assert shown_draft(two_right(draft)) in written(ai)[1]  # as the second attempt was shown it


async def test_each_attempt_is_reported_before_the_next_starts(content):
    info, order, draft, ai = sample(content)
    ai.push(Step.WRITE, two_right(draft))
    queue(ai, draft)
    reports = Reports(ai)
    result = await fulfil(ai, order, info, set(), seed=1, on_attempt=reports)
    assert [attempt for attempt, _calls in reports.seen] == list(result.attempts)
    assert [calls for _attempt, calls in reports.seen] == [1, 1 + len(PASSING)]  # attempt 1 before the second WRITE


async def test_a_resumed_order_gets_only_the_attempts_it_has_left(content):
    info, order, draft, ai = sample(content)
    ai.push(Step.WRITE, two_right(draft))
    result = await fulfil(ai, order, info, set(), seed=1, done=2)
    assert [attempt.number for attempt in result.attempts] == [3] and result.draft is None
    assert steps(ai) == [Step.WRITE]
    ai = Checker(draft.options[0].text)
    ai.push(Step.WRITE, two_right(draft), two_right(draft))
    result = await fulfil(ai, order, info, set(), seed=1, done=1)
    assert [attempt.number for attempt in result.attempts] == [2, 3] and result.draft is None
    assert steps(ai) == [Step.WRITE] * 2
    ai = Checker(draft.options[0].text)
    queue(ai, draft)
    result = await fulfil(ai, order, info, set(), seed=1, done=2)
    assert [(attempt.number, attempt.accepted) for attempt in result.attempts] == [(3, True)]
    assert result.draft == draft


@pytest.mark.parametrize("done", [MAX_ATTEMPTS, MAX_ATTEMPTS + 1])
async def test_an_order_with_no_attempts_left_makes_no_call(content, done):
    info, order, _draft, ai = sample(content)
    reports = Reports(ai)
    result = await fulfil(ai, order, info, set(), seed=1, done=done, on_attempt=reports)
    assert result == Result(order, (), None)
    assert ai.calls == [] and reports.seen == []


@pytest.mark.parametrize("usage", [Usage(70, 20, 10), None])
async def test_a_refusing_writer_is_a_failed_attempt(content, usage):
    info, order, draft, ai = sample(content)
    ai.push(Step.WRITE, AiRefused("the answer does not fit CandidateDraft", usage=usage))
    queue(ai, draft)
    result = await fulfil(ai, order, info, set(), seed=1)
    assert steps(ai) == [Step.WRITE, *PASSING]  # no check after a refusal
    assert REFUSED == "refused"
    assert result.attempts[0] == Attempt(1, None, (REFUSED,), (), usage or Usage(), False)
    assert written(ai)[1] == write_prompt(order, info, feedback=[REFUSED])  # there is no draft to show
    assert result.attempts[1].accepted and result.draft == draft


@pytest.mark.parametrize("check", CHECKS)
@pytest.mark.parametrize("usage", [Usage(30, 0, 10), None])
async def test_a_refusing_checker_is_a_failed_check_not_a_pass(content, check, usage):
    info, order, draft, ai = sample(content)
    queue(ai, draft, check, AiRefused("the answer does not fit the schema", usage=usage))
    queue(ai, draft)
    result = await fulfil(ai, order, info, set(), seed=1)
    assert steps(ai) == [*failing(check), *PASSING]  # nothing after the refused call
    first = result.attempts[0]
    assert [verdict.check for verdict in first.verdicts] == list(CHECKS[: CHECKS.index(check) + 1])
    assert first.verdicts[-1] == Verdict(check, False, REFUSED, usage or Usage())
    assert not first.accepted and first.draft == draft and first.faults == ()
    assert first.usage == billed(len(failing(check)) - 1) + (usage or Usage())
    assert written(ai)[1] == write_prompt(order, info, feedback=[failed(check, REFUSED)], previous=draft)
    assert result.attempts[1].accepted and result.draft == draft


async def raised_in_attempt_2(content, check: str | None, error: Exception) -> None:
    """Run an order whose first attempt ends on a free fault and whose second meets ``error`` in ``check``, or in the
    writer when ``check`` is None: ``error`` itself is raised, after attempt 1 alone was reported."""
    info, order, draft, ai = sample(content)
    ai.push(Step.WRITE, two_right(draft))
    if check is None:
        ai.push(Step.WRITE, error)
    else:
        queue(ai, draft, check, error)
    reports = Reports(ai)
    with pytest.raises(type(error)) as raised:
        await fulfil(ai, order, info, set(), seed=1, on_attempt=reports)
    assert raised.value is error
    assert reports.numbers == [1]  # the attempt in progress is not reported
    assert steps(ai) == [Step.WRITE, *(failing(check) if check is not None else [Step.WRITE])]


@pytest.mark.parametrize("check", ["solve", None])
async def test_an_error_a_retry_might_mend_passes_through(content, check):
    await raised_in_attempt_2(content, check, AiError("the provider is busy", retryable=True))


@pytest.mark.parametrize(
    "check, error",
    [
        ("explain", AiOutOfQuota("the quota is spent", usage=Usage(10, 0))),
        ("safety", AiError("the answer was cut off", retryable=False, usage=Usage(5, 5))),
        ("pairwise", AiOutOfQuota("the quota is spent")),
    ],
)
async def test_an_error_no_retry_mends_passes_through_too(content, check, error):
    await raised_in_attempt_2(content, check, error)


@pytest.mark.parametrize("check", [None, "pairwise"])
async def test_the_budget_stop_passes_through(content, check):
    await raised_in_attempt_2(content, check, BudgetReached("the limit of 1 USD is reached: 1.2 USD spent"))


async def test_a_duplicate_of_a_taken_sentence_is_a_free_fault_and_the_next_writer_is_told_which(content):
    info, order, draft, ai = sample(content)
    other = elsewhere(draft)
    ai.push(Step.WRITE, draft)
    queue(ai, other)
    taken = {stock_key(order.kind, draft.sentence, draft.full_sentence), stock_key(order.kind, "", "She has gone.")}
    result = await fulfil(ai, order, info, taken, seed=1)
    first, second = result.attempts
    assert first == Attempt(1, draft, (DUPLICATE,), (), USAGE, False)
    assert steps(ai) == [Step.WRITE, *PASSING]
    named = f"In stock already: {draft.full_sentence}"  # even when it is older than the sentences the writer is shown
    assert written(ai)[1] == write_prompt(order, info, feedback=[DUPLICATE, named], previous=draft)
    assert f"- {named}" in written(ai)[1].splitlines()
    assert second.accepted and result.draft == other


@pytest.mark.parametrize(
    "kind, named",
    [
        (ExerciseKind.FILL_GAP, "She walks to work every day."),
        (ExerciseKind.PICK_REPLY, "Do you walk to work? Yes, I do."),
    ],
)
def test_a_lesson_tells_the_next_writer_why_the_attempt_failed_and_what_it_wrote(content, kind, named):
    info = info_with_notes(content, THEME)
    order = order_for(info, kind)
    draft = draft_for(order, info)
    verdicts = (Verdict("solve", True, "", USAGE), Verdict("pairwise", False, "both fit", USAGE))
    assert lesson(order, Attempt(1, None, (REFUSED,), (), Usage(), False)) == Lesson((REFUSED,), None)
    assert lesson(order, Attempt(2, draft, ("tags", "gap"), (), USAGE, False)) == Lesson(("tags", "gap"), draft)
    assert lesson(order, Attempt(2, draft, (), verdicts, USAGE, False)) == Lesson(
        (failed("pairwise", "both fit"),), draft
    )
    found = Attempt(3, draft, ("dash", DUPLICATE), (), USAGE, False)
    assert lesson(order, found) == Lesson(("dash", DUPLICATE, f"In stock already: {named}"), draft)  # as written
    lost = Attempt(3, draft, (DUPLICATE,), verdicts[:1], USAGE, False)  # another order claimed it first
    assert lesson(order, lost) == Lesson((DUPLICATE, f"In stock already: {named}"), draft)


async def test_every_writer_of_the_order_is_given_the_sentences_to_avoid(content):
    info, order, draft, ai = sample(content)
    avoid = ["She has lost her keys again.", "Do you walk to work? Yes, I do."]
    ai.push(Step.WRITE, two_right(draft))
    queue(ai, draft)
    result = await fulfil(ai, order, info, set(), seed=1, avoid=avoid)
    told = lesson(order, result.attempts[0])
    assert told.previous == two_right(draft) and "one-right" in told.feedback
    assert written(ai) == [write_prompt(order, info, avoid), write_prompt(order, info, avoid, *told)]


async def test_the_first_attempt_starts_from_the_lesson_given(content):
    info, order, draft, ai = sample(content)
    stored = Attempt(1, two_right(draft), ("one-right",), (), Usage(), False)  # an attempt of an earlier run
    told = lesson(order, stored)
    queue(ai, draft)
    result = await fulfil(ai, order, info, set(), seed=1, done=1, feedback=told.feedback, previous=told.previous)
    assert written(ai) == [write_prompt(order, info, feedback=("one-right",), previous=two_right(draft))]
    assert [(attempt.number, attempt.accepted) for attempt in result.attempts] == [(2, True)]


class Claims:
    """A ``claim`` that answers ``answers`` in turn, and keeps each draft it was asked about with the number of calls
    made by then."""

    def __init__(self, ai: ScriptedAi, *answers: bool) -> None:
        self.ai = ai
        self.answers = list(answers)
        self.asked: list[tuple[CandidateDraft, int]] = []

    def __call__(self, draft: CandidateDraft) -> bool:
        self.asked.append((draft, len(self.ai.calls)))
        return self.answers.pop(0)


async def test_a_draft_is_claimed_once_after_every_check_has_passed(content):
    info, order, draft, ai = sample(content)
    ai.push(Step.WRITE, two_right(draft))  # free faults: no claim
    queue(ai, draft, "safety", failure("safety", draft)[0])  # a failed check: no claim
    queue(ai, draft)
    claims = Claims(ai, True)
    result = await fulfil(ai, order, info, set(), seed=1, claim=claims)
    assert claims.asked == [(draft, len(ai.calls))]  # once, after the last check's call
    assert steps(ai)[-len(PASSING) :] == PASSING and result.draft == draft
    assert result.attempts[-1] == Attempt(3, draft, (), result.attempts[-1].verdicts, billed(len(PASSING)), True)


async def test_a_draft_another_order_claimed_first_fails_its_attempt_and_the_order_goes_on(content):
    info, order, draft, ai = sample(content)
    other = elsewhere(draft)
    queue(ai, draft)
    queue(ai, other)
    reports = Reports(ai)
    claims = Claims(ai, False, True)
    result = await fulfil(ai, order, info, set(), seed=1, claim=claims, on_attempt=reports)
    assert steps(ai) == PASSING * 2
    first, second = result.attempts
    assert [check.check for check in first.verdicts] == list(CHECKS) and all(v.passed for v in first.verdicts)
    assert first == Attempt(1, draft, (DUPLICATE,), first.verdicts, billed(len(PASSING)), False)  # its checks kept
    assert reports.numbers == [1, 2] and [attempt for attempt, _calls in reports.seen] == [first, second]
    told = lesson(order, first)
    assert told == Lesson((DUPLICATE, f"In stock already: {draft.full_sentence}"), draft)
    assert written(ai)[1] == write_prompt(order, info, feedback=told.feedback, previous=draft)
    assert second.accepted and result.draft == other and [d for d, _calls in claims.asked] == [draft, other]


async def test_a_draft_lost_to_another_order_at_the_last_attempt_flags_the_order(content):
    info, order, draft, ai = sample(content)
    queue(ai, draft)
    result = await fulfil(ai, order, info, set(), seed=1, done=MAX_ATTEMPTS - 1, claim=lambda _draft: False)
    [attempt] = result.attempts
    assert (attempt.number, attempt.faults, attempt.accepted) == (MAX_ATTEMPTS, (DUPLICATE,), False)
    assert result.draft is None


async def test_the_right_option_in_the_middle_is_the_one_every_check_holds_the_others_to(content):
    info, order, draft, _ai = sample(content)
    right, *wrong = draft.options
    middle = draft.model_copy(update={"options": [wrong[0], wrong[1], right, wrong[2]]})
    assert faults(order, middle, info, set()) == []
    ai = Checker(right.text)  # the fair checker picks the right text wherever it is shown
    queue(ai, middle)
    result = await fulfil(ai, order, info, set(), seed=1)
    assert result.draft == middle and result.attempts[0].accepted
    pairs = [call.prompt for call in ai.calls if call.step is Step.PAIRWISE]
    for prompt, other in zip(pairs, wrong, strict=True):  # the right text set against each of the other three
        assert prompt in {
            pair_prompt(order.kind, middle.sentence, a, b)
            for a, b in ((right.text, other.text), (other.text, right.text))
        }
    ai = Checker(right.text)
    queue(ai, middle, "pairwise", Fit(fits="both"))
    queue(ai, middle)
    result = await fulfil(ai, order, info, set(), seed=1)
    assert result.attempts[0].verdicts[-1].detail == f'the judge said both "{right.text}" and "{wrong[0].text}" fit'


async def test_a_re_run_with_the_same_arguments_repeats_its_calls(content):
    info, order, draft, _ai = sample(content)
    runs = []
    for _run in range(2):
        ai = Checker(draft.options[0].text)
        queue(ai, draft, "explain", failure("explain", draft)[0])
        queue(ai, draft)
        await fulfil(ai, order, info, set(), seed=5)
        runs.append([(call.step, call.prompt) for call in ai.calls])
    assert runs[0] == runs[1]


async def test_each_attempt_mixes_the_options_its_own_way_resumed_or_not(content):
    info, order, draft, _ai = sample(content)
    mixed = 0
    for seed in SEEDS:
        full = Checker(draft.options[0].text)  # attempt 1 fails on its explanations, after the solve and the pairwise
        queue(full, draft, "explain", failure("explain", draft)[0])
        queue(full, draft)
        await fulfil(full, order, info, set(), seed=seed)
        made = len(failing("explain")) - 1  # the checks' calls of attempt 1
        first, second = checked(full)[:made], checked(full)[made:]
        mixed += first[1:6] != second[1:6]  # the same draft, shown to the solver and the judge after the sense check
        resumed = Checker(draft.options[0].text)  # attempt 2 alone, resumed: it is shown what it was shown above
        queue(resumed, draft)
        await fulfil(resumed, order, info, set(), seed=seed, done=1)
        assert checked(resumed) == second
    assert mixed > len(SEEDS) // 2


async def test_the_seed_decides_how_the_options_are_mixed(content):
    info, order, draft, _ai = sample(content)
    prompts = set()
    for seed in SEEDS:
        ai = Checker(draft.options[0].text)
        queue(ai, draft)
        await fulfil(ai, order, info, set(), seed=seed)
        prompts.add(ai.calls[2].prompt)  # the first solve, after the sense check
    assert len(prompts) > 1


async def test_an_order_the_notes_cannot_serve_is_refused_before_any_call(content):
    info, order, _draft, ai = sample(content)
    reports = Reports(ai)
    unknown = order_for(info, mistakes=("no-such-tag", *order.mistakes[1:]))
    with pytest.raises(ValueError):
        await fulfil(ai, unknown, info, set(), seed=1, on_attempt=reports)
    assert ai.calls == [] and reports.seen == []


def unfit(
    draft: CandidateDraft, why: str = "The topic is a city's bus timetable, not something people talk in."
) -> CandidateDraft:
    """``draft`` as the writer answers when the order's topic does not fit: ``unfit`` holds the reason."""
    return draft.model_copy(update={"unfit": why})


@pytest.mark.parametrize("done", [0, 1, 2])
async def test_an_unfit_answer_ends_the_order_with_one_writer_call_and_no_check(content, done):
    info, order, draft, ai = sample(content)
    answer = unfit(draft)
    ai.push(Step.WRITE, answer)
    queue(ai, draft)  # never asked: the order ends at the unfit answer
    reports = Reports(ai)
    result = await fulfil(ai, order, info, set(), seed=1, done=done, on_attempt=reports)
    assert steps(ai) == [Step.WRITE]  # no free check could fail it into another attempt, and no paid check runs
    assert result == Result(order, (Attempt(done + 1, answer, (UNFIT,), (), USAGE, False),), None, unfit=True)
    assert reports.numbers == [done + 1]  # reported, so that it is stored before the order is closed
    assert UNFIT == "unfit"


async def test_an_unfit_answer_ends_the_order_even_with_a_draft_that_breaks_every_free_rule(content):
    info, order, _draft, ai = sample(content)
    empty = CandidateDraft(sentence="", full_sentence="", options=[], translation_ru=None, gloss=None, unfit="Unclear.")
    assert faults(order, empty, info, set())  # the free checks would fault it: unfit is read before them
    ai.push(Step.WRITE, empty)
    result = await fulfil(ai, order, info, set(), seed=1)
    assert result.unfit and [attempt.faults for attempt in result.attempts] == [(UNFIT,)]
    assert steps(ai) == [Step.WRITE]


async def test_an_ai_error_of_the_writer_ends_the_order_when_errors_end_it(content):
    info, order, _draft, ai = sample(content)
    ai.push(Step.WRITE, AiError("BadRequestError 400", retryable=False, usage=Usage(5, 0)))
    reports = Reports(ai)
    result = await fulfil(ai, order, info, set(), seed=1, done=1, on_attempt=reports, errors_end_order=True)
    assert steps(ai) == [Step.WRITE]
    assert result == Result(order, (Attempt(2, None, (AI_ERROR,), (), Usage(5, 0), False),), None, error=True)
    assert reports.numbers == [2] and AI_ERROR == "error"


async def test_an_ai_error_of_a_check_ends_the_order_with_its_draft_and_the_verdicts_so_far(content):
    info, order, draft, ai = sample(content)
    queue(ai, draft, "pairwise", AiError("APITimeoutError", retryable=True))
    result = await fulfil(ai, order, info, set(), seed=1, errors_end_order=True)
    assert steps(ai) == failing("pairwise")
    [attempt] = result.attempts
    assert (attempt.draft, attempt.faults, attempt.accepted, result.error) == (draft, (AI_ERROR,), False, True)
    assert [verdict.check for verdict in attempt.verdicts] == ["sense", "solve"]
    assert attempt.usage == Usage(100 * 4, 50 * 4)  # the writer, the sense check and the two solves
    with pytest.raises(ValueError, match="error"):
        lesson(order, attempt)  # an order an error ended is closed, never continued


@pytest.mark.parametrize("errors_end_order", [True, False])
async def test_an_exhausted_quota_and_without_the_flag_any_ai_error_pass_through(content, errors_end_order):
    info, order, draft, ai = sample(content)
    error = AiOutOfQuota("insufficient_quota") if errors_end_order else AiError("busy", retryable=True)
    queue(ai, draft, "solve", error)
    reports = Reports(ai)
    with pytest.raises(AiError) as raised:
        await fulfil(ai, order, info, set(), seed=1, on_attempt=reports, errors_end_order=errors_end_order)
    assert raised.value is error and reports.seen == []


@pytest.mark.parametrize("blank", ["", "  \n "])
async def test_a_blank_unfit_is_no_answer_that_the_topic_does_not_fit(content, blank):
    info, order, draft, ai = sample(content)
    queue(ai, unfit(draft, blank))
    result = await fulfil(ai, order, info, set(), seed=1)
    assert steps(ai) == PASSING and result.attempts[0].accepted and not result.unfit


async def test_a_sentence_the_sense_checker_finds_unnatural_fails_before_the_solve(content):
    info, order, draft, ai = sample(content)
    queue(ai, draft, "sense", Sense(natural=False, forced=None, why=" Nobody\n says this. "))
    queue(ai, draft)
    result = await fulfil(ai, order, info, set(), seed=1)
    assert steps(ai) == [Step.WRITE, Step.SENSE, *PASSING]  # nothing after the failed sense check
    detail = "the sentence does not make sense as it stands: Nobody says this."
    assert result.attempts[0].verdicts == (Verdict("sense", False, detail, USAGE),)
    assert f"- {failed('sense', detail)}" in written(ai)[1].splitlines()


@pytest.mark.parametrize("done", [-1, -3])
async def test_a_negative_number_of_attempts_done_is_refused(content, done):
    info, order, _draft, ai = sample(content)
    with pytest.raises(ValueError):
        await fulfil(ai, order, info, set(), seed=1, done=done)
    assert ai.calls == []
