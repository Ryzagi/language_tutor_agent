"""The menu and the screens behind its Plan, Statistics and Help buttons, and the credits under the help: each one
message, read from his notebook without changing it. The menu's last button is his interface language, which the menu
lets him change in its own message.

Theme titles go through ``html.escape`` in the text and stay raw on buttons; a heading shows only over a list that is
not empty. Every text, theme titles too, is in his interface language (``texts.of``)."""

import html
from collections.abc import Callable, Iterable
from types import ModuleType

from coach.content.languages import level_label
from coach.engine import plan as plan_order
from coach.engine import session
from coach.engine.levels import Level
from coach.engine.notebook import PASSED_STATES, Notebook, Origin, TagHit, ThemeProgress, ThemeState, progress_of
from coach.engine.rules import RULES
from coach.engine.streak import close_day
from coach.flow import away
from coach.flow.out import Button, Edit, Out, Screen, Send, Toast
from coach.render import markup, texts
from coach.render.callbacks import Menu, Misc, TestOut
from coach.store import stock
from coach.store.learners import LearnerTx

_CHECKED_STATES = frozenset({ThemeState.CHECKED, ThemeState.CHECKED_ONCE})
_STATS_TOP = 3
_NEXT_SHOWN = 3
THEMES = "themes"  # the plan's button to its other themes, and that list's page buttons
_THEMES_OPEN = "0"  # the button's value on the plan: page 1 as a new message; a page's number turns the list in place
_THEMES_PER_PAGE = 8
_TEST_OUTS_SHOWN = 6  # up to this many themes to test out, the plan gives each its button and needs no list
UI_LANG = "lang"  # the menu's language button; "lang-ru" and "lang-en" are the choices of its screen


def _nb(tx: LearnerTx) -> Notebook:
    assert tx.nb is not None, "only a learner past onboarding has a plan and stats"
    return tx.nb


def _texts(tx: LearnerTx) -> ModuleType:
    """His texts, in his interface language."""
    return texts.of(tx.learner.language_code)


def _raw_title(tx: LearnerTx, theme_id: str) -> str:
    """A theme's title in his interface language, raw: for a button, which is not HTML."""
    return tx.content.title(theme_id, texts.lang(tx.learner.language_code))


def _title(tx: LearnerTx, theme_id: str) -> str:
    return html.escape(_raw_title(tx, theme_id))


def _is_gap(p: ThemeProgress) -> bool:
    """A hole, or a hole being practised (active or paused); asked of themes below his level only."""
    return p.state is ThemeState.HOLE or (p.state in (ThemeState.ACTIVE, ThemeState.PAUSED) and p.origin is Origin.HOLE)


def _text(blocks: Iterable[list[str]]) -> str:
    """The blocks that are not empty, a blank line between them."""
    return "\n\n".join("\n".join(block) for block in blocks if block)


async def plan(tx: LearnerTx) -> list[Out]:
    """/plan: his level and the progress in it (§13), the checked themes apart, the gaps he closes first, the themes
    he practises, the paused ones, the next three of the plan and where the time per level is told (§16). Under it an
    "I know this" button for each theme that may be tested out now while they are six or fewer; when they are more,
    for each one the text names, and one button to the list of the others (``plan_themes``): a button for every theme
    of a level was dozens of them (founder, 2026-12-24)."""
    if tx.course_away:
        return away.told(tx)
    nb, tmap, t = _nb(tx), tx.content.tmap, _texts(tx)
    in_map = [theme for level in Level for theme in tmap.at(level)]
    of_level = [progress_of(nb, theme.id).state for theme in tmap.at(nb.level)]
    summary = [
        t.PLAN_MASTERED.format(
            level=level_label(tx.learner.lang, nb.level),
            passed=sum(state in PASSED_STATES for state in of_level),
            total=len(of_level),
        ),
    ]
    checked = sum(state in _CHECKED_STATES for state in of_level)
    if checked:
        summary.append(t.PLAN_CHECKED.format(count=checked))
    gaps = [theme for theme in in_map if theme.level < nb.level and _is_gap(progress_of(nb, theme.id))]
    if gaps:
        levels = ", ".join(
            dict.fromkeys(level_label(tx.learner.lang, theme.level) for theme in gaps)
        )  # map order: the lowest first
        summary.append(t.PLAN_GAPS.format(count=len(gaps), levels=levels))
    active = [_active_line(tx, theme_id, t) for theme_id in plan_order.active(nb)]
    paused = [
        t.PLAN_PAUSED_LINE.format(
            title=_title(tx, theme.id), counter=progress_of(nb, theme.id).counter, target=RULES.pass_at
        )
        for theme in in_map
        if progress_of(nb, theme.id).state is ThemeState.PAUSED
    ]
    upcoming = [
        t.PLAN_NEXT_LINE.format(title=_title(tx, theme_id)) for theme_id in plan_order.queue(nb, tmap)[:_NEXT_SHOWN]
    ]
    text = _text(
        [
            [t.PLAN_LEVEL.format(level=level_label(tx.learner.lang, nb.level))],
            summary,
            [t.PLAN_ACTIVE_TITLE, *active] if active else [],
            paused,
            [t.PLAN_NEXT_TITLE, *upcoming] if upcoming else [],
            [t.PLAN_PACE],
        ]
    )
    named, others = _test_outs(tx)
    rows = [(_test_out_button(tx, theme_id, t),) for theme_id in named]
    if others:
        label = t.PLAN_OTHER_THEMES_BUTTON.format(count=len(others))
        rows.append((Button(label, Misc(k=THEMES, v=_THEMES_OPEN).pack()),))
    return [Send(Screen(text, tuple(rows)))]


async def plan_themes(tx: LearnerTx, page: str, message_id: int | None) -> list[Out]:
    """The themes he may test out now that the plan's text does not name, eight to a page in map order, each a button
    that starts its test-out, with the buttons to the pages before and after. The plan's button sends page 1 as a new
    message; a page button turns the tapped message to its page, the last one when the list has grown shorter. A value
    is no page, or a list with nothing left in it, is an old button."""
    if tx.course_away:
        return away.told(tx)
    t = _texts(tx)
    _, others = _test_outs(tx)
    if not (page.isascii() and page.isdigit()) or not others:
        return [Toast(t.TOAST_OLD_BUTTON)]
    pages = -(-len(others) // _THEMES_PER_PAGE)
    n = min(max(int(page), 1), pages)
    start = (n - 1) * _THEMES_PER_PAGE
    rows: list[tuple[Button, ...]] = [
        (Button(_raw_title(tx, theme_id), TestOut(th=theme_id, v=1).pack()),)
        for theme_id in others[start : start + _THEMES_PER_PAGE]
    ]
    turn = []
    if n > 1:
        turn.append(Button(t.BUTTON_PLAN_THEMES_BACK, Misc(k=THEMES, v=str(n - 1)).pack()))
    if n < pages:
        turn.append(Button(t.BUTTON_PLAN_THEMES_MORE, Misc(k=THEMES, v=str(n + 1)).pack()))
    if turn:
        rows.append(tuple(turn))
    text = t.PLAN_THEMES if pages == 1 else "\n".join([t.PLAN_THEMES, t.WORDS_PAGE.format(page=n, pages=pages)])
    screen = Screen(text, tuple(rows))
    return [Send(screen) if page == _THEMES_OPEN else _in_place(screen, message_id)]


def _test_outs(tx: LearnerTx) -> tuple[list[str], list[str]]:
    """The themes that may be tested out now, in two parts: those the plan gives a button, and those left to its
    list. The first are the ones the plan's text names (the ones he practises, the paused ones and the next three),
    in the order it names them; the others follow in map order, on the plan itself while all of them together are
    ``_TEST_OUTS_SHOWN`` or fewer, else in the list."""
    nb, tmap = _nb(tx), tx.content.tmap
    in_map = [theme.id for level in Level for theme in tmap.at(level)]
    allowed = [theme_id for theme_id in in_map if session.can_test_out(nb, tmap, theme_id)]
    paused = [theme_id for theme_id in in_map if progress_of(nb, theme_id).state is ThemeState.PAUSED]
    named = dict.fromkeys([*plan_order.active(nb), *paused, *plan_order.queue(nb, tmap)[:_NEXT_SHOWN]])
    shown = [theme_id for theme_id in named if theme_id in allowed]
    others = [theme_id for theme_id in allowed if theme_id not in named]
    return ([*shown, *others], []) if len(allowed) <= _TEST_OUTS_SHOWN else (shown, others)


def _active_line(tx: LearnerTx, theme_id: str, t: ModuleType) -> str:
    """A theme he practises: its title over the bar of its counter."""
    counter = progress_of(_nb(tx), theme_id).counter
    line: str = t.PLAN_ACTIVE_LINE.format(
        title=_title(tx, theme_id), bar=markup.bar(counter, RULES.pass_at), counter=counter, target=RULES.pass_at
    )
    return line


def _test_out_button(tx: LearnerTx, theme_id: str, t: ModuleType) -> Button:
    """The "I know this" button of ``theme_id``, its title raw: a button is not HTML."""
    return Button(t.PLAN_TEST_OUT_BUTTON.format(title=_raw_title(tx, theme_id)), TestOut(th=theme_id, v=1).pack())


def _ranked(hits: Iterable[TagHit], key: Callable[[TagHit], str]) -> list[list[TagHit]]:
    """``hits`` grouped by ``key``: the group with the most hits first, then the one hit latest."""
    groups: dict[str, list[TagHit]] = {}
    for hit in hits:
        groups.setdefault(key(hit), []).append(hit)
    return sorted(groups.values(), key=lambda group: (len(group), max(hit.day for hit in group)), reverse=True)


def common_mistakes(nb: Notebook, days: int) -> list[tuple[str, int]]:
    """The families of mistakes he made over his last ``days`` learner-days, the most frequent first: each as the theme
    that owns its most frequent tag, with its count."""
    recent = [hit for hit in nb.tag_hits if nb.day - hit.day < days]
    ranked = []
    for family in _ranked(recent, lambda hit: hit.family):
        top_tag = _ranked(family, lambda hit: hit.tag)[0]
        ranked.append((max(top_tag, key=lambda hit: hit.day).owner, len(family)))
    return ranked


async def stats(tx: LearnerTx) -> list[Out]:
    """/stats: his numbers, then his mistakes. The exercises he answered today and in all, with how many right and the
    share of those; his streak, with today in it once today's set is done, as his day card shows it; the themes of his
    level he has learned; each active theme with its bar. Then the three families of mistakes he made most over the
    last ``tag_window_days`` (§12), each named by the theme that owns its most frequent tag, with its count, or a line
    that there are none. The numbers are there from his first day: the mistakes alone left a new learner one line that
    said nothing (2026-12-23)."""
    if tx.course_away:
        return away.told(tx)
    nb, t = _nb(tx), _texts(tx)
    counts = await stock.answer_counts(tx, nb.day)
    numbers = [t.STATS_TODAY.format(answers=counts.today, right=counts.today_right)]
    if counts.total:
        share = round(100 * counts.total_right / counts.total)
        numbers.append(t.STATS_TOTAL.format(answers=counts.total, right=counts.total_right, share=share))
    else:
        numbers = [t.STATS_NO_ANSWERS]
    streak = nb.streak
    if session.day_completed(nb) or tx.learner.course_done_day == nb.day:  # here, or in a language he left today
        streak = close_day(streak, completed=True, day=nb.day, paused=nb.paused)[0]
    numbers.append(t.DAY_CARD_STREAK.format(days=streak.current))
    of_level = [progress_of(nb, theme.id).state for theme in tx.content.tmap.at(nb.level)]
    passed = sum(state in PASSED_STATES for state in of_level)
    numbers.append(
        t.PLAN_MASTERED.format(level=level_label(tx.learner.lang, nb.level), passed=passed, total=len(of_level))
    )
    parts = [t.STATS_TITLE, "\n".join(numbers)]
    for theme_id in plan_order.active(nb):
        counter = progress_of(nb, theme_id).counter
        bar = markup.bar(counter, RULES.pass_at)
        parts.append(
            t.DAY_CARD_PROGRESS.format(title=_title(tx, theme_id), bar=bar, counter=counter, top=RULES.pass_at)
        )
    ranked = common_mistakes(nb, RULES.tag_window_days)
    if ranked:
        mistakes = [t.STATS_MISTAKES_TITLE]
        for rank, (owner, hits) in enumerate(ranked[:_STATS_TOP], start=1):
            mistakes.append(t.STATS_LINE.format(rank=rank, title=_title(tx, owner), hits=hits))
        parts.append("\n".join(mistakes))
    else:
        parts.append(t.STATS_NONE)
    return [Send(Screen("\n\n".join(parts)))]


def _menu_button(text: str, key: str) -> Button:
    return Button(text, Menu(k=key).pack())


async def menu(tx: LearnerTx) -> list[Out]:
    """/menu: one message with a button for every screen, two to a row under the day's question, and his language
    alone in the last row. A learner still in onboarding gets the buttons that work at any step, and one that sends
    his step again."""
    return [Send(_menu_screen(tx))]


def _menu_screen(tx: LearnerTx) -> Screen:
    t = _texts(tx)
    language = (_menu_button(t.MENU_BUTTON_UI_LANG, UI_LANG),)
    if tx.learner.onboarding_step != "done":
        rows: tuple[tuple[Button, ...], ...] = (
            (_menu_button(t.MENU_BUTTON_CONTINUE, "cont"),),
            (_menu_button(t.MENU_BUTTON_FRIENDS, "friends"), _menu_button(t.MENU_BUTTON_HELP, "help")),
            language,
        )
        return Screen(t.MENU_ONBOARDING, rows)
    rows = (
        (_menu_button(t.MENU_BUTTON_TODAY, "today"),),
        (_menu_button(t.MENU_BUTTON_PLAN, "plan"), _menu_button(t.MENU_BUTTON_STATS, "stats")),
        (_menu_button(t.MENU_BUTTON_WORDS, "words"), _menu_button(t.MENU_BUTTON_FRIENDS, "friends")),
        (_menu_button(t.MENU_BUTTON_PROFILE, "profile"), _menu_button(t.MENU_BUTTON_HELP, "help")),
        language,
    )
    return Screen(t.MENU, rows)


async def language(tx: LearnerTx, choice: str | None, message_id: int | None) -> list[Out]:
    """The menu's language button, at any step. With no ``choice``, the tapped menu turns into the choice of the two
    languages, each named in its own, under a line in his language of the moment. With "ru" or "en", that language
    is stored as his ``language_code`` and the same message turns back into the menu in it, with a toast in it; any
    other choice is an old button."""
    if choice is None:
        t = _texts(tx)
        row = (_menu_button(t.BUTTON_UI_LANG_RU, f"{UI_LANG}-ru"), _menu_button(t.BUTTON_UI_LANG_EN, f"{UI_LANG}-en"))
        return [_in_place(Screen(t.UI_LANG, (row,)), message_id)]
    if choice not in texts.LANGS:
        return [Toast(_texts(tx).TOAST_OLD_BUTTON)]
    if tx.learner.language_code != choice:
        tx.update(language_code=choice)
        tx.event("interface_language", lang=choice)
    return [_in_place(_menu_screen(tx), message_id), Toast(_texts(tx).TOAST_UI_LANG_SET)]


def _in_place(screen: Screen, message_id: int | None) -> Out:
    """``screen`` edited into the tapped message, or sent when that message is out of reach."""
    return Send(screen) if message_id is None else Edit(message_id, screen)


async def help(tx: LearnerTx) -> list[Out]:
    """The help, with the credits button under it. It names the language he learns once he has picked it."""
    t = _texts(tx)
    credits_button = Button(t.HELP_BUTTON_CREDITS, Misc(k="credits", v="1").pack())
    chosen = tx.learner.onboarding_step not in ("greeting", "language")
    language = texts.language_of(tx.learner.lang if chosen else None, t)
    return [Send(Screen(t.HELP.format(language=language), rows=((credits_button,),)))]


async def credits(tx: LearnerTx) -> list[Out]:
    """The credits (§18), from the button under the help."""
    return [Send(Screen(_texts(tx).CREDITS))]
