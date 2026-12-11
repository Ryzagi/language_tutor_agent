"""A theme's notes are settled before exercises are written from them: revised from the audit's doubts and audited
again, at most ``REVISIONS`` times, and a mistake the audit still doubts is then left out."""

import logging
from collections.abc import Mapping
from dataclasses import replace

import pytest

from coach.ai.api import AiError, AiOutOfQuota, AiRefused, Step
from coach.ai.meter import BudgetReached
from coach.content.model import Content, Contrast, Doubt, WriterNotes
from coach.engine.themes import build_map
from coach.pipeline import pilot
from coach.pipeline.audit import OTHER, AuditReply, DoubtDraft, audit_prompt
from coach.pipeline.notes import (
    DRAFT_ATTEMPTS,
    DRAFT_INSTRUCTIONS,
    ContrastDraft,
    DraftError,
    MistakeDraft,
    NotesDraft,
    revise_notes,
    revise_prompt,
)
from coach.pipeline.settle import (
    AUDIT_REFUSED,
    REVISIONS,
    UNSETTLED,
    Settled,
    doubted_tags,
    mendable,
    settle_notes,
)
from coach.store.notes import MISTAKES
from tests.pipeline.fake_ai import ScriptedAi
from tests.pipeline.samples import notes_for

THEME = "b1-present-perfect"  # B1; owns "ps-for-pp" (family "tense")
NEW_TAG = "pp-new-tag"  # a tag the notes bring into the map: not stored
FAMILY = "tense"
LONG_DASHES = ("—", "–")
LOGGER = "coach.pipeline.settle"


def start(content: Content) -> tuple[WriterNotes, dict[str, str]]:
    """Notes of THEME as a first draft brings them, and their new tags: three mistakes on listed tags, then one on
    NEW_TAG, which the content does not hold; a contrast entry on the first mistake and one on NEW_TAG."""
    base = notes_for(content, THEME)
    first = base.mistakes[0]
    new = replace(first, tag=NEW_TAG, what_en="The present simple for a finished action.", from_russian=None)
    contrast = (Contrast("the past simple", first.tag), Contrast("the present simple", NEW_TAG))
    return replace(base, mistakes=(*base.mistakes[:3], new), contrast=contrast), {NEW_TAG: FAMILY}


def draft_of(notes: WriterNotes, new_tags: Mapping[str, str]) -> NotesDraft:
    """``notes`` as the drafter writes them: a new tag with its family, every other tag with none."""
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


def audited(*doubts: Doubt) -> AuditReply:
    return AuditReply(doubts=[DoubtDraft(item=d.item, where=d.where, why=d.why) for d in doubts])


def changed(notes: WriterNotes, tag: str, **fields: str) -> WriterNotes:
    """``notes`` with ``fields`` of the mistake on ``tag`` changed."""
    return replace(notes, mistakes=tuple(replace(m, **fields) if m.tag == tag else m for m in notes.mistakes))


def without(notes: WriterNotes, tag: str) -> WriterNotes:
    return replace(notes, mistakes=tuple(m for m in notes.mistakes if m.tag != tag))


def steps(ai: ScriptedAi) -> list[Step]:
    return [call.step for call in ai.calls]


def warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == LOGGER and r.levelno >= logging.WARNING]


def test_a_doubt_is_about_a_mistake_when_its_where_starts_with_the_tag(content):
    notes, _new_tags = start(content)
    second, third = notes.mistakes[1].tag, notes.mistakes[2].tag
    about = [
        Doubt("right-right", f"{second}: wrong", "The corrected example is unnatural."),
        Doubt("together", NEW_TAG, "It arises only with a subject another mistake rules out."),
        Doubt("russian", f" {third} : from_russian", "Russian has this form too."),
    ]
    not_about = [
        Doubt("tag-fit", "contrast", f"The entry's tag should be {second}."),
        Doubt("card", "rule card: trap", f"The trap is the mistake {third}."),
        Doubt("narrow", "theme", f"The theme also covers {NEW_TAG}."),
        Doubt("owner", "would-in-if", "A tag the notes do not hold."),
        Doubt("level", f"{second} wrong", "No colon: the where is not the tag."),
        Doubt("level", f"{second}-more: wrong", "A longer tag that starts with the tag."),
    ]
    assert doubted_tags(notes, [*about, *not_about]) == {second, third, NEW_TAG}
    assert doubted_tags(notes, not_about) == frozenset()
    assert doubted_tags(notes, ()) == frozenset()


def test_card_and_theme_doubts_are_not_mendable_and_field_doubts_are(content):
    notes, _new_tags = start(content)
    tag = notes.mistakes[1].tag
    card, card_trap, theme = (
        Doubt("card", "rule card", "The card states another rule."),
        Doubt("card", "rule card: trap", "The trap is not among the mistakes."),
        Doubt("narrow", "theme", "The theme spreads over two forms."),
    )
    fields = [
        Doubt("narrow", "tests", "The tests name two choices."),
        Doubt("level", "type", "This is usage, not grammar."),
        Doubt("tag-fit", "contrast", "The entry is tied to the wrong mistake."),
        Doubt("both-fine", "both_fine", "The entry is not correct in British English."),
    ]
    about_a_mistake = Doubt("mistake-real", f"{tag}: wrong", "The wrong example is correct.")
    elsewhere = Doubt("owner", "would-in-if", "A tag the notes do not hold.")
    doubts = [card, *fields[:2], card_trap, about_a_mistake, theme, *fields[2:], elsewhere, AUDIT_REFUSED, UNSETTLED]
    assert mendable(notes, doubts) == (*fields[:2], about_a_mistake, *fields[2:])
    assert mendable(notes, [card, card_trap, theme, elsewhere, AUDIT_REFUSED, UNSETTLED]) == ()


def test_a_tag_in_a_where_is_read_in_any_case_and_inside_quotes(content):
    notes, _new_tags = start(content)
    first, second, third = (mistake.tag for mistake in notes.mistakes[:3])
    about = [
        Doubt("tag-fit", f"{second.capitalize()}: wrong", "Written as Much-for-many: wrong."),
        Doubt("level", f'"{third}"', "A quoted tag."),
        Doubt("russian", f"'{NEW_TAG.upper()}': from_russian", "A quoted tag in capitals, then its field."),
        Doubt("right-right", f'"{first}: right"', "The whole where quoted."),
    ]
    assert doubted_tags(notes, about) == {first, second, third, NEW_TAG}  # the tags as the notes write them
    assert mendable(notes, about) == tuple(about)
    named_nothing = [
        Doubt("together", "mistake 2", "The second mistake cannot share a sentence with the others."),
        Doubt("level", f'"{second}-more": wrong', "A longer tag that starts with the tag, quoted."),
        Doubt("owner", "'Would-In-If'", "A tag the notes do not hold, quoted."),
    ]
    assert doubted_tags(notes, named_nothing) == frozenset() and mendable(notes, named_nothing) == ()


def test_a_field_in_a_where_is_read_in_any_case_with_a_hyphen_for_its_underscore(content):
    notes, _new_tags = start(content)
    fields = [
        Doubt("both-fine", "both-fine", "The entry is not correct in British English."),
        Doubt("both-fine", "Both_Fine: entry 1", "It is correct in American English."),
        Doubt("narrow", '"TESTS"', "The tests name two choices."),
        Doubt("tag-fit", "Contrast: the past simple", "The entry is tied to the wrong mistake."),
    ]
    assert mendable(notes, fields) == tuple(fields) and doubted_tags(notes, fields) == frozenset()
    elsewhere = [
        Doubt("card", "Rule card: trap", "The trap is not among the mistakes."),
        Doubt("narrow", '"Theme"', "The theme spreads over two forms."),
        Doubt("level", "mistakes: 2", "No field has that name."),
    ]
    assert mendable(notes, elsewhere) == () and doubted_tags(notes, elsewhere) == frozenset()


async def test_one_warning_lists_the_doubts_whose_where_names_nothing(content, caplog):
    caplog.set_level(logging.WARNING, logger=LOGGER)
    notes, new_tags = start(content)
    unread = [
        Doubt("together", "mistake 2", "The second mistake cannot share a sentence with the others."),
        Doubt("owner", "would-in-if: wrong", "A tag the notes do not hold."),
    ]
    read = [
        Doubt("card", "Rule card: trap", "The trap is not among the mistakes."),
        Doubt("narrow", "THEME", "The theme spreads over two forms."),
    ]
    doubts = (unread[0], *read, unread[1])
    ai = ScriptedAi()
    ai.push(Step.AUDIT, audited(*doubts))
    assert await settle_notes(ai, content, THEME, notes, new_tags) == Settled(notes, new_tags, doubts, (), 0, True)
    [warning] = warnings(caplog)
    assert THEME in warning and all(repr(doubt.where) in warning for doubt in unread)
    assert not any(repr(doubt.where) in warning for doubt in read)
    assert not any(doubt.why in warning for doubt in doubts)  # the where alone: no prompt, no reply body

    caplog.clear()
    clean = ScriptedAi()
    clean.push(Step.AUDIT, audited(*read))
    await settle_notes(clean, content, THEME, notes, new_tags)
    assert warnings(caplog) == []


async def test_the_one_warning_covers_every_audit_of_the_settling(content, caplog):
    caplog.set_level(logging.WARNING, logger=LOGGER)
    notes, new_tags = start(content)
    first = Doubt("level", "mistake 2", "The first audit's doubt that names no mistake.")
    second = Doubt("level", "mistake 3", "The second audit's doubt that names no mistake.")
    mended = Doubt("narrow", "Tests", "The tests name two choices.")
    ai = ScriptedAi()
    ai.push(Step.AUDIT, audited(first, mended), audited(second))
    ai.push(Step.DRAFT, draft_of(notes, new_tags))
    settled = await settle_notes(ai, content, THEME, notes, new_tags)
    assert steps(ai) == [Step.AUDIT, Step.DRAFT, Step.AUDIT] and settled.doubts == (second,)
    revision = ai.calls[1].prompt  # shows the doubts a revision can act on, and no other
    assert mended.why in revision and first.why not in revision
    [warning] = warnings(caplog)
    assert repr(first.where) in warning and repr(second.where) in warning


async def test_a_mistake_doubted_in_capitals_and_quotes_is_left_out(content):
    notes, new_tags = start(content)
    doubt = Doubt("together", f'"{NEW_TAG.upper()}"', "It arises only with a subject another mistake rules out.")
    ai = ScriptedAi()
    ai.push(Step.AUDIT, *[audited(doubt)] * (REVISIONS + 1))
    ai.push(Step.DRAFT, *[draft_of(notes, new_tags)] * REVISIONS)
    settled = await settle_notes(ai, content, THEME, notes, new_tags)
    left = replace(without(notes, NEW_TAG), contrast=(notes.contrast[0],))
    assert settled == Settled(left, {}, (doubt,), (NEW_TAG,), REVISIONS, True)


async def test_notes_nobody_doubts_are_settled_with_one_audit(content):
    notes, new_tags = start(content)
    ai = ScriptedAi()
    ai.push(Step.AUDIT, audited())
    settled = await settle_notes(ai, content, THEME, notes, new_tags)
    assert settled == Settled(notes, new_tags, (), (), 0, True)
    assert steps(ai) == [Step.AUDIT]
    assert ai.calls[0].prompt == audit_prompt(content, THEME, notes, new_tags)  # its new tag is listed


async def test_a_doubted_example_is_revised_and_audited_again(content):
    notes, new_tags = start(content)
    tag = notes.mistakes[1].tag
    doubt = Doubt("mistake-real", f"{tag}: wrong", "'She go there' is heard in some dialects, so it is not wrong.")
    revised = changed(notes, tag, wrong="She goed there yesterday.")
    ai = ScriptedAi()
    ai.push(Step.AUDIT, audited(doubt), audited())
    ai.push(Step.DRAFT, draft_of(revised, new_tags))
    settled = await settle_notes(ai, content, THEME, notes, new_tags)
    assert steps(ai) == [Step.AUDIT, Step.DRAFT, Step.AUDIT]
    assert settled == Settled(revised, new_tags, (), (), 1, True)
    revision = ai.calls[1]
    assert revision.instructions == DRAFT_INSTRUCTIONS and revision.schema is NotesDraft
    assert revision.prompt == revise_prompt(content, THEME, notes, new_tags, (doubt,))
    assert doubt.why in revision.prompt and draft_of(notes, new_tags).model_dump_json() in revision.prompt
    assert ai.calls[2].prompt == audit_prompt(content, THEME, revised, new_tags)


async def test_at_most_two_revisions(content):
    notes, new_tags = start(content)
    doubt = Doubt("narrow", "tests", "The tests name two choices.")
    ai = ScriptedAi()
    ai.push(Step.AUDIT, *[audited(doubt)] * (REVISIONS + 1))
    ai.push(Step.DRAFT, *[draft_of(notes, new_tags)] * REVISIONS)
    settled = await settle_notes(ai, content, THEME, notes, new_tags)  # one call more fails the test
    assert REVISIONS == 2
    assert steps(ai) == [Step.AUDIT, Step.DRAFT, Step.AUDIT, Step.DRAFT, Step.AUDIT]
    assert settled == Settled(notes, new_tags, (doubt,), (), REVISIONS, True)


async def test_a_mistake_whose_doubt_stands_is_left_out_with_its_contrast_and_new_tag(content):
    notes, new_tags = start(content)
    doubt = Doubt("together", NEW_TAG, "It arises only with a subject another mistake rules out.")
    card = Doubt("card", "rule card: trap", "The trap is not among the mistakes.")
    ai = ScriptedAi()
    ai.push(Step.AUDIT, *[audited(doubt, card)] * (REVISIONS + 1))
    ai.push(Step.DRAFT, *[draft_of(notes, new_tags)] * REVISIONS)
    settled = await settle_notes(ai, content, THEME, notes, new_tags)
    left = replace(without(notes, NEW_TAG), contrast=(notes.contrast[0],))
    assert settled == Settled(left, {}, (doubt, card), (NEW_TAG,), REVISIONS, True)
    assert len(settled.notes.mistakes) == len(notes.mistakes) - 1


async def test_mistakes_are_left_out_down_to_the_fewest(content):
    notes, new_tags = start(content)
    assert MISTAKES[0] == 2 and len(notes.mistakes) == 4
    first, second, *kept = (mistake.tag for mistake in notes.mistakes)
    doubts = (
        Doubt("mistake-real", first, "Nobody says it."),
        Doubt("both-fine", second, "American English allows it."),
    )
    ai = ScriptedAi()
    ai.push(Step.AUDIT, *[audited(*doubts)] * (REVISIONS + 1))
    ai.push(Step.DRAFT, *[draft_of(notes, new_tags)] * REVISIONS)
    settled = await settle_notes(ai, content, THEME, notes, new_tags)
    assert settled.usable and settled.dropped == (first, second) and UNSETTLED not in settled.doubts
    assert [mistake.tag for mistake in settled.notes.mistakes] == kept and len(kept) == MISTAKES[0]


async def test_too_few_mistakes_left_marks_the_notes_unsettled_and_keeps_them_whole(content):
    notes, new_tags = start(content)
    first, second, third = (mistake.tag for mistake in notes.mistakes[:3])
    doubts = (  # one mistake would be left, fewer than the fewest
        Doubt("mistake-real", f"{first}: wrong", "The wrong example is correct."),
        Doubt("both-fine", second, "American English allows it."),
        Doubt("tag-fit", third, "The tag names another mistake."),
    )
    ai = ScriptedAi()
    ai.push(Step.AUDIT, *[audited(*doubts)] * (REVISIONS + 1))
    ai.push(Step.DRAFT, *[draft_of(notes, new_tags)] * REVISIONS)
    settled = await settle_notes(ai, content, THEME, notes, new_tags)
    assert settled == Settled(notes, new_tags, (*doubts, UNSETTLED), (), REVISIONS, False)
    assert (UNSETTLED.item, UNSETTLED.where) == (OTHER, "notes")
    assert str(MISTAKES[0]) in UNSETTLED.why and not any(dash in UNSETTLED.why for dash in LONG_DASHES)


async def test_card_and_theme_doubts_alone_cause_no_revision_and_are_kept(content):
    notes, new_tags = start(content)
    doubts = (
        Doubt("card", "rule card: trap", "The trap is not among the mistakes."),
        Doubt("narrow", "theme", "The theme spreads over two forms."),
    )
    ai = ScriptedAi()
    ai.push(Step.AUDIT, audited(*doubts))
    settled = await settle_notes(ai, content, THEME, notes, new_tags)
    assert steps(ai) == [Step.AUDIT]
    assert settled == Settled(notes, new_tags, doubts, (), 0, True)


async def test_stored_doubts_are_the_starting_point_and_save_the_first_audit(content):
    notes = notes_for(content, THEME)  # stored notes: every tag is in the map
    tag = notes.mistakes[1].tag
    doubt = Doubt("right-right", f"{tag}: right", "The corrected example is unnatural.")
    revised = changed(notes, tag, right="She goes there.")
    ai = ScriptedAi()
    ai.push(Step.DRAFT, draft_of(revised, {}))
    ai.push(Step.AUDIT, audited())
    settled = await settle_notes(ai, content, THEME, notes, {}, [doubt])
    assert steps(ai) == [Step.DRAFT, Step.AUDIT]
    assert ai.calls[0].prompt == revise_prompt(content, THEME, notes, {}, (doubt,))
    assert settled == Settled(revised, {}, (), (), 1, True)

    card = Doubt("card", "rule card", "The card states another rule.")
    quiet = ScriptedAi()
    assert await settle_notes(quiet, content, THEME, notes, {}, [card]) == Settled(notes, {}, (card,), (), 0, True)
    assert quiet.calls == []  # stored doubts a revision cannot act on need no call


async def test_a_revision_that_cannot_be_had_leaves_the_last_notes_standing(content):
    notes, new_tags = start(content)
    tag = notes.mistakes[1].tag
    doubt = Doubt("mistake-real", f"{tag}: wrong", "The wrong example is correct.")
    faulty = draft_of(notes, new_tags)
    faulty.mistakes[0] = faulty.mistakes[0].model_copy(update={"right": ""})
    ai = ScriptedAi()
    ai.push(Step.AUDIT, audited(doubt))
    ai.push(Step.DRAFT, faulty, faulty)
    settled = await settle_notes(ai, content, THEME, notes, new_tags)
    assert steps(ai) == [Step.AUDIT, *[Step.DRAFT] * DRAFT_ATTEMPTS]
    assert settled == Settled(without(notes, tag), new_tags, (doubt,), (tag,), 0, True)


@pytest.mark.parametrize("change", ["dropped", "retagged"])
async def test_a_revision_may_not_drop_or_retag_a_mistake_nobody_doubted(content, change):
    notes, new_tags = start(content)
    doubt = Doubt("mistake-real", NEW_TAG, "Russian speakers rarely make this mistake.")
    kept = notes.mistakes[1].tag
    good = draft_of(notes, new_tags)
    mistakes = list(good.mistakes)
    if change == "dropped":
        del mistakes[1]
    else:  # a well-made new tag, which a first draft could give
        mistakes[1] = mistakes[1].model_copy(update={"tag": "pp-renamed", "family": FAMILY})
    faulty = good.model_copy(update={"mistakes": mistakes})
    ai = ScriptedAi()
    ai.push(Step.DRAFT, faulty, good)
    revised, revised_tags = await revise_notes(ai, content, THEME, notes, new_tags, [doubt])
    assert (revised, revised_tags) == (notes, new_tags)
    assert len(ai.calls) == 2
    first = revise_prompt(content, THEME, notes, new_tags, [doubt])
    assert ai.calls[0].prompt == first
    tail = ai.calls[1].prompt.removeprefix(first).splitlines()
    assert faulty.model_dump_json() in tail  # the reviser sees the draft it mends
    [fault] = [line for line in tail if line.startswith("- ")]
    assert repr(kept) in fault and "no doubt" in fault

    twice = ScriptedAi()
    twice.push(Step.DRAFT, faulty, faulty)
    with pytest.raises(DraftError, match=kept):
        await revise_notes(twice, content, THEME, notes, new_tags, [doubt])
    assert len(twice.calls) == DRAFT_ATTEMPTS


@pytest.mark.parametrize("audit", ["first", "after a revision"])
async def test_a_refusing_auditor_ends_the_loop_with_audit_refused(content, audit):
    notes, new_tags = start(content)
    tag = notes.mistakes[1].tag
    doubt = Doubt("mistake-real", f"{tag}: wrong", "The wrong example is correct.")
    revised = changed(notes, tag, wrong="She goed there yesterday.")
    ai = ScriptedAi()
    if audit == "first":
        ai.push(Step.AUDIT, AiRefused("the answer does not fit AuditReply"))
        expected = Settled(notes, new_tags, (AUDIT_REFUSED,), (), 0, True)
    else:
        ai.push(Step.AUDIT, audited(doubt), AiRefused("the answer does not fit AuditReply"))
        ai.push(Step.DRAFT, draft_of(revised, new_tags))
        expected = Settled(revised, new_tags, (AUDIT_REFUSED,), (), 1, True)
    assert await settle_notes(ai, content, THEME, notes, new_tags) == expected
    assert pilot.AUDIT_REFUSED is AUDIT_REFUSED  # moved, not copied


@pytest.mark.parametrize(
    "error",
    [BudgetReached("the limit is reached"), AiOutOfQuota("insufficient quota"), AiError("busy", retryable=True)],
    ids=["budget", "quota", "another-error"],
)
@pytest.mark.parametrize("at", ["first audit", "revision", "second audit"])
async def test_a_stop_passes_through(content, error, at):
    notes, new_tags = start(content)
    doubt = Doubt("narrow", "tests", "The tests name two choices.")
    ai = ScriptedAi()
    if at == "first audit":
        ai.push(Step.AUDIT, error)
    elif at == "revision":
        ai.push(Step.AUDIT, audited(doubt))
        ai.push(Step.DRAFT, error)
    else:
        ai.push(Step.AUDIT, audited(doubt), error)
        ai.push(Step.DRAFT, draft_of(notes, new_tags))
    with pytest.raises(type(error)) as raised:
        await settle_notes(ai, content, THEME, notes, new_tags)
    assert raised.value is error


@pytest.mark.parametrize("theme_id", ["zz-no-such-theme", "c2-subjunctive"])
async def test_a_theme_that_is_not_live_is_refused_before_any_call(content, theme_id):
    notes, new_tags = start(content)
    if theme_id in content.themes:  # retire it: the content still holds it
        live = [theme for theme in content.tmap.themes.values() if theme.id != theme_id]
        themes = {**content.themes, theme_id: replace(content.themes[theme_id], retired=True)}
        content = replace(content, tmap=build_map(live, content.tmap.families), themes=themes)
    ai = ScriptedAi()
    with pytest.raises(KeyError):
        await settle_notes(ai, content, theme_id, notes, new_tags)
    assert ai.calls == []
