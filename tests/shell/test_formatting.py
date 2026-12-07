"""The look of the screens around the exercises: each is HTML Telegram accepts when rendered for a fixture learner,
whose theme titles all hold "&" and whose own topic holds "<" and "&", and each follows the formatting design."""

import re
from dataclasses import replace

from coach.content.model import Content
from coach.engine.effects import (
    DroppedThemeReview,
    HoleFound,
    LevelChanged,
    LevelUpCheckOffer,
    MapFinished,
    MoveDownOffer,
    TestOutOffer,
    ThemePassed,
    ThemeReopened,
    ThemeStuck,
)
from coach.engine.levels import Level
from coach.engine.notebook import Notebook, Origin, TagHit, ThemeState, progress_of, with_progress
from coach.engine.session import new_notebook
from coach.flow import profile, screens
from coach.flow.out import Screen, Send
from coach.render import cards, texts_ru
from coach.store.learners import learner_tx
from tests.shell.conftest import T0, make_learner
from tests.shell.telegram_html import assert_telegram_html

TG = 1001
TITLE = re.compile(r"(?:\S+ )?<b>[^<>]+</b>")  # a title line: bold, at most one sign in front
CAUSES = ("check_passed", "level_finished", "move_down", "set_level")


def lived_in(content: Content) -> Notebook:
    """B1 on day 20, paused, 5 a day from tomorrow: the first theme active at 9 with extras owed on it, an A2 hole
    being practised, a B1 theme paused, and a mistake of every tag of the first theme today."""
    tmap = content.tmap
    b1, a2 = [t.id for t in tmap.at(Level.B1)], [t.id for t in tmap.at(Level.A2)]
    nb = new_notebook(Level.B1, tmap)
    nb = with_progress(
        nb, replace(progress_of(nb, b1[0]), counter=9, main_answers=9, answer_days=frozenset({18, 19, 20}))
    )
    nb = with_progress(
        nb,
        replace(progress_of(nb, a2[1]), state=ThemeState.ACTIVE, origin=Origin.HOLE, counter=4, started_on=1),
    )
    nb = with_progress(nb, replace(progress_of(nb, b1[1]), state=ThemeState.PAUSED, counter=6, paused_on=1))
    hits = tuple(TagHit(tag, tmap.family(tag), tmap.owner(tag), b1[0], 20) for tag in tmap.get(b1[0]).tags)
    nb = replace(nb, day=20, first_theme_ends_on=None, tag_hits=hits, paused=True, pending_questions_per_day=5)
    return replace(nb, today=replace(nb.today, served_main=3, answered=3, extras_theme=b1[0], extras_left=2))


def accepted(screen: Screen) -> None:
    """Telegram takes its text as HTML, and its buttons hold plain text."""
    assert_telegram_html(screen.text)
    assert not [button.text for row in screen.rows for button in row if "<" in button.text]


async def test_the_day_card_plan_stats_profile_help_and_credits(pool, content, contents):
    await make_learner(pool, content, nb=lived_in(content), interests=["general", "custom"], custom_interest="R&D <x>")
    async with learner_tx(pool, contents, TG, T0) as tx:
        shown = [cards.day_card(tx)]
        for show in (screens.plan, screens.stats, screens.help, screens.credits, profile.show):
            (out,) = await show(tx)
            assert isinstance(out, Send)
            shown.append(out.screen)
    for screen in shown:
        accepted(screen)
        assert TITLE.fullmatch(screen.text.split("\n")[0]), screen.text  # every card opens with its title line


async def test_every_effect_message_by_every_cause(pool, content, contents):
    first, following = (t.id for t in content.tmap.at(Level.B1)[:2])
    effects = [
        ThemePassed(first, following),
        ThemePassed(first, None),
        MoveDownOffer(Level.A2),
        LevelUpCheckOffer(Level.B2),
        TestOutOffer(first),
        ThemeStuck(first),
        HoleFound(first),
        ThemeReopened(first),
        DroppedThemeReview(first),
        LevelChanged(Level.B1, Level.B2),
        MapFinished(),
    ]
    await make_learner(pool, content)
    async with learner_tx(pool, contents, TG, T0) as tx:
        shown = [cards.effect_screen(tx, effect, cause=cause) for effect in effects for cause in CAUSES]
    for screen in shown:
        assert screen is not None
        accepted(screen)
        assert "<b>" in screen.text.split("\n")[0], screen.text  # the news in bold, first


async def test_help_folds_how_long_a_level_takes_under_its_own_title():
    folded = re.findall(r"<blockquote expandable>(.*?)</blockquote>", texts_ru.HELP, re.DOTALL)
    assert len(folded) == 1 and TITLE.fullmatch(folded[0].split("\n")[0])
    assert all(figure in folded[0] for figure in ("40", "3,5", "11", "100–200", "6–30"))  # the figures it held
