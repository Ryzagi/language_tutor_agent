"""``GET /privacy``: what is kept of a learner, who sees it and how he has it deleted, for everybody to read. Both stores
ask for its address, and the app links to it. The text is ``PRIVACY`` in the texts of both languages, written as a message
is: its blocks stand apart by a blank line, and the first line of one is its heading when it is bold.

The page asks nothing of the database and brings nothing from elsewhere: no script, no font, no picture."""

import re
from collections.abc import Awaitable, Callable
from html import escape

from starlette.requests import Request
from starlette.responses import HTMLResponse, Response

from coach.render import texts

PATH = "/privacy"
_HEADERS = {
    "Cache-Control": "public, max-age=3600",
    "Vary": "Accept-Language",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'",
}
_HEADED = re.compile(r"<b>(.+?)</b>\n(.+)", re.DOTALL)
_STYLE = """
body{margin:0;background:#fff;color:#17181d;font:500 17px/1.55 system-ui,sans-serif}
header{background:#ffcf38}
header div,main{max-width:40rem;margin:auto;padding:1rem 1.25rem}
header div{display:flex;justify-content:space-between;align-items:baseline}
header b{font-size:1.3rem;font-weight:800}
h1{font-size:min(2rem,7.6vw);line-height:1.15;margin:1rem 0}
h2{font-size:1.25rem;line-height:1.25;margin:2rem 0 .4rem}
p{margin:.6rem 0}
a{color:inherit}
"""


def endpoint(contact: str) -> Callable[[Request], Awaitable[Response]]:
    """Answers with the page, on which people are told to write to ``contact``."""
    pages = {ui: page(ui, contact) for ui in texts.LANGS}

    async def privacy(request: Request) -> Response:
        return HTMLResponse(pages[_ui(request)], headers=_HEADERS)

    return privacy


def _ui(request: Request) -> str:
    """The language the address asks for, else Russian for a browser set to it and English for all others."""
    asked = request.query_params.get("ui")
    if asked in texts.LANGS:
        return asked
    return "ru" if request.headers.get("Accept-Language", "").lower().startswith("ru") else "en"


def page(ui: str, contact: str) -> str:
    t, other = texts.of(ui), next(lang for lang in texts.LANGS if lang != ui)
    blocks = "\n".join(_block(block) for block in t.PRIVACY.format(contact=_link(contact)).split("\n\n"))
    return f"""<!doctype html>
<html lang="{ui}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Langcher: {t.PRIVACY_TITLE}</title>
<style>{_STYLE}</style>
</head>
<body>
<header><div><b>Langcher</b><a href="?ui={other}" lang="{other}">{texts.of(other).PRIVACY_IN_THIS_LANGUAGE}</a></div></header>
<main>
<h1>{t.PRIVACY_TITLE}</h1>
{blocks}
</main>
</body>
</html>
"""


def _block(block: str) -> str:
    headed = _HEADED.fullmatch(block)
    heading, body = headed.groups() if headed else ("", block)
    said = "\n".join(f"<p>{line}</p>" for line in body.split("\n"))
    return f"<h2>{heading}</h2>\n{said}" if heading else said


def _link(contact: str) -> str:
    """Where to write: an e-mail address, a name in Telegram such as @name, or the address of a page."""
    if contact.startswith("@"):
        address = f"https://t.me/{contact[1:]}"
    else:
        address = contact if contact.startswith("https://") else f"mailto:{contact}"
    return f'<a href="{escape(address)}">{escape(contact)}</a>'
