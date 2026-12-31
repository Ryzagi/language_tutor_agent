"""My words: a glossed word joins the learner's list with its exercise's first explanation, and is reviewed as a
flashcard at growing intervals."""

from dataclasses import replace
from datetime import UTC, datetime, time, timedelta
from typing import Any

import pytest
from aiogram.methods import AnswerCallbackQuery, EditMessageText, SendMessage

from coach.content.model import Exercise, ExerciseKind, Option
from coach.engine.levels import Level
from coach.engine.session import new_notebook
from coach.flow import daily
from coach.flow.out import Send
from coach.render import markup, texts_en, texts_ru
from coach.render import words as render
from coach.render.callbacks import Ans, Menu, More, Next, Wd
from coach.store import words
from coach.store.learners import learner_tx
from coach.store.words import INTERVALS, Word, split_gloss
from tests.shell.conftest import T0, make_learner
from tests.shell.telegram_html import assert_telegram_html

UID = 1001
DAY = timedelta(days=1)
BOTH = pytest.mark.parametrize("code, t", [("ru", texts_ru), ("en", texts_en)])
OPEN, GO, LIST = Menu(k="words").pack(), Wd(k="go").pack(), Wd(k="list").pack()


async def fetch(pool: Any, sql: str, *params: Any) -> list[dict[str, Any]]:
    async with pool.connection() as conn:
        return await (await conn.execute(sql, params)).fetchall()


async def stored(pool: Any) -> list[dict[str, Any]]:
    return await fetch(pool, "select * from coach.word order by id")


async def reviews(pool: Any) -> list[dict[str, Any]]:
    return [
        r["data"] for r in await fetch(pool, "select data from coach.event where kind = 'words_review' order by id")
    ]


async def fill(pool: Any, learner_id: int, n: int, *, due_day: int = 1, first: int = 1, **columns: Any) -> None:
    """``n`` words of his, word1 on, all due on ``due_day`` and none from an exercise that still exists."""
    values = {"stage": 0, "learned": False, **columns}
    async with pool.connection() as conn:
        for i in range(first, first + n):
            await conn.execute(
                "insert into coach.word (learner_id, word, translation, added_at, due_day, stage, learned)"
                " values (%s, %s, %s, %s, %s, %s, %s)",
                (learner_id, f"word{i}", f"слово{i}", T0, due_day, values["stage"], values["learned"]),
            )


async def gloss_all(pool: Any, gloss: str | None) -> None:
    async with pool.connection() as conn:
        await conn.execute("update coach.exercise set body = jsonb_set(body, '{gloss}', to_jsonb(%s::text))", (gloss,))


async def no_gloss(pool: Any) -> None:
    async with pool.connection() as conn:
        await conn.execute("update coach.exercise set body = jsonb_set(body, '{gloss}', 'null')")


async def answer_question(harness: Any, option: int = 9) -> tuple[str, int]:
    """Today's open or next question answered; the tap's data and the message it was in."""
    await harness.say(UID, "/today")
    question = harness.last(UID)
    serial = next(Ans.unpack(b).s for b in question.buttons if b.startswith("a:"))
    data = Ans(s=serial, o=option).pack()
    await harness.tap(UID, data, message_id=question.message_id)
    return data, question.message_id


def toasts(calls: list[Any]) -> list[str | None]:
    return [c.text for c in calls if isinstance(c, AnswerCallbackQuery)]


async def opened(harness: Any) -> Any:
    """The list, opened from the menu."""
    await harness.say(UID, "/menu")
    menu = harness.last(UID)
    await harness.tap(UID, OPEN, message_id=menu.message_id)
    shown = harness.last(UID)
    assert shown.message_id == menu.message_id  # in the menu's place
    return shown


async def tap(harness: Any, shown: Any, key: str) -> Any:
    """The button of ``shown`` with this key tapped; the message as it is then."""
    [data] = [b for b in shown.buttons if b.startswith("wd:") and Wd.unpack(b).k == key]
    await harness.tap(UID, data, message_id=shown.message_id)
    return next(s for s in harness.chat(UID) if s.message_id == shown.message_id)


# The word joins the list


@pytest.mark.parametrize("option", [0, 1, 2, 9])
async def test_a_word_joins_once_with_the_first_explanation_whatever_he_answered(harness, option):
    learner = await make_learner(harness.pool, harness.content)
    await gloss_all(harness.pool, "tenant — тот, кто снимает жильё")
    data, message_id = await answer_question(harness, option)
    [word] = await stored(harness.pool)
    assert (word["learner_id"], word["word"], word["translation"]) == (learner.id, "tenant", "тот, кто снимает жильё")
    assert (word["stage"], word["due_day"], word["learned"], word["reviewed_at"]) == (0, 2, False, None)
    [sent] = await fetch(harness.pool, "select exercise_id from coach.sent")
    assert word["exercise_id"] == sent["exercise_id"] and word["added_at"] == T0
    async with harness.pool.connection() as conn:
        await conn.execute("delete from coach.word")
    await harness.tap(UID, data, message_id=message_id)  # the old explanation again
    assert await stored(harness.pool) == []


async def test_the_same_word_from_a_second_exercise_changes_nothing(harness):
    await make_learner(harness.pool, harness.content)
    await gloss_all(harness.pool, "tenant — жилец")
    await answer_question(harness)
    before = await stored(harness.pool)
    await gloss_all(harness.pool, "  TENANT   —  съёмщик ")
    await answer_question(harness)
    assert len(await fetch(harness.pool, "select 1 from coach.sent where answered_at is not null")) == 2
    assert await stored(harness.pool) == before


async def test_an_exercise_without_a_word_adds_none(harness):
    await make_learner(harness.pool, harness.content)
    await no_gloss(harness.pool)
    await answer_question(harness)
    assert await stored(harness.pool) == []


async def test_two_learners_keep_the_same_word_each(pool, content, contents):
    for uid in (UID, 2002):
        await make_learner(pool, content, tg_user_id=uid)
        async with learner_tx(pool, contents, uid, T0) as tx:
            await words.add(tx, exercise(gloss="tank — танк", id=1))
    assert len(await stored(pool)) == 2


@pytest.mark.parametrize(
    "gloss, parts",
    [
        ("tank — танк", ("tank", "танк")),
        ("  Give  Up —   сдаваться \n", ("Give Up", "сдаваться")),
        ("tank: танк", None),
        ("tank — ", None),
        (" — танк", None),
    ],
)
def test_a_gloss_is_read_as_a_word_and_its_translation(gloss, parts):
    assert split_gloss(gloss) == parts


# The schedule


async def due_word(tx: Any) -> Word:
    word = await words.next_due(tx)
    assert word is not None
    return word


async def on_day(tx: Any, day: int) -> None:
    tx.nb = replace(tx.nb, day=day)


async def test_known_after_every_interval_is_learned_and_never_due_again(pool, content, contents):
    learner = await make_learner(pool, content)
    await fill(pool, learner.id, 1, due_day=2)
    async with learner_tx(pool, contents, UID, T0) as tx:
        day, waited = 2, []
        for _ in INTERVALS:
            await on_day(tx, day - 1)
            assert await words.next_due(tx) is None
            await on_day(tx, day)
            word = await due_word(tx)
            await words.review(tx, word, True)
            [after] = await words.page(tx, 0, 15)
            waited.append(after.due_day - day)
            day = after.due_day
        assert waited == [1, 3, 7, 21, 60]
        assert (after.stage, after.learned) == (5, False)  # the review after the 60 days is still to come
        await on_day(tx, day)
        await words.review(tx, await due_word(tx), True)
        [after] = await words.page(tx, 0, 15)
        assert (after.stage, after.learned) == (6, True)
        await on_day(tx, day + 1000)
        assert await words.next_due(tx) is None and await words.counts(tx) == words.Counts(1, 0)
        await on_day(tx, 1)


async def test_not_yet_from_a_late_stage_starts_over(pool, content, contents):
    learner = await make_learner(pool, content)
    await fill(pool, learner.id, 1, stage=4)
    async with learner_tx(pool, contents, UID, T0) as tx:
        await words.review(tx, await due_word(tx), False)
        [word] = await words.page(tx, 0, 15)
        assert (word.stage, word.due_day, word.learned) == (0, 2, False)
        await on_day(tx, 2)
        await words.review(tx, await due_word(tx), True)
        [word] = await words.page(tx, 0, 15)
        assert (word.stage, word.due_day) == (1, 3)
        await on_day(tx, 1)
    [row] = await stored(pool)
    assert row["reviewed_at"] == T0


async def test_a_word_is_due_when_his_day_opens_and_not_at_midnight_anywhere(harness):
    # Kiritimati, 14 hours ahead of UTC, his question at 09:00: his day opens at 19:00 UTC
    now = datetime(2026, 12, 7, 5, 0, tzinfo=UTC)  # 19:00 on his clock
    learner = await make_learner(
        harness.pool, harness.content, now=now, zone="Pacific/Kiritimati", local_time=time(9, 0)
    )
    await fill(harness.pool, learner.id, 1, due_day=2)
    for at, due in [
        (now, 0),
        (datetime(2026, 12, 7, 10, 1, tzinfo=UTC), 0),  # past his midnight
        (datetime(2026, 12, 7, 18, 59, tzinfo=UTC), 0),
        (datetime(2026, 12, 7, 19, 0, tzinfo=UTC), 1),  # 09:00: his question's time, before midnight in UTC
        (datetime(2026, 12, 8, 0, 1, tzinfo=UTC), 1),
    ]:
        harness.clock.set(at)
        assert (GO in (await opened(harness)).buttons) == bool(due), at


# The list


@BOTH
async def test_the_empty_list_says_where_words_come_from(harness, code, t):
    await make_learner(harness.pool, harness.content, language_code=code)
    shown = await opened(harness)
    assert (shown.text, shown.buttons) == (t.WORDS_NONE, [Wd(k="menu").pack()])
    back = await tap(harness, shown, "menu")
    assert back.text == t.MENU and OPEN in back.buttons


@BOTH
async def test_the_list_with_one_word_and_with_a_learned_one(harness, code, t):
    learner = await make_learner(harness.pool, harness.content, language_code=code)
    await fill(harness.pool, learner.id, 1, due_day=2)
    shown = await opened(harness)
    head = f"{t.WORDS_TITLE}\n{t.WORDS_COUNTS_NONE_DUE.format(total=1)}"
    assert shown.text == f"{head}\n\n<b>word1</b> — слово1"
    assert shown.buttons == [Wd(k="menu").pack()]
    await fill(harness.pool, learner.id, 1, first=2, learned=True)
    await fill(harness.pool, learner.id, 1, first=3)
    shown = await opened(harness)
    head = f"{t.WORDS_TITLE}\n{t.WORDS_COUNTS.format(total=3, due=1)}"
    lines = ["<b>word3</b> — слово3", f"<b>word2</b> — слово2{t.WORDS_LEARNED}", "<b>word1</b> — слово1"]
    assert shown.text == "\n\n".join([head, "\n".join(lines)])
    assert shown.labels == [t.BUTTON_WORDS_REVIEW.format(n=1), t.BUTTON_WORDS_MENU]


async def test_sixteen_words_take_two_pages(harness):
    learner = await make_learner(harness.pool, harness.content)
    await fill(harness.pool, learner.id, 16, due_day=2)
    first = await opened(harness)
    assert first.text.count("<b>word") == 15 and "word16<" in first.text and "word1<" not in first.text
    assert first.buttons == [Wd(k="list", i=1).pack(), Wd(k="menu").pack()]
    second = await tap(harness, first, "list")
    assert "word1<" in second.text and second.text.count("<b>word") == 1
    assert texts_ru.WORDS_PAGE.format(page=2, pages=2) in second.text
    assert second.buttons == [Wd(k="list", i=0).pack(), Wd(k="menu").pack()]
    for page in (99, -3):  # a page the list no longer has
        await harness.tap(UID, Wd(k="list", i=page).pack(), message_id=first.message_id)
        assert "<b>word" in harness.last(UID).text


# A review


def exercise(
    *, gloss: str, kind: ExerciseKind = ExerciseKind.FILL_GAP, full: str = "He is <in>.", id: int = 0
) -> Exercise:
    options = tuple(
        Option(text, right, None if right else "x", "", "") for text, right in [("is", True), ("be", False)]
    )
    return Exercise(id, "k", "th", kind, "general", False, "He ___ <in>.", full, options, None, gloss, None)


def test_the_front_shows_the_sentence_as_the_explanation_does_and_never_its_translation():
    word = Word(7, "R&D", "отдел", 1, 0, 3, False)
    front = render.front_screen(word, exercise(gloss="R&D — отдел"), 1, 2, 0, texts_ru)
    assert_telegram_html(front.text)
    assert "<b>R&amp;D</b>" in front.text and "отдел" not in front.text
    assert markup.quote(markup.correct_sentence("He ___ <in>.", "He is <in>.", "is")) in front.text
    assert front.rows[0][0].data == Wd(k="show", w=7, d=3, i=1, n=2, y=0).pack() and len(front.rows) == 1
    meaning = exercise(gloss="x — y", kind=ExerciseKind.PICK_MEANING, full="He is in. — Он в отделе.")
    front = render.front_screen(word, meaning, 1, 2, 0, texts_ru)
    assert "He is in." in front.text and "отделе" not in front.text


def test_a_word_from_a_reply_comes_with_what_was_said_before_it():
    """The word is often of the line he replied to: «flight» was shown with "Yes, but I am very tired." alone."""
    said = replace(
        exercise(gloss="flight — полёт", kind=ExerciseKind.PICK_REPLY, full="Yes, but I am <very> tired."),
        sentence="Did you have a good flight & a nap?",
    )
    front = render.front_screen(Word(7, "flight", "полёт", 1, 0, 3, False), said, 1, 2, 0, texts_ru)
    assert_telegram_html(front.text)
    quoted = "Did you have a good flight &amp; a nap?\n<b>Yes, but I am &lt;very&gt; tired.</b>"
    assert markup.quote(quoted) in front.text


@BOTH
async def test_a_full_review_in_one_message(harness, code, t):
    learner = await make_learner(harness.pool, harness.content, language_code=code)
    await fill(harness.pool, learner.id, 1, due_day=1)
    await fill(harness.pool, learner.id, 1, first=2, due_day=0)  # has waited longer
    [ex] = await fetch(harness.pool, "select id, body from coach.exercise order by id limit 1")
    async with harness.pool.connection() as conn:
        await conn.execute("update coach.word set exercise_id = %s where word = 'word1'", (ex["id"],))
    before = await fetch(harness.pool, "select body from coach.notebook")
    shown = await tap(harness, await opened(harness), "go")
    assert shown.text == f"{t.WORDS_CARD.format(i=1, n=2)}\n\n<b>word2</b>"  # its exercise is gone: the word alone
    assert shown.labels == [t.BUTTON_WORDS_SHOW]
    shown = await tap(harness, shown, "show")
    assert shown.text == f"{t.WORDS_CARD.format(i=1, n=2)}\n\n<b>word2</b> — слово2"
    assert shown.labels == [t.BUTTON_WORDS_KNOW, t.BUTTON_WORDS_NOT_YET]
    shown = await tap(harness, shown, "know")
    assert shown.text.startswith(f"{t.WORDS_CARD.format(i=2, n=2)}\n\n<b>word1</b>\n\n<blockquote><b>")
    assert await reviews(harness.pool) == []  # not over yet
    shown = await tap(harness, await tap(harness, shown, "show"), "no")
    assert shown.text == t.WORDS_DONE.format(reviewed=2, known=1)
    assert shown.buttons == [LIST]
    assert await reviews(harness.pool) == [{"reviewed": 2, "known": 1}]
    assert (await tap(harness, shown, "list")).text.startswith(t.WORDS_TITLE)
    assert await fetch(harness.pool, "select body from coach.notebook") == before  # his plan and streak never move
    assert len(harness.chat(UID)) == 1


async def test_more_than_ten_due_are_reviewed_ten_at_a_time(harness):
    learner = await make_learner(harness.pool, harness.content)
    await fill(harness.pool, learner.id, 12)
    shown = await opened(harness)
    assert texts_ru.BUTTON_WORDS_REVIEW.format(n=12) in shown.labels
    shown = await tap(harness, shown, "go")
    for i in range(1, 11):
        assert texts_ru.WORDS_CARD.format(i=i, n=10) in shown.text and f"<b>word{i}</b>" in shown.text
        shown = await tap(harness, await tap(harness, shown, "show"), "know")
    assert shown.text == texts_ru.WORDS_DONE.format(reviewed=10, known=10)
    assert shown.labels == [texts_ru.BUTTON_WORDS_REVIEW.format(n=2), texts_ru.BUTTON_WORDS_LIST]
    shown = await tap(harness, shown, "go")
    assert texts_ru.WORDS_CARD.format(i=1, n=2) in shown.text and "word11" in shown.text


async def test_a_second_tap_on_the_same_card_marks_nothing_and_leaves_the_next_card(harness):
    learner = await make_learner(harness.pool, harness.content)
    await fill(harness.pool, learner.id, 2)
    back = await tap(harness, await tap(harness, await opened(harness), "go"), "show")
    front = await tap(harness, back, "know")
    before = await stored(harness.pool)
    for data in back.buttons:  # «Знаю» again, then «Ещё нет»
        calls = await harness.tap(UID, data, message_id=back.message_id)
        assert toasts(calls) == [texts_ru.TOAST_OLD_BUTTON] and len(calls) == 1
    assert await stored(harness.pool) == before and harness.last(UID) == front


async def test_an_old_card_marks_nothing_once_the_word_was_answered_on_another_day(harness):
    learner = await make_learner(harness.pool, harness.content)
    await fill(harness.pool, learner.id, 1)
    front = await tap(harness, await opened(harness), "go")
    back = await tap(harness, front, "show")
    await tap(harness, back, "no")
    harness.clock.advance(DAY)  # the word is due again, by a new review
    before = await stored(harness.pool)
    assert toasts(await harness.tap(UID, back.buttons[0], message_id=back.message_id)) == [texts_ru.TOAST_OLD_BUTTON]
    await harness.tap(UID, front.buttons[0], message_id=front.message_id)  # an old front shows the list
    assert harness.last(UID).text.startswith(texts_ru.WORDS_TITLE)
    assert await stored(harness.pool) == before


async def test_a_card_left_open_overnight_still_marks_its_own_word(harness):
    learner = await make_learner(harness.pool, harness.content)
    await fill(harness.pool, learner.id, 1)
    back = await tap(harness, await tap(harness, await opened(harness), "go"), "show")
    harness.clock.advance(DAY)
    await tap(harness, back, "know")
    [word] = await stored(harness.pool)
    assert (word["stage"], word["due_day"]) == (1, 3)


async def test_a_card_of_a_word_learned_on_another_device(harness):
    learner = await make_learner(harness.pool, harness.content)
    await fill(harness.pool, learner.id, 1, stage=5)
    one = await tap(harness, await tap(harness, await opened(harness), "go"), "show")
    other = await tap(harness, await tap(harness, await opened(harness), "go"), "show")
    await tap(harness, other, "know")
    [word] = before = await stored(harness.pool)
    assert word["learned"]
    for data in one.buttons:
        calls = await harness.tap(UID, data, message_id=one.message_id)
        assert toasts(calls) == [texts_ru.TOAST_OLD_BUTTON]
    assert await stored(harness.pool) == before and len(await reviews(harness.pool)) == 1


async def test_a_review_ends_early_when_the_rest_was_answered_on_another_device(harness):
    learner = await make_learner(harness.pool, harness.content)
    await fill(harness.pool, learner.id, 3)
    back = await tap(harness, await tap(harness, await opened(harness), "go"), "show")
    async with harness.pool.connection() as conn:
        await conn.execute("update coach.word set due_day = 9 where word <> 'word1'")
    assert (await tap(harness, back, "know")).text == texts_ru.WORDS_DONE.format(reviewed=1, known=1)


async def test_old_buttons_with_nothing_due_or_not_his_or_unknown(harness):
    await make_learner(harness.pool, harness.content)
    other = await make_learner(harness.pool, harness.content, tg_user_id=2002)
    await fill(harness.pool, other.id, 1)
    [his] = before = await stored(harness.pool)
    await opened(harness)
    message_id = harness.last(UID).message_id
    await harness.tap(UID, GO, message_id=message_id)
    assert harness.last(UID).text == texts_ru.WORDS_NONE
    for key in ("know", "no", "nothing"):
        data = Wd(k=key, w=his["id"], d=his["due_day"], i=1, n=1).pack()
        assert toasts(await harness.tap(UID, data, message_id=message_id)) == [texts_ru.TOAST_OLD_BUTTON]
    assert await stored(harness.pool) == before


async def test_a_learner_in_onboarding_gets_the_old_button(harness):
    await make_learner(harness.pool, harness.content, onboarding_step="greeting")  # he deleted his data and came back
    for key in ("list", "menu", "go", "day", "show", "know", "no"):
        calls = await harness.tap(UID, Wd(k=key, w=1, d=1, i=1, n=1).pack(), message_id=3)
        assert toasts(calls) == [texts_ru.TOAST_OLD_BUTTON]


# The day card


@BOTH
async def test_the_day_card_offers_the_words_due_in_a_message_of_their_own(harness, code, t):
    nb = new_notebook(Level.B1, harness.content.tmap)
    nb = replace(nb, today=replace(nb.today, served_main=3, answered=3))
    learner = await make_learner(harness.pool, harness.content, nb=nb, language_code=code)
    await fill(harness.pool, learner.id, 12)
    await harness.tap(UID, Next().pack(), message_id=3)
    card = harness.last(UID)
    assert card.buttons[0] == More().pack() and card.buttons[-1] == Wd(k="day").pack()
    assert card.labels[-1] == t.BUTTON_WORDS_DAY_CARD.format(n=12)
    calls = await harness.tap(UID, card.buttons[-1], message_id=card.message_id)
    assert SendMessage in map(type, calls) and EditMessageText not in map(type, calls)  # the day card stays
    assert t.WORDS_CARD.format(i=1, n=10) in harness.last(UID).text


async def test_the_day_card_without_due_words_has_no_words_button(pool, content, contents):
    learner = await make_learner(pool, content)
    await fill(pool, learner.id, 1, due_day=2)
    await fill(pool, learner.id, 1, first=2, learned=True)
    async with learner_tx(pool, contents, UID, T0) as tx:
        [card, *_] = await daily.day_end(tx)
    assert isinstance(card, Send)
    assert not [b for row in card.screen.rows for b in row if b.data.startswith("wd")]


# The menu


@BOTH
async def test_the_rows_of_the_full_menu(harness, code, t):
    await make_learner(harness.pool, harness.content, language_code=code)
    [sent] = await harness.say(UID, "/menu")
    assert [[b.text for b in row] for row in sent.reply_markup.inline_keyboard] == [
        [t.MENU_BUTTON_TODAY],
        [t.MENU_BUTTON_PLAN, t.MENU_BUTTON_STATS],
        [t.MENU_BUTTON_WORDS, t.MENU_BUTTON_FRIENDS],
        [t.MENU_BUTTON_PROFILE, t.MENU_BUTTON_HELP],
        [t.MENU_BUTTON_UI_LANG],
    ]
