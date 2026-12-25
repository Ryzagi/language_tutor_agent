import html
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

import pytest
from aiogram.methods import AnswerCallbackQuery

from coach.content.model import Content
from coach.engine.levels import Level
from coach.engine.notebook import Notebook, Origin, Streak, TagHit, ThemeState, with_progress
from coach.engine.plan import queue
from coach.engine.reviews import start_reviews
from coach.engine.rules import RULES
from coach.engine.session import new_notebook
from coach.flow import daily, screens
from coach.flow.out import Button, Edit, Out, Screen, Send, Toast
from coach.render import markup, texts_ru
from coach.render.callbacks import Misc
from coach.render.callbacks import TestOut as TestOutData  # pytest would try to collect a name starting "Test"
from coach.store import stock
from coach.store.learners import learner_tx
from tests.shell.conftest import T0, make_learner

TG = 1001
HELP = texts_ru.HELP.format(language="английского")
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


def other_themes(content: Content, nb: Notebook) -> tuple[list[str], list[str]]:
    """The themes of a fresh B1 notebook the plan names (the active one and the next three), and the others."""
    b1 = ids(content, Level.B1)
    named = [nb.first_theme, *queue(nb, content.tmap)[:3]]
    assert len(b1) == 7 and set(named) <= set(b1)  # all seven may be tested out: more than the plan gives buttons
    return named, [theme_id for theme_id in b1 if theme_id not in named]


def themes_page(value: Any) -> str:
    return Misc(k="themes", v=str(value)).pack()


async def test_plan_with_many_themes_to_test_out_names_its_own_and_leaves_the_others_to_one_button(
    pool, content, contents
):
    """A button for every theme of a level was dozens of buttons under the plan (founder, 2026-12-24)."""
    nb = new_notebook(Level.B1, content.tmap)
    await make_learner(pool, content, nb=nb)
    named, others = other_themes(content, nb)
    (plan,) = await shown(pool, contents, screens.plan)
    assert datas(plan) == [*(TestOutData(th=t, v=1).pack() for t in named), themes_page(0)]
    assert all(escaped(content, t) in plan.screen.text for t in named)  # each button's theme is one the text names
    assert (
        plan.screen.rows[-1][0].text == texts_ru.PLAN_OTHER_THEMES_BUTTON.format(count=len(others)) == "Другие темы: 3"
    )


async def test_the_other_themes_are_a_list_in_pages_that_turns_in_its_own_message(pool, content, contents, monkeypatch):
    monkeypatch.setattr(screens, "_THEMES_PER_PAGE", 2)
    nb = new_notebook(Level.B1, content.tmap)
    await make_learner(pool, content, nb=nb)
    _, others = other_themes(content, nb)

    def page(n: int, turn: list[tuple[str, int]]) -> Screen:
        themes = others[(n - 1) * 2 : n * 2]
        rows = [(Button(content.title(t), TestOutData(th=t, v=1).pack()),) for t in themes]
        rows.append(tuple(Button(label, themes_page(to)) for label, to in turn))
        return Screen(texts_ru.PLAN_THEMES + "\n" + texts_ru.WORDS_PAGE.format(page=n, pages=2), tuple(rows))

    async def tapped(value: Any) -> list[Out]:
        return await shown(pool, contents, lambda tx: screens.plan_themes(tx, str(value), 55))

    first, second = page(1, [(texts_ru.BUTTON_PLAN_THEMES_MORE, 2)]), page(2, [(texts_ru.BUTTON_PLAN_THEMES_BACK, 1)])
    assert await tapped(0) == [Send(first)]  # the plan's button: a new message, the plan stays above it
    assert await tapped(2) == [Edit(55, second)]  # a page button turns the tapped message
    assert await tapped(1) == [Edit(55, first)]
    assert await tapped(9) == [Edit(55, second)]  # a page the list no longer has: its last one
    for value in ("x", "-1", "", "1.5", "²"):  # "²" is a digit to str.isdigit and no number to int
        assert await tapped(value) == [Toast(texts_ru.TOAST_OLD_BUTTON)]


async def test_a_short_list_of_other_themes_has_no_pages_and_none_left_is_an_old_button(pool, content, contents):
    nb = new_notebook(Level.B1, content.tmap)
    await make_learner(pool, content, nb=nb)
    _, others = other_themes(content, nb)
    (listed,) = await shown(pool, contents, lambda tx: screens.plan_themes(tx, "0", None))
    assert isinstance(listed, Send) and listed.screen.text == texts_ru.PLAN_THEMES
    assert datas(listed) == [TestOutData(th=t, v=1).pack() for t in others]  # no row of page buttons
    async with learner_tx(pool, contents, TG, T0) as tx:  # one theme's attempt used: six left, each on the plan
        tx.nb = edit(tx.nb, others[0], test_out_used=True)
    (plan,) = await shown(pool, contents, screens.plan)
    assert themes_page(0) not in datas(plan) and len(datas(plan)) == 6
    assert await shown(pool, contents, lambda tx: screens.plan_themes(tx, "1", 55)) == [
        Toast(texts_ru.TOAST_OLD_BUTTON)
    ]


async def test_a_theme_of_the_list_starts_its_test_out_through_the_bot(harness):
    nb = new_notebook(Level.B1, harness.content.tmap)
    await make_learner(harness.pool, harness.content, nb=nb)
    _, others = other_themes(harness.content, nb)
    await harness.say(TG, "/plan")
    plan = harness.last(TG)
    await harness.tap(TG, themes_page(0), message_id=plan.message_id)
    listed = harness.last(TG)
    assert listed.message_id != plan.message_id and listed.text == texts_ru.PLAN_THEMES
    assert listed.labels == [harness.content.title(t) for t in others]
    await harness.tap(TG, listed.buttons[1], message_id=listed.message_id)
    question = harness.last(TG)
    assert question.text.startswith(texts_ru.RUN_COUNTER.format(n=1, total=5))
    async with learner_tx(harness.pool, harness.contents, TG, T0) as tx:
        assert tx.nb.test_out is not None and tx.nb.test_out.theme_id == others[1]


def numbers(out: Out) -> list[str]:
    """The lines of the statistics' block of numbers, under its title."""
    assert isinstance(out, Send) and out.screen.rows == ()
    title, block, *_ = out.screen.text.split("\n\n")
    assert title == texts_ru.STATS_TITLE
    return block.split("\n")


async def answer_next(pool, contents, at: datetime, pick: str) -> None:
    """His next question served and answered: ``pick`` is "right", "wrong" or "dont_know"."""
    async with learner_tx(pool, contents, TG, at) as tx:
        (q,) = [o for o in await daily.serve_next(tx, at) if isinstance(o, Send) and o.sent_serial is not None]
        sent = await stock.get_sent(tx, q.sent_serial)
    options = sent.exercise.options
    option = 9 if pick == "dont_know" else next(i for i, o in enumerate(options) if o.right is (pick == "right"))
    async with learner_tx(pool, contents, TG, at + timedelta(seconds=30)) as tx:
        await daily.answer(tx, tx.now, sent.serial, option, 10)


async def test_stats_of_a_new_learner_say_something_before_his_first_answer(pool, content, contents):
    """A learner opened her statistics three times on her first evening and read one line about mistakes
    (2026-12-23)."""
    nb = new_notebook(Level.B1, content.tmap)
    await make_learner(pool, content, nb=nb)
    (stats,) = await shown(pool, contents, screens.stats)
    b1 = ids(content, Level.B1)
    assert numbers(stats) == [
        texts_ru.STATS_NO_ANSWERS,
        texts_ru.DAY_CARD_STREAK.format(days=0),
        texts_ru.PLAN_MASTERED.format(level="B1", passed=0, total=len(b1)),
    ]
    progress = texts_ru.DAY_CARD_PROGRESS.format(
        title=escaped(content, nb.first_theme), bar=markup.bar(0, RULES.pass_at), counter=0, top=RULES.pass_at
    )
    assert stats.screen.text.split("\n\n")[2:] == [progress, texts_ru.STATS_NONE]
    assert texts_ru.STATS_MISTAKES_TITLE not in stats.screen.text  # no heading over an empty list


async def test_stats_count_his_answers_today_and_in_all_with_the_share_right(pool, content, contents):
    await make_learner(pool, content, nb=new_notebook(Level.B1, content.tmap))
    for minute, pick in enumerate(["right", "wrong", "dont_know"]):  # "I don't know" is an answer that is not right
        await answer_next(pool, contents, T0 + timedelta(minutes=minute), pick)
    (stats,) = await shown(pool, contents, screens.stats)
    assert numbers(stats)[:2] == [
        texts_ru.STATS_TODAY.format(answers=3, right=1),
        texts_ru.STATS_TOTAL.format(answers=3, right=1, share=33),
    ]
    assert "Сегодня: ответов <b>3</b>, верных <b>1</b>" in stats.screen.text
    assert "Всего: ответов <b>3</b>, верных <b>1</b> (33%)" in stats.screen.text
    async with pool.connection() as conn:  # the right answer was to a question of an earlier day
        await conn.execute("update coach.sent set learner_day = 0 where outcome = 'right'")
        await conn.execute("update coach.sent set answered_at = null, outcome = null where outcome = 'dont_know'")
    (stats,) = await shown(pool, contents, screens.stats)
    assert numbers(stats)[:2] == [  # a question not answered is not counted
        texts_ru.STATS_TODAY.format(answers=1, right=0),
        texts_ru.STATS_TOTAL.format(answers=2, right=1, share=50),
    ]


async def test_stats_count_only_his_own_answers(pool, content, contents):
    await make_learner(pool, content, nb=new_notebook(Level.B1, content.tmap))
    await answer_next(pool, contents, T0, "right")
    await make_learner(pool, content, tg_user_id=TG + 1, nb=new_notebook(Level.B1, content.tmap))
    async with learner_tx(pool, contents, TG + 1, T0) as tx:
        (stats,) = await screens.stats(tx)
    assert numbers(stats)[0] == texts_ru.STATS_NO_ANSWERS


@pytest.mark.parametrize("answered, days", [(2, 4), (3, 5)])  # 3 planned a day: today is in it once the set is done
async def test_stats_show_the_streak_with_today_in_it_once_the_set_is_done(pool, content, contents, answered, days):
    nb = replace(new_notebook(Level.B1, content.tmap), streak=Streak(current=4, longest=6))
    nb = replace(nb, day=7, today=replace(nb.today, served_main=answered, answered=answered))
    await make_learner(pool, content, nb=nb)
    (stats,) = await shown(pool, contents, screens.stats)
    assert texts_ru.DAY_CARD_STREAK.format(days=days) in numbers(stats)


async def test_stats_show_every_active_theme_with_its_bar_and_the_themes_learned(pool, content, contents):
    b1 = ids(content, Level.B1)
    nb = edit(new_notebook(Level.B1, content.tmap), b1[0], counter=9, main_answers=9)
    nb = edit(nb, b1[1], state=ThemeState.ACTIVE, started_on=3, counter=2, main_answers=2)
    nb = edit(nb, b1[2], state=ThemeState.PASSED_DROPPED)
    await make_learner(pool, content, nb=replace(nb, day=5))
    (stats,) = await shown(pool, contents, screens.stats)
    assert texts_ru.PLAN_MASTERED.format(level="B1", passed=1, total=len(b1)) in numbers(stats)
    bars = [
        texts_ru.DAY_CARD_PROGRESS.format(
            title=escaped(content, theme_id), bar=markup.bar(counter, RULES.pass_at), counter=counter, top=RULES.pass_at
        )
        for theme_id, counter in [(b1[0], 9), (b1[1], 2)]  # by the day each started
    ]
    assert stats.screen.text.split("\n\n")[2:4] == bars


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
    assert stats.screen.text.split("\n\n")[-1] == "\n".join([texts_ru.STATS_MISTAKES_TITLE, *lines])  # the last block
    assert texts_ru.STATS_NONE not in stats.screen.text


async def test_help_carries_the_credits_button_and_credits_answer_it(pool, content, contents):
    await make_learner(pool, content)
    button = Button(texts_ru.HELP_BUTTON_CREDITS, CREDITS)
    assert await shown(pool, contents, screens.help) == [Send(Screen(HELP, rows=((button,),)))]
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
    assert harness.last(TG).text.startswith(texts_ru.STATS_TITLE + "\n\n" + texts_ru.STATS_NO_ANSWERS)
    assert harness.last(TG).text.endswith(texts_ru.STATS_NONE)
    await harness.say(TG, "/help")
    help_ = harness.last(TG)
    assert (help_.text, help_.buttons) == (HELP, [CREDITS])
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
    assert harness.last(TG).text == HELP  # /help always works
