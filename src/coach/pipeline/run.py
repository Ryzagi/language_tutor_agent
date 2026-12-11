"""One order, through to an exercise or a flag. An attempt is the writer's candidate and the checks on it, in the order
of their cost: the free checks, then the sense check, the blind solve, the pairwise check, the explanation check and
the safety check (§14 steps 3 to 7, with the sense check before them). The first failure ends the attempt, so nothing
after it is paid for, and goes back to the writer of the next attempt with the draft that failed. An attempt is
accepted only when every check has run and passed and the draft is claimed; an order whose attempts have all failed is
flagged. A refusal is a failure, never a pass: a check that cannot give a verdict has failed. A writer that answers that
the order's topic does not fit (``unfit``) ends the order at once, with no check: no other attempt is made. So does an
error from the AI, for a caller that asks for it (the night does, so that one order's error does not end its run)."""

import random
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import NamedTuple

from coach.ai.api import Ai, AiError, AiOutOfQuota, AiRefused, Step, Usage
from coach.content.model import ThemeInfo
from coach.pipeline.candidate import CandidateDraft, stock_text
from coach.pipeline.checks import SOLVE_CALLS, Verdict, blind_solve, explanations, pairwise, safety, sense
from coach.pipeline.free_checks import DUPLICATE, faults
from coach.pipeline.orders import Order
from coach.pipeline.writer import REFUSED, UNFIT, write

MAX_ATTEMPTS = 3  # §14: after 3 failed attempts for one order, the theme and kind are flagged
IN_STOCK = "In stock already: "  # put before the exercise a duplicate repeats, as written, in the next writer's reasons
AI_ERROR = "error"  # the fault of an attempt an error from the AI cut off, for a caller that ends the order on it


@dataclass(frozen=True)
class Attempt:
    """One attempt at an order: what the writer wrote, and what the checks that ran found."""

    number: int  # counting from 1 over the order's whole life
    draft: CandidateDraft | None  # None when the writer refused
    faults: tuple[str, ...]  # the free checks' codes, or ("refused",), ("unfit",) or ("error",)
    verdicts: tuple[Verdict, ...]  # of the AI checks that ran, in order
    usage: Usage  # of the writer and every check of this attempt
    accepted: bool


@dataclass(frozen=True)
class Result:
    """What became of an order in one call of ``fulfil``."""

    order: Order
    attempts: tuple[Attempt, ...]  # the attempts made by this call
    draft: CandidateDraft | None  # the accepted draft; None when the order is flagged
    unfit: bool = False  # the writer answered that the order's topic does not fit, which ended the order
    error: bool = False  # an error from the AI ended the order (only with ``errors_end_order``)


class Lesson(NamedTuple):
    """What the writer of an order's next attempt is told about a failed attempt (see ``lesson``)."""

    feedback: tuple[str, ...]  # why it failed
    previous: CandidateDraft | None  # its draft; None when the writer refused


async def fulfil(
    ai: Ai,
    order: Order,
    info: ThemeInfo,
    taken: Collection[str],
    seed: int,
    *,
    done: int = 0,
    avoid: Sequence[str] = (),
    feedback: Sequence[str] = (),
    previous: CandidateDraft | None = None,
    claim: Callable[[CandidateDraft], bool] | None = None,
    on_attempt: Callable[[Attempt], Awaitable[None]] | None = None,
    errors_end_order: bool = False,
) -> Result:
    """Attempt ``order`` on the theme of ``info`` until an attempt is accepted or the order has had ``MAX_ATTEMPTS``.

    ``done`` is the number of attempts the order already had: numbering goes on from ``done + 1``, and an order with
    none left makes no call. ``taken`` holds the ``stock_key`` of every exercise in stock, for the free checks'
    duplicate rule; every writer is given ``avoid``, the sentences already written that it is to repeat none of. An
    attempt calls the writer, runs the free checks, then each paid check in turn (``sense``, ``blind_solve``,
    ``pairwise``, ``explanations``, ``safety``), and ends at the first failure: free faults, a refusal or a failed
    verdict. A draft whose ``unfit`` holds more than spaces ends the order instead, before any check: its attempt fails
    on ``UNFIT``, is reported, and ``Result.unfit`` is true; no other attempt is made. The next
    attempt's writer is told that failure alone, its ``lesson``: the failed draft, and the fault codes, ``REFUSED``, or
    a line naming the failed check and its detail. The first attempt's writer is told ``feedback`` and ``previous``,
    such as the ``lesson`` of the last attempt an order continued from a stored one had. The blind solve and the
    pairwise check of each attempt mix the options by seeds drawn from ``seed`` and the attempt's number, so another
    attempt shows them another order and a re-run, a resumed one too, shows the same.

    ``claim`` is called once, with no await between its call and the attempt's end, for a draft that passed every
    check; when it returns False, as when another order took the same exercise while this one was being checked, the
    attempt fails on ``DUPLICATE`` with its verdicts kept, like a draft found in stock, and the order goes on to its
    next attempt. With no ``claim``, a draft that passed every check is accepted.

    A refusal (``AiRefused``) fails the attempt: the writer's gives no draft and the fault ``REFUSED``, a check's a
    failed verdict of that check with the detail ``REFUSED``; the usage the refusal carries counts in the attempt's.
    ``on_attempt`` is awaited after every attempt, before the next one starts. Any other ``AiError``, ``BudgetReached``
    and a ValueError from the writer, such as for an order the theme's notes cannot serve, pass through, and the
    attempt in progress is not reported. With ``errors_end_order``, an ``AiError`` other than ``AiOutOfQuota`` from the
    writer or a check ends the attempt instead, failed on ``AI_ERROR``, with the draft and the verdicts it had and the
    usage the error carries; it is reported, ``Result.error`` is true, and no other attempt is made. Raises
    ValueError, before any call, for a negative ``done``."""
    if done < 0:
        raise ValueError(f"the number of attempts an order has had must not be negative, and is {done}")
    attempts: list[Attempt] = []
    told = Lesson(tuple(feedback), previous)
    for number in range(done + 1, MAX_ATTEMPTS + 1):
        seeds = _check_seeds(seed, number)
        attempt = await _attempt(ai, order, info, taken, number, seeds, avoid, told, claim, errors_end_order)
        attempts.append(attempt)
        if on_attempt is not None:
            await on_attempt(attempt)
        if attempt.accepted:
            return Result(order, tuple(attempts), attempt.draft)
        if attempt.faults == (UNFIT,):
            return Result(order, tuple(attempts), None, unfit=True)
        if attempt.faults == (AI_ERROR,):
            return Result(order, tuple(attempts), None, error=True)
        told = lesson(order, attempt)
    return Result(order, tuple(attempts), None)


def lesson(order: Order, attempt: Attempt) -> Lesson:
    """What the writer of the next attempt at ``order`` is told about ``attempt``, a failed one: its draft, and why it
    failed. That is its fault codes, which the writer's prompt gives with their advice, followed for a ``DUPLICATE``
    by the exercise in stock it repeats, as written after ``IN_STOCK``, so that the writer knows what to move away
    from; or a line naming the check that failed and its detail. ``fulfil`` tells it between attempts, and the pilot
    and the night tell it to the first attempt of an order continued from its last stored attempt, so that the two
    never differ.

    Raises ValueError for an attempt the writer answered ``UNFIT``, or an error cut off (``AI_ERROR``): either ends its
    order, which is closed and never continued, so no writer is ever told a bare "unfit" or "error"."""
    if attempt.faults in ((UNFIT,), (AI_ERROR,)):
        raise ValueError(
            f"an attempt that failed on {attempt.faults[0]} ends its order: there is no next attempt to tell about it"
        )
    if attempt.faults:
        named: tuple[str, ...] = ()
        if DUPLICATE in attempt.faults and attempt.draft is not None:
            named = (IN_STOCK + stock_text(order.kind, attempt.draft.sentence, attempt.draft.full_sentence),)
        return Lesson((*attempt.faults, *named), attempt.draft)
    failed = attempt.verdicts[-1]
    return Lesson((f"The {failed.check} check failed: {failed.detail}",), attempt.draft)


async def _attempt(
    ai: Ai,
    order: Order,
    info: ThemeInfo,
    taken: Collection[str],
    number: int,
    seeds: tuple[int, int],
    avoid: Sequence[str],
    told: Lesson,
    claim: Callable[[CandidateDraft], bool] | None,
    errors_end_order: bool,
) -> Attempt:
    """Attempt ``number``: the writer, given ``avoid`` and told ``told``, then the checks in turn, up to the first
    failure, then ``claim`` for a draft that passed them all. With ``errors_end_order``, an ``AiError`` other than
    ``AiOutOfQuota`` fails the attempt on ``AI_ERROR`` (see ``fulfil``)."""
    try:
        reply = await write(ai, order, info, avoid, told.feedback, told.previous)
    except AiRefused as refusal:
        return Attempt(number, None, (REFUSED,), (), _billed(refusal), False)
    except AiError as error:
        if not errors_end_order or isinstance(error, AiOutOfQuota):
            raise
        return Attempt(number, None, (AI_ERROR,), (), _billed(error), False)
    draft, usage = reply.parsed, reply.usage
    if draft.unfit is not None and draft.unfit.strip():  # the writer says the topic does not fit: nothing to check
        return Attempt(number, draft, (UNFIT,), (), usage, False)
    found = tuple(faults(order, draft, info, taken))
    if found:  # the paid checks rely on what the free ones hold, such as exactly one option marked right
        return Attempt(number, draft, found, (), usage, False)
    verdicts: list[Verdict] = []
    for name, check in _paid_checks(ai, order, info, draft, seeds):
        try:
            verdict = await check()
        except AiRefused as refusal:
            verdict = Verdict(name, False, REFUSED, _billed(refusal))
        except AiError as error:
            if not errors_end_order or isinstance(error, AiOutOfQuota):
                raise
            return Attempt(number, draft, (AI_ERROR,), tuple(verdicts), usage + _billed(error), False)
        verdicts.append(verdict)
        usage += verdict.usage
        if not verdict.passed:
            return Attempt(number, draft, (), tuple(verdicts), usage, False)
    if claim is not None and not claim(draft):
        return Attempt(number, draft, (DUPLICATE,), tuple(verdicts), usage, False)
    return Attempt(number, draft, (), tuple(verdicts), usage, True)


def attempt_calls(order: Order) -> Mapping[Step, int]:
    """The most AI calls one attempt at ``order`` makes, by step: the writer's, then every paid check's, each check
    running to its end: the sense check, the blind solve's two, one pairwise call for each wrong option, the
    explanation check and the safety check. What an attempt may cost is their reserves together."""
    return MappingProxyType(
        {
            Step.WRITE: 1,
            Step.SENSE: 1,
            Step.SOLVE: SOLVE_CALLS,
            Step.PAIRWISE: order.options - 1,
            Step.EXPLAIN: 1,
            Step.SAFETY: 1,
        }
    )


def _paid_checks(
    ai: Ai, order: Order, info: ThemeInfo, draft: CandidateDraft, seeds: tuple[int, int]
) -> list[tuple[str, Callable[[], Awaitable[Verdict]]]]:
    """The paid checks of ``draft``, a draft that passed the free checks, in the order they run: each with the name its
    verdict gives it, and a call that starts it, so that none is started before its turn. The sense check comes first,
    as the cheapest way to throw away a forced sentence. The blind solve and the pairwise check see the sentence and
    the option texts alone; ``seeds`` mix their options."""
    solve_seed, pair_seed = seeds
    texts = [option.text for option in draft.options]
    [right] = [index for index, option in enumerate(draft.options) if option.right]
    wrong = [option.text for option in draft.options if not option.right]
    return [
        ("sense", lambda: sense(ai, order, draft)),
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


def _billed(error: AiError) -> Usage:
    """What ``error``, a refusal or another error from the AI, was billed, when it says so."""
    return error.usage if error.usage is not None else Usage()
