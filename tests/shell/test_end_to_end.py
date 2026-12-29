"""A scripted learner lives 30 learner-days through the real dispatcher, sender, worker tick and outbox drain."""

import logging
import re
from dataclasses import dataclass, field, replace
from datetime import timedelta
from typing import Any

from aiogram.methods import AnswerCallbackQuery

from coach.content.model import INTERESTS, PlacementQuestion
from coach.engine import session
from coach.engine.adopt import full
from coach.engine.codec import notebook_from_json, notebook_to_json
from coach.engine.levels import Level
from coach.engine.notebook import PASSED_STATES, Answer, AnswerKind, DayState, Outcome, Purpose, ThemeState
from coach.engine.session import next_request
from coach.engine.streak import give_freeze
from coach.flow.days import next_boundary
from coach.render import texts_ru
from coach.render.callbacks import Ans
from coach.store.content import get_exercise, placement_pool

DAYS = 30
GAP = timedelta(minutes=1)  # between two actions, so that no two transactions share an instant
MAX_TAPS = 80  # in one burst; more means the script is going round in circles
DONT_KNOW = 9
SILENT = {*range(8, 16), 21}  # 8 days with no answer (notice after 3, quiet after 7, §17); day 21: blocked
OFFER_REPLIES = ("d:0", "u:0", "x:en:0")  # stay at his level; no level-up check now; explanations stay Russian
REPLAY: dict[str, Any] = {  # each logged call, replayed from its name and arguments alone
    "begin_day": lambda nb, m, a: session.begin_day(nb, m)[0],
    "next_request": lambda nb, m, a: session.next_request(nb, m)[0],
    "skip_open": lambda nb, m, a: session.skip_open(nb, m),
    "extras_now": lambda nb, m, a: session.extras_now(nb)[0],
    "extras_later": lambda nb, m, a: session.extras_later(nb),
    "one_more": lambda nb, m, a: session.one_more(nb, m)[0],
    "start_test_out": lambda nb, m, a: session.start_test_out(nb, m, a["theme_id"])[0],
    "answer_level_up_offer": lambda nb, m, a: session.answer_level_up_offer(nb, m, a["accept"])[0],
    "too_hard": lambda nb, m, a: session.too_hard(nb, m)[0],
    "too_easy": lambda nb, m, a: session.too_easy(nb, m)[0],
    "answer_move_down": lambda nb, m, a: session.answer_move_down(nb, m, a["accept"])[0],
    "after_pass": lambda nb, m, a: session.after_pass(nb, a["theme_id"], a["repeat"]),
    "set_questions": lambda nb, m, a: session.set_questions(nb, a["n"], fast_start=a["fast_start"]),
    "start_setting_today": lambda nb, m, a: session.start_setting_today(nb, m),
    "set_paused": lambda nb, m, a: session.set_paused(nb, a["paused"]),
    "set_level": lambda nb, m, a: session.set_level(nb, m, Level(a["level"]))[0],
    "set_repeat": lambda nb, m, a: session.set_repeat(nb, a["theme_id"], a["repeat"]),
    "give_freeze": lambda nb, m, a: replace(nb, streak=give_freeze(nb.streak)[0]),  # friends: the invite reward
    "record_answer": lambda nb, m, a: session.record_answer(
        nb,
        m,
        Answer(
            theme_id=a["theme_id"],
            kind=AnswerKind(a["kind"]),
            outcome=Outcome(a["outcome"]),
            chosen_tag=a["chosen_tag"],
            exercise_kind=a["exercise_kind"],
            late=a["late"],
            serial=a["serial"],
            heard=a.get("heard", False),
        ),
    )[0],
}


def replayed(rows: list[dict[str, Any]], tmap: Any) -> Any:
    """His notebook rebuilt from the engine-call log alone, as plan 3 will rebuild it to undo a faulty answer.
    A KeyError names a call that cannot be replayed: a flow changed the notebook without logging the call, or without
    its arguments."""
    nb: Any = None
    for row in rows:
        args = row["args"]
        if row["name"] == "new_notebook":
            marks = {theme_id: ThemeState(state) for theme_id, state in args["marks"].items()}
            nb = session.new_notebook(Level(args["level"]), tmap, marks=marks)
        else:
            nb = REPLAY[row["name"]](nb, tmap, args)
    return nb


@dataclass
class Life:
    uid: int = 4242
    mark: int = 0  # the last message id before today's notification; older messages are not looked at
    answers: int = 0  # answers outside test-outs and level-up checks, for the right/wrong pattern
    tapped: set[tuple[int, str]] = field(default_factory=set)
    want: set[str] = field(default_factory=lambda: {"test_out"})  # one-off actions not done yet
    keep_time: str = ""  # his notification time before the change, HHMM
    reachable: set[int] = field(default_factory=set)
    today: dict[int, DayState] = field(default_factory=dict)  # each learner-day's DayState at its end
    items: dict[str, PlacementQuestion] = field(default_factory=dict)
    notices: int = 0
    quieted: int = 0
    paused_on: int | None = None


async def fetch(h: Any, sql: str, *args: Any) -> list[dict[str, Any]]:
    async with h.pool.connection() as conn:
        return await (await conn.execute(sql, args)).fetchall()


async def learner(h: Any, life: Life) -> dict[str, Any]:
    [row] = await fetch(
        h,
        "select l.*, n.body from coach.learner l left join coach.notebook n on n.learner_id = l.id"
        " where l.tg_user_id = %s",
        life.uid,
    )
    return row


async def assert_one_open_question_a_day(h: Any, life: Life) -> None:
    rows = await fetch(
        h,
        "select s.learner_day from coach.sent s join coach.learner l on l.id = s.learner_id"
        " where l.tg_user_id = %s and s.answered_at is null and not s.expired"
        " group by s.learner_day having count(*) > 1",
        life.uid,
    )
    assert rows == [], f"two open questions on one learner-day: {rows}"


async def assert_nothing_older_is_open(h: Any, life: Life) -> None:
    rows = await fetch(
        h,
        "select s.serial from coach.sent s join coach.learner l on l.id = s.learner_id"
        " where l.tg_user_id = %s and s.learner_day < l.day - 1 and s.answered_at is null and not s.expired",
        life.uid,
    )
    assert rows == [], f"questions from before yesterday neither answered nor expired: {rows}"


def copies(h: Any, life: Life, serial: int) -> int:
    """Messages carrying the question: its options, Rule or Report (its explanation is the same message, edited)."""
    own = re.compile(rf"(a|r|rp):{serial}(:\d+)?")
    return sum(any(own.fullmatch(b) for b in shown.buttons) for shown in h.chat(life.uid))


async def tap(h: Any, life: Life, message_id: int, data: str) -> list[Any]:
    h.clock.set(h.clock() + GAP)
    life.tapped.add((message_id, data))
    calls = await h.tap(life.uid, data, message_id=message_id)
    answers = [m for m in calls if isinstance(m, AnswerCallbackQuery)]
    assert len(answers) == 1, f"the tap {data} was answered {len(answers)} times"
    await assert_one_open_question_a_day(h, life)
    return answers


async def say(h: Any, life: Life, text: str) -> None:
    h.clock.set(h.clock() + GAP)
    await h.say(life.uid, text)
    await assert_one_open_question_a_day(h, life)


def onboarding_choice(fresh: list[str]) -> str | None:
    """§7 as he walks it: English, not sure of his level, general sentences, 3 a day, Berlin, the time offered first."""
    values = {b.split(":", 2)[2]: b for b in fresh if b.startswith("o:") and not b.endswith(":custom")}
    for wanted in ("en", "unsure", "3"):
        if wanted in values:
            return values[wanted]
    if any(v in INTERESTS for v in values):  # toggle "general", then Done
        return values.get("general") or values.get("done")
    zones = [v for v in values if "/" in v]
    if zones:
        return values["Europe/Berlin" if "Europe/Berlin" in zones else zones[0]]
    return next(iter(values.values()), None)


async def placement_choice(h: Any, life: Life, fresh: list[str]) -> str:
    """Right up to B1, "I don't know" above: the test places him at B1 (§10)."""
    [run] = await fetch(
        h,
        "select r.open_item from coach.placement_run r join coach.learner l on l.id = r.learner_id"
        " where l.tg_user_id = %s and r.finished_at is null",
        life.uid,
    )
    question = life.items[run["open_item"]]
    option = DONT_KNOW
    if question.item.level <= Level.B1:
        option = next(i for i, o in enumerate(question.options) if o.right)
    return next(b for b in fresh if b.startswith("pl:") and b.rsplit(":", 1)[1] == str(option))


async def answer_choice(h: Any, life: Life, fresh: list[str]) -> str:
    """Right on his first 5 answers (the test-out offer on day 2, §11), then wrong on every 4th; runs right."""
    serial = Ans.unpack(next(b for b in fresh if b.startswith("a:"))).s
    [row] = await fetch(
        h,
        "select s.purpose, s.exercise_id from coach.sent s join coach.learner l on l.id = s.learner_id"
        " where l.tg_user_id = %s and s.serial = %s",
        life.uid,
        serial,
    )
    async with h.pool.connection() as conn:
        exercise = await get_exercise(conn, row["exercise_id"])
    right = True
    if Purpose(row["purpose"]) not in (Purpose.TEST_OUT, Purpose.LEVEL_UP_CHECK):
        right = life.answers < 5 or life.answers % 4 != 0
        life.answers += 1
    return Ans(s=serial, o=next(i for i, o in enumerate(exercise.options) if o.right is right)).pack()


async def pick(h: Any, life: Life, buttons: list[str], fresh: list[str]) -> str | None:
    """What he taps on one message, or None. An offer is answered once: a message with a tapped button is done."""
    if any(b.startswith("o:") for b in fresh):
        return onboarding_choice(fresh)
    if any(b.startswith("pl:") for b in fresh):
        return await placement_choice(h, life, fresh)
    if any(b.startswith("a:") for b in fresh):
        return await answer_choice(h, life, fresh)
    times = [b for b in fresh if re.fullmatch(r"pf:[^:]+:\d{4}", b) and b.rsplit(":", 1)[1] != life.keep_time]
    if "time" in life.want and times:
        life.want.discard("time")
        return times[0]
    if len(fresh) == len(buttons):
        for b in fresh:
            if b.startswith("t:") and b.endswith(":1") == ("test_out" in life.want):  # take the first test-out
                life.want.discard("test_out")
                return b
            if (b.startswith("p:") and b.endswith(":1")) or b in OFFER_REPLIES:  # repeat a finished theme
                return b
    if "report" in life.want and (reports := [b for b in fresh if b.startswith("rp:")]):
        life.want.discard("report")
        return reports[0]
    if "n" in fresh:
        return "n"
    if "too_hard" in life.want and "h" in fresh:
        life.want.discard("too_hard")
        return "h"
    return None


async def act(h: Any, life: Life) -> None:
    """Tap what he sees, newest message first, until nothing is left for him to do."""
    for _ in range(MAX_TAPS):
        for shown in reversed(h.chat(life.uid)):
            if shown.message_id <= life.mark:
                return
            fresh = [b for b in shown.buttons if (shown.message_id, b) not in life.tapped]
            data = await pick(h, life, shown.buttons, fresh)
            if data is not None:
                answers = await tap(h, life, shown.message_id, data)
                if data.startswith("rp:"):
                    assert answers[0].text == texts_ru.TOAST_REPORT_TAKEN
                break
        else:
            return
    raise AssertionError(f"the script went round in circles; the last message: {h.last(life.uid)}")


async def note_reachable(h: Any, life: Life) -> None:
    row = await learner(h, life)
    awake = row["body"] is not None and not row["quiet"] and row["blocked_at"] is None
    if awake and not notebook_from_json(row["body"]).paused:
        life.reachable.add(row["day"])


async def end_of_day(h: Any, life: Life, day: int) -> None:
    row = await learner(h, life)
    nb = notebook_from_json(row["body"])  # the notebook loads ...
    next_request(nb, h.content.tmap)  # ... and the engine can go on with it
    assert nb.day == row["day"]
    if row["blocked_at"] is None and not row["quiet"]:
        assert row["day"] == day, f"day {day}: his notebook is on day {row['day']}"
    if row["day"] == day:
        life.today[day] = nb.today
    await assert_nothing_older_is_open(h, life)
    await assert_one_open_question_a_day(h, life)


async def live(h: Any, life: Life, day: int) -> None:
    """What he does on one learner-day, after the worker's notification."""
    if day in SILENT:
        return
    if day == 16:  # back after the silence, through the notice's "another time" (§17)
        notice = next((s for s in reversed(h.chat(life.uid)) if "x:missed:time" in s.buttons), None)
        assert notice is not None, "no 3-missed-days notice during the silence"
        life.keep_time = (await learner(h, life))["local_time"].strftime("%H%M")
        life.want.add("time")
        await tap(h, life, notice.message_id, "x:missed:time")
    elif day == 20:  # he blocks the bot instead of answering
        await h.member(life.uid, "kicked")
        return
    elif day == 22:  # unblocks, and Telegram's Restart sends /start
        await h.member(life.uid, "member")
        await say(h, life, "/start")
    elif day >= 26:  # silent until the next notice; then he pauses
        notice = next((s for s in h.chat(life.uid) if s.message_id > life.mark and "x:missed:pause" in s.buttons), None)
        if notice is not None and life.paused_on is None:
            await tap(h, life, notice.message_id, "x:missed:pause")
            life.paused_on = day
        return
    if day == 3:
        life.want.add("too_hard")  # on the day card (§12)
    if day == 4:
        life.want.add("report")  # his first explanation of the day
    await note_reachable(h, life)
    await act(h, life)
    assert not life.want, f"day {day}: the script could not do {life.want}"
    if day == 16:
        assert (await learner(h, life))["local_time"].strftime("%H%M") != life.keep_time


async def test_a_scripted_learner_lives_30_learner_days(harness: Any, caplog: Any) -> None:
    h, life = harness, Life()
    caplog.set_level(logging.ERROR)
    async with h.pool.connection() as conn:
        life.items = {q.item.id: q for q in await placement_pool(conn)}

    await say(h, life, "/start")
    await act(h, life)  # day 1: the start flow, placement, the first session, then questions a day, time and zone
    row = await learner(h, life)
    assert row["onboarding_step"] == "done"
    chat = h.chat(life.uid)
    time_screen = next(i for i, s in enumerate(chat) if any(b.startswith("o:time:") for b in s.buttons))
    question = next(i for i, s in enumerate(chat) if any(re.fullmatch(r"(a|r|rp):\d+(:\d+)?", b) for b in s.buttons))
    assert question < time_screen  # the first session comes before the settings
    assert row["setup_step"] is None
    await note_reachable(h, life)
    await end_of_day(h, life, 1)
    boundary = row["next_boundary_at"]

    for day in range(2, DAYS + 1):
        life.mark = max(shown.message_id for shown in h.chat(life.uid))
        h.clock.set(boundary + GAP)
        stats = await h.tick()  # the day's first question, the notice, quiet
        await h.drain()
        life.notices += stats.notices
        life.quieted += stats.quieted
        await note_reachable(h, life)
        await live(h, life, day)
        row = await learner(h, life)
        upcoming = row["next_boundary_at"]
        if upcoming <= h.clock():  # blocked or quiet: nobody advanced him, but his days go on
            upcoming = next_boundary(row["local_time"], row["zone"], boundary)
        h.clock.set(upcoming - timedelta(hours=3))
        await h.tick()  # a reminder, when one is due
        await h.drain()
        await end_of_day(h, life, day)
        boundary = upcoming

    for day in range(1, DAYS + 1):
        [first] = await fetch(
            h,
            "select min(s.serial) as serial from coach.sent s join coach.learner l on l.id = s.learner_id"
            " where l.tg_user_id = %s and s.learner_day = %s",
            life.uid,
            day,
        )
        if day not in life.reachable:
            assert first["serial"] is None, f"day {day}: a question while he was quiet, blocked or paused"
        elif first["serial"] is not None:
            assert copies(h, life, first["serial"]) == 1, f"day {day}: the first question was not sent once"
        else:  # the stock ran out: every planned slot of the day was skipped
            t = life.today[day]
            assert t.skipped == t.main_slots + t.side_slots, f"day {day}: slots were served, yet no question"
    final = full(notebook_from_json((await learner(h, life))["body"]), h.content.tmap)
    assert final.paused and life.paused_on is not None
    assert any(p.test_out_used and p.state in PASSED_STATES for p in final.progress.values())
    assert life.notices >= 2 and life.quieted >= 1
    [done] = await fetch(
        h,
        "select (select count(*) from coach.report r where r.learner_id = l.id) as reports,"
        " (select count(*) from coach.event e where e.learner_id = l.id and e.kind = 'too_hard') as too_hard"
        " from coach.learner l where l.tg_user_id = %s",
        life.uid,
    )
    assert (done["reports"], done["too_hard"]) == (1, 1)
    assert [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR] == []  # no exception anywhere
    log = await fetch(
        h,
        "select c.name, c.args from coach.engine_call c join coach.learner l on l.id = c.learner_id"
        " where l.tg_user_id = %s order by c.seq",
        life.uid,
    )
    assert notebook_to_json(replayed(log, h.content.tmap)) == notebook_to_json(final)  # the log alone rebuilds it
