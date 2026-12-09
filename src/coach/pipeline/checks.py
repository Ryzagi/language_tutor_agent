"""The paid checks of a candidate exercise: a checker model judges it, and each check gives a ``Verdict``. The blind
solve and the pairwise check see what the learner sees and nothing else: the kind's task, the sentence and the option
texts, never which option was marked right, a tag or an explanation. They take these plain parts rather than a draft,
so that a stored exercise can be checked again."""

import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal, NamedTuple

from pydantic import BaseModel

from coach.ai.api import Ai, Step, Usage
from coach.content.model import ExerciseKind
from coach.pipeline.candidate import GAP


@dataclass(frozen=True)
class Verdict:
    """What one check found."""

    check: str  # "solve", "pairwise", "explain" or "safety"
    passed: bool
    detail: str  # why it failed, in a line; "" when it passed
    usage: Usage  # of all its calls


class Pick(BaseModel):
    choice: int  # the number of the option, counting from 1
    more_than_one_fits: bool


class Fit(BaseModel):
    fits: Literal["first", "second", "both"]


BOTH_COUNT = "American and British forms both count as correct."


class KindTask(NamedTuple):
    """What the checker is told about an exercise of one kind."""

    fits: str  # what an option does when it fits, worded to follow "the option that" and "an option fits when it"
    label: str  # what the text above the options is called


KIND_TASKS: Mapping[ExerciseKind, KindTask] = MappingProxyType(
    {
        ExerciseKind.FILL_GAP: KindTask(
            f"fills the gap, written {GAP}, so that the English sentence is correct, natural English", "Sentence"
        ),
        ExerciseKind.PICK_WORD: KindTask(
            f"fills the gap, written {GAP}, with what goes with the words around it, so that the English sentence is"
            " correct, natural English",
            "Sentence",
        ),
        ExerciseKind.PICK_SENTENCE: KindTask(
            "says in correct, natural English what the Russian cue puts in quotation marks", "Russian cue"
        ),
        ExerciseKind.PICK_REPLY: KindTask("is a correct, natural English reply to the remark", "Remark"),
        ExerciseKind.PICK_MEANING: KindTask("says in Russian what the English sentence means", "English sentence"),
    }
)

_FLUENT = """\
You speak English and Russian fluently, you know English grammar and usage well, and you know where American and \
British English differ."""

_WHEN_IT_FITS = f"""\
- {BOTH_COUNT} A form that is correct in either of them, in speech or in writing, is correct.
- An option fits when there is a natural reading of the text, and a situation the text allows, in which the option \
does what the task asks. It does not fail for being informal, less usual or not the one you would have chosen: if a \
careful, fluent speaker would accept it there, it fits."""

SOLVE_INSTRUCTIONS = f"""\
{_FLUENT}

You solve one multiple-choice question from an English course for Russian speakers, as a careful, fluent speaker \
would. The prompt gives the question exactly as the learner sees it: the task, the text it is about (an English \
sentence, a Russian cue or a remark someone makes) and the numbered options. You are not told which option the \
question's author meant to be right, and the question may be faulty: more than one option may fit, or none. Your \
answer is used to find such questions, so say what you find; do not assume that exactly one option fits.

## How to solve

- Try every option in turn, as if it were the only one offered, and decide for each whether it fits.
{_WHEN_IT_FITS}
- Judge only by the task, the text and the options. Do not guess which option the author meant, and do not let the \
look of an option, its length or its place in the list, sway you.

## The reply

- choice: the number of the option that fits, as the prompt numbers it. When more than one fits, the number of the \
one that fits best; when none fits, 0.
- more_than_one_fits: true when more than one option fits; false when exactly one fits or none does.
"""

PAIR_INSTRUCTIONS = f"""\
{_FLUENT}

You judge two options of one multiple-choice question from an English course for Russian speakers. The prompt gives \
the task, the text the question is about (an English sentence, a Russian cue or a remark someone makes) and two of \
its options, called first and second, then a note on American and British English. You say which of the two fits, \
as a careful, fluent speaker would.

## How to judge

- Decide for each of the two options by itself whether it fits.
{_WHEN_IT_FITS}
- Judge only by the task, the text and the two options. Which of them is called first says nothing about which fits.

## The reply

fits: "first" when only the first option fits, "second" when only the second one fits, and "both" when both fit. \
"both" is a normal, expected answer: give it whenever both options fit, even when you prefer one of them. When \
neither fits, name the one that comes closer.
"""

_ROUNDS = ("first order", "reversed order")  # the two calls of a blind solve, as a failure's detail names them


def solve_prompt(kind: ExerciseKind, sentence: str, options: Sequence[str]) -> str:
    """What the solver is told: the task of ``kind`` in a line, ``sentence`` and ``options``, numbered from 1 in the
    order given, and nothing else."""
    task = KIND_TASKS[kind]
    return "\n".join(
        [
            f"Task: pick the option that {task.fits}.",
            "",
            f"{task.label}: {sentence}",
            "",
            "Options:",
            *(f"{number}. {text}" for number, text in enumerate(options, 1)),
        ]
    )


async def blind_solve(
    ai: Ai, kind: ExerciseKind, sentence: str, options: Sequence[str], right: int, seed: int
) -> Verdict:
    """The blind solve: two ``Step.SOLVE`` calls, each with ``solve_prompt``, the first showing ``options`` in an
    order mixed by ``seed`` and the second in the reverse of that order, so that the right option, the one at index
    ``right`` of ``options``, stands at a different number in the two. It passes only when both picks are the right
    option and neither says that more than one option fits; a pick of no option's number fails. A first pick that
    fails ends the check without the second call, so that nothing more is paid for; the usage is that of the calls
    made. Errors from the AI pass through, a refusal too: the caller decides what it means. Raises ValueError, before
    any call, for fewer than two options or a ``right`` that is not an index of ``options``."""
    if len(options) < 2:
        raise ValueError(f"a blind solve needs two options or more, not {len(options)}")
    if not 0 <= right < len(options):
        raise ValueError(f"the right option is given as {right}, which is no index of the {len(options)} options")
    usage = Usage()
    for name, order in zip(_ROUNDS, _shown_orders(len(options), right, seed), strict=True):
        shown = [options[index] for index in order]
        reply = await ai.ask(Step.SOLVE, SOLVE_INSTRUCTIONS, solve_prompt(kind, sentence, shown), Pick)
        usage += reply.usage
        fault = _pick_fault(reply.parsed, order, options, right)
        if fault:
            return Verdict("solve", False, f"in the {name} {fault}", usage)
    return Verdict("solve", True, "", usage)


def pair_prompt(kind: ExerciseKind, sentence: str, first: str, second: str) -> str:
    """What the pairwise judge is told: the task of ``kind``, ``sentence``, the options ``first`` and ``second`` under
    those names, and ``BOTH_COUNT``; nothing about which of the two is right."""
    task = KIND_TASKS[kind]
    return "\n".join(
        [
            f"Task: say which of two options fits. An option fits when it {task.fits}.",
            "",
            f"{task.label}: {sentence}",
            "",
            f"first: {first}",
            f"second: {second}",
            "",
            BOTH_COUNT,
        ]
    )


async def pairwise(ai: Ai, kind: ExerciseKind, sentence: str, right: str, wrong: Sequence[str], seed: int) -> Verdict:
    """The pairwise check: one ``Step.PAIRWISE`` call with ``pair_prompt`` for each option of ``wrong``, in turn, set
    against ``right``. The right option is shown first in every other call, starting on the side ``seed`` decides, so
    that a judge leaning to one side cannot pass by it. It passes only when every call names the side that holds the
    right option. The first call that fails ends the check, and the wrong options after it are not asked about, so
    that nothing more is paid for; the detail names that wrong option and what the judge said, and the usage is that
    of the calls made. Errors from the AI pass through, a refusal too. Raises ValueError, before any call, when
    ``wrong`` is empty."""
    if not wrong:
        raise ValueError("a pairwise check needs a wrong option to set against the right one")
    start = random.Random(seed).randrange(2)
    usage = Usage()
    for index, other in enumerate(wrong):
        right_first = (start + index) % 2 == 0
        first, second = (right, other) if right_first else (other, right)
        reply = await ai.ask(Step.PAIRWISE, PAIR_INSTRUCTIONS, pair_prompt(kind, sentence, first, second), Fit)
        usage += reply.usage
        fault = _fit_fault(reply.parsed, "first" if right_first else "second", right, other)
        if fault:
            return Verdict("pairwise", False, fault, usage)
    return Verdict("pairwise", True, "", usage)


def _shown_orders(count: int, right: int, seed: int) -> tuple[list[int], list[int]]:
    """The orders, as indexes of the options, in which the two calls of a blind solve show ``count`` options: one
    mixed by ``seed``, then its reverse. With an odd count the right option is never left in the middle, where the
    reverse would show it at the same number: it changes places with an end the seed picks."""
    order = list(range(count))
    mix = random.Random(seed)
    mix.shuffle(order)
    middle = count // 2
    if count % 2 and order[middle] == right:
        end = mix.choice((0, count - 1))
        order[middle], order[end] = order[end], order[middle]
    return order, order[::-1]


def _pick_fault(pick: Pick, order: Sequence[int], options: Sequence[str], right: int) -> str:
    """What is wrong with ``pick``, made from the options shown in ``order``; "" when it picked the right option alone."""
    if pick.choice == 0:  # the solver's answer when no option fits
        return "the solver found no option that fits"
    if not 1 <= pick.choice <= len(order):
        return f"the solver answered {pick.choice}, which is no option's number (1 to {len(order)})"
    picked = order[pick.choice - 1]
    more = pick.more_than_one_fits
    if picked != right:
        also = ", and said more than one option fits" if more else ""
        return f'the solver picked "{options[picked]}", not "{options[right]}"{also}'
    return f'the solver picked "{options[right]}" but said more than one option fits' if more else ""


def _fit_fault(fit: Fit, right_side: str, right: str, other: str) -> str:
    """What is wrong with ``fit``, the judge's answer on ``right``, shown on ``right_side``, set against ``other``; ""
    when it named the right option's side alone."""
    if fit.fits == "both":
        return f'the judge said both "{right}" and "{other}" fit'
    return "" if fit.fits == right_side else f'the judge said "{other}" fits, not "{right}"'
