"""One order, through to an exercise or a flag. An attempt is the writer's candidate and the checks on it, in the order
of their cost: the free checks, then the blind solve, the pairwise check, the explanation check and the safety check
(§14 steps 3 to 7). The first failure ends the attempt, so nothing after it is paid for, and goes back to the writer
of the next attempt. An attempt is accepted only when every check has run and passed; an order whose attempts have all
failed is flagged. A refusal is a failure, never a pass: a check that cannot give a verdict has failed."""

import random
from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass

from coach.ai.api import Ai, AiRefused, Usage
from coach.content.model import ThemeInfo
from coach.pipeline.candidate import CandidateDraft
from coach.pipeline.checks import Verdict, blind_solve, explanations, pairwise, safety
from coach.pipeline.free_checks import faults
from coach.pipeline.orders import Order
from coach.pipeline.writer import REFUSED, write

MAX_ATTEMPTS = 3  # §14: after 3 failed attempts for one order, the theme and kind are flagged


@dataclass(frozen=True)
class Attempt:
    """One attempt at an order: what the writer wrote, and what the checks that ran found."""

    number: int  # counting from 1 over the order's whole life
    draft: CandidateDraft | None  # None when the writer refused
    faults: tuple[str, ...]  # the free checks' codes, or ("refused",)
    verdicts: tuple[Verdict, ...]  # of the AI checks that ran, in order
    usage: Usage  # of the writer and every check of this attempt
    accepted: bool


@dataclass(frozen=True)
class Result:
    """What became of an order in one call of ``fulfil``."""

    order: Order
    attempts: tuple[Attempt, ...]  # the attempts made by this call
    draft: CandidateDraft | None  # the accepted draft; None when the order is flagged


async def fulfil(
    ai: Ai,
    order: Order,
    info: ThemeInfo,
    taken: Collection[str],
    seed: int,
    *,
    done: int = 0,
    on_attempt: Callable[[Attempt], Awaitable[None]] | None = None,
) -> Result:
    """Attempt ``order`` on the theme of ``info`` until an attempt is accepted or the order has had ``MAX_ATTEMPTS``.

    ``done`` is the number of attempts the order already had: numbering goes on from ``done + 1``, and an order with
    none left makes no call. ``taken`` holds the sentences in stock, normalised, for the free checks' duplicate rule;
    the writer is given no sentences to avoid. An attempt calls the writer, runs the free checks, then each paid check
    in turn (``blind_solve``, ``pairwise``, ``explanations``, ``safety``), and ends at the first failure: free faults,
    a refusal or a failed verdict. The next attempt's writer is told that failure alone: the fault codes, ``REFUSED``,
    or a line naming the failed check and its detail. The blind solve and the pairwise check of each attempt mix the
    options by seeds drawn from ``seed`` and the attempt's number, so another attempt shows them another order and a
    re-run, a resumed one too, shows the same.

    A refusal (``AiRefused``) fails the attempt: the writer's gives no draft and the fault ``REFUSED``, a check's a
    failed verdict of that check with the detail ``REFUSED``; the usage the refusal carries counts in the attempt's.
    ``on_attempt`` is awaited after every attempt, before the next one starts. Any other ``AiError``, ``BudgetReached``
    and a ValueError from the writer, such as for an order the theme's notes cannot serve, pass through, and the
    attempt in progress is not reported. Raises ValueError, before any call, for a negative ``done``."""
    if done < 0:
        raise ValueError(f"the number of attempts an order has had must not be negative, and is {done}")
    attempts: list[Attempt] = []
    feedback: tuple[str, ...] = ()
    for number in range(done + 1, MAX_ATTEMPTS + 1):
        attempt = await _attempt(ai, order, info, taken, number, _check_seeds(seed, number), feedback)
        attempts.append(attempt)
        if on_attempt is not None:
            await on_attempt(attempt)
        if attempt.accepted:
            return Result(order, tuple(attempts), attempt.draft)
        feedback = _feedback(attempt)
    return Result(order, tuple(attempts), None)


async def _attempt(
    ai: Ai,
    order: Order,
    info: ThemeInfo,
    taken: Collection[str],
    number: int,
    seeds: tuple[int, int],
    feedback: tuple[str, ...],
) -> Attempt:
    """Attempt ``number``: the writer, told ``feedback``, then the checks in turn, up to the first failure."""
    try:
        reply = await write(ai, order, info, feedback=feedback)
    except AiRefused as refusal:
        return Attempt(number, None, (REFUSED,), (), _billed(refusal), False)
    draft, usage = reply.parsed, reply.usage
    found = tuple(faults(order, draft, info, taken))
    if found:  # the paid checks rely on what the free ones hold, such as exactly one option marked right
        return Attempt(number, draft, found, (), usage, False)
    verdicts: list[Verdict] = []
    for name, check in _paid_checks(ai, order, info, draft, seeds):
        try:
            verdict = await check()
        except AiRefused as refusal:
            verdict = Verdict(name, False, REFUSED, _billed(refusal))
        verdicts.append(verdict)
        usage += verdict.usage
        if not verdict.passed:
            return Attempt(number, draft, (), tuple(verdicts), usage, False)
    return Attempt(number, draft, (), tuple(verdicts), usage, True)


def _paid_checks(
    ai: Ai, order: Order, info: ThemeInfo, draft: CandidateDraft, seeds: tuple[int, int]
) -> list[tuple[str, Callable[[], Awaitable[Verdict]]]]:
    """The paid checks of ``draft``, a draft that passed the free checks, in the order they run: each with the name its
    verdict gives it, and a call that starts it, so that none is started before its turn. The blind solve and the
    pairwise check see the sentence and the option texts alone; ``seeds`` mix their options."""
    solve_seed, pair_seed = seeds
    texts = [option.text for option in draft.options]
    [right] = [index for index, option in enumerate(draft.options) if option.right]
    wrong = [option.text for option in draft.options if not option.right]
    return [
        ("solve", lambda: blind_solve(ai, order.kind, draft.sentence, texts, right, solve_seed)),
        ("pairwise", lambda: pairwise(ai, order.kind, draft.sentence, texts[right], wrong, pair_seed)),
        ("explain", lambda: explanations(ai, order, draft, info)),
        ("safety", lambda: safety(ai, order, draft)),
    ]


def _check_seeds(seed: int, number: int) -> tuple[int, int]:
    """The seeds of the blind solve and the pairwise check of attempt ``number``, drawn from ``seed`` and the number
    alone: the same in every process, and each attempt's its own."""
    draw = random.Random(f"{seed}:{number}")
    return draw.getrandbits(64), draw.getrandbits(64)


def _billed(refusal: AiRefused) -> Usage:
    """What ``refusal`` was billed, when it says so."""
    return refusal.usage if refusal.usage is not None else Usage()


def _feedback(attempt: Attempt) -> tuple[str, ...]:
    """What the writer of the next attempt is told about ``attempt``, a failed one: its fault codes, which the writer's
    prompt gives with their advice, or a line naming the check that failed and its detail."""
    if attempt.faults:
        return attempt.faults
    failed = attempt.verdicts[-1]
    return (f"The {failed.check} check failed: {failed.detail}",)
