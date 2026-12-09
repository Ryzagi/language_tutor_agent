"""The money meter: an ``Ai`` in front of another that counts what every billed call costs at list price and, when it
is given a limit, starts no call once the limit is reached. A call that failed is billed when its ``AiError`` carries a
usage (a refusal, a cut-off answer), so the meter counts it too: the measured cost is never an underestimate (§20). The
provider's own project limit stays the real stop; the meter's limit is optional.

The meter holds no lock: callers that run in parallel each check the limit before their call, so together they can
pass it by at most one call each."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from decimal import Decimal

from coach.ai.api import Ai, AiError, Reply, Step, T, Usage
from coach.ai.prices import cost_usd, price_of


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
        """``limit_usd`` None: no limit, the meter only counts. ``on_spend`` is awaited after every call that was
        billed."""
        self._ai = ai
        self._limit = limit_usd
        self._on_spend = on_spend
        self.spent = Decimal(0)

    def model_for(self, step: Step) -> str:
        return self._ai.model_for(step)

    async def ask(self, step: Step, instructions: str, prompt: str, schema: type[T]) -> Reply[T]:
        """Ask the inner ``Ai``. ``BudgetReached`` when the limit is reached and ``UnknownPrice`` when the step's model
        has no price, both before the call. An ``AiError`` of the call passes through, charged first when it carries
        the usage it was billed."""
        if self._limit is not None and self.spent >= self._limit:
            raise BudgetReached(f"the limit of {self._limit} USD is reached: {self.spent} USD spent")
        model = self._ai.model_for(step)
        price_of(model)  # a model without a price is refused before its call costs anything
        try:
            reply = await self._ai.ask(step, instructions, prompt, schema)
        except AiError as error:
            if error.usage is not None:
                await self._charge(step, model, error.usage)
            raise
        await self._charge(step, model, reply.usage)
        return reply

    async def _charge(self, step: Step, model: str, usage: Usage) -> None:
        cost = cost_usd(usage, model)
        self.spent += cost
        if self._on_spend is not None:
            await self._on_spend(Spend(step, model, usage, cost))
