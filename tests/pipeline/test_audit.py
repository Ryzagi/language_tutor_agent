"""A second model audits a theme's writer notes against a fixed checklist: what the auditor is told, and what comes
back."""

from dataclasses import replace

import pytest

from coach.ai.api import AiError, AiRefused, Step
from coach.content.model import Doubt
from coach.pipeline.audit import (
    AUDIT_INSTRUCTIONS,
    CHECKLIST,
    OTHER,
    AuditReply,
    DoubtDraft,
    audit_notes,
    audit_prompt,
)
from tests.pipeline.fake_ai import ScriptedAi
from tests.pipeline.samples import notes_for

THEME = "b1-present-perfect"  # B1; owns "ps-for-pp"; its rule card has a pattern and a trap
ITEMS = [item for item, _question in CHECKLIST]


def test_the_checklist_is_the_nine_fixed_items():
    assert ITEMS == [
        "level",
        "narrow",
        "mistake-real",
        "right-right",
        "tag-fit",
        "owner",
        "both-fine",
        "card",
        "russian",
    ]
    assert all(question.endswith("?") for _item, question in CHECKLIST)
    assert OTHER == "other" and OTHER not in ITEMS


def test_the_prompt_holds_the_whole_checklist_and_every_mistake(content):
    info = content.themes[THEME]
    notes = notes_for(content, THEME)
    prompt = audit_prompt(info, notes)
    assert all(f"{item}: {question}" in prompt for item, question in CHECKLIST)
    for mistake in notes.mistakes:
        assert f"tag: {mistake.tag} (" in prompt
        assert all(text in prompt for text in (mistake.what_ru, mistake.what_en, mistake.wrong, mistake.right))
        assert mistake.from_russian is None or mistake.from_russian in prompt
    assert info.rule_card_ru.trap is not None and info.rule_card_ru.trap in prompt


def test_the_prompt_holds_the_theme_the_whole_rule_card_and_the_rest_of_the_notes(content):
    info = content.themes[THEME]
    notes = notes_for(content, THEME)
    prompt = audit_prompt(info, notes)
    card = info.rule_card_ru
    assert info.title_en in prompt and info.title_ru in prompt and f"Level: {info.theme.level.label}" in prompt
    assert card.summary in prompt and card.pattern is not None and card.pattern in prompt
    assert all(example in prompt for example in card.examples)
    assert f"type: {notes.type}" in prompt and notes.tests in prompt
    assert all(entry in prompt for entry in (*notes.contrast, *notes.both_fine))


def test_the_prompt_says_which_tags_are_the_theme_s_own(content):
    info = content.themes[THEME]
    notes = notes_for(content, THEME)
    prompt = audit_prompt(info, notes)
    own = [mistake.tag in info.theme.tags for mistake in notes.mistakes]
    assert any(own) and not all(own)  # the sample notes hold both kinds
    for mistake in notes.mistakes:
        line = next(line for line in prompt.splitlines() if f"tag: {mistake.tag} (" in line)
        assert ("this theme's own tag" in line) == (mistake.tag in info.theme.tags), line


def test_what_the_card_or_the_notes_leave_out_is_said_to_be_none(content):
    info = content.themes[THEME]
    bare = replace(info, rule_card_ru=replace(info.rule_card_ru, pattern=None, trap=None))
    notes = replace(notes_for(content, THEME), contrast=(), both_fine=())
    assert any(mistake.from_russian is None for mistake in notes.mistakes)
    prompt = audit_prompt(bare, notes)
    for line in ["Pattern: none", "Trap: none", "contrast: none", "both_fine: none"]:
        assert line in prompt.splitlines(), line
    assert "from_russian: none" in prompt and "None" not in prompt


def test_the_instructions_name_the_items_the_reply_and_the_empty_list():
    assert ", ".join(ITEMS) in AUDIT_INSTRUCTIONS and f"Use {OTHER} only" in AUDIT_INSTRUCTIONS
    assert "empty list" in AUDIT_INSTRUCTIONS
    for fact in ["American", "British", "Russian-speaking", *AuditReply.model_fields, *DoubtDraft.model_fields]:
        assert fact in AUDIT_INSTRUCTIONS, fact


async def test_doubts_come_back_as_they_were_given(content):
    info = content.themes[THEME]
    notes = notes_for(content, THEME)
    drafts = [
        DoubtDraft(item="both-fine", where="ps-for-pp: wrong", why="I have been there yesterday is wrong anyway."),
        DoubtDraft(item="level", where="tests", why="The present perfect continuous is above B1."),
    ]
    ai = ScriptedAi()
    ai.push(Step.AUDIT, AuditReply(doubts=drafts))
    doubts = await audit_notes(ai, info, notes)
    assert doubts == (
        Doubt("both-fine", "ps-for-pp: wrong", "I have been there yesterday is wrong anyway."),
        Doubt("level", "tests", "The present perfect continuous is above B1."),
    )
    [call] = ai.calls
    assert call.step == Step.AUDIT and call.schema is AuditReply
    assert call.instructions == AUDIT_INSTRUCTIONS and call.prompt == audit_prompt(info, notes)


async def test_no_doubts_is_an_empty_tuple(content):
    ai = ScriptedAi()
    ai.push(Step.AUDIT, AuditReply(doubts=[]))
    assert await audit_notes(ai, content.themes[THEME], notes_for(content, THEME)) == ()
    assert len(ai.calls) == 1


async def test_an_item_outside_the_checklist_is_kept_as_other(content):
    ai = ScriptedAi()
    drafts = [
        DoubtDraft(item="spelling", where="ps-for-pp: what_en", why="Recieved is misspelt."),
        DoubtDraft(item="card", where="rule card: trap", why="The trap is not among the mistakes."),
    ]
    ai.push(Step.AUDIT, AuditReply(doubts=drafts))
    doubts = await audit_notes(ai, content.themes[THEME], notes_for(content, THEME))
    assert doubts == (
        Doubt(OTHER, "ps-for-pp: what_en", "Recieved is misspelt."),
        Doubt("card", "rule card: trap", "The trap is not among the mistakes."),
    )


@pytest.mark.parametrize(
    "error", [AiError("the server is busy", retryable=True), AiRefused("the answer does not fit AuditReply")]
)
async def test_an_ai_error_passes_through(content, error):
    ai = ScriptedAi()
    ai.push(Step.AUDIT, error)
    with pytest.raises(AiError) as raised:
        await audit_notes(ai, content.themes[THEME], notes_for(content, THEME))
    assert raised.value is error and len(ai.calls) == 1
