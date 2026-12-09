"""The interface to an AI, its list prices and the money meter in front of it; the scripted fake the pipeline's tests
use in its place."""

from decimal import Decimal

import pytest
from pydantic import BaseModel

from coach.ai.api import WRITER_STEPS, AiError, AiOutOfQuota, AiRefused, Reply, Step, Usage
from coach.ai.meter import BudgetReached, Meter, Spend
from coach.ai.prices import UnknownPrice, cost_usd
from tests.pipeline.fake_ai import Call, ScriptedAi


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
