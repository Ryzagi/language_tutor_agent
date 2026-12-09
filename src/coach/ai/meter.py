"""The money meter: an ``Ai`` in front of another that counts what every call costs at list price and, when it is
given a limit, starts no call once the limit is reached. The provider's own project limit stays the real stop; the
meter's limit is optional.

The meter holds no lock: callers that run in parallel each check the limit before their call, so together they can
pass it by at most one call each."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from decimal import Decimal

from coach.ai.api import Ai, Reply, Step, T, Usage
from coach.ai.prices import PRICES, UnknownPrice, cost_usd


class BudgetReached(Exception):
    """The meter's limit is reached, so the call was not made."""


@dataclass(frozen=True)
class Spend:
    """One call the meter counted."""

    step: Step
    model: str
    usage: Usage
    cost: Decimal


class Meter:
    def __init__(
        self,
        ai: Ai,
        limit_usd: Decimal | None = None,
        on_spend: Callable[[Spend], Awaitable[None]] | None = None,
    ) -> None:
        """``limit_usd`` None: no limit, the meter only counts. ``on_spend`` is awaited after every call that
        answered."""
        self._ai = ai
        self._limit = limit_usd
        self._on_spend = on_spend
        self.spent = Decimal(0)

    def model_for(self, step: Step) -> str:
        return self._ai.model_for(step)

    async def ask(self, step: Step, instructions: str, prompt: str, schema: type[T]) -> Reply[T]:
        """Ask the inner ``Ai``. ``BudgetReached`` when the limit is reached and ``UnknownPrice`` when the step's model
        has no price, both before the call; an error of the call passes through and is not charged."""
        if self._limit is not None and self.spent >= self._limit:
            raise BudgetReached(f"the limit of {self._limit} USD is reached: {self.spent} USD spent")
        model = self._ai.model_for(step)
        if model not in PRICES:
            raise UnknownPrice(model)
        reply = await self._ai.ask(step, instructions, prompt, schema)
        cost = cost_usd(reply.usage, model)
        self.spent += cost
        if self._on_spend is not None:
            await self._on_spend(Spend(step, model, reply.usage, cost))
        return reply
