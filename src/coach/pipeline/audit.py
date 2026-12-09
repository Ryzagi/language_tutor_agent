"""The second step of the pipeline: a checker model audits a theme's writer notes and its rule card against a fixed
checklist and lists what it doubts, so that the owner's review starts from the doubtful items. What comes out can be
stored by ``set_doubts`` as it is."""

from pydantic import BaseModel

from coach.ai.api import Ai, Step
from coach.content.model import Doubt, Mistake, ThemeInfo, WriterNotes

CHECKLIST: tuple[tuple[str, str], ...] = (  # (item id, the question): the audit's fixed checklist
    (
        "level",
        (
            "Is everything in the notes and the rule card at the theme's level or below: the grammar and the words of"
            " every English example, and every form the notes or the card name?"
        ),
    ),
    (
        "narrow",
        (
            "Can 15 to 20 answers cover the theme: do the notes and the rule card keep to one narrow point, the one the"
            " title names, rather than spreading over several forms or uses?"
        ),
    ),
    (
        "mistake-real",
        (
            "Is each mistake one that Russian speakers really make on this theme at this level, and is its wrong"
            " example wrong in both American and British English, not merely informal or less usual?"
        ),
    ),
    ("right-right", "Is each corrected example (right) correct and natural English?"),
    (
        "tag-fit",
        (
            "Does each mistake's tag name that mistake and not another: do the tag, what_en, what_ru and the wrong"
            " example all describe one and the same mistake?"
        ),
    ),
    (
        "owner",
        (
            "Does a mistake belong to an easier theme whose tag it should carry: is a mistake that carries this theme's"
            " own tag really a mistake on a form an easier theme teaches, so that a learner who makes it should be sent"
            " back to that theme?"
        ),
    ),
    (
        "both-fine",
        (
            "Is a form that is correct in American or British English listed as a mistake: is any wrong example, or"
            " any form a mistake calls wrong, correct in either of them, in speech or in writing?"
        ),
    ),
    (
        "card",
        (
            "Does the rule card agree with the notes, and is its trap a real one: does the card state the same rule as"
            " the notes, do its examples use the form correctly, and, when it names a trap, is that a mistake Russian"
            " speakers really make here, and is it among the notes' mistakes?"
        ),
    ),
    (
        "russian",
        (
            'Is each "carried over from Russian" reason accurate: is what each from_russian says about Russian true,'
            " does it explain the mistake it is given for, and is a mistake left without one only when it does not"
            " come from Russian?"
        ),
    ),
)
OTHER = "other"  # the item of a doubt the checklist does not hold
_ITEMS = frozenset(item for item, _question in CHECKLIST)


class DoubtDraft(BaseModel):
    item: str
    where: str
    why: str


class AuditReply(BaseModel):
    doubts: list[DoubtDraft]


AUDIT_INSTRUCTIONS = f"""\
You are an experienced teacher of English to Russian speakers, asked for a second opinion. You know which mistakes \
Russian speakers really make in English at each CEFR level and why they make them, and you know where American and \
British English differ.

An English course that a Telegram bot teaches to Russian-speaking learners, from A0 (the very first steps) to C2, is \
written with AI. For each theme of the course, another model has written the writer notes from which the theme's \
exercises are written. You audit one theme's notes and its rule card against a fixed checklist, and list what you \
doubt. The course's owner reads your list before he reviews the theme himself. He is not a professional teacher: your \
doubts show him where to look, so that his time goes to what may be wrong.

The prompt gives the checklist, then the theme: its English and Russian titles, its level, its rule card (the short \
rule the learner reads, in Russian) and its writer notes.

## What the notes are for

A writer writes multiple-choice exercises on the theme from the notes: a short English sentence with a gap, or a \
short question, with one right option and two or three wrong options. Every wrong option is one of the notes' \
mistakes and carries that mistake's tag. After answering, the learner reads why the right option is right and, under \
each wrong option, the rule it breaks, with the reason from Russian when the mistake is carried over from Russian. A \
learner who keeps choosing options tagged with another theme's tag is sent back to review that theme. A fault in the \
notes therefore reaches every exercise of the theme: a wrong example that is in fact correct English gives exercises \
two right answers, a wrong rule teaches the learner something false, and a wrong tag sends him to the wrong theme.

## The notes

- type: the kind of theme: grammar, collocations, usage, word_formation or set_phrases.
- tests: what exactly an exercise on this theme tests.
- mistakes: the mistakes Russian speakers make on this theme, the most frequent first. Each has:
  - tag: the name of one specific mistake. Each tag is owned by one theme; the prompt says whether it is this \
theme's own tag or one owned by another theme at this level or below. You see this theme only, so judge a tag by its \
name and by the mistake it is on.
  - what_ru and what_en: the mistake in one line, in Russian and in English.
  - wrong: an English sentence that makes this mistake and no other.
  - right: the same sentence corrected, changed only where the mistake is.
  - from_russian: what in Russian leads to the mistake, in Russian; none when the mistake is not carried over from \
Russian.
- contrast: the forms this theme is most often confused with.
- both_fine: variants that are correct in American or British English, or in both; no exercise uses them as a wrong \
option.

## How to audit

- Take the checklist question by question, and for each question look at every part of the notes and the rule card \
it concerns.
- American and British English are equals: a form that is correct in either of them, in speech or in writing, is \
correct.
- A doubt is a concrete reason to think that something is wrong: a statement you believe is false, an example you \
believe is incorrect or unnatural, a tag that names another mistake. It need not be a certainty, since the owner \
checks every doubt; when you are unsure, say so in why. A different way of saying the same thing, a matter of style \
or a change you would merely prefer is not a doubt.
- Report each problem once, under the question it answers best.
- Notes in which nothing is doubtful are a normal result, and for them the right answer is an empty list. Do not \
search for something to report: each doubt costs the owner time, and an invented one hides the real ones.

## The reply

doubts: your doubts; an empty list when you doubt nothing. Each doubt has:
- item: the id of the checklist question it answers, written exactly as in the checklist, one of: \
{", ".join(item for item, _question in CHECKLIST)}. Use {OTHER} only for a clear fault that none of these questions \
covers.
- where: what the doubt is about: a mistake's tag exactly as written, followed by a colon and the field when the \
doubt concerns one field of it (for example much-for-many: wrong); one of the fields type, tests, contrast or \
both_fine; rule card, followed by a colon and the part (summary, pattern, examples or trap) when the doubt concerns \
one part of it; or theme, when it concerns the theme as a whole.
- why: in English, one to three sentences: what is wrong and why, quoting the words in question, and what would be \
right when you know it.

Plain text only: no Markdown in any field.
"""


def audit_prompt(info: ThemeInfo, notes: WriterNotes) -> str:
    """What the auditor is told: the checklist, then the theme ``info`` with its rule card and ``notes``, the notes
    under audit. ``info`` is the theme as stored with these notes, so that its own tags include any the notes brought
    into the map."""
    theme, card = info.theme, info.rule_card_ru
    lines = [
        "Audit the writer notes and the rule card of this theme against this checklist:",
        *(f"- {item}: {question}" for item, question in CHECKLIST),
        "",
        f"Theme: {info.title_en}",
        f"Russian title: {info.title_ru}",
        f"Level: {theme.level.label}",
        "",
        "Rule card, as the learner reads it (in Russian; asterisks mark the form being taught):",
        f"Summary: {card.summary}",
        f"Pattern: {card.pattern if card.pattern is not None else 'none'}",
        "Examples:",
        *(f"- {example}" for example in card.examples),
        f"Trap: {card.trap if card.trap is not None else 'none'}",
        "",
        "Writer notes:",
        f"type: {notes.type}",
        f"tests: {notes.tests}",
        "mistakes:",
        *(line for n, mistake in enumerate(notes.mistakes, 1) for line in _mistake_lines(n, mistake, theme.tags)),
        *_entry_lines("contrast", notes.contrast),
        *_entry_lines("both_fine", notes.both_fine),
    ]
    return "\n".join(lines)


async def audit_notes(ai: Ai, info: ThemeInfo, notes: WriterNotes) -> tuple[Doubt, ...]:
    """The checker model's doubts about ``notes``, the writer notes of the theme ``info``, in the order it gave them;
    empty when it doubts nothing. A doubt under an item the checklist does not hold is kept under ``OTHER``. Errors
    from the AI pass through, a refusal too: an audit that gave no answer is not one that found nothing."""
    reply = await ai.ask(Step.AUDIT, AUDIT_INSTRUCTIONS, audit_prompt(info, notes), AuditReply)
    return tuple(
        Doubt(draft.item if draft.item in _ITEMS else OTHER, draft.where, draft.why) for draft in reply.parsed.doubts
    )


def _mistake_lines(number: int, mistake: Mistake, own_tags: tuple[str, ...]) -> list[str]:
    whose = "this theme's own tag" if mistake.tag in own_tags else "owned by another theme at this level or below"
    reason = mistake.from_russian if mistake.from_russian is not None else "none (not carried over from Russian)"
    return [
        f"{number}. tag: {mistake.tag} ({whose})",
        f"   what_ru: {mistake.what_ru}",
        f"   what_en: {mistake.what_en}",
        f"   wrong: {mistake.wrong}",
        f"   right: {mistake.right}",
        f"   from_russian: {reason}",
    ]


def _entry_lines(field: str, entries: tuple[str, ...]) -> list[str]:
    if not entries:
        return [f"{field}: none"]
    return [f"{field}:", *(f"- {entry}" for entry in entries)]
