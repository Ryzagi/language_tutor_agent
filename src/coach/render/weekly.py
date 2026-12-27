"""The weekly note as a message: the facts of a learner's week in the texts of his language. Pure: it reads nothing."""

import html
from dataclasses import dataclass
from types import ModuleType

from coach.engine.rules import RULES
from coach.flow.out import BLUE, Button, Screen
from coach.render import markup, texts
from coach.render.callbacks import Menu, Rule

DAYS = 7
_GOOD_FROM = 4  # the days with answers that make a good week
_STREAK_FROM = 2
_MISTAKE_FROM = 2
_LEARNED_SHOWN = 3  # a title may take a hundred characters, and the note stays short


@dataclass(frozen=True)
class Practising:
    title: str
    counter: int


@dataclass(frozen=True)
class Mistake:
    title: str  # the theme it belongs to
    hits: int
    serial: int | None  # an answered question of that theme, whose rule card the button opens


@dataclass(frozen=True)
class Week:
    """A learner's last seven days. Titles are raw, in his interface language."""

    days: int  # the days with answers, 1 to 7
    days_before: int  # the same of the seven days before; 0 when they had none
    answered: int
    right: int
    streak: int
    learned: tuple[str, ...] = ()
    practising: Practising | None = None
    mistake: Mistake | None = None
    next_title: str | None = None
    place: tuple[int, int] | None = None  # his place on the friends board, and how many are on it


def note_screen(week: Week, t: ModuleType, lang: str = "en") -> Screen:
    """The note: his days and answers, what he learned or practises, his recurring mistake, what is next and his place
    among friends, then a closing line. What has nothing to show is left out, and so is the last place among friends:
    a note never reads as a reproach. Under it the day's question, and the rule of the mistake when its card can be
    opened."""
    mistake = week.mistake if week.mistake is not None and week.mistake.hits >= _MISTAKE_FROM else None
    ahead = []
    if mistake is not None:
        ahead.append(t.WEEKLY_MISTAKE.format(title=html.escape(mistake.title), hits=mistake.hits))
    if week.next_title is not None:
        ahead.append(t.WEEKLY_NEXT.format(title=html.escape(week.next_title)))
    if week.place is not None and week.place[0] < week.place[1]:
        place, total = week.place
        ahead.append(t.WEEKLY_PLACE.format(place=place, total=total))
    blocks = [[t.WEEKLY_TITLE], _counts(week, t), _topics(week, t), ahead, [_closing(week, t, lang)]]
    rows = [(Button(t.MENU_BUTTON_TODAY, Menu(k="today").pack(), colour=BLUE),)]
    if mistake is not None and mistake.serial is not None:
        rows.append((Button(t.BUTTON_RULE, Rule(s=mistake.serial).pack()),))
    return Screen("\n\n".join("\n".join(block) for block in blocks if block), tuple(rows))


def _counts(week: Week, t: ModuleType) -> list[str]:
    """His days, compared with the week before only when they are more; his answers; his streak from two days."""
    more = week.days - week.days_before
    if week.days_before > 0 and more > 0:
        lines = [t.WEEKLY_DAYS_MORE.format(days=week.days, more=more)]
    else:
        lines = [t.WEEKLY_DAYS.format(days=week.days)]
    if week.right > 0:
        lines.append(t.WEEKLY_ANSWERS_RIGHT.format(answered=week.answered, right=week.right))
    else:
        lines.append(t.WEEKLY_ANSWERS.format(answered=week.answered))
    if week.streak >= _STREAK_FROM:
        lines.append(t.DAY_CARD_STREAK.format(days=week.streak))
    return lines


def _topics(week: Week, t: ModuleType) -> list[str]:
    """The topics learned, or, when there are none, the one he practises with its bar."""
    if week.learned:
        lines = [t.PLAN_NEXT_LINE.format(title=html.escape(title)) for title in week.learned[:_LEARNED_SHOWN]]
        hidden = len(week.learned) - len(lines)
        return [t.WEEKLY_LEARNED, *lines, *([t.WEEKLY_LEARNED_MORE.format(n=hidden)] if hidden else [])]
    if week.practising is None:
        return []
    counter, top = week.practising.counter, RULES.pass_at
    title, bar = html.escape(week.practising.title), markup.bar(counter, top)
    return [t.DAY_CARD_PROGRESS.format(title=title, bar=bar, counter=counter, top=top)]


def _closing(week: Week, t: ModuleType, lang: str) -> str:
    if week.days >= DAYS:
        line: str = t.WEEKLY_CLOSE_FULL
    elif week.days >= _GOOD_FROM:
        line = t.WEEKLY_CLOSE_GOOD.format(language=texts.language(lang, t))
    else:
        line = t.WEEKLY_CLOSE_LIGHT
    return line
