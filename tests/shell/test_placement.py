import html
from dataclasses import replace

import pytest
from aiogram.methods import AnswerCallbackQuery, EditMessageText

from coach.content.model import PlacementQuestion
from coach.engine import placement as P
from coach.engine.levels import Level
from coach.engine.notebook import Notebook, Outcome, ThemeState, progress_of, with_progress
from coach.engine.session import new_notebook
from coach.flow import placement
from coach.flow.out import Edit, Out, Send, Toast
from coach.render import markup, texts_ru
from coach.render.callbacks import Onb, Plc
from coach.store import placement_runs
from coach.store.content import placement_pool
from coach.store.learners import Learner, NewLearner, learner_tx
from coach.store.placement_runs import Run
from tests.shell.conftest import T0, make_learner
from tests.shell.telegram_html import assert_telegram_html

UID = 1001
OLD = [Toast(texts_ru.TOAST_OLD_BUTTON)]
QUESTIONS = ("1", "3", "5", "10")  # the questions-a-day screen's choices


async def newcomer(pool, contents, declared: Level | None = None) -> None:
    """He signed up and reached the level step: no notebook yet."""
    async with learner_tx(pool, contents, UID, T0, create=NewLearner(chat_id=UID, language_code="ru")) as tx:
        assert tx is not None and tx.nb is None
        tx.update(onboarding_step="level", declared_level=declared)


async def start_run(pool, contents, kind: str = "first") -> list[Out]:
    async with learner_tx(pool, contents, UID, T0) as tx:
        assert tx is not None
        return await placement.begin(tx, T0, kind=kind)


async def open_run(pool, contents) -> Run:
    async with learner_tx(pool, contents, UID, T0) as tx:
        assert tx is not None
        run = await placement_runs.open_run(tx)
    assert run is not None
    return run


async def learner_now(pool, contents) -> tuple[Learner, Notebook | None]:
    async with learner_tx(pool, contents, UID, T0) as tx:
        assert tx is not None
        return tx.learner, tx.nb


async def questions(conn) -> dict[str, PlacementQuestion]:
    return {q.item.id: q for q in await placement_pool(conn)}


def pick(question: PlacementQuestion, how: str) -> int:
    return 9 if how == "idk" else next(i for i, o in enumerate(question.options) if o.right)


async def walk(pool, contents, how: str, count: int = 10) -> tuple[list[str], list[list[Out]]]:
    """Answers `count` questions of his open run, one transaction per tap, all on message 50."""
    items: list[str] = []
    outs: list[list[Out]] = []
    for _ in range(count):
        async with learner_tx(pool, contents, UID, T0) as tx:
            assert tx is not None
            run = await placement_runs.open_run(tx)
            assert run is not None and run.open_item is not None
            question = (await questions(tx.conn))[run.open_item]
            items.append(run.open_item)
            outs.append(await placement.answer(tx, T0, run.id, len(run.pl.answers) + 1, pick(question, how), 50))
    return items, outs


def data(out: Send | Edit) -> list[str]:
    return [b.data for row in out.screen.rows for b in row]


def asked(run_id: int, n: int) -> list[str]:  # four options, then "I don't know"
    return [Plc(r=run_id, q=n, o=o).pack() for o in (0, 1, 2, 3, 9)]


def menu(run_id: int, *choices: int) -> list[str]:
    return [Plc(r=run_id, q=0, o=o).pack() for o in choices]


def calibration(n: int) -> str:
    """The title of question ``n``: the calibration line and its bar of ten cells."""
    return f"{texts_ru.PLACEMENT_QUESTION.format(n=n, total=10)}\n{markup.bar(n, 10)}"


async def test_begin_opens_calibration_1_of_10_on_an_unbiased_prior(pool, contents):
    await newcomer(pool, contents, declared=Level.C1)
    (send,) = await start_run(pool, contents)
    run = await open_run(pool, contents)
    async with pool.connection() as conn:
        question = (await questions(conn))[run.open_item]
    learner, _ = await learner_now(pool, contents)
    assert isinstance(send, Send) and send.sent_serial is None
    assert texts_ru.PLACEMENT_QUESTION.format(n=1, total=10) in send.screen.text
    assert send.screen.text == "\n\n".join([calibration(1), markup.quote(markup.sentence(question.sentence))])
    assert_telegram_html(send.screen.text)
    assert data(send) == asked(run.id, 1)
    assert (run.kind, run.pl, question.held_back) == ("first", P.start(None), False)  # never start(C1)
    assert learner.onboarding_step == "placement"


async def test_an_option_too_long_for_a_button_lists_the_options_answered_by_letter(pool, contents):
    async with pool.connection() as conn:
        await conn.execute(
            "update coach.placement_item"
            " set body = jsonb_set(body, '{options,1,text}', to_jsonb('a wrong option & far too long <to fit>'::text))"
        )
    await newcomer(pool, contents)
    (send,) = await start_run(pool, contents)
    run = await open_run(pool, contents)
    async with pool.connection() as conn:
        question = (await questions(conn))[run.open_item]
    lettered = [f"<b>{letter}</b>  {html.escape(o.text)}" for letter, o in zip("ABCD", question.options)]
    sentence = markup.quote(markup.sentence(question.sentence))
    assert send.screen.text == "\n\n".join([calibration(1), sentence, "\n".join(lettered)])
    assert [[b.text for b in row] for row in send.screen.rows] == [["A", "B", "C", "D"], [texts_ru.BUTTON_DONT_KNOW]]
    assert data(send) == asked(run.id, 1)
    assert_telegram_html(send.screen.text)


async def test_ten_answers_then_the_result_and_questions_a_day(pool, contents):
    await newcomer(pool, contents)
    await start_run(pool, contents)
    items, outs = await walk(pool, contents, "right")
    async with pool.connection() as conn:
        by_id = await questions(conn)
        run_row = await (await conn.execute("select finished_at, result_level from coach.placement_run")).fetchone()
        events = await (await conn.execute("select kind from coach.event where kind = 'placement_finished'")).fetchall()
        logged = await (await conn.execute("select name from coach.engine_call")).fetchall()
    assert len(set(items)) == 10 and not any(by_id[i].held_back for i in items)  # §10: a third kept for retakes
    for n, step in enumerate(outs[:9], start=2):
        (edit,) = step
        assert isinstance(edit, Edit) and edit.message_id == 50
        assert texts_ru.PLACEMENT_QUESTION.format(n=n, total=10) in edit.screen.text
        assert edit.screen.text.startswith(calibration(n) + "\n\n")
    result, settings = outs[9]
    assert isinstance(result, Edit) and result.message_id == 50  # the tapped message becomes the result
    assert texts_ru.PLACEMENT_RESULT.format(level="C1") in result.screen.text
    assert texts_ru.PLACEMENT_MISSED_HEADER not in result.screen.text
    assert result.screen.text.endswith("\n\n" + texts_ru.ONB_SETTINGS_LEFT)
    assert settings.sent_serial is None and data(settings) == [Onb(k="questions", v=n).pack() for n in QUESTIONS]
    learner, nb = await learner_now(pool, contents)
    assert (learner.onboarding_step, learner.last_placement_at) == ("questions", T0)  # no question before the setup
    assert nb is not None and nb.level is Level.C1
    below = [by_id[i].item.theme_id for i in items if by_id[i].item.level < Level.C1]
    assert below and all(nb.progress[t].state is ThemeState.CHECKED_ONCE for t in below)  # §10 marks apply
    assert run_row == {"finished_at": T0, "result_level": 5}
    assert len(events) == 1 and {"name": "new_notebook"} in logged


@pytest.mark.parametrize("declared, how, placed", [(Level.B2, "idk", Level.A0), (Level.C1, "right", Level.C1)])
async def test_the_test_wins_and_the_result_names_a_declared_level_it_overrules(pool, contents, declared, how, placed):
    await newcomer(pool, contents, declared=declared)
    await start_run(pool, contents)
    items, outs = await walk(pool, contents, how)
    text = outs[-1][0].screen.text
    _, nb = await learner_now(pool, contents)
    assert nb is not None and nb.level is placed  # the test's result is his level
    named = texts_ru.PLACEMENT_DECLARED.format(declared=declared.label, level=placed.label)
    assert (named in text) is (declared is not placed)
    async with pool.connection() as conn:
        by_id = await questions(conn)
    missed = [next(o for o in by_id[i].options if o.right) for i in items] if how == "idk" else []
    assert all(html.escape(o.why_ru) in text for o in missed)  # §10: a line for each question he missed
    assert (texts_ru.PLACEMENT_MISSED_HEADER in text) is bool(missed)
    assert_telegram_html(text)


@pytest.mark.parametrize("count, folded", [(1, False), (2, False), (3, True)])
async def test_the_missed_questions_fold_once_they_take_more_than_two_lines(pool, contents, count, folded):
    await newcomer(pool, contents)
    await start_run(pool, contents)
    items, _ = await walk(pool, contents, "idk", count=count)
    run = await open_run(pool, contents)
    async with learner_tx(pool, contents, UID, T0) as tx:
        outs = await placement.answer(tx, T0, run.id, 0, 1, 70)  # start from the estimate so far
    text = outs[0].screen.text
    async with pool.connection() as conn:
        by_id = await questions(conn)
    lines = []
    for item in items:  # in the order asked: the sentence with its gap, the right answer in bold, and why
        right = next(o for o in by_id[item].options if o.right)
        sentence, answer, why = (
            markup.sentence(by_id[item].sentence),
            html.escape(right.text),
            html.escape(right.why_ru),
        )
        lines.append(texts_ru.PLACEMENT_MISSED_LINE.format(sentence=sentence, right=answer, why=why))
        assert f"<b>{answer}</b>" in lines[-1]
    assert markup.section(texts_ru.PLACEMENT_MISSED_HEADER, lines, fold_over=2) in text.split("\n\n")
    assert ("<blockquote expandable>" in text) is folded
    assert_telegram_html(text)


async def test_a_retake_uses_only_items_he_has_not_seen(pool, contents):
    await newcomer(pool, contents)
    await start_run(pool, contents)
    first, _ = await walk(pool, contents, "idk")
    await start_run(pool, contents, kind="retake")
    again, _ = await walk(pool, contents, "idk")
    assert len(set(first) | set(again)) == 20


async def test_a_tap_on_the_question_before_the_open_one_edits_it_forward(pool, contents):
    await newcomer(pool, contents)
    await start_run(pool, contents)
    await walk(pool, contents, "right", count=2)  # questions 1 and 2 answered; 3 is open
    run = await open_run(pool, contents)
    async with learner_tx(pool, contents, UID, T0) as tx:
        lost = await placement.answer(tx, T0, run.id, 2, 0, 60)  # a doubled tap, or the edit to 3 was lost
        older = await placement.answer(tx, T0, run.id, 1, 0, 60)
        ahead = await placement.answer(tx, T0, run.id, 4, 0, 60)
        other = await placement.answer(tx, T0, run.id + 1, 3, 0, 60)
    (edit,) = lost
    assert isinstance(edit, Edit) and edit.message_id == 60
    assert texts_ru.PLACEMENT_QUESTION.format(n=3, total=10) in edit.screen.text
    assert data(edit) == asked(run.id, 3)
    assert older == ahead == other == OLD
    assert await open_run(pool, contents) == run  # nothing was recorded


async def test_resume_with_answers_offers_continue_and_the_estimate(pool, contents):
    await newcomer(pool, contents)
    await start_run(pool, contents)
    await walk(pool, contents, "idk", count=3)
    run = await open_run(pool, contents)
    async with learner_tx(pool, contents, UID, T0) as tx:
        (offer,) = await placement.resume(tx, T0)
        (back,) = await placement.answer(tx, T0, run.id, 0, 0, 70)
    assert data(offer) == menu(run.id, 0, 1)
    assert offer.screen.rows[1][0].text == texts_ru.PLACEMENT_BTN_ESTIMATE.format(level="A1")
    assert isinstance(back, Edit) and back.message_id == 70 and data(back) == asked(run.id, 4)
    async with learner_tx(pool, contents, UID, T0) as tx:
        outs = await placement.answer(tx, T0, run.id, 0, 1, 70)
    learner, nb = await learner_now(pool, contents)
    assert isinstance(outs[0], Edit) and texts_ru.PLACEMENT_RESULT.format(level="A1") in outs[0].screen.text
    assert nb is not None and nb.level is Level.A1  # the estimate rounded down, not result()
    assert learner.onboarding_step == "questions" and outs[-1].sent_serial is None  # the setup, no question
    assert data(outs[-1]) == [Onb(k="questions", v=n).pack() for n in QUESTIONS]


async def test_resume_with_no_answers_can_start_at_the_declared_level(pool, contents, content):
    await newcomer(pool, contents, declared=Level.B2)
    await start_run(pool, contents)
    run = await open_run(pool, contents)
    async with learner_tx(pool, contents, UID, T0) as tx:
        (offer,) = await placement.resume(tx, T0)
        outs = await placement.answer(tx, T0, run.id, 0, 2, 70)
    assert data(offer) == menu(run.id, 0, 2, 3)
    assert offer.screen.rows[1][0].text == texts_ru.PLACEMENT_BTN_DECLARED.format(level="B2")
    assert texts_ru.PLACEMENT_CHOSEN.format(level="B2") in outs[0].screen.text
    _, nb = await learner_now(pool, contents)
    assert nb is not None and nb.level is Level.B2
    lower = {p.state for p in nb.progress.values() if content.tmap.get(p.theme_id).level < Level.B2}
    assert lower == {ThemeState.ASSUMED_KNOWN}  # no marks


async def test_resume_with_no_answers_can_pick_a_level(pool, contents):
    await newcomer(pool, contents)
    await start_run(pool, contents)
    run = await open_run(pool, contents)
    async with learner_tx(pool, contents, UID, T0) as tx:
        (offer,) = await placement.resume(tx, T0)
        (back,) = await placement.answer(tx, T0, run.id, 0, 0, 70)
        (levels,) = await placement.answer(tx, T0, run.id, 0, 3, 70)
        outs = await placement.answer(tx, T0, run.id, 0, 12, 70)
    assert data(offer) == menu(run.id, 0, 3)  # nothing declared: no "start at" button
    assert data(back) == asked(run.id, 1)
    assert data(levels) == menu(run.id, *range(10, 16))  # A0 to C1, never C2 (§10)
    assert texts_ru.PLACEMENT_CHOSEN.format(level="A2") in outs[0].screen.text
    _, nb = await learner_now(pool, contents)
    assert nb is not None and nb.level is Level.A2


@pytest.mark.parametrize(
    "level, a0_done, how, result, after, note",
    [
        (Level.B1, False, "right", Level.C1, Level.C1, ""),
        (Level.A0, False, "idk", Level.A0, Level.A0, "same"),
        (Level.B1, True, "idk", Level.A0, Level.B1, "done"),  # A0 finished: can_set_level refuses it
    ],
)
async def test_a_retake_applies_its_result_only_when_the_level_may_be_set(
    pool, contents, content, level, a0_done, how, result, after, note
):
    nb = new_notebook(level, content.tmap)
    if a0_done:
        for theme in content.tmap.at(Level.A0):
            nb = with_progress(nb, replace(progress_of(nb, theme.id), state=ThemeState.CHECKED))
    await make_learner(pool, content, nb=nb)
    await start_run(pool, contents, kind="retake")
    _, outs = await walk(pool, contents, how)
    learner, placed = await learner_now(pool, contents)
    text = outs[-1][0].screen.text
    applied = after is not level
    lines = {
        "same": texts_ru.PLACEMENT_RETAKE_SAME.format(level=result.label),
        "done": texts_ru.PLACEMENT_RETAKE_DONE.format(level=result.label, current=level.label),
    }
    assert placed is not None and placed.level is after
    assert texts_ru.PLACEMENT_RETAKE_RESULT.format(level=result.label) in text
    assert lines.get(note, "") in text
    assert len(outs[-1]) == (2 if applied else 1)  # the result, then present_effects' LevelChanged message
    assert not any(p.state is ThemeState.CHECKED_ONCE for p in placed.progress.values())  # a retake's marks are ignored
    assert (learner.onboarding_step, learner.last_placement_at) == ("done", T0)
    async with pool.connection() as conn:
        cur = await conn.execute("select count(*) as n from coach.engine_call where name = 'set_level'")
        assert await cur.fetchone() == {"n": int(applied)}
        cur = await conn.execute("select data from coach.event where kind = 'level_changed'")
        changed = [{"old": int(level), "new": int(after), "cause": "retake"}] if applied else []
        assert [row["data"] for row in await cur.fetchall()] == changed


async def test_a_placement_tap_goes_through_the_bot(harness):
    await newcomer(harness.pool, harness.contents)
    await start_run(harness.pool, harness.contents)
    run = await open_run(harness.pool, harness.contents)
    calls = await harness.tap(UID, Plc(r=run.id, q=1, o=9).pack(), message_id=50)
    assert [type(c) for c in calls] == [AnswerCallbackQuery, EditMessageText]
    assert calls[0].text is None and calls[1].message_id == 50
    assert [b.callback_data for row in calls[1].reply_markup.inline_keyboard for b in row] == asked(run.id, 2)


@pytest.mark.parametrize(
    "how, outcome, state", [("own", Outcome.WRONG, ThemeState.HOLE), ("idk", Outcome.DONT_KNOW, ThemeState.SUSPECT)]
)
async def test_a_miss_below_the_result_marks_its_theme(pool, contents, content, how, outcome, state):
    # §10: "I don't know" is its own kind of answer; a miss below the final level marks the theme suspect, and a hole
    # at once when he chose a wrong option whose tag that theme owns
    await newcomer(pool, contents)
    await start_run(pool, contents)
    run = await open_run(pool, contents)
    async with pool.connection() as conn:
        first = (await questions(conn))[run.open_item]
    own = next(
        i for i, o in enumerate(first.options) if not o.right and content.tmap.owner(o.tag) == first.item.theme_id
    )
    async with learner_tx(pool, contents, UID, T0) as tx:
        await placement.answer(tx, T0, run.id, 1, own if how == "own" else 9, 50)
    (recorded,) = (await open_run(pool, contents)).pl.answers
    assert (recorded.outcome, recorded.chosen_tag) == (outcome, first.options[own].tag if how == "own" else None)
    await walk(pool, contents, "right", count=9)  # one miss on a B1 question, then 9 right: placed at C1
    _, nb = await learner_now(pool, contents)
    assert nb is not None and first.item.level < nb.level
    assert nb.progress[first.item.theme_id].state is state
