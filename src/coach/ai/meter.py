"""The money meter: an ``Ai`` in front of another that counts what every billed call costs at list price and the tokens
it used, and, when it is given limits, starts no call that a limit refuses. A call that failed is billed when its
``AiError`` carries a usage (a refusal, a cut-off answer), so the meter counts it too: the measured cost is never an
underestimate (§20). The provider's own project limit stays the real stop; the meter's limits are optional.

Its limits are of three kinds: one in money; one in tokens over every call; and one in tokens for each pool, a call
counting against the pool its step's model draws on (OpenAI's free daily tokens come in pools by the kind of model).
A limit in money is reached once what was spent is equal to it or above, and no call starts then. A limit in tokens is
never crossed by a call the meter could foresee: given a reserve, the most tokens a call of each step is expected to
use, the meter starts no call whose reserve, added to the tokens counted and to the reserves of the calls in flight,
would cross a limit the call counts against. A call that uses more than its reserve can still cross it, by what it
used beyond the reserve. With no reserve, a limit in tokens refuses a call only once it is reached.

The calls in flight hold their reserves until they end, so calls made side by side cannot pass a token limit together
the way they can pass the limit in money, which each checks alone."""

from collections import Counter
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from types import MappingProxyType

from coach.ai.api import Ai, AiError, Reply, Step, T, Usage
from coach.ai.prices import cost_usd, price_of

USD = "usd"  # the name of the limit in money, in ``BudgetReached.limit`` and ``Meter.refused``
TOKENS = "tokens"  # the name of the limit in tokens over every call

# The most tokens, input and output, one call of each step is expected to use: what the meter keeps free under a token
# limit before it starts a call of the step. From the pilot's runs of 2026-12-09 and 2026-12-10, with room above what
# they measured: a writer call used 10 to 15 thousand tokens, most of them reasoning, and an audit about 8 thousand.
RESERVE: Mapping[Step, int] = MappingProxyType(
    {
        Step.DRAFT: 16_000,
        Step.AUDIT: 10_000,
        Step.SCREEN: 2_000,
        Step.WRITE: 16_000,
        Step.SENSE: 4_000,
        Step.SOLVE: 4_000,
        Step.PAIRWISE: 3_000,
        Step.EXPLAIN: 5_000,
        Step.SAFETY: 4_000,
        Step.ASK: 5_000,  # the longest prompt is under 3,000, and the adapter caps the answer (MAX_OUTPUT)
    }
)


class BudgetReached(Exception):
    """A limit of the meter refused a call, so it was not made; the message says which and why. ``limit`` names it:
    ``USD``, ``TOKENS`` or a pool's name; "" when the exception was raised elsewhere."""

    def __init__(self, message: str, limit: str = "") -> None:
        super().__init__(message)
        self.limit = limit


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
        *,
        limits: Mapping[str, int] | None = None,
        pool_of: Callable[[Step], str] | None = None,
        reserve: Mapping[Step, int] | None = None,
    ) -> None:
        """``limit_usd`` and ``limit_tokens`` None: no limit of that kind, the meter only counts it. ``limits`` gives
        each pool its limit in tokens, and ``pool_of`` names the pool of each step's calls; the two go together, and
        every step's pool must have a limit. ``reserve`` gives the tokens a call of each step keeps free under a token
        limit before it starts (a step it does not name keeps none), as ``RESERVE`` does. ``on_spend`` is awaited after
        every call that was billed.

        Raises ValueError for ``limits`` without ``pool_of`` or the other way round, for a step whose pool has no
        limit, and for a pool named as the other limits are, ``USD`` or ``TOKENS``."""
        if (limits is None) != (pool_of is None):
            raise ValueError("limits by pool and the pool of each step are given together or not at all")
        if limits is not None and pool_of is not None:
            if {USD, TOKENS} & set(limits):
                raise ValueError(f"a pool may not be named {USD!r} or {TOKENS!r}: those name the other limits")
            unlimited = sorted({pool_of(step) for step in Step} - set(limits))
            if unlimited:
                raise ValueError(f"no limit is given for the pools {', '.join(map(repr, unlimited))}")
        self._ai = ai
        self._limit = limit_usd
        self._limit_tokens = limit_tokens
        self._limits = dict(limits or {})
        self._pool_of = pool_of
        self._reserve = dict(reserve or {})
        self._on_spend = on_spend
        self._held: Counter[str] = Counter()  # the reserves of the calls in flight, by the token limit they count in
        self.spent = Decimal(0)
        self.tokens = 0  # input plus output tokens of every call counted; a cached input token is an input token
        self.pool_tokens: dict[str, int] = dict.fromkeys(self._limits, 0)  # the same, by pool
        self.refused: set[str] = set()  # the limits that refused a call: USD, TOKENS or a pool's name

    def model_for(self, step: Step) -> str:
        return self._ai.model_for(step)

    def afford(self, calls: Mapping[Step, int], what: str = "these calls") -> None:
        """Raises ``BudgetReached`` unless the limits allow every call of ``calls`` (step -> how many) on top of what
        was counted and of the calls in flight: the limit in money is not reached, and no token limit would be crossed
        by the reserves of these calls. ``what`` names the calls in the message. Nothing is held: this only looks."""
        if self._limit is not None and self.spent >= self._limit:
            self.refused.add(USD)
            raise BudgetReached(f"the limit of {self._limit} USD is reached: {self.spent} USD spent", USD)
        needs: Counter[str] = Counter()
        for step, count in calls.items():
            for name in self._counted_in(step):
                needs[name] += count * self._reserve.get(step, 0)
        for name, need in needs.items():
            limit, used, held = self._limit_of(name), self._used(name), self._held[name]
            label = "the limit" if name == TOKENS else f"the {name} pool's limit"
            if used >= limit:
                self.refused.add(name)
                raise BudgetReached(f"{label} of {limit} tokens is reached: {used} tokens used", name)
            if used + held + need > limit:
                self.refused.add(name)
                flight = f", {held} more kept for the calls in flight," if held else ""
                raise BudgetReached(
                    f"{label} of {limit} tokens could be crossed: {used} tokens used{flight} and {what} may use {need}",
                    name,
                )

    def hold(self, calls: Mapping[Step, int], what: str = "these calls") -> "Hold":
        """Keep the reserves of every call of ``calls`` (step -> how many) free until they are made under the hold or
        it is released: ``BudgetReached`` (as ``afford`` raises it, nothing held) unless the limits allow them all now.
        A call made under the hold (``ask``'s ``held``) starts whatever the tokens counted meanwhile, since its reserve
        is kept already: so a run that holds an attempt's calls before its first is never refused a later one."""
        self.afford(calls, what)
        for step, count in calls.items():
            for name in self._counted_in(step):
                self._held[name] += count * self._reserve.get(step, 0)
        return Hold(self, calls)

    async def ask(
        self, step: Step, instructions: str, prompt: str, schema: type[T], *, held: "Hold | None" = None
    ) -> Reply[T]:
        """Ask the inner ``Ai``. ``BudgetReached`` when a limit refuses the call (see ``afford``) and ``UnknownPrice``
        when the step's model has no price, both before the call. While the call is in flight its reserve is held. A
        call made under ``held`` with a call of its step left there is not refused by a token limit: it takes that
        call's reserve from the hold. An ``AiError`` of the call passes through, charged first when it carries the
        usage it was billed."""
        covered = held is not None and held.covers(step)
        self.afford({} if covered else {step: 1}, f"a {step} call")  # covered: the limit in money alone
        model = self._ai.model_for(step)
        price_of(model)  # a model without a price is refused before its call costs anything
        names, reserve = self._counted_in(step), self._reserve.get(step, 0)
        if covered:
            assert held is not None
            held.take(step)  # its reserve, held already, is now this call's, freed when it ends
        else:
            for name in names:
                self._held[name] += reserve
        try:
            try:
                reply = await self._ai.ask(step, instructions, prompt, schema)
            except AiError as error:
                if error.usage is not None:
                    await self._charge(step, model, error.usage)
                raise
            await self._charge(step, model, reply.usage)
            return reply
        finally:
            for name in names:
                self._held[name] -= reserve

    def _counted_in(self, step: Step) -> list[str]:
        """The token limits a call of ``step`` counts against: ``TOKENS`` when there is one, and its pool's."""
        names = [] if self._limit_tokens is None else [TOKENS]
        return names if self._pool_of is None else [*names, self._pool_of(step)]

    def _limit_of(self, name: str) -> int:
        if name == TOKENS:
            assert self._limit_tokens is not None, "only a limit that exists is looked at"
            return self._limit_tokens
        return self._limits[name]

    def _used(self, name: str) -> int:
        return self.tokens if name == TOKENS else self.pool_tokens[name]

    def _free(self, step: Step, count: int) -> None:
        """Free the reserves of ``count`` calls of ``step`` held for calls that will not be made."""
        for name in self._counted_in(step):
            self._held[name] -= count * self._reserve.get(step, 0)

    async def _charge(self, step: Step, model: str, usage: Usage) -> None:
        cost = cost_usd(usage, model)
        tokens = usage.input_tokens + usage.output_tokens  # cached_tokens is a part of input_tokens
        self.spent += cost
        self.tokens += tokens
        if self._pool_of is not None:
            self.pool_tokens[self._pool_of(step)] += tokens
        if self._on_spend is not None:
            await self._on_spend(Spend(step, model, usage, cost))


class Hold:
    """The reserves ``Meter.hold`` keeps for calls to come: each call made under it takes one, and ``release`` frees
    those left, once."""

    def __init__(self, meter: Meter, calls: Mapping[Step, int]) -> None:
        self._meter = meter
        self._left: Counter[Step] = Counter({step: count for step, count in calls.items() if count > 0})

    def covers(self, step: Step) -> bool:
        """Whether a call of ``step`` is left under the hold."""
        return self._left[step] > 0

    def take(self, step: Step) -> None:
        """One call of ``step`` is made under the hold: its reserve is that call's now, no longer the hold's."""
        assert self.covers(step), "a call takes only a reserve the hold has left"
        self._left[step] -= 1

    def release(self) -> None:
        """Free the reserves of the calls not made under the hold; a second release frees nothing."""
        for step, count in self._left.items():
            if count > 0:
                self._meter._free(step, count)
        self._left.clear()
