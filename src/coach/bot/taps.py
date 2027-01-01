"""What a learner tapped, as one ``tap`` event in his own transaction: {"b": <label>}, the label one of ``LABELS``.

A label names the button or the command and nothing more: every label is written out in the tables below, so no serial,
theme, word, friend, time, zone or typed text can get into one. Renaming a label splits its count in the founder's
report in two, so a new button gets a new label and an old label stays.

Recording never breaks a tap: whatever goes wrong while a label is made is logged and the tap goes on without its
event. It is written in one batch with the transaction's other events; a tap that brings none costs one insert more."""

import logging
from collections.abc import Callable

from aiogram.filters.callback_data import CallbackData
from aiogram.types import Message

from coach.content.languages import LANGUAGES
from coach.render.callbacks import (
    Announce,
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
from coach.store.learners import LearnerTx
from coach.store.taps import OLD, TAP

log = logging.getLogger(__name__)

_DONT_KNOW = 9  # the option index of "I don't know", in an exercise and in the placement test

_ONE: dict[type[CallbackData], str] = {  # a class that is one button, whatever it carries
    Next: "next",
    Later: "later",
    Rule: "rule",
    Report: "report",
    More: "one_more",
    Hard: "too_hard",
    Easy: "too_easy",
    Tile: "build",  # a word is part of an answer and is not recorded, but for one tapped after the answer was given in
    # the phone app (``coach.bot.board``)
}
_OFFERS: dict[type[CallbackData], tuple[str, str]] = {  # the two buttons of an offer: v = 1, then any other v
    Down: ("level_down", "level_down.stay"),
    Up: ("level_up", "level_up.not_now"),
    TestOut: ("test_out", "test_out.not_now"),
    PassChoice: ("passed.repeat", "passed.drop"),
}
_KINDS: dict[type[CallbackData], dict[str, str]] = {  # by the kind field ``k``
    Onb: {
        "greeting": "onboarding.greeting",
        "language": "onboarding.language",
        "interests": "onboarding.interests",
        "level": "onboarding.level",
        "declared": "onboarding.declared",
        "check": "onboarding.test_offer",
        "questions": "onboarding.questions",
        "fast": "onboarding.fast_start",
        "zone": "onboarding.zone",
        "time": "onboarding.time",
    },
    Prof: {
        "menu": "profile.back",
        "course": "profile.course",
        "int": "profile.interests",
        "q": "profile.questions",
        "time": "profile.time",
        "tz": "profile.zone",
        "lvl": "profile.level",
        "retake": "profile.retake",
        "lang": "profile.explanations",
        "fin": "profile.finished",
        "week": "profile.weekly_note",
        "sound": "profile.sound",
        "rep": "profile.repeat_theme",
        "drop": "profile.drop_theme",
    },
    Misc: {
        "cont": "onboarding.continue",
        "credits": "help.credits",
        "friends": "profile.friends",
        "missed": "missed_days",
        "themes": "plan.themes",
    },
    Menu: {
        "today": "menu.today",
        "plan": "menu.plan",
        "stats": "menu.stats",
        **{f"stats-{lang}": "stats.language" for lang in LANGUAGES},
        "course": "menu.course",
        "words": "menu.words",
        "friends": "menu.friends",
        "profile": "menu.profile",
        "help": "menu.help",
        "cont": "menu.continue",
        "lang": "menu.language",
        "lang-ru": "menu.language_set",
        "lang-en": "menu.language_set",
    },
    Fr: {
        "menu": "friends.manage",
        "back": "friends.back",
        "link": "friends.new_link",
        "rm": "friends.remove",
        "nudge": "friends.nudges",
    },
    Wd: {
        "list": "words.list",
        "menu": "words.back",
        "go": "words.review",
        "day": "words.day_card",
        "show": "words.show",
        "know": "words.know",
        "no": "words.not_yet",
    },
    Ask: {"ask": "ask.start", "no": "ask.cancel"},
    Announce: {"send": "announcement.send", "no": "announcement.cancel"},
}
_VALUES: dict[tuple[type[CallbackData], str, str], str] = {  # buttons told apart by ``k`` and ``v`` together
    (Onb, "greeting", "ru"): "onboarding.language_switch",
    (Onb, "greeting", "en"): "onboarding.language_switch",
    (Onb, "greeting", "lang"): "onboarding.language_switch",  # on a greeting sent before 2027-01-01
    (Prof, "pause", "1"): "profile.pause",
    (Prof, "pause", "0"): "profile.resume",
    (Misc, "en", "1"): "english.accept",
    (Misc, "en", "0"): "english.decline",
    (Misc, "phones", "out"): "app.sign_out",
    (Misc, "del", "ask"): "delete.open",
    (Misc, "del", "no"): "delete.keep",
    (Misc, "del", "yes"): "delete.confirm",  # never stored: his events go with him
}
_ANSWER, _ANSWER_DONT_KNOW = "answer", "dont_know"
_PLACEMENT = "placement.answer"
_PLACEMENT_DONT_KNOW = "placement.dont_know"
_PLACEMENT_MENU = "placement.menu"  # a choice on the menu of an unfinished test
_COMMANDS = {name: f"cmd.{name}" for name in ("start", "menu", "today", "plan", "stats", "help", "profile", "friends")}
_OTHER_COMMAND, _TEXT, _MEDIA = "cmd.other", "text", "media"  # media: a voice message, a sticker, a photo

LABELS = frozenset(
    {
        *_ONE.values(),
        *(label for pair in _OFFERS.values() for label in pair),
        *(label for kinds in _KINDS.values() for label in kinds.values()),
        *_VALUES.values(),
        *(_ANSWER, _ANSWER_DONT_KNOW, _PLACEMENT, _PLACEMENT_DONT_KNOW, _PLACEMENT_MENU),
        *_COMMANDS.values(),
        *(_OTHER_COMMAND, _TEXT, _MEDIA, OLD),
    }
)
_READ: list[type[CallbackData]] = [Ans, Plc, *_ONE, *_OFFERS, *_KINDS]
_CLASSES = {cls.__prefix__: cls for cls in _READ}


def button(data: str | None) -> str:
    """The label of the button with this callback data; ``old`` when the bot can no longer read it."""
    cls = _CLASSES.get((data or "").partition(":")[0])
    if data is None or cls is None:
        return OLD
    try:
        tapped = cls.unpack(data)
    except (TypeError, ValueError):
        return OLD
    if cls in _ONE:
        return _ONE[cls]
    if isinstance(tapped, Ans):
        return _ANSWER_DONT_KNOW if tapped.o == _DONT_KNOW else _ANSWER
    if isinstance(tapped, Plc):
        if tapped.q == 0:
            return _PLACEMENT_MENU
        return _PLACEMENT_DONT_KNOW if tapped.o == _DONT_KNOW else _PLACEMENT
    if isinstance(tapped, (Down, Up, TestOut, PassChoice)):
        accept, decline = _OFFERS[cls]
        return accept if tapped.v == 1 else decline
    kind, value = getattr(tapped, "k", ""), getattr(tapped, "v", "")
    return _VALUES.get((cls, kind, value)) or _KINDS[cls].get(kind, OLD)


def message(said: Message) -> str:
    """The label of a message of his: the command it starts with, read as aiogram reads one, from a caption too; else
    whether it was typed."""
    first = next(iter((said.text or said.caption or "").split(maxsplit=1)), "")
    if first.startswith("/"):
        return _COMMANDS.get(first[1:].partition("@")[0], _OTHER_COMMAND)
    return _MEDIA if said.text is None else _TEXT


def note_button(tx: LearnerTx, data: str | None) -> None:
    """Record his tap on the button with this callback data."""
    _note(tx, lambda: button(data))


def note_message(tx: LearnerTx, said: Message) -> None:
    """Record his command, or that he typed something; never what."""
    _note(tx, lambda: message(said))


def _note(tx: LearnerTx, label: Callable[[], str]) -> None:
    try:
        tx.event(TAP, b=label())
    except Exception as exc:  # noqa: BLE001 - only its class is logged: its text could quote what he sent
        log.error("a tap was not recorded: %s", type(exc).__name__)
