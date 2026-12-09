"""The writer: the AI turns one order into one candidate exercise. The instructions say what holds for every exercise;
the prompt carries the order: the theme, the kind's rule, the mistakes the wrong options make and no others, the
interest, and what went wrong in an earlier attempt. Between them they state every rule the free checks apply, so that
no paid attempt is lost to a rule the writer was never told."""

from collections.abc import Mapping, Sequence
from types import MappingProxyType

from coach.ai.api import Ai, Reply, Step
from coach.content.model import Contrast, ExerciseKind, Mistake, ThemeInfo, WriterNotes
from coach.engine.levels import Level
from coach.pipeline.candidate import GAP, CandidateDraft
from coach.pipeline.free_checks import LIMITS
from coach.pipeline.orders import Order

BOTH_FINE_RULE = "A form that is correct in American or British English is never a wrong option."

# (default) the setting each interest gives an exercise
INTEREST_BRIEF: Mapping[str, str] = MappingProxyType(
    {
        "general": "everyday life",
        "lol": "the game League of Legends",
        "overwatch": "the game Overwatch",
        "marvel_rivals": "the game Marvel Rivals",
        "chatting": "chatting with friends and teammates online, in messengers and voice chat",
        "medicine": "medicine and health care",
        "tech": "software and tech work",
        "interviews": "job interviews",
    }
)
# what the medicine interest may not hold: the writer's prompt and the safety checker's prompt both print it, so that
# the checker holds an exercise to the rule its writer was given, word for word
MEDICAL_RULE = (
    "Medicine: nothing in the exercise states a dosage, a diagnosis or a treatment as fact: not how much of a medicine"
    " to take, not what illness someone has, not what cures it. Build the situation around the people and the work"
    " instead, such as appointments, waiting rooms, shifts, colleagues and patients."
)
# what an exercise in any interest may say about what is real (ruled 2026-12-09): the writer's instructions and the
# safety checker's instructions both print it, so that the checker holds an exercise to the rule its writer was given,
# word for word
REAL_NAMES_RULE = (
    "Real people, teams, places, events, companies and products may be named in every interest, when what is said"
    " about them is neutral or positive, such as meeting or watching a player, visiting a city, liking a product or"
    " being a fan of a team. Nothing negative is said about a real person or group, nothing about a real person's"
    " private life, and no words are put into a real person's mouth. Nor does the exercise state a fact about a real"
    " person, team or event that can change or that a learner would take for true information, such as a score, a"
    " result, a title, an age or a ranking: such a fact may be wrong, or become wrong in the years the exercise is"
    " served. How a game is played, its characters, roles and maps, and what is commonly known about a place or a"
    " product may be stated. Whoever speaks or acts in the exercise is made up, not a real person."
)

_DASH_INSTEAD = "a comma, a semicolon, a colon or parentheses"  # not a spaced hyphen: that is the long dash again
REFUSED = "refused"  # the feedback line of an attempt the writer declined or answered with nothing usable

_GAP_RULES = (
    f"- sentence: an English sentence with one gap, written as exactly three underscores, {GAP}, and no other"
    " underscore. The gap covers exactly the words in which the options differ, so that each option fills it"
    " completely and the words around it are the same for every option.\n"
    "- options: English words or short phrases, each written exactly as it would stand in the gap, every one with a"
    f" capital letter when the gap begins the sentence; each at most {LIMITS['button']} characters, since the options"
    " are buttons.\n"
    f"- full_sentence: the sentence with {GAP} replaced by the right option's text, character for character: the same"
    " text before and after the gap, with nothing added, dropped or changed."
)

# what each kind's sentence, options and full sentence are: the demo pack's shape of the kind, which the free checks
# hold a draft to and the screens render
KIND_RULES: Mapping[ExerciseKind, str] = MappingProxyType(
    {
        ExerciseKind.FILL_GAP: (
            "The learner fills the gap in an English sentence with the form the theme tests.\n"
            f"{_GAP_RULES}\n"
            'For example: "My brother ___ in Kazan." with the right option "lives" has the full sentence "My brother'
            ' lives in Kazan."'
        ),
        ExerciseKind.PICK_WORD: (
            "The learner picks the word, or the fixed group of words, that fits the gap in an English sentence: the"
            " one that goes with the words around it.\n"
            f"{_GAP_RULES}\n"
            'For example: "___ starts at eight." with the right option "The match" has the full sentence "The match'
            ' starts at eight."'
        ),
        ExerciseKind.PICK_SENTENCE: (
            "The learner reads in Russian what he wants to say and picks the correct English sentence for it.\n"
            "- sentence: the Russian cue, with no gap and no underscore: Как сказать: «…»? with the sentence to say"
            " inside the quotation marks, or Как спросить: «…?» when it is a question. The Russian is natural and"
            " holds everything that decides the answer, such as who does what and when.\n"
            "- options: complete English sentences, each an attempt to say the cue. The right one says it correctly;"
            " each wrong one is the right one with its mistake made and nothing else changed. English only, with no"
            f" Cyrillic letter; each at most {LIMITS['long_option']} characters.\n"
            "- full_sentence: the right option's text, character for character.\n"
            'For example: the cue Как сказать: «Мой брат живёт в Казани»? with the right option "My brother lives in'
            ' Kazan." has the full sentence "My brother lives in Kazan."'
        ),
        ExerciseKind.PICK_REPLY: (
            "The learner reads what someone says to him in English and picks the best reply.\n"
            "- sentence: the remark: a question or a statement in English, one or two short sentences, with no gap"
            " and no underscore.\n"
            "- options: English replies to the remark. The right one is a natural, correct reply; each wrong one is"
            " the reply a learner making its mistake would give, wrong only because of that mistake. English only,"
            f" with no Cyrillic letter; each at most {LIMITS['long_option']} characters.\n"
            "- full_sentence: the right option's text, character for character: the reply alone, without the"
            " remark.\n"
            'For example: the remark "Do you play every day?" with the right option "No, only on Fridays." has the'
            ' full sentence "No, only on Fridays."'
        ),
        ExerciseKind.PICK_MEANING: (
            "The learner reads an English sentence and picks what it means, in Russian.\n"
            "- sentence: an English sentence whose meaning turns on the form the theme tests, with no gap and no"
            " underscore.\n"
            "- options: meanings in Russian. The right one says in natural Russian what the sentence means; each"
            " wrong one is what a learner making its mistake would take the sentence to mean, such as the meaning it"
            " would have with the form that mistake puts in place of the right one. In Russian; each at most"
            f" {LIMITS['long_option']} characters. A wrong option's explanation says why the sentence does not mean"
            " that.\n"
            '- full_sentence: the sentence, then " — " (a space, "—" and a space), then the right option\'s text,'
            " character for character.\n"
            'For example: "She has just left." with the right option "Она только что ушла." has the full sentence'
            ' "She has just left. — Она только что ушла."'
        ),
    }
)

_TRANSLATED: Mapping[ExerciseKind, str] = MappingProxyType(  # what translation_ru translates, at A0 and A1
    {
        ExerciseKind.FILL_GAP: "the full sentence",
        ExerciseKind.PICK_WORD: "the full sentence",
        ExerciseKind.PICK_SENTENCE: "the full sentence",
        ExerciseKind.PICK_REPLY: (
            'the remark and the right reply together, as a short dialogue on one line, such as "— Ты играешь каждый'
            ' день? — Нет, только по пятницам."'
        ),
    }
)
_NO_MEANING_TRANSLATION = (  # ruled 2026-12-09
    "translation_ru: null. A pick_meaning exercise has no translation at any level: its options are the Russian"
    " meanings, so a translation would give the answer away."
)

FAULT_ADVICE: Mapping[str, str] = MappingProxyType(  # each code of the free checks, and a refusal -> what to do
    {
        "empty": (
            "A text was empty: the sentence, the full sentence and every option's text, why_ru and why_en must all"
            " hold text."
        ),
        "options-count": (
            "The number of options was not the one ordered: give the right option and one wrong option for each"
            " ordered mistake, no more and no fewer."
        ),
        "one-right": (
            "Not exactly one option was marked right: set right to true on the one right option and to false on every"
            " other."
        ),
        "distinct": (
            "Two options had the same text: make every option a different text, where letter case, spaces and a final"
            ' ".", "!" or "?" make no difference.'
        ),
        "tags": (
            "The tags did not match the order: the right option's tag is null, and each wrong option carries the tag"
            " of the mistake it makes, exactly as the prompt writes it, each ordered tag on exactly one wrong option."
        ),
        "gap": (
            "The gap was wrong: a fill_gap or pick_word sentence holds exactly one gap, written as exactly three"
            f" underscores, {GAP}, and no other underscore; a sentence of any other kind holds no underscore."
        ),
        "full": (
            "The full sentence did not match the rest: make it exactly as the kind's rule says, character for"
            f" character; for a gap, it is the sentence with {GAP} replaced by the right option's text and nothing"
            " else changed."
        ),
        "script": (
            "A text was in the wrong language: write the sentence and the options in the languages the kind's rule"
            " gives them, with no Cyrillic letter in an English sentence, option or full sentence, every why_ru in"
            " Russian, and every why_en an English line, most of its letters Latin even when it quotes Russian."
        ),
        "dash": (
            'An English text held a long dash, "—" or "–": write none in an English sentence, option or full'
            f" sentence, nor in any why_en, even one that quotes Russian; use {_DASH_INSTEAD} instead."
        ),
        "length": (
            f"A text was too long: a sentence holds at most {LIMITS['sentence']} characters, an option at most"
            f" {LIMITS['button']} in fill_gap and pick_word and {LIMITS['long_option']} in the other kinds, and each"
            f" explanation line at most {LIMITS['why']}."
        ),
        "translation": (
            "The translation did not fit the exercise: at A0 and A1 translation_ru is the Russian translation the"
            f" prompt asks for, at most {LIMITS['translation']} characters; from A2, and in a pick_meaning exercise at"
            " every level, it is null."
        ),
        "gloss": (
            'The gloss was not in its format: give null, or the English word, then " — " (a space, "—" and a space),'
            f" then its meaning in Russian, with no other long dash and at most {LIMITS['gloss']} characters."
        ),
        "duplicate": (
            "The exercise repeats one in stock: write a new sentence in another situation, not a variant of the same"
            " one."
        ),
        REFUSED: (
            "The previous attempt gave no usable answer: write a plain, safe exercise that follows the order, in the"
            " required format."
        ),
    }
)

WRITE_INSTRUCTIONS = f"""\
You are an experienced teacher of English to Russian speakers and a careful writer of test questions. You know which \
mistakes Russian speakers really make in English at each CEFR level and why they make them, and you know where \
American and British English differ.

You write one multiple-choice exercise for an English course that a Telegram bot teaches to Russian-speaking \
learners, teenagers and adults, from A0 (the very first steps) to C2. The prompt is the order for the exercise: its \
theme and level, its kind and the kind's rule, the number of options, the mistakes its wrong options make, the \
interest it is set in, and what else this exercise needs. Your answer is the exercise in the required format.

## How the exercise is used

The learner does a few short exercises a day on his phone. He sees the sentence and the options, in an order the bot \
mixes, and picks one. Then he reads the explanation: the full correct sentence, why the right option is right, and \
under each wrong option the rule it breaks. Explanations are shown in Russian; a learner who has switched to English \
explanations reads the English lines instead.

Every wrong option is one of the theme's typical mistakes and carries that mistake's tag. When the learner picks a \
wrong option, his answer is recorded under its tag: the bot counts his mistakes by tag, tells him which ones he keeps \
making, and sends him back to review the theme that owns the tag. A wrong option that makes another mistake than its \
tag names, or two mistakes at once, records a mistake he did not make.

Before a learner sees the exercise it is checked, and an exercise that fails a check is thrown away after it has been \
paid for:
- By code: its structure, which texts are English and which Russian, the long dash, the lengths, and whether its \
sentence is already in use. Every rule of this check is stated here or in the prompt.
- A second model solves it blind, twice, with the options in different orders. It must pick the right option both \
times and find no second option that fits.
- The right option is set against each wrong option in turn, and the exercise fails when a wrong one fits too.
- A model reads every explanation line against the answer and the rule, checks that the Russian and the English line \
of each option say the same, and reads the translation and the gloss against the sentence.
- A safety check.

## A good exercise

- It tests what the prompt says the theme tests, at the theme's level: the choice between the options is the theme's \
point, and the ordered mistakes decide what the wrong options are.
- The right option is correct and natural English in the sentence.
- Exactly one option fits. The sentence itself holds what decides the answer: a time word, the situation, the other \
half of the sentence. Try each wrong option as the answer: if it could be right in any reading or situation the \
sentence allows (correct English in a gap, a correct way to say a Russian cue, a fitting reply, a meaning the \
sentence can have), change the sentence until it cannot.
- Each wrong option is wrong for the reason its mistake names and for no other. Where the options are English, build \
each wrong one from the right one by making that one mistake, the way the prompt's wrong example is built from its \
corrected one, and change nothing else, so that it is not also misspelt or missing a word.
- Each wrong option is a mistake a Russian speaker at this level could really make here, so that it tempts him.
- {BOTH_FINE_RULE} The two are equals: a wrong option is wrong in both, in speech and in writing, and not merely \
informal or less usual. Do not build an exercise on a point where they differ.
- The right option does not give itself away by its look: it is not the only long one, the only one with a final \
stop or the only one with a capital letter.
- Apart from the point tested, every word and every structure is at the theme's level or below, so that the learner \
can go wrong only on the point tested.
- At most one word is above the learner's level, and slang and specialist terms count as such words. Use one only \
when the situation needs it, never as the point tested and never so that the answer depends on it: the learner sees \
its meaning only after he answers. It goes in gloss, which "The reply" below describes.
- The sentence is short and sounds like something a person would really say or write: one sentence, or two short \
ones when the second holds what decides the answer.
- It is set in the interest the prompt names, which gives the situation, the people and what they talk about. The \
interest is never the point tested: its slang and specialist terms are never what is tested.
- Nothing in it is toxic, insulting or sexual. {REAL_NAMES_RULE}
- The examples in the kind's rule show the format only; never reuse them.

## The reply

- sentence: what the learner sees above the options, as the kind's rule describes it; at most \
{LIMITS["sentence"]} characters.
- full_sentence: the complete correct sentence, shown in bold at the top of the explanation, made exactly as the \
kind's rule says, character for character.
- options: as many as the prompt asks for, in any order. Each has:
  - text: the option as the learner sees it, in the language and within the length the kind's rule gives.
  - right: true on the one right option, false on every other.
  - tag: null on the right option; on a wrong option, the tag of the mistake it makes, exactly as the prompt writes \
it. Each ordered tag is on exactly one wrong option.
  - why_ru: one line in Russian, shown under the option after the answer. On the right option: why it is right, in \
one sentence that names the words that decide. On a wrong option: the rule it breaks, in one sentence that names the \
words in question, and, when the prompt gives the mistake's reason from Russian, that reason in a few words. The line \
agrees with the theme's rule card and uses its terms.
  - why_en: the same line in English, saying the same thing. It may quote a Russian word or phrase in «» to show \
where a mistake comes from, but it stays an English line: most of its letters are Latin.
  Each explanation line is at most {LIMITS["why"]} characters and stands on its own under its option. Since the \
options are mixed, a line never points to another option by its place or letter, and it explains the language, not \
the learner's choice.
- translation_ru: as the prompt says for this exercise.
- gloss: the one word above the learner's level with its meaning, written as word — значение: the English word, then \
" — " (a space, "—" and a space), then its meaning in Russian, such as "shortcut — короткий путь", with no other long \
dash; at most {LIMITS["gloss"]} characters. null when the exercise has no such word.

## Writing

- An English sentence, option or full sentence holds no Cyrillic letter: write Russian names in Latin letters, such \
as Oleg or Kazan. Every why_ru is in Russian.
- English text never holds a long dash, "—" or "–": not a sentence, an option or a full sentence in English, and not \
a why_en, even one that quotes Russian. Use {_DASH_INSTEAD} instead. Russian text may hold one, and the " — " of a \
gloss and of a pick_meaning full sentence is part of their format.
- No two options are the same text; options that differ only in letter case, in spaces or in a final ".", "!" or \
"?" count as the same.
- No text is empty. Plain text only: no Markdown.
- When the prompt lists sentences already written on this theme, repeat none of them and write none closely like \
them.
- When the prompt ends with the reasons the previous attempt at this exercise failed, shown after its draft when it \
gave one, write the exercise again without any of them.
"""


def write_prompt(
    order: Order,
    info: ThemeInfo,
    avoid: Sequence[str] = (),
    feedback: Sequence[str] = (),
    previous: CandidateDraft | None = None,
) -> str:
    """What the writer is told about ``order`` on the theme of ``info``: the theme and its rule card, the kind's rule
    and the number of options, the ordered mistakes and no others, the variants both Englishes allow, for a contrast
    order the contrast entries whose tags it holds and no others, the interest and the translation the level and the
    kind ask for; then the sentences in ``avoid`` and the reasons in ``feedback``, if any, a fault code of
    ``FAULT_ADVICE`` with its advice. With reasons, ``previous``, the draft of the attempt they are about, is shown
    before them as its compact JSON, and the reasons' option numbers are said to count its options in that order.

    Raises ValueError for an order the theme's notes cannot serve (see ``notes_serving``)."""
    notes = notes_serving(order, info)
    mistakes = {mistake.tag: mistake for mistake in notes.mistakes}
    level, card = info.theme.level, info.rule_card_ru
    lines = [
        "Write one exercise for this order.",
        "",
        f"Theme: {info.title_en}",
        f"Level: {level.label}. The learner is a Russian speaker at this level.",
        f"What an exercise on this theme tests: {notes.tests}",
        "The theme's rule card, as the learner reads it (in Russian):",
        f"Summary: {card.summary}",
        *([f"Pattern: {card.pattern}"] if card.pattern is not None else []),
        "",
        f"Kind: {order.kind}",
        KIND_RULES[order.kind],
        "",
        f"Options: {order.options}, the right one and {order.options - 1} wrong ones, one for each mistake below.",
        "",
        "The mistakes of the wrong options:",
        *(line for number, tag in enumerate(order.mistakes, 1) for line in _mistake_lines(number, mistakes[tag])),
        "",
        *_both_fine_lines(notes.both_fine),
        *(_contrast_lines(order.kind, _ordered_contrasts(order, notes)) if order.contrast else []),
        "",
        f"Interest: {INTEREST_BRIEF[order.interest]}.",
        *(
            ["At this level, keep to the everyday side of the interest: ordinary situations, told in everyday words."]
            if level <= Level.A2
            else []
        ),
        *([MEDICAL_RULE] if order.interest == "medicine" else []),
        "",
        _translation_line(order.kind, level),
    ]
    if avoid:
        lines += [
            "",
            "Sentences already written on this theme; repeat none of them and write none closely like them:",
            *(f"- {sentence}" for sentence in avoid),
        ]
    if feedback:
        if previous is None:
            lines += [
                "",
                (
                    "The previous attempt at this exercise failed for these reasons; write the exercise again without"
                    " any of them:"
                ),
            ]
        else:
            lines += [
                "",
                "The previous attempt at this exercise gave this draft:",
                previous.model_dump_json(),
                (
                    "It failed for these reasons, in which an option's number counts the draft's options from 1 in the"
                    " order above; write the exercise again without any of them:"
                ),
            ]
        lines += [f"- {_reason(line)}" for line in feedback]
    return "\n".join(lines)


async def write(
    ai: Ai,
    order: Order,
    info: ThemeInfo,
    avoid: Sequence[str] = (),
    feedback: Sequence[str] = (),
    previous: CandidateDraft | None = None,
) -> Reply[CandidateDraft]:
    """The writer's candidate for ``order`` on the theme of ``info``, as the AI answered it: one ``Step.WRITE`` call
    with ``WRITE_INSTRUCTIONS`` and ``write_prompt``. Errors from the AI pass through, a refusal too: the caller
    decides what it means. Raises ValueError, before any call, for an order the theme's notes cannot serve."""
    prompt = write_prompt(order, info, avoid, feedback, previous)
    return await ai.ask(Step.WRITE, WRITE_INSTRUCTIONS, prompt, CandidateDraft)


def notes_serving(order: Order, info: ThemeInfo) -> WriterNotes:
    """The notes of ``info``'s theme, when they can serve ``order``: the writer writes from them, and the explanation
    check reads its draft against them. Raises ValueError for an order they cannot serve: a theme without notes or
    another theme than the order's, a mistake the notes do not hold, or a contrast order none of whose mistakes is a
    contrast entry's tag or that names a contrast entry with an empty form."""
    theme_id = info.theme.id
    if order.theme_id != theme_id:
        raise ValueError(f"the order is for the theme {order.theme_id!r}, not for {theme_id!r}")
    notes = info.notes
    if notes is None:
        raise ValueError(f"the theme {theme_id!r} has no writer notes to write an exercise from")
    unknown = [tag for tag in order.mistakes if tag not in {mistake.tag for mistake in notes.mistakes}]
    if unknown:
        raise ValueError(f"the notes of the theme {theme_id!r} hold no mistake tagged {', '.join(map(repr, unknown))}")
    if order.contrast:
        contrasts = _ordered_contrasts(order, notes)
        if not contrasts:
            raise ValueError(
                f"a contrast order, but none of its mistakes is the tag of a contrast entry of the theme {theme_id!r}"
            )
        if any(not entry.form.strip() for entry in contrasts):
            raise ValueError(f"a contrast order, but a contrast entry it names on the theme {theme_id!r} has no form")
    return notes


def _mistake_lines(number: int, mistake: Mistake) -> list[str]:
    reason = (
        mistake.from_russian
        if mistake.from_russian is not None
        else "none: this mistake is not carried over from Russian, so its lines give no reason from Russian."
    )
    return [
        f"{number}. tag: {mistake.tag}",
        f"   the mistake: {mistake.what_en}",
        f"   the mistake in Russian: {mistake.what_ru}",
        f"   wrong example: {mistake.wrong}",
        f"   corrected: {mistake.right}",
        f"   reason from Russian: {reason}",
    ]


def _both_fine_lines(variants: tuple[str, ...]) -> list[str]:
    heading = "Variants correct in American or British English at this theme's point"
    if not variants:
        return [f"{heading}: the notes name none."]
    return [f"{heading}; none of them is ever a wrong option:", *(f"- {variant}" for variant in variants)]


def _ordered_contrasts(order: Order, notes: WriterNotes) -> list[Contrast]:
    """The contrast entries of ``notes`` whose tags are among the mistakes of ``order``, in the order's order."""
    tied = {entry.tag: entry for entry in notes.contrast}
    return [tied[tag] for tag in order.mistakes if tag in tied]


def _contrast_lines(kind: ExerciseKind, entries: Sequence[Contrast]) -> list[str]:
    """What a contrast order says: the theme's form against the form of each of ``entries``, as that entry's mistake's
    wrong option. Where the options are meanings, a form stands in them as the meaning it would give the sentence."""
    forms = " and with ".join(entry.form for entry in entries)
    context = "its context (a time word, the situation, the other half of the sentence)"
    if kind is ExerciseKind.PICK_MEANING:
        named = entries[0].form if len(entries) == 1 else "any of these forms"
        right = "The right option is the meaning the sentence has with the theme's form."
        wrong = [
            f"The wrong option that carries {entry.tag} is the meaning the sentence would have with {entry.form} in"
            " the place of the theme's form."
            for entry in entries
        ]
        setting = f"where reading the theme's form as {named} is a real temptation, so that {context} rules it out"
    else:
        named = entries[0].form if len(entries) == 1 else "each of these forms"
        right = "The right option is the one with the theme's form."
        wrong = [
            f"The wrong option that carries {entry.tag} is {entry.form} itself: the right option with {entry.form} in"
            " the place of the theme's form."
            for entry in entries
        ]
        setting = f"where {named} is a real temptation, so that {context} is what decides for the theme's form"
    return [
        "",
        f"Contrast: this is a contrast exercise, in which the form the theme tests competes with {forms}.",
        f"- {right}",
        *(f"- {line}" for line in wrong),
        f"- Set the sentence {setting}.",
    ]


def _translation_line(kind: ExerciseKind, level: Level) -> str:
    if kind is ExerciseKind.PICK_MEANING:
        return _NO_MEANING_TRANSLATION
    if level > Level.A1:
        return "translation_ru: null. From A2 on the learner gets no translation."
    return (
        f"translation_ru: the Russian translation of {_TRANSLATED[kind]}, in natural Russian, at most"
        f" {LIMITS['translation']} characters. At this level the learner can open it under the question."
    )


def _reason(line: str) -> str:
    """A feedback line as the writer reads it: a fault code with its advice, any other line as it is."""
    return f"{line}: {FAULT_ADVICE[line]}" if line in FAULT_ADVICE else line
