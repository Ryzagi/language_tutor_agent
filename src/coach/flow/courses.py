"""The language he learns, changed from the profile (2026-12-25). Each language keeps its own notebook: the one he
leaves waits on the shelf (``coach.store.courses``) and is there as he left it when he comes back. His days, streak,
number of questions, interests, friends and words are his in every language (``coach.engine.courses``).

A language he has learned before opens at once, with its question. A new one first asks where to begin: from zero, at a
level he names, or by the test. Nothing changes until he picks one, so a look at the screen costs no day. The test
begins in a course from zero, which its result replaces while he has answered nothing there (``flow.placement``)."""

from datetime import datetime

from coach.content.languages import level_label
from coach.engine.courses import resume_course, reviews_due, start_course
from coach.engine.levels import Level
from coach.engine.notebook import Notebook
from coach.engine.session import day_completed
from coach.flow import daily
from coach.flow import placement as placement_flow
from coach.flow.onboarding import _declarable, _in_place, _language_labels, _pairs, _picked, _taught, _texts
from coach.flow.out import BLUE, Button, Out, Screen, Send, Toast
from coach.render import texts
from coach.render.callbacks import Prof
from coach.store import courses, outbox, placement_runs
from coach.store.learners import LearnerTx

KEY = "course"  # the profile's key for all of this
_MENU = "menu"
_TEST = "test"  # "zh-test": begin with the test; "zh-A1": begin at that level; "zh": the language itself


def several(tx: LearnerTx) -> bool:
    """There is another language to change to."""
    return any(code != tx.learner.lang for code in _taught(tx.content))


async def learned(tx: LearnerTx) -> dict[str, Notebook]:
    """The languages he has begun, in the language screen's order, each with its notebook as it stands today: the one
    in use, and the others as they would be on his return. Only to look at: nothing is taken off the shelf. A language
    without a course now is left out."""
    current = tx.nb
    assert current is not None, "only a learner past onboarding has a course"
    held = await courses.shelf(tx)
    return {
        code: current if code == tx.learner.lang else resume_course(held[code], tx.content.of(code).tmap, current)
        for code in _taught(tx.content)
        if code in held or (code == tx.learner.lang and not tx.course_away)
    }


def name(tx: LearnerTx, lang: str) -> str:
    """``lang`` as its button names it: in itself."""
    return _language_labels(_texts(tx.learner), _taught(tx.content))[lang]


async def choose(tx: LearnerTx, now: datetime, value: str, message_id: int | None) -> list[Out]:
    """A tap on the profile's button of his language, on a language, or on the way to begin a new one."""
    t = _texts(tx.learner)
    if value == _MENU:
        return [_in_place(await _languages_screen(tx), message_id)]
    lang, _, way = value.partition("-")
    if lang == tx.learner.lang and not way:
        return [Toast(t.TOAST_COURSE_SAME.format(language=texts.language(lang, t)))]
    if lang == tx.learner.lang or lang not in _taught(tx.content):
        return [Toast(t.TOAST_OLD_BUTTON)]
    known = await courses.has(tx, lang)
    if not way:
        return await _change(tx, now, lang) if known else [_in_place(await _begin_screen(tx, lang), message_id)]
    if known:  # begun since that screen was sent
        return [Toast(t.TOAST_OLD_BUTTON)]
    if way == _TEST:
        if await placement_flow.length(tx, lang) == 0:
            return [Toast(t.TOAST_OLD_BUTTON)]
        return await _change(tx, now, lang, test=True)
    level = next((at for at in _levels(tx, lang) if at.label == way), None)
    if level is None:
        return [Toast(t.TOAST_OLD_BUTTON)]
    return await _change(tx, now, lang, level)


async def _change(tx: LearnerTx, now: datetime, lang: str, level: Level = Level.A0, *, test: bool = False) -> list[Out]:
    """``lang`` is the language he learns from here on: its notebook as he left it, or a new one at ``level``. Then its
    question, or the first one of the ``test``; a paused learner is told so and gets no question."""
    was, current = tx.learner.lang, tx.nb
    assert current is not None, "only a learner past onboarding has a profile"
    if day_completed(current):
        tx.update(course_done_day=current.day)
    if current.today.answered:
        tx.update(course_answered_day=current.day)
    run = await placement_runs.open_run(tx)
    if run is not None:  # a test of the language he leaves: he may take it anew when he is back
        await placement_runs.drop(tx, run.id)
        tx.update(last_placement_at=None)
    await outbox.withdraw_questions(tx)
    held = await courses.swap(tx, lang)
    if held is None:
        tx.nb = start_course(level, tx.content.tmap, current)
        tx.call("start_course", lang=lang, level=int(level))
    else:
        tx.nb = resume_course(held, tx.content.tmap, current)
        tx.call("resume_course", lang=lang)
    tx.event("course_changed", lang=lang, was=was, new=held is None)
    t = _texts(tx.learner)
    names = {"language": texts.language(lang, t), "was": texts.language_of(was, t)}
    if test:
        told = t.COURSE_TEST.format(**names)
        return [Send(Screen(told)), *await placement_flow.begin(tx, now, kind=placement_flow.COURSE)]
    template = t.COURSE_NEW if held is None else t.COURSE_BACK
    told = template.format(**names, level=level_label(lang, tx.nb.level))
    if tx.nb.paused:
        resume = Button(t.PROFILE_BUTTON_RESUME, Prof(k="pause", v="0").pack(), colour=BLUE)
        return [Send(Screen(f"{told}\n\n{t.PROFILE_PAUSED_LINE}", ((resume,),)))]
    return [Send(Screen(told)), *await daily.serve_next(tx, now, resend=True)]


def _levels(tx: LearnerTx, lang: str) -> tuple[Level, ...]:
    """The levels a new course may begin at: from zero, and those he may name in its start flow."""
    return (Level.A0, *_declarable(tx.content.of(lang)))


async def _languages_screen(tx: LearnerTx) -> Screen:
    """The languages with a course, one to a row, the one he learns now marked; each he has begun with his level there
    and the reviews that wait."""
    t, begun = _texts(tx.learner), await learned(tx)
    rows = []
    for code in _taught(tx.content):
        label = name(tx, code)
        if code in begun:
            level, due = level_label(code, begun[code].level), reviews_due(begun[code])
            label = (t.COURSE_BUTTON_DUE if due else t.COURSE_BUTTON).format(language=label, level=level, n=due)
        rows.append((_button(_picked(label, code == tx.learner.lang, t), code),))
    return Screen(t.PROFILE_COURSE, (*rows, _back(tx)))


async def _begin_screen(tx: LearnerTx, lang: str) -> Screen:
    """The ways to begin ``lang``: from zero, its levels two to a row, and its test when it has one."""
    t = _texts(tx.learner)
    zero, *named = _levels(tx, lang)
    rows: list[tuple[Button, ...]] = [(_button(t.LEVEL_BEGINNER, f"{lang}-{zero.label}"),)]
    rows += _pairs([_button(level_label(lang, level), f"{lang}-{level.label}") for level in named])
    if await placement_flow.length(tx, lang) > 0:
        rows.append((_button(t.LEVEL_UNSURE, f"{lang}-{_TEST}"),))
    return Screen(t.ONB_LEVEL.format(language=texts.language_of(lang, t)), (*rows, _back(tx)))


def _back(tx: LearnerTx) -> tuple[Button, ...]:
    return (Button(_texts(tx.learner).PROFILE_BUTTON_BACK, Prof(k="menu", v="1").pack()),)


def _button(text: str, value: str) -> Button:
    return Button(text, Prof(k=KEY, v=value).pack())
