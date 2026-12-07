"""Onboarding (§7): the greeting, his interests, his level by one of three paths, the first session, then how many
questions a day. A tap counts only while he is on its step, so a tap on a passed step, or one redelivered, is an old
button. /start and /today show his current step again; onboarding never creates a notebook when he has one.

Every engine call on his notebook assigns ``tx.nb`` and is logged under its own name."""

import html
from datetime import datetime

from coach.content.model import INTERESTS
from coach.engine.levels import Level
from coach.engine.session import new_notebook
from coach.flow import daily
from coach.flow import placement as placement_flow
from coach.flow.out import Button, Edit, Out, Screen, Send, Toast
from coach.render import texts_ru
from coach.render.callbacks import Onb
from coach.store.learners import Learner, LearnerTx

_CUSTOM = "custom"  # the interest of his own topic, listed after the built-in ones while he has one
_CUSTOM_LENGTH = 40  # the characters kept of his own topic
_WAITING_CUSTOM = "custom_interest"  # waiting_for while his own topic is asked for
_DECLARABLE = tuple(level.label for level in Level if Level.A1 <= level <= Level.C1)  # no C2 (§7, §10)
_QUESTIONS = ("1", "3", "5", "10")
_RECOMMENDED = frozenset({"3", "5"})
_KEYS: dict[str, tuple[str, tuple[str, ...]]] = {  # an Onb key: the step it counts on and its values
    "greeting": ("greeting", ("go",)),
    "interests": ("interests", (*INTERESTS, _CUSTOM, "done")),
    "level": ("level", ("beginner", "know", "unsure")),
    "declared": ("declared", _DECLARABLE),
    "check": ("declared", ("1", "0")),
}
_INTEREST_LABELS = {
    "general": texts_ru.INTEREST_GENERAL,
    "lol": texts_ru.INTEREST_LOL,
    "overwatch": texts_ru.INTEREST_OVERWATCH,
    "medicine": texts_ru.INTEREST_MEDICINE,
    "tech": texts_ru.INTEREST_TECH,
    "interviews": texts_ru.INTEREST_INTERVIEWS,
}
_PACES = (texts_ru.PACE_1, texts_ru.PACE_3, texts_ru.PACE_5, texts_ru.PACE_10)


async def start(tx: LearnerTx, now: datetime, *, new: bool) -> list[Out]:
    """For a ``new`` learner the greeting, logged as his signup; otherwise, for /start, /today or a Next with nothing
    to open, his current step again. A placement under way gets its resume menu, and from the first session on he gets
    his open question again, or the next one."""
    step = tx.learner.onboarding_step
    if new:
        tx.event("signup", language_code=tx.learner.language_code)
    if step != "done":
        tx.update(onboarding_at=now)
    if step == "placement":
        return await placement_flow.resume(tx, now)
    if step in ("first_session", "done"):
        return await daily.serve_next(tx, now, resend=True)
    return [Send(_screen(tx.learner))]


async def choose(tx: LearnerTx, now: datetime, key: str, value: str, *, message_id: int | None = None) -> list[Out]:
    """His tap on the button ``key``/``value`` in the message ``message_id``. A tap off his step, with a value the key
    does not list, or on the test offer before he named a level, is an old button and changes nothing. A step change
    sends the new step's screen; an interest toggle edits the tapped message."""
    learner = tx.learner
    step, values = _KEYS.get(key, ("", ()))
    if step != learner.onboarding_step or value not in values or (key == "check" and learner.declared_level is None):
        return [Toast(texts_ru.TOAST_OLD_BUTTON)]
    if (key, value) == ("interests", "done") and not learner.interests:
        return [Toast(texts_ru.TOAST_PICK_INTEREST)]
    tx.update(onboarding_at=now)
    if (key, value) != ("interests", _CUSTOM):
        tx.update(waiting_for=None)
    if key == "greeting":
        return _to_step(tx, "interests")
    if key == "interests":
        return _interest(tx, value, message_id)
    if (key, value) == ("level", "beginner"):
        return await _first_session(tx, now, Level.A0, texts_ru.ONB_RESULT_BEGINNER)
    if (key, value) == ("level", "know"):
        return _to_step(tx, "declared")
    if key == "declared":
        tx.update(declared_level=Level[value])
        return [Send(_screen(tx.learner))]  # the test offer
    if (key, value) in (("level", "unsure"), ("check", "1")):
        return await placement_flow.begin(tx, now)  # begin moves him to the placement step itself
    declared = learner.declared_level  # check/0, refused above while he has named no level
    assert declared is not None
    return await _first_session(tx, now, declared, texts_ru.ONB_RESULT_DECLARED.format(level=declared.label))


async def typed(tx: LearnerTx, now: datetime, text: str) -> list[Out]:
    """His own topic, typed after he tapped it: its first 40 characters replace any he typed before. On the interests
    step the interests screen comes again."""
    tx.update(
        custom_interest=text.strip()[:_CUSTOM_LENGTH],
        interests=_ordered({*tx.learner.interests, _CUSTOM}),
        waiting_for=None,
        onboarding_at=now,
    )
    if tx.learner.onboarding_step != "interests":
        return []
    return [Send(_screen(tx.learner))]


async def first_session_done(tx: LearnerTx, now: datetime) -> list[Out]:
    """The first session's planned questions are used up: on to how many questions a day."""
    tx.update(onboarding_at=now)
    return _to_step(tx, "questions")


async def _first_session(tx: LearnerTx, now: datetime, level: Level, text: str) -> list[Out]:
    """His notebook at ``level`` and the first session: ``text``, then the first question under his first theme's rule
    card."""
    if tx.nb is not None:
        raise RuntimeError("onboarding never replaces a notebook")
    tx.nb = new_notebook(level, tx.content.tmap)
    tx.call("new_notebook", level=int(level), marks={})
    tx.update(onboarding_step="first_session")
    tx.event("onboarding_step", step="first_session")
    return [Send(Screen(text)), *await daily.serve_next(tx, now)]


def _to_step(tx: LearnerTx, step: str) -> list[Out]:
    """Move him on to ``step``, logged, and send its screen."""
    tx.update(onboarding_step=step)
    tx.event("onboarding_step", step=step)
    return [Send(_screen(tx.learner))]


def _interest(tx: LearnerTx, value: str, message_id: int | None) -> list[Out]:
    """A tap on the interests screen: Done moves on, his own topic is asked for, and any other interest is picked or
    unpicked in the tapped message."""
    if value == "done":
        return _to_step(tx, "level")
    if value == _CUSTOM:
        tx.update(waiting_for=_WAITING_CUSTOM)
        return [Send(Screen(texts_ru.ONB_CUSTOM_PROMPT))]
    tx.update(interests=_ordered(set(tx.learner.interests) ^ {value}))
    screen = _screen(tx.learner)
    return [Send(screen) if message_id is None else Edit(message_id, screen)]


def _ordered(picked: set[str]) -> tuple[str, ...]:
    """The interests ``picked`` in ``INTERESTS`` order, his own topic last."""
    return tuple(name for name in (*INTERESTS, _CUSTOM) if name in picked)


def _screen(learner: Learner) -> Screen:
    """The screen of his current onboarding step."""
    step = learner.onboarding_step
    if step == "greeting":
        return Screen(texts_ru.ONB_GREETING, ((_button(texts_ru.ONB_GO, "greeting", "go"),),))
    if step == "interests":
        return _interests_screen(learner)
    if step == "level":
        levels = (
            ("beginner", texts_ru.LEVEL_BEGINNER),
            ("know", texts_ru.LEVEL_KNOW),
            ("unsure", texts_ru.LEVEL_UNSURE),
        )
        return Screen(texts_ru.ONB_LEVEL, tuple((_button(text, "level", value),) for value, text in levels))
    if step == "declared":
        return _declared_screen(learner.declared_level)
    if step == "questions":
        text = "\n\n".join([texts_ru.ONB_QUESTIONS, "\n".join(_PACES)])
        return Screen(text, (tuple(_button(_questions_label(n), "questions", n) for n in _QUESTIONS),))
    raise ValueError(f"the onboarding step {step!r} has no screen of its own")


def _interests_screen(learner: Learner) -> Screen:
    """The interests: the built-in ones two to a row, then his own topic and Done, each picked one marked."""
    parts = [texts_ru.ONB_INTERESTS]
    if learner.custom_interest is not None:
        parts.append(texts_ru.ONB_CUSTOM_LINE.format(custom=html.escape(learner.custom_interest)))
    picked = set(learner.interests)
    built_in = [_button(_picked(_INTEREST_LABELS[name], name in picked), "interests", name) for name in INTERESTS]
    custom = _button(_picked(texts_ru.INTEREST_CUSTOM, learner.custom_interest is not None), "interests", _CUSTOM)
    done = _button(texts_ru.ONB_INTERESTS_DONE, "interests", "done")
    rows = tuple(tuple(built_in[i : i + 2]) for i in range(0, len(built_in), 2))
    return Screen("\n\n".join(parts), (*rows, (custom,), (done,)))


def _declared_screen(declared: Level | None) -> Screen:
    """The levels A1 to C1 to pick from; once he has named one, the test offered as a check of it."""
    if declared is None:
        return Screen(texts_ru.ONB_DECLARED, (tuple(_button(label, "declared", label) for label in _DECLARABLE),))
    rows = ((_button(texts_ru.CHECK_TAKE, "check", "1"),), (_button(texts_ru.CHECK_SKIP, "check", "0"),))
    return Screen(texts_ru.ONB_CHECK_OFFER.format(level=declared.label), rows)


def _picked(label: str, picked: bool) -> str:
    return texts_ru.ONB_PICKED.format(label=label) if picked else label


def _questions_label(n: str) -> str:
    template = texts_ru.QUESTIONS_BUTTON_RECOMMENDED if n in _RECOMMENDED else texts_ru.QUESTIONS_BUTTON
    return template.format(n=n)


def _button(text: str, key: str, value: str) -> Button:
    return Button(text, Onb(k=key, v=value).pack())
