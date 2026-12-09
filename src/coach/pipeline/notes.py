"""The first step of the pipeline: the AI drafts a theme's writer notes, and revises them from the audit's doubts. A
draft is checked against the map before it is taken, and a faulty one is sent back once with what is wrong with it;
what comes out can be stored by ``set_notes`` as it is."""

import string
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from types import MappingProxyType

from pydantic import BaseModel

from coach.ai.api import Ai, AiRefused, Step
from coach.content.model import Content, Contrast, Doubt, Mistake, ThemeInfo, ThemeType, WriterNotes
from coach.store.notes import MAX_TAG_CHARS, MISTAKES, TAG_NAME, usable_tags

DRAFT_ATTEMPTS = 2  # a first draft, and one more with the first one's faults
_LONG_DASHES = ("—", "–")  # never in English text (founder, 2026-12-08)
_DASH_INSTEAD = "a comma, a colon or parentheses"  # not a spaced hyphen: that is the long dash again
_FIELDS = frozenset({"type", "tests", "contrast", "both_fine"})  # the fields of the notes a doubt's where may name
_ELSEWHERE = frozenset({"rule card", "theme"})  # what else a doubt's where may name: the map's, not the notes'
_AROUND = string.whitespace + "\"'`“”‘’«»"  # what may stand around what a doubt's where names, and is not part of it


class MistakeDraft(BaseModel):
    tag: str
    family: str | None  # null for a tag the map has; the family for a new tag
    what_ru: str
    what_en: str
    wrong: str
    right: str
    from_russian: str | None


class ContrastDraft(BaseModel):
    form: str
    tag: str  # the tag of the draft's mistake that puts this form in the place of the theme's


class NotesDraft(BaseModel):
    type: ThemeType
    tests: str
    mistakes: list[MistakeDraft]
    contrast: list[ContrastDraft]
    both_fine: list[str]


class DraftError(Exception):
    """Every draft of a theme's notes was faulty; the message names the theme and the last draft's faults."""


DRAFT_INSTRUCTIONS = f"""\
You are an experienced teacher of English to Russian speakers. You know which mistakes Russian speakers really make \
in English at each CEFR level, and why they make them.

You write the writer notes for one theme of an English course that a Telegram bot teaches to Russian-speaking \
learners, from A0 (the very first steps) to C2. The prompt gives the theme: its English and Russian titles, its level, \
its rule card (the short rule the learner reads, in Russian), the themes the learner has passed before it, every \
mistake tag the theme may use, and the families of mistakes. Your answer is the notes in the required format.

## What the notes are for

Another writer writes multiple-choice exercises on this theme from your notes: many of them, of several kinds, each \
set in one of the learner's interests. An exercise is a short English sentence with a gap, or a short question, with \
one right option and two or three wrong options (two at A0 to A2, three from B1). Every wrong option is one of the \
mistakes in your notes and carries that mistake's tag. After answering, the learner reads why the right option is \
right and, under each wrong option, the rule it breaks, with the reason from Russian when the mistake is carried over \
from Russian. A learner who keeps choosing options tagged with another theme's tag is sent back to review that \
theme, so a tag must name exactly the mistake that was made.

The writer relies on your notes and cannot ask you anything, so they must be complete, concrete and correct: a wrong \
statement in them reaches every exercise of the theme.

## The theme stays narrow

A learner must be able to master the theme in 15 to 20 answers. Keep tests, the mistakes and every example to the \
core point that the theme's title and rule card define. Forms the theme borders on go under contrast, a field \
described below; they do not widen the theme.

## The fields

type: the kind of theme, one of these values:
- grammar: how a form or a structure is built and used, such as a tense, articles, plurals, questions, word order, \
conditionals or the passive.
- collocations: which words go together, such as make or do a mistake, take a photo, heavy rain.
- usage: which word or pattern is used where, rather than a close one, such as enjoy doing but want to do; since or \
for; say or tell.
- word_formation: building a word from another with a prefix or a suffix, such as happy, unhappy and happiness, or \
bored and boring.
- set_phrases: fixed expressions used whole in a situation, such as Nice to meet you, Never mind or Excuse me.
Choose the one value that fits the theme best: it decides which kinds of exercise are written for it.

tests: one or two sentences in English saying exactly what an exercise on this theme tests: the choice the learner \
must make, and between what. For example: "Whether the learner puts a or an before a singular noun mentioned for the \
first time, choosing by the sound that follows."

mistakes: {MISTAKES[0]} to {MISTAKES[1]} mistakes, the most frequent first. Each has:
- tag: the mistake's tag (see "Tags" below).
- family: null when tag is a listed tag; for a new tag, its family, written exactly as in the list of families.
- what_ru: the mistake in one line, in Russian: what the learner does wrong.
- what_en: the same line in English.
- wrong: a short, complete English sentence that makes this mistake and no other.
- right: the same sentence corrected, changing only what the mistake got wrong.
- from_russian: one line in Russian on what in Russian leads to the mistake, given only when the mistake is carried \
over from Russian (for example, Russian has no articles, and drops "to be" in the present). null when it is not \
carried over from Russian, such as a wrong irregular form or an English rule applied too widely.

contrast: the forms this theme is most often confused with, which an exercise can set against it. Only forms a \
learner at this level has met. An empty list when there are none. Each entry has:
- form: the form, as a short name in English, such as "the past simple" or "there is / there are".
- tag: the tag of the mistake in your list that puts this form where the theme's form is needed, written exactly as \
on that mistake. An exercise that sets the theme against the form offers the form as that mistake's wrong option, so \
the tag must name the very mistake that makes it.
A form that no mistake in your list puts where the theme's form is needed is not a contrast entry: add that mistake \
when it is a real, common one, or else leave the form out. Each tag is on one entry at most.

both_fine: variants at the point this theme tests that are correct in American English or in British English, or in \
both, where a writer or a checker might take one of them for a mistake. Each entry is one line in English naming the \
variants and where each is used, such as "at the weekend / on the weekend (British / American)" or "I have just \
eaten. / I just ate. (American English also uses the past simple with just, already and yet)". No exercise uses any \
of them as a wrong option. An empty list when there are none.

## The mistakes

- Only mistakes Russian speakers really make on this theme at this level: ones a teacher of Russian speakers meets \
again and again. Not invented, rare or merely possible ones.
- When fewer than {MISTAKES[0]} common mistakes exist at the point the theme tests, add the next most common \
confusion with a neighbouring form (choosing that form where this theme's form is needed), never an invented mistake.
- Each mistake is a wrong choice that a learner who has not yet mastered the theme might well pick, made at the \
point the theme tests. Two or three different mistakes must be able to stand side by side as the wrong options of one \
exercise, next to the right form, each wrong for its own reason alone in one and the same sentence. So a mistake that \
arises only with one subject or one word is listed as the one mistake that covers every such case (for example, the \
wrong form of be for the subject), not once for each subject or word.
- Every wrong example is wrong in both American and British English, in speech and in writing, and not merely \
informal or less usual. A form that is correct in either is never a mistake: it goes under both_fine.
- Every right example is correct and natural English.
- Each mistake is a different mistake. Do not split one mistake into two by its surface (he or she, a statement or \
a question), and do not join two mistakes under one tag.
- Every example uses words and grammar of the theme's level or below, and is short: at most about 12 words.
- The notes agree with the rule card, and the trap it names, when it names one, is among the mistakes.

## Tags

- A tag names one specific mistake and is owned by one theme. A mistake that only a harder theme teaches does not \
belong in these notes.
- The prompt lists every tag this theme may use: its own tags and the tags of the other themes of its level or \
below, each with its family, the theme that owns it and, when that theme's notes say it, the mistake it names. When \
a mistake is the very mistake a listed tag names, as it shows in this theme's sentences, use that tag exactly as \
written and set family to null. Do not reuse a tag for a mistake that only shares its family.
- When no listed tag names the mistake, give it a new tag. A new tag is always owned by this theme, even when an \
easier theme teaches the form the mistake gets wrong. Name it in lowercase English words of letters and digits \
joined by hyphens, at most {MAX_TAG_CHARS} characters, short and specific to the mistake, such as much-for-many or \
no-object-pronoun. Give it the family it belongs to, chosen from the list of families and written exactly as listed; \
never invent a family, and when none fits well take the closest.
- Each of the theme's own tags names a mistake this theme teaches: the notes hold a mistake for each of them.
- Each tag is on one mistake only.

## Writing

- what_ru and from_russian are in Russian; every other text is in English.
- English text never holds a long dash, "{_LONG_DASHES[0]}" or "{_LONG_DASHES[1]}": not in tests, what_en, wrong, \
right, a contrast form or both_fine. Use {_DASH_INSTEAD} instead. Russian text may hold them.
- Plain text only: no Markdown, no asterisks, no numbering inside a field.
- When the prompt ends with problems found in an earlier draft of these notes, shown after that draft when one came \
back, write the notes again and avoid every one of them.
"""


def draft_prompt(
    content: Content, theme_id: str, feedback: Sequence[str] = (), previous: NotesDraft | None = None
) -> str:
    """What the drafter is told about the live theme ``theme_id``, then the problems in ``feedback``, if any. With
    problems, ``previous``, the draft they were found in, is shown before them as its compact JSON, and the problems'
    numbers are said to count its entries in that order. Raises KeyError for a theme that is not a live theme of the
    content."""
    lines = _theme_lines(content, theme_id)
    lines += _feedback_lines(feedback, previous, "draft of these notes", "write the notes again")
    return "\n".join(lines)


def revise_prompt(
    content: Content,
    theme_id: str,
    notes: WriterNotes,
    new_tags: Mapping[str, str],
    doubts: Sequence[Doubt],
    feedback: Sequence[str] = (),
    previous: NotesDraft | None = None,
) -> str:
    """What the reviser is told: the live theme ``theme_id`` as ``draft_prompt`` tells a first draft, but with the
    theme's own tags described by ``notes``, as the auditor sees them (``holding``); ``notes`` as they stand, as the
    compact JSON of a draft, each of ``new_tags`` (the tags they bring into the map, tag -> family) with its family; the
    doubts of ``doubts`` a revision can act on (``mendable``), each with its item, where and why; and how to mend them.
    Then the problems in ``feedback``, if any, about ``previous``, an earlier draft of this revision, as
    ``draft_prompt`` shows them. Raises KeyError for a theme that is not a live theme of the content."""
    lines = [
        *_theme_lines(holding(content, theme_id, notes), theme_id),
        "",
        (
            "These are the notes as they stand, in the format of your reply. A tag the list of tags above does not"
            " hold is a new tag of these notes, given with its family:"
        ),
        _as_draft(notes, new_tags).model_dump_json(),
        "",
        (
            "An auditor, another teacher, has checked these notes against a checklist and doubts what follows. Each"
            " doubt gives the id of the checklist question it answers (item), what it is about (where: a mistake's"
            " tag, alone or followed by a colon and one of that mistake's fields, or one of the fields type, tests,"
            " contrast or both_fine) and the auditor's reason (why):"
        ),
        *(line for doubt in mendable(notes, doubts) for line in _doubt_lines(doubt)),
        "",
        (
            "Write the notes again so that none of these doubts stands. The notes you write are audited again; a"
            " mistake the audit still doubts in the end is left out of them, and when too few mistakes would be left,"
            " no exercise is written from the notes at all."
        ),
        (
            "- A doubt about a part of a mistake: mend that part. Change the example, narrow the description, give the"
            " mistake the listed tag it belongs to, or correct the reason from Russian; when you cannot make that"
            " reason accurate, set from_russian to null."
        ),
        (
            "- A doubt about the mistake itself (Russian speakers do not really make it, its wrong example is correct"
            " in some reading or in American or British English, or it cannot share a sentence with the other"
            " mistakes): replace it with another mistake Russian speakers commonly make at the point the theme tests,"
            " or leave it out. A mistake that is not wrong in every reading is usually better replaced or left out"
            " than defended."
        ),
        "- A doubt about type, tests, contrast or both_fine: mend that field.",
        (
            "- Leaving a mistake out is the right answer when it cannot be mended and no other common mistake can take"
            f" its place: never invent one. The notes keep at least {MISTAKES[0]} mistakes, so where leaving one out"
            " would leave fewer, replace it. A contrast entry on the tag of a mistake that is left out goes with it."
        ),
        (
            "- Your instructions ask for a mistake on each of the theme's own tags, but in a revision an own tag whose"
            " mistake you give another tag, replace or leave out may be left without one. A mistake that replaces a"
            " doubted one takes a tag that names it, a listed one or a new one, never the doubted mistake's tag."
        ),
        *_kept_lines(_undoubted(notes, doubts)),
        "- The rule card and the theme are not yours to change: mend the notes alone.",
        "- Your reply is the whole notes, every field. A new tag of these notes keeps its family, as above.",
    ]
    lines += _feedback_lines(feedback, previous, "draft of the revised notes", "write the revised notes again")
    return "\n".join(lines)


def _theme_lines(content: Content, theme_id: str) -> list[str]:
    """The live theme ``theme_id`` as the drafter sees it. Raises KeyError for a theme that is not live."""
    info = _live(content, theme_id)
    theme, card = info.theme, info.rule_card_ru
    prerequisites = [content.themes[p] for p in theme.prerequisites]
    return [
        "Write the writer notes for this theme.",
        "",
        f"Theme: {info.title_en}",
        f"Russian title: {info.title_ru}",
        f"Level: {theme.level.label}",
        "",
        "Themes the learner has passed before this one:" if prerequisites else "Themes passed before this one: none.",
        *(f"- {p.title_en} ({p.theme.level.label})" for p in prerequisites),
        "",
        "Rule card, as the learner reads it (in Russian; asterisks mark the form being taught):",
        f"Summary: {card.summary}",
        *([f"Pattern: {card.pattern}"] if card.pattern is not None else []),
        "Examples:",
        *(f"- {example}" for example in card.examples),
        *([f"Trap: {card.trap}"] if card.trap is not None else []),
        "",
        "Tags this theme may use, with the family of each and the theme that owns it:",
        *tag_lines(content, theme_id),
        "",
        "Families of mistakes (a new tag takes one of these, written as here):",
        *(f"- {family}" for family in sorted(set(content.tmap.families.values()))),
    ]


def _feedback_lines(feedback: Sequence[str], previous: NotesDraft | None, drafted: str, again: str) -> list[str]:
    """The problems in ``feedback`` under their heading, after ``previous``, the draft they were found in, when it
    came back; nothing without problems. ``drafted`` names that draft after "the previous", and ``again`` says what to
    write without them."""
    if not feedback:
        return []
    if previous is None:
        lines = ["", f"Problems found in the previous {drafted}; {again} without any of them:"]
    else:
        lines = [
            "",
            f"The previous {drafted}:",
            previous.model_dump_json(),
            (
                "Problems found in it, in which mistakes and entries are numbered from 1 in their list, in the order"
                f" above; {again} without any of them:"
            ),
        ]
    return lines + [f"- {fault}" for fault in feedback]


def tag_lines(content: Content, theme_id: str, new_tags: Mapping[str, str] = MappingProxyType({})) -> list[str]:
    """One line for each tag the theme ``theme_id`` may use, in map order: the tag with its family and the theme that
    owns it, and the mistake it names when that theme's notes say it; then one for each of ``new_tags`` (tag ->
    family), the tags the theme's notes bring into the map that ``content`` does not hold yet, each listed as the
    theme's own and marked new. The drafter and the auditor both see these lines. Raises KeyError for a theme the
    content does not hold."""
    listed = [_tag_line(content, theme_id, tag, family) for tag, family in usable_tags(content, theme_id).items()]
    return listed + [_tag_line(content, theme_id, tag, family, new=True) for tag, family in new_tags.items()]


def holding(content: Content, theme_id: str, notes: WriterNotes) -> Content:
    """``content`` with ``notes`` on the theme ``theme_id``, as storing them would leave it, but for their new tags.
    Raises KeyError for a theme the content does not hold."""
    return replace(content, themes={**content.themes, theme_id: replace(content.themes[theme_id], notes=notes)})


def doubted_tags(notes: WriterNotes, doubts: Sequence[Doubt]) -> frozenset[str]:
    """The tags of the mistakes of ``notes`` that one of ``doubts`` is about. A doubt is about a mistake when the text
    of its where before the first colon, without the spaces and quotes around it, is that mistake's tag in any letter
    case; nothing else makes it one, not a tag its why names."""
    tags = _tags(notes)
    return frozenset(tags[subject] for doubt in doubts if (subject := _subject(doubt)) in tags)


def mendable(notes: WriterNotes, doubts: Sequence[Doubt]) -> tuple[Doubt, ...]:
    """The doubts of ``doubts`` a revision of ``notes`` can act on, in their order: those about a mistake of the notes
    (see ``doubted_tags``), and those about the field type, tests, contrast or both_fine, whose name is read as a tag
    is, with "-" and "_" alike. Not those about the rule card or the theme as a whole, which belong to the map, nor
    any other."""
    tags = _tags(notes)
    return tuple(doubt for doubt in doubts if _subject(doubt) in tags or _field(doubt))


def unread(notes: WriterNotes, doubts: Sequence[Doubt]) -> tuple[Doubt, ...]:
    """The doubts of ``doubts`` whose where names nothing a doubt about ``notes`` may be about, in their order: no
    mistake of the notes and no field of them (see ``mendable``), and neither the rule card nor the theme. Nothing acts
    on such a doubt."""
    read = {*mendable(notes, doubts), *(doubt for doubt in doubts if _subject(doubt) in _ELSEWHERE)}
    return tuple(doubt for doubt in doubts if doubt not in read)


def draft_faults(content: Content, theme_id: str, draft: NotesDraft) -> list[str]:
    """What is wrong with ``draft`` as notes of the live theme ``theme_id``, one line each, in words the drafter can
    act on; empty when ``set_notes`` would take the draft's notes and new tags, no text in it is empty and no English
    text holds a long dash. Raises KeyError for a theme that is not a live theme of the content."""
    _live(content, theme_id)
    usable = usable_tags(content, theme_id)
    families = set(content.tmap.families.values())
    faults: list[str] = []
    fewest, most = MISTAKES
    if not fewest <= len(draft.mistakes) <= most:
        faults.append(f"the notes hold {len(draft.mistakes)} mistakes; they must hold {fewest} to {most}")
    faults += [
        f"the tag {tag!r} is on {count} mistakes; each mistake needs a tag of its own"
        for tag, count in Counter(mistake.tag for mistake in draft.mistakes).items()
        if count > 1
    ]
    faults += _text_faults("tests", draft.tests, english=True)
    for number, mistake in enumerate(draft.mistakes, 1):
        where = f"mistake {number} ({mistake.tag!r})"
        faults += [f"{where}: {fault}" for fault in _tag_faults(content, usable, families, mistake)]
        faults += _text_faults(f"{where}: what_ru", mistake.what_ru, english=False)
        faults += _text_faults(f"{where}: what_en", mistake.what_en, english=True)
        faults += _text_faults(f"{where}: wrong", mistake.wrong, english=True)
        faults += _text_faults(f"{where}: right", mistake.right, english=True)
        if mistake.from_russian is not None:
            faults += _text_faults(f"{where}: from_russian", mistake.from_russian, english=False)
    faults += [
        f"the tag {tag!r} is on {count} contrast entries; each entry needs the tag of a mistake of its own"
        for tag, count in Counter(entry.tag for entry in draft.contrast).items()
        if count > 1
    ]
    tags = {mistake.tag for mistake in draft.mistakes}
    for number, entry in enumerate(draft.contrast, 1):
        where = f"contrast entry {number}"
        if entry.tag not in tags:
            faults.append(
                f"{where}: the tag {entry.tag!r} is on none of the mistakes; give the tag of the mistake that puts this"
                " form where the theme's form is needed, add that mistake when it is a real, common one, or else leave"
                " the form out"
            )
        faults += _text_faults(f"{where}: form", entry.form, english=True)
    for number, variant in enumerate(draft.both_fine, 1):
        faults += _text_faults(f"both_fine entry {number}", variant, english=True)
    return faults


async def draft_notes(ai: Ai, content: Content, theme_id: str) -> tuple[WriterNotes, dict[str, str]]:
    """The AI's notes for the live theme ``theme_id``, and the new tags they bring into the map (tag -> family). A
    draft with faults, or a refusal, is followed by one more draft told what was wrong, and shown the faulty draft;
    ``DraftError`` when that one is faulty too. Any other ``AiError`` passes through. Raises KeyError for a theme that
    is not live, before any call."""

    def prompt(faults: Sequence[str], previous: NotesDraft | None) -> str:
        return draft_prompt(content, theme_id, faults, previous)

    return await _drafted(ai, content, theme_id, prompt, lambda _draft: [], "drafted")


async def revise_notes(
    ai: Ai,
    content: Content,
    theme_id: str,
    notes: WriterNotes,
    new_tags: Mapping[str, str],
    doubts: Sequence[Doubt],
) -> tuple[WriterNotes, dict[str, str]]:
    """``notes``, the notes of the live theme ``theme_id``, revised by the AI from ``doubts``, the audit's doubts about
    them (see ``revise_prompt``), and the new tags the revised notes bring into the map (tag -> family); ``new_tags``
    are those of ``notes``, which ``content`` does not hold yet. A revised draft is checked as a first draft is, and must
    keep every mistake of ``notes`` that no doubt is about (``doubted_tags``) under its tag; a faulty one, or a refusal,
    is followed by one more draft told what was wrong, and shown the faulty draft; ``DraftError`` when that one is
    faulty too. Any other ``AiError`` passes through. Raises KeyError for a theme that is not live, before any call."""
    kept = _undoubted(notes, doubts)

    def prompt(faults: Sequence[str], previous: NotesDraft | None) -> str:
        return revise_prompt(content, theme_id, notes, new_tags, doubts, faults, previous)

    return await _drafted(ai, content, theme_id, prompt, lambda draft: _kept_faults(kept, draft), "revised")


async def _drafted(
    ai: Ai,
    content: Content,
    theme_id: str,
    prompt: Callable[[Sequence[str], NotesDraft | None], str],
    more_faults: Callable[[NotesDraft], list[str]],
    done: str,
) -> tuple[WriterNotes, dict[str, str]]:
    """The notes of the first draft without faults, within ``DRAFT_ATTEMPTS``, and their new tags. Each draft is asked
    for with ``prompt(faults, previous)``, the faults of the draft before it and that draft (None after a refusal), and
    checked by ``draft_faults`` and ``more_faults``. ``done`` says what was done to the notes, in the ``DraftError``."""
    faults: list[str] = []
    previous: NotesDraft | None = None
    for _attempt in range(DRAFT_ATTEMPTS):
        asked = prompt(faults, previous)
        try:
            reply = await ai.ask(Step.DRAFT, DRAFT_INSTRUCTIONS, asked, NotesDraft)
        except AiRefused as refused:
            faults, previous = [f"no usable notes came back ({refused})"], None
            continue
        draft = previous = reply.parsed
        faults = draft_faults(content, theme_id, draft) + more_faults(draft)
        if not faults:
            return _notes(draft), {m.tag: m.family for m in draft.mistakes if m.family is not None}
    raise DraftError(
        f"the notes of theme {theme_id!r} were {done} {DRAFT_ATTEMPTS} times, and the last attempt failed: "
        + "; ".join(faults)
    )


def _undoubted(notes: WriterNotes, doubts: Sequence[Doubt]) -> list[str]:
    """The tags of the mistakes of ``notes`` that none of ``doubts`` is about, in the notes' order."""
    doubted = doubted_tags(notes, doubts)
    return [mistake.tag for mistake in notes.mistakes if mistake.tag not in doubted]


def _kept_faults(kept: Sequence[str], draft: NotesDraft) -> list[str]:
    """A fault for each tag of ``kept``, the tags of the mistakes no doubt is about, that no mistake of ``draft``
    carries."""
    tags = {mistake.tag for mistake in draft.mistakes}
    return [
        f"the notes no longer hold a mistake tagged {tag!r}; no doubt is about that mistake, so keep it exactly as it"
        " was, under that tag"
        for tag in kept
        if tag not in tags
    ]


def _live(content: Content, theme_id: str) -> ThemeInfo:
    if theme_id not in content.tmap.themes:
        raise KeyError(theme_id)
    return content.themes[theme_id]


def _tag_line(content: Content, theme_id: str, tag: str, family: str, *, new: bool = False) -> str:
    """The tag with its family and its owner, and the mistake it names when the owner's notes say it. A ``new`` tag,
    one the theme's notes bring into the map, is owned by the theme and said to be new."""
    owner = theme_id if new else content.tmap.owner(tag)
    if owner is None:  # not for a usable tag: every one is owned by a live theme
        return f"- {tag} (family: {family})"
    info = content.themes[owner]
    whose = "this theme's own tag" if owner == theme_id else f'owned by "{info.title_en}" ({info.theme.level.label})'
    if new:
        whose += ", new in these notes"
    named = next((m.what_en for m in info.notes.mistakes if m.tag == tag), None) if info.notes is not None else None
    return f"- {tag} (family: {family}), {whose}" + (f": {named}" if named is not None else "")


def _subject(doubt: Doubt) -> str:
    """What ``doubt`` is about: the text of its where before the first colon, without the spaces and quotes around
    it, in lower case."""
    return doubt.where.split(":", 1)[0].strip(_AROUND).lower()


def _field(doubt: Doubt) -> bool:
    """Whether ``doubt`` is about a field of the notes, named with "-" or "_" alike."""
    return _subject(doubt).replace("-", "_") in _FIELDS


def _tags(notes: WriterNotes) -> dict[str, str]:
    """The tag of each mistake of ``notes``, under the lower case ``_subject`` compares it in."""
    return {mistake.tag.lower(): mistake.tag for mistake in notes.mistakes}


def _doubt_lines(doubt: Doubt) -> list[str]:
    return [f"- item: {doubt.item}", f"  where: {doubt.where}", f"  why: {doubt.why}"]


def _kept_lines(kept: Sequence[str]) -> list[str]:
    """The reviser's rule for the mistakes on ``kept``, the tags no doubt is about; nothing when every one is."""
    if not kept:
        return []
    rule = (
        f"- Leave every mistake that no doubt is about exactly as it is, its texts and its tag: {', '.join(kept)}. A"
        " reply without one of these tags on a mistake is sent back."
    )
    return [rule]


def _as_draft(notes: WriterNotes, new_tags: Mapping[str, str]) -> NotesDraft:
    """``notes`` in the shape of the drafter's reply: each of ``new_tags`` with its family, every other tag with
    none."""
    return NotesDraft(
        type=notes.type,
        tests=notes.tests,
        mistakes=[
            MistakeDraft(
                tag=m.tag,
                family=new_tags.get(m.tag),
                what_ru=m.what_ru,
                what_en=m.what_en,
                wrong=m.wrong,
                right=m.right,
                from_russian=m.from_russian,
            )
            for m in notes.mistakes
        ],
        contrast=[ContrastDraft(form=entry.form, tag=entry.tag) for entry in notes.contrast],
        both_fine=list(notes.both_fine),
    )


def _tag_faults(content: Content, usable: dict[str, str], families: set[str], mistake: MistakeDraft) -> list[str]:
    """What ``set_notes`` would refuse in the mistake's tag and family: a listed tag is taken with no family; any
    other tag of the map, not at all; a new tag, when it is well named and its family is one of the map's."""
    tag, family = mistake.tag, mistake.family
    if tag in usable:
        if family is None:
            return []
        return [f"the tag is a listed tag, so family must be null (the tag keeps its family {usable[tag]!r})"]
    if tag in content.tmap.families:  # a tag of the map that this theme may not use
        owner = content.tmap.owner(tag)
        if owner is None:
            return ["the tag belongs to a theme no longer taught, so it may not be used: give the mistake a new tag"]
        info = content.themes[owner]
        whose = f'the theme "{info.title_en}" ({info.theme.level.label})'
        higher = (
            f"the tag belongs to {whose}, above this theme's level, so it may not be used here: leave the mistake out"
            " if that theme teaches it, or else give it a new tag"
        )
        return [higher]
    if family is None:
        unknown = (
            "the tag is not a listed tag and has no family: use a listed tag exactly as written, or give a new tag one"
            " of the listed families"
        )
        return [unknown]
    faults = []
    if not TAG_NAME.fullmatch(tag) or len(tag) > MAX_TAG_CHARS:
        faults.append(
            f"a new tag must be lowercase words of letters and digits joined by hyphens, at most {MAX_TAG_CHARS}"
            " characters"
        )
    if family not in families:
        faults.append(f"the new tag has the family {family!r}, which is not one of the listed families")
    return faults


def _text_faults(where: str, text: str, *, english: bool) -> list[str]:
    if not text.strip():
        return [f"{where} is empty"]
    if english and any(dash in text for dash in _LONG_DASHES):
        dashes = " or ".join(f'"{dash}"' for dash in _LONG_DASHES)
        return [f"{where} holds a long dash ({dashes}), which English text must not hold: use {_DASH_INSTEAD} instead"]
    return []


def _notes(draft: NotesDraft) -> WriterNotes:
    return WriterNotes(
        draft.type,
        draft.tests,
        tuple(Mistake(m.tag, m.what_ru, m.what_en, m.wrong, m.right, m.from_russian) for m in draft.mistakes),
        tuple(Contrast(entry.form, entry.tag) for entry in draft.contrast),
        tuple(draft.both_fine),
    )
