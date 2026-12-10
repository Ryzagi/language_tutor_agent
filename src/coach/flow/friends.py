"""Friends (2026-12-10): the invite link, what opening it does, the friends screen with the weekly board, and what a
completed day does for friends: the freeze an invited friend's third day gives him and his inviter, and the nudge.

A learner's link is ``https://t.me/<bot>?start=ref_<code>``; his code is made the first time he opens the friends
screen. A stranger who signs up by it was invited by the code's owner: the two are friends at once, and the owner is
told by one notice through the outbox. A learner who opens another's link becomes his friend without being invited,
and the link's owner is told the same way. His own code, a code nobody holds and any other payload change nothing and
say nothing. His name for his friends is his Telegram first name, kept on every /start and every opening of the screen.

The board ranks him and his friends by the learner-days each completed this week, from Monday 00:00 on his own clock
(UTC while he has no zone), then by streak, then by name. A friend is shown by his name, streak and days only: nothing
here reads a level, a theme or an answer. He always sees his own line: below the first ``BOARD_SIZE`` at his real place
when he is not among them. Names are escaped in the text; the share button carries a URL, not HTML.

The third learner-day an invited learner completes gives him one freeze in his own transaction, and his inviter one
more ``pending_freezes`` with a notice through the outbox: the inviter's notebook takes it in his own next transaction
(``learners.learner_tx``). Each learner-day he completes nudges each friend who has not completed his own, once a
friend's day, by day on his own clock only, through the outbox. No message here speaks of a broken streak or a missed
day. A write to another learner's row never waits for him (``store.friends``): a friend whose own transaction is
running is not nudged, and while the inviter's is, the reward waits for the next learner-day he completes."""

import html
import random
import re
import string
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, time, timedelta
from urllib.parse import quote, urlencode
from zoneinfo import ZoneInfo

from coach.engine.streak import give_freeze
from coach.flow.out import Button, Out, Screen, Send
from coach.render import texts_ru
from coach.store import friends, outbox
from coach.store.friends import Peer, Standing
from coach.store.learners import LearnerTx

CODE_LENGTH = 8
BOARD_SIZE = 20  # the people the board shows at most
WEEK_DAYS = 7  # the most learner-days a week counts
REWARD_DAYS = 3  # the completed learner-days of an invited learner that give him and his inviter a freeze
NUDGE_MOST = 20  # the friends one completed day nudges at most
NUDGE_FROM, NUDGE_UNTIL = time(9, 0), time(22, 0)  # on the friend's own clock: no nudge outside these hours
_ALPHABET = string.ascii_lowercase + string.digits
_PAYLOAD = re.compile(rf"ref_([a-z0-9]{{{CODE_LENGTH}}})")
_NAME_LENGTH = 32
_CODE_DRAWS = 5  # one code taken already is one chance in 36**8 per learner: five draws never all fail
_NOTICE_KEPT = timedelta(hours=24)  # how long a notice to a friend may wait in the outbox; a nudge is kept less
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
    await _notify(tx, owner, texts_ru.FRIENDS_JOINED.format(name=_name(tx.learner.name)), now + _NOTICE_KEPT)


async def start(tx: LearnerTx, now: datetime, first_name: str | None, payload: str | None) -> list[Out]:
    """/start with ``payload`` from a learner: his name kept; another learner's invite code makes the two friends,
    when they are not yet: he is told in one line, and the link's owner by one notice through the outbox. He was not
    invited into the bot, so ``invited_by`` stays."""
    note_name(tx, first_name)
    owner = await _owner(tx, payload)
    if owner is None or not await friends.befriend(tx.conn, tx.learner.id, owner.id, now):
        return []
    tx.event("friend_added", friend_id=owner.id, invited=False)
    await _notify(tx, owner, texts_ru.FRIENDS_CONNECTED.format(name=_name(tx.learner.name)), now + _NOTICE_KEPT)
    return [Send(Screen(texts_ru.FRIENDS_ADDED.format(name=_name(owner.name))))]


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


async def day_completed(tx: LearnerTx) -> list[Out]:
    """His current learner-day was just logged complete (``daily.day_end``, before his day card is drawn, so a freeze
    given here shows on it): the reward of his invite when this is his third completed day, and the nudge to his
    friends. A day logged complete before, its card shown again, does neither twice. What he is told comes after his
    card: one line on the reward, or nothing."""
    assert tx.nb is not None, "a day is completed only by a learner with a notebook"
    done = await friends.completed_days(tx.conn, tx.learner.id)
    if tx.nb.day in done:
        return []
    told = await _reward(tx, len(done) + 1)
    await _nudge(tx)
    return told


async def _reward(tx: LearnerTx, completed: int) -> list[Out]:
    """His invite's reward, once, from his ``REWARD_DAYS``-th completed learner-day on: one freeze for him here, one
    more pending on his inviter's row and a notice queued for the inviter, and the line telling him. Nothing for a
    learner nobody invited, or whose inviter deleted his data. While the inviter's own transaction holds his row, it
    is not waited for: the reward waits for the next learner-day he completes."""
    nb, inviter_id = tx.nb, tx.learner.invited_by
    assert nb is not None
    if inviter_id is None or tx.learner.invite_rewarded or completed < REWARD_DAYS:
        return []
    inviter = await friends.hold(tx.conn, inviter_id)
    if inviter is None:
        return []
    streak, added = give_freeze(nb.streak)
    if added:
        tx.nb = replace(nb, streak=streak)
        tx.call("give_freeze")
    tx.update(invite_rewarded=True)  # in the transaction that gives the freeze: never twice, whatever is retried
    tx.event("invite_rewarded", inviter_id=inviter.id, freeze_added=added)
    await friends.add_pending_freeze(tx.conn, inviter.id)
    notice = texts_ru.FRIENDS_REWARD_NOTICE.format(name=_name(tx.learner.name))
    await _notify(tx, inviter, notice, tx.now + _NOTICE_KEPT)
    line = texts_ru.FRIENDS_REWARD_BOTH if added else texts_ru.FRIENDS_REWARD_FRIEND
    return [Send(Screen(line.format(name=_name(inviter.name))))]


async def _nudge(tx: LearnerTx) -> None:
    """One message to each friend who may be nudged (``friends.nudge_candidates``) and whose clock reads from
    ``NUDGE_FROM`` to ``NUDGE_UNTIL``, the first ``NUDGE_MOST`` by id, each marked nudged on his day so no other
    friend's finish nudges him again that day. A friend outside those hours is not nudged and nothing is kept for
    later. The nudge is kept in the outbox until his day ends: after it, it would speak of a day that is over."""
    now = tx.now
    candidates = await friends.nudge_candidates(tx.conn, tx.learner.id, now)
    chosen = [c.learner_id for c in candidates if _awake(now, c.zone)][:NUDGE_MOST]
    nudged = await friends.claim_nudges(tx.conn, chosen, now)
    text = texts_ru.FRIENDS_NUDGE.format(name=_name(tx.learner.name))
    for friend in nudged:  # in id order
        await _notify(tx, Peer(friend.learner_id, None, friend.day), text, friend.next_boundary_at)
    if nudged:
        tx.event("friends_nudged", friend_ids=[friend.learner_id for friend in nudged])


async def _notify(tx: LearnerTx, peer: Peer, text: str, expires_at: datetime) -> None:
    """Queue ``text`` for another learner as a notice due now, on his learner-day; his row is held by this
    transaction already (``friends.code_owner``, ``friends.hold``, ``friends.claim_nudges``), so this never waits."""
    send = Send(Screen(text))
    await outbox.enqueue(tx.conn, peer.id, "notice", [send], learner_day=peer.day, due_at=tx.now, expires_at=expires_at)


def _awake(now: datetime, zone: str) -> bool:
    """His clock in ``zone`` reads from ``NUDGE_FROM`` up to ``NUDGE_UNTIL`` at ``now``."""
    return NUDGE_FROM <= now.astimezone(ZoneInfo(zone)).time() < NUDGE_UNTIL


async def _board(tx: LearnerTx, now: datetime, friend_ids: list[int]) -> str:
    """The board under its title: a line for him and for each friend, best first, the first ``BOARD_SIZE`` of them,
    then his own at his real place when he is not among them, and how many more there are."""
    me = tx.learner.id
    stored = await friends.standings(tx.conn, [me, *friend_ids], week_start(now, tx.learner.zone))
    ranked = sorted((_own(tx, s) if s.learner_id == me else s for s in stored), key=_rank)
    lines = [_line(place, s, now, you=s.learner_id == me) for place, s in enumerate(ranked[:BOARD_SIZE], start=1)]
    hidden = len(ranked) - BOARD_SIZE
    mine = next(place for place, s in enumerate(ranked, start=1) if s.learner_id == me)
    if mine > BOARD_SIZE:
        lines.append(_line(mine, ranked[mine - 1], now, you=True))
        hidden -= 1
    if hidden > 0:
        lines.append(texts_ru.FRIENDS_MORE.format(n=hidden))
    return "\n".join([texts_ru.FRIENDS_BOARD_TITLE, *lines])


async def _owner(tx: LearnerTx, payload: str | None) -> Peer | None:
    """The learner whose invite code ``payload`` carries, unless that is he himself; None for any other payload. His
    row is held against deletion from here to the end of this transaction (``friends.code_owner``)."""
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


def _name(name: str | None) -> str:
    """A name as a message carries it: escaped."""
    return html.escape(_shown(name))


def _rank(standing: Standing) -> tuple[int, int, str, int]:
    """Most days this week first, then the longest streak, then by name; the id settles the rest."""
    return (-_days(standing), -_streak(standing), _shown(standing.name).casefold(), standing.learner_id)


def _line(place: int, standing: Standing, now: datetime, *, you: bool) -> str:
    name = _name(standing.name)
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
