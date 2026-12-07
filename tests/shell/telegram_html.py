"""A checker for message texts in Telegram's HTML parse mode, as Telegram reads them."""

import re

_PIECES = re.compile(r"(<[^<>]*>)")  # a text split on it holds the tags at its odd positions
_TAG = re.compile(r'<(/?)([a-z-]+)((?: expandable| href="[^"<>]*")?)>')
_KNOWN = {"b", "i", "u", "s", "code", "pre", "a", "tg-spoiler", "blockquote"}
_ATTRIBUTES = {"blockquote": " expandable", "a": " href="}  # the one attribute a tag may carry
_ENTITY = re.compile(r"&(?:amp|lt|gt|quot|#\d+|#x[0-9a-fA-F]+);")
_HOLDS_NO_TAG = {"code", "pre"}


def assert_telegram_html(text: str) -> None:
    """Fail unless Telegram would accept ``text``: only the tags it knows, each closed in order, no tag inside
    ``<code>`` or ``<pre>``, no blockquote inside a blockquote, and no ``<``, ``>`` or ``&`` outside a tag or an
    entity."""
    open_tags: list[str] = []
    for position, piece in enumerate(_PIECES.split(text)):
        if position % 2 == 0:
            assert not set("<>&") & set(_ENTITY.sub("", piece)), f"a stray character in {piece!r}"
            continue
        tag = _TAG.fullmatch(piece)
        assert tag is not None, f"{piece!r} is no tag Telegram knows"
        closing, name, attribute = tag.groups()
        assert name in _KNOWN, f"{piece!r} is no tag Telegram knows"
        if closing:
            assert not attribute, f"{piece!r} closes with an attribute"
            assert open_tags and open_tags[-1] == name, f"{piece!r} closes {open_tags[-1:]} out of order"
            open_tags.pop()
            continue
        assert not attribute or attribute.startswith(_ATTRIBUTES.get(name, "\0")), f"{piece!r} takes no attribute"
        assert not _HOLDS_NO_TAG & set(open_tags), f"{piece!r} inside {open_tags}"
        assert name != "blockquote" or name not in open_tags, "a blockquote inside a blockquote"
        open_tags.append(name)
    assert not open_tags, f"{open_tags} left open"
