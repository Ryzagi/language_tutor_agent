"""The page on what is kept of a learner: what it says is of the founder's making, how it is served is checked here."""

import re
from collections.abc import Mapping
from typing import Any

import pytest
from starlette.applications import Starlette
from starlette.routing import Route
from starlette.testclient import TestClient

from coach.api import dev, privacy
from coach.render import texts_en, texts_ru
from coach.settings import Settings
from coach.web.app import create_app
from tests.shell.telegram_html import assert_telegram_html


def asked(contact: str = "someone@example.com", headers: Mapping[str, str] = {}, **params: str) -> Any:
    with TestClient(Starlette(routes=[Route(privacy.PATH, privacy.endpoint(contact))])) as client:
        return client.get(privacy.PATH, params=params, headers=dict(headers))


@pytest.mark.parametrize("ui, t, other", [("ru", texts_ru, "en"), ("en", texts_en, "ru")])
def test_the_page_says_all_of_its_text_under_its_headings_and_leads_to_the_other_language(ui, t, other):
    page = asked(ui=ui).text
    assert f'<html lang="{ui}">' in page and f"<h1>{t.PRIVACY_TITLE}</h1>" in page and f'href="?ui={other}"' in page
    headings = re.findall(r"^<b>(.+)</b>$", t.PRIVACY, re.MULTILINE)
    assert len(headings) == 8 and re.findall(r"<h2>(.+)</h2>", page) == headings
    lines = [line for line in t.PRIVACY.split("\n") if line and not line.startswith("<b>")]
    contact = '<a href="mailto:someone@example.com">someone@example.com</a>'
    assert re.findall(r"<p>(.+)</p>", page) == [line.format(contact=contact) for line in lines]
    assert "{" not in page.split("</style>")[1]


def test_the_two_languages_say_the_same_things_in_the_same_order():
    russian, english = (t.PRIVACY.split("\n\n") for t in (texts_ru, texts_en))
    assert [block.count("\n") for block in russian] == [block.count("\n") for block in english]
    for text in (texts_ru.PRIVACY, texts_en.PRIVACY):
        assert_telegram_html(text)


@pytest.mark.parametrize(
    "said, lang",
    [("ru-RU,ru;q=0.9,en;q=0.8", "ru"), ("RU", "ru"), ("en-US,en;q=0.9", "en"), ("de,ru;q=0.5", "en"), ("", "en")],
)
def test_a_browser_gets_its_own_language_until_the_address_names_one(said, lang):
    header = {"Accept-Language": said}
    assert f'<html lang="{lang}">' in asked(headers=header).text
    assert f'<html lang="{lang}">' in asked(headers=header, ui="xx").text
    assert '<html lang="ru">' in asked(headers=header, ui="ru").text


@pytest.mark.parametrize(
    "contact, link",
    [
        ("a@b.example", '<a href="mailto:a@b.example">a@b.example</a>'),
        ("@langcher", '<a href="https://t.me/langcher">@langcher</a>'),
        ("https://b.example/?a=1&b=2", '<a href="https://b.example/?a=1&amp;b=2">https://b.example/?a=1&amp;b=2</a>'),
        ('"><script>', '<a href="mailto:&quot;&gt;&lt;script&gt;">&quot;&gt;&lt;script&gt;</a>'),
    ],
)
def test_the_contact_is_a_link(contact, link):
    page = asked(contact).text
    assert page.count(link) == 2 and "<script" not in page


def test_the_page_brings_nothing_from_elsewhere():
    answer = asked()
    assert answer.headers["content-type"] == "text/html; charset=utf-8"
    assert "default-src 'none'" in answer.headers["content-security-policy"]
    assert not re.search(r"<(script|link|img|iframe)|url\(|@import", answer.text)


def test_the_web_process_has_the_page_only_with_a_contact():
    settings = {"COACH_BOT_TOKEN": "1:a", "COACH_DATABASE_URL": "postgresql://unused"}
    for contact, there in [(None, False), (" ", False), ("a@b.example", True)]:
        given = settings if contact is None else {**settings, "COACH_CONTACT": contact}
        app = create_app(Settings.from_env(given))
        # Without its start-up: the page needs neither the database nor Telegram.
        assert TestClient(app).get(privacy.PATH).status_code == (200 if there else 404)


def test_the_developer_s_server_has_it_too():
    assert TestClient(dev.create_app("postgresql://unused", limit=0)).get(privacy.PATH).status_code == 200
