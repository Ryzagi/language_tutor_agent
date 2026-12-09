"""A second model audits a theme's writer notes against a fixed checklist: what the auditor is told, and what comes
back."""

from dataclasses import replace

import pytest

from coach.ai.api import AiError, AiRefused, Step
from coach.content.model import Content, Contrast, Doubt, WriterNotes
from coach.pipeline.audit import (
    AUDIT_INSTRUCTIONS,
    CHECKLIST,
    OTHER,
    AuditReply,
    DoubtDraft,
    audit_notes,
    audit_prompt,
)
from coach.pipeline.notes import DRAFT_INSTRUCTIONS, draft_prompt, tag_lines
from coach.store.notes import usable_tags
from tests.pipeline.fake_ai import ScriptedAi
from tests.pipeline.samples import notes_for

THEME = "b1-present-perfect"  # B1; owns "ps-for-pp"; its rule card has a pattern and a trap
BORROWED = "be-omitted"  # a tag the sample notes of THEME borrow from an easier theme
HIGHER_TAG = "would-in-if"  # owned by b2-third-conditional, above B1
NEW_TAG = "pp-new-tag"  # a tag notes bring into the map, not stored yet
FAMILY = "tense"
ITEMS = [item for item, _question in CHECKLIST]


def with_notes(content: Content, theme_id: str, notes: WriterNotes) -> Content:
    """The content with ``notes`` stored on the theme, as ``set_notes`` would return it."""
    return replace(content, themes={**content.themes, theme_id: replace(content.themes[theme_id], notes=notes)})


def test_the_checklist_has_ten_items_with_different_ids():
    assert ITEMS == [
        "level",
        "narrow",
        "mistake-real",
        "right-right",
        "tag-fit",
        "together",
        "owner",
        "both-fine",
        "card",
        "russian",
    ]
    assert len(set(ITEMS)) == len(ITEMS) == 10
    assert all("?" in question for _item, question in CHECKLIST)  # each asks; together's then says what to name
    assert OTHER == "other" and OTHER not in ITEMS


def test_the_checklist_asks_whether_the_mistakes_can_share_a_sentence(content):
    question = dict(CHECKLIST)["together"]
    for fact in [
        "share a sentence",
        "any two of them (up to A2) or any three (from B1)",  # as many as an exercise has wrong options
        "each wrong for its own reason alone",
        "a subject or a word that another mistake rules out",
    ]:
        assert fact in question, fact
    lines = audit_prompt(content, THEME, notes_for(content, THEME)).splitlines()
    assert f"- together: {question}" in lines and "Level: B1" in lines  # the level the question turns on is shown


def test_the_prompt_holds_the_whole_checklist_and_every_mistake(content):
    notes = notes_for(content, THEME)
    prompt = audit_prompt(content, THEME, notes)
    lines = prompt.splitlines()
    assert all(f"- {item}: {question}" in lines for item, question in CHECKLIST)
    for number, mistake in enumerate(notes.mistakes, 1):
        assert f"{number}. tag: {mistake.tag}" in lines
        assert all(text in prompt for text in (mistake.what_ru, mistake.what_en, mistake.wrong, mistake.right))
        assert mistake.from_russian is None or mistake.from_russian in prompt
    trap = content.themes[THEME].rule_card_ru.trap
    assert trap is not None and trap in prompt


def test_the_prompt_holds_the_theme_the_whole_rule_card_and_the_rest_of_the_notes(content):
    info = content.themes[THEME]
    notes = notes_for(content, THEME)
    prompt = audit_prompt(content, THEME, notes)
    lines = prompt.splitlines()
    card = info.rule_card_ru
    assert info.title_en in prompt and info.title_ru in prompt and "Level: B1" in lines
    assert card.summary in prompt and card.pattern is not None and card.pattern in prompt
    assert all(example in prompt for example in card.examples)
    assert "type: grammar" in lines and notes.tests in prompt
    assert all(text in prompt for text in (*(entry.form for entry in notes.contrast), *notes.both_fine))


def test_the_prompt_shows_each_contrast_form_with_its_tag(content):
    notes = notes_for(content, THEME)
    first, second, *_rest = (mistake.tag for mistake in notes.mistakes)
    entries = (Contrast("the past simple", first), Contrast("there is / there are", second))
    lines = audit_prompt(content, THEME, replace(notes, contrast=entries)).splitlines()
    shown = lines[lines.index("contrast:") + 1 :][:3]
    assert shown == [f"- the past simple (tag: {first})", f"- there is / there are (tag: {second})", "both_fine:"]


def test_the_prompt_lists_every_tag_the_theme_may_use_with_its_owner(content):
    notes = notes_for(content, THEME)
    lines = audit_prompt(content, THEME, notes).splitlines()
    for tag in usable_tags(content, THEME):
        assert any(line.startswith(f"- {tag} ") for line in lines), tag
    owner = content.tmap.owner(BORROWED)
    assert owner is not None and owner != THEME and BORROWED in {mistake.tag for mistake in notes.mistakes}
    line = next(line for line in lines if line.startswith(f"- {BORROWED} "))
    assert content.themes[owner].title_en in line
    assert not any(line.startswith(f"- {HIGHER_TAG} ") for line in lines)


def test_the_auditor_sees_the_tag_lines_the_drafter_sees(content):
    owner = content.tmap.owner(BORROWED)
    assert owner is not None
    owner_notes = notes_for(content, owner)
    content = with_notes(with_notes(content, owner, owner_notes), THEME, notes_for(content, THEME))
    shared = tag_lines(content, THEME)
    named = next(mistake.what_en for mistake in owner_notes.mistakes if mistake.tag == BORROWED)
    assert named in next(line for line in shared if line.startswith(f"- {BORROWED} "))
    audit_lines = audit_prompt(content, THEME, notes_for(content, THEME)).splitlines()
    draft_lines = draft_prompt(content, THEME).splitlines()
    assert all(line in audit_lines and line in draft_lines for line in shared)


def with_new_tag(content: Content) -> WriterNotes:
    """The sample notes of THEME with their last mistake on NEW_TAG, which the content does not hold."""
    notes = notes_for(content, THEME)
    last = replace(notes.mistakes[-1], tag=NEW_TAG, what_en="The present simple for a finished action.")
    return replace(notes, mistakes=(*notes.mistakes[:-1], last))


def test_a_new_tag_is_listed_as_the_theme_s_own_before_it_is_stored(content):
    assert NEW_TAG not in content.tmap.families
    notes = with_new_tag(content)
    lines = audit_prompt(content, THEME, notes, {NEW_TAG: FAMILY}).splitlines()
    [line] = [line for line in lines if line.startswith(f"- {NEW_TAG} ")]
    assert f"(family: {FAMILY})" in line and "this theme's own tag" in line and "new" in line
    assert "The present simple for a finished action." in line  # the mistake it names, as for a stored tag
    held = with_notes(content, THEME, notes)
    assert tag_lines(held, THEME, {NEW_TAG: FAMILY}) == [*tag_lines(held, THEME), line]  # after the listed tags
    assert not any(line.startswith(f"- {NEW_TAG} ") for line in audit_prompt(content, THEME, notes).splitlines())


async def test_the_auditor_is_shown_the_new_tags_it_is_given(content):
    notes = with_new_tag(content)
    ai = ScriptedAi()
    ai.push(Step.AUDIT, AuditReply(doubts=[]))
    await audit_notes(ai, content, THEME, notes, {NEW_TAG: FAMILY})
    assert ai.calls[0].prompt == audit_prompt(content, THEME, notes, {NEW_TAG: FAMILY})


def test_the_theme_s_own_tags_name_the_mistakes_of_the_notes_under_audit(content):
    stored = notes_for(content, THEME)
    own = stored.mistakes[0].tag
    assert content.tmap.owner(own) == THEME
    revised = replace(stored.mistakes[0], what_en="The revised description.")
    audited = replace(stored, mistakes=(revised, *stored.mistakes[1:]))
    content = with_notes(content, THEME, stored)  # the notes stored before these were revised
    lines = audit_prompt(content, THEME, audited).splitlines()
    line = next(line for line in lines if line.startswith(f"- {own} "))
    assert line.endswith(": The revised description.") and stored.mistakes[0].what_en not in line


def test_what_the_card_or_the_notes_leave_out_is_said_to_be_none(content):
    info = content.themes[THEME]
    bare = replace(info, rule_card_ru=replace(info.rule_card_ru, pattern=None, trap=None))
    content = replace(content, themes={**content.themes, THEME: bare})
    notes = replace(notes_for(content, THEME), contrast=(), both_fine=())
    assert any(mistake.from_russian is None for mistake in notes.mistakes)
    prompt = audit_prompt(content, THEME, notes)
    for line in ["Pattern: none", "Trap: none", "contrast: none", "both_fine: none"]:
        assert line in prompt.splitlines(), line
    assert "from_russian: none" in prompt and "None" not in prompt


def test_the_instructions_name_the_items_the_reply_and_the_empty_list():
    assert ", ".join(ITEMS) in AUDIT_INSTRUCTIONS and f"Use {OTHER} only" in AUDIT_INSTRUCTIONS
    assert "empty list" in AUDIT_INSTRUCTIONS
    for fact in ["American", "British", "Russian-speaking", *AuditReply.model_fields, *DoubtDraft.model_fields]:
        assert fact in AUDIT_INSTRUCTIONS, fact


def test_the_auditor_is_told_what_becomes_of_its_doubts():
    told = next(line for line in AUDIT_INSTRUCTIONS.split("\n\n") if "Your doubts are acted on" in line)
    for fact in ["revised where a doubt points", "audited again", "left out", "kept for the record"]:
        assert fact in told, fact
    assert "before he reviews the theme" not in AUDIT_INSTRUCTIONS  # the owner no longer reads them before they count
    assert not any(dash in AUDIT_INSTRUCTIONS for dash in ("—", "–"))


def test_the_auditor_raises_a_doubt_it_believes_and_names_every_fault_it_finds():
    [rule] = [line for line in AUDIT_INSTRUCTIONS.splitlines() if line.startswith("- A doubt is ")]
    for fact in [
        "with no one to weigh them first",  # no person reads a doubt before it is acted on
        "when you believe the point is wrong, not when you are merely unsure of it",
        "acted on as if you were sure",
        "a fault you believe is there is always named",  # not tipped into silence
    ]:
        assert fact in rule, fact
    for gone in ["the owner checks every doubt", "say so in why", "costs the owner time"]:
        assert gone not in AUDIT_INSTRUCTIONS, gone
    [empty] = [line for line in AUDIT_INSTRUCTIONS.splitlines() if "nothing is doubtful" in line]
    assert "the right answer is an empty list" in empty and "costs a revision of the notes" in empty


def test_the_auditor_is_told_where_a_together_doubt_points():
    """A together doubt under "theme" would be neither mended nor left out."""
    [where] = [line for line in AUDIT_INSTRUCTIONS.splitlines() if line.startswith("- where: ")]
    assert where.endswith(
        "For a together doubt, it is the tag of the mistake that cannot share a sentence with the others."
    )


def test_the_auditor_is_told_the_tag_rules_the_drafter_was_given():
    for rule in [
        "as it shows in this theme's sentences",
        "even when an easier theme teaches the form the mistake gets",
        "puts this form where the theme's form is needed",  # what ties a contrast entry to its mistake
    ]:
        assert rule in AUDIT_INSTRUCTIONS and rule in DRAFT_INSTRUCTIONS, rule
    tag_fit = next(line for line in AUDIT_INSTRUCTIONS.splitlines() if line.startswith("- For tag-fit"))
    assert "contrast entry" in tag_fit  # a contrast form tied to the wrong mistake is a tag-fit doubt
    # the list holds this theme's own tags too, so a mistake gets one of them when no other theme's tag names it
    assert "When no listed tag of another theme names the mistake, it carries a tag of this theme's own" in (
        AUDIT_INSTRUCTIONS
    )


async def test_doubts_come_back_as_they_were_given(content):
    notes = notes_for(content, THEME)
    drafts = [
        DoubtDraft(item="both-fine", where="ps-for-pp: wrong", why="I have been there yesterday is wrong anyway."),
        DoubtDraft(item="level", where="tests", why="The present perfect continuous is above B1."),
    ]
    ai = ScriptedAi()
    ai.push(Step.AUDIT, AuditReply(doubts=drafts))
    doubts = await audit_notes(ai, content, THEME, notes)
    assert doubts == (
        Doubt("both-fine", "ps-for-pp: wrong", "I have been there yesterday is wrong anyway."),
        Doubt("level", "tests", "The present perfect continuous is above B1."),
    )
    [call] = ai.calls
    assert call.step == Step.AUDIT and call.schema is AuditReply
    assert call.instructions == AUDIT_INSTRUCTIONS and call.prompt == audit_prompt(content, THEME, notes)


async def test_no_doubts_is_an_empty_tuple(content):
    ai = ScriptedAi()
    ai.push(Step.AUDIT, AuditReply(doubts=[]))
    assert await audit_notes(ai, content, THEME, notes_for(content, THEME)) == ()
    assert len(ai.calls) == 1


async def test_an_item_outside_the_checklist_is_kept_as_other(content):
    ai = ScriptedAi()
    drafts = [
        DoubtDraft(item="spelling", where="ps-for-pp: what_en", why="Recieved is misspelt."),
        DoubtDraft(item="card", where="rule card: trap", why="The trap is not among the mistakes."),
    ]
    ai.push(Step.AUDIT, AuditReply(doubts=drafts))
    doubts = await audit_notes(ai, content, THEME, notes_for(content, THEME))
    assert doubts == (
        Doubt(OTHER, "ps-for-pp: what_en", "Recieved is misspelt."),
        Doubt("card", "rule card: trap", "The trap is not among the mistakes."),
    )


async def test_a_together_doubt_is_kept_under_its_item(content):
    why = "ps-for-pp arises only with a subject that be-omitted rules out, so no exercise can offer both."
    ai = ScriptedAi()
    ai.push(Step.AUDIT, AuditReply(doubts=[DoubtDraft(item="together", where="ps-for-pp", why=why)]))
    assert await audit_notes(ai, content, THEME, notes_for(content, THEME)) == (Doubt("together", "ps-for-pp", why),)


@pytest.mark.parametrize(
    ("named", "item"),
    [("both_fine", "both-fine"), ("Both-Fine", "both-fine"), ("MISTAKE_REAL", "mistake-real"), ("Owner", "owner")],
)
async def test_an_item_is_matched_in_any_case_and_with_underscores_for_hyphens(content, named, item):
    ai = ScriptedAi()
    ai.push(Step.AUDIT, AuditReply(doubts=[DoubtDraft(item=named, where="both_fine", why="Both are fine.")]))
    assert await audit_notes(ai, content, THEME, notes_for(content, THEME)) == (
        Doubt(item, "both_fine", "Both are fine."),
    )


@pytest.mark.parametrize(
    "error", [AiError("the server is busy", retryable=True), AiRefused("the answer does not fit AuditReply")]
)
async def test_an_ai_error_passes_through(content, error):
    ai = ScriptedAi()
    ai.push(Step.AUDIT, error)
    with pytest.raises(AiError) as raised:
        await audit_notes(ai, content, THEME, notes_for(content, THEME))
    assert raised.value is error and len(ai.calls) == 1


async def test_an_unknown_theme_is_refused_before_any_call(content):
    ai = ScriptedAi()
    with pytest.raises(KeyError):
        await audit_notes(ai, content, "zz-no-such-theme", notes_for(content, THEME))
    assert ai.calls == []
