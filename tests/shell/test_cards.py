import html
from dataclasses import replace

import pytest

from coach.engine.effects import LevelUpCheckOffer, MoveDownOffer
from coach.engine.levels import Level
from coach.engine.notebook import DayState, LevelUpCheck, SideKind, ThemeState, progress_of, with_progress
from coach.engine.session import answer_level_up_offer, new_notebook
from coach.engine.slots import day_slots
from coach.flow.out import BLUE, Button, Send
from coach.render import cards, markup, texts_ru
from coach.render.callbacks import Easy, Hard, More
from coach.store.learners import learner_tx
from tests.shell.conftest import T0, make_learner
from tests.shell.telegram_html import assert_telegram_html


async def render(pool, content, contents, nb, fn, **columns):
    await make_learner(pool, content, nb=nb, **columns)
    async with learner_tx(pool, contents, 1001, T0) as tx:
        return fn(tx)


def day_one(tmap):
    """Day 1, the 3 first-session questions answered, the first theme at 3 with one answer day."""
    nb = new_notebook(Level.B1, tmap)
    p = replace(progress_of(nb, nb.first_theme), counter=3, answer_days=frozenset({1}), main_answers=3)
    return replace(with_progress(nb, p), today=replace(nb.today, served_main=3, answered=3))


def active_pair(tmap, top, top_days):
    """Day 10 at 3 a day: the first theme at ``top`` on ``top_days``, a second B1 theme at 5 on days 9 and 10."""
    nb = new_notebook(Level.B1, tmap)
    first = nb.first_theme
    second = next(t.id for t in tmap.at(Level.B1) if t.id != first)
    nb = with_progress(nb, replace(progress_of(nb, first), counter=top, answer_days=top_days, main_answers=12))
    nb = with_progress(
        nb,
        replace(
            progress_of(nb, second),
            state=ThemeState.ACTIVE,
            started_on=9,
            counter=5,
            answer_days=frozenset({9, 10}),
            main_answers=5,
        ),
    )
    nb = replace(nb, day=10, first_theme_ends_on=None)
    return replace(nb, today=replace(day_slots(nb), served_main=2, served_side=1, answered=3)), first, second


async def test_the_day_card_on_day_one(pool, content, contents):
    nb = day_one(content.tmap)
    card = await render(pool, content, contents, nb, cards.day_card)
    assert card.text == "\n\n".join(
        [
            texts_ru.DAY_CARD_TITLE,
            "\n".join(
                [
                    texts_ru.DAY_CARD_DONE.format(done=3),
                    texts_ru.DAY_CARD_STREAK.format(days=1),
                    texts_ru.DAY_CARD_FREEZES.format(freezes=1),  # close_day preview: day 1 done earns a freeze (§17)
                ]
            ),
            "\n".join(
                [
                    texts_ru.DAY_CARD_PROGRESS.format(
                        title=html.escape(content.title(nb.first_theme)), bar=markup.bar(3, 15), counter=3, top=15
                    ),
                    texts_ru.DAY_CARD_DAYS_TO_GO.format(days=4),  # max(5 - 1, ceil(12 / max(1, 3 // 1)))
                ]
            ),
            texts_ru.DAY_CARD_TOMORROW.format(time="21:40"),
        ]
    )
    assert_telegram_html(card.text)


@pytest.mark.parametrize(
    "top, top_days, highest, days",
    [
        (9, frozenset({6, 7, 8, 9, 10}), "first", 6),  # max(5 - 5, ceil(6 / max(1, 2 // 2)))
        (13, frozenset({9, 10}), "first", 3),  # max(5 - 2, ceil(2 / 1)): the 5-day minimum decides
        (4, frozenset({9, 10}), "second", 10),  # the theme with the highest counter: 5 → max(3, 10)
    ],
)
async def test_days_to_go(pool, content, contents, top, top_days, highest, days):
    nb, first, second = active_pair(content.tmap, top, top_days)
    card = await render(pool, content, contents, nb, cards.day_card)
    theme, counter = (first, top) if highest == "first" else (second, 5)
    progress = texts_ru.DAY_CARD_PROGRESS.format(
        title=html.escape(content.title(theme)), bar=markup.bar(counter, 15), counter=counter, top=15
    )
    assert f"{progress}\n{texts_ru.DAY_CARD_DAYS_TO_GO.format(days=days)}" in card.text.split("\n\n")


@pytest.mark.parametrize(
    "per_day, today, recent, shown",
    [
        (1, {"main_slots": 1, "overflow_slots": 1, "served_main": 1, "answered": 1}, (), True),  # overflow review
        (1, {"side_slots": 1, "served_side": 1, "answered": 1}, (SideKind.REVIEW,), True),  # side-slot review
        (1, {"main_slots": 1, "served_main": 1, "answered": 1}, (), False),  # a main question
        (
            3,
            {"main_slots": 2, "side_slots": 1, "overflow_slots": 1, "served_main": 2, "served_side": 1, "answered": 3},
            (),
            False,
        ),  # not at 1 a day
    ],
)
async def test_the_review_line_at_one_question_a_day(pool, content, contents, per_day, today, recent, shown):
    nb = replace(
        new_notebook(Level.B1, content.tmap),
        questions_per_day=per_day,
        day=20,
        first_theme_ends_on=None,
        recent_side=recent,
        today=DayState(**today),
    )
    card = await render(pool, content, contents, nb, cards.day_card)
    assert (texts_ru.DAY_CARD_REVIEWS_AT_ONE in card.text.split("\n")) is shown  # §16


@pytest.mark.parametrize(
    "level, changes, expected",
    [
        (Level.B1, {}, [More, Hard, Easy]),
        (Level.A0, {}, [More, Easy]),  # §12: "Too hard" hidden at A0
        (Level.B1, {"move_down_offered": True}, [More, Easy]),  # a second tap would do nothing (Task 5)
        (Level.C1, {}, [More, Hard]),  # §12: "Too easy" hidden at C1
        (Level.B1, {"level_up_check": LevelUpCheck()}, [More, Hard]),  # a check stands
    ],
)
async def test_the_buttons_follow_the_predicates(pool, content, contents, level, changes, expected):
    nb = replace(new_notebook(level, content.tmap), **changes)
    card = await render(pool, content, contents, nb, cards.day_card)
    assert [b.data for row in card.rows for b in row] == [c().pack() for c in expected]


@pytest.mark.parametrize("case", ["down", "down shown today", "up", "up running"])
async def test_the_standing_offer_is_shown_once_a_day(pool, content, contents, case):
    nb = new_notebook(Level.B1, content.tmap)
    if case.startswith("down"):
        nb = replace(nb, move_down_offered=True)
    else:
        nb = replace(nb, level_up_check=LevelUpCheck())
    if case == "up running":
        nb, _ = answer_level_up_offer(nb, content.tmap, True)  # its question is open: no offer to show
    offer_day = 1 if case == "down shown today" else 0

    def both(tx):
        return cards.standing_offer(tx), {
            "down": cards.effect_screen(tx, MoveDownOffer(Level.A2), cause="level_finished"),
            "up": cards.effect_screen(tx, LevelUpCheckOffer(Level.B2), cause="level_finished"),
        }

    outs, screens = await render(pool, content, contents, nb, both, offer_day=offer_day)
    expected = {
        "down": [Send(screens["down"], marks={"offer_day": 1})],
        "up": [Send(screens["up"], marks={"offer_day": 1})],
    }.get(case, [])
    assert outs == expected  # a standing offer shows once a learner-day


async def test_the_day_card_says_when_the_extras_still_wait(pool, content, contents):
    # §11 "A mistake costs two": the last planned answer earned 2 extras; the card says so and its first button,
    # More (which serves owed extras first, Task 24), is labelled for them
    nb = day_one(content.tmap)
    nb = replace(nb, today=replace(nb.today, extras_theme=nb.first_theme, extras_left=2))
    card = await render(pool, content, contents, nb, cards.day_card)
    assert card.text.split("\n\n")[1].split("\n")[:2] == [  # the first lines under the title
        texts_ru.DAY_CARD_DONE.format(done=3),
        texts_ru.DAY_CARD_EXTRAS_WAITING.format(left=2),
    ]
    assert card.rows[0] == (Button(texts_ru.BUTTON_EXTRAS, More().pack(), colour=BLUE),)
