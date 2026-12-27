"""Sentences built from a recording: which questions are heard, the voice message and its copy at Telegram, a learner who
cannot listen, and what the explanation then says."""

import json
import re
from dataclasses import replace
from datetime import timedelta
from typing import Any

import psycopg
import pytest
from aiogram import Bot
from aiogram.exceptions import TelegramNetworkError
from aiogram.methods import EditMessageText, SendMessage, SendVoice
from aiogram.types import URLInputFile
from psycopg.types.json import Jsonb

import coach.content.recordings as recordings_of
import coach.web.app as web_app
from coach.ai.ask_prompt import ask_prompt
from coach.bot.sender import VOICE_SECONDS
from coach.content.fixture import fixture_exercises, fixture_placement, fixture_themes
from coach.content.model import ExerciseKind, Option
from coach.content.packs import pack_languages
from coach.content.tiles import tile_faults
from coach.engine.levels import Level
from coach.engine.notebook import ExerciseRequest, Purpose
from coach.flow.out import Button, Screen, Send, Voice, sends_from_json, sends_to_json
from coach.render import texts_en, texts_ru
from coach.render.callbacks import Ans, Prof, Tile
from coach.render.exercise import build_screen, meaning
from coach.render.rich import with_sound
from coach.settings import Settings
from coach.store import recordings, stock
from coach.store.content import replace_content
from coach.store.learners import learner_tx
from tests.shell.conftest import AUDIO_URL, T0, RecordingSession, make_learner
from tests.shell.test_build import ALSO, BUILT, RIGHT, UID, exercise, order, practised, with_tiles

PATH = "en/0123456789abcdef0123.ogg"
CUE = "Как сказать"
SAID = "Мой ноутбук очень старый"
NOT_MODIFIED = {"ok": False, "error_code": 400, "description": "Bad Request: message is not modified: the same"}
INVALID = {"ok": False, "error_code": 400, "description": "Bad Request: RICH_MESSAGE_AUDIO_INVALID"}
FORBIDDEN = {"ok": False, "error_code": 400, "description": "Bad Request: VOICE_MESSAGES_FORBIDDEN"}


async def heard(pool: Any, serial: int = 1) -> bool | None:
    async with pool.connection() as conn:
        found = await (await conn.execute("select heard from coach.sent where serial = %s", (serial,))).fetchone()
    return found["heard"]


async def recorded(pool: Any, content: Any) -> str:
    """Every exercise of the first B1 theme one with tiles and a recording; the theme's id."""
    theme_id = await with_tiles(pool, content)
    async with pool.connection() as conn:
        await conn.execute(
            "update coach.exercise set body = body || %s where theme_id = %s", (Jsonb({"audio": PATH}), theme_id)
        )
    return theme_id


async def question(harness: Any) -> list[Any]:
    """He has built one sentence before, so the next is one to hear; what the bot sent for it."""
    theme_id = await recorded(harness.pool, harness.content)
    await make_learner(harness.pool, harness.content, nb=practised(harness.content))
    async with harness.pool.connection() as conn:
        await conn.execute(
            "insert into coach.sent (learner_id, serial, exercise_id, learner_day, purpose, request, sent_at, built)"
            " select l.id, 0, (select min(id) from coach.exercise where theme_id <> %s), 0, 'main', '{}', %s, '{}'"
            " from coach.learner l",
            (theme_id, T0 - timedelta(days=1)),
        )
    await harness.say(UID, "/today")
    return [c for c in harness.calls if isinstance(c, SendMessage | SendVoice)]


async def notebook(harness: Any) -> Any:
    async with harness.pool.connection() as conn:
        return (await (await conn.execute("select body from coach.notebook")).fetchone())["body"]


async def tap_words(harness: Any, text: str) -> None:
    for i in order(text):
        await harness.tap(UID, Tile(s=1, i=i).pack(), message_id=harness.last(UID).message_id)


# ---- which questions are heard


async def test_every_second_sentence_he_builds_is_one_to_hear_until_he_cannot_listen(pool, content, contents):
    theme_id = await recorded(pool, content)
    await make_learner(pool, content, nb=practised(content))

    async def asked(serial: int, day: int = 0) -> bool:
        async with learner_tx(pool, contents, UID, T0) as tx:
            tx.nb = replace(tx.nb, day=tx.nb.day + day)
            sent = await stock.reserve(tx, ExerciseRequest(theme_id, Purpose.MAIN, serial=serial))
            assert sent is not None and sent.built == ()
            return sent.heard

    assert [await asked(n) for n in (1, 2, 3, 4)] == [False, True, False, True]
    board = await stock.place(pool, UID, 4, 77, -2)
    assert board is not None and not board.heard
    assert [await asked(n) for n in (5, 6, 7)] == [False, False, False]
    assert await asked(8, day=1)  # a new day


async def test_a_question_without_a_recording_and_one_he_picks_are_not_heard(pool, content, contents):
    theme_id = await with_tiles(pool, content)
    await make_learner(pool, content, nb=practised(content))
    async with learner_tx(pool, contents, UID, T0) as tx:
        for serial in (1, 2):
            sent = await stock.reserve(tx, ExerciseRequest(theme_id, Purpose.MAIN, serial=serial))
            assert sent is not None and sent.built == () and not sent.heard
        sent = await stock.reserve(tx, ExerciseRequest(theme_id, Purpose.LEVEL_UP_CHECK, serial=3))
        assert sent is not None and sent.built is None and not sent.heard


# ---- the voice message


async def test_the_recording_comes_first_and_the_question_shows_no_russian(harness):
    voice, asked = await question(harness)
    assert isinstance(voice, SendVoice) and voice.voice == f"{AUDIO_URL}/{PATH}" and voice.disable_notification
    assert texts_ru.KIND_LISTEN in asked.text and CUE not in asked.text and SAID not in asked.text
    labels = [b.text for row in asked.reply_markup.inline_keyboard for b in row]
    assert labels[-1] == texts_ru.BUTTON_CANNOT_LISTEN and "laptop" in labels
    assert await heard(harness.pool) is True


async def test_telegram_fetches_a_recording_once_and_a_copy_it_refuses_is_fetched_again(harness):
    await question(harness)
    out = Send(Screen("asked"), voice=Voice(PATH, Screen("read")))

    async def sent() -> list[str]:
        before = len(harness.calls)
        await harness.deps.sender.deliver(harness.bot, UID, 0, [out])
        return [c.voice if isinstance(c, SendVoice) else c.text for c in harness.calls[before:]]

    copy, address = f"copy {AUDIO_URL}/{PATH}", f"{AUDIO_URL}/{PATH}"
    assert await sent() == [copy, "asked"]
    harness.fail("sendVoice", 400, {"ok": False, "error_code": 400, "description": "Bad Request: wrong file id"})
    assert await sent() == [copy, address, "asked"]
    assert await sent() == [copy, "asked"]


@pytest.mark.parametrize("why", ["forbidden", "no address"])
async def test_when_no_recording_can_be_sent_he_reads_the_question(harness, why):
    if why == "forbidden":
        harness.fail("sendVoice", 400, FORBIDDEN)
    else:
        harness.deps.sender._audio_url = None
    asked = (await question(harness))[-1]
    assert texts_ru.KIND_BUILD in asked.text and SAID in asked.text
    assert texts_ru.BUTTON_CANNOT_LISTEN not in [b.text for row in asked.reply_markup.inline_keyboard for b in row]
    assert await heard(harness.pool) is False
    await tap_words(harness, RIGHT)
    assert texts_ru.KIND_BUILD in harness.last(UID).text
    await harness.tap(UID, Ans(s=1, o=BUILT).pack(), message_id=harness.last(UID).message_id)
    assert texts_ru.EXPLAIN_RIGHT in harness.last(UID).text


@pytest.mark.parametrize("fault", ["network", 500, 429])
async def test_a_recording_that_fails_never_costs_him_the_question(harness, monkeypatch, fault):
    real, waited = harness.session.make_request, []

    async def make_request(bot: Any, method: Any, timeout: int | None = None) -> Any:
        if isinstance(method, SendVoice):
            waited.append(timeout)
            if fault == "network":
                raise TelegramNetworkError(method=method, message="Request timeout error")
            body = {"ok": False, "error_code": fault, "description": "x", "parameters": {"retry_after": 1}}
            harness.fail("sendVoice", fault, body)
        return await real(bot, method, timeout)

    monkeypatch.setattr(harness.session, "make_request", make_request)
    asked = (await question(harness))[-1]
    assert isinstance(asked, SendMessage) and texts_ru.KIND_BUILD in asked.text and SAID in asked.text
    assert await heard(harness.pool) is False and set(waited) == {VOICE_SECONDS}


async def test_a_file_id_that_is_not_stored_does_not_cost_him_the_question(harness, monkeypatch):
    async def keep(*args: Any) -> None:
        raise psycopg.OperationalError("the connection is lost")

    monkeypatch.setattr(recordings, "keep", keep)
    voice, asked = await question(harness)
    assert isinstance(voice, SendVoice) and texts_ru.KIND_LISTEN in asked.text


async def test_a_learner_who_blocked_the_bot_is_marked_at_the_recording(harness):
    harness.fail("sendVoice", 403, {"ok": False, "error_code": 403, "description": "Forbidden: bot was blocked"})
    assert len(await question(harness)) == 1  # the question is not tried after it
    async with harness.pool.connection() as conn:
        found = await (await conn.execute("select blocked_at from coach.learner")).fetchone()
    assert found["blocked_at"] is not None


async def test_a_question_lost_on_its_way_comes_again_with_its_recording(harness):
    await question(harness)
    harness.clock.advance(timedelta(minutes=1))
    before = len(harness.calls)
    await harness.say(UID, "/today")
    again = [c for c in harness.calls[before:] if isinstance(c, SendMessage | SendVoice)]
    assert [type(c) for c in again] == [SendVoice, SendMessage] and again[0].voice.startswith("copy ")


# ---- he answers


async def test_he_cannot_listen_and_keeps_the_words_he_tapped(harness):
    await question(harness)
    await tap_words(harness, "my laptop")
    assert texts_ru.KIND_LISTEN in harness.last(UID).text and SAID not in harness.last(UID).text
    for _ in range(2):  # the second tap, delivered twice, changes nothing
        await harness.tap(UID, Tile(s=1, i=-2).pack(), message_id=harness.last(UID).message_id)
    said = harness.last(UID).text
    assert texts_ru.KIND_BUILD in said and SAID in said and "<b>My laptop</b>" in said
    assert await heard(harness.pool) is False


async def test_the_explanation_gives_the_translation_and_the_answer_is_told_apart(harness):
    await question(harness)
    await tap_words(harness, RIGHT)
    message_id = harness.last(UID).message_id
    await harness.tap(UID, Ans(s=1, o=BUILT).pack(), message_id=message_id)
    said = harness.last(UID).text
    assert texts_ru.EXPLAIN_RIGHT in said and texts_ru.EXPLAIN_TRANSLATION.format(translation=SAID) in said
    async with harness.pool.connection() as conn:
        found = await (
            await conn.execute("select data ->> 'kind' as kind from coach.event where kind = 'answer'")
        ).fetchone()
    assert found["kind"] == "listen_build"
    await harness.tap(UID, Ans(s=1, o=BUILT).pack(), message_id=message_id)  # tapped again: the same card
    assert harness.last(UID).text == said
    assert not [c for c in harness.calls if isinstance(c, EditMessageText) and c.message_id != message_id]


async def test_another_right_sentence_counts_though_the_recording_says_it_differently(harness):
    await question(harness)
    await tap_words(harness, ALSO)
    await harness.tap(UID, Ans(s=1, o=BUILT).pack(), message_id=harness.last(UID).message_id)
    said = harness.last(UID).text
    assert texts_ru.EXPLAIN_RIGHT in said
    assert texts_ru.EXPLAIN_HEARD_ALSO.format(built="My laptop is really old") in said


async def test_a_mistake_by_ear_costs_him_no_progress_and_he_is_told_so(harness):
    await question(harness)
    before = await notebook(harness)
    await tap_words(harness, "very old laptop")
    await harness.tap(UID, Ans(s=1, o=BUILT).pack(), message_id=harness.last(UID).message_id)
    said = harness.last(UID).text
    assert texts_ru.EXPLAIN_WRONG in said and texts_ru.EXPLAIN_HEARD_MISS in said
    after = await notebook(harness)
    assert after["progress"] == before["progress"] and after["today"]["answered"] == before["today"]["answered"] + 1
    async with harness.pool.connection() as conn:
        call = "select args ->> 'heard' as heard from coach.engine_call where name = 'record_answer'"
        found = await (await conn.execute(call)).fetchone()
    assert found["heard"] == "true"


# ---- the recording after the answer


async def answered(harness: Any, text: str, refused: dict[str, Any] | None = None) -> list[Any]:
    """He builds ``text`` in his first question, one to read; what the bot sent for his answer, the first edit of it
    ``refused`` when that is given."""
    await recorded(harness.pool, harness.content)
    await make_learner(harness.pool, harness.content, nb=practised(harness.content))
    await harness.say(UID, "/today")
    await tap_words(harness, text)
    before = len(harness.calls)
    if refused is not None:
        harness.fail("editMessageText", 400, refused)
    await harness.tap(UID, Ans(s=1, o=BUILT).pack(), message_id=harness.last(UID).message_id)
    return [c for c in harness.calls[before:] if isinstance(c, EditMessageText | SendMessage | SendVoice)]


def played(calls: list[Any]) -> list[str]:
    """The recordings inside the messages of ``calls``: the address of an uploaded one, or Telegram's copy."""
    media = [m.media.media for c in calls if getattr(c, "rich_message", None) for m in c.rich_message.media]
    return [m.url if isinstance(m, URLInputFile) else m for m in media]


async def copies(pool: Any) -> list[str]:
    async with pool.connection() as conn:
        found = await (await conn.execute("select tg_file_id from coach.recording")).fetchall()
    return [row["tg_file_id"] for row in found]


@pytest.mark.parametrize("text", [RIGHT, "very old laptop"])
async def test_the_correct_sentence_plays_inside_the_explanation_right_or_wrong(harness, text):
    """The text comes at once, and a moment later again with the recording Telegram had no copy of."""
    card, rich = await answered(harness, text)
    assert isinstance(card, EditMessageText) and texts_ru.EXPLAIN_HEARD_MISS not in card.text
    assert (rich.message_id, rich.text, rich.reply_markup) == (card.message_id, None, card.reply_markup)
    assert played([rich]) == [f"{AUDIO_URL}/{PATH}"]
    correct, player = "My laptop is very old.</b></blockquote>", '<audio src="tg://audio?id=sound"></audio>'
    assert f"{correct}{player}<p>" in rich.rich_message.html  # right under the correct sentence
    assert await copies(harness.pool) == [f"copy {AUDIO_URL}/{PATH}"]


async def test_a_recording_telegram_has_is_in_the_explanation_at_once(harness):
    async with harness.pool.connection() as conn:
        await conn.execute("insert into coach.recording (path, tg_file_id) values (%s, 'kept')", (PATH,))
    (rich,) = await answered(harness, RIGHT)
    assert played([rich]) == ["kept"]
    before = len(harness.calls)
    harness.fail("editMessageText", 400, NOT_MODIFIED)
    await harness.tap(UID, Ans(s=1, o=BUILT).pack(), message_id=rich.message_id)  # the same tap once more
    again = [c for c in harness.calls[before:] if isinstance(c, EditMessageText | SendMessage | SendVoice)]
    assert played(again) == ["kept"] and len(again) == 1  # the player is not taken out of the message


async def test_a_copy_telegram_no_longer_takes_is_uploaded_again(harness):
    async with harness.pool.connection() as conn:
        await conn.execute("insert into coach.recording (path, tg_file_id) values (%s, 'gone')", (PATH,))
    calls = await answered(harness, RIGHT, refused=INVALID)
    assert [c.text is None for c in calls] == [True, False, True] and played(calls) == ["gone", f"{AUDIO_URL}/{PATH}"]
    assert await copies(harness.pool) == [f"copy {AUDIO_URL}/{PATH}"]


@pytest.mark.parametrize("kept", [False, True])
@pytest.mark.parametrize("fault", ["network", 400, 429, 500])
async def test_a_recording_that_fails_never_costs_him_the_explanation(harness, monkeypatch, fault, kept):
    real, waited = harness.session.make_request, []

    async def make_request(bot: Any, method: Any, timeout: int | None = None) -> Any:
        if isinstance(method, EditMessageText) and method.rich_message is not None:
            waited.append(timeout)
            if fault == "network":
                raise TelegramNetworkError(method=method, message="Request timeout error")
            body = {"ok": False, "error_code": fault, "description": "x", "parameters": {"retry_after": 1}}
            harness.fail("editMessageText", fault, body)
        return await real(bot, method, timeout)

    monkeypatch.setattr(harness.session, "make_request", make_request)
    if kept:
        async with harness.pool.connection() as conn:
            await conn.execute("insert into coach.recording (path, tg_file_id) values (%s, 'kept')", (PATH,))
    calls = await answered(harness, RIGHT)
    [card] = [c for c in calls if c.text is not None]
    assert texts_ru.EXPLAIN_RIGHT in card.text and texts_ru.BUTTON_NEXT in harness.last(UID).labels
    assert harness.last(UID).text == card.text and set(waited) == {VOICE_SECONDS}
    assert await copies(harness.pool) == (["kept"] if kept else [])


async def test_a_copy_that_is_not_stored_does_not_cost_him_the_explanation(harness, monkeypatch):
    async def keep(*args: Any) -> None:
        raise psycopg.OperationalError("the connection is lost")

    monkeypatch.setattr(recordings, "keep", keep)
    assert played(await answered(harness, RIGHT)) == [f"{AUDIO_URL}/{PATH}"]


async def test_without_an_address_of_the_recordings_the_explanation_is_its_text(harness):
    harness.deps.sender._audio_url = None
    [card] = await answered(harness, RIGHT)
    assert texts_ru.EXPLAIN_RIGHT in card.text


async def test_a_question_he_heard_is_not_played_again(harness):
    await question(harness)
    await tap_words(harness, RIGHT)
    before = len(harness.calls)
    await harness.tap(UID, Ans(s=1, o=BUILT).pack(), message_id=harness.last(UID).message_id)
    assert played(harness.calls[before:]) == [] and texts_ru.EXPLAIN_RIGHT in harness.last(UID).text


async def test_nothing_is_played_on_a_day_he_cannot_listen(harness):
    await question(harness)
    await harness.tap(UID, Tile(s=1, i=-2).pack(), message_id=harness.last(UID).message_id)
    await tap_words(harness, RIGHT)
    before = len(harness.calls)
    await harness.tap(UID, Ans(s=1, o=BUILT).pack(), message_id=harness.last(UID).message_id)
    assert texts_ru.EXPLAIN_RIGHT in harness.last(UID).text
    assert played(harness.calls[before:]) == []


async def test_a_recording_that_cannot_be_played_after_the_answer_is_left_out(harness):
    harness.fail("sendVoice", 400, FORBIDDEN)
    outs = await answered(harness, RIGHT)
    assert texts_ru.EXPLAIN_RIGHT in outs[0].text and not [c for c in outs if isinstance(c, SendMessage)]
    async with harness.pool.connection() as conn:
        found = await (await conn.execute("select answered_at from coach.sent where serial = 1")).fetchone()
    assert found["answered_at"] is not None


# ---- the questions he answers by an option

ASKED = "en/fedcba9876543210fedc.ogg"
LINE = "Is your laptop new?"
ORDER = [Option("No, it are old.", False, None, "нет", "no"), Option("No, it's old.", True, None, "да", "yes")]
ORDER.append(Option("No, it be old.", False, None, "нет", "no"))


async def dialogue(harness: Any) -> list[Any]:
    """His first question is a line to reply to, with both recordings; what the bot sent for it."""
    theme = harness.content.tmap.at(Level.B1)[0]
    options = [
        {"text": o.text, "right": o.right, "tag": None if o.right else theme.tags[0], "why_ru": "-", "why_en": "-"}
        for o in ORDER
    ]
    body = {"sentence": LINE, "full_sentence": "No, it's old.", "options": options, "audio": PATH, "asked": ASKED}
    async with harness.pool.connection() as conn:
        await conn.execute(
            "update coach.exercise set kind = 'pick_reply', body = body || %s where theme_id = %s",
            (Jsonb(body), theme.id),
        )
    await make_learner(harness.pool, harness.content, nb=practised(harness.content))
    await harness.say(UID, "/today")
    return [c for c in harness.calls if isinstance(c, SendMessage | SendVoice)]


async def answer(harness: Any, option: int) -> list[Any]:
    before = len(harness.calls)
    await harness.tap(UID, Ans(s=1, o=option).pack(), message_id=harness.last(UID).message_id)
    return [c for c in harness.calls[before:] if isinstance(c, EditMessageText | SendVoice)]


async def test_a_line_he_replies_to_is_heard_and_its_text_is_hidden(harness):
    voice, asked = await dialogue(harness)
    assert isinstance(voice, SendVoice) and voice.voice == f"{AUDIO_URL}/{ASKED}" and voice.caption is None
    assert f"<tg-spoiler>{LINE}</tg-spoiler>" in asked.text and texts_ru.LISTEN_FIRST in asked.text
    labels = [b.text for row in asked.reply_markup.inline_keyboard for b in row]
    assert labels[:3] == [o.text for o in ORDER] and labels[-1] == texts_ru.BUTTON_CANNOT_LISTEN
    card, rich = await answer(harness, 1)
    assert texts_ru.EXPLAIN_RIGHT in card.text
    assert played([rich]) == [f"{AUDIO_URL}/{PATH}"] and "No, it&#x27;s old." in rich.rich_message.html


async def test_a_wrong_reply_counts_though_he_heard_the_line(harness):
    await dialogue(harness)
    before = await notebook(harness)
    card = (await answer(harness, 0))[0]
    assert texts_ru.EXPLAIN_HEARD_MISS not in card.text
    assert (await notebook(harness))["progress"] != before["progress"]


async def test_a_line_he_cannot_listen_to_is_shown_and_nothing_more_is_played_that_day(harness):
    await dialogue(harness)
    for _ in range(2):  # delivered twice
        await harness.tap(UID, Tile(s=1, i=-2).pack(), message_id=harness.last(UID).message_id)
    shown = harness.last(UID)
    assert LINE in shown.text and "<tg-spoiler>" not in shown.text and texts_ru.LISTEN_FIRST not in shown.text
    assert texts_ru.BUTTON_CANNOT_LISTEN not in shown.labels
    assert await heard(harness.pool) is False
    assert played(await answer(harness, 1)) == []


async def test_a_line_whose_recording_is_refused_is_shown(harness):
    harness.fail("sendVoice", 400, FORBIDDEN)
    asked = (await dialogue(harness))[-1]
    assert isinstance(asked, SendMessage) and LINE in asked.text and "<tg-spoiler>" not in asked.text
    assert await heard(harness.pool) is False


async def test_a_tap_on_a_word_does_nothing_to_a_question_without_words(harness):
    await dialogue(harness)
    text = harness.last(UID).text
    for i in (0, -1):
        await harness.tap(UID, Tile(s=1, i=i).pack(), message_id=harness.last(UID).message_id)
    assert harness.last(UID).text == text and await heard(harness.pool) is True


async def test_he_turns_the_sound_off_and_on_in_his_profile(harness):
    off, on = Prof(k="sound", v="0").pack(), Prof(k="sound", v="1").pack()
    await make_learner(harness.pool, harness.content, nb=practised(harness.content))
    for data, label in ((off, texts_ru.PROFILE_BUTTON_SOUND_OFF), (on, texts_ru.PROFILE_BUTTON_SOUND_ON)):
        await harness.say(UID, "/profile")
        await harness.tap(UID, data, message_id=harness.last(UID).message_id)
        assert label in harness.last(UID).labels


async def test_with_the_sound_off_nothing_is_played(harness):
    async with harness.pool.connection() as conn:
        await conn.execute("alter table coach.learner alter column sound set default false")
    (asked,) = await dialogue(harness)
    assert LINE in asked.text and "<tg-spoiler>" not in asked.text and await heard(harness.pool) is None
    assert played(await answer(harness, 1)) == []


# ---- the parts


def test_an_explanation_becomes_a_rich_message_with_the_player_under_the_correct_sentence():
    text = "a\nb\n\n<b>Right</b>\n<blockquote>It&#x27;s old.\nread</blockquote>\nwhy\n\n<blockquote expandable>c\n\nd</blockquote>"
    player = '<audio src="tg://audio?id=sound"></audio>'
    assert with_sound(text) == (
        f"<p>a<br>b</p><p><b>Right</b></p><blockquote>It&#x27;s old.<br>read</blockquote>{player}<p>why</p>"
        "<blockquote expandable>c<br><br>d</blockquote>"
    )
    assert with_sound("a\n\nb") == f"<p>a</p><p>b</p>{player}"  # no quote: under all of it


def test_recordings_are_found_by_the_words_of_the_exercise(tmp_path, monkeypatch):
    names = {"audio": "0" * 20, "asked": "1" * 20}
    ex, tiled = exercise(), exercise(audio=PATH)
    entry = {recordings_of.key(ex.sentence, ex.full_sentence): names}
    (tmp_path / "en.json").write_text(json.dumps({"recordings": entry}), "utf-8")
    monkeypatch.setattr(recordings_of, "RECORDINGS", tmp_path)
    changed = replace(ex, full_sentence="My laptop is so old.")
    found = recordings_of.with_recordings([ex, changed, tiled], "en")
    paths = (f"en/{names['audio']}.ogg", f"en/{names['asked']}.ogg")
    assert [(e.audio, e.asked) for e in found] == [paths, (None, None), (PATH, paths[1])]
    assert recordings_of.with_recordings([ex], "es") == [ex]


def test_every_recording_has_a_name_the_storage_knows():
    for lang in pack_languages():
        for entry in recordings_of.read_recordings(lang).values():
            assert entry and set(entry) <= {"audio", "asked"}
            assert all(re.fullmatch("[0-9a-f]{20}", name) for name in entry.values())


@pytest.mark.parametrize(
    ("cue", "said"),
    [
        ("Как сказать: «Мой ноутбук очень старый»?", "Мой ноутбук очень старый"),
        ("Как спросить: «Твоя сестра раньше тоже стримила?»", "Твоя сестра раньше тоже стримила?"),
        ("Как сказать: «Мы смотрели «Дюну» вчера»?", "Мы смотрели «Дюну» вчера"),
        ("Соседка спрашивает: «Do you cook?» Как ответить: «Да, готовлю»?", "Да, готовлю"),
        ("Скажи это иначе.", "Скажи это иначе."),
    ],
)
def test_what_a_cue_asks_him_to_say(cue, said):
    assert meaning(exercise(sentence=cue)) == said
    assert meaning(exercise(sentence=cue, translation_ru="Иначе.")) == "Иначе."


@pytest.mark.parametrize("t", [texts_ru, texts_en])
def test_the_screen_to_hear_differs_from_the_one_to_read_in_its_cue_and_one_button(t):
    read, listen = (build_screen(exercise(), 5, [0], rule_button=True, t=t, heard=h) for h in (False, True))
    assert listen.rows[:-1] == read.rows and listen.rows[-1] == (Button(t.BUTTON_CANNOT_LISTEN, "w:5:-2"),)
    assert SAID in read.text and SAID not in listen.text and t.LISTEN_HINT_SPARE in listen.text


def test_a_send_keeps_its_recording_in_the_outbox():
    rows = ((Button("a", "b"), Button("c", url="https://d.test")),)
    sends = (Send(Screen("x", rows), 3, voice=Voice(PATH, Screen("y", rows[:1]))), Send(Screen("z")))
    assert sends_from_json(sends_to_json(sends)) == sends
    assert "voice" not in sends_to_json(sends)[1]


@pytest.mark.parametrize(("given", "read"), [("https://a.test/b/", "https://a.test/b"), ("", None), (None, None)])
def test_the_address_of_the_recordings_is_a_setting(given, read):
    env = {"COACH_BOT_TOKEN": "1:a", "COACH_DATABASE_URL": "postgresql://unused"}
    assert Settings.from_env(env | ({} if given is None else {"COACH_AUDIO_URL": given})).audio_url == read


@pytest.mark.parametrize(("path", "faults"), [(PATH, 0), ("en/../secret.ogg", 1), ("0123456789abcdef0123.ogg", 1)])
def test_a_path_that_names_no_recording_is_a_fault(path, faults):
    entry = {"tiles": list(exercise().tiles), "also": [ALSO], "audio": path}
    assert len([f for f in tile_faults(entry, exercise()) if "recording" in f]) == faults


def test_the_coach_is_told_that_he_heard_the_sentence(content):
    theme = next(iter(content.themes.values()))
    given = {"level": Level.B1, "explain_lang": "ru", "question": "Почему?", "built": RIGHT}
    assert "in a recording" in ask_prompt(exercise(), 1, theme, heard=True, **given)
    assert "in a recording" not in ask_prompt(exercise(), 1, theme, **given)


async def test_a_load_gives_a_sent_exercise_its_recording_in_place(pool, content, contents):
    themes, families = fixture_themes()
    stored = fixture_exercises(themes)
    at = next(i for i, ex in enumerate(stored) if ex.kind is ExerciseKind.PICK_SENTENCE)
    tiled = replace(stored[at], tiles=("a", "b", "c", "d"), also=())
    steps = (tiled, replace(tiled, audio=PATH), replace(tiled, audio="en/ffffffffffffffffffff.ogg", asked=PATH))

    async def load(ex: Any) -> list[dict[str, Any]]:
        exercises = [*stored[:at], ex, *stored[at + 1 :]]
        async with pool.connection() as conn:
            await replace_content(conn, themes, families, exercises, fixture_placement(themes), T0)
            found = await conn.execute(
                "select id, status, body ->> 'audio' as audio from coach.exercise where key like %s", (f"{ex.key}%",)
            )
            return list(await found.fetchall())

    (before,) = await load(steps[0])
    await make_learner(pool, content)
    async with pool.connection() as conn:
        await conn.execute(
            "insert into coach.sent (learner_id, serial, exercise_id, learner_day, purpose, request, sent_at)"
            " select id, 1, %s, 0, 'main', '{}', %s from coach.learner",
            (before["id"], T0),
        )
    for step in steps[1:]:
        assert await load(step) == [{"id": before["id"], "status": "live", "audio": step.audio}]


async def test_the_server_sends_the_recordings_from_the_address_it_is_given(pool, content, monkeypatch):
    monkeypatch.setattr(web_app, "DRAIN_EVERY_SECONDS", 3600.0)
    monkeypatch.setattr(web_app, "DRAIN_IDLE_SECONDS", 3600.0)
    settings = Settings("123456:TEST", pool.conninfo, "https://coach.example/telegram", "secret", audio_url=AUDIO_URL)
    app = web_app.create_app(settings, session=(session := RecordingSession()), clock=lambda: T0)
    async with app.router.lifespan_context(app):
        out = Send(Screen("asked"), voice=Voice(PATH, Screen("read")))
        await app.state.deps.sender.deliver(Bot("123456:TEST", session=session), UID, 0, [out])
    assert [c.voice for c in session.calls if isinstance(c, SendVoice)] == [f"{AUDIO_URL}/{PATH}"]
