"""Friends (2026-12-10): the invite link, what opening it does, the friends screen with the weekly board and its
controls, and what a completed day does for friends: the freeze an invited friend's third day gives him and his
inviter, and the nudge.

A learner's link is ``https://t.me/<bot>?start=ref_<code>``; his code is made the first time he opens the friends
screen. A stranger who signs up by it was invited by the code's owner: the two are friends at once, and the owner is
told by one notice through the outbox. A learner who opens another's link becomes his friend without being invited,
and the link's owner is told the same way; unless the owner removed him: then nothing happens and nothing is said. His
own code, a code nobody holds and any other payload change nothing and say nothing. A link opened while its owner, or
the one who opens it, has ``FRIENDS_MOST`` friends makes no friendship, and the one who opened it is told so in one
line; a stranger is still signed up, invited by nobody. His name for his friends is his Telegram first name, kept on
every /start and every opening or tap of the screen, without a control character or any format character but the two
joiners (``clean_name``).

A notice to another learner (he has a new friend, or a friend he invited brought him a freeze) goes through the outbox
due at once and without sound, whatever the hour on his clock: it wakes nobody and holds back nothing queued for him.
None is queued for a learner who blocked the bot or went quiet: he finds his friends on his board when he is back.
Every message that names one learner to another is queued as being about him, so deleting his data deletes it from
every other learner's outbox, sent or not.

The board ranks him and his friends by the learner-days each completed this week, from Monday 00:00 on his own clock
(UTC while he has no zone), then by streak, then by name. A friend is shown by his name, streak and days only: nothing
here reads a level, a theme or an answer. He always sees his own line: below the first ``BOARD_SIZE`` at his real place
when he is not among them. Names are escaped in the text; the share button carries a URL, not HTML. A name that could
advertise (``advertises``) reaches no other learner: ``shown_name`` puts "Друг" ("Friend") in its place in every text
one learner's name is shown or sent to another; he sees his own as it is.

Every text is in the interface language of the learner who reads it (``texts.of``): what he is told in his, and a
notice or a nudge to another learner in that learner's, whatever the language of the one it names.

Under the board, "Управлять" opens his controls in the same message: a button per friend that ends the friendship both
ways without telling the other, the toggle of his friends' nudges, and a new link at once, the old one then a code
nobody holds, his friends kept. A tap that does not fit what he has now is an old button and changes nothing. A removal
is remembered: the removed friend's opening of his link connects nobody, while his own opening of the removed friend's
link forgets it and makes them friends again. It is kept by learner id, so a removed friend who deletes his data and
signs up again by the old link is a new learner, and connected; the controls tell him that a new link stops that.

The third learner-day an invited learner completes gives him one freeze in his own transaction, and his inviter one
more ``pending_freezes`` with a notice through the outbox, while the two are friends: the inviter's notebook takes it
in his own next transaction (``learners.learner_tx``). Each learner-day he completes nudges each friend who has not
completed his own and has not turned friends' nudges off, once a friend's day, by day on his own clock only, through
the outbox, with sound. No message here speaks of a broken streak or a missed day. A write to another learner's row
never waits for him (``store.friends``): a friend whose own transaction is running is not nudged, and while the
inviter's is, the reward waits for the next learner-day he completes."""

import html
import random
import re
import string
import unicodedata
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, time, timedelta
from types import ModuleType
from urllib.parse import quote, urlencode
from zoneinfo import ZoneInfo

from coach.engine.streak import give_freeze
from coach.flow.out import Button, Edit, Out, Screen, Send, Toast
from coach.render import texts
from coach.render.callbacks import Fr
from coach.store import friends, outbox
from coach.store.friends import Peer, Standing
from coach.store.learners import LearnerTx

CODE_LENGTH = 8
BOARD_SIZE = 20  # the people the board shows at most
WEEK_DAYS = 7  # the most learner-days a week counts
REWARD_DAYS = 3  # the completed learner-days of an invited learner that give him and his inviter a freeze
NUDGE_MOST = 20  # the friends one completed day nudges at most
NUDGE_FROM, NUDGE_UNTIL = time(9, 0), time(22, 0)  # on the friend's own clock: no nudge outside these hours
FRIENDS_MOST = 50  # the friends a learner may have
_ALPHABET = string.ascii_lowercase + string.digits
_PAYLOAD = re.compile(rf"ref_([a-z0-9]{{{CODE_LENGTH}}})")
_SOURCE = re.compile(r"from_([a-z0-9_]{1,30})")  # the founder's own links: ?start=from_tiktok
_NAME_LENGTH = 32
_CODE_DRAWS = 5  # one code taken already is one chance in 36**8 per learner: five draws never all fail
_NOTICE_KEPT = timedelta(hours=24)  # how long a notice to a friend may wait in the outbox; a nudge is kept less
_SHARE = "https://t.me/share/url"
_DOT = "[.。]"  # a full stop or an ideographic one; a full-width and a half-width one are folded to these first
# a link, an address or a domain, matched on the casefolded name: a dot directly followed by two letters or more, or a
# dot with spaces on both sides between a letter or digit and two letters or more ("spam . ru")
_ADVERTISING = re.compile(rf"http|www{_DOT}|t{_DOT}me|@|{_DOT}[^\W\d_]{{2}}|\w\s+{_DOT}\s+[^\W\d_]{{2}}")
_BREAKS = frozenset({"Cc", "Zl", "Zp"})  # control characters (line feeds among them) and line and paragraph separators
_INVISIBLE = "Cf"  # format characters: zero-width spaces and joiners, direction marks and overrides
# the format characters a stored name keeps: they join emoji into one (a family, a rainbow flag) and spell some
# scripts right, and they reorder nothing
_JOINERS = frozenset({"\N{ZERO WIDTH JOINER}", "\N{ZERO WIDTH NON-JOINER}"})
_MANAGE, _BACK, _NEW_LINK = Fr(k="menu", v=0).pack(), Fr(k="back", v=0).pack(), Fr(k="link", v=0).pack()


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
    """A Telegram first name as his friends see it: every format character but the two joiners (a zero-width space, a
    direction mark or override) and every control character dropped, so none reaches any screen; its spaces
    collapsed, line breaks and tabs among them; at most 32 characters, trimmed; None when nothing that shows is
    left."""
    shown = "".join(c for c in first_name or "" if not _hidden(c))
    name = " ".join(shown.split())[:_NAME_LENGTH].strip()
    return name if "".join(c for c in name if c not in _JOINERS).strip() else None


def _hidden(c: str) -> bool:
    """A format character other than the two joiners, or a control character that is not a space: a space of any kind
    is collapsed instead."""
    category = unicodedata.category(c)
    return (category == _INVISIBLE and c not in _JOINERS) or (category == "Cc" and not c.isspace())


def advertises(name: str) -> bool:
    """A name that could carry an advertisement or an address to another learner: one holding ``http``, ``www.``,
    ``t.me``, ``@``, a dot directly followed by two or more letters (a domain), or a dot with spaces on both sides
    between two parts of a domain, in any letter case, a dot being a full stop or an ideographic one; or any control
    character or line break. Read as it shows: its compatibility forms folded first (a full-width ``＠`` is an ``@``),
    its invisible format characters dropped, the joiners a stored name keeps among them (a zero-width space or joiner
    does not hide a domain). It catches an address, not every advertisement: a name that advertises in plain words is
    not this filter's to find."""
    if any(unicodedata.category(c) in _BREAKS for c in name):
        return True
    shown = "".join(c for c in unicodedata.normalize("NFKC", name) if unicodedata.category(c) != _INVISIBLE)
    return _ADVERTISING.search(shown.casefold()) is not None


def shown_name(name: str | None, t: ModuleType) -> str:
    """A learner's name as any other learner sees it, plain: "Друг", or "Friend" in the English texts ``t`` of the one
    who sees it, when he has none or when it advertises. Every text that shows or sends one learner's name to another
    takes it from here."""
    if name is None or advertises(name):
        hidden: str = t.FRIENDS_NO_NAME
        return hidden
    return name


def _texts(tx: LearnerTx) -> ModuleType:
    """His texts, in his interface language."""
    return texts.of(tx.learner.language_code)


def note_name(tx: LearnerTx, first_name: str | None) -> None:
    """Keep his Telegram first name as his name for his friends; one with nothing in it keeps the name he has."""
    name = clean_name(first_name)
    if name is not None and name != tx.learner.name:
        tx.update(name=name)


def source_in(payload: str | None) -> str | None:
    """The name of the place a /start payload ``from_<place>`` tells, as the founder named it in the link he put
    there; None for any other payload."""
    match = _SOURCE.fullmatch(payload or "")
    return None if match is None else match[1]


async def came_by(tx: LearnerTx, payload: str | None) -> str:
    """How a stranger came to the bot, by the ``payload`` of his /start: ``invite`` with another learner's invite code,
    even one whose owner has no room for a friend, ``link`` with any other payload, ``direct`` with none."""
    if not payload:
        return "direct"
    return "link" if await _owner(tx, payload) is None else "invite"


async def signed_up(tx: LearnerTx, now: datetime, first_name: str | None, payload: str | None) -> list[Out]:
    """A stranger just signed up by /start with ``payload``: his name kept; with another learner's invite code he was
    invited by that learner, the two are friends at once, and the inviter gets one notice through the outbox. When the
    inviter has ``FRIENDS_MOST`` friends already, he is invited by nobody and connected to nobody, and told so in one
    line; otherwise he is told nothing here."""
    note_name(tx, first_name)
    owner = await _owner(tx, payload)
    if owner is None:
        return []
    full = await _full(tx, owner)
    if full is not None:
        return [Send(Screen(full))]
    tx.update(invited_by=owner.id)
    await friends.befriend(tx.conn, tx.learner.id, owner.id, now)
    tx.event("friend_added", friend_id=owner.id, invited=True)
    theirs = texts.of(owner.language_code)
    await _notice(tx, owner, theirs.FRIENDS_JOINED.format(name=_name(tx.learner.name, theirs)))
    return []


async def start(tx: LearnerTx, now: datetime, first_name: str | None, payload: str | None) -> list[Out]:
    """/start with ``payload`` from a learner: his name kept; another learner's invite code makes the two friends,
    when they are not yet: he is told in one line, and the link's owner by one notice through the outbox. A link whose
    owner removed him changes nothing and says nothing; his own opening of the link of a friend he removed has him
    back, the removal forgotten. When either has ``FRIENDS_MOST`` friends already, no friendship is made and he is told
    so in one line. He was not invited into the bot, so ``invited_by`` stays."""
    note_name(tx, first_name)
    me = tx.learner.id
    owner = await _owner(tx, payload)
    if owner is None or await friends.is_friend(tx.conn, me, owner.id) or await friends.removed(tx.conn, owner.id, me):
        return []
    full = await _full(tx, owner)
    if full is not None:
        return [Send(Screen(full))]
    await friends.forget_removed(tx.conn, me, owner.id)  # he wants him back
    if not await friends.befriend(tx.conn, me, owner.id, now):
        return []  # made at this very instant by the owner, who opened his link
    tx.event("friend_added", friend_id=owner.id, invited=False)
    t, theirs = _texts(tx), texts.of(owner.language_code)
    await _notice(tx, owner, theirs.FRIENDS_CONNECTED.format(name=_name(tx.learner.name, theirs)))
    return [Send(Screen(t.FRIENDS_ADDED.format(name=_name(owner.name, t))))]


async def show(
    tx: LearnerTx, now: datetime, first_name: str | None, *, bot_username: str, seeds: Callable[[], int]
) -> list[Out]:
    """/friends and the profile's button, at any step: his name kept, his code made the first time from ``seeds``,
    then the friends screen as a new message."""
    note_name(tx, first_name)
    return [Send(await _screen(tx, now, bot_username, seeds))]


async def choose(
    tx: LearnerTx,
    now: datetime,
    first_name: str | None,
    key: str,
    value: int,
    *,
    message_id: int | None,
    bot_username: str,
    seeds: Callable[[], int],
) -> list[Out]:
    """His tap on the friends control ``key``/``value`` in the message ``message_id``, at any step, as /friends: his
    name kept, then his controls, the friends screen again, a friend removed, his friends' nudges turned on or off, or
    a new link. Any other tap is an old button."""
    note_name(tx, first_name)
    if (key, value) == ("menu", 0):
        return [_in_place(await _manage_screen(tx), message_id)]
    if (key, value) == ("back", 0):
        return [_in_place(await _screen(tx, now, bot_username, seeds), message_id)]
    if key == "rm":
        return await _remove(tx, value, message_id)
    if key == "nudge" and value in (0, 1):
        return await _nudges(tx, value == 1, message_id)
    if (key, value) == ("link", 0):
        await _draw_code(tx, seeds)
        tx.event("invite_code_changed")
        screen = await _screen(tx, now, bot_username, seeds)
        return [_in_place(screen, message_id), Toast(_texts(tx).TOAST_FRIENDS_NEW_LINK)]
    return _old(tx)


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
    learner nobody invited, whose inviter deleted his data, or who is not his inviter's friend now, one of the two
    having removed the other: the reward waits for a learner-day he completes while they are friends. While the
    inviter's own transaction holds his row, it is not waited for: the reward waits for the next learner-day he
    completes."""
    nb, inviter_id = tx.nb, tx.learner.invited_by
    assert nb is not None
    if inviter_id is None or tx.learner.invite_rewarded or completed < REWARD_DAYS:
        return []
    inviter = await friends.hold(tx.conn, inviter_id)
    # asked under the inviter's lock: no transaction of his can end the friendship between here and the commit
    if inviter is None or not await friends.is_friend(tx.conn, tx.learner.id, inviter.id):
        return []
    streak, added = give_freeze(nb.streak)
    if added:
        tx.nb = replace(nb, streak=streak)
        tx.call("give_freeze")
    tx.update(invite_rewarded=True)  # in the transaction that gives the freeze: never twice, whatever is retried
    tx.event("invite_rewarded", inviter_id=inviter.id, freeze_added=added)
    await friends.add_pending_freeze(tx.conn, inviter.id)
    t, theirs = _texts(tx), texts.of(inviter.language_code)
    await _notice(tx, inviter, theirs.FRIENDS_REWARD_NOTICE.format(name=_name(tx.learner.name, theirs)))
    line = t.FRIENDS_REWARD_BOTH if added else t.FRIENDS_REWARD_FRIEND
    return [Send(Screen(line.format(name=_name(inviter.name, t))))]


async def _nudge(tx: LearnerTx) -> None:
    """One message to each friend who may be nudged (``friends.nudge_candidates``) and whose clock reads from
    ``NUDGE_FROM`` to ``NUDGE_UNTIL``, the first ``NUDGE_MOST`` by id, each marked nudged on his day so no other
    friend's finish nudges him again that day. A friend outside those hours is not nudged and nothing is kept for
    later. The nudge goes with sound, and is kept in the outbox until his day ends: after it, it would speak of a day
    that is over. Each friend's nudge is in that friend's language."""
    now = tx.now
    candidates = await friends.nudge_candidates(tx.conn, tx.learner.id, now)
    chosen = [c.learner_id for c in candidates if _awake(now, c.zone)][:NUDGE_MOST]
    nudged = await friends.claim_nudges(tx.conn, chosen, now)
    for friend in nudged:  # in id order
        theirs = texts.of(friend.language_code)
        text = theirs.FRIENDS_NUDGE.format(name=_name(tx.learner.name, theirs))
        await _queue(tx, friend.learner_id, friend.day, Send(Screen(text)), friend.next_boundary_at)
    if nudged:
        tx.event("friends_nudged", friend_ids=[friend.learner_id for friend in nudged])


async def _notice(tx: LearnerTx, peer: Peer, text: str) -> None:
    """``text``, which names him, to another learner as a notice without sound, kept ``_NOTICE_KEPT``; nothing for a
    learner who is away (he blocked the bot or went quiet)."""
    if not peer.away:
        await _queue(tx, peer.id, peer.day, Send(Screen(text), silent=True), tx.now + _NOTICE_KEPT)


async def _queue(tx: LearnerTx, learner_id: int, day: int, send: Send, expires_at: datetime) -> None:
    """``send``, which names him, queued for another learner as a notice due now on his learner-day ``day``, as being
    about him: deleting him deletes it. Both rows it refers to are held by this transaction already, his own and the
    other's (``friends.code_owner``, ``friends.hold``, ``friends.claim_nudges``), so this never waits."""
    await outbox.enqueue(
        tx.conn,
        learner_id,
        "notice",
        [send],
        learner_day=day,
        due_at=tx.now,
        expires_at=expires_at,
        about=tx.learner.id,
    )


def _awake(now: datetime, zone: str) -> bool:
    """His clock in ``zone`` reads from ``NUDGE_FROM`` up to ``NUDGE_UNTIL`` at ``now``."""
    return NUDGE_FROM <= now.astimezone(ZoneInfo(zone)).time() < NUDGE_UNTIL


async def _full(tx: LearnerTx, owner: Peer) -> str | None:
    """The line telling him that opening ``owner``'s link makes no friendship, when the owner or he himself has
    ``FRIENDS_MOST`` friends already: the owner's first, since no friend he removes would help; None while both have
    room. Counted as committed: links opened by two learners at the same instant are each counted without the other."""
    t = _texts(tx)
    if await friends.friend_count(tx.conn, owner.id) >= FRIENDS_MOST:
        theirs_full: str = t.FRIENDS_FULL_THEIRS
        return theirs_full
    if await friends.friend_count(tx.conn, tx.learner.id) >= FRIENDS_MOST:
        mine_full: str = t.FRIENDS_FULL_MINE
        return mine_full
    return None


async def _screen(tx: LearnerTx, now: datetime, bot_username: str, seeds: Callable[[], int]) -> Screen:
    """The friends screen: the board with his invite link under it, or, while he has no friends, the invitation;
    either way the button that shares the link and the one that opens his controls. His code is made the first time."""
    t = _texts(tx)
    link = invite_link(bot_username, await _code(tx, seeds))
    ids = await friends.friend_ids(tx.conn, tx.learner.id)
    blocks = [await _board(tx, now, ids), t.FRIENDS_RULES] if ids else [t.FRIENDS_NONE]
    text = "\n\n".join([*blocks, t.FRIENDS_LINK.format(link=link)])
    share = Button(t.BUTTON_FRIENDS_SHARE, url=_share_url(link, tx.learner.lang, t))
    return Screen(text, ((share,), (Button(t.BUTTON_FRIENDS_MANAGE, _MANAGE),)))


async def _manage_screen(tx: LearnerTx) -> Screen:
    """His controls: a button per friend, by the name he sees then by id, the toggle of his friends' nudges showing how
    they are set, the new link, and back to the friends screen. A label is plain text, not HTML: names are not
    escaped there."""
    t = _texts(tx)
    peers = await friends.friends_of(tx.conn, tx.learner.id)
    listed = sorted(peers, key=lambda peer: (shown_name(peer.name, t).casefold(), peer.id))
    rows = [
        (Button(t.BUTTON_FRIENDS_REMOVE.format(name=shown_name(peer.name, t)), Fr(k="rm", v=peer.id).pack()),)
        for peer in listed
    ]
    on = tx.learner.friend_nudges
    label = t.BUTTON_FRIENDS_NUDGES_ON if on else t.BUTTON_FRIENDS_NUDGES_OFF
    toggle = Button(label, Fr(k="nudge", v=0 if on else 1).pack())  # the tap sets the other state
    controls = (
        (toggle,),
        (Button(t.BUTTON_FRIENDS_NEW_LINK, _NEW_LINK),),
        (Button(t.BUTTON_FRIENDS_BACK, _BACK),),
    )
    title = t.FRIENDS_MANAGE if listed else t.FRIENDS_MANAGE_NONE
    return Screen(f"{title}\n\n{t.FRIENDS_MANAGE_NOTE}", (*rows, *controls))


async def _remove(tx: LearnerTx, friend_id: int, message_id: int | None) -> list[Out]:
    """The friendship with ``friend_id`` ended both ways, the removal remembered, and his list drawn again; the friend
    is not told. An id that is not one of his friends' is an old button. A friend's row held this instant for his
    deletion, or for a change of his link, is not waited for: nothing changes, and he is asked to tap again."""
    me = tx.learner.id
    if not await friends.is_friend(tx.conn, me, friend_id):
        return _old(tx)
    if not await friends.keep(tx.conn, friend_id):
        return [Toast(_texts(tx).TOAST_FRIENDS_BUSY)]
    if await friends.unfriend(tx.conn, me, friend_id):
        tx.event("friend_removed", friend_id=friend_id)
    await friends.remember_removed(tx.conn, me, friend_id, tx.now)  # also when the friend removed him this instant
    return [_in_place(await _manage_screen(tx), message_id)]


async def _nudges(tx: LearnerTx, on: bool, message_id: int | None) -> list[Out]:
    """His friends' nudges turned ``on`` or off, and his controls drawn again; a tap that would change nothing is an
    old button."""
    if tx.learner.friend_nudges == on:
        return _old(tx)
    tx.update(friend_nudges=on)
    tx.event("friend_nudges", on=on)
    return [_in_place(await _manage_screen(tx), message_id)]


def _in_place(screen: Screen, message_id: int | None) -> Out:
    """``screen`` edited into the tapped message, or sent when that message is out of reach."""
    return Send(screen) if message_id is None else Edit(message_id, screen)


def _old(tx: LearnerTx) -> list[Out]:
    return [Toast(_texts(tx).TOAST_OLD_BUTTON)]


async def place(tx: LearnerTx, now: datetime) -> tuple[int, int] | None:
    """His place on this week's board and how many are on it, he among them; None while he has no friends."""
    ids = await friends.friend_ids(tx.conn, tx.learner.id)
    if not ids:
        return None
    ranked = await _ranked(tx, now, ids)
    return _place(tx, ranked), len(ranked)


async def _ranked(tx: LearnerTx, now: datetime, friend_ids: list[int]) -> list[Standing]:
    """He and his friends as this week's board ranks them, best first."""
    me, t = tx.learner.id, _texts(tx)
    stored = await friends.standings(tx.conn, [me, *friend_ids], week_start(now, tx.learner.zone))
    return sorted(
        (_own(tx, s) if s.learner_id == me else s for s in stored), key=lambda s: _rank(s, t, you=s.learner_id == me)
    )


def _place(tx: LearnerTx, ranked: list[Standing]) -> int:
    """His own place among ``ranked``, from 1."""
    return next(place for place, s in enumerate(ranked, start=1) if s.learner_id == tx.learner.id)


async def _board(tx: LearnerTx, now: datetime, friend_ids: list[int]) -> str:
    """The board under its title: a line for him and for each friend, best first, the first ``BOARD_SIZE`` of them,
    then his own at his real place when he is not among them, and how many more there are."""
    me, t = tx.learner.id, _texts(tx)
    ranked = await _ranked(tx, now, friend_ids)
    lines = [_line(place, s, now, t, you=s.learner_id == me) for place, s in enumerate(ranked[:BOARD_SIZE], start=1)]
    hidden = len(ranked) - BOARD_SIZE
    mine = _place(tx, ranked)
    if mine > BOARD_SIZE:
        lines.append(_line(mine, ranked[mine - 1], now, t, you=True))
        hidden -= 1
    if hidden > 0:
        lines.append(t.FRIENDS_MORE.format(n=hidden))
    return "\n".join([t.FRIENDS_BOARD_TITLE, *lines])


async def _owner(tx: LearnerTx, payload: str | None) -> Peer | None:
    """The learner whose invite code ``payload`` carries, unless that is he himself; None for any other payload. His
    row is held against deletion from here to the end of this transaction (``friends.code_owner``)."""
    code = code_in(payload)
    owner = None if code is None else await friends.code_owner(tx.conn, code)
    return None if owner is None or owner.id == tx.learner.id else owner


async def _code(tx: LearnerTx, seeds: Callable[[], int]) -> str:
    """His invite code, made the first time."""
    if tx.learner.invite_code is not None:
        return tx.learner.invite_code
    return await _draw_code(tx, seeds)


async def _draw_code(tx: LearnerTx, seeds: Callable[[], int]) -> str:
    """A new invite code for him, in place of the one he has, if any: a code another learner holds, or his own, is
    drawn again."""
    for _ in range(_CODE_DRAWS):
        code = invite_code(seeds())
        if code != tx.learner.invite_code and await friends.claim_code(tx.conn, tx.learner.id, code):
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


def _plain(standing: Standing, t: ModuleType, *, you: bool) -> str:
    """A name on the board, plain: his own as it is, to him alone; anyone else's as ``shown_name`` gives it."""
    if you:
        own: str = standing.name or t.FRIENDS_NO_NAME
        return own
    return shown_name(standing.name, t)


def _name(name: str | None, t: ModuleType) -> str:
    """Another learner's name as a message in the texts ``t`` carries it: ``shown_name``, escaped."""
    return html.escape(shown_name(name, t))


def _rank(standing: Standing, t: ModuleType, *, you: bool) -> tuple[int, int, str, int]:
    """Most days this week first, then the longest streak, then by the name shown; the id settles the rest."""
    return (-_days(standing), -_streak(standing), _plain(standing, t, you=you).casefold(), standing.learner_id)


def _line(place: int, standing: Standing, now: datetime, t: ModuleType, *, you: bool) -> str:
    name = html.escape(_plain(standing, t, you=you))
    line: str = t.FRIENDS_LINE.format(
        place=place,
        name=t.FRIENDS_YOU.format(name=name) if you else name,
        days=_days(standing),
        streak=_streak(standing),
        today=t.FRIENDS_TODAY if standing.done_today(now) else "",
    )
    return line


def _share_url(link: str, lang: str, t: ModuleType) -> str:
    """Telegram's share link: a chat picker that sends the invite link with a short text, in his interface language,
    that names ``lang``, the language he learns."""
    text = t.FRIENDS_SHARE_TEXT.format(language=texts.language(lang, t))
    return f"{_SHARE}?{urlencode({'url': link, 'text': text}, quote_via=quote)}"
