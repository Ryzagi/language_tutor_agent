"""Learners' own topics in the store: whether a learner is still to be told that his topic was rejected; and what the
night's writing reads and writes about them: the learners it writes for, the topics and their screening, the unseen
exercises of a topic on a theme, and the orders dealt to each pair of topic and theme.

The night's screening stores a topic's verdict in ``coach.topic``; ``coach.topic_notice`` records, once per learner and
topic, that he was told it was rejected."""

import logging
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime

from coach.content.topics import normalise_topic, quoted_text, topic_key
from coach.engine.codec import notebook_from_json
from coach.engine.plan import active
from coach.store.db import Conn
from coach.store.learners import LearnerTx

log = logging.getLogger(__name__)

CUSTOM = "custom"  # the interest of his own topic among his interests (as onboarding stores it)
OK, REJECTED = "ok", "rejected"  # a screened topic's verdict
RETIRED_AFTER = 2  # the unfit orders after which a pair of topic and theme gets no more orders
SCREEN_ERRORS = 3  # the screenings an error from the AI cut off after which a topic is rejected, with the reason ERROR
ERROR = "error"  # the reason of a topic rejected for the errors its screenings met

# The topic's text when it is rejected and he was not told yet; the insert marks him told, in the same statement.
_UNTOLD = """
with rejected as (
  select key, text from coach.topic where key = %(key)s and verdict = 'rejected'
), told as (
  insert into coach.topic_notice (learner_id, topic_key, at)
  select %(learner)s, key, %(now)s from rejected
  on conflict do nothing
  returning topic_key
)
select rejected.text from rejected join told on told.topic_key = rejected.key
"""
# Learners the night writes for: learning English, past onboarding, not blocked, with his own topic among his interests
# and its text set, and an answer since %(since)s; with his notebook.
_ELIGIBLE = """
select l.id, l.lang, l.custom_interest, n.body
from coach.learner l
join coach.notebook n on n.learner_id = l.id
where l.lang = 'en'
  and l.onboarding_step = 'done'
  and l.blocked_at is null
  and %(custom)s = any(l.interests)
  and l.custom_interest is not null
  and exists (select 1 from coach.sent s where s.learner_id = l.id and s.answered_at >= %(since)s)
order by l.id
"""
_ENSURE = "insert into coach.topic (key, norm, text, created_at) values (%s, %s, %s, %s) on conflict do nothing"
# A topic forgotten when its last learner deleted his data (text '') is filled again by the next learner who types it.
_REFILL = "update coach.topic set norm = %s, text = %s where key = %s and text = ''"
_TOPICS = "select key, text, verdict, medical from coach.topic where key = any(%s::text[]) order by key"
_SCREENED = (
    "update coach.topic set verdict = %(verdict)s, medical = %(medical)s, reason = %(reason)s, run = %(run)s,"
    " screened_at = %(now)s where key = %(key)s and verdict is null returning key"
)
# For each (learner, topic key, theme): the live exercises of that topic on that theme in the language he learns that
# he was never sent and never reported, as a reservation would count them.
# A screening an error cut off: counted, and the count's last one rejects the topic with the reason ERROR.
_SCREEN_ERROR = """
update coach.topic set
  screen_errors = screen_errors + 1,
  verdict = case when screen_errors + 1 >= %(most)s then 'rejected' end,
  reason = case when screen_errors + 1 >= %(most)s then %(error)s end,
  run = case when screen_errors + 1 >= %(most)s then %(run)s end,
  screened_at = case when screen_errors + 1 >= %(most)s then %(now)s end
where key = %(key)s and verdict is null
returning screen_errors
"""
# What a topic keeps once no learner has it: its key, under which exercises are stored, and its verdict.
_FORGET = "update coach.topic set text = '', reason = null, norm = key where key = %s"
_HOLDERS = "select custom_interest from coach.learner where id <> %s and custom_interest is not null"
_UNSEEN = """
select w.learner_id, w.key, w.theme_id,
  (select count(*) from coach.exercise e
    where e.status = 'live' and e.lang = l.lang and e.interest = w.key and e.theme_id = w.theme_id
      and not exists (select 1 from coach.sent s where s.learner_id = w.learner_id and s.exercise_id = e.id)
      and not exists (select 1 from coach.report r where r.learner_id = w.learner_id and r.exercise_id = e.id)
  ) as unseen
from unnest(%s::bigint[], %s::text[], %s::text[]) as w(learner_id, key, theme_id)
join coach.learner l on l.id = w.learner_id
"""
_PAIR_ORDERS = "select count(*) as orders from coach.write_order where interest = %s and theme_id = %s"
_RETIRED = (
    "select interest, theme_id from coach.write_order where status = 'unfit'"
    " group by interest, theme_id having count(*) >= %s order by interest, theme_id"
)


@dataclass(frozen=True)
class Eligible:
    """A learner the night writes for."""

    learner_id: int
    lang: str  # the language he learns
    topic_text: str  # his own topic as he typed it: it reaches a prompt only through ``quoted_text``
    active: tuple[str, ...]  # the ids of his active themes


@dataclass(frozen=True)
class Topic:
    """An own topic as the store holds it."""

    key: str
    text: str  # the spelling the prompts quote: ``quoted_text`` of the text that first made it
    verdict: str | None  # None until screened, then ``OK`` or ``REJECTED``
    medical: bool


async def untold_rejection(tx: LearnerTx) -> str | None:
    """His own topic in his own spelling, as the prompts would quote it (``quoted_text`` of what he typed), when the
    screening rejected it and he was not told so yet; he is then marked told, at ``tx.now``. Another learner who typed
    the same topic first may have spelt it otherwise: his own spelling is the one he is shown, and the stored one only
    when nothing of his is left to quote. None when his own topic is not among his interests, has no key, is not
    rejected (screened ok or not screened yet), or he was told before."""
    learner = tx.learner
    key = topic_key(learner.custom_interest)
    if key is None or learner.custom_interest is None or CUSTOM not in learner.interests:
        return None
    row = await (await tx.conn.execute(_UNTOLD, {"key": key, "learner": learner.id, "now": tx.now})).fetchone()
    if row is None:
        return None
    return quoted_text(learner.custom_interest) or str(row["text"]) or None


async def forget_own_topic(tx: LearnerTx) -> None:
    """Before his data is deleted: when no other learner has his own topic (typed so that it has the same key), the
    topic loses what he typed. Its text and the screening's reason are emptied and its normal form becomes its key; the
    row stays, since exercises are stored under its key, with its verdict. ``ensure_topics`` fills it again when
    someone types the topic later. Another learner who has it keeps it as it is."""
    key = topic_key(tx.learner.custom_interest)
    if key is None:
        return
    others = await (await tx.conn.execute(_HOLDERS, (tx.learner.id,))).fetchall()
    if any(topic_key(row["custom_interest"]) == key for row in others):
        return
    await tx.conn.execute(_FORGET, (key,))


async def eligible(conn: Conn, since: datetime) -> list[Eligible]:
    """The learners the night writes for, by id: learning English, onboarding done, not blocked, his own topic
    (``CUSTOM``) among his interests with its text set, and an answer given at ``since`` or later; each with his active
    themes, read from his notebook. A learner whose notebook cannot be read is left out, with a warning that names him
    and the error's class."""
    rows = await (await conn.execute(_ELIGIBLE, {"custom": CUSTOM, "since": since})).fetchall()
    found = []
    for row in rows:
        try:
            themes = tuple(active(notebook_from_json(row["body"])))
        except (ValueError, KeyError, TypeError) as error:  # a CodecError is a ValueError; one learner is left out
            log.warning(
                "learner %s is left out of the night: his notebook cannot be read, %s", row["id"], type(error).__name__
            )
            continue
        found.append(Eligible(row["id"], row["lang"], row["custom_interest"], themes))
    return found


async def ensure_topics(conn: Conn, texts: Iterable[str], now: datetime) -> None:
    """Store a topic for each of ``texts`` that has a key and something ``quoted_text`` keeps, unless the store holds
    one of the same key already: its key, its normal form and its ``quoted_text``, unscreened. A topic the store holds
    with no text, forgotten when its last learner deleted his data, gets this text and normal form again. A text of
    which ``quoted_text`` leaves nothing gets no topic, so it is never screened nor written for."""
    rows = {}
    for text in texts:
        key, quoted = topic_key(text), quoted_text(text)
        if key is not None and quoted and key not in rows:
            rows[key] = (key, normalise_topic(text), quoted, now)
    if rows:
        async with conn.cursor() as cur:
            await cur.executemany(_REFILL, [(norm, quoted, key) for key, norm, quoted, _ in rows.values()])
            await cur.executemany(_ENSURE, list(rows.values()))


async def topics(conn: Conn, keys: Iterable[str]) -> dict[str, Topic]:
    """The topics of ``keys`` the store holds, by key; a key it does not hold is left out."""
    wanted = sorted(set(keys))
    if not wanted:
        return {}
    found = await (await conn.execute(_TOPICS, (wanted,))).fetchall()
    return {row["key"]: Topic(row["key"], row["text"], row["verdict"], row["medical"]) for row in found}


async def record_screening(conn: Conn, key: str, ok: bool, medical: bool, reason: str, run: str, now: datetime) -> bool:
    """Store the screening of the topic ``key``: ``OK`` or ``REJECTED``, whether it is medical, the reason ("" when
    none), the run that screened it and when. A topic is screened once: False, and nothing changed, when it was
    screened before or the store does not hold it."""
    params = {
        "key": key,
        "verdict": OK if ok else REJECTED,
        "medical": medical,
        "reason": reason or None,
        "run": run,
        "now": now,
    }
    return await (await conn.execute(_SCREENED, params)).fetchone() is not None


async def record_screen_error(conn: Conn, key: str, run: str, now: datetime) -> int:
    """Count a screening of the topic ``key`` that an error from the AI cut off, and return how many it has had; at
    ``SCREEN_ERRORS`` the topic is rejected, with the reason ``ERROR``, by ``run`` at ``now``. 0, and nothing changed,
    for a topic screened already or one the store does not hold."""
    params = {"key": key, "most": SCREEN_ERRORS, "error": ERROR, "run": run, "now": now}
    row = await (await conn.execute(_SCREEN_ERROR, params)).fetchone()
    return 0 if row is None else int(row["screen_errors"])


async def unseen(conn: Conn, wanted: Sequence[tuple[int, str, str]]) -> dict[tuple[int, str, str], int]:
    """For each (learner id, topic key, theme id) of ``wanted``: how many live exercises of that topic on that theme,
    in the language he learns, he was never sent and never reported. A learner the store does not hold is left out."""
    if not wanted:
        return {}
    learners, keys, themes = (list(column) for column in zip(*wanted, strict=True))
    found = await (await conn.execute(_UNSEEN, (learners, keys, themes))).fetchall()
    return {(row["learner_id"], row["key"], row["theme_id"]): row["unseen"] for row in found}


async def pair_orders(conn: Conn, key: str, theme_id: str) -> int:
    """How many orders, of any run and in any state, were ever dealt to the topic ``key`` on the theme ``theme_id``:
    the number of the next order of the pair's endless sequence (``next_order``)."""
    row = await (await conn.execute(_PAIR_ORDERS, (key, theme_id))).fetchone()
    assert row is not None, "a count returns one row"
    return int(row["orders"])


async def retired_pairs(conn: Conn) -> set[tuple[str, str]]:
    """The pairs (interest, theme id) that get no more orders: those with ``RETIRED_AFTER`` or more orders closed as
    unfit, of any run. One unfit order does not retire a pair: the writer may answer unfit for an order whose mistakes
    cannot all be wrong in one natural sentence, which the pair's next order may not share."""
    found = await (await conn.execute(_RETIRED, (RETIRED_AFTER,))).fetchall()
    return {(row["interest"], row["theme_id"]) for row in found}
