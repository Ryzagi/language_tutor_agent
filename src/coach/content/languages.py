"""The languages the coach has a course of, and what each course needs said in one place: where its themes' orders
start in the one map every language shares, its name in English for a model's instructions, and the families of
mistakes it has that English has not.

The stored themes of one level never share an order (``build_map``, and the table's own rule), so each language's
orders stand in a range of their own, ``ORDERS`` wide: English keeps its own, and a pack's order 1 is stored as its
language's base and 1. A base never changes once a course is loaded, or every one of its themes would seem to move."""

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from coach.engine.levels import Level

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
            Language("es", "Spanish", 1 * ORDERS, ("gender", "ser-estar", "verb-forms", "mood")),
            Language("zh", "Chinese", 2 * ORDERS, ("measure-words", "particles", "negation", "collocations")),
        )
    }
)

# What a learner reads for each level of a course that does not go by the CEFR names, from A0 up. Chinese learners know
# their level by the HSK, so each level of the Chinese course is shown as one HSK step, in order: that is how the
# course is cut, and no official equivalence. The code, the stored content and the analytics keep the level itself.
LEVEL_NAMES: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {"zh": ("HSK 1", "HSK 2", "HSK 3", "HSK 4", "HSK 5", "HSK 6", "HSK 7-9")}
)


def level_label(lang: str, level: Level) -> str:
    """What a learner of ``lang`` reads for ``level``: the name his course gives it, or the CEFR one."""
    names = LEVEL_NAMES.get(lang)
    return level.label if names is None else names[level]
