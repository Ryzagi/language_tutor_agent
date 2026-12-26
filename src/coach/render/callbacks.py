"""The callback data of every button, packed as ``<prefix>:<value>:...`` within Telegram's 64 bytes.

Bounds later tasks keep: no value contains ``:``; ``Onb.k`` and ``Prof.k`` at most 16 characters; ``Onb.v`` and
``Prof.v`` at most 30 (an IANA zone name; times as ``HHMM``), except a theme id in ``Prof.v``; theme ids at most 40
bytes with no ``:``, which ``replace_content`` enforces."""

from typing import ClassVar

from aiogram.filters.callback_data import CallbackData


class Ans(CallbackData, prefix="a"):
    s: int  # the serial of the question
    o: int  # the option index, 9 for "I don't know", 8 for the sentence he built


class Tile(CallbackData, prefix="w"):
    """A word button of a sentence he builds. The finished sentence is handed in by an ``Ans``."""

    s: int  # the serial of the question
    i: int  # the tile, from 0; -1 takes back the last one he tapped, -2 says that he cannot listen now


class Next(CallbackData, prefix="n"):
    pass


class Later(CallbackData, prefix="l"):
    pass


class Rule(CallbackData, prefix="r"):
    s: int


class Report(CallbackData, prefix="rp"):
    s: int


class More(CallbackData, prefix="m"):
    pass


class Hard(CallbackData, prefix="h"):
    pass


class Easy(CallbackData, prefix="e"):
    pass


class Down(CallbackData, prefix="d"):
    v: int  # 1 move, 0 stay


class Up(CallbackData, prefix="u"):
    v: int  # 1 take, 0 not now


class TestOut(CallbackData, prefix="t"):
    __test__: ClassVar[bool] = False  # stops pytest collecting the class in test modules
    th: str  # the theme id
    v: int


class PassChoice(CallbackData, prefix="p"):
    th: str
    v: int  # 1 repeat, 0 drop


class Onb(CallbackData, prefix="o"):
    k: str
    v: str


class Plc(CallbackData, prefix="pl"):
    r: int  # the placement run id
    q: int  # the question, from 1
    o: int


class Prof(CallbackData, prefix="pf"):
    k: str
    v: str


class Misc(CallbackData, prefix="x"):
    k: str
    v: str


class Menu(CallbackData, prefix="mn"):
    """A button of the menu: ``today``, ``plan``, ``stats``, ``words``, ``friends``, ``profile`` or ``help``; ``cont``
    on the menu of a learner still in onboarding; ``lang`` on both, and ``lang-ru`` or ``lang-en`` on the language
    screen it opens; ``course``, the language he learns; ``stats-es`` and the like under the statistics."""

    k: str


class Fr(CallbackData, prefix="fr"):
    """The friends screen's controls: ``menu``, ``back`` and ``link`` with 0; ``rm`` with a friend's learner id;
    ``nudge`` with 1 to turn his friends' nudges on, 0 off."""

    k: str
    v: int


class Wd(CallbackData, prefix="wd"):
    """My words: ``list`` with the page in ``i``, ``menu``, ``go`` to start a review and ``day`` to start one from the
    day card; ``show``, ``know`` and ``no`` on a card, with every field."""

    k: str
    w: int = 0  # the word's id
    d: int = 0  # the due_day the word was shown with
    i: int = 0  # the card's place in the review, from 1
    n: int = 0  # the cards of the review
    y: int = 0  # how many of the cards before this one he knew


class Announce(CallbackData, prefix="an"):
    """The buttons under an admin's preview of an announcement: ``send`` it to every learner, or ``no``."""

    k: str


class Ask(CallbackData, prefix="q"):
    """A question to the coach about the exercise of serial ``s``: ``ask`` starts the wait for it, ``no`` ends it."""

    k: str
    s: int
