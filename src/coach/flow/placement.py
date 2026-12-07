"""The placement test (§10): ten adaptive questions, each edited into the message of the one before, then the result
with a line for every question he missed. A first run gives him his notebook and the first session; a retake moves his
level only when it may be set. He who left mid-test gets a menu: finish the test, start from the estimate so far or,
before any answer of a first run, start at the level he named or pick one.

Every engine call on his notebook assigns ``tx.nb`` and is logged under its own name."""

import html
from collections.abc import Mapping
from datetime import datetime

from coach.content.model import PlacementQuestion
from coach.engine.effects import Effect
from coach.engine.levels import Level
from coach.engine.notebook import Outcome, ThemeState
from coach.engine.placement import PlacementItem, estimate_rounded_down, next_item, record, result, start
from coach.engine.placement import marks as placement_marks
from coach.engine.rules import RULES
from coach.engine.session import can_set_level, new_notebook, set_level
from coach.flow import daily
from coach.flow.out import Button, Edit, Out, Screen, Send, Toast
from coach.render import texts_ru
from coach.render.callbacks import Plc
from coach.store import placement_runs
from coach.store.content import placement_pool
from coach.store.learners import LearnerTx
from coach.store.placement_runs import Run

_FIRST, _RETAKE = "first", "retake"  # the kinds of run
_DONT_KNOW = 9  # the option index of "I don't know"
_MENU = 0  # the question number of the resume menu's buttons
_CONTINUE, _ESTIMATE, _DECLARED, _PICK = 0, 1, 2, 3  # the resume menu's choices
_PICKED = 10  # a level picked on the menu is the choice _PICKED + level
_LETTERS = "ABCD"
_BUTTON_TEXT = 20  # as in exercise.question_screen: a longer option is listed and answered with its letter


async def begin(tx: LearnerTx, now: datetime, *, kind: str = _FIRST) -> list[Out]:
    """Start a run of ``kind`` and ask its first question; with a run already open, the resume menu. A first run, taken
    before he has a notebook, moves his onboarding to the placement step; a retake needs his notebook. The prior is the
    unbiased one even when he named a level: a declared prior places learners too high."""
    if await placement_runs.open_run(tx) is not None:
        return await resume(tx, now)
    if kind == _FIRST:
        tx.update(onboarding_step="placement", onboarding_at=now)
        tx.event("onboarding_step", step="placement")
    pl = start(None)
    run = await placement_runs.create(tx, kind, pl)
    questions = await _questions(tx)
    item = next_item(pl, await _items(tx, kind, questions))
    assert item is not None, "the placement pool holds a question he has not seen"
    await placement_runs.save(tx, run.id, pl, item.id)
    return [Send(_question_screen(run.id, 1, questions[item.id]))]


async def resume(tx: LearnerTx, now: datetime) -> list[Out]:
    """The menu of his open run, one choice per row: finish the test, then, with answers, start from the estimate so
    far; before any answer of a first run, start at the level he named, when he named one, or pick a level. With no run
    open, a new first run."""
    run = await placement_runs.open_run(tx)
    if run is None:
        return await begin(tx, now)
    rows = [_choice(run.id, texts_ru.PLACEMENT_BTN_CONTINUE, _CONTINUE)]
    answered = len(run.pl.answers)
    if answered:
        text = texts_ru.PLACEMENT_RESUME.format(answered=answered, total=RULES.placement_questions)
        estimate = estimate_rounded_down(run.pl).label
        rows.append(_choice(run.id, texts_ru.PLACEMENT_BTN_ESTIMATE.format(level=estimate), _ESTIMATE))
    else:
        text = texts_ru.PLACEMENT_RESUME_EMPTY
        if run.kind == _FIRST:  # a retake with no answers offers to continue only
            declared = tx.learner.declared_level
            if declared is not None:
                rows.append(_choice(run.id, texts_ru.PLACEMENT_BTN_DECLARED.format(level=declared.label), _DECLARED))
            rows.append(_choice(run.id, texts_ru.PLACEMENT_BTN_PICK, _PICK))
    return [Send(Screen(text, tuple(rows)))]


async def answer(tx: LearnerTx, now: datetime, run_id: int, question: int, option: int, message_id: int) -> list[Out]:
    """His tap on ``option`` (9 for "I don't know") of question ``question`` of run ``run_id``, in the message
    ``message_id``; question 0 is the resume menu. An answer to the open question is recorded and the next question
    edited into the message, or after the last one the result. A tap on the question before the open one (a doubled
    tap, or an edit that was lost) edits the open one in again; any other tap is an old button."""
    run = await placement_runs.open_run(tx)
    if run is None or run.id != run_id:
        return [Toast(texts_ru.TOAST_OLD_BUTTON)]
    if question == _MENU:
        return await _menu(tx, now, run, option, message_id)
    n = len(run.pl.answers) + 1
    if run.open_item is None or question not in (n, n - 1):  # n - 1 is never 0 here: that is the menu
        return [Toast(texts_ru.TOAST_OLD_BUTTON)]
    questions = await _questions(tx)
    asked = questions[run.open_item]
    if question == n - 1:  # a doubled tap, or the edit to the open question was lost: nothing is recorded
        return [Edit(message_id, _question_screen(run.id, n, asked))]
    if option != _DONT_KNOW and not 0 <= option < len(asked.options):
        return [Toast(texts_ru.TOAST_OLD_BUTTON)]
    if option == _DONT_KNOW:
        outcome, tag = Outcome.DONT_KNOW, None
    elif asked.options[option].right:
        outcome, tag = Outcome.RIGHT, None
    else:
        outcome, tag = Outcome.WRONG, asked.options[option].tag
    pl = record(run.pl, asked.item, outcome, tag)
    item = next_item(pl, await _items(tx, run.kind, questions))
    await placement_runs.save(tx, run.id, pl, None if item is None else item.id)
    if run.kind == _FIRST:
        tx.update(onboarding_at=now)
    if item is not None:
        return [Edit(message_id, _question_screen(run.id, n + 1, questions[item.id]))]
    return _edited(await finish(tx, now), message_id)


async def finish(tx: LearnerTx, now: datetime) -> list[Out]:
    """End his open run: at its result when the test ran out, else at the estimate so far rounded down. A first run's
    answers mark the themes below that level (§10); a retake's mark nothing."""
    run = await placement_runs.open_run(tx)
    assert run is not None, "only an open run is finished"
    level = result(run.pl) if run.open_item is None else estimate_rounded_down(run.pl)
    marks = placement_marks(run.pl, level, tx.content.tmap) if run.kind == _FIRST else {}
    return await _place(tx, now, run, level, marks, by_test=True)


async def _menu(tx: LearnerTx, now: datetime, run: Run, option: int, message_id: int) -> list[Out]:
    """A choice on the resume menu of ``run``; one it does not offer is an old button."""
    answered = len(run.pl.answers)
    skippable = run.kind == _FIRST and not answered  # a first run may be left for a level of his own before any answer
    declared = tx.learner.declared_level
    if option == _CONTINUE and run.open_item is not None:
        open_question = (await _questions(tx))[run.open_item]
        return [Edit(message_id, _question_screen(run.id, answered + 1, open_question))]
    if option == _ESTIMATE and answered:
        return _edited(await finish(tx, now), message_id)
    if option == _DECLARED and skippable and declared is not None:
        return _edited(await _place(tx, now, run, declared, {}, by_test=False), message_id)
    if option == _PICK and skippable:
        levels = tuple(_choice(run.id, level.label, _PICKED + level) for level in Level if level <= Level.C1)
        return [Edit(message_id, Screen(texts_ru.PLACEMENT_PICK_LEVEL, levels))]
    if skippable and _PICKED <= option <= _PICKED + Level.C1:
        return _edited(await _place(tx, now, run, Level(option - _PICKED), {}, by_test=False), message_id)
    return [Toast(texts_ru.TOAST_OLD_BUTTON)]


async def _place(
    tx: LearnerTx, now: datetime, run: Run, level: Level, marks: Mapping[str, ThemeState], *, by_test: bool
) -> list[Out]:
    """End ``run`` at ``level``, which the test measured (``by_test``) or he chose. The result comes first; then a first
    run gives him a notebook at ``level`` with ``marks`` and the first session, and a retake moves his level there when
    it may be set, with the message of the change."""
    await placement_runs.finish(tx, run.id, level)
    declared = tx.learner.declared_level
    tx.update(last_placement_at=now)
    tx.event(
        "placement_finished",
        run_id=run.id,
        kind=run.kind,
        level=level.label,
        answers=len(run.pl.answers),
        declared=None if declared is None else declared.label,
    )
    tmap = tx.content.tmap
    if not by_test:
        parts = [texts_ru.PLACEMENT_CHOSEN.format(level=level.label)]
    elif run.kind == _FIRST:
        parts = [texts_ru.PLACEMENT_RESULT.format(level=level.label)]
        if declared is not None and declared is not level:
            parts.append(texts_ru.PLACEMENT_DECLARED.format(declared=declared.label, level=level.label))
    else:
        parts = [texts_ru.PLACEMENT_RETAKE_RESULT.format(level=level.label)]
    effects: list[Effect] = []
    if run.kind == _RETAKE:
        nb = tx.nb
        assert nb is not None, "a retake is taken by a learner with a notebook"
        if can_set_level(nb, tmap, level):
            tx.nb, effects = set_level(nb, tmap, level)
            tx.call("set_level", level=int(level))
            tx.event("level_changed", old=int(nb.level), new=int(level), cause="retake")
        elif level == nb.level:
            parts.append(texts_ru.PLACEMENT_RETAKE_SAME.format(level=level.label))
        else:
            parts.append(texts_ru.PLACEMENT_RETAKE_DONE.format(level=level.label, current=nb.level.label))
    parts += await _missed(tx, run)
    shown = Send(Screen("\n\n".join(parts)))
    if run.kind == _RETAKE:
        return [shown, *await daily.present_effects(tx, effects, cause="set_level")]
    tx.nb = new_notebook(level, tmap, marks=marks)
    tx.call("new_notebook", level=int(level), marks={theme_id: state.value for theme_id, state in marks.items()})
    tx.update(onboarding_step="first_session", onboarding_at=now)
    tx.event("onboarding_step", step="first_session")
    return [shown, *await daily.serve_next(tx, now)]


async def _missed(tx: LearnerTx, run: Run) -> list[str]:
    """The part of the result on the questions he missed: a header and a line for each, in the order asked, with the
    right option and why it is right; nothing when he missed none."""
    questions = await _questions(tx)
    english = tx.learner.explain_lang == "en"
    lines = []
    for given in run.pl.answers:
        if given.outcome is Outcome.RIGHT:
            continue
        missed = questions[given.item.id]
        right = next(o for o in missed.options if o.right)
        lines.append(
            texts_ru.PLACEMENT_MISSED_LINE.format(
                sentence=html.escape(missed.sentence),
                right=html.escape(right.text),
                why=html.escape(right.why_en if english else right.why_ru),
            )
        )
    return ["\n".join([texts_ru.PLACEMENT_MISSED_HEADER, *lines])] if lines else []


async def _questions(tx: LearnerTx) -> dict[str, PlacementQuestion]:
    """The whole placement pool, held back or not, by item id: every answer is graded against it."""
    return {q.item.id: q for q in await placement_pool(tx.conn)}


async def _items(tx: LearnerTx, kind: str, questions: Mapping[str, PlacementQuestion]) -> list[PlacementItem]:
    """The items a run of ``kind`` draws from (§10): a first run's are those not held back, a retake's those he has
    never seen in any run."""
    if kind == _FIRST:
        return [q.item for q in questions.values() if not q.held_back]
    seen = await placement_runs.seen_items(tx)
    return [q.item for q in questions.values() if q.item.id not in seen]


def _question_screen(run_id: int, n: int, question: PlacementQuestion) -> Screen:
    """Question ``n`` of the run: the calibration line, the sentence and the options laid out as an exercise's, each
    answered with ``Plc(run_id, n, option)``, then "I don't know" on a row of its own."""
    parts = [texts_ru.PLACEMENT_QUESTION.format(n=n, total=RULES.placement_questions), html.escape(question.sentence)]
    options = question.options
    rows: list[tuple[Button, ...]]
    if any(len(o.text) > _BUTTON_TEXT for o in options):
        parts.append("\n".join(f"{letter}) {html.escape(o.text)}" for letter, o in zip(_LETTERS, options)))
        letters = _LETTERS[: len(options)]
        rows = [tuple(Button(letter, Plc(r=run_id, q=n, o=i).pack()) for i, letter in enumerate(letters))]
    else:
        rows = [(Button(o.text, Plc(r=run_id, q=n, o=i).pack()),) for i, o in enumerate(options)]
    rows.append((Button(texts_ru.BUTTON_DONT_KNOW, Plc(r=run_id, q=n, o=_DONT_KNOW).pack()),))
    return Screen("\n\n".join(parts), tuple(rows))


def _choice(run_id: int, text: str, option: int) -> tuple[Button, ...]:
    """A row of the resume menu holding one choice."""
    return (Button(text, Plc(r=run_id, q=_MENU, o=option).pack()),)


def _edited(outs: list[Out], message_id: int) -> list[Out]:
    """``outs`` with the first, the result, edited into the tapped message instead of sent."""
    first = outs[0]
    assert isinstance(first, Send), "a placement's outs begin with its result"
    return [Edit(message_id, first.screen), *outs[1:]]
