"""The menu and the screens behind its Plan, Statistics and Help buttons, and the credits under the help: each one
message, read from his notebook without changing it.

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
from coach.flow.out import Button, Out, Screen, Send
from coach.render import markup, texts
from coach.render.callbacks import Menu, Misc, TestOut
from coach.store.learners import LearnerTx

_CHECKED_STATES = frozenset({ThemeState.CHECKED, ThemeState.CHECKED_ONCE})
_STATS_TOP = 3
_NEXT_SHOWN = 3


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


async def stats(tx: LearnerTx) -> list[Out]:
    """/stats: the three families of mistakes he made most over the last ``tag_window_days`` (§12), each named by the
    theme that owns its most frequent tag, with its count."""
    nb, t = _nb(tx), _texts(tx)
    recent = [hit for hit in nb.tag_hits if nb.day - hit.day < RULES.tag_window_days]
    if not recent:
        return [Send(Screen(t.STATS_NONE))]
    lines = [t.STATS_TITLE]
    for rank, family in enumerate(_ranked(recent, lambda hit: hit.family)[:_STATS_TOP], start=1):
        top_tag = _ranked(family, lambda hit: hit.tag)[0]
        owner = max(top_tag, key=lambda hit: hit.day).owner
        lines.append(t.STATS_LINE.format(rank=rank, title=_title(tx, owner), hits=len(family)))
    return [Send(Screen("\n".join(lines)))]


def _menu_button(text: str, key: str) -> Button:
    return Button(text, Menu(k=key).pack())


async def menu(tx: LearnerTx) -> list[Out]:
    """/menu: one message with a button for every screen, two to a row under the day's question. A learner still in
    onboarding gets the buttons that work at any step, and one that sends his step again."""
    t = _texts(tx)
    if tx.learner.onboarding_step != "done":
        rows: tuple[tuple[Button, ...], ...] = (
            (_menu_button(t.MENU_BUTTON_CONTINUE, "cont"),),
            (_menu_button(t.MENU_BUTTON_FRIENDS, "friends"), _menu_button(t.MENU_BUTTON_HELP, "help")),
        )
        return [Send(Screen(t.MENU_ONBOARDING, rows))]
    rows = (
        (_menu_button(t.MENU_BUTTON_TODAY, "today"),),
        (_menu_button(t.MENU_BUTTON_PLAN, "plan"), _menu_button(t.MENU_BUTTON_STATS, "stats")),
        (_menu_button(t.MENU_BUTTON_PROFILE, "profile"), _menu_button(t.MENU_BUTTON_FRIENDS, "friends")),
        (_menu_button(t.MENU_BUTTON_HELP, "help"),),
    )
    return [Send(Screen(t.MENU, rows))]


async def help(tx: LearnerTx) -> list[Out]:
    """The help, with the credits button under it."""
    t = _texts(tx)
    credits_button = Button(t.HELP_BUTTON_CREDITS, Misc(k="credits", v="1").pack())
    return [Send(Screen(t.HELP, rows=((credits_button,),)))]


async def credits(tx: LearnerTx) -> list[Out]:
    """The credits (§18), from the button under the help."""
    return [Send(Screen(_texts(tx).CREDITS))]
