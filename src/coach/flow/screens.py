"""The menu and the screens behind its Plan, Statistics and Help buttons, and the credits under the help: each one
message, read from his notebook without changing it. The menu's last button is his interface language, which the menu
lets him change in its own message.

Theme titles go through ``html.escape`` in the text and stay raw on buttons; a heading shows only over a list that is
not empty. Every text, theme titles too, is in his interface language (``texts.of``)."""

import html
from collections.abc import Callable, Iterable
from types import ModuleType

from coach.engine import plan as plan_order
from coach.engine import session
from coach.engine.levels import Level
from coach.engine.notebook import PASSED_STATES, Notebook, Origin, TagHit, ThemeProgress, ThemeState, progress_of
from coach.engine.rules import RULES
from coach.flow.out import Button, Edit, Out, Screen, Send, Toast
from coach.render import markup, texts
from coach.render.callbacks import Menu, Misc, TestOut
from coach.store.learners import LearnerTx

_CHECKED_STATES = frozenset({ThemeState.CHECKED, ThemeState.CHECKED_ONCE})
_STATS_TOP = 3
_NEXT_SHOWN = 3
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
    "I know this" button per theme that may be tested out now, in map order."""
    nb, tmap, t = _nb(tx), tx.content.tmap, _texts(tx)
    in_map = [theme for level in Level for theme in tmap.at(level)]
    of_level = [progress_of(nb, theme.id).state for theme in tmap.at(nb.level)]
    summary = [
        t.PLAN_MASTERED.format(
            level=nb.level.label, passed=sum(state in PASSED_STATES for state in of_level), total=len(of_level)
        ),
    ]
    checked = sum(state in _CHECKED_STATES for state in of_level)
    if checked:
        summary.append(t.PLAN_CHECKED.format(count=checked))
    gaps = [theme for theme in in_map if theme.level < nb.level and _is_gap(progress_of(nb, theme.id))]
    if gaps:
        levels = ", ".join(dict.fromkeys(theme.level.label for theme in gaps))  # map order: the lowest first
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
            [t.PLAN_LEVEL.format(level=nb.level.label)],
            summary,
            [t.PLAN_ACTIVE_TITLE, *active] if active else [],
            paused,
            [t.PLAN_NEXT_TITLE, *upcoming] if upcoming else [],
            [t.PLAN_PACE],
        ]
    )
    rows = tuple((_test_out_button(tx, theme.id, t),) for theme in in_map if session.can_test_out(nb, tmap, theme.id))
    return [Send(Screen(text, rows))]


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
    """/stats: the three families of mistakes he made most over the last ``tag_window_days`` (§12), each named by the
    theme that owns its most frequent tag, with its count."""
    nb, t = _nb(tx), _texts(tx)
    ranked = common_mistakes(nb, RULES.tag_window_days)
    if not ranked:
        return [Send(Screen(t.STATS_NONE))]
    lines = [t.STATS_TITLE]
    for rank, (owner, hits) in enumerate(ranked[:_STATS_TOP], start=1):
        lines.append(t.STATS_LINE.format(rank=rank, title=_title(tx, owner), hits=hits))
    return [Send(Screen("\n".join(lines)))]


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
    """The help, with the credits button under it."""
    t = _texts(tx)
    credits_button = Button(t.HELP_BUTTON_CREDITS, Misc(k="credits", v="1").pack())
    return [Send(Screen(t.HELP, rows=((credits_button,),)))]


async def credits(tx: LearnerTx) -> list[Out]:
    """The credits (§18), from the button under the help."""
    return [Send(Screen(_texts(tx).CREDITS))]
