"""The interface to an AI, its list prices and the money meter in front of it; the scripted fake the pipeline's tests
use in its place."""

import asyncio
from decimal import Decimal

import pytest
from pydantic import BaseModel

from coach.ai.api import WRITER_STEPS, AiError, AiOutOfQuota, AiRefused, Reply, Step, Usage
from coach.ai.meter import RESERVE, TOKENS, BudgetReached, Meter, Spend
from coach.ai.prices import UnknownPrice, cost_usd
from tests.pipeline.fake_ai import AnsweringAi, Call, ScriptedAi


class Note(BaseModel):
    text: str


class Verdict(BaseModel):
    passed: bool


def test_usage_adds_field_by_field():
    assert Usage(1, 2, 3) + Usage(10, 20, 30) == Usage(11, 22, 33)


def test_only_drafting_and_writing_use_the_writer_model():
    assert WRITER_STEPS == {Step.DRAFT, Step.WRITE}


def test_a_refusal_and_an_exhausted_quota_are_errors_a_retry_would_not_mend():
    for error in (AiRefused("refused"), AiOutOfQuota("insufficient quota")):
        assert isinstance(error, AiError) and error.retryable is False and error.usage is None
    assert AiError("server error", retryable=True).retryable is True


def test_a_failed_call_can_say_what_it_was_billed():
    assert AiError("cut off", retryable=True, usage=Usage(5, 6)).usage == Usage(5, 6)
    assert AiRefused("refused", usage=Usage(1, 2)).usage == Usage(1, 2)
    assert AiOutOfQuota("insufficient quota", usage=Usage(3, 4)).usage == Usage(3, 4)


def test_cost_at_list_prices():
    assert cost_usd(Usage(1_000_000, 100_000), "gpt-5.4") == Decimal("4.00")
    assert cost_usd(Usage(1_000_000, 0, cached_tokens=900_000), "gpt-5.4") == Decimal("2.50")  # cached charged as input
    assert cost_usd(Usage(1_000_000, 1_000_000), "gpt-5.4-mini") == Decimal("5.25")


def test_a_model_without_a_price_is_refused():
    with pytest.raises(UnknownPrice) as raised:
        cost_usd(Usage(1, 1), "some-new-model")
    assert str(raised.value) == "no list price for model 'some-new-model'"
    assert raised.value.args == ("some-new-model",)  # still a KeyError of the model


async def test_the_meter_charges_each_call_and_refuses_once_the_limit_is_reached():
    ai = ScriptedAi(usage=Usage(1_000_000, 0))  # 2.50 a call
    ai.push(Step.WRITE, Note(text="a"), Note(text="b"), Note(text="c"))
    spends = []

    async def on_spend(spend):
        spends.append(spend)

    meter = Meter(ai, Decimal("5.00"), on_spend)
    await meter.ask(Step.WRITE, "i", "p", Note)
    await meter.ask(Step.WRITE, "i", "p", Note)
    assert meter.spent == Decimal("5.00") and [s.cost for s in spends] == [Decimal("2.50")] * 2
    with pytest.raises(BudgetReached):
        await meter.ask(Step.WRITE, "i", "p", Note)
    assert len(ai.calls) == 2  # the third call never started


async def test_a_zero_limit_refuses_the_first_call():
    ai = ScriptedAi()
    ai.push(Step.WRITE, Note(text="a"))
    with pytest.raises(BudgetReached):
        await Meter(ai, Decimal(0)).ask(Step.WRITE, "i", "p", Note)
    assert ai.calls == []


async def test_a_meter_without_a_limit_counts_and_never_refuses():
    ai = ScriptedAi(usage=Usage(1_000_000, 0))  # 2.50 a call
    ai.push(Step.SOLVE, Note(text="a"), Note(text="b"), Note(text="c"))
    spends = []

    async def on_spend(spend):
        spends.append(spend)

    meter = Meter(ai, on_spend=on_spend)
    replies = [await meter.ask(Step.SOLVE, "i", "p", Note) for _ in range(3)]
    assert [reply.parsed.text for reply in replies] == ["a", "b", "c"]
    assert meter.spent == Decimal("7.50") and meter.tokens == 3_000_000 and len(ai.calls) == 3
    assert spends == [Spend(Step.SOLVE, "gpt-5.4", Usage(1_000_000, 0), Decimal("2.50"))] * 3
    assert meter.model_for(Step.SOLVE) == "gpt-5.4"


async def test_a_failed_call_is_not_charged_and_its_error_passes_through():
    ai = ScriptedAi()
    error = AiError("server error", retryable=True)
    ai.push(Step.SOLVE, error)
    spends = []

    async def on_spend(spend):
        spends.append(spend)

    meter = Meter(ai, Decimal("5.00"), on_spend)
    with pytest.raises(AiError) as raised:
        await meter.ask(Step.SOLVE, "i", "p", Note)
    assert raised.value is error and meter.spent == 0 and spends == []


async def test_a_failed_call_that_was_billed_is_charged_and_its_error_passes_through():
    ai = ScriptedAi()
    error = AiRefused("no", usage=Usage(1_000_000, 0))  # 2.50
    ai.push(Step.EXPLAIN, error)
    spends = []

    async def on_spend(spend):
        spends.append(spend)

    meter = Meter(ai, Decimal("5.00"), on_spend)
    with pytest.raises(AiRefused) as raised:
        await meter.ask(Step.EXPLAIN, "i", "p", Note)
    assert raised.value is error and meter.spent == Decimal("2.50")
    assert spends == [Spend(Step.EXPLAIN, "gpt-5.4", Usage(1_000_000, 0), Decimal("2.50"))]


async def test_a_limit_between_two_calls_is_passed_by_one_call_and_no_more():
    ai = ScriptedAi(usage=Usage(1_000_000, 0))  # 2.50 a call
    ai.push(Step.WRITE, Note(text="a"), Note(text="b"), Note(text="c"))
    meter = Meter(ai, Decimal("4.00"))
    await meter.ask(Step.WRITE, "i", "p", Note)
    await meter.ask(Step.WRITE, "i", "p", Note)  # 2.50 spent is under the limit, so this one starts
    assert meter.spent == Decimal("5.00")
    with pytest.raises(BudgetReached):
        await meter.ask(Step.WRITE, "i", "p", Note)
    assert len(ai.calls) == 2


async def test_a_token_limit_refuses_once_it_is_reached():
    ai = ScriptedAi(usage=Usage(100, 50))  # 150 tokens a call
    ai.push(Step.WRITE, Note(text="a"), Note(text="b"), Note(text="c"))
    meter = Meter(ai, limit_tokens=300)
    await meter.ask(Step.WRITE, "i", "p", Note)
    await meter.ask(Step.WRITE, "i", "p", Note)
    assert meter.tokens == 300
    with pytest.raises(BudgetReached):
        await meter.ask(Step.WRITE, "i", "p", Note)
    assert len(ai.calls) == 2  # the third call never started


async def test_cached_input_tokens_count():
    ai = ScriptedAi(usage=Usage(100, 50, cached_tokens=90))
    ai.push(Step.SOLVE, Note(text="a"))
    meter = Meter(ai)
    await meter.ask(Step.SOLVE, "i", "p", Note)
    assert meter.tokens == 150  # the 90 cached tokens are 90 of the 100 input tokens: counted once, not left out


@pytest.mark.parametrize(
    ("limit_usd", "limit_tokens", "said"),
    [
        (Decimal("0.0005"), 1_000_000, "the limit of 0.0005 USD is reached"),
        (Decimal(100), 100, "the limit of 100 tokens is reached"),
    ],
    ids=["the-money", "the-tokens"],
)
async def test_either_limit_stops_the_meter_and_the_error_says_which(limit_usd, limit_tokens, said):
    ai = ScriptedAi(usage=Usage(100, 50))  # 150 tokens and 0.001 USD a call
    ai.push(Step.WRITE, Note(text="a"), Note(text="b"))
    meter = Meter(ai, limit_usd, limit_tokens=limit_tokens)
    await meter.ask(Step.WRITE, "i", "p", Note)
    with pytest.raises(BudgetReached) as raised:
        await meter.ask(Step.WRITE, "i", "p", Note)
    assert str(raised.value).startswith(said)
    assert len(ai.calls) == 1


async def test_a_billed_failure_counts_its_tokens():
    ai = ScriptedAi()
    ai.push(Step.EXPLAIN, AiRefused("no", usage=Usage(100, 50)), AiError("server error", retryable=True))
    meter = Meter(ai, limit_tokens=1000)
    with pytest.raises(AiRefused):
        await meter.ask(Step.EXPLAIN, "i", "p", Note)
    assert meter.tokens == 150
    with pytest.raises(AiError):
        await meter.ask(Step.EXPLAIN, "i", "p", Note)
    assert meter.tokens == 150  # a failure that was not billed counts no token


async def test_a_model_without_a_price_stops_the_meter_before_the_call():
    ai = ScriptedAi(model="x")
    ai.push(Step.WRITE, Note(text="a"))
    with pytest.raises(UnknownPrice):
        await Meter(ai).ask(Step.WRITE, "i", "p", Note)
    assert ai.calls == []


async def test_the_scripted_ai_answers_in_order_and_fails_on_an_unexpected_call():
    ai = ScriptedAi(usage=Usage(7, 3), model="m")
    ai.push(Step.WRITE, Note(text="w1"), Note(text="w2"))
    ai.push(Step.SOLVE, Note(text="s1"))
    assert await ai.ask(Step.WRITE, "write it", "theme a", Note) == Reply(Note(text="w1"), Usage(7, 3), "m")
    assert (await ai.ask(Step.SOLVE, "i", "p", Note)).parsed == Note(text="s1")
    assert (await ai.ask(Step.WRITE, "i", "p", Note)).parsed == Note(text="w2")
    assert ai.calls[0] == Call(Step.WRITE, "write it", "theme a", Note)
    assert [call.step for call in ai.calls] == [Step.WRITE, Step.SOLVE, Step.WRITE]
    assert ai.model_for(Step.AUDIT) == "m"
    with pytest.raises(AssertionError, match="solve"):
        await ai.ask(Step.SOLVE, "i", "p", Note)
    ai.push(Step.SAFETY, Note(text="not a verdict"))
    with pytest.raises(TypeError, match="Verdict"):
        await ai.ask(Step.SAFETY, "i", "p", Verdict)


# The reserve and the pools


def test_the_reserve_covers_every_step():
    assert set(RESERVE) == set(Step) and all(tokens > 0 for tokens in RESERVE.values())


async def test_with_a_reserve_no_call_starts_that_could_cross_the_token_limit():
    ai = ScriptedAi(usage=Usage(100, 50))  # 150 tokens a call
    ai.push(Step.WRITE, Note(text="a"), Note(text="b"))
    ai.push(Step.SOLVE, Note(text="c"), Note(text="d"))
    meter = Meter(ai, limit_tokens=900, reserve={Step.WRITE: 800, Step.SOLVE: 100})
    await meter.ask(Step.WRITE, "i", "p", Note)  # 0 + 800 <= 900
    with pytest.raises(BudgetReached) as raised:
        await meter.ask(Step.WRITE, "i", "p", Note)  # 150 + 800 > 900: it could cross the limit
    assert str(raised.value) == "the limit of 900 tokens could be crossed: 150 tokens used and a write call may use 800"
    assert raised.value.limit == TOKENS and meter.refused == {TOKENS}
    await meter.ask(Step.SOLVE, "i", "p", Note)  # a smaller call still fits: 150 + 100 <= 900
    assert len(ai.calls) == 2 and meter.tokens == 300


async def test_a_limit_the_reserve_reaches_exactly_lets_the_call_start():
    ai = ScriptedAi(usage=Usage(100, 50))
    ai.push(Step.WRITE, Note(text="a"))
    meter = Meter(ai, limit_tokens=800, reserve={Step.WRITE: 800})
    await meter.ask(Step.WRITE, "i", "p", Note)
    assert meter.tokens == 150


async def test_calls_in_flight_hold_their_reserve_so_together_they_cannot_cross_the_limit():
    ai = AnsweringAi(lambda call: Note(text="a"))  # gives way once before it answers: the calls interleave
    meter = Meter(ai, limit_tokens=2_000, reserve={Step.WRITE: 800})
    replies = await asyncio.gather(*(meter.ask(Step.WRITE, "i", "p", Note) for _ in range(3)), return_exceptions=True)
    assert [isinstance(reply, BudgetReached) for reply in replies] == [False, False, True]
    assert str(replies[2]) == (
        "the limit of 2000 tokens could be crossed: 0 tokens used, 1600 more kept for the calls in flight, and a write"
        " call may use 800"
    )
    assert len(ai.calls) == 2  # without the reserves held, all three would have started at 0 tokens


async def test_each_pool_has_its_own_limit_and_a_call_counts_against_its_step_s_pool():
    ai = ScriptedAi(usage=Usage(100, 50))
    ai.push(Step.WRITE, Note(text="w1"), Note(text="w2"))
    ai.push(Step.SOLVE, Note(text="s1"), Note(text="s2"), Note(text="s3"))
    pools = {"writer": 1_000, "checker": 400}
    meter = Meter(ai, limits=pools, pool_of=lambda step: "writer" if step is Step.WRITE else "checker")
    await meter.ask(Step.SOLVE, "i", "p", Note)
    await meter.ask(Step.SOLVE, "i", "p", Note)
    await meter.ask(Step.SOLVE, "i", "p", Note)  # 300 of the checker's 400: not reached yet
    with pytest.raises(BudgetReached) as raised:
        await meter.ask(Step.SOLVE, "i", "p", Note)
    assert str(raised.value) == "the checker pool's limit of 400 tokens is reached: 450 tokens used"
    assert raised.value.limit == "checker" and meter.refused == {"checker"}
    await meter.ask(Step.WRITE, "i", "p", Note)  # the writer's pool is untouched by the checks
    assert meter.pool_tokens == {"writer": 150, "checker": 450} and meter.tokens == 600


async def test_a_pool_s_reserve_refuses_a_call_its_own_pool_could_not_pay():
    ai = ScriptedAi(usage=Usage(100, 50))
    ai.push(Step.WRITE, Note(text="w"))
    meter = Meter(
        ai,
        limits={"writer": 20_000, "checker": 3_000},
        pool_of=lambda step: "writer" if step is Step.WRITE else "checker",
        reserve=RESERVE,
    )
    with pytest.raises(BudgetReached) as raised:
        await meter.ask(Step.SOLVE, "i", "p", Note)
    assert raised.value.limit == "checker" and "a solve call may use 4000" in str(raised.value)
    await meter.ask(Step.WRITE, "i", "p", Note)
    assert [call.step for call in ai.calls] == [Step.WRITE]


async def test_afford_looks_at_several_calls_at_once_and_holds_nothing():
    ai = ScriptedAi(usage=Usage(100, 50))
    ai.push(Step.WRITE, Note(text="w"))
    meter = Meter(
        ai,
        limits={"writer": 20_000, "checker": 20_000},
        pool_of=lambda step: "writer" if step is Step.WRITE else "checker",
        reserve=RESERVE,
    )
    attempt = {Step.WRITE: 1, Step.SENSE: 1, Step.SOLVE: 2, Step.PAIRWISE: 3, Step.EXPLAIN: 1, Step.SAFETY: 1}
    with pytest.raises(BudgetReached) as raised:
        meter.afford(attempt, "an attempt")  # its checks need 30000 of the checker's 20000
    assert str(raised.value) == (
        "the checker pool's limit of 20000 tokens could be crossed: 0 tokens used and an attempt may use 30000"
    )
    meter.afford({Step.WRITE: 1, Step.SOLVE: 5})  # 16000 and 20000: both fit
    await meter.ask(Step.WRITE, "i", "p", Note)  # afford held nothing
    assert meter.pool_tokens == {"writer": 150, "checker": 0}


async def test_a_hold_keeps_an_attempt_s_reserve_so_its_checks_are_never_refused_after_its_draft_was_paid():
    # The writer's call uses far more than its reserve: without the hold, the check after it could not start.
    ai = ScriptedAi(usage=Usage(9_000, 0))
    ai.push(Step.WRITE, Note(text="w"))
    ai.push(Step.SOLVE, Note(text="s1"), Note(text="s2"))
    meter = Meter(ai, limit_tokens=1_200, reserve={Step.WRITE: 1_000, Step.SOLVE: 100})
    held = meter.hold({Step.WRITE: 1, Step.SOLVE: 2}, "an attempt")  # 1200 of 1200
    await meter.ask(Step.WRITE, "i", "p", Note, held=held)
    await meter.ask(Step.SOLVE, "i", "p", Note, held=held)  # 9000 used, over the limit: held for it all the same
    await meter.ask(Step.SOLVE, "i", "p", Note, held=held)
    assert meter.tokens == 27_000 and [call.step for call in ai.calls] == [Step.WRITE, Step.SOLVE, Step.SOLVE]
    held.release()
    with pytest.raises(BudgetReached):  # beyond the hold, the limit applies again
        await meter.ask(Step.SOLVE, "i", "p", Note, held=held)


async def test_a_hold_is_refused_as_a_whole_and_while_held_it_keeps_other_calls_out():
    ai = ScriptedAi(usage=Usage(10, 0))
    ai.push(Step.SOLVE, Note(text="s1"))
    meter = Meter(ai, limit_tokens=1_000, reserve={Step.WRITE: 800, Step.SOLVE: 300})
    with pytest.raises(BudgetReached):
        meter.hold({Step.WRITE: 1, Step.SOLVE: 1}, "an attempt")  # 1100 could cross 1000: nothing is held
    held = meter.hold({Step.WRITE: 1}, "an attempt")
    with pytest.raises(BudgetReached) as raised:
        await meter.ask(Step.SOLVE, "i", "p", Note)  # another call: 800 kept for the hold, and 300 more is too much
    assert "800 more kept for the calls in flight" in str(raised.value)
    held.release()
    held.release()  # once is enough: nothing is freed twice
    await meter.ask(Step.SOLVE, "i", "p", Note)
    assert len(ai.calls) == 1


@pytest.mark.parametrize(
    "limits, pool_of",
    [
        ({"writer": 1}, None),
        (None, lambda step: "writer"),
        ({"writer": 1}, lambda step: "writer" if step is Step.WRITE else "checker"),
        ({"tokens": 1}, lambda step: "tokens"),
    ],
    ids=["no-pool-of", "no-limits", "a-pool-without-a-limit", "a-pool-named-tokens"],
)
def test_limits_by_pool_that_cannot_be_kept_are_refused(limits, pool_of):
    with pytest.raises(ValueError):
        Meter(ScriptedAi(), limits=limits, pool_of=pool_of)
