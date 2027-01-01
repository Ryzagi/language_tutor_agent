"""Onboarding (§7, in the order the founder set on 2026-12-08, with the language added on 2026-12-09): the greeting,
the language he learns (each one with live themes; the others are shown as coming soon), his interests and his level
by one of three paths, which gives him his notebook. There the start ends (``onboarding_step`` is done) and his first
questions come at once. The settings are asked after them (founder, 2026-12-29): how many questions a day, his daily
time and his time zone, one after another by ``setup_step``. Until he has told them the next question comes at the
moment he began, a day later, so one who leaves before the settings is still asked again.
A tap counts only while he is on its step, so a tap on a passed step, or one redelivered, is an old button. /start,
/today and the follow-up's button show his current step again; onboarding never creates a notebook when he has one.
A learner who was at a setting when they came before the first questions has it as his ``onboarding_step`` and goes
through them in that order.

One who starts in the phone app goes through the same steps (``coach.api.acts``): what it draws its own screens from
stands at the end of this module. It tells his time zone when he signs up, so his zone is not assumed.

The interests screen keeps the games behind one button, which switches the same message to the list of games and
back; the profile builds its interests screen from the same parts.

Every screen is in his interface language (``texts.of``), from the greeting on: a stranger whose Telegram is English
signs up into English. Telegram's code is not always the language he reads (a learner whose Telegram was in English
signed up with "ru", 2026-12-23), so the greeting carries a button that switches to the other language on the spot.
It is the one button of the start that counts at every step: a learner looked for it only after Start (2026-12-31).
Every engine call on his notebook assigns ``tx.nb`` and is logged under its own name."""

import html
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import replace
from datetime import datetime, time
from types import ModuleType
from zoneinfo import ZoneInfo

from coach.content.languages import ENGLISH, level_label
from coach.content.model import GAMES, GAMES_TOPIC, INTERESTS, Content
from coach.engine.levels import Level
from coach.engine.notebook import Notebook, ThemeState
from coach.engine.session import day_completed, new_notebook, set_questions
from coach.flow import daily, days, friends
from coach.flow import placement as placement_flow
from coach.flow.out import BLUE, GREEN, SETTING, Button, Edit, Out, Screen, Send, Toast
from coach.render import texts
from coach.render.callbacks import Onb
from coach.store import placement_runs
from coach.store.learners import Learner, LearnerTx

_LANGUAGES = (ENGLISH, "es", "de", "fr", "zh")  # the language screen's, by code: those taught stand first
# The greeting's button that switches the interface language has the language it names as its value. Until 2027-01-01
# it had this one, whichever it names: the handler reads the language from the button then, and where it cannot, this
# means the other language than his of the moment.
_OTHER_LANGUAGE = "lang"
_INTERFACE = frozenset({*texts.LANGS, _OTHER_LANGUAGE})
_CUSTOM = "custom"  # the interest of his own topic, listed after the built-in ones while he has one
_CUSTOM_LENGTH = 40  # the characters kept of his own topic
_WAITING_CUSTOM = "custom_interest"  # waiting_for while his own topic is asked for
# the value of the button that switches the interests screen to the games; where their names are hidden it picks them all
_GAMES_BUTTON = GAMES_TOPIC
_BACK = "back"  # the value of the games' button back to the interests screen, in the start flow
# the interests screen's items: the built-in interests with the games behind one button, at the first game's place
_FIRST_SCREEN: tuple[str, ...] = tuple(dict.fromkeys(_GAMES_BUTTON if name in GAMES else name for name in INTERESTS))
_COURSE_STEPS = frozenset({"interests", "level", "declared", "placement"})  # after the language, before his notebook
FIRST = "first"  # setup_step while his first questions are under way
SETTINGS = ("questions", "time", "zone")  # setup_step while he is asked one of the settings
_ASSUMED_ZONE = "Europe/Moscow"  # his zone until he or his phone tells it: most who start in Russian are near it
_ASSUMED_FROM, _ASSUMED_UNTIL = time(9), time(22)  # and the clock there between which his time is assumed
_LOWEST_DECLARED = Level.A1  # up to ``placement.highest``: the course's last level, never C2 (§7, §10)
_QUESTIONS = ("1", "3", "5", "10")
_NUMBER_SIGNS = {"1": "1️⃣", "3": "3️⃣", "5": "5️⃣", "10": "🔟"}  # on the buttons and before the paces
ZONES: tuple[str, ...] = (  # the zones the profile offers, by UTC offset, in page order
    "America/Los_Angeles",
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
    "Asia/Omsk",
    "Asia/Novosibirsk",
    "Asia/Irkutsk",
    "Asia/Yakutsk",
    "Asia/Vladivostok",
)
_ZONES_PER_PAGE = 10
# The start asks what time it is for him, on one page: one city for each clock, two where the clocks change on
# different days. The other cities of the same clock are left to the profile.
START_ZONES: tuple[str, ...] = (
    "America/Los_Angeles",
    "America/New_York",
    "Europe/London",
    "Europe/Berlin",
    "Europe/Riga",
    "Asia/Jerusalem",
    "Europe/Moscow",
    "Asia/Yerevan",
    "Asia/Yekaterinburg",
    "Asia/Omsk",
    "Asia/Novosibirsk",
    "Asia/Irkutsk",
    "Asia/Yakutsk",
    "Asia/Vladivostok",
)
_PAGES = {"p1": 1, "p2": 2}
_TIMES = frozenset(f"{h:02d}{m:02d}" for h in range(24) for m in range(60))  # HHMM
_GRID = tuple(f"{h:02d}{m:02d}" for h in range(24) for m in (0, 30))  # another time: the half hours
_GRID_PER_ROW = 6
_HOURS = tuple(f"{h:02d}00" for h in range(24))  # the start flow's grid: whole hours, the half ones are in the profile
_KEYS: dict[str, tuple[str, frozenset[str]]] = {  # an Onb key: the step it counts on and its values
    "greeting": ("greeting", frozenset({"go"})),  # its other button counts at any step (``_interface``)
    "language": ("language", frozenset(_LANGUAGES)),
    "interests": ("interests", frozenset({*INTERESTS, _CUSTOM, _GAMES_BUTTON, _BACK, "done"})),
    "level": ("level", frozenset({"beginner", "know", "unsure"})),
    "declared": ("declared", frozenset(level.label for level in Level if Level.A1 <= level <= Level.C1)),
    "check": ("declared", frozenset({"1", "0"})),
    "questions": ("questions", frozenset(_QUESTIONS)),
    "fast": ("questions", frozenset({"1", "0"})),
    "zone": ("zone", frozenset({*ZONES, *_PAGES})),
    "time": ("time", _TIMES | {"grid"}),
}


def _texts(learner: Learner) -> ModuleType:
    """His texts, in his interface language."""
    return texts.of(learner.language_code)


def _language_labels(t: ModuleType, taught: Collection[str]) -> dict[str, str]:
    """The language screen's buttons, by code: a language that is not ``taught`` yet says it is coming soon."""
    return {
        ENGLISH: t.BUTTON_LANGUAGE_EN,
        "es": t.BUTTON_TAUGHT_ES if "es" in taught else t.BUTTON_LANGUAGE_ES,
        "de": t.BUTTON_LANGUAGE_DE,
        "fr": t.BUTTON_LANGUAGE_FR,
        "zh": t.BUTTON_TAUGHT_ZH if "zh" in taught else t.BUTTON_LANGUAGE_ZH,
    }


def _taught(content: Content) -> tuple[str, ...]:
    """The languages of the screen with a course to learn, in its order: those with live themes, English always."""
    return tuple(code for code in _LANGUAGES if code == ENGLISH or code in content.taught)


def _declarable(content: Content) -> tuple[Level, ...]:
    """The levels he may name as his: from A1 to the highest his course places anyone at. A course that ends at A1
    has one, and one that ends at A0 none."""
    return tuple(level for level in Level if _LOWEST_DECLARED <= level <= placement_flow.highest(content))


def topic_offered(learner: Learner) -> bool:
    """Whether a topic of his own can be written for: only in English, which the nightly writer writes."""
    return learner.lang == ENGLISH


# The interests a pack has no sentences on yet, by language: none now. A test holds this to what the packs' files hold.
_PACK_UNWRITTEN: dict[str, frozenset[str]] = {}


def interests_offered(learner: Learner) -> tuple[str, ...]:
    """The built-in interests his course has sentences on, in ``INTERESTS`` order. One it has none on
    (``_PACK_UNWRITTEN``) would be a choice that changes nothing: the stock gives him general sentences in its place."""
    unwritten = _PACK_UNWRITTEN.get(learner.lang, frozenset())
    return tuple(name for name in INTERESTS if name not in unwritten)


def _cities(t: ModuleType) -> dict[str, str]:
    """The city each zone's button names."""
    return {
        "America/Los_Angeles": t.CITY_LOS_ANGELES,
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
        "Asia/Omsk": t.CITY_OMSK,
        "Asia/Novosibirsk": t.CITY_NOVOSIBIRSK,
        "Asia/Irkutsk": t.CITY_IRKUTSK,
        "Asia/Yakutsk": t.CITY_YAKUTSK,
        "Asia/Vladivostok": t.CITY_VLADIVOSTOK,
    }


def _interest_labels(t: ModuleType) -> dict[str, str]:
    """The label of each built-in interest, and of the games as one."""
    return {
        GAMES_TOPIC: t.INTEREST_GAMES,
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
    """The lines on how fast new themes come at each number of questions a day, under their title."""
    return [t.PACE_TITLE, t.PACE_1, t.PACE_3, t.PACE_5, t.PACE_10]


async def start(tx: LearnerTx, now: datetime, *, new: bool, payload: str | None = None) -> list[Out]:
    """For a ``new`` learner the greeting, logged as his signup with the way he came, which the ``payload`` of his
    /start tells (``friends.came_by``); otherwise, for /start, /today, a Next or Later during the setup or a switch of
    the interface language on the greeting, his current step again. A placement under way gets its resume menu, and
    once he is done he gets his open question again, or the next one."""
    step = tx.learner.onboarding_step
    if new:
        via, source = await friends.came_by(tx, payload), friends.source_in(payload)
        tx.event("signup", language_code=tx.learner.language_code, via=via, source=source)
    if step != "done":
        tx.update(onboarding_at=now)
    if course_gone(tx):
        return await language_again(tx, now)
    if step == "placement":
        return await placement_flow.resume(tx, now)
    if step == "done":
        return await daily.serve_next(tx, now, resend=True)
    return [Send(await _screen(tx, now))]


async def choose(tx: LearnerTx, now: datetime, key: str, value: str, *, message_id: int | None = None) -> list[Out]:
    """His tap on the button ``key``/``value`` in the message ``message_id``. A tap off his step, with a value the key
    does not list, or on the test offer before he named a level, is an old button and changes nothing; only the
    greeting's switch of the interface language counts at any step. A step change sends the new step's screen; a
    language coming soon is answered with a notice; that switch, an interest toggle, the switch between the interests
    and the games, a page of zones and the grid of times edit the tapped message. What his course cannot offer
    (``_offered``) is an old button too."""
    learner, t = tx.learner, _texts(tx.learner)
    if key == "greeting" and value in _INTERFACE:
        return await _interface(tx, value, message_id, now)
    step, values = _KEYS.get(key, ("", frozenset()))
    if step != _step(learner) or value not in values:
        return [Toast(t.TOAST_OLD_BUTTON)]
    if course_gone(tx):
        return await language_again(tx, now)
    if (key == "check" and learner.declared_level is None) or not await _offered(tx, key, value):
        return [Toast(t.TOAST_OLD_BUTTON)]
    if (key, value) == ("interests", "done") and not learner.interests:
        return [Toast(t.TOAST_PICK_INTEREST)]
    tx.update(onboarding_at=now)
    if (key, value) != ("interests", _CUSTOM):
        tx.update(waiting_for=None)
    if key == "greeting":
        return await _to_step(tx, "language", now)
    if key == "language":
        return await _language(tx, value, now)
    if key == "interests":
        return await _interest(tx, value, message_id, now)
    if key in ("questions", "fast", "zone", "time"):
        return await _schedule(tx, now, key, value, message_id)
    if (key, value) == ("level", "beginner"):
        return await begin_setup(tx, now, Level.A0, [t.ONB_RESULT_BEGINNER])
    if (key, value) == ("level", "know"):
        levels = _declarable(tx.content)
        if len(levels) > 1:
            return await _to_step(tx, "declared", now)
        _set_step(tx, "declared")  # one level to name: it is his without a screen of one button
        return await _declare(tx, now, levels[0])
    if key == "declared":
        return await _declare(tx, now, Level[value])
    if (key, value) in (("level", "unsure"), ("check", "1")):
        return await placement_flow.begin(tx, now)  # begin moves him to the placement step itself
    declared = placement_flow.declared_level(tx)  # check/0, refused above while he has named no level
    assert declared is not None
    return await begin_setup(
        tx, now, declared, [t.ONB_RESULT_DECLARED.format(level=level_label(tx.learner.lang, declared))]
    )


def course_gone(tx: LearnerTx) -> bool:
    """The language he picked has lost its last live theme while he is on a step that needs its course. Later he has a
    notebook, which waits for the language (``coach.flow.away``)."""
    return tx.course_away and tx.nb is None and tx.learner.onboarding_step in _COURSE_STEPS


async def language_again(tx: LearnerTx, now: datetime) -> list[Out]:
    """Back to the choice of a language, with why. What he said of his level and a test he began were of the course
    that is gone."""
    t = _texts(tx.learner)
    await placement_flow.forget(tx)
    tx.update(onboarding_at=now, waiting_for=None)
    told = t.ONB_COURSE_AWAY.format(language=texts.language_of(tx.learner.lang, t))
    return [Send(Screen(told)), *await _to_step(tx, "language", now)]


async def level_again(tx: LearnerTx, now: datetime) -> list[Out]:
    """Back to the choice of a way to his level, as one who has named none and begun no test."""
    await placement_flow.forget(tx)
    return await _to_step(tx, "level", now)


async def _offered(tx: LearnerTx, key: str, value: str) -> bool:
    """Whether his course can do what the button says: a topic of his own, a built-in one, a level named, a test."""
    if (key, value) == ("interests", _CUSTOM):
        return topic_offered(tx.learner)
    if key == "interests" and value in INTERESTS:
        return value in interests_offered(tx.learner)
    if (key, value) == ("level", "know"):
        return bool(_declarable(tx.content))
    if key == "declared":
        return Level[value] in _declarable(tx.content)
    if (key, value) in (("level", "unsure"), ("check", "1")):
        return await placement_flow.length(tx) > 0
    return True


async def _declare(tx: LearnerTx, now: datetime, level: Level) -> list[Out]:
    """``level`` named as his: the offer to check it by the test, or, in a course without one, the setup at once."""
    tx.update(declared_level=level)
    if await placement_flow.length(tx) == 0:
        return await begin_setup(
            tx, now, level, [_texts(tx.learner).ONB_RESULT_DECLARED.format(level=level_label(tx.learner.lang, level))]
        )
    return [Send(await _screen(tx, now))]


async def typed(tx: LearnerTx, now: datetime, text: str) -> list[Out]:
    """His own topic, typed after he tapped it, kept as ``keep_topic`` keeps it. On the interests step the interests
    screen comes again."""
    keep_topic(tx, text)
    tx.update(onboarding_at=now)
    if tx.learner.onboarding_step != "interests":
        return []
    return [Send(await _screen(tx, now))]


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
    """The end of the level step, by any of its paths, and of the start: his notebook at ``level``, with the
    placement's ``marks``, and the time his next question comes at until he tells his own, in his zone where the phone
    app has told it. Sends the ``result`` parts as one message, ending with the line that three questions come first
    and the settings after them, then his first theme's rule card and the first question."""
    if tx.nb is not None:
        raise RuntimeError("onboarding never replaces a notebook")
    left = await placement_runs.open_run(tx)
    if left is not None:  # begun before he took another way to his level: it would come back as his retake
        await placement_runs.drop(tx, left.id)
    marks = marks or {}
    tx.nb = new_notebook(level, tx.content.tmap, marks=marks)
    tx.call("new_notebook", level=int(level), marks={theme_id: state.value for theme_id, state in marks.items()})
    zone = tx.learner.zone or _ASSUMED_ZONE
    await days.reschedule(tx, _assumed_time(now, zone), zone, now)
    tx.update(onboarding_at=now, setup_step=FIRST)
    _set_step(tx, "done")
    begin = _texts(tx.learner).ONB_FIRST_QUESTIONS
    return [Send(Screen("\n\n".join([*result, begin]))), *await daily.serve_next(tx, now, resend=True)]


def _assumed_time(now: datetime, zone: str) -> time:
    """The daily time of one who has not told his own: the clock he began at in ``zone``, so that his next question
    comes a day later, when he is likely to be there; one who began at night is asked in the morning or late in the
    evening."""
    local = now.astimezone(ZoneInfo(zone)).time().replace(second=0, microsecond=0)
    return min(max(local, _ASSUMED_FROM), _ASSUMED_UNTIL)


async def ask_settings(tx: LearnerTx, now: datetime) -> list[Send]:
    """The setting he is asked now: the first of them once his first questions are done, else the one he stopped at."""
    if tx.learner.setup_step == FIRST:
        _set_step(tx, SETTINGS[0])
    return [Send(await _screen(tx, now), about=SETTING)]


async def end_settings(tx: LearnerTx, now: datetime, local: time, zone: str) -> None:
    """The settings asked after his first questions are told: from now on his days begin at ``local`` in ``zone``."""
    await days.reschedule(tx, local, zone, now, anew=True)
    tx.update(onboarding_at=now, setup_step=None)
    tx.event("onboarding_step", step="settings")


def all_set(tx: LearnerTx, local: time) -> Send:
    """The closing message of the settings: his question comes at ``local``."""
    return Send(Screen(_texts(tx.learner).ONB_DONE.format(time=local.strftime("%H:%M"))))


async def _schedule(tx: LearnerTx, now: datetime, key: str, value: str, message_id: int | None) -> list[Out]:
    """A tap on the setup's three steps: how many questions a day (1 first offers the fast start), when to send them, and
    what time it is for him now, which gives his zone. After the last one the closing message comes and, when his day's
    questions are done, the day card that waited for his time. One whose settings come before his first questions gets
    those next. Until 2026-12-27 the zone came before the time: such a learner who has given only one of the two is
    asked the other."""
    t = _texts(tx.learner)
    if (key, value) == ("questions", "1"):
        rows = ((_button(t.FAST_YES, "fast", "1"),), (_button(t.FAST_NO, "fast", "0"),))
        return [Send(Screen(t.ONB_FAST_START, rows))]
    if key in ("questions", "fast"):
        n, fast_start = (1, value == "1") if key == "fast" else (int(value), False)
        tx.nb = set_questions(_nb(tx), n, fast_start=fast_start)
        tx.call("set_questions", n=n, fast_start=fast_start)
        return await _to_step(tx, "time", now)
    if key == "zone" and value in _PAGES:  # a button of the two pages there were
        return [_in_place(_zone_screen(now, t), message_id)]
    if value == "grid":
        buttons = [_button(f"{hhmm[:2]}:{hhmm[2:]}", "time", hhmm) for hhmm in _HOURS]
        grid = tuple(tuple(buttons[i : i + _GRID_PER_ROW]) for i in range(0, len(buttons), _GRID_PER_ROW))
        return [_in_place(Screen(t.ONB_TIME_GRID, grid), message_id)]
    if key == "zone":
        tx.update(zone=value)
    else:
        tx.update(local_time=time(int(value[:2]), int(value[2:])))
    zone, local, after_questions = tx.learner.zone, tx.learner.local_time, tx.learner.onboarding_step == "done"
    if local is None:
        return await _to_step(tx, "time", now)
    if zone is None or (after_questions and key == "time"):  # the zone he has then is the one assumed
        return await _to_step(tx, "zone", now)
    if not after_questions:
        await days.reschedule(tx, local, zone, now, anew=True)
        _set_step(tx, "done")
        return [all_set(tx, local), *await daily.serve_next(tx, now, resend=True)]  # an open question comes again
    await end_settings(tx, now, local, zone)
    return [all_set(tx, local), *await daily.waiting_card(tx)]


def _nb(tx: LearnerTx) -> Notebook:
    assert tx.nb is not None, "the setup's steps come after the level step, which gives him his notebook"
    return tx.nb


def _step(learner: Learner) -> str | None:
    """The step whose taps count: of the start, or past it of the settings, where None is none."""
    return learner.setup_step if learner.onboarding_step == "done" else learner.onboarding_step


def _set_step(tx: LearnerTx, step: str) -> None:
    """Move him on to ``step``, of the start or, once he is past it, of the settings, logged."""
    if tx.learner.onboarding_step == "done":
        tx.update(setup_step=step)
    else:
        tx.update(onboarding_step=step)
    tx.event("onboarding_step", step=step)


async def _to_step(tx: LearnerTx, step: str, now: datetime) -> list[Out]:
    """Move him on to ``step``, logged, and send its screen."""
    _set_step(tx, step)
    return [Send(await _screen(tx, now))]


def _in_place(screen: Screen, message_id: int | None) -> Out:
    """``screen`` edited into the tapped message, or sent when that message is out of reach."""
    return Send(screen) if message_id is None else Edit(message_id, screen)


def _other_interface(learner: Learner) -> str:
    """The interface language that is not his."""
    return next(code for code in texts.LANGS if code != texts.lang(learner.language_code))


async def _interface(tx: LearnerTx, value: str, message_id: int | None, now: datetime) -> list[Out]:
    """The greeting's other button: the interface language it names is stored as his, logged as the menu's switch is,
    and the greeting itself turns into that language. Past the greeting it turns without Start, a toast says so, and
    the screen he is at, which stands below in the language he left, comes again; a question under way stays, and what
    follows it is in the new language. A tap for the language he has already only tells him so."""
    chosen = _other_interface(tx.learner) if value == _OTHER_LANGUAGE else value
    switched = chosen != texts.lang(tx.learner.language_code)
    if switched:
        tx.update(language_code=chosen)
        tx.event("interface_language", lang=chosen)
    if tx.learner.onboarding_step != "done":
        tx.update(onboarding_at=now)  # he is at it: the reminder of an unfinished start counts from now
    greeting = _in_place(_greeting_screen(tx), message_id)
    if tx.learner.onboarding_step == "greeting":
        return [greeting]
    told = Toast(_texts(tx.learner).TOAST_UI_LANG_SET)
    return [greeting, told, *(await _step_again(tx, now) if switched else [])]


async def _step_again(tx: LearnerTx, now: datetime) -> list[Out]:
    """The screen he is at, sent again: of the start, or, once his first questions are done, the setting he is asked in
    place of his first day card. Nothing while a test or a question is under way, nor for a setting he has left since:
    that one the day's end asks again (``daily.day_end``)."""
    step = _step(tx.learner)
    if step in (None, "placement"):
        return []
    if tx.learner.onboarding_step != "done":
        return await start(tx, now, new=False)
    nb = _nb(tx)
    asked = day_completed(nb) and tx.learner.day_card_day == 0
    if not asked or nb.today.open is not None or await placement_runs.open_run(tx) is not None:
        return []
    return [*await ask_settings(tx, now)]


async def _language(tx: LearnerTx, value: str, now: datetime) -> list[Out]:
    """A tap on the language screen: a language with a course is stored, with its map from here on, and moves him on to
    the interests; a language coming soon is logged with its code and answered with a notice, and the screen stays as
    it is."""
    taught, t = _taught(tx.content), _texts(tx.learner)
    if value not in taught:
        tx.event("language_wanted", lang=value)
        return [Toast(t.TOAST_LANGUAGE_SOON.format(languages=texts.languages(taught, t)))]
    tx.update(lang=value)
    tx.content = tx.content.of(value)
    return await _to_step(tx, "interests", now)


async def _interest(tx: LearnerTx, value: str, message_id: int | None, now: datetime) -> list[Out]:
    """A tap on the interests screen or the games: Done moves on, his own topic is asked for, the games button and
    Back switch the tapped message between the two lists (``_switches``), and any other interest is picked or unpicked in
    the list it sits in."""
    if value == "done":
        return await _to_step(tx, "level", now)
    if value == _CUSTOM:
        tx.update(waiting_for=_WAITING_CUSTOM)
        return [Send(Screen(_texts(tx.learner).ONB_CUSTOM_PROMPT))]
    if value != _BACK and not _switches(tx, value):
        tx.update(interests=_toggled(tx.learner, value))
    return [_in_place(_games_screen(tx.learner) if _of_games(tx, value) else _interests_screen(tx), message_id)]


def _switches(tx: LearnerTx, value: str) -> bool:
    """This button of the interests shows the games. Where their names are hidden there is no list of them to show, and
    it picks the one topic they are."""
    return value == _GAMES_BUTTON and not tx.names_hidden


def _of_games(tx: LearnerTx, value: str) -> bool:
    """After a tap on this button he sees the list of the games."""
    return _switches(tx, value) or value in GAMES and not tx.names_hidden


def _toggled(learner: Learner, value: str) -> tuple[str, ...]:
    """His interests with ``value`` picked or unpicked; the games as one topic are all of them, or none."""
    picked = set(learner.interests)
    if value == GAMES_TOPIC:
        return _ordered(picked.difference(GAMES) if picked.intersection(GAMES) else picked.union(GAMES))
    return _ordered(picked ^ {value})


def _ordered(picked: set[str]) -> tuple[str, ...]:
    """The interests ``picked`` in ``INTERESTS`` order, his own topic last."""
    return tuple(name for name in (*INTERESTS, _CUSTOM) if name in picked)


async def _screen(tx: LearnerTx, now: datetime) -> Screen:
    """The screen of his current onboarding step; the zones show their clocks at ``now``."""
    learner, t = tx.learner, _texts(tx.learner)
    step, taught = _step(learner), _taught(tx.content)
    if step == "greeting":
        return _greeting_screen(tx)
    if step == "language":
        buttons = {code: _button(label, "language", code) for code, label in _language_labels(t, taught).items()}
        soon = [buttons[code] for code in _LANGUAGES if code not in taught]
        return Screen(t.ONB_LANGUAGE, (*((buttons[code],) for code in taught), *_pairs(soon)))
    if step == "interests":
        return _interests_screen(tx)
    if step == "level":
        return await _level_screen(tx)
    if step == "declared":
        return await _declared_screen(tx)
    if step == "questions":
        parts = [t.ONB_QUESTIONS, "\n".join(_paces(t))]
        if learner.onboarding_step == "done":  # after his first questions, or again on a later day
            parts.insert(0, t.SETTINGS_FIRST if _nb(tx).day == 1 else t.SETTINGS_AGAIN)
        return Screen("\n\n".join(parts), (tuple(_button(_NUMBER_SIGNS[n], "questions", n) for n in _QUESTIONS),))
    if step == "zone":
        return _zone_screen(now, t)
    if step == "time":
        offered = (
            ("0900", t.TIME_MORNING),
            ("1300", t.TIME_AFTERNOON),
            ("1900", t.TIME_EVENING),
            ("2200", t.TIME_NIGHT),
        )
        times = [_button(label.format(time=f"{hhmm[:2]}:{hhmm[2:]}"), "time", hhmm) for hhmm, label in offered]
        return Screen(t.ONB_TIME, (*_pairs(times), (_button(t.TIME_OTHER, "time", "grid"),)))
    raise ValueError(f"the onboarding step {step!r} has no screen of its own")


def _greeting_screen(tx: LearnerTx) -> Screen:
    """The greeting, with Start while he is at it, and the switch to the other interface language."""
    t = _texts(tx.learner)
    greeting = t.ONB_GREETING if _taught(tx.content) == (ENGLISH,) else t.ONB_GREETING_LANGUAGES
    go = ((_button(t.ONB_GO, "greeting", "go", BLUE),),) if tx.learner.onboarding_step == "greeting" else ()
    return Screen(greeting, (*go, (_button(t.BUTTON_OTHER_LANGUAGE, "greeting", _other_interface(tx.learner)),)))


def _interests_screen(tx: LearnerTx) -> Screen:
    """The interests: the built-in ones two to a row with the games behind one button, then his own topic and Done,
    each picked one marked."""
    learner = tx.learner
    t = _texts(learner)
    parts = [t.ONB_INTERESTS]
    if learner.custom_interest is not None:
        parts.append(t.ONB_CUSTOM_LINE.format(custom=html.escape(learner.custom_interest)))
    done = _button(t.ONB_INTERESTS_DONE, "interests", "done", BLUE)
    rows = (*_pairs(_interest_buttons(tx, _interest_button)), *_topic_row(learner, _interest_button), (done,))
    return Screen("\n\n".join(parts), rows)


def _topic_row(learner: Learner, button: Callable[[str, str], Button]) -> list[tuple[Button, ...]]:
    """The row of his own topic, green and marked once he has one; none in a course no topic is written for."""
    if not topic_offered(learner):
        return []
    t = _texts(learner)
    topic = button(_picked(t.INTEREST_CUSTOM, learner.custom_interest is not None, t), _CUSTOM)
    return [(replace(topic, colour=GREEN),)]


def _games_screen(learner: Learner) -> Screen:
    """The games of the start flow's interests, with Back to the interests."""
    return Screen(_texts(learner).ONB_GAMES, _games_rows(learner, _interest_button, _BACK))


def _interest_buttons(tx: LearnerTx, button: Callable[[str, str], Button]) -> list[Button]:
    """The built-in interests his course offers (``interests_offered``) in ``INTERESTS`` order, each picked one
    marked, with the games behind one button at the first game's place that counts the games picked, or as one topic
    where their names are hidden. ``button`` makes a button of its text and value."""
    t = _texts(tx.learner)
    labels, picked = _interest_labels(t), tx.topics
    games = len(set(picked).intersection(GAMES))
    games_label = t.BUTTON_GAMES_PICKED.format(n=games) if games else t.BUTTON_GAMES
    offered = {_GAMES_BUTTON, *interests_offered(tx.learner)}
    return [
        button(games_label if _switches(tx, name) else _picked(labels[name], name in picked, t), name)
        for name in _FIRST_SCREEN
        if name in offered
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


def _zone_screen(now: datetime, t: ModuleType) -> Screen:
    """The clocks he picks his own from, two to a row, each as it stands at ``now``."""
    return Screen(t.ONB_ZONE, _pairs([_button(_zone_label(zone, now, t), "zone", zone) for zone in START_ZONES]))


def _zone_label(zone: str, now: datetime, t: ModuleType) -> str:
    clock = now.astimezone(ZoneInfo(zone)).strftime("%H:%M")
    label: str = t.ZONE_BUTTON.format(time=clock, city=_cities(t)[zone])
    return label


def city(zone: str, t: ModuleType) -> str:
    """The city that names ``zone`` on its button, or the zone itself when it is none of the zones offered."""
    return _cities(t).get(zone, zone)


async def _level_screen(tx: LearnerTx) -> Screen:
    """The three ways to a level: from zero, a level he names, among those of his course, and the test. A course
    without a level above A0 or without a test leaves out that way."""
    t = _texts(tx.learner)
    rows = [(_button(t.LEVEL_BEGINNER, "level", "beginner"),)]
    levels = [level_label(tx.learner.lang, level) for level in _declarable(tx.content)]
    if levels:
        named = levels[0] if len(levels) == 1 else t.LEVELS_RANGE.format(first=levels[0], last=levels[-1])
        rows.append((_button(t.LEVEL_KNOW.format(levels=named), "level", "know"),))
    if await placement_flow.length(tx) > 0:
        rows.append((_button(t.LEVEL_UNSURE, "level", "unsure"),))
    return Screen(t.ONB_LEVEL.format(language=texts.language_of(tx.learner.lang, t)), tuple(rows))


async def _declared_screen(tx: LearnerTx) -> Screen:
    """The levels of his course to pick from, A1 to C1; once he has named one, the test offered as a check of it."""
    declared, t = placement_flow.declared_level(tx), _texts(tx.learner)
    if declared is None:
        levels = _declarable(tx.content)
        named = tuple(_button(level_label(tx.learner.lang, level), "declared", level.label) for level in levels)
        return Screen(t.ONB_DECLARED, (named,))
    rows = ((_button(t.CHECK_TAKE, "check", "1"),), (_button(t.CHECK_SKIP, "check", "0"),))
    asked = texts.questions(await placement_flow.length(tx), t)
    return Screen(t.ONB_CHECK_OFFER.format(level=level_label(tx.learner.lang, declared), questions=asked), rows)


def _picked(label: str, picked: bool, t: ModuleType) -> str:
    marked: str = t.ONB_PICKED.format(label=label)
    return marked if picked else label


def _button(text: str, key: str, value: str, colour: str | None = None) -> Button:
    return Button(text, Onb(k=key, v=value).pack(), colour=colour)


def _interest_button(text: str, value: str) -> Button:
    return _button(text, "interests", value)


# What the phone app draws its own start from (``coach.api``), and its way through steps it may take again.

_SOON = " · "  # what parts a language's name from the word that says it is coming soon, on its button


def languages_offered(tx: LearnerTx) -> tuple[tuple[str, str, bool], ...]:
    """Every language of the screen in its order: its code, its name, and whether it is taught."""
    taught = _taught(tx.content)
    labels = _language_labels(_texts(tx.learner), taught)
    return tuple((code, labels[code].partition(_SOON)[0], code in taught) for code in _LANGUAGES)


def interests_named(tx: LearnerTx) -> dict[str, str]:
    """The built-in interests his course offers as he sees them here (``LearnerTx.topic``), in ``INTERESTS`` order, each
    with its label."""
    labels = _interest_labels(_texts(tx.learner))
    return {topic: labels[topic] for topic in map(tx.topic, interests_offered(tx.learner))}


def picked_interests(tx: LearnerTx, picked: Collection[str]) -> tuple[str, ...]:
    """``picked`` as his interests are kept: in ``INTERESTS`` order, then the topic of his own that he told the bot, if
    any, which the app neither shows nor asks for. The games as one topic stay the ones he had, or are all of them."""
    kept = set(tx.learner.interests)
    games = (kept.intersection(GAMES) or GAMES) if GAMES_TOPIC in picked else ()
    return _ordered({*picked, *games, *kept.intersection({_CUSTOM})})


def levels_offered(tx: LearnerTx) -> tuple[Level, ...]:
    """The levels he may name as his."""
    return _declarable(tx.content)


def signed_up_in_app(tx: LearnerTx, now: datetime) -> None:
    """A new learner of the phone app: his signup, and the step he starts at. The app greets him itself."""
    tx.event("signup", language_code=tx.learner.language_code, via="app", source=None)
    tx.update(onboarding_at=now)
    _set_step(tx, "language")


async def past_the_start(tx: LearnerTx, now: datetime) -> None:
    """One who was at a setting when they came before the first questions, on his way into the phone app: he is through
    the start, and is asked the settings as everyone is now. The bot goes on with him from there too."""
    step = tx.learner.onboarding_step
    if tx.nb is None or step not in SETTINGS:
        return
    zone = tx.learner.zone or _ASSUMED_ZONE
    await days.reschedule(tx, tx.learner.local_time or _assumed_time(now, zone), zone, now)
    _set_step(tx, "done")
    tx.update(setup_step=step)
