"""What PostHog is told of an event, and nothing else: its kind, its time, the properties ``PROPERTIES`` lists for its
kind, and a few facts about the learner under his random ``analytics_id``. An event of the server, of a kind in
``SERVER_EVENTS``, is sent under the one id ``SERVER`` and makes no person.

The list is the only way out. A new event kind is sent without properties, and a new property not at all, until it is
listed here. Never list another learner's id, a serial, an exercise or run id, an invite code, a word, anything typed,
a name, a chat or Telegram id, or a time zone."""

import hashlib
import re
from collections.abc import Mapping
from datetime import UTC, datetime
from types import MappingProxyType
from typing import Any
from uuid import UUID

from coach.content.model import INTERESTS
from coach.engine.levels import Level
from coach.render import texts
from coach.store import forward
from coach.store.forward import Person, Waiting

# The kinds sent though their event has no learner: the list stands beside the queries that keep to it.
SERVER_EVENTS = forward.SERVER_EVENTS
SERVER = "server"  # the distinct_id of every event without a learner

PROPERTIES: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "account_deleted": (),  # nobody's: nothing could be told of him
        "answer": ("outcome", "level", "theme_id", "kind", "purpose"),
        "app_linked": (),
        "app_open": ("device", "version"),
        "ask": ("on_topic", "state", "seconds", "tokens"),
        "blocked": ("by",),
        "course_changed": ("lang", "was", "new"),
        "day_completed": ("day",),
        "delivered": ("what",),
        "focus_started": ("family",),
        "friend_added": ("invited",),  # not friend_id
        "friend_nudges": ("on",),
        "friend_removed": (),  # not friend_id
        "friends_nudged": (),  # not friend_ids
        "gloss_served": (),  # not the exercise nor its word
        "interface_language": ("lang",),
        "invite_code_changed": (),
        "invite_freezes": ("pending", "added"),
        "invite_rewarded": ("freeze_added",),  # not inviter_id
        "language_wanted": ("lang",),
        "level_changed": ("old", "new", "cause"),
        "offer": ("offer", "to", "theme_id"),
        "offer_answer": ("offer", "theme_id", "accept"),
        "onboarding_step": ("step",),
        "pass_choice": ("theme_id", "repeat"),
        "pattern": ("family", "hits"),
        "placement_finished": ("kind", "level", "answers", "declared"),  # not run_id
        "report": ("result",),  # not the exercise nor its serial
        "returned": ("days",),
        "server_error": ("logger", "func", "line", "type"),
        "signup": ("via", "source"),  # not his Telegram client's language code
        "tap": ("b",),
        "theme_passed": ("theme_id", "by_test_out"),
        "too_easy": (),
        "too_hard": (),
        "unblocked": (),
        "weekly_note": (),
        "words_review": ("reviewed", "known"),
    }
)
# Every text on the list is a short name written in the code or the content, and every number a small count. A value
# that is neither, as a changed Telegram client could put into a button's data, is dropped; so is a theme_id that names
# no stored theme, since a name or a phone number has the shape of one.
_NAME = re.compile(r"[A-Za-z0-9_.-]{1,64}")
_MOST = 9999


def event(row: Waiting, themes: frozenset[str]) -> dict[str, Any]:
    """The event as Capture v1 takes it (https://posthog.com/docs/api/capture-v1). Its time is sent as it is and PostHog
    is told not to correct it by the clock of the request: events count as the same one only on the same UTC date.
    ``themes`` are the ids a ``theme_id`` may be."""
    about: dict[str, Any] = {"$geoip_disable": True}
    options = {"disable_skew_correction": True}
    if row.person is None:  # said twice: the option is Capture v1's own, and the property is what it replaces
        about["$process_person_profile"] = False
        options["process_person_profile"] = False
    else:
        about["$set"] = _person(row.person)
    return {
        "event": row.kind,
        "uuid": str(event_uuid(row.id, row.at)),
        "distinct_id": SERVER if row.person is None else str(row.person.analytics_id),
        "timestamp": rfc3339(row.at),
        "options": options,
        "properties": {**_properties(row.kind, row.data, themes), **about},
    }


def event_uuid(row_id: int, at: datetime) -> UUID:
    """The same for a row at every attempt, and another for every row: a UUIDv7, as PostHog asks for, of the event's
    time and, in place of the random bits, of a hash of its id."""
    noise = int.from_bytes(hashlib.sha256(f"coach.event {row_id}".encode()).digest()[:10], "big")
    high, low = noise >> 68, noise & ((1 << 62) - 1)
    return UUID(int=int(at.timestamp() * 1000) << 80 | 7 << 76 | high << 64 | 2 << 62 | low)


def rfc3339(at: datetime) -> str:
    return at.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _properties(kind: str, data: Mapping[str, Any], themes: frozenset[str]) -> dict[str, Any]:
    listed = {name: data[name] for name in PROPERTIES.get(kind, ()) if name in data and _plain(data[name])}
    if "theme_id" in listed and listed["theme_id"] not in themes:
        del listed["theme_id"]
    return listed


def _plain(value: Any) -> bool:
    """A small whole number, true or false, nothing, or a short name; never a list, an object or a sentence."""
    if isinstance(value, str):
        return _NAME.fullmatch(value) is not None
    return value is None or (isinstance(value, int) and abs(value) <= _MOST)  # a bool is an int


def _person(row: Person) -> dict[str, Any]:
    """What PostHog keeps on the person: the only facts about him that leave the database."""
    person: dict[str, Any] = {
        "interface_language": texts.lang(row.language_code),
        "explanation_language": row.explain_lang,
        "interests": [interest for interest in INTERESTS if interest in row.interests],  # the built-in ones alone
        "own_topic": row.own_topic,
        "internal": row.internal,  # the founder, whom his charts leave out
    }
    if row.level is not None:
        person["level"] = Level(row.level).label
    if row.per_day is not None:
        person["questions_per_day"] = row.per_day
    return person
