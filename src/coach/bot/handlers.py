"""The learner's handlers: each action is one transaction on his row, the days crossed since his last action opened
first (``daily.enter``), then the action's flow; Telegram is called only after the commit, and a tap is answered even
when its flow failed. Flows are called through their module, so tests can replace them.

A learner is answered in his interface language (``texts.of`` of his stored ``language_code``); a stranger, who has no
row yet, in the language of his Telegram client."""

import contextlib
import re
from collections.abc import Awaitable, Callable
from datetime import datetime
from types import ModuleType
from typing import TYPE_CHECKING, Any

from aiogram import Bot, F, Router
from aiogram.enums import ChatMemberStatus
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import CallbackQuery, ChatMemberUpdated, Message

from coach.bot import announcing, taps
from coach.bot.board import Boards
from coach.flow import (
    account,
    app_code,
    ask,
    away,
    controls,
    courses,
    daily,
    friends,
    onboarding,
    placement,
    profile,
    reports,
    screens,
    words,
)
from coach.flow.out import Out, Screen, Send, Toast
from coach.render import numbers as numbers_render
from coach.render import texts
from coach.render.callbacks import (
    Ans,
    Ask,
    Down,
    Easy,
    Fr,
    Hard,
    Later,
    Menu,
    Misc,
    More,
    Next,
    Onb,
    PassChoice,
    Plc,
    Prof,
    Report,
    Rule,
    TestOut,
    Tile,
    Up,
    Wd,
)
from coach.store import numbers as numbers_store
from coach.store.learners import LearnerTx, NewLearner, learner_tx

if TYPE_CHECKING:
    from coach.bot.app import Deps

Flow = Callable[[LearnerTx, datetime], Awaitable[list[Out]]]
# The data of the greeting's button to the other interface language: on a greeting sent before 2027-01-01, and, on one
# that has turned since, with the language it has turned into.
_OLD_SWITCH = Onb(k="greeting", v="lang").pack()
_ASKED_BEFORE = {Onb(k="greeting", v="ru").pack(): "en", Onb(k="greeting", v="en").pack(): "ru"}
_CYRILLIC = re.compile(r"[а-яё]", re.IGNORECASE)


def _texts(tx: LearnerTx) -> ModuleType:
    """His texts, in his interface language."""
    return texts.of(tx.learner.language_code)


def _chat(tx: LearnerTx) -> int:
    """The chat of a learner found by his Telegram user id."""
    assert tx.learner.chat_id is not None, "a learner with a Telegram user has a chat"
    return tx.learner.chat_id


async def _tap(deps: "Deps", bot: Bot, query: CallbackQuery, flow: Flow) -> None:
    now = deps.clock()
    try:
        async with learner_tx(deps.pool, deps.contents, query.from_user.id, now) as tx:
            if tx is None:
                outs: list[Out] = [Toast(texts.of(query.from_user.language_code).TOAST_PRESS_START)]
                chat_id, learner_id = query.from_user.id, 0
            else:
                taps.note_button(tx, query.data)
                if tx.learner.onboarding_step == "done" and tx.learner.waiting_for is not None:
                    tx.update(waiting_for=None)  # any tap of his ends the wait for his topic; its own tap asks again
                outs = await daily.enter(tx, now) + await flow(tx, now)
                chat_id, learner_id = _chat(tx), tx.learner.id
    except Exception:
        with contextlib.suppress(TelegramAPIError):  # the tap is answered even when the flow failed
            await deps.sender.deliver(bot, query.from_user.id, 0, [], callback_query_id=query.id)
        raise
    await deps.sender.deliver(bot, chat_id, learner_id, outs, callback_query_id=query.id)  # after the commit


async def _say(
    deps: "Deps", bot: Bot, message: Message, flow: Flow, *, committed: Callable[[], None] | None = None
) -> None:
    """``committed`` is called once the transaction has committed, before anything is sent."""
    user = message.from_user
    assert user is not None, "a message in a private chat has a sender"
    now = deps.clock()
    async with learner_tx(deps.pool, deps.contents, user.id, now) as tx:
        if tx is None:
            outs: list[Out] = [Toast(texts.of(user.language_code).REPLY_PRESS_START)]
            chat_id, learner_id = message.chat.id, 0
        else:
            taps.note_message(tx, message)
            outs = await daily.enter(tx, now) + await flow(tx, now)
            chat_id, learner_id = _chat(tx), tx.learner.id
    if committed is not None:
        committed()
    await deps.sender.deliver(bot, chat_id, learner_id, outs)  # after the commit


def _old_greeting_names(query: CallbackQuery) -> str | None:
    """The interface language that the tapped button of a greeting sent before 2027-01-01 names. Its data is the same
    for either, so its label tells, which has always named the language in itself. A greeting that a tap before this
    one has turned carries the button to the language he left by now: he asked for the other one. None for any other
    button, and where Telegram does not give the message."""
    markup = query.message.reply_markup if isinstance(query.message, Message) else None
    if query.data != _OLD_SWITCH or markup is None:
        return None
    for button in (button for row in markup.inline_keyboard for button in row):
        if button.callback_data == _OLD_SWITCH:
            return "ru" if _CYRILLIC.search(button.text) else "en"
        if button.callback_data in _ASKED_BEFORE:
            return _ASKED_BEFORE[button.callback_data]
    return None


async def _next(tx: LearnerTx, now: datetime) -> list[Out]:
    """Next, or an old button while he has no notebook: tapped after he deleted his data and pressed /start."""
    if tx.nb is None:
        return [Toast(_texts(tx).TOAST_OLD_BUTTON)]
    return await daily.serve_next(tx, now)


async def _later(tx: LearnerTx, now: datetime) -> list[Out]:
    """Later today, or an old button while he has no notebook, as for Next."""
    if tx.nb is None:
        return [Toast(_texts(tx).TOAST_OLD_BUTTON)]
    return await daily.later(tx, now)


async def _today(tx: LearnerTx, now: datetime) -> list[Out]:
    """/today: the open question sent again, or the next one; during onboarding his step again."""
    if tx.learner.onboarding_step != "done":
        return await onboarding.start(tx, now, new=False)
    return await daily.serve_next(tx, now, resend=True)


async def _onboarded(tx: LearnerTx, now: datetime, screen: Callable[[LearnerTx], Awaitable[list[Out]]]) -> list[Out]:
    """``screen``, or his onboarding step again while he is still in onboarding."""
    if tx.learner.onboarding_step != "done":
        return await onboarding.start(tx, now, new=False)
    return await screen(tx)


async def _typed(tx: LearnerTx, now: datetime, text: str | None) -> list[Out]:
    """Anything typed that no command takes: his own topic while he is asked for one, in onboarding or in the profile,
    else the use-buttons reply."""
    if tx.learner.waiting_for == "custom_interest" and text is not None:
        if tx.learner.onboarding_step == "done":
            return await profile.typed(tx, now, text)
        return await onboarding.typed(tx, now, text)
    return [Toast(_texts(tx).REPLY_USE_BUTTONS)]


async def _control(
    tx: LearnerTx, now: datetime, flow: Callable[..., Awaitable[list[Out]]], *args: Any, **kwargs: Any
) -> list[Out]:
    """A control's flow with ``args`` and ``kwargs``; an old button for a learner still in onboarding, whom a control's
    button reaches only from an old message."""
    if tx.learner.onboarding_step != "done":
        return [Toast(_texts(tx).TOAST_OLD_BUTTON)]
    return await flow(tx, now, *args, **kwargs)


async def _practice(tx: LearnerTx, now: datetime, flow: Callable[..., Awaitable[list[Out]]], *args: Any) -> list[Out]:
    """A control that works on his plan, with ``args``: while his course is away he is told so instead."""
    if tx.learner.onboarding_step == "done" and tx.course_away:
        return away.told(tx)
    return await _control(tx, now, flow, *args)


def build_router(deps: "Deps") -> Router:
    """A fresh router of the learner's handlers, serving private chats only."""
    router = Router(name="learner")
    boards = Boards(deps.pool, deps.sender, deps.clock)
    router.message.filter(F.chat.type == "private")
    router.callback_query.filter(F.message.chat.type == "private")
    router.my_chat_member.filter(F.chat.type == "private")

    async def on_ans(query: CallbackQuery, callback_data: Ans, bot: Bot) -> None:
        message_id = query.message.message_id if query.message is not None else 0
        await boards.settled(query.from_user.id, message_id)
        await _tap(
            deps,
            bot,
            query,
            lambda tx, now: daily.answer(
                tx, now, callback_data.s, callback_data.o, message_id, ask=deps.ask is not None
            ),
        )

    async def on_tile(query: CallbackQuery, callback_data: Tile, bot: Bot) -> None:
        if await boards.tap(bot, query, callback_data):
            return
        message_id = query.message.message_id if query.message is not None else 0
        await _tap(
            deps,
            bot,
            query,
            lambda tx, now: daily.answered_elsewhere(tx, now, callback_data.s, message_id, ask=deps.ask is not None),
        )

    async def on_next(query: CallbackQuery, callback_data: Next, bot: Bot) -> None:
        await _tap(deps, bot, query, _next)

    async def on_later(query: CallbackQuery, callback_data: Later, bot: Bot) -> None:
        await _tap(deps, bot, query, _later)

    async def on_rule(query: CallbackQuery, callback_data: Rule, bot: Bot) -> None:
        await _tap(deps, bot, query, lambda tx, now: daily.rule(tx, now, callback_data.s))

    async def on_report(query: CallbackQuery, callback_data: Report, bot: Bot) -> None:
        await _tap(deps, bot, query, lambda tx, now: reports.report(tx, now, callback_data.s))

    async def on_placement(query: CallbackQuery, callback_data: Plc, bot: Bot) -> None:
        message_id = query.message.message_id if query.message is not None else 0
        await _tap(
            deps,
            bot,
            query,
            lambda tx, now: placement.answer(tx, now, callback_data.r, callback_data.q, callback_data.o, message_id),
        )

    async def on_onb(query: CallbackQuery, callback_data: Onb, bot: Bot) -> None:
        message_id = query.message.message_id if query.message is not None else None
        value = _old_greeting_names(query) or callback_data.v
        await _tap(
            deps,
            bot,
            query,
            lambda tx, now: onboarding.choose(tx, now, callback_data.k, value, message_id=message_id),
        )

    async def on_misc_cont(query: CallbackQuery, callback_data: Misc, bot: Bot) -> None:
        """The follow-up's button (§7): his onboarding step again."""
        await _tap(deps, bot, query, lambda tx, now: onboarding.start(tx, now, new=False))

    async def on_more(query: CallbackQuery, callback_data: More, bot: Bot) -> None:
        await _tap(deps, bot, query, lambda tx, now: _practice(tx, now, controls.one_more))

    async def on_hard(query: CallbackQuery, callback_data: Hard, bot: Bot) -> None:
        await _tap(deps, bot, query, lambda tx, now: _practice(tx, now, controls.too_hard))

    async def on_easy(query: CallbackQuery, callback_data: Easy, bot: Bot) -> None:
        await _tap(deps, bot, query, lambda tx, now: _practice(tx, now, controls.too_easy))

    async def on_down(query: CallbackQuery, callback_data: Down, bot: Bot) -> None:
        await _tap(deps, bot, query, lambda tx, now: _practice(tx, now, controls.move_down, callback_data.v == 1))

    async def on_up(query: CallbackQuery, callback_data: Up, bot: Bot) -> None:
        await _tap(deps, bot, query, lambda tx, now: _practice(tx, now, controls.level_up, callback_data.v == 1))

    async def on_plan_themes(query: CallbackQuery, callback_data: Misc, bot: Bot) -> None:
        """The plan's button to its other themes, or a page button of that list."""
        message_id = query.message.message_id if query.message is not None else None

        async def themes(tx: LearnerTx, now: datetime) -> list[Out]:
            return await _onboarded(tx, now, lambda tx: screens.plan_themes(tx, callback_data.v, message_id))

        await _tap(deps, bot, query, themes)

    async def on_test_out(query: CallbackQuery, callback_data: TestOut, bot: Bot) -> None:
        await _tap(
            deps,
            bot,
            query,
            lambda tx, now: _practice(tx, now, controls.test_out, callback_data.th, callback_data.v == 1),
        )

    async def on_pass_choice(query: CallbackQuery, callback_data: PassChoice, bot: Bot) -> None:
        await _tap(
            deps,
            bot,
            query,
            lambda tx, now: _practice(tx, now, controls.pass_choice, callback_data.th, callback_data.v == 1),
        )

    async def on_start(message: Message, bot: Bot, command: CommandObject) -> None:
        """/start: a stranger is signed up and greeted; anyone else gets his current step again. Its payload may be
        another learner's invite (``friends``): it connects a stranger only once he is signed up, and the one line it
        may bring comes first. From the phone app, while its interface is on, it brings anyone else his code in place
        of his step."""
        assert message.from_user is not None  # private chats only
        now, user, payload = deps.clock(), message.from_user, command.args
        for_app = payload == app_code.PAYLOAD and deps.settings.app_limit is not None
        async with learner_tx(deps.pool, deps.contents, user.id, now) as tx:
            if tx is not None:
                taps.note_message(tx, message)
                learner_id = tx.learner.id
                entered = await daily.enter(tx, now)
                outs = await friends.start(tx, now, user.first_name, payload)  # the one line comes first
                outs += entered
                outs += await app_code.show(tx, now) if for_app else await onboarding.start(tx, now, new=False)
        if tx is None:  # a stranger: signed up unless the closed beta is full (§21)
            new = NewLearner(message.chat.id, user.language_code, limit=deps.settings.beta_limit)
            async with learner_tx(deps.pool, deps.contents, user.id, now, create=new) as created:
                if created is not None:
                    learner_id = created.learner.id
                    outs = await onboarding.start(created, now, new=True, payload=payload)
                    outs = await friends.signed_up(created, now, user.first_name, payload) + outs  # its line first
            if created is None:  # full: the count is taken inside the sign-up, so two strangers cannot share a place
                full = Screen(texts.of(user.language_code).REPLY_BETA_FULL)
                await deps.sender.deliver(bot, message.chat.id, 0, [Send(full)])
                return
        await deps.sender.deliver(bot, message.chat.id, learner_id, outs)  # after the commit

    def _friends(first_name: str | None) -> Flow:
        """The friends screen, his Telegram first name kept as his name."""
        return lambda tx, now: friends.show(tx, now, first_name, bot_username=deps.bot_username, seeds=deps.seeds)

    async def on_friends(message: Message, bot: Bot) -> None:
        """/friends works at any step."""
        first_name = message.from_user.first_name if message.from_user is not None else None
        await _say(deps, bot, message, _friends(first_name))

    async def on_friends_tap(query: CallbackQuery, callback_data: Misc, bot: Bot) -> None:
        """The profile's Friends button: the same screen as /friends, as a new message."""
        await _tap(deps, bot, query, _friends(query.from_user.first_name))

    async def on_fr(query: CallbackQuery, callback_data: Fr, bot: Bot) -> None:
        """The friends screen's controls, at any step as /friends, edited into the tapped message."""
        message_id = query.message.message_id if query.message is not None else None
        first_name, key, value = query.from_user.first_name, callback_data.k, callback_data.v
        await _tap(
            deps,
            bot,
            query,
            lambda tx, now: friends.choose(
                tx,
                now,
                first_name,
                key,
                value,
                message_id=message_id,
                bot_username=deps.bot_username,
                seeds=deps.seeds,
            ),
        )

    async def on_menu(message: Message, bot: Bot) -> None:
        """/menu, the one command the bot lists, works at any step."""
        await _say(deps, bot, message, lambda tx, now: screens.menu(tx))

    async def on_menu_tap(query: CallbackQuery, callback_data: Menu, bot: Bot) -> None:
        """A button of the menu: the screen its command opens, as a new message under the menu; the language button
        and its choices, at any step, and his words in the tapped message itself."""
        key, first_name = callback_data.k, query.from_user.first_name
        message_id = query.message.message_id if query.message is not None else None

        async def opened(tx: LearnerTx, now: datetime) -> list[Out]:
            if key == screens.UI_LANG:
                return await screens.language(tx, None, message_id)
            if key.startswith(f"{screens.UI_LANG}-"):
                return await screens.language(tx, key.removeprefix(f"{screens.UI_LANG}-"), message_id)
            if key == "today":
                return await _today(tx, now)
            if key == "plan":
                return await _onboarded(tx, now, screens.plan)
            if key == "stats":
                return await _onboarded(tx, now, screens.stats)
            if key.startswith(f"{screens.STATS}-"):
                lang = key.removeprefix(f"{screens.STATS}-")
                return await _onboarded(tx, now, lambda tx: screens.stats(tx, lang, message_id))
            if key == screens.COURSE:
                return await _onboarded(tx, now, lambda tx: profile.choose(tx, now, courses.KEY, "menu"))
            if key == "words":  # in the menu's own message, as the language is
                return await _onboarded(tx, now, lambda tx: words.show(tx, message_id))
            if key == "profile":
                return await _onboarded(tx, now, profile.show)
            if key == "friends":
                return await _friends(first_name)(tx, now)
            if key == "help":
                return await screens.help(tx)
            if key == "cont":  # the onboarding menu's button: his step again, or the menu once he is through
                return await _onboarded(tx, now, screens.menu)
            return [Toast(_texts(tx).TOAST_OLD_BUTTON)]

        await _tap(deps, bot, query, opened)

    async def on_wd(query: CallbackQuery, callback_data: Wd, bot: Bot) -> None:
        """A button of his words, or the day card's button to them."""
        message_id = query.message.message_id if query.message is not None else None
        await _tap(deps, bot, query, lambda tx, now: _control(tx, now, words.choose, callback_data, message_id))

    async def on_today(message: Message, bot: Bot) -> None:
        await _say(deps, bot, message, _today)

    async def on_plan(message: Message, bot: Bot) -> None:
        await _say(deps, bot, message, lambda tx, now: _onboarded(tx, now, screens.plan))

    async def on_stats(message: Message, bot: Bot) -> None:
        await _say(deps, bot, message, lambda tx, now: _onboarded(tx, now, screens.stats))

    async def on_help(message: Message, bot: Bot) -> None:
        """/help works at any step."""
        await _say(deps, bot, message, lambda tx, now: screens.help(tx))

    async def on_profile(message: Message, bot: Bot) -> None:
        await _say(deps, bot, message, lambda tx, now: _onboarded(tx, now, profile.show))

    async def on_prof(query: CallbackQuery, callback_data: Prof, bot: Bot) -> None:
        message_id = query.message.message_id if query.message is not None else None
        await _tap(
            deps,
            bot,
            query,
            lambda tx, now: _control(tx, now, profile.choose, callback_data.k, callback_data.v, message_id=message_id),
        )

    async def on_missed(query: CallbackQuery, callback_data: Misc, bot: Bot) -> None:
        """A choice on the three-missed-days notice."""
        await _tap(deps, bot, query, lambda tx, now: _control(tx, now, profile.missed_choice, callback_data.v))

    async def on_english(query: CallbackQuery, callback_data: Misc, bot: Bot) -> None:
        """His answer to the English explanations offer."""
        await _tap(deps, bot, query, lambda tx, now: _control(tx, now, profile.english_offer, callback_data.v == "1"))

    async def on_phones(query: CallbackQuery, callback_data: Misc, bot: Bot) -> None:
        """The button that signs his phones out of the app. It works at any step, and without the app's interface."""
        message_id = query.message.message_id if query.message is not None else None
        await _tap(deps, bot, query, lambda tx, now: app_code.sign_out(tx, message_id))

    async def on_del(query: CallbackQuery, callback_data: Misc, bot: Bot) -> None:
        """Delete my data (§17). The ``yes`` step is ``_tap`` with three changes: the tap is not recorded, since his
        events go with him, what ``daily.enter`` returned is dropped, since its messages would too, and delivery has no
        learner id, since no row is left to record a message id on."""
        step = callback_data.v
        if step != "yes":
            await _tap(deps, bot, query, lambda tx, now: account.delete(tx, now, step))
            return
        now = deps.clock()
        outs: list[Out] = [Toast(texts.of(query.from_user.language_code).TOAST_PRESS_START)]
        try:
            async with learner_tx(deps.pool, deps.contents, query.from_user.id, now) as tx:
                if tx is not None:
                    await daily.enter(tx, now)  # an action like any other: it may cross a day boundary first
                    outs = await account.delete(tx, now, step)
        except Exception:
            with contextlib.suppress(TelegramAPIError):  # the tap is answered even when the deletion failed
                await deps.sender.deliver(bot, query.from_user.id, 0, [], callback_query_id=query.id)
            raise
        await deps.sender.deliver(bot, query.from_user.id, 0, outs, callback_query_id=query.id)  # after the commit

    async def on_member(update: ChatMemberUpdated) -> None:
        """He blocked or unblocked the bot: only his row changes; nothing is sent and his day is not entered."""
        now = deps.clock()
        async with learner_tx(deps.pool, deps.contents, update.from_user.id, now) as tx:
            if tx is None:
                return
            status = update.new_chat_member.status
            if status == ChatMemberStatus.KICKED and tx.learner.blocked_at is None:
                tx.update(blocked_at=now)
                tx.event("blocked")
            elif status == ChatMemberStatus.MEMBER:
                tx.event("unblocked")  # daily.enter clears blocked_at on his next action

    async def on_ask(query: CallbackQuery, callback_data: Ask, bot: Bot) -> None:
        """The button that asks the coach a question, and the one that ends the wait for it."""
        message_id = query.message.message_id if query.message is not None else 0
        if callback_data.k == "no":
            await _tap(deps, bot, query, lambda tx, now: ask.cancel(tx, callback_data.s, message_id))
            return
        await _tap(deps, bot, query, lambda tx, now: _control(tx, now, ask.start, deps.ask, callback_data.s))

    async def on_text(message: Message, bot: Bot) -> None:
        """A question to the coach while the bot waits for one, else as ``_typed`` says. The question is answered in
        the background (``asking.Desk``), after this transaction has committed."""
        desk = deps.ask
        questions: list[ask.Question] = []
        if desk is None:
            await _say(deps, bot, message, lambda tx, now: _typed(tx, now, message.text))
            return

        async def typed(tx: LearnerTx, now: datetime) -> list[Out]:
            outs, question = await ask.typed(tx, now, desk, message.text, message.message_id)
            if question is not None:
                questions.append(question)
            return await _typed(tx, now, message.text) if outs is None else outs

        def committed() -> None:
            for question in questions:
                desk.answer(bot, question)

        await _say(deps, bot, message, typed, committed=committed)

    router.callback_query.register(on_ans, Ans.filter())
    router.callback_query.register(on_tile, Tile.filter())
    router.callback_query.register(on_next, Next.filter())
    router.callback_query.register(on_later, Later.filter())
    router.callback_query.register(on_rule, Rule.filter())
    router.callback_query.register(on_report, Report.filter())
    router.callback_query.register(on_placement, Plc.filter())
    router.callback_query.register(on_onb, Onb.filter())
    router.callback_query.register(on_misc_cont, Misc.filter(F.k == "cont"))
    router.callback_query.register(on_more, More.filter())
    router.callback_query.register(on_hard, Hard.filter())
    router.callback_query.register(on_easy, Easy.filter())
    router.callback_query.register(on_down, Down.filter())
    router.callback_query.register(on_up, Up.filter())
    router.callback_query.register(on_test_out, TestOut.filter())
    router.callback_query.register(on_pass_choice, PassChoice.filter())
    router.callback_query.register(on_prof, Prof.filter())
    router.callback_query.register(on_missed, Misc.filter(F.k == "missed"))
    router.callback_query.register(on_english, Misc.filter(F.k == "en"))
    router.callback_query.register(on_phones, Misc.filter((F.k == "phones") & (F.v == "out")))
    router.callback_query.register(on_del, Misc.filter(F.k == "del"))
    router.callback_query.register(on_friends_tap, Misc.filter(F.k == "friends"))
    router.callback_query.register(on_plan_themes, Misc.filter(F.k == screens.THEMES))
    router.callback_query.register(on_fr, Fr.filter())
    router.callback_query.register(on_menu_tap, Menu.filter())
    router.callback_query.register(on_wd, Wd.filter())
    router.callback_query.register(on_ask, Ask.filter())
    router.message.register(on_start, CommandStart())
    router.message.register(on_menu, Command("menu"))
    router.message.register(on_today, Command("today"))
    router.message.register(on_plan, Command("plan"))
    router.message.register(on_stats, Command("stats"))
    router.message.register(on_help, Command("help"))
    router.message.register(on_profile, Command("profile"))
    router.message.register(on_friends, Command("friends"))
    router.my_chat_member.register(on_member)
    if deps.settings.admin_chat_id is not None:  # hidden: in any other chat it is typed text, as any unknown command

        async def on_numbers(message: Message, bot: Bot) -> None:
            """/numbers in the founder's own chat: his report, with no learner's row touched."""
            posthog = deps.settings.posthog_key is not None
            numbers = await numbers_store.read(deps.pool, deps.clock(), posthog=posthog)
            outs = [Send(Screen(numbers_render.report(numbers)))]
            await deps.sender.deliver(bot, message.chat.id, 0, outs)

        router.message.register(on_numbers, Command("numbers"), F.chat.id == deps.settings.admin_chat_id)
    if deps.settings.app_limit is not None:  # as hidden: the app tells its learners of the command

        async def on_app(message: Message, bot: Bot) -> None:
            """/app at any step: the code that lets him into the phone app."""
            await _say(deps, bot, message, app_code.show)

        router.message.register(on_app, Command("app"))
    announcing.register(router, deps)
    typed = Router(name="typed")  # after the router's own handlers, so any command wins over typed text
    typed.message.register(on_text)
    router.include_router(typed)
    return router
