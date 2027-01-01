"""What the app asks for, each request in one transaction of the learner's: the flows the bot runs, then the state they
leave as JSON (``views``).

A flow gives the messages the bot would send. Those the app draws from the state itself say so (``Send.about``) and are
dropped; every other one is news and becomes a card. A toast is the answer's ``toast`` or the ``text`` of a refusal.
What Telegram's acceptance of a message settles, that the day's card or an offer was shown today, is settled here at
once: the app shows both.

A request may come a second time, its first answer lost on the way, so one that finds its work done gives what it gave
before. The state tells most of that; the news a tap or an answer brought is kept with the phone's session."""

from collections.abc import Awaitable, Sequence
from dataclasses import replace
from datetime import time, timedelta

from aiogram.filters.callback_data import CallbackData

from coach.api import bodies, views
from coach.api.views import Json, Place
from coach.content import tiles
from coach.content.model import GAMES, GAMES_TOPIC
from coach.engine.levels import Level
from coach.engine.notebook import Notebook, Outcome, Purpose
from coach.engine.schedule import zone_ok
from coach.flow import account, app_code, away, controls, daily, days, onboarding, placement, profile, reports, screens
from coach.flow.out import DAY, QUESTION, Out, Send, Toast
from coach.render import cards
from coach.render.callbacks import Down, Easy, Hard, Misc, PassChoice, Prof, TestOut, Up
from coach.store import app_sessions, placement_runs, stock, words
from coach.store.app_sessions import Phone, Session
from coach.store.learners import LearnerTx
from coach.store.stock import SentExercise

_FROM_ZERO = "zero"  # the level of one who has never learned the language
_LOST_WITHIN = timedelta(minutes=2)  # a tap that comes again by then is the same one, sent again by the app or by him


class Refused(Exception):
    """A request the app is refused: the status, a code for the app and at times a line to show, in his language.
    Raised inside his transaction it undoes what the request did; given as its answer it keeps that."""

    def __init__(self, status: int, error: str, text: str | None = None) -> None:
        super().__init__(f"{status} {error}")
        self.status, self.error, self.text = status, error, text


Answer = Json | Refused | None  # None: done, with nothing to say


def bad() -> Refused:
    return Refused(400, "bad")


def _gone() -> Refused:
    return Refused(404, "gone")


def _old(text: str | None = None) -> Refused:
    return Refused(409, "old", text)


def _not_there_yet() -> Refused:
    """The start is to be gone through first, or a step of it before this one."""
    return Refused(409, "start")


# ------------------------------------------------------------------------------------------------- who he is


async def enter(tx: LearnerTx) -> None:
    """What opens every request of his: the days crossed since his last action, opened as the bot opens them. Its
    welcome to one who was away is for the chat. That he blocked the bot is between him and Telegram and stays so."""
    crossed = await days.advance(tx, tx.now)
    if tx.learner.quiet:
        tx.update(quiet=False)
        tx.event("returned", days=crossed.days)
    await onboarding.past_the_start(tx, tx.now)


def course_away(tx: LearnerTx) -> Refused | None:
    """What one whose course is being updated is told, whatever he asks for; None while it is there."""
    if not tx.course_away or tx.nb is None:  # in the start he picks another language
        return None
    told = next(out for out in away.told(tx) if isinstance(out, Send))
    return Refused(503, "away", views.plain(told.screen.text, views.ui_texts(tx)))


async def sign_up(tx: LearnerTx, place: Place, phone: Phone) -> Json:
    """A new learner, who starts in the app."""
    onboarding.signed_up_in_app(tx, tx.now)
    return await _let_in(tx, place, phone)


async def sign_in(tx: LearnerTx, place: Place, phone: Phone, code: str) -> Json:
    """A learner of the bot, whose code lets this phone in, as he is told in his chat. His language and his time zone
    stay as he has them."""
    if not await app_sessions.take_code(tx, code):
        raise Refused(404, "code")
    await enter(tx)
    refused = course_away(tx)
    if refused is not None:
        raise refused  # his code is not used up
    tx.event("app_linked")
    await app_code.tell(tx)
    return await _let_in(tx, place, phone)


async def _let_in(tx: LearnerTx, place: Place, phone: Phone) -> Json:
    return {"token": await app_sessions.open_session(tx, phone), "home": await _home(tx, place)}


async def sign_out(tx: LearnerTx, session: Session) -> None:
    await app_sessions.close(tx, session)


async def forget(tx: LearnerTx) -> None:
    """He and everything of his are deleted, in the bot too."""
    await account.delete(tx, tx.now, "yes")


# ------------------------------------------------------------------------------------------------- the start


async def home(tx: LearnerTx, place: Place, session: Session, phone: Phone, *, opened: bool) -> Json:
    if opened and await app_sessions.opened(tx, session):
        tx.event("app_open", device=phone.device, version=phone.version)
    return await _home(tx, place)


async def _home(tx: LearnerTx, place: Place) -> Json:
    if views.step(tx) != "done":
        return await views.home(tx, place)
    standing = cards.offers(tx)
    _settle(tx, standing)
    return await views.home(tx, place, _news(tx, standing))


async def language(tx: LearnerTx, place: Place, code: str) -> Answer:
    """The language he learns. The steps of the start may be taken again in any order until he has a notebook; with one,
    this or any other of them changes nothing."""
    if tx.nb is None:
        if code not in {known for known, _, _ in onboarding.languages_offered(tx)}:
            raise bad()
        at, other = tx.learner.onboarding_step, code != tx.learner.lang
        if at == "greeting":  # he had only seen the bot's, and the app greets him itself
            at = "language"
            tx.event("onboarding_step", step=at)
        tx.update(onboarding_step="language")
        outs = await onboarding.choose(tx, tx.now, "language", code)
        if tx.learner.onboarding_step == "language":  # it is coming soon: he stays where he was, and his wish is noted
            tx.update(onboarding_step=at)
            return Refused(400, "soon", _toast(tx, outs))
        if other:
            await placement.forget(tx)  # what he said of his level was of the other language
    return await _home(tx, place)


async def interests(tx: LearnerTx, place: Place, picked: Sequence[str]) -> Json:
    if tx.nb is None:
        _needs(tx, interests=False)
        tx.update(onboarding_step="interests", interests=_of_offered(tx, picked))
        await onboarding.choose(tx, tx.now, "interests", "done")
    return await _home(tx, place)


async def level(tx: LearnerTx, place: Place, named: str) -> Json:
    """The level he names as his, or that he begins from zero: his notebook, and his first question with it. A test left
    half way is dropped."""
    if tx.nb is None:
        _needs(tx, interests=True)
        if onboarding.course_gone(tx):
            await onboarding.language_again(tx, tx.now)
            return await _home(tx, place)
        offered = {level.label: level for level in onboarding.levels_offered(tx)}
        chosen = Level.A0 if named == _FROM_ZERO else offered.get(named)
        if chosen is None:
            raise bad()
        await placement.forget(tx)
        if named != _FROM_ZERO:
            tx.update(declared_level=chosen)
        _settle(tx, await onboarding.begin_setup(tx, tx.now, chosen, []))
    return await _home(tx, place)


def _needs(tx: LearnerTx, *, interests: bool) -> None:
    """The step he takes comes after the language and, with ``interests``, after his interests."""
    if views.step(tx) == "language" and not onboarding.course_gone(tx) or interests and not tx.learner.interests:
        raise _not_there_yet()


def _of_offered(tx: LearnerTx, picked: Sequence[str]) -> tuple[str, ...]:
    """The interests he ``picked``, as they are kept; refused when one of them is not offered. The games are taken one by
    one and as one topic: his screen may be older than the last change of whether their names are hidden."""
    offered = onboarding.interests_offered(tx.learner)
    if not {*offered, *(GAMES_TOPIC for name in offered if name in GAMES)} >= set(picked):
        raise bad()
    return onboarding.picked_interests(tx, picked)


# ------------------------------------------------------------------------------------------------- the level test


async def test(tx: LearnerTx) -> Answer:
    """The question his level test waits with: that of a test he began, or the first of a new one. Once he is through
    the start a new one is begun as in his profile, which allows one in three months and says when the next may be."""
    outs: Sequence[Out] = []
    if tx.nb is not None:
        outs = await profile.choose(tx, tx.now, "retake", "1")
    else:
        _needs(tx, interests=True)
        if onboarding.course_gone(tx):
            await onboarding.language_again(tx, tx.now)
            return _not_there_yet()
        if await placement.length(tx) == 0:
            raise _old()
        await placement.begin(tx, tx.now)
        if tx.learner.onboarding_step != "placement":  # it was left open while he looked at another step
            tx.update(onboarding_step="placement")
            tx.event("onboarding_step", step="placement")
    asked = await placement.open_question(tx)
    if asked is None:
        why_not = next((out.screen.text for out in outs if isinstance(out, Send)), None)
        return _old(None if why_not is None else views.plain(why_not, views.ui_texts(tx)))
    return views.test(asked)


async def test_answer(tx: LearnerTx, run: int, n: int, option: int | None) -> Answer:
    chosen = placement.DONT_KNOW if option is None else option
    return await _tested(tx, run, n, await placement.answer(tx, tx.now, run, n, chosen, None))


async def test_leave(tx: LearnerTx, run: int) -> Answer:
    """The test ended at the level it has come to so far."""
    left = await placement.answer(tx, tx.now, run, placement.MENU, placement.ESTIMATE, None)
    return await _tested(tx, run, None, left)


async def _tested(tx: LearnerTx, run: int, n: int | None, outs: Sequence[Out]) -> Answer:
    """What the test asks now or, once it is over, its result, after ``outs``: what the flow made of his answer ``n``
    or, with None, of his leaving it."""
    first, asked, ended = outs[0], await placement.open_question(tx), await placement_runs.ended(tx, run)
    if isinstance(first, Send):
        if asked is not None:
            return views.test(asked)
        if ended is None:  # dropped: the content has moved on from its questions
            return _old(views.plain(first.screen.text, views.ui_texts(tx)))
        _settle(tx, outs)
        told = [out.screen.text for out in outs if isinstance(out, Send) and out.about is None]
        return views.test_result(tx, ended, "\n\n".join(told))
    if ended is not None and n in (None, len(ended.pl.answers)):  # it is over: its result was lost on the way
        return views.test_result(tx, ended, await placement.result_again(tx, ended))
    if asked is not None and (asked.run_id, asked.n) == (run, n):
        raise bad()  # an option the question has not
    raise _old()


# ------------------------------------------------------------------------------------------------- practice


async def next_question(tx: LearnerTx, place: Place) -> Json:
    return await _served(tx, place, daily.serve_next(tx, tx.now, resend=True))


async def more(tx: LearnerTx, place: Place) -> Json:
    return await _served(tx, place, controls.one_more(tx, tx.now))


async def later(tx: LearnerTx, place: Place) -> Json:
    return await _served(tx, place, daily.later(tx, tx.now))


async def _served(tx: LearnerTx, place: Place, flow: Awaitable[list[Out]]) -> Json:
    """The question open after ``flow``, or why there is none: his day is done, or the flow's toast says it."""
    waiting = daily.streak_line(tx)
    outs = await flow
    _settle(tx, outs)
    asked = await _open_question(tx, place, _note(tx, waiting))
    return {
        "question": asked,
        "today": await views.today(tx),
        "cards": _news(tx, outs),
        "toast": None if asked is not None else _toast(tx, outs),
    }


def _note(tx: LearnerTx, waiting: str) -> str:
    """The line on his streak that was ``waiting`` for his day's first question, when that was asked just now."""
    return waiting if tx.learner.streak_note is None else ""


async def _open_question(tx: LearnerTx, place: Place, note: str = "") -> Json | None:
    """The question that waits for his answer, whether the bot asked it or the app; None when there is none, or when it
    is not to be shown here: the next one is asked in its place once he asks for it."""
    req = _nb(tx).today.open
    sent = None if req is None else await stock.get_sent(tx, req.serial)
    return None if sent is None or tx.hides(sent.exercise) else await _asked(tx, place, sent, note)


async def _asked(tx: LearnerTx, place: Place, sent: SentExercise, note: str = "") -> Json:
    """``sent`` as a question. One to hear that his phone could not fetch is one to read, as if he had said that he
    cannot listen."""
    if sent.heard and place.audio_url is None:
        await stock.cannot_listen(tx, sent.serial)
        sent = replace(sent, heard=False)
    return views.question(tx, place, sent, note)


async def cannot_listen(tx: LearnerTx, place: Place, serial: int) -> Json:
    """The same question to read. Yesterday's may still be on his screen when the day changes."""
    sent, today = await _sent(tx, serial), _nb(tx).today
    if serial not in [req.serial for req in (today.open, today.late) if req is not None]:
        raise _old()
    await stock.cannot_listen(tx, serial)
    asked = await _asked(tx, place, replace(sent, heard=False))
    return {"question": asked, "today": await views.today(tx), "cards": [], "toast": None}


async def answer(tx: LearnerTx, place: Place, session: Session, serial: int, given: bodies.Answer) -> Answer:
    """His answer to the question with this serial, wherever it was asked. One answered before gives the explanation of
    that answer, whatever he says now; when this phone gave it, all that it was told then, for it may never have heard."""
    sent, before = await _sent(tx, serial), _nb(tx)
    again, option = sent.answered_at is not None, daily.DONT_KNOW
    if given.built is not None and not again:
        await _build(tx, sent, given.built)
        option = daily.BUILT
    elif given.option is not None and not again:
        if sent.built is not None or given.option >= len(sent.exercise.options):
            raise bad()
        option = given.option
    outs = [] if again else await daily.answer(tx, tx.now, serial, option, None)  # the day ends once
    sent = await _sent(tx, serial)
    if sent.outcome is None:
        if sent.expired:
            return Refused(410, "expired")
        elsewhere = tx.content.themes[sent.exercise.theme_id].lang != tx.learner.lang
        raise _old(_toast(tx, outs) if elsewhere else None)
    _settle(tx, outs)
    news, run, request = _news(tx, outs), _run(before, _nb(tx), sent, again=again), f"answer {serial}"
    if again:
        lost = await app_sessions.kept(tx, session, request)
        news, run = (news, run) if lost is None else (lost["cards"], lost["run"])
    elif news:
        await app_sessions.keep(tx, session, request, {"cards": news, "run": run})
    return await views.answered(tx, place, sent, again=again and not _counts(sent, given), run=run, cards=news)


def _counts(sent: SentExercise, given: bodies.Answer) -> bool:
    """The answer that ``sent`` has is the one he gives now: his phone sent it once more, not knowing what came of it."""
    if given.built is not None:
        return sent.outcome is not Outcome.DONT_KNOW and given.built == [*(sent.built or ())]
    if given.option is not None:
        return sent.built is None and given.option == sent.option_index
    return sent.outcome is Outcome.DONT_KNOW


def _run(before: Notebook, after: Notebook, sent: SentExercise, *, again: bool) -> Json | None:
    """How far the short test of the question ``sent`` has come with his answer, by his notebook as the request found
    it: which question of the level check this was, or how many of a test-out are right by now, as the bot counts them;
    ``over`` when it is not under way ``after`` the answer. An answer asked for ``again`` has it for as long as the test
    waits with the question after it."""
    place = daily.run_place(before, sent.purpose)
    if place is None:
        return None
    n, of = place
    if again:
        waits = before.today.open
        if n == 1 or waits is None or waits.serial != sent.serial + 1:
            return None
        n -= 1
    elif sent.purpose is Purpose.TEST_OUT and sent.outcome is not Outcome.RIGHT:
        n -= 1
    return {"n": n, "of": of, "over": daily.run_place(after, sent.purpose) is None}


async def _build(tx: LearnerTx, sent: SentExercise, order: Sequence[int]) -> None:
    """The sentence he built, on its row, in place of the words he may have tapped in the chat."""
    ex = sent.exercise
    if sent.built is None or len(set(order)) < len(order) or max(order) >= len(ex.tiles):
        raise bad()
    if len(order) < tiles.fewest(ex):
        raise bad()  # it is unfinished, whatever it says: the app hands in none like it
    await stock.hold(tx, sent.serial)
    await stock.build(tx, sent.serial, order)


async def question_rule(tx: LearnerTx, serial: int) -> Json:
    sent = await _sent(tx, serial)
    if not daily.has_rule(sent):
        raise _old()
    return views.rule_card(tx, sent.exercise.theme_id)


async def theme_rule(tx: LearnerTx, theme_id: str) -> Json:
    """The rule card of a theme of the language he learns, one no longer taught too."""
    info = tx.content.themes.get(theme_id)
    if info is None or info.lang != tx.learner.lang:
        raise _gone()
    return views.rule_card(tx, theme_id)


async def report(tx: LearnerTx, serial: int) -> Json:
    """Something is wrong with a question he has answered."""
    if (await _sent(tx, serial)).answered_at is None:
        raise _old()
    return {"toast": _toast(tx, await reports.report(tx, tx.now, serial))}


async def _sent(tx: LearnerTx, serial: int) -> SentExercise:
    """The question of his with this serial. One that is not to be shown here (``LearnerTx.hides``) counts as expired: his
    phone lets go of it and asks for the next."""
    sent = await stock.get_sent(tx, serial)
    if sent is None:
        raise _gone()
    if tx.hides(sent.exercise):
        raise Refused(410, "expired")
    return sent


# ------------------------------------------------------------------------------------------------- the coach's buttons

_BUTTONS: dict[str, type[CallbackData]] = {
    cls.__prefix__: cls for cls in (Down, Up, TestOut, PassChoice, Hard, Easy, Misc, Prof)
}


def button(data: str) -> CallbackData | None:
    """The button with this callback data when it is one the app may tap; None for any other."""
    cls = _BUTTONS.get(data.partition(":")[0])
    if cls is None:
        return None
    try:
        tapped = cls.unpack(data)
        if tapped.pack() != data:  # no button is written so, though it can be read
            return None
    except (TypeError, ValueError):  # it cannot be read, or is longer than any button
        return None
    if isinstance(tapped, Down | Up | TestOut | PassChoice):
        known = tapped.v in (0, 1)
    elif isinstance(tapped, Misc):
        known = tapped.k == "en" and tapped.v in ("0", "1")
    elif isinstance(tapped, Prof) and tapped.k == "lvl":
        known = tapped.v.rpartition("-")[2] in Level.__members__
    elif isinstance(tapped, Prof):
        known = (tapped.k, tapped.v) in {("retake", "1"), ("pause", "1"), ("pause", "0")}
    else:
        known = True
    return tapped if known else None


async def act(tx: LearnerTx, place: Place, session: Session, data: str) -> Json:
    """A tap on a button of a card, of his plan or of his profile. The question or the test it brings opens at once,
    and so does the question he has to answer first, with the line that says so. One whose work is done says that the
    button is old, unless it is this phone's last tap come again."""
    tapped = button(data)
    if tapped is None:
        raise bad()
    waiting, under_way = daily.streak_line(tx), _under_way(tx, tapped)
    outs = [] if under_way else await _tapped(tx, tapped)
    t = views.ui_texts(tx)
    first = outs == [Toast(t.TOAST_ANSWER_OPEN_FIRST)]
    if under_way or first:  # a test's next question is open before it is asked: he may not have gone on to it
        outs = [*outs, *await daily.serve_next(tx, tx.now, resend=True)]
    _settle(tx, outs)
    asks = under_way or first or any(isinstance(out, Send) and out.about == QUESTION for out in outs)
    brought: Json = {"toast": _toast(tx, outs), "cards": _news(tx, outs), "asks": asks}
    request = f"act {data!r}"  # as it is written in code: a text column takes no NUL
    if outs == [Toast(t.TOAST_OLD_BUTTON)]:
        brought = await app_sessions.kept(tx, session, request, within=_LOST_WITHIN) or brought
    else:
        await app_sessions.keep(tx, session, request, brought)
    of_test = isinstance(tapped, Prof) and tapped.k == "retake"
    question = await _open_question(tx, place, _note(tx, waiting)) if brought["asks"] and not of_test else None
    asked = await placement.open_question(tx) if brought["asks"] and of_test else None
    return {
        "toast": brought["toast"] if question is None or first else None,
        "cards": brought["cards"],
        "question": question,
        "test": None if asked is None else views.test(asked)["test"],
        "me": views.me(tx),
        "today": await views.today(tx),
    }


def _under_way(tx: LearnerTx, tapped: CallbackData) -> bool:
    """The short test he asks for has begun, and one of its questions is open: what the first tap brought was lost on
    its way, or he left the test and comes back to it."""
    opened = _nb(tx).today.open
    if opened is None or not isinstance(tapped, Up | TestOut) or tapped.v != 1:
        return False
    if isinstance(tapped, Up):
        return opened.purpose is Purpose.LEVEL_UP_CHECK
    return opened.purpose is Purpose.TEST_OUT and opened.theme_id == tapped.th


async def _tapped(tx: LearnerTx, tapped: CallbackData) -> list[Out]:
    now = tx.now
    if isinstance(tapped, Hard):
        return await controls.too_hard(tx, now)
    if isinstance(tapped, Easy):
        return await controls.too_easy(tx, now)
    if isinstance(tapped, Down):
        return await controls.move_down(tx, now, tapped.v == 1)
    if isinstance(tapped, PassChoice):
        return await controls.pass_choice(tx, now, tapped.th, tapped.v == 1)
    if isinstance(tapped, Misc):
        return await profile.english_offer(tx, now, tapped.v == "1")
    if isinstance(tapped, Prof):
        return await profile.choose(tx, now, tapped.k, tapped.v)
    assert isinstance(tapped, Up | TestOut), "every other button is above"
    if isinstance(tapped, Up):
        return await controls.level_up(tx, now, tapped.v == 1)
    return await controls.test_out(tx, now, tapped.th, tapped.v == 1)


# ------------------------------------------------------------------------------------------------- settings and words


async def settings(tx: LearnerTx, given: bodies.Settings) -> Json:
    """The settings he changes, all of them or, when one is no good, none. The rules are the profile's own. What is
    asked after his first questions ends with its ``first`` answer, or with the time he tells: his days then begin at
    that time. A number of questions or a zone alone leaves that and his next day as they are."""
    now, asked = tx.now, tx.learner.setup_step
    if given.zone is not None and not zone_ok(given.zone):
        raise bad()
    if given.interests is not None:
        tx.update(interests=_of_offered(tx, given.interests))
    if given.ui is not None:
        await screens.language(tx, given.ui, None)
    if given.explain is not None:
        await profile.choose(tx, now, "lang", given.explain)
    if given.sound is not None:
        await profile.choose(tx, now, "sound", str(int(given.sound)))
    said: list[Out] = []
    if given.questions is not None:
        said += await profile.choose(tx, now, "q", str(given.questions))
    ends = asked is not None and (given.first or asked in onboarding.SETTINGS and given.time is not None)
    if ends:
        await _first_settings(tx, given)
    else:
        if given.zone in onboarding.ZONES:
            await profile.choose(tx, now, "tz", given.zone)
        elif given.zone is not None:
            await days.reschedule(tx, _local_time(tx), given.zone, now)
        if given.time is not None:
            said += await profile.choose(tx, now, "time", given.time.replace(":", ""))
    if ends or given.first:  # told again when the answer to the first time was lost on its way
        said = [onboarding.all_set(tx, _local_time(tx))]
    if given.paused is not None:
        profile.pause(tx, given.paused)  # today's first question comes when he goes on, with the line that waits for it
    t = views.ui_texts(tx)
    toast = "\n".join(views.plain(out.screen.text, t) for out in said if isinstance(out, Send))
    return {"me": views.me(tx), "today": await views.today(tx), "toast": toast or None}


async def _first_settings(tx: LearnerTx, given: bodies.Settings) -> None:
    """The end of what is asked after his first questions. The day card that waited for his time in the chat counts as
    shown."""
    zone = given.zone or tx.learner.zone
    assert zone is not None, "a learner past the start has a zone"
    local = _local_time(tx) if given.time is None else time.fromisoformat(given.time)
    await onboarding.end_settings(tx, tx.now, local, zone)
    _settle(tx, [out for out in await daily.waiting_card(tx) if isinstance(out, Send) and out.about == DAY])


def _local_time(tx: LearnerTx) -> time:
    assert tx.learner.local_time is not None, "a learner past the start has his time"
    return tx.learner.local_time


async def review_word(tx: LearnerTx, word_id: int, given: bodies.Review) -> Json:
    """His answer on a word. One already given, here or in the bot, changes nothing."""
    word = await words.get_due(tx, word_id, given.due_day)
    if word is not None:
        await words.review(tx, word, given.known)
    return {"due": (await words.counts(tx)).due}


# ------------------------------------------------------------------------------------------------- what a flow brought


def _settle(tx: LearnerTx, outs: Sequence[Out]) -> None:
    """The day's card and the offers among ``outs`` count as shown today, as they do once Telegram has accepted
    them."""
    for out in outs:
        if isinstance(out, Send):
            tx.update(**{name: day for name, day in out.marks.items() if getattr(tx.learner, name) < day})


def _news(tx: LearnerTx, outs: Sequence[Out]) -> list[Json]:
    """The messages of ``outs`` that the app has no screen for."""
    t = views.ui_texts(tx)
    news = [out.screen for out in outs if isinstance(out, Send) and out.about is None]
    return [views.card(screen, t, lambda data: button(data) is not None) for screen in news]


def _toast(tx: LearnerTx, outs: Sequence[Out]) -> str | None:
    said = next((out.text for out in outs if isinstance(out, Toast) and out.text), None)
    return None if said is None else views.plain(said, views.ui_texts(tx))


def _nb(tx: LearnerTx) -> Notebook:
    assert tx.nb is not None, "a learner past the start has a notebook"
    return tx.nb
