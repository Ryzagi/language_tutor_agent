"""The placement test (§10): ten adaptive questions, each edited into the message of the one before, then the result
with a line for every question he missed. A first run gives him his notebook and moves his onboarding on to the setup
(questions a day, zone, time), after which his first session starts; a retake moves his level only when it may be set.
He who left mid-test gets a menu: finish the test, start from the estimate so far or, before any answer of a first run,
start at the level he named or pick one. A run that refers to a question or a theme the content no longer holds is
dropped, whatever he asked of it, and the test is offered again as to one who had not begun it (``_outdated``).

The questions are on the topics he picked (founder, 2027-01-01): exercises of the stock on each of them in turn, at the
level the test asks at next (``coach.store.topic_questions``). The test's own questions, which are about everyday things,
are asked on the turn of a bit of everything, where he picked that, and where his topics have nothing at that level
(``_next``). Both are graded alike.

They are in the language he learns. A tap reads the pool of the test's own without its texts (``_pool``) and the texts
of the one or two questions it grades and shows, since all of them are hundreds of kilobytes. A course that ends below
C1 places nobody above its last level (``highest``), and one with few themes asks as many questions as the test's own
have themes (``length``).

Every engine call on his notebook assigns ``tx.nb`` and is logged under its own name. Every interface text is in his
language (``texts.of``); the questions and why an answer is right (``explain_lang``) stay as they are.

The phone app takes the test by the same functions, with a ``message_id`` of None: there is no message to edit, and it
draws the question itself (``open_question``)."""

import html
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from types import ModuleType

from coach.content.languages import level_label
from coach.content.model import Content, PlacementQuestion
from coach.engine.courses import start_course, untouched
from coach.engine.effects import Effect
from coach.engine.levels import Level
from coach.engine.notebook import Outcome, ThemeState
from coach.engine.placement import (
    Placement,
    PlacementItem,
    estimate_rounded_down,
    next_item,
    next_level,
    record,
    result,
    start,
)
from coach.engine.placement import marks as placement_marks
from coach.engine.rules import RULES
from coach.engine.session import can_set_level, set_level
from coach.flow import away, daily
from coach.flow.out import BLUE, QUESTION, Button, Edit, Out, Screen, Send, Toast
from coach.render import markup, texts
from coach.render.callbacks import Plc, Prof
from coach.render.exercise import option_html, option_rows, question_body, reading_open
from coach.store import outbox, placement_runs, topic_questions
from coach.store.content import STOCK, PooledItem, placement_items, placement_questions
from coach.store.learners import LearnerTx
from coach.store.placement_runs import Run
from coach.store.stock import GENERAL

_FIRST, _RETAKE = "first", "retake"  # the kinds of run
COURSE = "course"  # and the first one of a language he added later: he has a notebook there, begun from zero
DONT_KNOW = 9  # the option index of "I don't know"
MENU = 0  # the question number of the resume menu's buttons
_CONTINUE, ESTIMATE, _DECLARED, _PICK = 0, 1, 2, 3  # the resume menu's choices
_PICKED = 10  # a level picked on the menu is the choice _PICKED + level
_MISSED_SHOWN = 2  # the result lists this many missed questions open; more are folded


@dataclass(frozen=True)
class OpenQuestion:
    """The question his test waits to have answered."""

    run_id: int
    n: int  # from 1
    total: int
    question: PlacementQuestion


def _texts(tx: LearnerTx) -> ModuleType:
    """His texts, in his interface language."""
    return texts.of(tx.learner.language_code)


def highest(content: Content) -> Level:
    """The highest level the test, or a level named or picked, may place him at: C1, or the last level of his course."""
    return min(content.tmap.highest() or Level.A0, Level.C1)


async def length(tx: LearnerTx, lang: str | None = None) -> int:
    """How many questions a first run asks in his course, or in that of ``lang``. 0: the course has no test."""
    return _total(_FIRST, await _pool(tx, lang))


async def begin(tx: LearnerTx, now: datetime, *, kind: str = _FIRST) -> list[Out]:
    """Start a run of ``kind`` and ask its first question; with a run already open, the resume menu. A first run, taken
    before he has a notebook, moves his onboarding to the placement step; a retake needs his notebook. The prior is the
    unbiased one even when he named a level: a declared prior places learners too high."""
    open_run = await placement_runs.open_run(tx)
    if open_run is not None:
        if not await _outdated(tx, open_run, await _pool(tx)):
            return await resume(tx, now)
        await placement_runs.drop(tx, open_run.id)  # he asks for a test: a new one, without a word
    if kind == _FIRST:
        tx.update(onboarding_step="placement", onboarding_at=now)
        tx.event("onboarding_step", step="placement")
    run, pool = await placement_runs.create(tx, kind, start(None)), await _pool(tx)
    item = await _next(tx, run, run.pl, pool)
    assert item is not None, "a run begins only in a course with placement questions (``length``)"
    await placement_runs.save(tx, run.id, run.pl, item.id)
    first = _question_screen(run.id, 1, await _question(tx, item.id), _texts(tx), _total(kind, pool))
    return [Send(first, about=QUESTION)]


async def resume(tx: LearnerTx, now: datetime) -> list[Out]:
    """The menu of his open run, one choice per row: finish the test, then, with answers, start from the estimate so
    far; before any answer of a first run, start at the level he named, when he named one, or pick a level. With no run
    open, a new first run."""
    run = await placement_runs.open_run(tx)
    if run is None:
        return await begin(tx, now)
    pool = await _pool(tx)
    if await _outdated(tx, run, pool):
        return await _dropped(tx, now, run)
    t = _texts(tx)
    rows = [_choice(run.id, t.PLACEMENT_BTN_CONTINUE, _CONTINUE, BLUE)]
    answered = len(run.pl.answers)
    if answered:
        text = t.PLACEMENT_RESUME.format(answered=answered, total=_total(run.kind, pool))
        estimate = level_label(tx.learner.lang, min(estimate_rounded_down(run.pl), highest(tx.content)))
        rows.append(_choice(run.id, t.PLACEMENT_BTN_ESTIMATE.format(level=estimate), ESTIMATE))
    else:
        text = t.PLACEMENT_RESUME_EMPTY
        if run.kind == _FIRST:  # a retake with no answers offers to continue only
            declared = declared_level(tx)
            if declared is not None:
                rows.append(
                    _choice(
                        run.id, t.PLACEMENT_BTN_DECLARED.format(level=level_label(tx.learner.lang, declared)), _DECLARED
                    )
                )
            rows.append(_choice(run.id, t.PLACEMENT_BTN_PICK, _PICK))
    return [Send(Screen(text, tuple(rows)), about=QUESTION)]


async def open_question(tx: LearnerTx) -> OpenQuestion | None:
    """The question of his open run; None with no run open, or one the content has moved on from (``_outdated``)."""
    run = await placement_runs.open_run(tx)
    if run is None or run.open_item is None:
        return None
    pool = await _pool(tx)
    if await _outdated(tx, run, pool):
        return None
    run, question = await _to_show(tx, run, pool)
    return OpenQuestion(run.id, len(run.pl.answers) + 1, _total(run.kind, pool), question)


async def result_again(tx: LearnerTx, run: Run) -> str:
    """The result of ``run``, a test that has ended: its level and what he missed, for the phone app when what it was
    told the first time was lost on its way."""
    assert run.result_level is not None, "a run that has ended has its result"
    t = _texts(tx)
    told = t.PLACEMENT_RETAKE_RESULT if run.kind == _RETAKE else t.PLACEMENT_RESULT
    parts = [told.format(level=level_label(tx.learner.lang, run.result_level)), *await _missed(tx, run)]
    return "\n\n".join(parts)


async def answer(
    tx: LearnerTx, now: datetime, run_id: int, question: int, option: int, message_id: int | None
) -> list[Out]:
    """His tap on ``option`` (9 for "I don't know") of question ``question`` of run ``run_id``, in the message
    ``message_id``; question 0 is the resume menu. An answer to the open question is recorded and the next question
    edited into the message, or after the last one the result. A tap on the question before the open one (a doubled
    tap, or an edit that was lost) edits the open one in again; any other tap is an old button."""
    t = _texts(tx)
    run = await placement_runs.open_run(tx)
    if run is None or run.id != run_id:
        return [Toast(t.TOAST_OLD_BUTTON)]
    if tx.course_away and tx.nb is not None:  # a retake waits with his notebook until the course is back
        return away.told(tx)
    pool = await _pool(tx)
    if await _outdated(tx, run, pool):
        return _edited(await _dropped(tx, now, run), message_id)
    if question == MENU:
        return await _menu(tx, now, run, pool, option, message_id)
    n = len(run.pl.answers) + 1
    if run.open_item is None or question not in (n, n - 1):  # n - 1 is never 0 here: that is the menu
        return [Toast(t.TOAST_OLD_BUTTON)]
    total = _total(run.kind, pool)
    if question == n - 1:  # a doubled tap, or the edit to the open question was lost: nothing is recorded
        again, asked = await _to_show(tx, run, pool)
        return [_shown(message_id, _question_screen(again.id, n, asked, t, total))]
    asked = await _question(tx, run.open_item)
    if option != DONT_KNOW and not 0 <= option < len(asked.options):
        return [Toast(t.TOAST_OLD_BUTTON)]
    if option == DONT_KNOW:
        outcome, tag = Outcome.DONT_KNOW, None
    elif asked.options[option].right:
        outcome, tag = Outcome.RIGHT, None
    else:
        outcome, tag = Outcome.WRONG, asked.options[option].tag
    pl = record(run.pl, asked.item, outcome, tag, options=len(asked.options))
    item = await _next(tx, run, pl, pool)
    await placement_runs.save(tx, run.id, pl, None if item is None else item.id)
    if run.kind == _FIRST:
        tx.update(onboarding_at=now)
    if item is not None:
        return [_shown(message_id, _question_screen(run.id, n + 1, await _question(tx, item.id), t, total))]
    return _edited(await finish(tx, now), message_id)


async def _outdated(tx: LearnerTx, run: Run, pool: Mapping[str, PooledItem]) -> bool:
    """``run`` refers to a question that is neither in ``pool``, the pool as it is now, nor in the stock, or to a theme
    the map has lost: it can be neither shown, nor finished, nor explained."""
    known = {item_id for item_id, pooled in pool.items() if pooled.item.theme_id in tx.content.tmap.themes}
    named = {given.item.id for given in run.pl.answers} | ({run.open_item} if run.open_item is not None else set())
    return not named <= known | await topic_questions.known(tx, named)


async def _dropped(tx: LearnerTx, now: datetime, run: Run) -> list[Out]:
    """``run`` dropped, with why. A first run's learner chooses the way to his level again; after a retake he may begin
    another at once."""
    t = _texts(tx)
    told = t.PLACEMENT_DROPPED
    if run.kind == _FIRST:
        from coach.flow import onboarding  # onboarding imports this module

        if tx.course_away:  # a tap on a question of a language that is gone: his step says what now
            return await onboarding.start(tx, now, new=False)
        return [Send(Screen(told)), *await onboarding.level_again(tx, now)]
    await placement_runs.drop(tx, run.id)
    tx.update(last_placement_at=None)
    again = Button(t.PROFILE_BUTTON_RETAKE, Prof(k="retake", v="1").pack())
    return [Send(Screen(told, ((again,),)))]


async def forget(tx: LearnerTx) -> None:
    """Drop his open run, if any, and the level he named: he is as one who has begun neither way to his level."""
    run = await placement_runs.open_run(tx)
    if run is not None:
        await placement_runs.drop(tx, run.id)
    tx.update(declared_level=None)


async def finish(tx: LearnerTx, now: datetime) -> list[Out]:
    """End his open run: at its result when the test ran out, else at the estimate so far rounded down, and never
    above the last level of his course. A first run's answers mark the themes below that level (§10); a retake's mark
    nothing."""
    run = await placement_runs.open_run(tx)
    assert run is not None, "only an open run is finished"
    measured = result(run.pl) if run.open_item is None else estimate_rounded_down(run.pl)
    level = min(measured, highest(tx.content))
    marks = placement_marks(run.pl, level, tx.content.tmap) if run.kind != _RETAKE else {}
    return await _place(tx, now, run, level, marks, by_test=True)


async def _menu(
    tx: LearnerTx, now: datetime, run: Run, pool: Mapping[str, PooledItem], option: int, message_id: int | None
) -> list[Out]:
    """A choice on the resume menu of ``run``; one it does not offer is an old button."""
    t = _texts(tx)
    answered = len(run.pl.answers)
    skippable = run.kind == _FIRST and not answered  # a first run may be left for a level of his own before any answer
    declared, top = declared_level(tx), highest(tx.content)
    if option == _CONTINUE and run.open_item is not None:
        run, asked = await _to_show(tx, run, pool)
        return [_shown(message_id, _question_screen(run.id, answered + 1, asked, t, _total(run.kind, pool)))]
    if option == ESTIMATE and answered:
        return _edited(await finish(tx, now), message_id)
    if option == _DECLARED and skippable and declared is not None:
        return _edited(await _place(tx, now, run, declared, {}, by_test=False), message_id)
    if option == _PICK and skippable:
        levels = tuple(
            _choice(run.id, level_label(tx.learner.lang, level), _PICKED + level) for level in Level if level <= top
        )
        return [_shown(message_id, Screen(t.PLACEMENT_PICK_LEVEL, levels))]
    if skippable and _PICKED <= option <= _PICKED + top:
        return _edited(await _place(tx, now, run, Level(option - _PICKED), {}, by_test=False), message_id)
    return [Toast(t.TOAST_OLD_BUTTON)]


def declared_level(tx: LearnerTx) -> Level | None:
    """The level he named, or the last of his course when that is lower; None when he named none."""
    declared = tx.learner.declared_level
    return None if declared is None else min(declared, highest(tx.content))


async def _place(
    tx: LearnerTx, now: datetime, run: Run, level: Level, marks: Mapping[str, ThemeState], *, by_test: bool
) -> list[Out]:
    """End ``run`` at ``level``, which the test measured (``by_test``) or he chose. The result comes first; a first run
    gives him a notebook at ``level`` with ``marks`` and his first question (``onboarding.begin_setup``), that of
    a language added later a notebook like it and the first question, as long as he has answered none there, and a
    retake moves his level there when it may be set, with the message of the change."""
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
    tmap, t = tx.content.tmap, _texts(tx)
    named = level_label(tx.learner.lang, level)  # as his course names it
    if not by_test:
        parts = [t.PLACEMENT_CHOSEN.format(level=named)]
    elif run.kind != _RETAKE:
        parts = [t.PLACEMENT_RESULT.format(level=named)]
        if declared is not None and declared is not level:
            parts.append(t.PLACEMENT_DECLARED.format(declared=level_label(tx.learner.lang, declared), level=named))
    else:
        parts = [t.PLACEMENT_RETAKE_RESULT.format(level=named)]
    effects: list[Effect] = []
    if run.kind == COURSE and tx.nb is not None and untouched(tx.nb):  # the course from zero gives way to this one
        await outbox.withdraw_questions(tx)
        tx.nb = start_course(level, tmap, tx.nb, marks=marks)
        tx.call(
            "start_course",
            lang=tx.learner.lang,
            level=int(level),
            marks={theme_id: state.value for theme_id, state in marks.items()},
        )
        told = Send(Screen("\n\n".join([*parts, *await _missed(tx, run)])))
        return [told] if tx.nb.paused else [told, *await daily.serve_next(tx, now, resend=True)]
    if run.kind != _FIRST:
        nb = tx.nb
        assert nb is not None, "a retake is taken by a learner with a notebook"
        if can_set_level(nb, tmap, level):
            tx.nb, effects = set_level(nb, tmap, level)
            tx.call("set_level", level=int(level))
            tx.event("level_changed", old=int(nb.level), new=int(level), cause="retake")
        elif level == nb.level:
            parts.append(t.PLACEMENT_RETAKE_SAME.format(level=named))
        else:
            parts.append(t.PLACEMENT_RETAKE_DONE.format(level=named, current=level_label(tx.learner.lang, nb.level)))
    parts += await _missed(tx, run)
    if run.kind != _FIRST:
        return [Send(Screen("\n\n".join(parts))), *await daily.present_effects(tx, effects, cause="set_level")]
    from coach.flow import onboarding  # onboarding imports this module

    return await onboarding.begin_setup(tx, now, level, parts, marks)


async def _missed(tx: LearnerTx, run: Run) -> list[str]:
    """The part of the result on the questions he missed: a header and a line for each, in the order asked, with the
    sentence and its gap, the right option in bold and why it is right, folded once there are more than
    ``_MISSED_SHOWN`` lines; nothing when he missed none. One that names a game has no line where names are hidden."""
    ids = [given.item.id for given in run.pl.answers if given.outcome is not Outcome.RIGHT]
    questions, t = await _questions(tx, ids, shown=True), _texts(tx)
    english = tx.learner.explain_lang == "en"
    lines = []
    for missed in (questions[item_id] for item_id in ids if item_id in questions):
        right = next(o for o in missed.options if o.right)
        lines.append(
            t.PLACEMENT_MISSED_LINE.format(
                sentence=markup.sentence(missed.sentence),
                right=option_html(right),
                why=html.escape(right.why_en if english else right.why_ru),
            )
        )
    return [markup.section(t.PLACEMENT_MISSED_HEADER, lines, fold_over=_MISSED_SHOWN)] if lines else []


async def _pool(tx: LearnerTx, lang: str | None = None) -> dict[str, PooledItem]:
    """The whole placement pool of ``lang``, by default the language he learns, held back or not, by item id. It is read
    once in a transaction, whose steps all ask for it."""
    lang = lang or tx.learner.lang
    if lang not in tx.test_items:
        tx.test_items[lang] = await placement_items(tx.conn, lang)
    return tx.test_items[lang]


async def _questions(tx: LearnerTx, ids: Sequence[str], *, shown: bool = False) -> dict[str, PlacementQuestion]:
    """The questions of these items, the test's own and exercises of the stock, with their texts. ``shown``: without
    those that name a game where names are hidden."""
    own = [item_id for item_id in ids if not item_id.startswith(STOCK)]
    questions = await placement_questions(tx.conn, own) if own else {}
    return {**questions, **await topic_questions.read(tx, ids, shown=shown)}


async def _question(tx: LearnerTx, item_id: str) -> PlacementQuestion:
    return (await _questions(tx, (item_id,)))[item_id]


async def _to_show(tx: LearnerTx, run: Run, pool: Mapping[str, PooledItem]) -> tuple[Run, PlacementQuestion]:
    """The open question of ``run``, with the run it is asked in now: one that names a game, picked where names are
    shown, gives way to another where they are hidden (``placement_runs.renew``)."""
    assert run.open_item is not None, "only an open question is shown"
    shown = await _questions(tx, (run.open_item,), shown=True)
    if run.open_item in shown:
        return run, shown[run.open_item]
    item = await _next(tx, run, run.pl, pool)
    assert item is not None, "a question was open, so the test is not over"
    return await placement_runs.renew(tx, run, item.id), await _question(tx, item.id)


async def _next(tx: LearnerTx, run: Run, pl: Placement, pool: Mapping[str, PooledItem]) -> PlacementItem | None:
    """What ``run`` asks once it stands at ``pl``, or None when it is over: an exercise on the topic whose turn it is, at
    the level closest to his, on a theme the run has not asked about; on the turn of a bit of everything, and where the
    stock has none for him, one of the test's own questions."""
    if len(pl.answers) >= _total(run.kind, pool):
        return None
    own = next_item(pl, await _items(tx, run.kind, pool, pl))
    assert own is not None, "a run asks no more questions than its own ones have themes"
    turns = topic_questions.turns(tx)
    turn = turns[len(pl.answers) % len(turns)] if turns else GENERAL
    level = next_level(pl, {pooled.item.level for pooled in pool.values()})
    if turn == GENERAL and own.level is level:
        return own
    asked = {answer.item.theme_id for answer in pl.answers}
    themes = [theme.id for theme in tx.content.tmap.at(level) if theme.id not in asked]
    return await topic_questions.pick(tx, run.id, themes, turn) or own


async def _items(tx: LearnerTx, kind: str, pool: Mapping[str, PooledItem], pl: Placement) -> list[PlacementItem]:
    """The items a run of ``kind`` that stands at ``pl`` draws from (§10): a first run's, in any language, are those not held back, a
    retake's those he has never seen in any run, and every item again once those he has not seen can no longer fill the
    run: a small course has a few retakes' worth of questions."""
    if kind != _RETAKE:
        return [pooled.item for pooled in pool.values() if not pooled.held_back]
    seen = await placement_runs.seen_items(tx)
    every = [pooled.item for pooled in pool.values()]
    unseen = [item for item in every if item.id not in seen]
    asked = {answer.item.theme_id for answer in pl.answers}
    to_ask = min(RULES.placement_questions - len(pl.answers), len({item.theme_id for item in every} - asked))
    return unseen if len({item.theme_id for item in unseen} - asked) >= to_ask else every


def _total(kind: str, pool: Mapping[str, PooledItem]) -> int:
    """How many questions a run of ``kind`` asks: ``placement_questions``, or in a short course as many as the test's
    own questions have themes, for no two are on the same one."""
    themes = {pooled.item.theme_id for pooled in pool.values() if kind == _RETAKE or not pooled.held_back}
    return min(RULES.placement_questions, len(themes))


def _question_screen(
    run_id: int, n: int, question: PlacementQuestion, t: ModuleType, total: int = RULES.placement_questions
) -> Screen:
    """Question ``n`` of the run's ``total``: the calibration line over a bar of ``n`` filled cells, then the sentence
    and the options laid out as an exercise's, each answered with ``Plc(run_id, n, option)``, then "I don't know" on a
    row of its own."""
    title = "\n".join([t.PLACEMENT_QUESTION.format(n=n, total=total), markup.bar(n, total)])
    shown = reading_open(question.item.level)
    rows = option_rows(question.options, lambda i: Plc(r=run_id, q=n, o=i).pack(), open_reading=shown)
    rows.append((Button(t.BUTTON_DONT_KNOW, Plc(r=run_id, q=n, o=DONT_KNOW).pack()),))
    body = question_body(question.sentence, question.options, reading=question.reading, open_reading=shown)
    return Screen("\n\n".join([title, *body]), tuple(rows))


def _choice(run_id: int, text: str, option: int, colour: str | None = None) -> tuple[Button, ...]:
    """A row of the resume menu holding one choice."""
    return (Button(text, Plc(r=run_id, q=MENU, o=option).pack(), colour=colour),)


def _shown(message_id: int | None, screen: Screen) -> Out:
    """``screen`` in place of the one he tapped in; for an answer from the phone app a message nobody is sent."""
    return Send(screen, about=QUESTION) if message_id is None else Edit(message_id, screen)


def _edited(outs: list[Out], message_id: int | None) -> list[Out]:
    """``outs`` with the first, the result, edited into the tapped message instead of sent."""
    first = outs[0]
    assert isinstance(first, Send), "a placement's outs begin with its result"
    return outs if message_id is None else [Edit(message_id, first.screen), *outs[1:]]
