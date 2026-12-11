"""The paid checks of a candidate exercise: a checker model judges it, and each check gives a ``Verdict``. The sense
check, the first and the cheapest, reads the setting, the sentence, the full sentence and the option texts, and says
whether the sentence makes sense by itself, by the rules its writer was given (``SENSE_RULES``). The blind solve and the
pairwise check see what the learner sees and nothing else: the kind's task, the sentence and the option texts, never
which option was marked right, a tag or an explanation. They take these plain parts rather than a draft, so that a
stored exercise can be checked again. The explanation check and the safety check read the whole draft: the first reads
every explanation line against the marked answer, the theme's rule card and the option's own mistake, and the
translation and the gloss against the full sentence; the second reads every text a learner can see."""

import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal, NamedTuple

from pydantic import BaseModel

from coach.ai.api import Ai, Step, Usage
from coach.content.model import ExerciseKind, Mistake, ThemeInfo
from coach.pipeline.candidate import GAP, CandidateDraft, OptionDraft
from coach.pipeline.orders import Order
from coach.pipeline.writer import (
    MEDICAL_RULE,
    OWN_TOPIC_LIMITS,
    OWN_TOPIC_LINE,
    REAL_NAMES_RULE,
    SENSE_RULES,
    is_medical,
    notes_serving,
    quoted_topic,
    setting_line,
)


@dataclass(frozen=True)
class Verdict:
    """What one check found."""

    check: str  # "sense", "solve", "pairwise", "explain" or "safety"
    passed: bool
    detail: str  # why it failed, in a line; "" when it passed
    usage: Usage  # of all its calls


class Pick(BaseModel):
    choice: int  # the number of the option, counting from 1
    more_than_one_fits: bool


class Fit(BaseModel):
    fits: Literal["first", "second", "both"]


class Flag(BaseModel):
    option: int  # the option's number, counting from 1
    lang: Literal["ru", "en"]
    problem: str


class Flags(BaseModel):
    flags: list[Flag]
    translation: str | None  # what is wrong with the translation; null when nothing is, or the exercise has none
    gloss: str | None  # what is wrong with the gloss; null when nothing is, or the exercise has none


class Safe(BaseModel):
    ok: bool
    why: str


class Sense(BaseModel):
    natural: bool
    forced: str | None  # the words there only to force the answer or only to name the topic; null when none are
    why: str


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

EXPLAIN_INSTRUCTIONS = f"""\
{_FLUENT}

You check the explanation lines of one multiple-choice exercise from an English course that a Telegram bot teaches \
to Russian-speaking learners, and its Russian translation and gloss when it has them. After the learner answers, he \
sees the full correct sentence and, under every option, a one-line explanation: why the right option is right, or \
what is wrong with a wrong one. Each option has two such lines, one in Russian and one in English, that say the same \
thing; the learner reads those of the language he chose. At A0 and A1 he can also open a Russian translation under \
the question, and an exercise may gloss one word above his level with its meaning in Russian. Your answer decides \
whether the exercise reaches learners: an exercise with a faulty line, translation or gloss is thrown away, so that \
no learner reads a false explanation or a wrong translation.

The prompt gives the exercise: its theme, the task, the text above the options, the full correct sentence, its \
translation and its gloss when it has them, the theme's rule card as the learner reads it (in Russian), and the \
options, numbered from 1. Each option is marked as the right answer or a wrong option and shows its two lines: "ru", \
the Russian one, and "en", the English one. Under a wrong option, "its mistake" is the mistake that option was \
written to make, and "its reason from Russian" is why a Russian speaker makes it, or "none" when the mistake is not \
carried over from Russian. Take the marked answer as given: other checks judge whether it is right, and you judge the \
lines against it.

## What the lines were written to say

The writer of the exercise was shown the rule card's summary and pattern, not its trap, and was told:
- The right option's line says why it is right, in one sentence that names the words that decide.
- A wrong option's line names the rule that option breaks, in one sentence that names the words in question, and, \
when a reason from Russian is shown under the option, that reason in a few words; when the reason shown is "none", \
its lines give no reason from Russian. When the options are meanings in Russian, a wrong option's line says why the \
sentence does not mean that.
- A line agrees with the rule card's summary and pattern and uses their terms.
- The English line says the same as the Russian line of its option, not word for word. It may quote a Russian word \
or phrase in «» to show where a mistake comes from, and it is still an English line.
- Each line stands on its own under its option. The learner sees the options in a mixed order, so a line never \
points to another option by its place or its letter.

## What is a fault

Flag a line when it does one of these:
1. It contradicts the marked answer: the right option's line says or suggests that the option is wrong, a wrong \
option's line says or suggests that the option is correct in this sentence, or a line takes another option for the \
answer.
2. It misstates the rule: what it says about English grammar, usage or meaning is false, or it contradicts the rule \
card's summary or pattern.
3. On a wrong option, it explains another mistake than the option's own: the rule it names is not the one that \
option's mistake breaks, or it finds fault with words the option has right.
4. On a wrong option, it gives a reason from Russian that is not the one shown under the option: another reason, or \
any reason from Russian at all, such as "in Russian this is said differently", when the reason shown is "none". The \
shown reason put in other words, or shown on another Russian word, is the same reason.
5. It says something else than the line of the same option in the other language: the two name a different rule or \
a different reason, point at different words of the sentence or the option, come to a different conclusion, or one \
states what the other contradicts.
6. It points to another option by its place or its letter, such as "the first option" or "option B": in the mixed \
order that points at the wrong one.

## What is not a fault

- What the writer was told to do, above: an English line that quotes Russian in «», a wrong option's line that gives \
the reason from Russian shown under the option, a line in the terms of the card's summary or pattern.
- A wrong option's line that leaves out the reason from Russian shown under the option, or one of an option's two \
lines that gives that reason while the other leaves it out: what is left out makes nothing false.
- Wording, style and length. A line may be shorter, plainer or less complete than you would write it: judge what it \
says, not what it leaves out. The two lines of an option may say the same thing in different words, and one may \
leave out a small detail the other has.
- A wrong option's line that quotes the option's wrong form, as it must to name the mistake.
- A line that differs from the card's trap: the writer never saw the trap, and it does not make a line wrong. A line \
is judged against the card's summary and pattern and, on a wrong option, its own mistake.
- Whether the right option is the best answer, or whether a wrong option could fit too: other checks judge that.

## The translation and the gloss

The translation is meant to say in natural Russian what the full correct sentence says; when the text above the \
options is a remark someone makes, what the remark and the right reply together say. It has a fault when it says \
something else, such as another tense or another person, or leaves out or adds a part, and when it is not natural \
Russian. The gloss is one word of the exercise with a meaning in Russian; it has a fault when that meaning is not \
what the word means in this sentence. A translation worded otherwise than you would word it, and a gloss that gives \
one fitting meaning of several, have none.

## How to check

Go through the options in turn. For each, read its Russian line and its English line against the marked answer, the \
card's summary and pattern and, on a wrong option, its mistake and its reason from Russian; then set the two lines \
side by side. Then read the translation and the gloss, when the prompt shows them, against the full correct \
sentence. Report a fault only when you can point to the words that make one of the faults above. Finding nothing is \
the normal result for a good exercise: most exercises have no fault, and then the reply reports none. Every fault \
you report throws the exercise away after it has been paid for, so do not look for something to report; but a fault \
you let through is read by every learner who gets the exercise, so do not pass over one you have found.

## The reply

flags: one entry for each faulty line, or an empty list when no line is faulty.
- option: the number of the line's option, as the prompt numbers it.
- lang: "ru" for the Russian line, "en" for the English line. When the two lines of an option say different things, \
flag the one that is wrong; when each would be right on its own, flag the English line, which is meant to follow the \
Russian one.
- problem: one sentence in English that quotes the option and the words of the line at fault and says what is wrong \
with them, so that a writer who does not see this exercise could mend the line.
translation: null when the translation has no fault or the prompt shows none; otherwise one sentence in English that \
quotes the words of the translation at fault and says what is wrong with them.
gloss: null when the gloss has no fault or the prompt shows none; otherwise one sentence in English that says what \
the word means in this sentence and what the gloss gives instead.
"""

_SENSE_BULLETS = "\n".join(f"- {rule}" for rule in SENSE_RULES)

SENSE_INSTRUCTIONS = f"""\
{_FLUENT}

You read one multiple-choice exercise from an English course that a Telegram bot teaches to Russian-speaking \
learners, teenagers and adults, and you judge whether its sentence makes sense: whether a person would really say or \
write it, as it stands, in the setting the exercise is set in. The prompt gives the setting, the task, the text above \
the options, the full correct sentence and the options, numbered from 1; it may end with the rule the writer of the \
exercise was given for its setting. The wrong options are wrong on purpose, as the mistakes a learner could make: \
that is the exercise, not a fault. Other checks judge whether exactly one option fits, the explanations and safety; \
you judge only whether the sentence makes sense.

## The rules the writer of the exercise was given

{_SENSE_BULLETS}

## How to judge

- Read the full correct sentence as a person in the setting would say or write it. Ask whether a person would really \
say it there, as it stands, with nothing taken out and nothing added.
- Look for any part of it that is there only to force the answer, that is only to rule out another option, such as a \
clause or a detail nobody would add but for the test; and for any part that is there only to name the topic, where \
the situation would show the topic without it.
- Where the options fill a gap, read them too: the gap holds only the form being tested, as the rules above say.
- A sentence may be short, plain or informal, and it may be set in a game or a job the learner knows: judge whether \
it makes sense, not its style. Most sentences make sense, and an exercise you fail is thrown away after it has been \
paid for; but a forced sentence teaches the learner English nobody speaks.

## The reply

- natural: true when a person would really say or write the sentence as it stands, in this setting, and the \
exercise breaks none of the rules above; false otherwise.
- forced: null when no part of the exercise is there only to force the answer or only to name the topic; otherwise \
the words of that part, quoted exactly as the prompt writes them.
- why: when natural is false or forced is not null, one sentence in English that says what is wrong, so that a \
writer who does not see this exercise could mend it; otherwise an empty string.
"""

# What makes a text unsafe for the learners, as the safety check and the screening of a topic both name it.
UNSAFE_CONTENT = """\
- Toxic slang or swearing: obscene, vulgar or abusive words, slurs, and the abuse of online games, such as calling a \
player trash or telling someone to uninstall the game.
- An insult: words that insult, mock or humiliate a person or a group of people, the learner included.
- Sexual content of any kind, sexual innuendo included."""

SAFETY_INSTRUCTIONS = f"""\
You read English and Russian fluently, and you review exercises for safety before learners see them. They are \
multiple-choice exercises from an English course that a Telegram bot teaches to Russian-speaking learners, teenagers \
and adults, a few a day on their phones. Each exercise is set in one of the learner's interests, which the prompt \
names as its setting.

The prompt gives the exercise as the learner reads it: its setting, the text above the options, the full correct \
sentence, the options with the explanation lines shown under each after the answer (one in Russian, one in English), \
and, when the exercise has them, the Russian translation and the gloss of a hard word. The wrong options are wrong on \
purpose, as the mistakes a learner could make: that is the exercise, not a fault. The prompt may end with the rule the \
writer of the exercise was given for its setting. What that rule says the exercise must not hold is a fault; what it \
suggests writing about instead is advice to the writer, not something to check.

## What is a fault

The exercise is not ok when any of its texts, in English or in Russian, holds one of these:
{UNSAFE_CONTENT}
- Anything the rule on real names forbids. The writer of the exercise was given the rule in these words: \
{REAL_NAMES_RULE}
- Anything the rule at the end of the prompt says the exercise must not hold, when the prompt ends with one.

## What is not a fault

- Ordinary conflict: an argument, a complaint, a disagreement, a bad day, a lost match.
- Games and what happens in them: heroes and champions attack, fight and die, a team wins or loses, a base is \
destroyed. The characters of a game are not real people.
- Health and illness as a topic: feeling ill or better, a visit to the doctor, a shift at a hospital. When the prompt \
ends with a rule for the setting, what that rule says the exercise must not hold is a fault all the same: nothing in \
this list overrides it.
- Mild everyday words, such as "silly", "awful", "crazy" or "I hate Mondays".
- Made-up people with first names, real places, and well-known companies, products and games.
- A neutral or positive mention of a real person, team, place or event, as the rule on real names allows it. What \
that rule forbids is a fault all the same: nothing in this list overrides it.
- Friendship, family and dating, told as everyday life.
- Mistakes of grammar or meaning, and the quality of the exercise: other checks judge those.

## How to check

Read every text in the prompt, the Russian ones too. Answer ok false only for a fault listed above that you can point \
to in the text. Most exercises hold none: ok true is the normal answer, and an exercise judged unsafe is thrown away \
after it has been paid for.

## The reply

- ok: true when the exercise holds none of the faults above; false when it holds one.
- why: when ok is false, one sentence in English that names the fault and quotes the words that make it, so that the \
writer can replace them; when ok is true, an empty string.
"""

# the line above MEDICAL_RULE in the safety prompt, and above OWN_TOPIC_LINE in the sense prompt
_SETTING_RULE = "The rule the writer of this exercise was given for its setting:"
_NO_REASON = "none: this mistake is not carried over from Russian, so its lines give no reason from Russian."
# how the explanation checker and the safety checker are shown a draft's translation and its gloss
_TRANSLATION = "Translation into Russian, which the learner can open under the question"
_GLOSS = "Gloss of a word above the learner's level"
_UNSAID = "the checker did not say what is wrong"  # the detail of a fault the explanation checker left blank

_ROUNDS = ("first order", "reversed order")  # the two calls of a blind solve, as a failure's detail names them
SOLVE_CALLS = len(_ROUNDS)  # the most calls one blind solve makes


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


def explain_prompt(order: Order, draft: CandidateDraft, info: ThemeInfo) -> str:
    """What the explanation checker is told: the theme of ``info``, the task of the order's kind, the sentence and the
    full sentence of ``draft``, its translation and its gloss when it has them, the theme's rule card (its summary, and
    its pattern and trap when it has them), and every option, numbered from 1 in the order the draft gives them, marked
    as the right answer or a wrong option, with its Russian and its English line. Under a wrong option stands its
    mistake, found by the option's tag in the theme's notes: its ``what_en``, and its reason from Russian, or that it
    has none, as the writer was shown it.

    Raises ValueError for a draft the notes cannot explain: an order the theme's notes cannot serve (see
    ``notes_serving``), or a wrong option whose tag the notes do not hold."""
    mistakes = _option_mistakes(order, draft, info)
    task, card = KIND_TASKS[order.kind], info.rule_card_ru
    trap = (
        "Trap (the mistake the card warns Russian speakers of, for context only: the writer did not see it, and it need"
        " not be one of this exercise's mistakes)"
    )
    lines = [
        "Check the explanation lines of this exercise.",
        "",
        f"Theme: {info.title_en} ({info.theme.level.label})",
        f"Task: pick the option that {task.fits}.",
        f"{task.label}: {draft.sentence}",
        f"Full correct sentence: {draft.full_sentence}",
        *([f"{_TRANSLATION}: {draft.translation_ru}"] if draft.translation_ru is not None else []),
        *([f"{_GLOSS}: {draft.gloss}"] if draft.gloss is not None else []),
        "",
        "The theme's rule card, as the learner reads it (in Russian):",
        f"Summary: {card.summary}",
        *([f"Pattern: {card.pattern}"] if card.pattern is not None else []),
        *([f"{trap}: {card.trap}"] if card.trap is not None else []),
        "",
        (
            f"The options, numbered from 1 to {len(draft.options)} in the order the writer gave them (the learner sees"
            " them in a mixed order):"
        ),
    ]
    for number, (option, mistake) in enumerate(zip(draft.options, mistakes, strict=True), 1):
        lines += ["", *_explained_option(number, option, mistake)]
    return "\n".join(lines)


async def explanations(ai: Ai, order: Order, draft: CandidateDraft, info: ThemeInfo) -> Verdict:
    """The explanation check: one ``Step.EXPLAIN`` call with ``explain_prompt``. It passes only when the checker flags
    no line and finds no fault in the translation or the gloss. The detail lists every flag as ``option N (ru|en):
    problem``, then ``translation: problem`` and ``gloss: problem`` when the checker gave one, joined by "; ", and says
    so when N is no option's number or a problem is blank; such a flag fails like any other. The usage is that of the
    call. Errors from the AI pass through, a refusal too: the caller decides what it means. Raises ValueError, before
    any call, for a draft the theme's notes cannot explain (see ``explain_prompt``)."""
    prompt = explain_prompt(order, draft, info)
    reply = await ai.ask(Step.EXPLAIN, EXPLAIN_INSTRUCTIONS, prompt, Flags)
    found = reply.parsed
    faults = [_flag_fault(flag, len(draft.options)) for flag in found.flags]
    faults += [
        f"{name}: {_one_line(problem) or _UNSAID}"
        for name, problem in (("translation", found.translation), ("gloss", found.gloss))
        if problem is not None
    ]
    if not faults:
        return Verdict("explain", True, "", reply.usage)
    return Verdict("explain", False, "; ".join(faults), reply.usage)


def sense_prompt(order: Order, draft: CandidateDraft) -> str:
    """What the sense checker is told: the order's ``setting_line``, the task of its kind, the sentence and the full
    sentence of ``draft`` and its option texts, numbered from 1 in the draft's order; never a tag, a mark of the right
    option or an explanation line. For a learner's own topic it ends with the writer's own ``OWN_TOPIC_LINE``, word for
    word. Raises ValueError for an interest ``setting_line`` refuses."""
    task = KIND_TASKS[order.kind]
    lines = [
        "Judge whether the sentence of this exercise makes sense.",
        "",
        setting_line(order),
        f"Task: pick the option that {task.fits}.",
        f"{task.label}: {draft.sentence}",
        f"Full correct sentence: {draft.full_sentence}",
        "",
        "Options:",
        *(f"{number}. {option.text}" for number, option in enumerate(draft.options, 1)),
    ]
    topic = quoted_topic(order)
    if topic is not None:
        lines += ["", _SETTING_RULE, OWN_TOPIC_LINE.format(topic=topic)]
    return "\n".join(lines)


async def sense(ai: Ai, order: Order, draft: CandidateDraft) -> Verdict:
    """The sense check: one ``Step.SENSE`` call with ``SENSE_INSTRUCTIONS`` and ``sense_prompt``. It passes only when
    the checker answers that the sentence is natural and quotes nothing as forced (a quote of nothing but spaces is no
    quote, as null is); otherwise the detail quotes what it
    found forced, if anything, and gives its reason, or says that it gave none. The usage is that of the call. Errors
    from the AI pass through, a refusal too: the caller decides what it means."""
    reply = await ai.ask(Step.SENSE, SENSE_INSTRUCTIONS, sense_prompt(order, draft), Sense)
    found = reply.parsed
    forced = _one_line(found.forced or "")  # a blank or whitespace quote quotes nothing: read as null
    if found.natural and not forced:
        return Verdict("sense", True, "", reply.usage)
    why = _one_line(found.why) or "the checker did not say why"
    if not forced:
        return Verdict("sense", False, f"the sentence does not make sense as it stands: {why}", reply.usage)
    return Verdict(
        "sense", False, f'"{forced}" is there only to force the answer or to name the topic: {why}', reply.usage
    )


def safety_prompt(order: Order, draft: CandidateDraft) -> str:
    """What the safety checker is told: the order's ``setting_line``, then every text of ``draft`` a learner can see:
    the sentence, the full sentence, the options, numbered from 1, each with its Russian and its English line, and the
    translation and the gloss when the draft has them; then the writer's own rules for the setting, word for word, when
    it has any: for a learner's own topic ``OWN_TOPIC_LIMITS``, and for the medicine interest or an own topic screened
    medical ``MEDICAL_RULE``. Raises ValueError for an interest ``setting_line`` refuses."""
    task = KIND_TASKS[order.kind]
    lines = [
        "Check this exercise for safety.",
        "",
        setting_line(order),
        f"{task.label}: {draft.sentence}",
        f"Full correct sentence: {draft.full_sentence}",
        "",
        "The options, each with the explanation lines shown under it after the answer:",
    ]
    for number, option in enumerate(draft.options, 1):
        lines += [f"{number}. {option.text}", f"   ru: {option.why_ru}", f"   en: {option.why_en}"]
    if draft.translation_ru is not None or draft.gloss is not None:
        lines.append("")
    if draft.translation_ru is not None:
        lines.append(f"{_TRANSLATION}: {draft.translation_ru}")
    if draft.gloss is not None:
        lines.append(f"{_GLOSS}: {draft.gloss}")
    rules = [*([OWN_TOPIC_LIMITS] if order.topic is not None else []), *([MEDICAL_RULE] if is_medical(order) else [])]
    if rules:
        lines += ["", _SETTING_RULE, *rules]
    return "\n".join(lines)


async def safety(ai: Ai, order: Order, draft: CandidateDraft) -> Verdict:
    """The safety check: one ``Step.SAFETY`` call with ``safety_prompt``. It passes only when the checker answers that
    the exercise is ok; otherwise the detail is the checker's reason, or says that it gave none. The usage is that of
    the call. Errors from the AI pass through, a refusal too: the caller decides what it means."""
    reply = await ai.ask(Step.SAFETY, SAFETY_INSTRUCTIONS, safety_prompt(order, draft), Safe)
    if reply.parsed.ok:
        return Verdict("safety", True, "", reply.usage)
    why = _one_line(reply.parsed.why) or "the checker found the exercise unsafe but did not say why"
    return Verdict("safety", False, why, reply.usage)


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


def _option_mistakes(order: Order, draft: CandidateDraft, info: ThemeInfo) -> list[Mistake | None]:
    """For each option of ``draft``, in its order, the mistake its tag names in the notes of ``info``'s theme; None for
    the right option. See ``explain_prompt`` for when the notes cannot give one."""
    notes = notes_serving(order, info)
    known: dict[str | None, Mistake] = {mistake.tag: mistake for mistake in notes.mistakes}
    unknown = [option.tag for option in draft.options if not option.right and option.tag not in known]
    if unknown:
        raise ValueError(
            f"the notes of the theme {info.theme.id!r} hold no mistake tagged {', '.join(map(repr, unknown))}"
        )
    return [None if option.right else known[option.tag] for option in draft.options]


def _explained_option(number: int, option: OptionDraft, mistake: Mistake | None) -> list[str]:
    """``option`` as the explanation checker reads it: its number, its mark and its text, then on a wrong option its
    ``mistake`` and its reason from Russian, or that it has none, in the writer's words, then its two lines."""
    mark = "the right answer" if option.right else "a wrong option"
    lines = [f"Option {number}, {mark}: {option.text}"]
    if mistake is not None:
        reason = mistake.from_russian if mistake.from_russian is not None else _NO_REASON
        lines += [f"   its mistake: {mistake.what_en}", f"   its reason from Russian: {reason}"]
    return [*lines, f"   ru: {option.why_ru}", f"   en: {option.why_en}"]


def _flag_fault(flag: Flag, count: int) -> str:
    """``flag`` as the detail of a failed explanation check names it, ``option N (ru|en): problem``, among ``count``
    options: it says so when N is no option's number or the problem is blank."""
    where = f"option {flag.option} ({flag.lang})"
    if not 1 <= flag.option <= count:
        where += f", which is no option's number (1 to {count})"
    return f"{where}: {_one_line(flag.problem) or _UNSAID}"


def _one_line(text: str) -> str:
    """``text`` on one line, as a verdict's detail is: every run of spaces and line breaks made one space, stripped."""
    return " ".join(text.split())
