"""A theme's notes are settled before exercises are written from them, with no human step: the audit's doubts are
mended by a revision of the notes, which is audited in turn, at most ``REVISIONS`` times, and a mistake the audit
still doubts is then left out. Nothing here touches the database: ``settle_notes`` is given the content as it stands
and returns what to store."""

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from coach.ai.api import Ai, AiRefused
from coach.content.model import Content, Doubt, WriterNotes
from coach.pipeline.audit import OTHER, audit_notes
from coach.pipeline.notes import DraftError, doubted_tags, mendable, revise_notes, unread
from coach.store.notes import MISTAKES

log = logging.getLogger(__name__)

REVISIONS = 2  # (default) at most two revisions after the first audit
AUDIT_REFUSED = Doubt(  # stored in place of the audit's doubts when the auditor refuses: the audit informs, never gates
    OTHER,
    "audit",
    "The auditor refused to answer, so these notes were not audited. Read them yourself before you rely on them.",
)
UNSETTLED = Doubt(  # stored with the audit's doubts when too few mistakes are left that the audit does not doubt
    OTHER,
    "notes",
    (
        f"The audit still doubts so many of these mistakes that fewer than {MISTAKES[0]} would be left without them,"
        " so the notes were kept whole and no exercise is written from them."
    ),
)


@dataclass(frozen=True)
class Settled:
    """What settling a theme's notes came to, to be stored as it is."""

    notes: WriterNotes
    new_tags: dict[str, str]  # the tags the notes bring into the map (tag -> family)
    doubts: tuple[Doubt, ...]  # to store: the last audit's doubts, and UNSETTLED when the notes are not usable
    dropped: tuple[str, ...]  # the tags of mistakes left out because a doubt about them stood
    revisions: int
    usable: bool  # False: exercises are not written from these notes


async def settle_notes(
    ai: Ai,
    content: Content,
    theme_id: str,
    notes: WriterNotes,
    new_tags: Mapping[str, str],
    doubts: Sequence[Doubt] | None = None,
) -> Settled:
    """Settle ``notes``, the notes of the live theme ``theme_id``, which bring ``new_tags`` (tag -> family) into the
    map; ``content`` is the content as it stands, holding neither those tags nor, it may be, these notes.

    1. The notes are audited (``audit_notes``), unless ``doubts`` are given: the doubts stored with them, which save
       that first audit.
    2. While a revision can act on a doubt (``mendable``) and fewer than ``REVISIONS`` revisions were made, the notes
       are revised (``revise_notes``) and the revision audited. A revision that cannot be had (``DraftError``) ends
       this, leaving the notes and doubts as they were before it.
    3. Every mistake a doubt is then about (``doubted_tags``) is left out, with the contrast entries on its tag and its
       new tag, when at least ``MISTAKES[0]`` mistakes remain. Otherwise nothing is left out, ``UNSETTLED`` joins the
       doubts, and the notes are not usable.

    An auditor that refuses, at any audit, ends the settling: the notes stand as they are, with ``AUDIT_REFUSED`` alone
    for doubts, and are usable. ``BudgetReached`` and every other ``AiError`` pass through, and nothing is returned.
    Raises KeyError for a theme that is not live, before any call.

    A doubt whose where names nothing (``unread``) is acted on by no step. However the settling ends, one warning then
    lists the where of every such doubt, given or audited, in the order they came: their where alone."""
    if theme_id not in content.tmap.themes:  # a retired theme's notes are not revised, so not audited either
        raise KeyError(theme_id)
    tags = dict(new_tags)
    revisions = 0
    ignored: list[Doubt] = []
    try:
        found = tuple(doubts) if doubts is not None else await audit_notes(ai, content, theme_id, notes, tags)
        ignored += unread(notes, found)
        while mendable(notes, found) and revisions < REVISIONS:
            try:
                notes, tags = await revise_notes(ai, content, theme_id, notes, tags, found)
            except DraftError as error:
                log.warning(
                    "theme %s: the notes could not be revised, so they stand as last audited: %s", theme_id, error
                )
                break
            revisions += 1
            found = await audit_notes(ai, content, theme_id, notes, tags)
            ignored += unread(notes, found)
    except AiRefused:  # the auditor's: a refused revision counts as a faulty draft and ends in DraftError
        return Settled(notes, tags, (AUDIT_REFUSED,), (), revisions, True)
    finally:
        if ignored:
            log.warning(
                "theme %s: doubts not acted on, as their where names no mistake, no field, nor the rule card or the"
                " theme: %s",
                theme_id,
                "; ".join(repr(doubt.where) for doubt in ignored),
            )
    return _left_out(notes, tags, found, revisions)


def _left_out(notes: WriterNotes, new_tags: dict[str, str], doubts: tuple[Doubt, ...], revisions: int) -> Settled:
    """Step 3 of ``settle_notes``: the notes without the mistakes ``doubts`` are about, or kept whole and unusable when
    too few mistakes would be left."""
    doubted = doubted_tags(notes, doubts)
    kept = tuple(mistake for mistake in notes.mistakes if mistake.tag not in doubted)
    if len(kept) < MISTAKES[0]:
        return Settled(notes, new_tags, (*doubts, UNSETTLED), (), revisions, False)
    left = replace(notes, mistakes=kept, contrast=tuple(entry for entry in notes.contrast if entry.tag not in doubted))
    dropped = tuple(mistake.tag for mistake in notes.mistakes if mistake.tag in doubted)
    remaining = {tag: family for tag, family in new_tags.items() if tag not in doubted}
    return Settled(left, remaining, doubts, dropped, revisions, True)
