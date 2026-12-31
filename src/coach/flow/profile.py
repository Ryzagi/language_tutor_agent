"""The profile (§17): his interests, questions a day, daily time and zone, his level set by hand or a retake of the
test, the language he learns (``flow.courses``), the language of explanations, repeat or drop per finished theme, the end of a pause, and deleting his data
(Task 31). It offers no pause: that comes only from the three-missed-days notice, whose choices are here too, with his
answer to the English explanations offer (§14).

A screen of the profile itself is edited into the tapped message when there is one; a confirmation is a new message.
A tap with a key or value the profile does not list, one that would change nothing, or one the engine refuses is an
old button and changes nothing. Every engine call on his notebook assigns ``tx.nb`` and is logged under its own name.
The labels and layouts it shares with onboarding come from there. Every text, theme titles too, is in his interface
language (``texts.of``)."""

import html
from datetime import UTC, datetime, time, timedelta
from types import ModuleType
from zoneinfo import ZoneInfo

from coach.content.languages import ENGLISH, level_label
from coach.content.model import GAMES
from coach.engine.levels import Level
from coach.engine.notebook import Notebook, ThemeState, progress_of
from coach.engine.plan import effective_questions
from coach.engine.rules import RULES
from coach.engine.session import (
    can_set_level,
    set_level,
    set_paused,
    set_questions,
    set_repeat,
    setting_starts_today,
    start_setting_today,
)
from coach.flow import away, courses, daily, days, weekly
from coach.flow import placement as placement_flow
from coach.flow.onboarding import (
    _CUSTOM,
    _GAMES_BUTTON,
    _GRID,
    _GRID_PER_ROW,
    _NUMBER_SIGNS,
    _PAGES,
    _QUESTIONS,
    _TIMES,
    _WAITING_CUSTOM,
    _ZONES_PER_PAGE,
    ZONES,
    _games_rows,
    _in_place,
    _interest_buttons,
    _interest_labels,
    _ordered,
    _paces,
    _pairs,
    _texts,
    _topic_row,
    _zone_label,
    city,
    interests_offered,
    keep_topic,
    topic_offered,
)
from coach.flow.out import BLUE, Button, Out, Screen, Send, Toast
from coach.render import texts
from coach.render.callbacks import Misc, Prof
from coach.store import placement_runs
from coach.store.learners import Learner, LearnerTx

_MENU = "menu"  # the value that opens a setting's screen
_WEEKLY = "week"  # the weekly note's switch: "1" turns it on, "0" off
_SOUND = "sound"  # the same for the recordings
_SETTABLE = {level.label: level for level in Level if level <= Level.C1}  # the levels a tap may name
_OF_COURSE = frozenset({"q", "lvl", "retake", "fin"})  # the settings that need the map of his course
_EXPLAIN_LANGS = ("ru", "en")  # the languages of the explanations
_MISSED = {"pause": ("pause", "1"), "time": ("time", _MENU), "fewer": ("q", _MENU)}  # the notice's choice: its tap


def _nb(tx: LearnerTx) -> Notebook:
    assert tx.nb is not None, "only a learner past onboarding has a profile"
    return tx.nb


def _old(tx: LearnerTx) -> list[Out]:
    return [Toast(_texts(tx.learner).TOAST_OLD_BUTTON)]


def _explain_lang_names(t: ModuleType) -> dict[str, str]:
    """The name of each language of the explanations."""
    return {"ru": t.PROFILE_LANG_RU, "en": t.PROFILE_LANG_EN}


async def show(tx: LearnerTx) -> list[Out]:
    """/profile: his settings, a line while a number of questions is pending or he is paused, and a button per item."""
    return [Send(_profile_screen(tx))]


async def choose(tx: LearnerTx, now: datetime, key: str, value: str, *, message_id: int | None = None) -> list[Out]:
    """His tap on the profile button ``key``/``value`` in the message ``message_id``. Any tap but his own topic's stops
    waiting for the topic he was asked for, as in onboarding."""
    if (key, value) != ("int", _CUSTOM):
        tx.update(waiting_for=None)
    if (key, value) == ("menu", "1"):
        return [_in_place(_profile_screen(tx), message_id)]
    if key in _OF_COURSE and tx.course_away:
        return away.told(tx)
    if key == "int":
        return _interest(tx, value, message_id)
    if key == "q":
        return _questions(tx, value, message_id)
    if key in ("time", "tz"):
        return await _schedule(tx, now, key, value, message_id)
    if key == "lvl":
        return await _level(tx, value, message_id)
    if (key, value) == ("retake", "1"):
        return await _retake(tx, now)
    if key == courses.KEY:
        return await courses.choose(tx, now, value, message_id)
    if key == "lang":
        return _lang(tx, value, message_id)
    if (key, value) == ("fin", _MENU):
        return [_in_place(_finished_screen(tx), message_id)]
    if key == _WEEKLY and value in ("1", "0"):
        toast = weekly.switch(tx, value == "1")
        return [_in_place(_profile_screen(tx), message_id), Toast(toast)]
    if key == _SOUND and value in ("1", "0"):
        tx.update(sound=value == "1")
        t = _texts(tx.learner)
        return [
            _in_place(_profile_screen(tx), message_id),
            Toast(t.TOAST_SOUND_ON if value == "1" else t.TOAST_SOUND_OFF),
        ]
    if key in ("rep", "drop"):
        return _repeat(tx, value, key == "rep")
    if key == "pause" and value in ("1", "0"):
        return await _pause(tx, now, value == "1")
    return _old(tx)


async def typed(tx: LearnerTx, now: datetime, text: str) -> list[Out]:
    """His own topic, typed after he tapped it on the interests screen: kept as onboarding keeps it, in place of the
    one before, and the interests screen comes again."""
    keep_topic(tx, text)
    return [Send(_interests_screen(tx.learner))]


async def missed_choice(tx: LearnerTx, now: datetime, choice: str) -> list[Out]:
    """His choice on the three-missed-days notice: a pause, the time screen or the questions-a-day screen."""
    tap = _MISSED.get(choice)
    if tap is None:
        return _old(tx)
    return await choose(tx, now, *tap)


async def english_offer(tx: LearnerTx, now: datetime, accept: bool) -> list[Out]:
    """His answer to the English explanations offer: switched when he ``accept``s, else they stay in Russian."""
    t = _texts(tx.learner)
    if not accept:
        return [Toast(t.ENGLISH_TOAST_NO)]
    tx.update(explain_lang="en")
    return [Send(Screen(t.ENGLISH_ON))]


def _interest(tx: LearnerTx, value: str, message_id: int | None) -> list[Out]:
    """The interests screen or the games, his own topic asked for as onboarding asks for it, or one interest switched
    on or off in the list it sits in; the last one stays."""
    t = _texts(tx.learner)
    if value == _CUSTOM and not topic_offered(tx.learner):
        return _old(tx)
    if value == _CUSTOM:  # asked with a way back: that tap, as any other of his, stops waiting for the topic
        tx.update(waiting_for=_WAITING_CUSTOM)
        back = _button(t.BUTTON_TOPIC_BACK, "int", _MENU)
        return [Send(Screen(t.ONB_CUSTOM_PROMPT, rows=((back,),)))]
    if value not in (_MENU, _GAMES_BUTTON):
        if value not in interests_offered(tx.learner):
            return _old(tx)
        picked = set(tx.learner.interests) ^ {value}
        if not picked:
            return [Toast(t.PROFILE_TOAST_ONE_INTEREST)]
        tx.update(interests=_ordered(picked))
    games = value == _GAMES_BUTTON or value in GAMES
    return [_in_place(_games_screen(tx.learner) if games else _interests_screen(tx.learner), message_id)]


def _questions(tx: LearnerTx, value: str, message_id: int | None) -> list[Out]:
    """The questions-a-day screen, or a number chosen. The number is in force today already when today's set has not
    begun (``setting_starts_today``), else from his next day; the screen and the confirmation say which, and name the
    day and the time his next day opens: "from tomorrow" was read as the calendar's, while a number chosen in the
    morning is in force that same evening (founder, 2026-12-24)."""
    t = _texts(tx.learner)
    if value == _MENU:
        head = (
            t.PROFILE_QUESTIONS_TODAY if setting_starts_today(_nb(tx)) else t.PROFILE_QUESTIONS.format(when=_when(tx))
        )
        text = "\n\n".join([head, "\n".join(_paces(t))])
        row = tuple(_button(_NUMBER_SIGNS[n], "q", n) for n in _QUESTIONS)
        return [_in_place(_sub_screen(text, [row], t), message_id)]
    if value not in _QUESTIONS:
        return _old(tx)
    n = int(value)
    pending = set_questions(_nb(tx), n)
    tx.nb = pending
    tx.call("set_questions", n=n, fast_start=False)
    tx.nb = start_setting_today(pending, tx.content.tmap)
    if tx.nb is pending:
        return [Send(Screen(t.PROFILE_QUESTIONS_SET.format(n=n, when=_when(tx))))]
    tx.call("start_setting_today")
    return [Send(Screen(t.PROFILE_QUESTIONS_SET_TODAY.format(n=n)))]


def _when(tx: LearnerTx) -> str:
    """When his next day opens, on his own clock: today or tomorrow by his calendar and the time, or the date and the
    time when it is further off."""
    boundary, zone, t = tx.learner.next_boundary_at, tx.learner.zone, _texts(tx.learner)
    assert boundary is not None and zone is not None, "a learner past onboarding has a boundary and a zone"
    opens, today = boundary.astimezone(ZoneInfo(zone)), tx.now.astimezone(ZoneInfo(zone)).date()
    at = opens.strftime("%H:%M")
    ahead = (opens.date() - today).days
    if ahead <= 0:
        return str(t.WHEN_TODAY.format(time=at))
    if ahead == 1:
        return str(t.WHEN_TOMORROW.format(time=at))
    return str(t.WHEN_LATER.format(date=opens.strftime("%d.%m"), time=at))


async def _schedule(tx: LearnerTx, now: datetime, key: str, value: str, message_id: int | None) -> list[Out]:
    """The time grid or a page of zones, or a new time or zone; the boundary already scheduled stays."""
    learner, t = tx.learner, _texts(tx.learner)
    assert learner.local_time is not None and learner.zone is not None, "a learner past onboarding has both"
    if (key, value) == ("time", _MENU):
        buttons = [_button(f"{hhmm[:2]}:{hhmm[2:]}", "time", hhmm) for hhmm in _GRID]
        rows = [tuple(buttons[i : i + _GRID_PER_ROW]) for i in range(0, len(buttons), _GRID_PER_ROW)]
        text = t.PROFILE_TIME.format(time=learner.local_time.strftime("%H:%M"))
        return [_in_place(_sub_screen(text, rows, t), message_id)]
    if key == "tz" and value in _PAGES:
        return [_in_place(_zone_page(_PAGES[value], now, t), message_id)]
    if key == "time" and value in _TIMES:
        await days.reschedule(tx, time(int(value[:2]), int(value[2:])), learner.zone, now)
    elif key == "tz" and value in ZONES:
        await days.reschedule(tx, learner.local_time, value, now)
    else:
        return _old(tx)
    boundary, zone, local = tx.learner.next_boundary_at, tx.learner.zone, tx.learner.local_time
    assert boundary is not None and zone is not None and local is not None, "reschedule keeps or sets all three"
    shown = boundary.astimezone(ZoneInfo(zone)).strftime("%H:%M")
    return [Send(Screen(t.PROFILE_TIME_SET.format(next=shown, new=local.strftime("%H:%M"))))]


def level_buttons(tx: LearnerTx) -> tuple[Button, ...]:
    """A button for each level he may set by hand now."""
    nb, tmap, lang = _nb(tx), tx.content.tmap, tx.learner.lang
    settable = [level for level in _SETTABLE.values() if can_set_level(nb, tmap, level)]
    return tuple(_button(level_label(lang, level), "lvl", _of_course(lang) + level.label) for level in settable)


def _of_course(lang: str) -> str:
    """What opens the value of a level button of ``lang``: one of another language left in the chat never moves the
    level of the one he learns. Nothing for English, whose buttons are older than the other courses."""
    return "" if lang == ENGLISH else f"{lang}-"


async def _level(tx: LearnerTx, value: str, message_id: int | None) -> list[Out]:
    """The levels he may set by hand, or one of them set at once."""
    nb, tmap, t = _nb(tx), tx.content.tmap, _texts(tx.learner)
    if value == _MENU:
        parts = [t.PROFILE_LEVEL.format(level=level_label(tx.learner.lang, nb.level))]
        row = level_buttons(tx)
        if not row:
            parts.append(t.PROFILE_NO_LEVELS)
        return [_in_place(_sub_screen("\n\n".join(parts), [row] if row else [], t), message_id)]
    of_course = _of_course(tx.learner.lang)
    level = _SETTABLE.get(value.removeprefix(of_course)) if value.startswith(of_course) else None
    if level is None or not can_set_level(nb, tmap, level):
        return _old(tx)
    new, effects = set_level(nb, tmap, level)
    if new is nb:
        return _old(tx)
    tx.nb = new
    tx.call("set_level", level=int(level))
    tx.event("level_changed", old=int(nb.level), new=int(level), cause="set_level")
    return await daily.present_effects(tx, effects, cause="set_level")


async def _retake(tx: LearnerTx, now: datetime) -> list[Out]:
    """A retake of the placement test: a run left open is resumed; else a new one, once per ``retake_every_days``.
    A course without placement questions has none to take."""
    if await placement_flow.length(tx) == 0:
        return [Send(Screen(_texts(tx.learner).PROFILE_NO_TEST))]
    if await placement_runs.open_run(tx) is None:
        last, zone = tx.learner.last_placement_at, tx.learner.zone
        assert zone is not None, "a learner past onboarding has a zone"
        # in UTC: the database hands back its session's zone, where adding days would follow its clock changes
        opens = None if last is None else last.astimezone(UTC) + timedelta(days=RULES.retake_every_days)
        if opens is not None and now < opens:
            date = texts.day(opens.astimezone(ZoneInfo(zone)).date(), tx.learner.language_code)
            return [Send(Screen(_texts(tx.learner).PROFILE_RETAKE_WAIT.format(date=date)))]
        tx.update(last_placement_at=now)
    return await placement_flow.begin(tx, now, kind="retake")


def _lang(tx: LearnerTx, value: str, message_id: int | None) -> list[Out]:
    """The language screen, or the language of explanations set."""
    t = _texts(tx.learner)
    if value == _MENU:
        names = _explain_lang_names(t)
        row = tuple(_button(names[lang], "lang", lang) for lang in _EXPLAIN_LANGS)
        return [_in_place(_sub_screen(t.PROFILE_LANG, [row], t), message_id)]
    if value not in _EXPLAIN_LANGS:
        return _old(tx)
    tx.update(explain_lang=value)
    return [Toast(t.PROFILE_TOAST_LANG_SET)]


def _repeat(tx: LearnerTx, theme_id: str, repeat: bool) -> list[Out]:
    """Repeat (``repeat``) or Drop on the finished theme ``theme_id``, whether or not he answered its pass message."""
    nb, t = _nb(tx), _texts(tx.learner)
    if theme_id not in nb.progress:  # a theme the map has lost
        return _old(tx)
    new = set_repeat(nb, theme_id, repeat)
    if new is nb:
        return _old(tx)
    tx.nb = new
    tx.call("set_repeat", theme_id=theme_id, repeat=repeat)
    tx.event("pass_choice", theme_id=theme_id, repeat=repeat)
    return [Toast(t.TOAST_REPEAT_KEPT if repeat else t.TOAST_DROPPED)]


def pause(tx: LearnerTx, paused: bool) -> bool:
    """A pause, or its end, and nothing asked after it; False when he has what he asks for already."""
    nb = _nb(tx)
    if nb.paused == paused:
        return False
    tx.nb = set_paused(nb, paused)
    tx.call("set_paused", paused=paused)
    return True


async def _pause(tx: LearnerTx, now: datetime, paused: bool) -> list[Out]:
    """A pause, or its end, which brings today's first question when none was served yet."""
    t = _texts(tx.learner)
    if not pause(tx, paused):
        return _old(tx)
    if paused:
        return [Send(Screen(t.PROFILE_PAUSED))]
    outs: list[Out] = [Send(Screen(t.PROFILE_RESUMED))]
    today = _nb(tx).today
    if today.open is None and today.served_main + today.served_side == 0:
        outs += await daily.serve_next(tx, now)
    return outs


def _profile_screen(tx: LearnerTx) -> Screen:
    """His settings, one per line, and the profile's buttons, one to a row: the end of a pause only while he is paused,
    and never a pause (§17)."""
    learner, nb, t = tx.learner, _nb(tx), _texts(tx.learner)
    assert learner.local_time is not None and learner.zone is not None, "a learner past onboarding has both"
    labels = [_interest_label(learner, name, t) for name in learner.interests]
    text = t.PROFILE.format(
        interests=", ".join(labels),
        per_day=effective_questions(nb),
        time=learner.local_time.strftime("%H:%M"),
        zone=city(learner.zone, t),
        level=level_label(learner.lang, nb.level),
        lang=_explain_lang_names(t)[learner.explain_lang],
        course=texts.language(learner.lang, t),
    )
    notes = []
    if nb.pending_questions_per_day is not None:
        notes.append(t.PROFILE_PENDING.format(n=nb.pending_questions_per_day, when=_when(tx)))
    if nb.paused:
        notes.append(t.PROFILE_PAUSED_LINE)
    if notes:
        text = "\n\n".join([text, "\n".join(notes)])
    resume = [_button(t.PROFILE_BUTTON_RESUME, "pause", "0", BLUE)] if nb.paused else []
    course = [_button(t.PROFILE_BUTTON_COURSE, courses.KEY, _MENU)] if courses.several(tx) else []
    items = [
        *course,
        _button(t.PROFILE_BUTTON_INTERESTS, "int", _MENU),
        _button(t.PROFILE_BUTTON_QUESTIONS, "q", _MENU),
        _button(t.PROFILE_BUTTON_TIME, "time", _MENU),
        _button(t.PROFILE_BUTTON_ZONE, "tz", "p1"),
        _button(t.PROFILE_BUTTON_SOUND_ON, _SOUND, "0")
        if learner.sound
        else _button(t.PROFILE_BUTTON_SOUND_OFF, _SOUND, "1"),
        _button(t.PROFILE_BUTTON_WEEKLY_ON, _WEEKLY, "0")  # the tap sets the other state
        if learner.weekly_note
        else _button(t.PROFILE_BUTTON_WEEKLY_OFF, _WEEKLY, "1"),
        _button(t.PROFILE_BUTTON_LEVEL, "lvl", _MENU),
        _button(t.PROFILE_BUTTON_RETAKE, "retake", "1"),
        _button(t.PROFILE_BUTTON_LANG, "lang", _MENU),
        _button(t.PROFILE_BUTTON_FINISHED, "fin", _MENU),
        Button(t.PROFILE_BUTTON_FRIENDS, Misc(k="friends", v="1").pack()),  # the friends screen, as /friends
        *resume,
        Button(t.PROFILE_BUTTON_DELETE, Misc(k="del", v="ask").pack()),
    ]
    return Screen(text, tuple((item,) for item in items))


def _interest_label(learner: Learner, name: str, t: ModuleType) -> str:
    """An interest's label in the profile's text: his own topic escaped."""
    labels = _interest_labels(t)
    if name in labels:
        return labels[name]
    return html.escape(learner.custom_interest or t.INTEREST_CUSTOM)


def _interests_screen(learner: Learner) -> Screen:
    """The built-in interests two to a row with the games behind one button, then his own topic, as in onboarding,
    each picked one marked; his own topic is named above them."""
    t = _texts(learner)
    parts = [t.PROFILE_INTERESTS]
    if learner.custom_interest is not None:
        parts.append(t.ONB_CUSTOM_LINE.format(custom=html.escape(learner.custom_interest)))
    rows = [*_pairs(_interest_buttons(learner, _interest_button)), *_topic_row(learner, _interest_button)]
    return _sub_screen("\n\n".join(parts), rows, t)


def _games_screen(learner: Learner) -> Screen:
    """The games, as in onboarding; Back leads to the interests screen."""
    return Screen(_texts(learner).ONB_GAMES, _games_rows(learner, _interest_button, _MENU))


def _zone_page(page: int, now: datetime, t: ModuleType) -> Screen:
    """Page 1 or 2 of the zones, two to a row, each showing its clock at ``now``, then the button to the other page."""
    zones = ZONES[(page - 1) * _ZONES_PER_PAGE : page * _ZONES_PER_PAGE]
    buttons = [_button(_zone_label(zone, now, t), "tz", zone) for zone in zones]
    other = _button(t.ZONE_MORE, "tz", "p2") if page == 1 else _button(t.ZONE_BACK, "tz", "p1")
    rows = [tuple(buttons[i : i + 2]) for i in range(0, len(buttons), 2)]
    return _sub_screen(t.ONB_ZONE, [*rows, (other,)], t)


def _finished_screen(tx: LearnerTx) -> Screen:
    """His finished themes in map order, one to a row: Drop on a repeating one, Repeat on a dropped one. A retired
    theme is no longer in the map, so it is not listed; a title is raw on a button, which is not HTML."""
    nb, tmap, t = _nb(tx), tx.content.tmap, _texts(tx.learner)
    lang = texts.lang(tx.learner.language_code)
    rows: list[tuple[Button, ...]] = []
    for theme in (theme for level in Level for theme in tmap.at(level)):
        state = progress_of(nb, theme.id).state
        title = tx.content.title(theme.id, lang)
        if state is ThemeState.PASSED_REPEATING:
            rows.append((_button(t.PROFILE_BUTTON_DROP_THEME.format(title=title), "drop", theme.id),))
        elif state is ThemeState.PASSED_DROPPED:
            rows.append((_button(t.PROFILE_BUTTON_REPEAT_THEME.format(title=title), "rep", theme.id),))
    return _sub_screen(t.PROFILE_FINISHED if rows else t.PROFILE_FINISHED_NONE, rows, t)


def _sub_screen(text: str, rows: list[tuple[Button, ...]], t: ModuleType) -> Screen:
    """A screen of the profile under it, ending with the row of the button back to the profile."""
    return Screen(text, (*rows, (_button(t.PROFILE_BUTTON_BACK, "menu", "1"),)))


def _button(text: str, key: str, value: str, colour: str | None = None) -> Button:
    return Button(text, Prof(k=key, v=value).pack(), colour=colour)


def _interest_button(text: str, value: str) -> Button:
    return _button(text, "int", value)
