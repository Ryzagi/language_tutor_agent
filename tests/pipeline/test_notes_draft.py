"""The AI drafts a theme's writer notes: what the drafter is told, what is sent back to it, and what comes out."""

from collections.abc import Callable
from dataclasses import replace

import pytest

from coach.ai.api import AiOutOfQuota, AiRefused, Step
from coach.content.model import FAMILIES, Content, Contrast, Doubt, Mistake, ThemeType, WriterNotes
from coach.engine.themes import build_map
from coach.pipeline.audit import audit_prompt
from coach.pipeline.notes import (
    DRAFT_ATTEMPTS,
    DRAFT_INSTRUCTIONS,
    ContrastDraft,
    DraftError,
    MistakeDraft,
    NotesDraft,
    draft_faults,
    draft_notes,
    draft_prompt,
    revise_notes,
    revise_prompt,
)
from coach.store.notes import MAX_TAG_CHARS, MISTAKES, set_notes, usable_tags
from tests.pipeline.fake_ai import ScriptedAi
from tests.pipeline.samples import notes_for
from tests.shell.conftest import T0

THEME = "b1-present-perfect"  # B1; owns "ps-for-pp" (family "tense"); its prerequisite is a2-past-simple
NEW_TAG = "pp-new-tag"
FAMILY = "tense"
HIGHER_TAG = "would-in-if"  # owned by b2-third-conditional, above B1
NO_PATTERN = "b1-perfect-or-past"  # its rule card has no pattern
LAST_THEME = "c2-subjunctive"  # no theme's prerequisite
LONG_DASHES = ("—", "–")


def good_draft(content: Content) -> NotesDraft:
    """A draft draft_faults passes: three mistakes on usable tags, then one on NEW_TAG of FAMILY."""
    notes = notes_for(content, THEME)
    listed = [
        MistakeDraft(
            tag=m.tag,
            family=None,
            what_ru=m.what_ru,
            what_en=m.what_en,
            wrong=m.wrong,
            right=m.right,
            from_russian=m.from_russian,
        )
        for m in notes.mistakes[:3]
    ]
    new = listed[0].model_copy(update={"tag": NEW_TAG, "family": FAMILY, "from_russian": None})
    return NotesDraft(
        type=ThemeType.GRAMMAR,
        tests=notes.tests,
        mistakes=[*listed, new],
        contrast=[ContrastDraft(form=entry.form, tag=entry.tag) for entry in notes.contrast],
        both_fine=list(notes.both_fine),
    )


def notes_of(draft: NotesDraft) -> WriterNotes:
    """The notes ``draft_notes`` makes of ``draft``."""
    return WriterNotes(
        draft.type,
        draft.tests,
        tuple(Mistake(m.tag, m.what_ru, m.what_en, m.wrong, m.right, m.from_russian) for m in draft.mistakes),
        tuple(Contrast(entry.form, entry.tag) for entry in draft.contrast),
        tuple(draft.both_fine),
    )


def holding(content: Content, notes: WriterNotes) -> Content:
    """The content with ``notes`` stored on THEME, as ``set_notes`` would return it but for their new tags."""
    return replace(content, themes={**content.themes, THEME: replace(content.themes[THEME], notes=notes)})


def faulty_draft(content: Content) -> NotesDraft:
    """The good draft with its new tag given a family the map does not have."""
    return spoil_mistake(good_draft(content), 3, family="no-such-family")


def spoil_mistake(draft: NotesDraft, index: int, **changes: object) -> NotesDraft:
    mistakes = list(draft.mistakes)
    mistakes[index] = mistakes[index].model_copy(update=changes)
    return draft.model_copy(update={"mistakes": mistakes})


def spoil_contrast(draft: NotesDraft, index: int, **changes: object) -> NotesDraft:
    entries = list(draft.contrast)
    entries[index] = entries[index].model_copy(update=changes)
    return draft.model_copy(update={"contrast": entries})


def another_contrast(draft: NotesDraft, form: str, tag: str) -> NotesDraft:
    return draft.model_copy(update={"contrast": [*draft.contrast, ContrastDraft(form=form, tag=tag)]})


def with_mistakes(draft: NotesDraft, mistakes: list[MistakeDraft]) -> NotesDraft:
    return draft.model_copy(update={"mistakes": mistakes})


def nine_mistakes(draft: NotesDraft) -> NotesDraft:
    extra = [draft.mistakes[3].model_copy(update={"tag": f"pp-new-{n}"}) for n in range(MISTAKES[1] + 1 - 4)]
    return with_mistakes(draft, [*draft.mistakes, *extra])


SPOILED: dict[str, tuple[str, Callable[[NotesDraft], NotesDraft]]] = {  # what the fault line says, and the spoil
    "too-few-mistakes": (
        f"hold {MISTAKES[0] - 1} mistakes",
        lambda d: with_mistakes(d, d.mistakes[: MISTAKES[0] - 1]),
    ),
    "nine-mistakes": ("hold 9 mistakes", nine_mistakes),
    "same-tag-twice": ("'ps-for-pp' is on 2 mistakes", lambda d: with_mistakes(d, [*d.mistakes, d.mistakes[0]])),
    "unknown-tag-without-family": ("not a listed tag", lambda d: spoil_mistake(d, 3, family=None)),
    "tag-of-a-higher-theme": ("above this theme's level", lambda d: spoil_mistake(d, 3, tag=HIGHER_TAG, family=None)),
    "tag-of-a-higher-theme-given-a-family": ("above this theme's level", lambda d: spoil_mistake(d, 3, tag=HIGHER_TAG)),
    "new-tag-unknown-family": (
        "'no-such-family', which is not",
        lambda d: spoil_mistake(d, 3, family="no-such-family"),
    ),
    "new-tag-badly-named": ("joined by hyphens", lambda d: spoil_mistake(d, 3, tag="PP_new")),
    "new-tag-too-long": (f"at most {MAX_TAG_CHARS}", lambda d: spoil_mistake(d, 3, tag="pp-" + "x" * MAX_TAG_CHARS)),
    "listed-tag-given-a-family": ("must be null", lambda d: spoil_mistake(d, 0, family=FAMILY)),
    "long-dash-in-an-example": ("long dash", lambda d: spoil_mistake(d, 1, wrong="She go there — every day.")),
    "empty-text": ("is empty", lambda d: spoil_mistake(d, 2, what_ru="  ")),
    "contrast-tag-not-a-mistake": ("is on none of the mistakes", lambda d: spoil_contrast(d, 0, tag="pp-nowhere")),
    "two-contrasts-one-tag": (
        "'ps-for-pp' is on 2 contrast entries",
        lambda d: another_contrast(d, "the past continuous", "ps-for-pp"),
    ),
    "long-dash-in-a-contrast-form": ("long dash", lambda d: spoil_contrast(d, 0, form="the past — simple")),
    "empty-contrast-form": ("is empty", lambda d: spoil_contrast(d, 0, form=" ")),
}

ENGLISH: dict[str, Callable[[NotesDraft, str], NotesDraft]] = {  # each English text, given a long dash
    "tests": lambda d, dash: d.model_copy(update={"tests": f"Whether {dash} or not."}),
    "what_en": lambda d, dash: spoil_mistake(d, 0, what_en=f"The past simple {dash} for the perfect."),
    "wrong": lambda d, dash: spoil_mistake(d, 0, wrong=f"I was in London {dash} once."),
    "right": lambda d, dash: spoil_mistake(d, 0, right=f"I have been to London {dash} once."),
    "contrast": lambda d, dash: spoil_contrast(d, 0, form=f"the past {dash} simple"),
    "both_fine": lambda d, dash: d.model_copy(update={"both_fine": [f"I got {dash} I have gotten"]}),
}


def test_the_prompt_holds_what_the_drafter_needs(content):
    prompt = draft_prompt(content, THEME)
    info = content.themes[THEME]
    assert info.title_en in prompt and info.theme.level.label in prompt
    assert all(example.replace("*", "") in prompt.replace("*", "") for example in info.rule_card_ru.examples)
    assert all(tag in prompt for tag in usable_tags(content, THEME))
    assert all(family in prompt for family in set(content.tmap.families.values()))


def test_the_prompt_holds_the_whole_rule_card_the_prerequisites_and_each_tag_s_owner(content):
    prompt = draft_prompt(content, THEME)
    info = content.themes[THEME]
    card = info.rule_card_ru
    assert info.title_ru in prompt
    assert card.summary in prompt and card.pattern is not None and card.pattern in prompt
    assert card.trap is not None and card.trap in prompt
    assert all(content.themes[p].title_en in prompt for p in info.theme.prerequisites)
    for tag, family in usable_tags(content, THEME).items():
        line = next(line for line in prompt.splitlines() if line.startswith(f"- {tag} "))
        owner = content.tmap.owner(tag)
        assert owner is not None and family in line
        assert content.themes[owner].title_en in line or (owner == THEME and "this theme" in line)
    assert HIGHER_TAG not in prompt


def test_a_listed_tag_says_what_mistake_it_names_when_its_theme_has_notes(content):
    owner = content.tmap.owner("be-omitted")
    assert owner is not None and owner != THEME
    notes = notes_for(content, owner)
    named = next(mistake.what_en for mistake in notes.mistakes if mistake.tag == "be-omitted")
    assert named not in draft_prompt(content, THEME)
    content = replace(content, themes={**content.themes, owner: replace(content.themes[owner], notes=notes)})
    prompt = draft_prompt(content, THEME)
    assert named in next(line for line in prompt.splitlines() if line.startswith("- be-omitted "))


def test_the_drafter_is_given_every_family_of_mistakes_and_two_to_eight_mistakes(content):
    lines = draft_prompt(content, THEME).splitlines()
    at = lines.index("Families of mistakes (a new tag takes one of these, written as here):")
    assert lines[at + 1 :] == [f"- {family}" for family in FAMILIES]  # those the map holds no tag of yet too
    assert "mistakes: 2 to 8 mistakes, the most frequent first." in DRAFT_INSTRUCTIONS
    assert "When fewer than 2 common mistakes exist" in DRAFT_INSTRUCTIONS


def test_a_new_tag_may_take_a_family_the_map_holds_no_tag_of_yet(content):
    family = "word-choice"
    assert family in FAMILIES and family not in set(content.tmap.families.values())
    assert draft_faults(content, THEME, spoil_mistake(good_draft(content), 3, family=family)) == []


def test_a_rule_card_without_a_pattern_shows_no_empty_line(content):
    assert content.themes[NO_PATTERN].rule_card_ru.pattern is None
    prompt = draft_prompt(content, NO_PATTERN)
    assert "Pattern:" not in prompt and "None" not in prompt
    assert "Pattern:" in draft_prompt(content, THEME)


def test_the_instructions_name_every_rule_the_drafter_must_keep():
    for fact in [
        "multiple-choice",
        "Russian-speaking",
        f"{MISTAKES[0]} to {MISTAKES[1]}",
        "American",
        "British",
        "15 to 20",
        "hyphens",
        str(MAX_TAG_CHARS),
        *LONG_DASHES,
        *ThemeType,
        *NotesDraft.model_fields,
        *MistakeDraft.model_fields,
    ]:
        assert fact in DRAFT_INSTRUCTIONS, fact


def test_the_drafter_is_told_not_to_list_one_mistake_once_for_each_subject():
    [side_by_side] = [rule for rule in DRAFT_INSTRUCTIONS.split("\n- ") if "stand side by side" in rule]
    for fact in [
        "each wrong for its own reason alone in one and the same sentence",  # why the mistakes must fit one sentence
        "arises only with one subject or one word",
        "the one mistake that covers every such case",
        "the wrong form of be for the subject",
        "not once for each subject or word",
    ]:
        assert fact in side_by_side, fact


def test_the_instructions_say_what_a_contrast_entry_is():
    described = DRAFT_INSTRUCTIONS.split("\ncontrast: ")[1].split("\n\n")[0]  # the field's paragraph
    for fact in [
        *(f"- {field}: " for field in ContrastDraft.model_fields),
        "the tag of the mistake",
        "puts this form where the theme's form is needed",
        "is not a contrast entry",
        "add that mistake",
        "leave the form out",
    ]:
        assert fact in described, fact


def test_feedback_is_passed_on_under_its_own_heading(content):
    plain = draft_prompt(content, THEME)
    sent_back = draft_prompt(content, THEME, ["the first fault", "the second fault"])
    assert sent_back.startswith(plain)
    assert "the first fault" in sent_back and "the second fault" in sent_back
    assert "previous" in sent_back[len(plain) :] and "previous" not in plain


def test_the_feedback_shows_the_previous_draft_before_its_problems(content):
    plain = draft_prompt(content, THEME)
    previous = faulty_draft(content)
    faults = draft_faults(content, THEME, previous)
    shown = draft_prompt(content, THEME, faults, previous)
    assert shown.startswith(plain)
    tail = shown[len(plain) :].splitlines()
    compact = previous.model_dump_json()
    assert compact in tail and NotesDraft.model_validate_json(compact) == previous and "\n" not in compact
    numbered = next(line for line in tail if "from 1" in line)
    assert tail.index(compact) < tail.index(numbered) < tail.index(f"- {faults[0]}")  # the draft, then its problems
    assert faults[0].startswith("mistake 4 ") and "mistake" in numbered and "the order above" in numbered
    assert compact not in draft_prompt(content, THEME, faults)
    assert draft_prompt(content, THEME, previous=previous) == plain  # a draft alone, with no problem, is not shown
    assert "after that draft" in DRAFT_INSTRUCTIONS


def test_a_good_draft_has_no_faults(content):
    assert draft_faults(content, THEME, good_draft(content)) == []


@pytest.mark.parametrize("fault", list(SPOILED))
def test_each_fault_is_named(content, fault):
    says, spoil = SPOILED[fault]
    faults = draft_faults(content, THEME, spoil(good_draft(content)))
    assert len(faults) == 1 and says in faults[0], faults


@pytest.mark.parametrize("dash", LONG_DASHES)
@pytest.mark.parametrize("field", list(ENGLISH))
def test_a_long_dash_in_english_text_is_a_fault(content, field, dash):
    faults = draft_faults(content, THEME, ENGLISH[field](good_draft(content), dash))
    assert len(faults) == 1 and "long dash" in faults[0] and field in faults[0], faults


def test_the_instructions_and_the_fault_line_name_the_same_substitutes_for_a_dash(content):
    [fault] = draft_faults(content, THEME, ENGLISH["wrong"](good_draft(content), LONG_DASHES[0]))
    substitutes = fault.split(": use ")[1].removesuffix(" instead")
    assert f"Use {substitutes} instead." in DRAFT_INSTRUCTIONS
    assert "hyphen" not in substitutes and "plain hyphen" not in DRAFT_INSTRUCTIONS


def test_russian_text_may_hold_a_long_dash(content):
    draft = spoil_mistake(good_draft(content), 1, what_ru="Ошибка — не та форма.", from_russian="В русском – иначе.")
    assert draft_faults(content, THEME, draft) == []


def test_several_faults_come_back_one_line_each(content):
    draft = spoil_mistake(faulty_draft(content), 0, right="")
    assert len(draft_faults(content, THEME, draft)) == 2


async def test_a_good_draft_becomes_notes_and_new_tags(content):
    draft = good_draft(content)
    ai = ScriptedAi()
    ai.push(Step.DRAFT, draft)
    notes, new_tags = await draft_notes(ai, content, THEME)
    expected = tuple(Mistake(m.tag, m.what_ru, m.what_en, m.wrong, m.right, m.from_russian) for m in draft.mistakes)
    entries = tuple(Contrast(entry.form, entry.tag) for entry in draft.contrast)
    assert entries == (Contrast("the past simple", "ps-for-pp"),)
    assert notes == WriterNotes(draft.type, draft.tests, expected, entries, tuple(draft.both_fine))
    assert new_tags == {NEW_TAG: FAMILY}
    [call] = ai.calls
    assert call.step == Step.DRAFT and call.schema is NotesDraft
    assert call.instructions == DRAFT_INSTRUCTIONS and call.prompt == draft_prompt(content, THEME)


async def test_a_faulty_draft_is_sent_back_once_with_its_faults(content):
    faults = draft_faults(content, THEME, faulty_draft(content))
    assert faults
    ai = ScriptedAi()
    ai.push(Step.DRAFT, faulty_draft(content), good_draft(content))
    notes, new_tags = await draft_notes(ai, content, THEME)
    assert len(ai.calls) == 2 and all(call.step == Step.DRAFT for call in ai.calls)
    assert ai.calls[0].prompt == draft_prompt(content, THEME)
    assert ai.calls[1].prompt == draft_prompt(content, THEME, faults, faulty_draft(content))
    assert all(fault in ai.calls[1].prompt for fault in faults)
    assert faulty_draft(content).model_dump_json() in ai.calls[1].prompt  # the retry sees the draft it mends
    assert new_tags == {NEW_TAG: FAMILY} and len(notes.mistakes) == 4


async def test_two_faulty_drafts_give_up(content):
    ai = ScriptedAi()
    last = spoil_mistake(good_draft(content), 0, wrong="")
    ai.push(Step.DRAFT, faulty_draft(content), last)
    with pytest.raises(DraftError) as raised:
        await draft_notes(ai, content, THEME)
    assert len(ai.calls) == DRAFT_ATTEMPTS
    assert THEME in str(raised.value)
    assert all(fault in str(raised.value) for fault in draft_faults(content, THEME, last))


async def test_a_refusal_counts_as_a_faulty_draft(content):
    ai = ScriptedAi()
    ai.push(Step.DRAFT, AiRefused("the answer does not fit NotesDraft"), good_draft(content))
    notes, new_tags = await draft_notes(ai, content, THEME)
    assert len(ai.calls) == 2 and "the answer does not fit NotesDraft" in ai.calls[1].prompt
    assert ai.calls[1].prompt == draft_prompt(
        content, THEME, ["no usable notes came back (the answer does not fit NotesDraft)"]
    )
    assert new_tags == {NEW_TAG: FAMILY} and len(notes.mistakes) == 4


async def test_two_refusals_give_up(content):
    ai = ScriptedAi()
    ai.push(Step.DRAFT, AiRefused("the model refused"), AiRefused("the model refused"))
    with pytest.raises(DraftError, match="the model refused"):
        await draft_notes(ai, content, THEME)
    assert len(ai.calls) == DRAFT_ATTEMPTS


async def test_another_ai_error_passes_through_at_once(content):
    ai = ScriptedAi()
    ai.push(Step.DRAFT, AiOutOfQuota("insufficient quota"))
    with pytest.raises(AiOutOfQuota):
        await draft_notes(ai, content, THEME)
    assert len(ai.calls) == 1


@pytest.mark.parametrize("theme_id", ["zz-no-such-theme", LAST_THEME])
async def test_a_theme_that_is_not_live_is_refused_before_any_call(content, theme_id):
    if theme_id == LAST_THEME:  # retire it
        live = [theme for theme in content.tmap.themes.values() if theme.id != LAST_THEME]
        themes = {**content.themes, LAST_THEME: replace(content.themes[LAST_THEME], retired=True)}
        content = replace(content, tmap=build_map(live, content.tmap.families), themes=themes)
    ai = ScriptedAi()
    with pytest.raises(KeyError):
        await draft_notes(ai, content, theme_id)
    with pytest.raises(KeyError):
        await revise_notes(ai, content, theme_id, notes_of(good_draft(content)), {}, [])
    assert ai.calls == []


async def test_what_is_drafted_can_be_stored(pool, content):
    ai = ScriptedAi()
    ai.push(Step.DRAFT, good_draft(content))
    notes, new_tags = await draft_notes(ai, content, THEME)
    async with pool.connection() as conn:
        stored = await set_notes(conn, THEME, notes, new_tags, T0)  # a NotesError would fail the test
    assert stored.themes[THEME].notes == notes and stored.tmap.owner(NEW_TAG) == THEME


async def test_drafted_contrast_entries_can_be_stored(pool, content):
    draft = another_contrast(good_draft(content), "the present simple", NEW_TAG)  # a new mistake may make one too
    assert draft_faults(content, THEME, draft) == []
    ai = ScriptedAi()
    ai.push(Step.DRAFT, draft)
    notes, new_tags = await draft_notes(ai, content, THEME)
    async with pool.connection() as conn:
        stored = await set_notes(conn, THEME, notes, new_tags, T0)  # a NotesError would fail the test
    entries = (Contrast("the past simple", "ps-for-pp"), Contrast("the present simple", NEW_TAG))
    assert notes.contrast == entries and stored.themes[THEME].notes == notes


def test_the_revise_prompt_holds_the_notes_the_doubts_and_the_theme(content):
    draft = good_draft(content)  # its last mistake is on NEW_TAG, which the content does not hold
    notes, new_tags = notes_of(draft), {NEW_TAG: FAMILY}
    doubted = draft.mistakes[1].tag
    doubts = [
        Doubt("mistake-real", f"{doubted}: wrong", "The wrong example is correct in some reading."),
        Doubt("narrow", "tests", "The tests name two choices."),
        Doubt("card", "rule card: trap", "The trap is not among the mistakes."),
    ]
    prompt = revise_prompt(content, THEME, notes, new_tags, doubts)
    plain = draft_prompt(holding(content, notes), THEME)
    assert prompt.startswith(plain)  # the theme, as a first draft gets it, its own tags described by these notes
    lines = prompt[len(plain) :].splitlines()
    assert draft.model_dump_json() in lines  # the notes as they stand, in the reply's shape: NEW_TAG with its family
    for doubt in doubts[:2]:
        at = lines.index(f"- item: {doubt.item}")
        assert lines[at + 1 : at + 3] == [f"  where: {doubt.where}", f"  why: {doubt.why}"]
    assert doubts[2].why not in prompt  # the rule card is not the reviser's to change
    [kept] = [line for line in lines if "no doubt is about" in line]
    listed = kept.split("its tag: ")[1].split(". ")[0].split(", ")
    assert listed == [mistake.tag for mistake in draft.mistakes if mistake.tag != doubted]  # NEW_TAG among them
    assert f"at least {MISTAKES[0]} mistakes" in prompt and "null" in prompt and "rule card" in prompt[len(plain) :]
    assert not any(dash in prompt[len(plain) :] for dash in LONG_DASHES)

    previous = faulty_draft(content)
    faults = draft_faults(content, THEME, previous)
    shown = revise_prompt(content, THEME, notes, new_tags, doubts, faults, previous)
    assert shown.startswith(prompt)  # sent back: the draft that was faulty, then its problems, at the end
    tail = shown[len(prompt) :].splitlines()
    numbered = next(line for line in tail if "from 1" in line)
    assert tail.index(previous.model_dump_json()) < tail.index(numbered) < tail.index(f"- {faults[0]}")
    assert tail[-1] == f"- {faults[-1]}"


def test_the_reviser_may_leave_an_own_tag_without_its_mistake_and_never_reuses_a_doubted_tag(content):
    """The instructions ask for a mistake on each of the theme's own tags; the revise prompt settles the case of a
    doubted mistake that carries one."""
    notes = notes_of(good_draft(content))
    own = notes.mistakes[0].tag
    assert content.tmap.owner(own) == THEME
    assert "the notes hold a mistake for each of them" in DRAFT_INSTRUCTIONS  # the rule the prompt makes way in
    doubt = Doubt("mistake-real", f"{own}: wrong", "The wrong example is correct in some reading.")
    lines = revise_prompt(content, THEME, notes, {NEW_TAG: FAMILY}, [doubt]).splitlines()
    [rule] = [line for line in lines if "own tags" in line]
    for fact in [
        "Your instructions ask for a mistake on each of the theme's own tags",
        "an own tag whose mistake you give another tag, replace or leave out may be left without one",
        "takes a tag that names it, a listed one or a new one, never the doubted mistake's tag",
    ]:
        assert fact in rule, fact


def test_the_reviser_sees_the_own_tags_described_as_the_auditor_does(content):
    """On a second round the stored notes are older than those under revision: both models see the latter."""
    stored = notes_for(content, THEME)
    own = stored.mistakes[0].tag
    assert content.tmap.owner(own) == THEME
    first = replace(stored.mistakes[0], what_en="The revised description.")
    revised = replace(stored, mistakes=(first, *stored.mistakes[1:]))
    content = holding(content, stored)
    doubt = Doubt("narrow", "tests", "The tests name two choices.")
    lines = revise_prompt(content, THEME, revised, {}, [doubt]).splitlines()
    line = next(line for line in lines if line.startswith(f"- {own} "))
    assert line.endswith(": The revised description.") and stored.mistakes[0].what_en not in line
    tags = lines[lines.index("Tags this theme may use, with the family of each and the theme that owns it:") + 1 :]
    tags = tags[: tags.index("")]
    assert own in {tag.split()[1] for tag in tags}
    assert all(tag in audit_prompt(content, THEME, revised).splitlines() for tag in tags)


async def test_a_revised_draft_can_be_stored(pool, content):
    draft = good_draft(content)
    notes, new_tags = notes_of(draft), {NEW_TAG: FAMILY}
    doubt = Doubt("right-right", f"{draft.mistakes[1].tag}: right", "The corrected example is unnatural.")
    revision = spoil_mistake(draft, 1, right="She goes there every week.")
    ai = ScriptedAi()
    ai.push(Step.DRAFT, revision)
    revised, revised_tags = await revise_notes(ai, content, THEME, notes, new_tags, [doubt])
    assert (revised, revised_tags) == (notes_of(revision), {NEW_TAG: FAMILY})  # the new tag keeps its family
    [call] = ai.calls
    assert call.step == Step.DRAFT and call.schema is NotesDraft and call.instructions == DRAFT_INSTRUCTIONS
    assert call.prompt == revise_prompt(content, THEME, notes, new_tags, [doubt])
    async with pool.connection() as conn:
        stored = await set_notes(conn, THEME, revised, revised_tags, T0)  # a NotesError would fail the test
    assert stored.themes[THEME].notes == revised and stored.tmap.owner(NEW_TAG) == THEME


async def test_a_refused_revision_counts_as_a_faulty_one(content):
    draft = good_draft(content)
    notes, new_tags = notes_of(draft), {NEW_TAG: FAMILY}
    doubt = Doubt("narrow", "tests", "The tests name two choices.")
    ai = ScriptedAi()
    ai.push(Step.DRAFT, AiRefused("the model refused"), draft)
    assert await revise_notes(ai, content, THEME, notes, new_tags, [doubt]) == (notes, new_tags)
    told = ["no usable notes came back (the model refused)"]
    assert ai.calls[1].prompt == revise_prompt(content, THEME, notes, new_tags, [doubt], told)
    refusing = ScriptedAi()
    refusing.push(Step.DRAFT, AiRefused("the model refused"), AiRefused("the model refused"))
    with pytest.raises(DraftError, match="the model refused"):
        await revise_notes(refusing, content, THEME, notes, new_tags, [doubt])
    assert len(refusing.calls) == DRAFT_ATTEMPTS
