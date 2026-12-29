"""The founder's report as one message, in Telegram's HTML. It is his own tool, in English only, so its texts live here
and not among the interface texts."""

import html
from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal

from coach.store.forward import Forwarded
from coach.store.numbers import (
    LOW_PERCENT,
    MIN_ANSWERS,
    NEXT_DAY_JUDGED,
    WEEK,
    WEEK_LATER_JUDGED,
    Came,
    Errors,
    ExerciseLine,
    Numbers,
    Pair,
    ReportedLine,
    Share,
    Spend,
    Tapped,
)

LIMIT = 4090  # characters, tags and all; Telegram takes 4096, and does not count the tags
_MOST_BUTTONS = 12
# The characters shown of a sentence, the exercises shown of each list and the buttons listed, tried in turn until the
# message fits: the sentences give way first, then buttons and then exercises. No section is ever left out whole.
_SIZES: tuple[tuple[int, int, int], ...] = (
    *((width, 5, _MOST_BUTTONS) for width in range(60, -1, -5)),
    *((0, 5, buttons) for buttons in range(_MOST_BUTTONS - 1, 4, -1)),
    *((0, most, 5) for most in (3, 1, 0)),
    (0, 0, 0),
)
_MOST_LOGGERS, _LOGGER_WIDTH = 3, 40  # the loggers named beside the errors, and the characters shown of one
_MOST_PLACES = 6  # the places people came from that are named
_MOST_PARTS = 5  # the parts of the AI's cost named, and the languages; the smaller ones are summed as "other"
_STEPS = (  # each onboarding step in its order, with what it asks
    ("language", "Language"),
    ("interests", "Interests"),
    ("level", "Level"),
    ("declared", "Naming a level (optional)"),
    ("placement", "Placement test (optional)"),
    ("done", "First questions"),
    ("questions", "Questions a day"),
    ("time", "Daily time"),
    ("zone", "Time zone"),
    ("settings", "All settings"),
)
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_LEGEND = (
    "<i>Next day: answered on the learner-day after the first answer's"
    f" (of those who first answered {NEXT_DAY_JUDGED.days}+ days ago)."
    f" A week later: on any of the learner-days 7 to 13 after it (of those {WEEK_LATER_JUDGED.days}+ days ago)."
    " All learners so far; in brackets, as of 7 days ago.</i>"
)


def report(numbers: Numbers) -> str:
    """The message, at most ``LIMIT`` characters: when it would be longer the exercises' sentences are
    cut shorter, then fewer buttons and then fewer exercises are listed."""
    text = ""
    for width, most, buttons in _SIZES:
        text = _message(numbers, width, most, buttons)
        if len(text) <= LIMIT:
            break
    return text


def _message(n: Numbers, width: int, most: int, buttons: int) -> str:
    answers = n.answers
    sections = [
        [
            "<b>Numbers of the week</b>",
            f"{_date(n.now - WEEK)} to {_date(n.now)}. In brackets: the 7 days before.",
        ],
        [
            "<b>Learners</b>",
            f"Finished onboarding, in all: {n.finished}",
            f"Signed up: {_both(n.signed_up)}",
            *_came(n.came),
            f"Answered a question: {_both(n.active)}",
            f"Paused now: {n.paused}",
            f"Blocked the bot now: {n.blocked}",
        ],
        [
            "<b>Onboarding: who reached each step</b>",
            f"Signed up: {_both(n.signed_up)}",
            *(f"{label}: {_both(n.steps.get(step, Pair()))}" for step, label in _STEPS),
            "<i>Only people who signed up in the 7 days, counted as those days ended.</i>",
        ],
        [
            "<b>Coming back</b>",
            f"Next day: {_share(n.next_day)} ({_share(n.next_day_before)})",
            f"A week later: {_share(n.week_later)} ({_share(n.week_later_before)})",
            _LEGEND,
        ],
        [
            "<b>Activity</b>",
            f"Answers: {_both(answers)}",
            f"Right: {_percents(n.right, answers)}",
            f"Wrong: {_percents(n.wrong, answers)}",
            f"I don't know: {_percents(n.dont_know, answers)}",
            f"Learner-days with an answer: {_both(n.learner_days)}",
            f"Median answers on such a day: {_median(n.median)} ({_median(n.median_before)})",
        ],
        _buttons(n.tapped, buttons),
        [
            f"<b>Exercises to look at</b> (all time, from {MIN_ANSWERS} answers)",
            f"Under {LOW_PERCENT}% right:{_none(n.low)}",
            *(_exercise(line, width) for line in n.low[:most]),
            f"One wrong option beats the right one:{_none(n.misleading)}",
            *(_exercise(line, width) for line in n.misleading[:most]),
            f"Reports in the week: {_both(n.reports)}",
            *(_reported(line, width) for line in n.reported[:most]),
        ],
        [
            "<b>Other signals</b>",
            *_wanted(n),
            f"Interface: Russian {n.learners - n.english}, English {n.english} (all who signed up)",
            f"With an own topic: {n.own_topic}",
            f"Friends added: {_both(n.events.get('friend_added', Pair()))}",
            f"Weekly notes: {_both(n.events.get('weekly_note', Pair()))}",
            f"Coach questions tried: {_both(n.events.get('ask', Pair()))}",
            f"Word reviews: {_both(n.events.get('words_review', Pair()))}",
            _errors(n.errors),
            _posthog(n.forwarded),
            *_spend(n.spend),
        ],
    ]
    return "\n\n".join("\n".join(lines) for lines in sections)


def _came(came: Sequence[Came]) -> list[str]:
    """The places the people of the two weeks came from, the smaller ones summed as "other"."""
    if not came:
        return []
    named = [f"{html.escape(c.place, quote=False)} {_both(c.people)}" for c in came[:_MOST_PLACES]]
    rest = came[_MOST_PLACES:]
    if rest:
        named.append(f"other {_both(Pair(sum(c.people.week for c in rest), sum(c.people.before for c in rest)))}")
    return [f"Came from: {', '.join(named)}"]


def _date(at: datetime) -> str:
    return f"{at.day} {_MONTHS[at.month - 1]} {at.year}"


def _both(pair: Pair) -> str:
    return f"{pair.week} ({pair.before})"


def _percent(part: int, of: int) -> str:
    """The share in whole percents; "-" of nothing."""
    return f"{100 * part / of:.0f}%" if of else "-"


def _percents(part: Pair, of: Pair) -> str:
    return f"{_percent(part.week, of.week)} ({_percent(part.before, of.before)})"


def _share(share: Share) -> str:
    return f"{share.part} of {share.of}, {_percent(share.part, share.of)}" if share.of else "nobody to judge yet"


def _median(value: float | None) -> str:
    return "-" if value is None else f"{value:.1f}".removesuffix(".0")


def _none(lines: Sequence[ExerciseLine]) -> str:
    return "" if lines else " none"


def _sentence(text: str | None, width: int) -> str:
    """The end of an exercise's line: its first ``width`` characters, on one line; nothing at a width of 0."""
    if text is None:
        return ": (own topic, not shown)"
    if not width:
        return ""
    line = " ".join(text.split())
    return ": " + html.escape(line[:width].rstrip(), quote=False) + ("…" if len(line) > width else "")


def _name(line: ExerciseLine | ReportedLine) -> str:
    hidden = ", hidden" if line.hidden else ""
    return f"• #{line.id} {html.escape(line.theme_id, quote=False)}{hidden}"


def _exercise(line: ExerciseLine, width: int) -> str:
    wrong = "" if line.wrong_option is None else f", one wrong {_percent(line.wrong_option, line.answers)}"
    right = f"{_percent(line.right, line.answers)} of {line.answers} right{wrong}"
    return f"{_name(line)}, {right}{_sentence(line.sentence, width)}"


def _reported(line: ReportedLine, width: int) -> str:
    return f"{_name(line)}, reports {_both(line.reports)}{_sentence(line.sentence, width)}"


def _buttons(tapped: Sequence[Tapped], most: int) -> list[str]:
    """The week's most tapped buttons and commands, at most ``most``, then how many different ones and taps in all."""
    listed = [each for each in tapped if each.taps.week]
    shown = listed[:most]
    title = ""
    if listed:
        title = f" (top {len(shown)})" if shown else " (no room to list them)"
    different = Pair(len(listed), sum(1 for each in tapped if each.taps.before))
    total = Pair(sum(each.taps.week for each in tapped), sum(each.taps.before for each in tapped))
    return [
        f"<b>Buttons</b>{title}",
        *(f"• {html.escape(each.label, quote=False)}: {_both(each.taps)}" for each in shown),
        f"Different ones: {_both(different)}, taps in all: {_both(total)}",
    ]


def _wanted(n: Numbers) -> list[str]:
    if not n.wanted:
        return ["Taps on a language coming soon: none"]
    shown = [
        f"{html.escape(want.lang, quote=False)} {_both(want.taps)}, all time {want.ever}"
        for want in n.wanted[:_MOST_PARTS]
    ]
    return ["Taps on a language coming soon: " + "; ".join(shown)]


def _errors(errors: Errors) -> str:
    most = ", ".join(
        f"{html.escape(name[:_LOGGER_WIDTH], quote=False)} {count}" for name, count in errors.loggers[:_MOST_LOGGERS]
    )
    named = f" ({most})" if most else ""
    skipped = f", not recorded: {errors.skipped}" if errors.skipped else ""
    return f"Errors: {errors.total}{named}{skipped}"


def _posthog(forwarded: Forwarded | None) -> str:
    if forwarded is None:
        return "Events handed to PostHog: off"
    handed = _both(Pair(forwarded.week, forwarded.before))  # one it dropped is among them
    return f"Events handed to PostHog: {handed}, waiting now: {forwarded.waiting}"


def _spend(spend: Sequence[Spend]) -> list[str]:
    """The AI's cost in all, then by part."""
    named, rest = list(spend[:_MOST_PARTS]), spend[_MOST_PARTS:]
    if rest:
        named.append(Spend("other", *_sums(rest)))
    week, before = _sums(spend)
    return [
        f"AI cost: {_usd(week)} ({_usd(before)})",
        *(f"• {html.escape(each.part, quote=False)}: {_usd(each.week)} ({_usd(each.before)})" for each in named),
    ]


def _sums(spend: Sequence[Spend]) -> tuple[Decimal, Decimal]:
    return sum((s.week for s in spend), Decimal(0)), sum((s.before for s in spend), Decimal(0))


def _usd(cost: Decimal) -> str:
    return "under $0.01" if 0 < cost < Decimal("0.01") else f"${cost:.2f}"
