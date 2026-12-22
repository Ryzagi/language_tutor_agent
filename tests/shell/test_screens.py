import html
from dataclasses import replace
from typing import Any

import pytest
from aiogram.methods import AnswerCallbackQuery

from coach.content.model import Content
from coach.engine.levels import Level
from coach.engine.notebook import Notebook, Origin, TagHit, ThemeState, with_progress
from coach.engine.plan import queue
from coach.engine.reviews import start_reviews
from coach.engine.rules import RULES
from coach.engine.session import new_notebook
from coach.flow import screens
from coach.flow.out import Button, Out, Screen, Send
from coach.render import markup, texts_ru
from coach.render.callbacks import Misc
from coach.render.callbacks import TestOut as TestOutData  # pytest would try to collect a name starting "Test"
from coach.store.learners import learner_tx
from tests.shell.conftest import T0, make_learner

TG = 1001
CREDITS = Misc(k="credits", v="1").pack()


def ids(content: Content, level: Level) -> list[str]:
    return [theme.id for theme in content.tmap.at(level)]


def edit(nb: Notebook, theme_id: str, **fields: Any) -> Notebook:
    return with_progress(nb, replace(nb.progress[theme_id], **fields))


def escaped(content: Content, theme_id: str) -> str:
    return html.escape(content.title(theme_id))


def datas(out: Out) -> list[str]:
    assert isinstance(out, Send)
    return [button.data for row in out.screen.rows for button in row]


async def shown(pool, contents, screen) -> list[Out]:
    async with learner_tx(pool, contents, TG, T0) as tx:
        assert tx is not None
        return await screen(tx)


async def test_plan_shows_level_progress_gaps_themes_and_test_out_buttons(pool, content, contents):
    b1, a2 = ids(content, Level.B1), ids(content, Level.A2)
    nb = edit(new_notebook(Level.B1, content.tmap), b1[0], counter=9, main_answers=9)  # the first theme, active
    nb = edit(nb, a2[0], state=ThemeState.HOLE)
    nb = edit(nb, a2[1], state=ThemeState.ACTIVE, origin=Origin.HOLE, counter=4, started_on=1)
    nb = edit(nb, b1[1], state=ThemeState.PAUSED, counter=6, paused_on=1)
    nb = with_progress(nb, start_reviews(nb.progress[b1[2]], 1))  # passed
    nb = edit(nb, b1[4], test_out_used=True)
    nb = edit(nb, b1[5], state=ThemeState.CHECKED)
    await make_learner(pool, content, nb=nb)
    (plan,) = await shown(pool, contents, screens.plan)
    lines = [
        texts_ru.PLAN_LEVEL.format(level="B1"),
        texts_ru.PLAN_MASTERED.format(level="B1", passed=1, total=len(b1)),  # §13: checked themes apart
        texts_ru.PLAN_CHECKED.format(count=1),
        texts_ru.PLAN_GAPS.format(count=2, levels="A2"),  # a hole and an active hole
        texts_ru.PLAN_ACTIVE_LINE.format(
            title=escaped(content, b1[0]), bar=markup.bar(9, RULES.pass_at), counter=9, target=RULES.pass_at
        ),
        texts_ru.PLAN_ACTIVE_LINE.format(
            title=escaped(content, a2[1]), bar=markup.bar(4, RULES.pass_at), counter=4, target=RULES.pass_at
        ),
        texts_ru.PLAN_PAUSED_LINE.format(title=escaped(content, b1[1]), counter=6, target=RULES.pass_at),
        *(texts_ru.PLAN_NEXT_LINE.format(title=escaped(content, t)) for t in queue(nb, content.tmap)[:3]),
        texts_ru.PLAN_PACE,  # §16: the time per level lives in /help and on this screen
    ]
    assert [line for line in lines if line not in plan.screen.text] == []
    # "I know this" where can_test_out allows it: his level, active or in the plan, attempt unused; never above B1
    assert datas(plan) == [TestOutData(th=t, v=1).pack() for t in (b1[0], b1[3], b1[6])]


async def test_stats_with_no_mistakes(pool, content, contents):
    await make_learner(pool, content)
    assert await shown(pool, contents, screens.stats) == [Send(Screen(texts_ru.STATS_NONE))]


async def test_stats_ranks_the_top_families_of_the_last_two_weeks(pool, content, contents):
    tag_of: dict[str, str] = {}  # one tag per family, in map order
    for level in Level:
        for theme in content.tmap.at(level):
            for tag in theme.tags:
                tag_of.setdefault(content.tmap.family(tag), tag)
    (fa, ta), (fb, tb), (fc, tc) = list(tag_of.items())[:3]
    in_theme = ids(content, Level.B1)[0]
    days = [(tc, fc, 6), (ta, fa, 18), (tb, fb, 19), (ta, fa, 19), (tc, fc, 15), (tb, fb, 20), (ta, fa, 20)]
    hits = tuple(TagHit(tag, family, content.tmap.owner(tag), in_theme, day) for tag, family, day in days)
    await make_learner(pool, content, nb=replace(new_notebook(Level.B1, content.tmap), day=20, tag_hits=hits))
    (stats,) = await shown(pool, contents, screens.stats)
    lines = [  # day 6 is 14 days before day 20: outside tag_window_days (§12), so fc has 1
        texts_ru.STATS_LINE.format(rank=rank, title=escaped(content, content.tmap.owner(tag)), hits=n)
        for rank, (tag, n) in enumerate([(ta, 3), (tb, 2), (tc, 1)], start=1)
    ]
    positions = [stats.screen.text.find(line) for line in lines]
    assert -1 not in positions and positions == sorted(positions)
    assert stats.screen.text.startswith(texts_ru.STATS_TITLE)


async def test_help_carries_the_credits_button_and_credits_answer_it(pool, content, contents):
    await make_learner(pool, content)
    button = Button(texts_ru.HELP_BUTTON_CREDITS, CREDITS)
    assert await shown(pool, contents, screens.help) == [Send(Screen(texts_ru.HELP, rows=((button,),)))]
    assert await shown(pool, contents, screens.credits) == [Send(Screen(texts_ru.CREDITS))]
    assert "/menu" in texts_ru.HELP  # the one command, and under it every button of the menu by its word
    assert all(
        word in texts_ru.HELP
        for word in ("Вопрос на сегодня", "План тем", "Статистика", "Профиль", "Друзья", "Мои слова")
    )


async def test_plan_stats_help_and_credits_through_the_bot(harness):
    await make_learner(harness.pool, harness.content)
    await harness.say(TG, "/plan")
    assert texts_ru.PLAN_LEVEL.format(level="B1") in harness.last(TG).text
    await harness.say(TG, "/stats")
    assert harness.last(TG).text == texts_ru.STATS_NONE
    await harness.say(TG, "/help")
    help_ = harness.last(TG)
    assert (help_.text, help_.buttons) == (texts_ru.HELP, [CREDITS])
    methods = await harness.tap(TG, CREDITS, message_id=help_.message_id)
    assert any(isinstance(m, AnswerCallbackQuery) for m in methods)
    assert harness.last(TG).text == texts_ru.CREDITS


@pytest.mark.parametrize("command", ["/plan", "/stats"])
async def test_a_command_mid_onboarding_returns_the_current_step(harness, command):
    await make_learner(harness.pool, harness.content, onboarding_step="interests")
    await harness.say(TG, "/start")
    step = harness.last(TG)
    await harness.say(TG, command)
    assert (harness.last(TG).text, harness.last(TG).buttons) == (step.text, step.buttons)
    await harness.say(TG, "/help")
    assert harness.last(TG).text == texts_ru.HELP  # /help always works
