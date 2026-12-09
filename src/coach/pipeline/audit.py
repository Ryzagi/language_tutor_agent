"""The second step of the pipeline: a checker model audits a theme's writer notes and its rule card against a fixed
checklist and lists what it doubts. The doubts are acted on: the notes are revised from them, and a mistake still
doubted after that is left out (``settle_notes``); the doubts that stand are kept for the record. What comes out can be
stored by ``set_doubts`` as it is."""

from collections.abc import Mapping
from types import MappingProxyType

from pydantic import BaseModel

from coach.ai.api import Ai, Step
from coach.content.model import Content, Doubt, Mistake, WriterNotes
from coach.pipeline.notes import holding, tag_lines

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
            "Can 15 to 20 answers cover the theme: is it narrow enough that a learner can master it in 15 to 20"
            " answers, with the notes and the rule card kept to one point, the one the title names, rather than spread"
            " over several forms or uses?"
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
        "together",
        (
            "Can the mistakes share a sentence: can any two of them (up to A2) or any three (from B1) be the wrong"
            " options of one exercise, each wrong for its own reason alone? Name a mistake that arises only with a"
            " subject or a word that another mistake rules out."
        ),
    ),
    (
        "owner",
        (
            "Does a tag of an easier theme, listed in the prompt, name this very mistake, so that the mistake should"
            " carry that tag and not one of this theme's own?"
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
doubt. Your doubts are acted on: the notes are revised where a doubt points and audited again, and a mistake you still \
doubt in the end is left out of them. The doubts that stand are kept for the record, for the course's owner to read.

The prompt gives the checklist, then the theme: its English and Russian titles, its level, its rule card (the short \
rule the learner reads, in Russian), every tag it may use and its writer notes.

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
  - tag: the mistake's tag, one of the tags listed in the prompt (see "Tags" below).
  - what_ru and what_en: the mistake in one line, in Russian and in English.
  - wrong: an English sentence that makes this mistake and no other.
  - right: the same sentence corrected, changed only where the mistake is.
  - from_russian: what in Russian leads to the mistake, in Russian; none when the mistake is not carried over from \
Russian.
- contrast: the forms this theme is most often confused with, each with the tag of the mistake in the notes that \
puts this form where the theme's form is needed. An exercise that sets the theme against the form offers the form as \
that mistake's wrong option.
- both_fine: variants that are correct in American or British English, or in both; no exercise uses them as a wrong \
option.

## Tags

- A tag names one specific mistake and is owned by one theme. The prompt lists every tag this theme may use: its own \
tags and the tags owned by the other themes of its level or below, each with its family, the theme that owns it and, \
when that theme's notes say it, the mistake it names. In the checklist, an easier theme is any of these other themes.
- The notes were written by these rules. When a mistake is the very mistake that a listed tag of another theme names, \
as it shows in this theme's sentences, the mistake carries that tag. When no listed tag of another theme names the \
mistake, it carries a tag of this theme's own, even when an easier theme teaches the form the mistake gets wrong: that \
is right, and not a doubt. A tag is never reused for a mistake that only shares its family with it.
- An owner doubt is about a mistake that carries one of this theme's own tags while a listed tag of another theme \
names this very mistake; its why names that tag. Sharing a family or a form with another theme's tag is not enough.
- For tag-fit, judge a tag by its name and, for another theme's tag, against the mistake the list says it names, when \
it says one. A contrast entry whose tag is on a mistake that does not put its form where the theme's form is needed \
is a tag-fit doubt too.

## How to audit

- Take the checklist question by question, and for each question look at every part of the notes and the rule card \
it concerns.
- American and British English are equals: a form that is correct in either of them, in speech or in writing, is \
correct.
- A doubt is a concrete reason to think that something is wrong: a statement you believe is false, an example you \
believe is incorrect or unnatural, a tag that names another mistake. Your doubts are acted on as they stand, with no \
one to weigh them first, so raise a doubt when you believe the point is wrong, not when you are merely unsure of it: \
a doubt you are unsure of is acted on as if you were sure, and can cost the notes a sound mistake. But a fault you \
believe is there is always named, since one you let pass reaches every exercise of the theme. A different way of \
saying the same thing, a matter of style or a change you would merely prefer is not a doubt.
- Report each problem once, under the question it answers best.
- Notes in which nothing is doubtful are a normal result, and for them the right answer is an empty list. Do not \
search for something to report: each doubt costs a revision of the notes, and an invented one hides the real ones.

## The reply

doubts: your doubts; an empty list when you doubt nothing. Each doubt has:
- item: the id of the checklist question it answers, written exactly as in the checklist, one of: \
{", ".join(item for item, _question in CHECKLIST)}. Use {OTHER} only for a clear fault that none of these questions \
covers.
- where: what the doubt is about: a mistake's tag exactly as written, followed by a colon and the field when the \
doubt concerns one field of it (for example much-for-many: wrong); one of the fields type, tests, contrast or \
both_fine; rule card, followed by a colon and the part (summary, pattern, examples or trap) when the doubt concerns \
one part of it; or theme, when it concerns the theme as a whole. For a together doubt, it is the tag of the mistake \
that cannot share a sentence with the others.
- why: in English, one to three sentences: what is wrong and why, quoting the words in question, and what would be \
right when you know it.

Plain text only: no Markdown in any field.
"""


def audit_prompt(
    content: Content, theme_id: str, notes: WriterNotes, new_tags: Mapping[str, str] = MappingProxyType({})
) -> str:
    """What the auditor is told: the checklist, then the theme ``theme_id`` with its rule card, the tags it may use as
    the drafter saw them, and ``notes``, the notes under audit. ``content`` holds these notes or not: ``new_tags``
    (tag -> family) are the tags they bring into the map that ``content`` does not hold yet, each listed as the theme's
    own and marked new, and the theme's own tags are listed with the mistakes these notes name by them. Raises KeyError
    for a theme the content does not hold."""
    info = content.themes[theme_id]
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
        (
            "Tags this theme may use, with the family of each, the theme that owns it and, when that theme's notes say"
            " it, the mistake it names:"
        ),
        *tag_lines(holding(content, theme_id, notes), theme_id, new_tags),
        "",
        "Writer notes:",
        f"type: {notes.type}",
        f"tests: {notes.tests}",
        "mistakes:",
        *(line for number, mistake in enumerate(notes.mistakes, 1) for line in _mistake_lines(number, mistake)),
        *_entry_lines("contrast", tuple(f"{entry.form} (tag: {entry.tag})" for entry in notes.contrast)),
        *_entry_lines("both_fine", notes.both_fine),
    ]
    return "\n".join(lines)


async def audit_notes(
    ai: Ai, content: Content, theme_id: str, notes: WriterNotes, new_tags: Mapping[str, str] = MappingProxyType({})
) -> tuple[Doubt, ...]:
    """The checker model's doubts about ``notes``, the writer notes of the theme ``theme_id``, in the order it gave
    them; empty when it doubts nothing. ``content`` and ``new_tags`` are as ``audit_prompt`` takes them. A doubt under
    an item the checklist does not hold is kept under ``OTHER``. Errors from the AI pass through, a refusal too: an
    audit that gave no answer is not one that found nothing. Raises KeyError for a theme the content does not hold,
    before any call."""
    prompt = audit_prompt(content, theme_id, notes, new_tags)
    reply = await ai.ask(Step.AUDIT, AUDIT_INSTRUCTIONS, prompt, AuditReply)
    return tuple(Doubt(_item(draft.item), draft.where, draft.why) for draft in reply.parsed.doubts)


def _item(named: str) -> str:
    """The checklist item a reply names, upper or lower case and "_" or "-" alike; ``OTHER`` for any other name."""
    item = named.lower().replace("_", "-")
    return item if item in _ITEMS else OTHER


def _mistake_lines(number: int, mistake: Mistake) -> list[str]:
    reason = mistake.from_russian if mistake.from_russian is not None else "none (not carried over from Russian)"
    return [
        f"{number}. tag: {mistake.tag}",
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
