"""A learner lives through a whole course of two levels: through the real dispatcher, worker and outbox, from /start to
the end of its map and three weeks past it."""

import logging
from datetime import timedelta

import pytest
from aiogram.methods import AnswerCallbackQuery

from coach.engine.codec import notebook_from_json, notebook_to_json
from coach.engine.levels import Level
from coach.engine.notebook import PASSED_STATES
from coach.flow.days import next_boundary
from coach.render import texts_ru
from coach.render.callbacks import Ans
from coach.store.content import get_exercise
from tests.shell.conftest import T0
from tests.shell.courses import load_courses
from tests.shell.test_end_to_end import replayed
from tests.shell.test_onboarding import UID, onb

GAP = timedelta(minutes=1)
AFTER = 21  # the days he goes on once the map is done
MAX_DAYS = 120
SETUP = [
    ("greeting", "go"),
    ("interests", "general"),
    ("interests", "done"),
    ("level", "beginner"),
    ("questions", "5"),
    ("zone", "Europe/Moscow"),
    ("time", "0900"),
]


async def fetch(h, sql, *args):
    async with h.pool.connection() as conn:
        return await (await conn.execute(sql, args)).fetchall()


async def row(h):
    [found] = await fetch(
        h,
        "select l.*, n.body from coach.learner l left join coach.notebook n on n.learner_id = l.id"
        " where l.tg_user_id = %s",
        UID,
    )
    return found


async def tap(h, message_id, data):
    h.clock.set(h.clock() + GAP)
    calls = await h.tap(UID, data, message_id=message_id)
    assert len([m for m in calls if isinstance(m, AnswerCallbackQuery)]) == 1, data


async def right_answer(h, serial):
    [sent] = await fetch(h, "select exercise_id from coach.sent where serial = %s", serial)
    async with h.pool.connection() as conn:
        ex = await get_exercise(conn, sent["exercise_id"])
    return Ans(s=serial, o=next(i for i, o in enumerate(ex.options) if o.right)).pack()


async def day(h, since, tapped):
    """Every question of the day answered right, every offer of repeating or testing taken."""
    for _ in range(80):
        for shown in reversed([s for s in h.chat(UID) if s.message_id > since]):
            fresh = [b for b in shown.buttons if (shown.message_id, b) not in tapped]
            question = next((b for b in fresh if b.startswith("a:")), None)
            if question is not None:
                data = await right_answer(h, Ans.unpack(question).s)
            elif len(fresh) == len(shown.buttons):
                data = next((b for b in fresh if b == "n" or (b[:2] in ("p:", "t:", "u:") and b.endswith(":1"))), None)
            else:
                data = None
            if data is not None:
                tapped.add((shown.message_id, data))
                await tap(h, shown.message_id, data)
                break
        else:
            return
    raise AssertionError(f"the script went round in circles; the last message: {h.last(UID)}")


@pytest.mark.parametrize("lang", ["es", "zh"])
async def test_the_whole_life_of_a_course_of_two_levels(harness, caplog, lang):
    h, tapped = harness, set()
    caplog.set_level(logging.ERROR)
    content = (await load_courses(h.pool, T0, "es", "zh", per_theme=60)).of(lang)
    await h.say(UID, "/start")
    for step in [SETUP[0], ("language", lang), *SETUP[1:]]:
        await tap(h, h.last(UID).message_id, onb(*step))
    boundary, since, told = None, 0, None
    for n in range(1, MAX_DAYS):
        await day(h, since, tapped)
        found = await row(h)
        nb = notebook_from_json(found["body"])
        assert set(nb.progress) <= set(content.tmap.themes) and nb.level <= Level.A1
        if told is None and nb.map_finished_told:
            told = n
        if told is not None and n >= told + AFTER:
            break
        boundary = found["next_boundary_at"]
        if boundary <= h.clock():
            boundary = next_boundary(found["local_time"], found["zone"], h.clock())
        since = max(s.message_id for s in h.chat(UID))
        h.clock.set(boundary + GAP)
        await h.tick()
        await h.drain()
    assert told is not None
    chat = [s.text for s in h.chat(UID)]
    end = next(i for i, text in enumerate(chat) if texts_ru.MAP_FINISHED in text)
    assert not any("A2" in text for text in chat[end:]), "nothing speaks of a level the course has not"
    assert len([t for t in chat if texts_ru.MAP_FINISHED in t]) == 1
    assert all(nb.progress[theme_id].state in PASSED_STATES for theme_id in content.tmap.themes)
    sent = await fetch(
        h, "select e.lang, count(*) as n from coach.sent s join coach.exercise e on e.id = s.exercise_id group by 1"
    )
    assert [s["lang"] for s in sent] == [lang]
    for screen in ("plan", "stats", "profile", "words", "help"):  # each still opens
        await h.say(UID, "/menu")
        await h.tap(UID, f"mn:{screen}", message_id=h.last(UID).message_id)
    assert [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR] == []
    log = await fetch(h, "select name, args from coach.engine_call order by seq")
    assert notebook_to_json(replayed(log, content.tmap)) == notebook_to_json(nb)
