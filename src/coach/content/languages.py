"""The languages the coach has a course of, and what each course needs said in one place: where its themes' orders
start in the one map every language shares, its name in English for a model's instructions, and the families of
mistakes it has that English has not.

The stored themes of one level never share an order (``build_map``, and the table's own rule), so each language's
orders stand in a range of their own, ``ORDERS`` wide: English keeps its own, and a pack's order 1 is stored as its
language's base and 1. A base never changes once a course is loaded, or every one of its themes would seem to move."""

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

ENGLISH = "en"
ORDERS = 1000  # the orders of one language's range: a pack's own orders stay below it


@dataclass(frozen=True)
class Language:
    code: str  # as ``coach.learner.lang`` and the packs' folders name it
    name: str  # in English
    order_base: int  # added to the orders of its pack
    families: tuple[str, ...] = ()  # the families of its tags beside ``FAMILIES`` (``coach.content.model``)


LANGUAGES: Mapping[str, Language] = MappingProxyType(
    {
        language.code: language
        for language in (
            Language(ENGLISH, "English", 0),
            Language("es", "Spanish", 1 * ORDERS, ("gender", "ser-estar", "verb-forms")),
            Language("zh", "Chinese", 2 * ORDERS, ("measure-words", "particles", "negation", "collocations")),
        )
    }
)
