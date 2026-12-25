"""Onboarding (§7, in the order the founder set on 2026-12-08, with the language added on 2026-12-09): the greeting,
the language he learns (English; the others, Chinese among them, are shown as coming soon), his interests, his level
by one of three paths, which gives him his notebook, then the setup: how many questions a day, his time zone and his
daily time. The first session starts when he picks his time, after the closing message; no question is served before.
A tap counts only while he is on its step, so a tap on a passed step, or one redelivered, is an old button. /start,
/today and the follow-up's button show his current step again; onboarding never creates a notebook when he has one.

The interests screen keeps the games behind one button, which switches the same message to the list of games and
back; the profile builds its interests screen from the same parts.

Every screen is in his interface language (``texts.of``), from the greeting on: a stranger whose Telegram is English
signs up into English. Telegram's code is not always the language he reads (a learner whose Telegram was in English
signed up with "ru", 2026-12-23), so the greeting carries a button that switches to the other language on the spot.
Every engine call on his notebook assigns ``tx.nb`` and is logged under its own name."""

import html
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, time
from types import ModuleType
from zoneinfo import ZoneInfo

from coach.content.model import GAMES, INTERESTS
from coach.engine.levels import Level
from coach.engine.notebook import Notebook, ThemeState
from coach.engine.session import new_notebook, set_questions
from coach.flow import daily, days, friends
from coach.flow import placement as placement_flow
from coach.flow.out import Button, Edit, Out, Screen, Send, Toast
from coach.render import texts
from coach.render.callbacks import Onb
from coach.store.learners import Learner, LearnerTx

_TAUGHT = "en"  # the one language taught so far
# the language screen's buttons, by code: English, then those coming soon
_LANGUAGES = (_TAUGHT, "es", "de", "fr", "zh")
_OTHER_LANGUAGE = "lang"  # the value of the greeting's button that switches the interface language
_CUSTOM = "custom"  # the interest of his own topic, listed after the built-in ones while he has one
_CUSTOM_LENGTH = 40  # the characters kept of his own topic
_WAITING_CUSTOM = "custom_interest"  # waiting_for while his own topic is asked for
_GAMES_BUTTON = "games"  # the value of the button that switches the interests screen to the games
_BACK = "back"  # the value of the games' button back to the interests screen, in the start flow
# the interests screen's items: the built-in interests with the games behind one button, at the first game's place
_FIRST_SCREEN: tuple[str, ...] = tuple(dict.fromkeys(_GAMES_BUTTON if name in GAMES else name for name in INTERESTS))
_DECLARABLE = tuple(level.label for level in Level if Level.A1 <= level <= Level.C1)  # no C2 (§7, §10)
_QUESTIONS = ("1", "3", "5", "10")
_RECOMMENDED = frozenset({"3", "5"})
ZONES: tuple[str, ...] = (  # the zones he picks from, by UTC offset, in page order, eight to a page
    "America/New_York",
    "Europe/London",
    "Europe/Berlin",
    "Europe/Riga",
    "Asia/Jerusalem",
    "Europe/Moscow",
    "Europe/Istanbul",
    "Asia/Tbilisi",
    "Asia/Yerevan",
    "Asia/Dubai",
    "Europe/Samara",
    "Asia/Yekaterinburg",
    "Asia/Almaty",
    "Asia/Novosibirsk",
    "Asia/Irkutsk",
    "Asia/Vladivostok",
)
_ZONES_PER_PAGE = 8
_PAGES = {"p1": 1, "p2": 2}
_TIMES = frozenset(f"{h:02d}{m:02d}" for h in range(24) for m in range(60))  # HHMM
_GRID = tuple(f"{h:02d}{m:02d}" for h in range(24) for m in (0, 30))  # another time: the half hours
_GRID_PER_ROW = 6
_KEYS: dict[str, tuple[str, frozenset[str]]] = {  # an Onb key: the step it counts on and its values
    "greeting": ("greeting", frozenset({"go", _OTHER_LANGUAGE})),
    "language": ("language", frozenset(_LANGUAGES)),
    "interests": ("interests", frozenset({*INTERESTS, _CUSTOM, _GAMES_BUTTON, _BACK, "done"})),
    "level": ("level", frozenset({"beginner", "know", "unsure"})),
    "declared": ("declared", frozenset(_DECLARABLE)),
    "check": ("declared", frozenset({"1", "0"})),
    "questions": ("questions", frozenset(_QUESTIONS)),
    "fast": ("questions", frozenset({"1", "0"})),
    "zone": ("zone", frozenset({*ZONES, *_PAGES})),
    "time": ("time", _TIMES | {"grid"}),
}


def _texts(learner: Learner) -> ModuleType:
    """His texts, in his interface language."""
    return texts.of(learner.language_code)


def _language_labels(t: ModuleType) -> dict[str, str]:
    """The language screen's buttons, by code."""
    return {
        _TAUGHT: t.BUTTON_LANGUAGE_EN,
        "es": t.BUTTON_LANGUAGE_ES,
        "de": t.BUTTON_LANGUAGE_DE,
        "fr": t.BUTTON_LANGUAGE_FR,
        "zh": t.BUTTON_LANGUAGE_ZH,
    }


def _cities(t: ModuleType) -> dict[str, str]:
    """The city each zone's button names."""
    return {
        "America/New_York": t.CITY_NEW_YORK,
        "Europe/London": t.CITY_LONDON,
        "Europe/Berlin": t.CITY_BERLIN,
        "Europe/Riga": t.CITY_RIGA,
        "Asia/Jerusalem": t.CITY_JERUSALEM,
        "Europe/Moscow": t.CITY_MOSCOW,
        "Europe/Istanbul": t.CITY_ISTANBUL,
        "Asia/Tbilisi": t.CITY_TBILISI,
        "Asia/Yerevan": t.CITY_YEREVAN,
        "Asia/Dubai": t.CITY_DUBAI,
        "Europe/Samara": t.CITY_SAMARA,
        "Asia/Yekaterinburg": t.CITY_YEKATERINBURG,
        "Asia/Almaty": t.CITY_ALMATY,
        "Asia/Novosibirsk": t.CITY_NOVOSIBIRSK,
        "Asia/Irkutsk": t.CITY_IRKUTSK,
        "Asia/Vladivostok": t.CITY_VLADIVOSTOK,
    }


def _interest_labels(t: ModuleType) -> dict[str, str]:
    """The label of each built-in interest."""
    return {
        "general": t.INTEREST_GENERAL,
        "lol": t.INTEREST_LOL,
        "overwatch": t.INTEREST_OVERWATCH,
        "marvel_rivals": t.INTEREST_MARVEL_RIVALS,
        "chatting": t.INTEREST_CHATTING,
        "travel": t.INTEREST_TRAVEL,
        "medicine": t.INTEREST_MEDICINE,
        "tech": t.INTEREST_TECH,
        "interviews": t.INTEREST_INTERVIEWS,
    }


def _paces(t: ModuleType) -> list[str]:
    """The lines on how fast new themes come at each number of questions a day."""
    return [t.PACE_1, t.PACE_3, t.PACE_5, t.PACE_10]


async def start(tx: LearnerTx, now: datetime, *, new: bool, payload: str | None = None) -> list[Out]:
    """For a ``new`` learner the greeting, logged as his signup with the way he came, which the ``payload`` of his
    /start tells (``friends.came_by``); otherwise, for /start, /today or a Next or Later
    during the setup, his current step again. A placement under way gets its resume menu, and once he is done he gets
    his open question again, or the next one."""
    step = tx.learner.onboarding_step
    if new:
        tx.event("signup", language_code=tx.learner.language_code, via=await friends.came_by(tx, payload))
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
    sends the new step's screen; a language coming soon is answered with a notice; the greeting's switch of the
    interface language, an interest toggle, the switch between the interests and the games, a page of zones and the
    grid of times edit the tapped message."""
    learner, t = tx.learner, _texts(tx.learner)
    step, values = _KEYS.get(key, ("", frozenset()))
    if step != learner.onboarding_step or value not in values or (key == "check" and learner.declared_level is None):
        return [Toast(t.TOAST_OLD_BUTTON)]
    if (key, value) == ("interests", "done") and not learner.interests:
        return [Toast(t.TOAST_PICK_INTEREST)]
    tx.update(onboarding_at=now)
    if (key, value) != ("interests", _CUSTOM):
        tx.update(waiting_for=None)
    if key == "greeting":
        return _greeting(tx, value, message_id, now)
    if key == "language":
        return _language(tx, value, now)
    if key == "interests":
        return _interest(tx, value, message_id, now)
    if key in ("questions", "fast", "zone", "time"):
        return await _schedule(tx, now, key, value, message_id)
    if (key, value) == ("level", "beginner"):
        return await begin_setup(tx, now, Level.A0, [t.ONB_RESULT_BEGINNER])
    if (key, value) == ("level", "know"):
        return _to_step(tx, "declared", now)
    if key == "declared":
        tx.update(declared_level=Level[value])
        return [Send(_screen(tx.learner, now))]  # the test offer
    if (key, value) in (("level", "unsure"), ("check", "1")):
        return await placement_flow.begin(tx, now)  # begin moves him to the placement step itself
    declared = learner.declared_level  # check/0, refused above while he has named no level
    assert declared is not None
    return await begin_setup(tx, now, declared, [t.ONB_RESULT_DECLARED.format(level=declared.label)])


async def typed(tx: LearnerTx, now: datetime, text: str) -> list[Out]:
    """His own topic, typed after he tapped it, kept as ``keep_topic`` keeps it. On the interests step the interests
    screen comes again."""
    keep_topic(tx, text)
    tx.update(onboarding_at=now)
    if tx.learner.onboarding_step != "interests":
        return []
    return [Send(_screen(tx.learner, now))]


def keep_topic(tx: LearnerTx, text: str) -> None:
    """His own topic, typed after he tapped it here or in the profile: its first 40 characters, without the spaces
    around it, replace any he typed before, it joins his interests, and it is no longer asked for."""
    tx.update(
        custom_interest=text.strip()[:_CUSTOM_LENGTH],
        interests=_ordered({*tx.learner.interests, _CUSTOM}),
        waiting_for=None,
    )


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
    left = _texts(tx.learner).ONB_SETTINGS_LEFT
    return [Send(Screen("\n\n".join([*result, left]))), *_to_step(tx, "questions", now)]


async def _schedule(tx: LearnerTx, now: datetime, key: str, value: str, message_id: int | None) -> list[Out]:
    """A tap on the setup's three steps: how many questions a day (1 first offers the fast start), his zone, his time.
    The time ends onboarding: the closing message, then the first session (his first theme's rule card and the first
    question), or the open question of a first session begun before the setup came first; once day 1's planned set
    is used up, its card."""
    t = _texts(tx.learner)
    if (key, value) == ("questions", "1"):
        rows = ((_button(t.FAST_YES, "fast", "1"),), (_button(t.FAST_NO, "fast", "0"),))
        return [Send(Screen(t.ONB_FAST_START, rows))]
    if key in ("questions", "fast"):
        n, fast_start = (1, value == "1") if key == "fast" else (int(value), False)
        tx.nb = set_questions(_nb(tx), n, fast_start=fast_start)
        tx.call("set_questions", n=n, fast_start=fast_start)
        return _to_step(tx, "zone", now)
    if key == "zone" and value in _PAGES:
        return [_in_place(_zone_page(_PAGES[value], now, t), message_id)]
    if key == "zone":
        tx.update(zone=value)
        return _to_step(tx, "time", now)
    if value == "grid":
        buttons = [_button(f"{hhmm[:2]}:{hhmm[2:]}", "time", hhmm) for hhmm in _GRID]
        grid = tuple(tuple(buttons[i : i + _GRID_PER_ROW]) for i in range(0, len(buttons), _GRID_PER_ROW))
        return [_in_place(Screen(t.ONB_TIME_GRID, grid), message_id)]
    zone = tx.learner.zone
    assert zone is not None, "the time step comes after the zone step"
    local = time(int(value[:2]), int(value[2:]))
    await days.reschedule(tx, local, zone, now)
    _set_step(tx, "done")
    done = Send(Screen(t.ONB_DONE.format(time=local.strftime("%H:%M"))))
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


def _greeting(tx: LearnerTx, value: str, message_id: int | None, now: datetime) -> list[Out]:
    """A tap on the greeting: Start moves him on to the language he learns; the other button stores the other
    interface language as his, logged as the menu's switch is, and turns the greeting itself into that language."""
    if value != _OTHER_LANGUAGE:
        return _to_step(tx, "language", now)
    other = next(code for code in texts.LANGS if code != texts.lang(tx.learner.language_code))
    tx.update(language_code=other)
    tx.event("interface_language", lang=other)
    return [_in_place(_screen(tx.learner, now), message_id)]


def _language(tx: LearnerTx, value: str, now: datetime) -> list[Out]:
    """A tap on the language screen: English is stored and moves him on to the interests; a language coming soon is
    logged with its code and answered with a notice, and the screen stays as it is."""
    if value != _TAUGHT:
        tx.event("language_wanted", lang=value)
        return [Toast(_texts(tx.learner).TOAST_LANGUAGE_SOON)]
    tx.update(lang=value)
    return _to_step(tx, "interests", now)


def _interest(tx: LearnerTx, value: str, message_id: int | None, now: datetime) -> list[Out]:
    """A tap on the interests screen or the games: Done moves on, his own topic is asked for, the games button and
    Back switch the tapped message between the two lists, and any other interest is picked or unpicked in the list it
    sits in."""
    if value == "done":
        return _to_step(tx, "level", now)
    if value == _CUSTOM:
        tx.update(waiting_for=_WAITING_CUSTOM)
        return [Send(Screen(_texts(tx.learner).ONB_CUSTOM_PROMPT))]
    if value not in (_GAMES_BUTTON, _BACK):
        tx.update(interests=_ordered(set(tx.learner.interests) ^ {value}))
    games = value == _GAMES_BUTTON or value in GAMES
    return [_in_place(_games_screen(tx.learner) if games else _interests_screen(tx.learner), message_id)]


def _ordered(picked: set[str]) -> tuple[str, ...]:
    """The interests ``picked`` in ``INTERESTS`` order, his own topic last."""
    return tuple(name for name in (*INTERESTS, _CUSTOM) if name in picked)


def _screen(learner: Learner, now: datetime) -> Screen:
    """The screen of his current onboarding step; the zones and the time show the clock at ``now``."""
    step, t = learner.onboarding_step, _texts(learner)
    if step == "greeting":
        other = _button(t.BUTTON_OTHER_LANGUAGE, "greeting", _OTHER_LANGUAGE)
        return Screen(t.ONB_GREETING, ((_button(t.ONB_GO, "greeting", "go"),), (other,)))
    if step == "language":
        labels = _language_labels(t)
        taught, *soon = (_button(labels[code], "language", code) for code in _LANGUAGES)
        return Screen(t.ONB_LANGUAGE, ((taught,), *_pairs(soon)))
    if step == "interests":
        return _interests_screen(learner)
    if step == "level":
        levels = (
            ("beginner", t.LEVEL_BEGINNER),
            ("know", t.LEVEL_KNOW),
            ("unsure", t.LEVEL_UNSURE),
        )
        return Screen(t.ONB_LEVEL, tuple((_button(text, "level", value),) for value, text in levels))
    if step == "declared":
        return _declared_screen(learner.declared_level, t)
    if step == "questions":
        text = "\n\n".join([t.ONB_QUESTIONS, "\n".join(_paces(t))])
        return Screen(text, (tuple(_button(_questions_label(n, t), "questions", n) for n in _QUESTIONS),))
    if step == "zone":
        return _zone_page(1, now, t)
    if step == "time":
        assert learner.zone is not None, "the time step comes after the zone step"
        clock = now.astimezone(ZoneInfo(learner.zone))
        shown = clock.strftime("%H:%M")
        rows = (
            (_button(t.TIME_YES.format(time=shown), "time", clock.strftime("%H%M")),),
            (_button(t.TIME_OTHER, "time", "grid"),),
        )
        return Screen(t.ONB_TIME.format(time=shown), rows)
    raise ValueError(f"the onboarding step {step!r} has no screen of its own")


def _interests_screen(learner: Learner) -> Screen:
    """The interests: the built-in ones two to a row with the games behind one button, then his own topic and Done,
    each picked one marked."""
    t = _texts(learner)
    parts = [t.ONB_INTERESTS]
    if learner.custom_interest is not None:
        parts.append(t.ONB_CUSTOM_LINE.format(custom=html.escape(learner.custom_interest)))
    custom = _interest_button(_picked(t.INTEREST_CUSTOM, learner.custom_interest is not None, t), _CUSTOM)
    done = _interest_button(t.ONB_INTERESTS_DONE, "done")
    return Screen("\n\n".join(parts), (*_pairs(_interest_buttons(learner, _interest_button)), (custom,), (done,)))


def _games_screen(learner: Learner) -> Screen:
    """The games of the start flow's interests, with Back to the interests."""
    return Screen(_texts(learner).ONB_GAMES, _games_rows(learner, _interest_button, _BACK))


def _interest_buttons(learner: Learner, button: Callable[[str, str], Button]) -> list[Button]:
    """The built-in interests of the interests screen in ``INTERESTS`` order, each picked one marked, with the games
    behind one button at the first game's place that counts the games picked. ``button`` makes a button of its text
    and value."""
    t = _texts(learner)
    labels, picked = _interest_labels(t), set(learner.interests)
    games = len(picked.intersection(GAMES))
    games_label = t.BUTTON_GAMES_PICKED.format(n=games) if games else t.BUTTON_GAMES
    return [
        button(games_label if name == _GAMES_BUTTON else _picked(labels[name], name in picked, t), name)
        for name in _FIRST_SCREEN
    ]


def _games_rows(learner: Learner, button: Callable[[str, str], Button], back: str) -> tuple[tuple[Button, ...], ...]:
    """The games two to a row, each picked one marked, then Back, whose value is ``back``. ``button`` makes a button
    of its text and value."""
    t = _texts(learner)
    labels, picked = _interest_labels(t), set(learner.interests)
    games = [button(_picked(labels[name], name in picked, t), name) for name in GAMES]
    return (*_pairs(games), (button(t.BUTTON_GAMES_BACK, back),))


def _pairs(buttons: Sequence[Button]) -> tuple[tuple[Button, ...], ...]:
    """``buttons`` two to a row."""
    return tuple(tuple(buttons[i : i + 2]) for i in range(0, len(buttons), 2))


def _zone_page(page: int, now: datetime, t: ModuleType) -> Screen:
    """Page 1 or 2 of the zones, two to a row, each showing its clock at ``now``, then the button to the other page."""
    zones = ZONES[(page - 1) * _ZONES_PER_PAGE : page * _ZONES_PER_PAGE]
    buttons = [_button(_zone_label(zone, now, t), "zone", zone) for zone in zones]
    other = _button(t.ZONE_MORE, "zone", "p2") if page == 1 else _button(t.ZONE_BACK, "zone", "p1")
    rows = tuple(tuple(buttons[i : i + 2]) for i in range(0, len(buttons), 2))
    return Screen(t.ONB_ZONE, (*rows, (other,)))


def _zone_label(zone: str, now: datetime, t: ModuleType) -> str:
    clock = now.astimezone(ZoneInfo(zone)).strftime("%H:%M")
    label: str = t.ZONE_BUTTON.format(time=clock, city=_cities(t)[zone])
    return label


def city(zone: str, t: ModuleType) -> str:
    """The city that names ``zone`` on its button, or the zone itself when it is none of the zones offered."""
    return _cities(t).get(zone, zone)


def _declared_screen(declared: Level | None, t: ModuleType) -> Screen:
    """The levels A1 to C1 to pick from; once he has named one, the test offered as a check of it."""
    if declared is None:
        return Screen(t.ONB_DECLARED, (tuple(_button(label, "declared", label) for label in _DECLARABLE),))
    rows = ((_button(t.CHECK_TAKE, "check", "1"),), (_button(t.CHECK_SKIP, "check", "0"),))
    return Screen(t.ONB_CHECK_OFFER.format(level=declared.label), rows)


def _picked(label: str, picked: bool, t: ModuleType) -> str:
    marked: str = t.ONB_PICKED.format(label=label)
    return marked if picked else label


def _questions_label(n: str, t: ModuleType) -> str:
    template = t.QUESTIONS_BUTTON_RECOMMENDED if n in _RECOMMENDED else t.QUESTIONS_BUTTON
    label: str = template.format(n=n)
    return label


def _button(text: str, key: str, value: str) -> Button:
    return Button(text, Onb(k=key, v=value).pack())


def _interest_button(text: str, value: str) -> Button:
    return _button(text, "interests", value)
