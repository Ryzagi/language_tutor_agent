"""Serving the day's questions: the next one on Next and /today, one lost on its way sent again, a theme the stock
cannot serve skipped for the day, the extras put off, the Rule button, and a learner's return after a silence or a
block. Answering them: the explanation with its counter line, and the messages the answer's effects bring.

Every engine call assigns ``tx.nb`` and is logged under its own name. Every interface text is in his language
(``texts.of``); the exercises, their explanations (``explain_lang``) and the rule cards stay as they are."""

import html
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import datetime, timedelta
from types import ModuleType
from typing import Any
from zoneinfo import ZoneInfo

from coach.content.languages import ENGLISH, level_label
from coach.content.model import Exercise
from coach.content.tiles import Built, judge
from coach.engine.effects import (
    DayComplete,
    Effect,
    FocusStarted,
    LevelChanged,
    LevelUpCheckOffer,
    MoveDownOffer,
    PatternNoticed,
    TestOutOffer,
    ThemePassed,
)
from coach.engine.levels import Level
from coach.engine.notebook import Answer, ExerciseRequest, Notebook, Outcome, Purpose, ThemeState, progress_of
from coach.engine.requests import KIND_FOR
from coach.engine.rules import RULES
from coach.engine.session import can_one_more, extras_later, extras_now, next_request, record_answer, skip_open
from coach.flow import away, days, friends
from coach.flow.day_line import day_line
from coach.flow.out import BLUE, Button, Edit, Out, Screen, Send, Toast, Voice
from coach.render import cards, markup, texts
from coach.render.callbacks import Misc, More
from coach.render.exercise import build_screen, expired_screen, explanation_screen, question_screen, rule_card_screen
from coach.store import learners, outbox, stock, words
from coach.store.learners import LearnerTx
from coach.store.reports import auto_hide
from coach.store.stock import Board, SentExercise

_RULE_PURPOSES = frozenset({Purpose.MAIN, Purpose.EXTRA, Purpose.ONE_MORE})  # the questions with a Rule button
_IN_FLIGHT = timedelta(seconds=30)  # an undelivered question younger than this is still on its way
_DONT_KNOW = 9  # the option index of "I don't know"
_BUILT = 8  # the option index of the sentence he built
_BUILD_KIND = "build_sentence"  # what a question to build is called in the founder's analytics
_LISTEN_KIND = "listen_build"  # and one he builds from its recording
_COUNTED = frozenset({Purpose.MAIN, Purpose.ONE_MORE})  # an answer to these always moves its theme's counter
_SETTINGS_ASKED_UNTIL = 3  # the last learner-day the settings he left unanswered are asked at the end of


def _nb(tx: LearnerTx) -> Notebook:
    assert tx.nb is not None, "a learner is served questions only once he has a notebook"
    return tx.nb


def _texts(tx: LearnerTx) -> ModuleType:
    """His texts, in his interface language."""
    return texts.of(tx.learner.language_code)


async def reserve_open(
    tx: LearnerTx,
    name: str,
    opener: Callable[[Notebook], tuple[Notebook, ExerciseRequest | None]],
    *,
    retry: bool = True,
    **args: Any,
) -> tuple[ExerciseRequest, SentExercise] | None:
    """Open a request with ``opener`` (logged as ``name`` with ``args``) and reserve an exercise for it; None when the
    opener opens nothing. A request the stock cannot serve is skipped for the day (``skip_open``), and then the opener
    is asked again when ``retry``, else None. Each skip uses up a slot, an extra or a run, so the retries end."""
    while True:
        nb, req = opener(_nb(tx))
        tx.nb = nb
        tx.call(name, **args)
        if req is None:
            return None
        sent = await stock.reserve(tx, req)
        if sent is not None:
            return req, sent
        tx.nb = skip_open(nb, tx.content.tmap)
        tx.call("skip_open")
        if not retry:
            return None


async def first_question_header(tx: LearnerTx) -> str:
    """The streak line his day's first question carries, once: the broken streak's record, or the freeze that kept
    it; "" when there is none."""
    note = tx.learner.streak_note
    if note is None:
        return ""
    tx.update(streak_note=None)
    t = _texts(tx)
    if note["broken"]:
        broken: str = t.STREAK_NOTE_BROKEN.format(longest=note["longest"])
        return broken
    if note["freeze_used"]:
        freeze: str = t.STREAK_NOTE_FREEZE
        return freeze
    return ""


def _run_line(nb: Notebook, purpose: Purpose, t: ModuleType) -> str:
    """The "n/5" line of a test-out or level-up check question; "" for any other."""
    if purpose is Purpose.TEST_OUT and nb.test_out is not None:
        n, total = nb.test_out.right + 1, RULES.test_out_length
    elif purpose is Purpose.LEVEL_UP_CHECK and nb.level_up_check is not None:
        n, total = nb.level_up_check.asked + 1, RULES.level_up_check_length
    else:
        return ""
    line: str = t.RUN_COUNTER.format(n=n, total=total)
    return line


async def question_outs(tx: LearnerTx, req: ExerciseRequest, sent: SentExercise, *, header: str = "") -> list[Send]:
    """The messages of a question: its theme's rule card first when the request shows it, then the question under its
    run line and, on an exercise he was sent before, a line that says so. ``header`` opens the first of them, which is
    the one his phone's notification shows. Marks the day notified, and stops waiting for a topic he was asked to type: what he
    types after a question is no topic."""
    nb = _nb(tx)
    outs: list[Send] = []
    if req.show_rule_card:
        card = rule_card_screen(tx.content.themes[sent.exercise.theme_id])
        outs.append(Send(replace(card, text=f"{header}\n\n{card.text}") if header else card))
        header = ""
    t = _texts(tx)
    over = "\n".join(
        part
        for part in (
            header and header + "\n",
            _run_line(nb, req.purpose, t),
            t.QUESTION_REPEATED if sent.repeated else "",
        )
        if part
    )
    rule_button, voice = req.purpose in _RULE_PURPOSES, None
    if sent.built is not None:
        ex, serial, built = sent.exercise, sent.serial, sent.built
        screen = build_screen(ex, serial, built, rule_button=rule_button, t=t, header=over)
        if sent.heard and ex.audio is not None:
            voice = Voice(ex.audio, screen)
            screen = build_screen(ex, serial, built, rule_button=rule_button, t=t, header=over, heard=True)
    else:
        ex, serial = sent.exercise, sent.serial
        screen = question_screen(ex, serial, level=nb.level, rule_button=rule_button, t=t, header=over)
        if sent.heard and ex.asked is not None:
            voice = Voice(ex.asked, screen)
            screen = question_screen(ex, serial, level=nb.level, rule_button=rule_button, t=t, header=over, heard=True)
    outs.append(Send(screen, sent_serial=sent.serial, voice=voice))
    changes: dict[str, Any] = {"notified_day": nb.day}
    if tx.learner.notified_day < nb.day:
        changes["notified_at"] = tx.now
    if tx.learner.waiting_for is not None:
        changes["waiting_for"] = None
    tx.update(**changes)
    return outs


def board_screen(board: Board, serial: int) -> Screen:
    """A sentence he is building, as his last tap left it, or a question whose recording he cannot listen to. The lines the question came with over its title, on his
    streak or on having seen it before, have been read by then and are gone."""
    t = texts.of(board.language_code)
    rule_button = board.purpose in _RULE_PURPOSES
    if board.built is None:
        return question_screen(board.exercise, serial, level=board.level, rule_button=rule_button, t=t)
    return build_screen(board.exercise, serial, board.built, rule_button=rule_button, t=t, heard=board.heard)


async def enter(tx: LearnerTx, now: datetime) -> list[Out]:
    """Open the days crossed since his last action. A learner back from a silence or a block is let back in: after
    onboarding he is welcomed, with the streak line, and gets his next question; otherwise nothing is said."""
    was_away = tx.learner.quiet or tx.learner.blocked_at is not None
    catchup = await days.advance(tx, now)
    if not was_away:
        return []
    tx.update(quiet=False, blocked_at=None)
    tx.event("returned", days=catchup.days)
    if tx.nb is None or tx.learner.onboarding_step != "done" or tx.course_away:
        return []  # the handler that called shows his onboarding step, or that his course is being updated
    header, welcome = await first_question_header(tx), _texts(tx).WELCOME_BACK
    text = f"{welcome}\n\n{header}" if header else welcome  # the welcome is the title
    return [Send(Screen(text)), *await serve_next(tx, now)]


async def serve_next(tx: LearnerTx, now: datetime, *, resend: bool = False) -> list[Out]:
    """What Next and /today (``resend``) give him: the open question, when it was lost on its way or asked for again,
    else the next one; once the planned set is used up the extras put off, then the day's end: the day card, and once
    that was shown today a message that the day is done, with the button for one more while one can be had. It is a
    message for Next too: a learner who got only a notice at the top of the screen kept tapping Next (2026-12-23).
    Before he is done with onboarding nothing is served: he gets his step again."""
    if tx.learner.onboarding_step != "done":
        from coach.flow import onboarding  # onboarding imports this module

        return await onboarding.start(tx, now, new=False)
    if tx.course_away:
        return away.told(tx)
    t = _texts(tx)
    outs: list[Out] = []
    req = _nb(tx).today.open
    if req is not None:
        sent = await stock.get_sent(tx, req.serial)
        if sent is None:  # 1a: a run's next question, opened by record_answer
            sent = await stock.reserve(tx, req)
            if sent is not None:
                return [*await question_outs(tx, req, sent)]
            tx.nb = skip_open(_nb(tx), tx.content.tmap)  # ends the run unused (Task 4 marks the theme)
            tx.call("skip_open")
            if req.purpose in (Purpose.TEST_OUT, Purpose.LEVEL_UP_CHECK):
                outs.append(Send(Screen(t.RUN_ENDED_NO_STOCK)))
        elif sent.sent_at == tx.now:  # 1b: served in this transaction, already on its way
            return []
        elif await outbox.pending_serial(tx, req.serial):  # still waiting in the outbox, even for /today
            return [Toast(t.TOAST_ONE_MOMENT)]
        elif not resend and (sent.message_id is not None or tx.now - sent.sent_at < _IN_FLIGHT):
            return [Toast(t.TOAST_ONE_MOMENT)]  # 1c
        else:
            return [*await question_outs(tx, sent.request, sent)]  # 1d: send it again, rule card included
    got = None  # 2
    if _nb(tx).today.extras_left and not _nb(tx).today.extras_deferred:
        got = await reserve_open(tx, "extras_now", extras_now)
    if got is None:
        got = await reserve_open(tx, "next_request", lambda nb: next_request(nb, tx.content.tmap))
    if got is None and _nb(tx).today.extras_left:  # extras put off, once the planned set is used up
        got = await reserve_open(tx, "extras_now", extras_now)
    if got is not None:
        first = tx.learner.notified_day < _nb(tx).day
        header = (
            (await first_question_header(tx) or await day_line(tx, got[0], got[1].exercise.interest)) if first else ""
        )
        return outs + await question_outs(tx, *got, header=header)
    if tx.learner.day_card_day < _nb(tx).day:  # 3
        return outs + await _day_end_again(tx)
    if not can_one_more(_nb(tx), tx.content.tmap):  # the day's extra questions are used up, or none can be served
        return [*outs, Send(Screen(t.DAY_DONE_NO_MORE.format(time=_next_time(tx))))]
    more = Button(t.BUTTON_ONE_MORE, More().pack(), colour=BLUE)
    return [*outs, Send(Screen(t.DAY_DONE.format(time=_next_time(tx)), ((more,),)))]


async def later(tx: LearnerTx, now: datetime) -> list[Out]:
    """The "Later today" button: the extras put off behind the planned questions, and the next question. Before he is
    done with onboarding nothing is put off: he gets his step again."""
    if tx.learner.onboarding_step != "done":
        return await serve_next(tx, now)
    if tx.course_away:
        return away.told(tx)
    tx.nb = extras_later(_nb(tx))
    tx.call("extras_later")
    return await serve_next(tx, now)


async def rule(tx: LearnerTx, now: datetime, serial: int) -> list[Out]:
    """The rule card of the theme of the question with this serial; an unknown serial, or a question still open that
    carries no Rule button (a review, a test-out), gets the old-button toast. A retired theme keeps its card."""
    sent = await stock.get_sent(tx, serial)
    if sent is None or (sent.answered_at is None and sent.purpose not in _RULE_PURPOSES):
        return [Toast(_texts(tx).TOAST_OLD_BUTTON)]
    return [Send(rule_card_screen(tx.content.themes[sent.exercise.theme_id]))]


async def answer(
    tx: LearnerTx, now: datetime, serial: int, option: int, message_id: int, *, ask: bool = False
) -> list[Out]:
    """His tap on ``option`` (9 for "I don't know", 8 to hand in the sentence he built) of the question with this
    serial, in the message ``message_id``: the explanation edited into that message, with the recording of the correct
    sentence inside it when there is one that he has not heard in the question, then the messages the answer's effects bring and the day's end. A tap before he is done with onboarding, on no question of his, on no option of
    it, or on an older copy of it is an old button; a question answered before gets its explanation again and counts
    once; one neither open today nor kept from yesterday has expired; one of a language he has left since is not
    answered here. ``ask``: the explanation carries the button that asks the coach a question."""
    from coach.flow import onboarding  # onboarding imports this module

    t = _texts(tx)
    if tx.learner.onboarding_step != "done":  # a question his first session left open before the setup came first
        return [Toast(t.TOAST_OLD_BUTTON)]
    if tx.course_away:  # the question stays open until the course is back
        return away.told(tx)
    if option == _BUILT:
        await stock.hold(tx, serial)
    sent = await stock.get_sent(tx, serial)
    if sent is None or not _is_option(sent, option) or sent.message_id not in (None, message_id):
        return [Toast(t.TOAST_OLD_BUTTON)]
    nb, ex = _nb(tx), sent.exercise
    lang = tx.content.themes[ex.theme_id].lang
    if sent.answered_at is None and lang != tx.learner.lang:  # it waits, or grows old, with its own course
        return [Toast(t.TOAST_OTHER_COURSE.format(language=texts.language_of(lang, t)))]
    if sent.answered_at is not None:
        line = _counter_line(nb, ex.theme_id, sent.counter_before, sent.counter_after, t)
        today = nb.today
        set_done = today.answered + today.skipped >= today.main_slots + today.side_slots
        carded = set_done and sent.request.planned  # the day card stands under it, or comes now
        card = _explanation(tx, sent, sent.option_index, sent.handed_in, serial, line, ask=ask, carded=carded)
        outs: list[Out] = [Edit(message_id, card, await _sound(tx, sent)), Toast(t.TOAST_ALREADY_ANSWERED)]
        if tx.learner.day_card_day < nb.day and set_done:
            outs += await _day_end_again(tx)
        return outs
    if nb.today.open is not None and serial == nb.today.open.serial:
        late = False
    elif nb.today.late is not None and serial == nb.today.late.serial:
        late = True
    else:
        await stock.mark_expired(tx, serial)
        return [Edit(message_id, expired_screen(ex, t=t, built=sent.built)), Toast(t.TOAST_EXPIRED)]
    if option == _BUILT and not sent.built:
        return [Toast(t.TOAST_BUILD_FIRST)]
    built = judge(ex, sent.built) if option == _BUILT and sent.built else None
    chosen: int | None = built.option if built is not None else None if option == _DONT_KNOW else option
    if chosen is None:
        outcome, tag = Outcome.DONT_KNOW if built is None else Outcome.WRONG, None
    elif ex.options[chosen].right:
        outcome, tag = Outcome.RIGHT, None
    else:
        outcome, tag = Outcome.WRONG, ex.options[chosen].tag
    given = Answer(ex.theme_id, KIND_FOR[sent.purpose], outcome, tag, ex.kind.value, late, serial, sent.by_ear)
    first = sent.purpose is Purpose.MAIN and progress_of(nb, ex.theme_id).main_answers == 0  # before record_answer
    new, effects = record_answer(nb, tx.content.tmap, given)
    if new is nb:
        return [Toast(t.TOAST_OLD_BUTTON)]
    tx.nb = new
    tx.call(
        "record_answer",
        theme_id=given.theme_id,
        kind=given.kind.value,
        outcome=outcome.value,
        chosen_tag=tag,
        exercise_kind=given.exercise_kind,
        late=late,
        serial=serial,
        **({"heard": True} if sent.by_ear else {}),
    )
    if tx.learner.setup_step == onboarding.FIRST and new.today.extras_left and not new.today.extras_deferred:
        tx.nb = extras_later(new)  # he was promised three questions before the settings; the card offers the extras
        tx.call("extras_later")
    counter_before: int | None = None
    counter_after: int | None = None
    if sent.purpose in _COUNTED or (
        sent.purpose is Purpose.EXTRA and progress_of(nb, ex.theme_id).state is ThemeState.ACTIVE
    ):
        counter_before, counter_after = progress_of(nb, ex.theme_id).counter, progress_of(new, ex.theme_id).counter
    await stock.mark_answered(tx, serial, chosen, outcome, late, counter_before, counter_after)
    tx.event(  # for the founder's analytics: no serial, no option and no text (coach.worker.posthog_events)
        "answer",
        outcome=outcome.value,
        level=nb.level.label,
        theme_id=ex.theme_id,
        kind=ex.kind.value if sent.built is None else _LISTEN_KIND if sent.by_ear else _BUILD_KIND,
        purpose=sent.purpose.value,
    )
    await auto_hide(tx, sent.exercise.id)  # §14 Quality bar: 3 of the first 5 strong answers wrong
    if first:  # §19: first-answer accuracy per theme; "I don't know" counts as not right
        await learners.note_first_answer(tx, ex.theme_id, outcome is Outcome.RIGHT)
    cause = "check_passed" if sent.purpose is Purpose.LEVEL_UP_CHECK else "level_finished"
    for effect in effects:
        if isinstance(effect, ThemePassed):  # a counter pass or a test-out pass alike
            tx.event("theme_passed", theme_id=effect.theme_id, by_test_out=effect.by_test_out)
            passed = progress_of(new, effect.theme_id)
            await learners.note_pass(tx, effect.theme_id, passed.main_answers, len(passed.answer_days))
        elif isinstance(effect, LevelChanged):
            tx.event("level_changed", old=int(effect.old), new=int(effect.new), cause=cause)
    if ex.gloss:
        tx.event("gloss_served", exercise_id=ex.id, gloss=ex.gloss)
        await words.add(tx, ex)
    if sent.purpose is Purpose.TEST_OUT:
        right_before = nb.test_out.right if nb.test_out is not None else 0
        run_right = right_before + 1 if outcome is Outcome.RIGHT else right_before
        line = t.RUN_COUNTER.format(n=run_right, total=RULES.test_out_length)
    else:
        line = _counter_line(new, ex.theme_id, counter_before, counter_after, t)
    day_over = any(isinstance(effect, DayComplete) for effect in effects)
    card = _explanation(tx, sent, chosen, built, serial, line, ask=ask, carded=day_over)
    outs = [Edit(message_id, card, await _sound(tx, sent))]
    outs += await present_effects(tx, effects, cause=cause)
    after = _nb(tx)
    passed_by_test_out = any(isinstance(effect, ThemePassed) and effect.by_test_out for effect in effects)
    if sent.purpose is Purpose.TEST_OUT and after.test_out is None and not passed_by_test_out:
        title = html.escape(tx.content.title(ex.theme_id, texts.lang(tx.learner.language_code)))
        outs.append(Send(Screen(t.TEST_OUT_FAILED.format(title=title))))
    level_changed = any(isinstance(effect, LevelChanged) for effect in effects)
    if sent.purpose is Purpose.LEVEL_UP_CHECK and after.level_up_check is None and not level_changed:
        outs.append(Send(Screen(t.LEVEL_UP_CHECK_FAILED.format(level=level_label(tx.learner.lang, after.level)))))
    if day_over:
        outs += await day_end(tx)
    return outs


async def present_effects(tx: LearnerTx, effects: Sequence[Effect], *, cause: str) -> list[Out]:
    """The messages ``effects`` bring, in the engine's order, ``cause`` picking a level change's message. A pattern
    noticed, a focus thread started and each offer are logged as events; a move-down or level-up check offer is marked
    shown on his day once Telegram has accepted it. The first theme passed at B2 or above brings the English
    explanations offer last, once."""
    outs: list[Out] = []
    for effect in effects:
        if isinstance(effect, PatternNoticed):
            tx.event("pattern", family=effect.family, hits=effect.hits)
        elif isinstance(effect, FocusStarted):
            tx.event("focus_started", family=effect.family)
        elif isinstance(effect, MoveDownOffer):
            tx.event("offer", offer="down", to=effect.to.label)
        elif isinstance(effect, LevelUpCheckOffer):
            tx.event("offer", offer="up", to=effect.to.label)
        elif isinstance(effect, TestOutOffer):
            tx.event("offer", offer="test_out", theme_id=effect.theme_id)
        screen = cards.effect_screen(tx, effect, cause=cause)
        if screen is not None:
            level_offer = isinstance(effect, MoveDownOffer | LevelUpCheckOffer)
            outs.append(Send(screen, marks={"offer_day": _nb(tx).day} if level_offer else {}))
    # Task 26: §14, the English explanations offer, once, after the first theme of English passed at B2 or above
    if (
        tx.learner.lang == ENGLISH
        and not tx.learner.english_offered
        and any(isinstance(e, ThemePassed) and tx.content.tmap.get(e.theme_id).level >= Level.B2 for e in effects)
    ):
        tx.update(english_offered=True)
        t = _texts(tx)
        yes = Button(t.ENGLISH_YES, Misc(k="en", v="1").pack())
        no = Button(t.ENGLISH_NO, Misc(k="en", v="0").pack())
        outs.append(Send(Screen(t.ENGLISH_OFFER, rows=((yes, no),))))
    return outs


async def _sound(tx: LearnerTx, sent: SentExercise) -> str | None:
    """The recording his explanation plays: the correct sentence, unless he heard it in the question or cannot listen
    today. It stands inside the message: on its own under it, it looked like one that came late (founder,
    2026-12-27)."""
    audio = sent.exercise.audio
    return audio if audio is not None and not sent.by_ear and await stock.can_listen(tx, _nb(tx).day) else None


def _is_option(sent: SentExercise, option: int) -> bool:
    """``option`` is a button this question has: "I don't know", and the sentence he built or one of the options."""
    if option == _DONT_KNOW:
        return True
    return option == _BUILT if sent.built is not None else 0 <= option < len(sent.exercise.options)


def _explanation(
    tx: LearnerTx,
    sent: SentExercise,
    chosen: int | None,
    built: Built | None,
    serial: int,
    counter_line: str | None,
    *,
    ask: bool,
    carded: bool,
) -> Screen:
    """The explanation of the exercise ``sent`` after the answer ``chosen``, or the sentence ``built``, read from his notebook as it is after the answer, so a
    repeated tap the same day gets the same screen. The theme's title is English when his interface or his
    explanations are, and then it is shown without the English term beside it. ``carded``: the day card comes under
    it, and the button that leads on is there."""
    nb, lang = _nb(tx), tx.learner.explain_lang
    title_lang = "en" if "en" in (lang, texts.lang(tx.learner.language_code)) else "ru"
    ex: Exercise = sent.exercise
    return explanation_screen(
        ex,
        chosen,
        theme_title=tx.content.title(ex.theme_id, title_lang),
        title_lang=title_lang,
        explain_lang=lang,
        level=nb.level,
        counter_line=counter_line,
        serial=serial,
        extras_due=nb.today.extras_left > 0 and not nb.today.extras_deferred,
        t=_texts(tx),
        ask=ask,
        more=can_one_more(nb, tx.content.tmap),
        carded=carded,
        built=built,
        in_words=sent.built is not None,
        heard=sent.by_ear,
    )


def _counter_line(nb: Notebook, theme_id: str, before: int | None, after: int | None, t: ModuleType) -> str | None:
    """How the answer moved the theme's counter, from ``before`` to ``after``, behind a bar of the counter's cells; at
    the top, while the theme is still active, the days with answers it still needs. None when the answer moved no
    counter."""
    if before is None or after is None:
        return None
    if after > before:
        template = t.COUNTER_UP
    elif after < before:
        template = t.COUNTER_DOWN
    else:
        template = t.COUNTER_HELD
    line: str = template.format(bar=markup.bar(after, RULES.pass_at), counter=after, top=RULES.pass_at)
    p = nb.progress.get(theme_id)  # a theme the map has since lost is no longer in the notebook
    if after == RULES.pass_at and p is not None and p.state is ThemeState.ACTIVE:
        line += t.COUNTER_DAYS_LEFT.format(days=RULES.min_answer_days - len(p.answer_days))
    return line


async def day_end(tx: LearnerTx) -> list[Out]:
    """The day's end once the planned set is used up: the day card, marked shown on his day once Telegram has
    accepted it, the line on his invite's reward when the day brings it, then the level offer that still stands. Logs
    the day completed, and does what a completed day does for his friends (``friends.day_completed``) before the card
    is drawn, so a freeze it gives him shows on the card. After his first questions the settings are asked in place of
    the card, which waits for his time (``waiting_card``); left unanswered they are asked again under the card, in his
    first days alone."""
    from coach.flow import onboarding  # onboarding imports this module

    nb, setup = _nb(tx), tx.learner.setup_step
    tx.event("day_completed", day=nb.day)
    told = await friends.day_completed(tx)
    if setup == onboarding.FIRST:
        return [*told, *await onboarding.ask_settings(tx, tx.now)]
    asked = await onboarding.ask_settings(tx, tx.now) if setup is not None and nb.day <= _SETTINGS_ASKED_UNTIL else []
    card = cards.day_card(tx, words_due=(await words.counts(tx)).due)
    return [Send(card, marks={"day_card_day": nb.day}), *told, *cards.standing_offer(tx), *asked]


async def _day_end_again(tx: LearnerTx) -> list[Out]:
    """The day's end for one whose card was not shown today: the setting he is asked in place of it, else
    ``day_end``."""
    from coach.flow import onboarding  # onboarding imports this module

    if tx.learner.setup_step in onboarding.SETTINGS and _nb(tx).day <= _SETTINGS_ASKED_UNTIL:
        return [*await onboarding.ask_settings(tx, tx.now)]
    return await day_end(tx)


async def waiting_card(tx: LearnerTx) -> list[Out]:
    """The day card the settings stood in place of, once he has told his time; nothing on a day whose card he has
    seen or whose questions are not done, and while his course is away."""
    nb = _nb(tx)
    today = nb.today
    if tx.course_away:
        return []
    if tx.learner.day_card_day >= nb.day or today.answered + today.skipped < today.main_slots + today.side_slots:
        return []
    card = cards.day_card(tx, words_due=(await words.counts(tx)).due)
    return [Send(card, marks={"day_card_day": nb.day}), *cards.standing_offer(tx)]


def _next_time(tx: LearnerTx) -> str:
    """His next day's boundary on his own clock, as HH:MM."""
    boundary, zone = tx.learner.next_boundary_at, tx.learner.zone
    assert boundary is not None and zone is not None, "a learner past onboarding has a boundary and a zone"
    return boundary.astimezone(ZoneInfo(zone)).strftime("%H:%M")
