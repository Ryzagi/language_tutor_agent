"""Friends (2026-12-10): the invite link, what opening it does, and the friends screen with the weekly board.

A learner's link is ``https://t.me/<bot>?start=ref_<code>``; his code is made the first time he opens the friends
screen. A stranger who signs up by it was invited by the code's owner: the two are friends at once, and the owner is
told by one notice through the outbox. A learner who opens another's link becomes his friend without being invited.
His own code, a code nobody holds and any other payload change nothing and say nothing. His name for his friends is his
Telegram first name, kept on every /start and every opening of the screen.

The board ranks him and his friends by the learner-days each completed this week, from Monday 00:00 on his own clock
(UTC while he has no zone), then by streak, then by name. A friend is shown by his name, streak and days only: nothing
here reads a level, a theme or an answer. Names are escaped in the text; the share button carries a URL, not HTML."""

import html
import random
import re
import string
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, time, timedelta
from urllib.parse import quote, urlencode
from zoneinfo import ZoneInfo

from coach.flow.out import Button, Out, Screen, Send
from coach.render import texts_ru
from coach.store import friends, outbox
from coach.store.friends import CodeOwner, Standing
from coach.store.learners import LearnerTx

CODE_LENGTH = 8
BOARD_SIZE = 20  # the people the board shows at most
WEEK_DAYS = 7  # the most learner-days a week counts
_ALPHABET = string.ascii_lowercase + string.digits
_PAYLOAD = re.compile(rf"ref_([a-z0-9]{{{CODE_LENGTH}}})")
_NAME_LENGTH = 32
_CODE_DRAWS = 5  # one code taken already is one chance in 36**8 per learner: five draws never all fail
_NOTICE_KEPT = timedelta(hours=24)  # how long the inviter's notice may wait in the outbox
_SHARE = "https://t.me/share/url"


def invite_code(seed: int) -> str:
    """An invite code: 8 lowercase letters and digits drawn from ``seed`` alone."""
    rng = random.Random(seed)
    return "".join(rng.choice(_ALPHABET) for _ in range(CODE_LENGTH))


def code_in(payload: str | None) -> str | None:
    """The invite code a /start payload ``ref_<code>`` carries; None for any other payload."""
    match = _PAYLOAD.fullmatch(payload or "")
    return None if match is None else match[1]


def invite_link(bot_username: str, code: str) -> str:
    return f"https://t.me/{bot_username}?start=ref_{code}"


def week_start(now: datetime, zone: str | None) -> datetime:
    """Monday 00:00 of the week holding ``now`` on the clock of ``zone``, or of UTC without one, as a UTC instant."""
    tz = ZoneInfo(zone or "UTC")
    local = now.astimezone(tz)
    monday = local.date() - timedelta(days=local.weekday())
    return datetime.combine(monday, time(0), tzinfo=tz).astimezone(UTC)


def clean_name(first_name: str | None) -> str | None:
    """A Telegram first name as his friends see it: its spaces collapsed, at most 32 characters, trimmed; None when
    nothing is left."""
    name = " ".join((first_name or "").split())[:_NAME_LENGTH].strip()
    return name or None


def note_name(tx: LearnerTx, first_name: str | None) -> None:
    """Keep his Telegram first name as his name for his friends; one with nothing in it keeps the name he has."""
    name = clean_name(first_name)
    if name is not None and name != tx.learner.name:
        tx.update(name=name)


async def signed_up(tx: LearnerTx, now: datetime, first_name: str | None, payload: str | None) -> None:
    """A stranger just signed up by /start with ``payload``: his name kept; with another learner's invite code he was
    invited by that learner, the two are friends at once, and the inviter gets one notice through the outbox."""
    note_name(tx, first_name)
    owner = await _owner(tx, payload)
    if owner is None:
        return
    tx.update(invited_by=owner.id)
    await friends.befriend(tx.conn, tx.learner.id, owner.id, now)
    tx.event("friend_added", friend_id=owner.id, invited=True)
    notice = Send(Screen(texts_ru.FRIENDS_JOINED.format(name=html.escape(_shown(tx.learner.name)))))
    await outbox.enqueue(
        tx.conn, owner.id, "notice", [notice], learner_day=owner.day, due_at=now, expires_at=now + _NOTICE_KEPT
    )


async def start(tx: LearnerTx, now: datetime, first_name: str | None, payload: str | None) -> list[Out]:
    """/start with ``payload`` from a learner: his name kept; another learner's invite code makes the two friends,
    when they are not yet, and he is told in one line. He was not invited into the bot, so ``invited_by`` stays."""
    note_name(tx, first_name)
    owner = await _owner(tx, payload)
    if owner is None or not await friends.befriend(tx.conn, tx.learner.id, owner.id, now):
        return []
    tx.event("friend_added", friend_id=owner.id, invited=False)
    return [Send(Screen(texts_ru.FRIENDS_ADDED.format(name=html.escape(_shown(owner.name)))))]


async def show(
    tx: LearnerTx, now: datetime, first_name: str | None, *, bot_username: str, seeds: Callable[[], int]
) -> list[Out]:
    """/friends and the profile's button, at any step: his name kept, his code made the first time from ``seeds``,
    then the board with his invite link under it, or, while he has no friends, the invitation; either way the button
    that shares the link."""
    note_name(tx, first_name)
    link = invite_link(bot_username, await _code(tx, seeds))
    ids = await friends.friend_ids(tx.conn, tx.learner.id)
    blocks = [await _board(tx, now, ids), texts_ru.FRIENDS_RULES] if ids else [texts_ru.FRIENDS_NONE]
    text = "\n\n".join([*blocks, texts_ru.FRIENDS_LINK.format(link=link)])
    return [Send(Screen(text, ((Button(texts_ru.BUTTON_FRIENDS_SHARE, url=_share_url(link)),),)))]


async def _board(tx: LearnerTx, now: datetime, friend_ids: list[int]) -> str:
    """The board under its title: a line for him and for each friend, best first, the first ``BOARD_SIZE`` of them
    and how many more there are."""
    me = tx.learner.id
    stored = await friends.standings(tx.conn, [me, *friend_ids], week_start(now, tx.learner.zone))
    ranked = sorted((_own(tx, s) if s.learner_id == me else s for s in stored), key=_rank)
    lines = [_line(place, s, now, you=s.learner_id == me) for place, s in enumerate(ranked[:BOARD_SIZE], start=1)]
    if len(ranked) > BOARD_SIZE:
        lines.append(texts_ru.FRIENDS_MORE.format(n=len(ranked) - BOARD_SIZE))
    return "\n".join([texts_ru.FRIENDS_BOARD_TITLE, *lines])


async def _owner(tx: LearnerTx, payload: str | None) -> CodeOwner | None:
    """The learner whose invite code ``payload`` carries, unless that is he himself; None for any other payload."""
    code = code_in(payload)
    owner = None if code is None else await friends.code_owner(tx.conn, code)
    return None if owner is None or owner.id == tx.learner.id else owner


async def _code(tx: LearnerTx, seeds: Callable[[], int]) -> str:
    """His invite code, made the first time: a code another learner holds already is drawn again."""
    if tx.learner.invite_code is not None:
        return tx.learner.invite_code
    for _ in range(_CODE_DRAWS):
        code = invite_code(seeds())
        if await friends.claim_code(tx.conn, tx.learner.id, code):
            tx.update(invite_code=code)
            return code
    raise RuntimeError(f"every one of {_CODE_DRAWS} invite codes drawn is taken: the seeds repeat")


def _own(tx: LearnerTx, standing: Standing) -> Standing:
    """His own standing with what this transaction changed and has not written yet: the name kept just now, and the
    day, its end and the streak of a day the catch-up opened just now."""
    nb = tx.nb
    return replace(
        standing,
        name=tx.learner.name,
        day=tx.learner.day if nb is None else nb.day,
        next_boundary_at=tx.learner.next_boundary_at,
        streak=0 if nb is None else nb.streak.current,
    )


def _days(standing: Standing) -> int:
    return min(standing.days_since, WEEK_DAYS)


def _streak(standing: Standing) -> int:
    """His streak with his current day in it once that day is completed, as his day card shows it."""
    return standing.streak + (1 if standing.day_completed else 0)


def _shown(name: str | None) -> str:
    return name or texts_ru.FRIENDS_NO_NAME


def _rank(standing: Standing) -> tuple[int, int, str, int]:
    """Most days this week first, then the longest streak, then by name; the id settles the rest."""
    return (-_days(standing), -_streak(standing), _shown(standing.name).casefold(), standing.learner_id)


def _line(place: int, standing: Standing, now: datetime, *, you: bool) -> str:
    name = html.escape(_shown(standing.name))
    return texts_ru.FRIENDS_LINE.format(
        place=place,
        name=texts_ru.FRIENDS_YOU.format(name=name) if you else name,
        days=_days(standing),
        streak=_streak(standing),
        today=texts_ru.FRIENDS_TODAY if standing.done_today(now) else "",
    )


def _share_url(link: str) -> str:
    """Telegram's share link: a chat picker that sends the invite link with a short text."""
    return f"{_SHARE}?{urlencode({'url': link, 'text': texts_ru.FRIENDS_SHARE_TEXT}, quote_via=quote)}"
