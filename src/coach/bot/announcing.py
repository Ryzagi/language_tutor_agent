"""/notify, for the admins alone: ``/notify <text>`` shows the announcement as the learners will see it, with a button
that sends it to all of them and one that drops it. Nothing goes out before that tap. The preview itself holds the
text until then, so a restart in between loses nothing. To anyone else the command is typed text, as any unknown one."""

import html
from typing import TYPE_CHECKING

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, Message

from coach.flow.out import MAX_TEXT, Button, Edit, Out, Screen, Send, Toast
from coach.render.callbacks import Announce
from coach.store import announce

if TYPE_CHECKING:
    from coach.bot.app import Deps

USAGE = (
    "📣 Send <code>/notify</code> and the text in one message, for example:\n\n"
    "<code>/notify New topic: Travel and moving. Turn it on in /menu</code>\n\n"
    "Bold, links and line breaks are kept. You will see a preview first."
)
TOO_LONG = "This text is too long for one Telegram message. Please make it shorter."
REFUSED = "Telegram did not accept this text, so there is no preview and nothing will be sent."
SEND = "📣 Send to all: {n}"
CANCEL = "Cancel"
QUEUED = "✅ Sending now. Recipients: {n}."
ALREADY = "Already sent."
CANCELLED = "Cancelled, nobody got it."
LOST = "This preview is too old. Send /notify again."


def register(router: Router, deps: "Deps") -> None:
    """The command and its two buttons on ``router``, when there is an admin."""
    admins = deps.settings.admin_ids
    if not admins:
        return

    async def on_notify(message: Message, command: CommandObject, bot: Bot) -> None:
        text = _announcement(message, command)
        if text is None:
            await deps.sender.deliver(bot, message.chat.id, 0, [Send(Screen(USAGE))])
            return
        if len(text) > MAX_TEXT:  # a Screen would cut it without a word
            await deps.sender.deliver(bot, message.chat.id, 0, [Send(Screen(TOO_LONG))])
            return
        rows = (
            (Button(SEND.format(n=await announce.audience(deps.pool)), Announce(k="send").pack()),),
            (Button(CANCEL, Announce(k="no").pack()),),
        )
        accepted = await deps.sender.deliver_counting(bot, message.chat.id, 0, [Send(Screen(text, rows))])
        if accepted == 0:
            await deps.sender.deliver(bot, message.chat.id, 0, [Send(Screen(REFUSED))])

    async def on_choice(query: CallbackQuery, callback_data: Announce, bot: Bot) -> None:
        preview = query.message
        outs: list[Out]
        if not isinstance(preview, Message) or not preview.text:  # Telegram no longer shows the bot its text
            outs = [Toast(LOST)]
        elif callback_data.k == "send":
            text = preview.html_text
            queued = await announce.queue(
                deps.pool, text, deps.clock(), chat=preview.chat.id, message=preview.message_id
            )
            closed = Edit(preview.message_id, Screen(text))  # the preview without its buttons
            outs = [closed, Toast(ALREADY)] if queued is None else [closed, Send(Screen(QUEUED.format(n=queued)))]
        else:
            outs = [Edit(preview.message_id, Screen(CANCELLED))]
        await deps.sender.deliver(bot, query.from_user.id, 0, outs, callback_query_id=query.id)

    router.message.register(on_notify, Command("notify"), F.from_user.id.in_(admins), F.chat.type == ChatType.PRIVATE)
    router.callback_query.register(on_choice, Announce.filter(), F.from_user.id.in_(admins))


def _announcement(message: Message, command: CommandObject) -> str | None:
    """The text after the command as HTML, with the formatting he gave it; None when there is none."""
    if not (command.args or "").strip():
        return None
    parts = message.html_text.split(maxsplit=1)
    if parts[0].startswith("/") and "<" not in parts[0] and len(parts) == 2:
        return parts[1].strip()
    return html.escape(command.args or "", quote=False).strip()  # formatting that begins at the command: dropped
