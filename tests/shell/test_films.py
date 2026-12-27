"""The film above the greeting: sent as one message with the text, uploaded once, and never in the way of the text."""

import re
from typing import Any

import psycopg
import pytest
from aiogram.exceptions import TelegramNetworkError
from aiogram.methods import EditMessageMedia, SendAnimation, SendMessage
from aiogram.types import FSInputFile

from coach.bot.sender import FILM_SECONDS
from coach.flow.out import Screen
from coach.render import films, texts, texts_en, texts_ru
from coach.render.callbacks import Onb
from coach.store import recordings

UID, OTHER = 1001, 1002
SWITCH, GO = (Onb(k="greeting", v=v).pack() for v in ("lang", "go"))
REFUSED = {"ok": False, "error_code": 400, "description": "Bad Request: wrong file identifier"}


async def stored(pool: Any) -> dict[str, str]:
    async with pool.connection() as conn:
        found = await (await conn.execute("select path, tg_file_id from coach.recording")).fetchall()
    return {row["path"]: row["tg_file_id"] for row in found}


def films_of(calls: list[Any]) -> list[Any]:
    """What each film sent or edited in ``calls`` was sent as: a file's name, or Telegram's id."""
    sources = [
        c.animation if isinstance(c, SendAnimation) else c.media.media
        for c in calls
        if isinstance(c, SendAnimation | EditMessageMedia)
    ]
    return [s.filename if isinstance(s, FSInputFile) else s for s in sources]


async def test_the_greeting_is_one_message_with_its_film_uploaded_once_for_everyone(harness):
    calls = await harness.say(UID, "/start")
    assert films_of(calls) == ["start_ru.mp4"] and not [c for c in calls if isinstance(c, SendMessage)]
    [sent] = [c for c in calls if isinstance(c, SendAnimation)]
    assert (sent.width, sent.height) == (films.WIDTH, films.HEIGHT)
    shown = harness.last(UID)
    assert (shown.text, shown.buttons) == (texts_ru.ONB_GREETING, [GO, SWITCH])
    assert await stored(harness.pool) == {films.key("start_ru.mp4"): "film start_ru.mp4"}
    assert films_of(await harness.say(OTHER, "/start")) == ["film start_ru.mp4"]  # Telegram's own copy
    assert harness.last(OTHER).text == texts_ru.ONB_GREETING


async def test_the_other_language_changes_the_film_with_the_text_in_the_same_message(harness):
    await harness.say(UID, "/start")
    greeting = harness.last(UID)
    calls = await harness.tap(UID, SWITCH, message_id=greeting.message_id)
    assert films_of(calls) == ["start_en.mp4"]
    [shown] = harness.chat(UID)
    assert (shown.message_id, shown.text, shown.buttons) == (greeting.message_id, texts_en.ONB_GREETING, [GO, SWITCH])
    calls = await harness.tap(UID, SWITCH, message_id=greeting.message_id)
    assert films_of(calls) == ["film start_ru.mp4"] and harness.last(UID).text == texts_ru.ONB_GREETING


async def test_a_copy_telegram_no_longer_knows_is_replaced_by_the_file(harness):
    await recordings.keep(harness.pool, films.key("start_ru.mp4"), "old")
    harness.fail("sendAnimation", 400, REFUSED)
    assert films_of(await harness.say(UID, "/start")) == ["old", "start_ru.mp4"]
    assert await stored(harness.pool) == {films.key("start_ru.mp4"): "film start_ru.mp4"}
    assert [s.text for s in harness.chat(UID)] == [texts_ru.ONB_GREETING]


@pytest.mark.parametrize("fault", ["refused", "network", 500])
async def test_a_film_that_does_not_go_out_leaves_the_text(harness, monkeypatch, fault):
    real, waited = harness.session.make_request, []

    async def make_request(bot: Any, method: Any, timeout: int | None = None) -> Any:
        if isinstance(method, SendAnimation | EditMessageMedia):
            waited.append(timeout)
            if fault == "network":
                raise TelegramNetworkError(method=method, message="Request timeout error")
            body = REFUSED if fault == "refused" else {"ok": False, "error_code": 500, "description": "x"}
            harness.fail(method.__api_method__, body["error_code"], body)
        return await real(bot, method, timeout)

    monkeypatch.setattr(harness.session, "make_request", make_request)
    await harness.say(UID, "/start")
    [shown] = harness.chat(UID)
    assert (shown.text, shown.buttons) == (texts_ru.ONB_GREETING, [GO, SWITCH]) and set(waited) == {FILM_SECONDS}
    await harness.tap(UID, SWITCH, message_id=shown.message_id)  # the switch, whose film fails too, says it anew
    assert harness.last(UID).text == texts_en.ONB_GREETING and harness.last(UID).buttons == [GO, SWITCH]


async def test_a_database_that_does_not_answer_does_not_cost_him_the_greeting(harness, monkeypatch):
    async def fails(*args: Any) -> None:
        raise psycopg.OperationalError("the connection is lost")

    monkeypatch.setattr(recordings, "file_id", fails)
    monkeypatch.setattr(recordings, "keep", fails)
    assert films_of(await harness.say(UID, "/start")) == ["start_ru.mp4"]
    assert harness.last(UID).text == texts_ru.ONB_GREETING


async def test_one_who_blocked_the_bot_is_marked_at_the_film(harness):
    harness.fail("sendAnimation", 403, {"ok": False, "error_code": 403, "description": "Forbidden: bot was blocked"})
    await harness.say(UID, "/start")
    assert harness.chat(UID) == []
    async with harness.pool.connection() as conn:
        [row] = await (await conn.execute("select blocked_at from coach.learner")).fetchall()
    assert row["blocked_at"] is not None


@pytest.mark.parametrize("lang", texts.LANGS)
def test_every_language_has_its_film_and_a_greeting_that_fits_under_it(lang):
    film = films.start(lang)
    data = (films.FILMS / film).read_bytes()
    assert data[4:8] == b"ftyp" and len(data) < 1_000_000
    at = data.index(b"tkhd")  # the track's header ends with its width and height, in 16.16 fixed point
    end = at - 4 + int.from_bytes(data[at - 4 : at], "big")
    size = [int.from_bytes(data[i : i + 4], "big") >> 16 for i in (end - 8, end - 4)]
    assert size == [films.WIDTH, films.HEIGHT]
    assert film in films.key(film) and films.key(film) == films.key(film)
    t = texts.of(lang)
    for text in (t.ONB_GREETING, t.ONB_GREETING_LANGUAGES):
        assert len(re.sub(r"<[^>]+>", "", text)) <= films.CAPTION_MOST
    assert Screen("x").film is None
