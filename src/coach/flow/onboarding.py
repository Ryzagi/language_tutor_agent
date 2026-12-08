"""Onboarding (§7, in the order the founder set on 2026-12-08): the greeting, his interests, his level by one of three
paths, which gives him his notebook, then the setup: how many questions a day, his time zone and his daily time. The
first session starts when he picks his time, after the closing message; no question is served before. A tap counts
only while he is on its step, so a tap on a passed step, or one redelivered, is an old button. /start, /today and the
follow-up's button show his current step again; onboarding never creates a notebook when he has one.

Every engine call on his notebook assigns ``tx.nb`` and is logged under its own name."""

import html
from collections.abc import Mapping, Sequence
from datetime import datetime, time
from zoneinfo import ZoneInfo

from coach.content.model import INTERESTS
from coach.engine.levels import Level
from coach.engine.notebook import Notebook, ThemeState
from coach.engine.session import new_notebook, set_questions
from coach.flow import daily, days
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
_CITIES = {  # the zones he picks from, by UTC offset, and the city each one's button names
    "America/New_York": texts_ru.CITY_NEW_YORK,
    "Europe/London": texts_ru.CITY_LONDON,
    "Europe/Berlin": texts_ru.CITY_BERLIN,
    "Europe/Riga": texts_ru.CITY_RIGA,
    "Asia/Jerusalem": texts_ru.CITY_JERUSALEM,
    "Europe/Moscow": texts_ru.CITY_MOSCOW,
    "Europe/Istanbul": texts_ru.CITY_ISTANBUL,
    "Asia/Tbilisi": texts_ru.CITY_TBILISI,
    "Asia/Yerevan": texts_ru.CITY_YEREVAN,
    "Asia/Dubai": texts_ru.CITY_DUBAI,
    "Europe/Samara": texts_ru.CITY_SAMARA,
    "Asia/Yekaterinburg": texts_ru.CITY_YEKATERINBURG,
    "Asia/Almaty": texts_ru.CITY_ALMATY,
    "Asia/Novosibirsk": texts_ru.CITY_NOVOSIBIRSK,
    "Asia/Irkutsk": texts_ru.CITY_IRKUTSK,
    "Asia/Vladivostok": texts_ru.CITY_VLADIVOSTOK,
}
ZONES: tuple[str, ...] = tuple(_CITIES)  # in page order, eight to a page
_ZONES_PER_PAGE = 8
_PAGES = {"p1": 1, "p2": 2}
_TIMES = frozenset(f"{h:02d}{m:02d}" for h in range(24) for m in range(60))  # HHMM
_GRID = tuple(f"{h:02d}{m:02d}" for h in range(24) for m in (0, 30))  # another time: the half hours
_GRID_PER_ROW = 6
_KEYS: dict[str, tuple[str, frozenset[str]]] = {  # an Onb key: the step it counts on and its values
    "greeting": ("greeting", frozenset({"go"})),
    "interests": ("interests", frozenset({*INTERESTS, _CUSTOM, "done"})),
    "level": ("level", frozenset({"beginner", "know", "unsure"})),
    "declared": ("declared", frozenset(_DECLARABLE)),
    "check": ("declared", frozenset({"1", "0"})),
    "questions": ("questions", frozenset(_QUESTIONS)),
    "fast": ("questions", frozenset({"1", "0"})),
    "zone": ("zone", frozenset({*ZONES, *_PAGES})),
    "time": ("time", _TIMES | {"grid"}),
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
    """For a ``new`` learner the greeting, logged as his signup; otherwise, for /start, /today or a Next or Later
    during the setup, his current step again. A placement under way gets its resume menu, and once he is done he gets
    his open question again, or the next one."""
    step = tx.learner.onboarding_step
    if new:
        tx.event("signup", language_code=tx.learner.language_code)
    if step != "done":
        tx.update(onboarding_at=now)
    if step == "placement":
        return await placement_flow.resume(tx, now)
    if step == "done":
        return await daily.serve_next(tx, now, resend=True)
    return [Send(_screen(tx.learner, now))]


async def choose(tx: LearnerTx, now: datetime, key: str, value: str, *, message_id: int | None = None) -> list[Out]:
    """His tap on the button ``key``/``value`` in the message ``message_id``. A tap off his step, with a value the key
    does not list, or on the test offer before he named a level, is an old button and changes nothing. A step change
    sends the new step's screen; an interest toggle, a page of zones and the grid of times edit the tapped message."""
    learner = tx.learner
    step, values = _KEYS.get(key, ("", frozenset()))
    if step != learner.onboarding_step or value not in values or (key == "check" and learner.declared_level is None):
        return [Toast(texts_ru.TOAST_OLD_BUTTON)]
    if (key, value) == ("interests", "done") and not learner.interests:
        return [Toast(texts_ru.TOAST_PICK_INTEREST)]
    tx.update(onboarding_at=now)
    if (key, value) != ("interests", _CUSTOM):
        tx.update(waiting_for=None)
    if key == "greeting":
        return _to_step(tx, "interests", now)
    if key == "interests":
        return _interest(tx, value, message_id, now)
    if key in ("questions", "fast", "zone", "time"):
        return await _schedule(tx, now, key, value, message_id)
    if (key, value) == ("level", "beginner"):
        return await begin_setup(tx, now, Level.A0, [texts_ru.ONB_RESULT_BEGINNER])
    if (key, value) == ("level", "know"):
        return _to_step(tx, "declared", now)
    if key == "declared":
        tx.update(declared_level=Level[value])
        return [Send(_screen(tx.learner, now))]  # the test offer
    if (key, value) in (("level", "unsure"), ("check", "1")):
        return await placement_flow.begin(tx, now)  # begin moves him to the placement step itself
    declared = learner.declared_level  # check/0, refused above while he has named no level
    assert declared is not None
    return await begin_setup(tx, now, declared, [texts_ru.ONB_RESULT_DECLARED.format(level=declared.label)])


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
    return [Send(_screen(tx.learner, now))]


async def begin_setup(
    tx: LearnerTx, now: datetime, level: Level, result: Sequence[str], marks: Mapping[str, ThemeState] | None = None
) -> list[Out]:
    """The end of the level step, by any of its paths: his notebook at ``level``, with the placement's ``marks``, and
    the setup's first step. Sends the ``result`` parts as one message, ending with the line that two quick settings
    are left, then the questions-a-day screen; no question is served before he picks his time."""
    if tx.nb is not None:
        raise RuntimeError("onboarding never replaces a notebook")
    marks = marks or {}
    tx.nb = new_notebook(level, tx.content.tmap, marks=marks)
    tx.call("new_notebook", level=int(level), marks={theme_id: state.value for theme_id, state in marks.items()})
    tx.update(onboarding_at=now)
    return [Send(Screen("\n\n".join([*result, texts_ru.ONB_SETTINGS_LEFT]))), *_to_step(tx, "questions", now)]


async def _schedule(tx: LearnerTx, now: datetime, key: str, value: str, message_id: int | None) -> list[Out]:
    """A tap on the setup's three steps: how many questions a day (1 first offers the fast start), his zone, his time.
    The time ends onboarding: the closing message, then the first session (his first theme's rule card and the first
    question), or the open question of a first session begun before the setup came first; once day 1's planned set
    is used up, its card."""
    if (key, value) == ("questions", "1"):
        rows = ((_button(texts_ru.FAST_YES, "fast", "1"),), (_button(texts_ru.FAST_NO, "fast", "0"),))
        return [Send(Screen(texts_ru.ONB_FAST_START, rows))]
    if key in ("questions", "fast"):
        n, fast_start = (1, value == "1") if key == "fast" else (int(value), False)
        tx.nb = set_questions(_nb(tx), n, fast_start=fast_start)
        tx.call("set_questions", n=n, fast_start=fast_start)
        return _to_step(tx, "zone", now)
    if key == "zone" and value in _PAGES:
        return [_in_place(_zone_page(_PAGES[value], now), message_id)]
    if key == "zone":
        tx.update(zone=value)
        return _to_step(tx, "time", now)
    if value == "grid":
        buttons = [_button(f"{hhmm[:2]}:{hhmm[2:]}", "time", hhmm) for hhmm in _GRID]
        grid = tuple(tuple(buttons[i : i + _GRID_PER_ROW]) for i in range(0, len(buttons), _GRID_PER_ROW))
        return [_in_place(Screen(texts_ru.ONB_TIME_GRID, grid), message_id)]
    zone = tx.learner.zone
    assert zone is not None, "the time step comes after the zone step"
    local = time(int(value[:2]), int(value[2:]))
    await days.reschedule(tx, local, zone, now)
    _set_step(tx, "done")
    done = Send(Screen(texts_ru.ONB_DONE.format(time=local.strftime("%H:%M"))))
    return [done, *await daily.serve_next(tx, now, resend=True)]  # resend: an open question comes again


def _nb(tx: LearnerTx) -> Notebook:
    assert tx.nb is not None, "the setup's steps come after the level step, which gives him his notebook"
    return tx.nb


def _set_step(tx: LearnerTx, step: str) -> None:
    """Move him on to ``step``, logged."""
    tx.update(onboarding_step=step)
    tx.event("onboarding_step", step=step)


def _to_step(tx: LearnerTx, step: str, now: datetime) -> list[Out]:
    """Move him on to ``step``, logged, and send its screen."""
    _set_step(tx, step)
    return [Send(_screen(tx.learner, now))]


def _in_place(screen: Screen, message_id: int | None) -> Out:
    """``screen`` edited into the tapped message, or sent when that message is out of reach."""
    return Send(screen) if message_id is None else Edit(message_id, screen)


def _interest(tx: LearnerTx, value: str, message_id: int | None, now: datetime) -> list[Out]:
    """A tap on the interests screen: Done moves on, his own topic is asked for, and any other interest is picked or
    unpicked in the tapped message."""
    if value == "done":
        return _to_step(tx, "level", now)
    if value == _CUSTOM:
        tx.update(waiting_for=_WAITING_CUSTOM)
        return [Send(Screen(texts_ru.ONB_CUSTOM_PROMPT))]
    tx.update(interests=_ordered(set(tx.learner.interests) ^ {value}))
    return [_in_place(_screen(tx.learner, now), message_id)]


def _ordered(picked: set[str]) -> tuple[str, ...]:
    """The interests ``picked`` in ``INTERESTS`` order, his own topic last."""
    return tuple(name for name in (*INTERESTS, _CUSTOM) if name in picked)


def _screen(learner: Learner, now: datetime) -> Screen:
    """The screen of his current onboarding step; the zones and the time show the clock at ``now``."""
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
    if step == "zone":
        return _zone_page(1, now)
    if step == "time":
        assert learner.zone is not None, "the time step comes after the zone step"
        clock = now.astimezone(ZoneInfo(learner.zone))
        shown = clock.strftime("%H:%M")
        rows = (
            (_button(texts_ru.TIME_YES.format(time=shown), "time", clock.strftime("%H%M")),),
            (_button(texts_ru.TIME_OTHER, "time", "grid"),),
        )
        return Screen(texts_ru.ONB_TIME.format(time=shown), rows)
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


def _zone_page(page: int, now: datetime) -> Screen:
    """Page 1 or 2 of the zones, two to a row, each showing its clock at ``now``, then the button to the other page."""
    zones = ZONES[(page - 1) * _ZONES_PER_PAGE : page * _ZONES_PER_PAGE]
    buttons = [_button(_zone_label(zone, now), "zone", zone) for zone in zones]
    other = _button(texts_ru.ZONE_MORE, "zone", "p2") if page == 1 else _button(texts_ru.ZONE_BACK, "zone", "p1")
    rows = tuple(tuple(buttons[i : i + 2]) for i in range(0, len(buttons), 2))
    return Screen(texts_ru.ONB_ZONE, (*rows, (other,)))


def _zone_label(zone: str, now: datetime) -> str:
    clock = now.astimezone(ZoneInfo(zone)).strftime("%H:%M")
    return texts_ru.ZONE_BUTTON.format(time=clock, city=_CITIES[zone])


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
