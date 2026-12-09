"""The models' list prices in USD, and what a call's tokens cost at them."""

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from types import MappingProxyType

from coach.ai.api import Usage

_MILLION = Decimal(1_000_000)


@dataclass(frozen=True)
class Price:
    input: Decimal  # USD per million input tokens
    output: Decimal  # USD per million output tokens


# OpenAI's list prices, read on 2026-12-07. A model missing here cannot be counted, so no call to it is made.
PRICES: Mapping[str, Price] = MappingProxyType(
    {
        "gpt-5.4": Price(input=Decimal("2.50"), output=Decimal(15)),
        "gpt-5.4-mini": Price(input=Decimal("0.75"), output=Decimal("4.50")),
    }
)


class UnknownPrice(KeyError):
    """A model with no price in ``PRICES``."""


def cost_usd(usage: Usage, model: str) -> Decimal:
    """What ``usage`` costs at ``model``'s list price. Cached tokens are charged at the full input price, so the cost
    is never an underestimate."""
    try:
        price = PRICES[model]
    except KeyError:
        raise UnknownPrice(model) from None
    return (usage.input_tokens * price.input + usage.output_tokens * price.output) / _MILLION
