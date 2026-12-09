"""The money meter: an ``Ai`` in front of another that counts what every billed call costs at list price and the tokens
it used, and, when it is given a limit in money, in tokens or in both, starts no call once either limit is reached. A
call that failed is billed when its ``AiError`` carries a usage (a refusal, a cut-off answer), so the meter counts it
too: the measured cost is never an underestimate (§20). The provider's own project limit stays the real stop; the
meter's limits are optional.

The meter holds no lock: callers that run in parallel each check the limits before their call, so together they can
pass them by at most one call each."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from decimal import Decimal

from coach.ai.api import Ai, AiError, Reply, Step, T, Usage
from coach.ai.prices import cost_usd, price_of


class BudgetReached(Exception):
    """One of the meter's limits is reached, so the call was not made; the message says which."""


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
        limit_tokens: int | None = None,
    ) -> None:
        """``limit_usd`` and ``limit_tokens`` None: no limit of that kind, the meter only counts it. A limit is
        reached once what was counted is equal to it or above. ``on_spend`` is awaited after every call that was
        billed."""
        self._ai = ai
        self._limit = limit_usd
        self._limit_tokens = limit_tokens
        self._on_spend = on_spend
        self.spent = Decimal(0)
        self.tokens = 0  # input plus output tokens of every call counted; a cached input token is an input token

    def model_for(self, step: Step) -> str:
        return self._ai.model_for(step)

    async def ask(self, step: Step, instructions: str, prompt: str, schema: type[T]) -> Reply[T]:
        """Ask the inner ``Ai``. ``BudgetReached`` when a limit is reached and ``UnknownPrice`` when the step's model
        has no price, both before the call. An ``AiError`` of the call passes through, charged first when it carries
        the usage it was billed."""
        if self._limit is not None and self.spent >= self._limit:
            raise BudgetReached(f"the limit of {self._limit} USD is reached: {self.spent} USD spent")
        if self._limit_tokens is not None and self.tokens >= self._limit_tokens:
            raise BudgetReached(f"the limit of {self._limit_tokens} tokens is reached: {self.tokens} tokens used")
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
        self.tokens += usage.input_tokens + usage.output_tokens  # cached_tokens is a part of input_tokens
        if self._on_spend is not None:
            await self._on_spend(Spend(step, model, usage, cost))
