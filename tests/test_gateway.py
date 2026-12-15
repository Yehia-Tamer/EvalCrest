import asyncio

import pytest
from pydantic import BaseModel

from evalcrest.llm.cost import ModelPrice, UnknownModelError
from evalcrest.llm.gateway import (
    LLMError,
    LLMGateway,
    Message,
    ProviderReply,
    RateLimitedError,
)
from evalcrest.llm.ledger import BudgetExceededError, CostLedger, LLMCall

PRICES = {"m": ModelPrice(input_per_mtok=1.0, output_per_mtok=5.0)}
MESSAGES = [Message(role="user", content="Did it pass?")]


class Verdict(BaseModel):
    passed: bool
    reason: str


def make_call(cost_usd: float, ok: bool = True) -> LLMCall:
    return LLMCall(
        agent="judge",
        model="m",
        input_tokens=10,
        output_tokens=5,
        cost_usd=cost_usd,
        latency_ms=100,
        ok=ok,
    )


class FakeProvider:
    def __init__(self, *texts: str, delay_s: float = 0.0) -> None:
        self.texts = list(texts)
        self.delay_s = delay_s
        self.calls: list[list[Message]] = []

    async def complete(
        self, model: str, messages: list[Message], schema: type[BaseModel]
    ) -> ProviderReply:
        self.calls.append(list(messages))
        await asyncio.sleep(self.delay_s)
        return ProviderReply(text=self.texts.pop(0), input_tokens=1_000, output_tokens=200)


VALID = '{"passed": true, "reason": "matches the gold answer"}'
INVALID = '{"passed": "maybe"}'


async def test_valid_reply_is_returned() -> None:
    provider = FakeProvider(VALID)
    gateway = LLMGateway(provider, CostLedger(1.0), PRICES)

    verdict = await gateway.structured(agent="judge", model="m", schema=Verdict, messages=MESSAGES)

    assert isinstance(verdict, Verdict)
    assert verdict.passed is True
    assert len(gateway.ledger.calls) == 1
    assert gateway.ledger.calls[0].ok is True
    assert gateway.ledger.total_usd == pytest.approx(0.002)


async def test_retry_succeeds() -> None:
    provider = FakeProvider(INVALID, VALID)
    gateway = LLMGateway(provider, CostLedger(1.0), PRICES)

    verdict = await gateway.structured(agent="judge", model="m", schema=Verdict, messages=MESSAGES)

    assert isinstance(verdict, Verdict)
    assert len(provider.calls) == 2
    assert [m.role for m in provider.calls[1]] == ["user", "assistant", "user"]
    assert [c.ok for c in gateway.ledger.calls] == [False, True]


async def test_retry_fails_after_two_attempts() -> None:
    provider = FakeProvider(INVALID, INVALID)
    gateway = LLMGateway(provider, CostLedger(1.0), PRICES)

    with pytest.raises(LLMError, match="judge: invalid output after retry"):
        await gateway.structured(agent="judge", model="m", schema=Verdict, messages=MESSAGES)

    assert len(provider.calls) == 2


async def test_unknown_model_is_rejected_before_calling() -> None:
    provider = FakeProvider(VALID)
    gateway = LLMGateway(provider, CostLedger(1.0), PRICES)

    with pytest.raises(UnknownModelError, match="no price for model"):
        await gateway.structured(agent="judge", model="typo", schema=Verdict, messages=MESSAGES)

    assert provider.calls == []


async def test_spent_budget_blocks_the_call() -> None:
    provider = FakeProvider(VALID)
    gateway = LLMGateway(provider, CostLedger(0.1), PRICES)

    gateway.ledger.record(make_call(0.1))

    with pytest.raises(BudgetExceededError, match="budget exceeded"):
        await gateway.structured(agent="judge", model="m", schema=Verdict, messages=MESSAGES)

    assert provider.calls == []


async def test_budget_runs_out_before_retry() -> None:
    provider = FakeProvider(INVALID, VALID)
    gateway = LLMGateway(provider, CostLedger(0.002), PRICES)

    with pytest.raises(BudgetExceededError, match="budget exceeded"):
        await gateway.structured(agent="judge", model="m", schema=Verdict, messages=MESSAGES)

    assert len(provider.calls) == 1


async def test_callers_messages_are_not_changed() -> None:
    provider = FakeProvider(INVALID, VALID)
    gateway = LLMGateway(provider, CostLedger(1.0), PRICES)

    await gateway.structured(agent="judge", model="m", schema=Verdict, messages=MESSAGES)

    assert len(MESSAGES) == 1


async def test_slow_provider_times_out() -> None:
    provider = FakeProvider(VALID, delay_s=1.0)
    gateway = LLMGateway(provider, CostLedger(1.0), PRICES, 0.01)

    with pytest.raises(LLMError, match="timed out"):
        await gateway.structured(agent="judge", model="m", schema=Verdict, messages=MESSAGES)

    assert len(provider.calls) == 1
    assert gateway.ledger.calls[0].ok is False
    assert "timed out" in (gateway.ledger.calls[0].error or "")


async def test_timeout_is_not_retried() -> None:
    provider = FakeProvider(VALID, delay_s=1.0)
    gateway = LLMGateway(provider, CostLedger(1.0), PRICES, 0.01)

    with pytest.raises(LLMError, match="timed out"):
        await gateway.structured(agent="judge", model="m", schema=Verdict, messages=MESSAGES)

    assert len(provider.calls) == 1


@pytest.mark.parametrize("timeout", [0.0, -1.0])
def test_bad_timeout_is_rejected(timeout: float) -> None:
    provider = FakeProvider(VALID, delay_s=1)

    with pytest.raises(ValueError, match="Timeout must be greater than 0"):
        LLMGateway(provider, CostLedger(1.0), PRICES, timeout)


# --- Rate limits ---


class RateLimitedProvider(FakeProvider):
    """Refuses the first calls with a 429, one per wait given, then replies normally."""

    def __init__(self, *texts: str, waits: list[float]) -> None:
        super().__init__(*texts)
        self.waits = list(waits)

    async def complete(
        self, model: str, messages: list[Message], schema: type[BaseModel]
    ) -> ProviderReply:
        if self.waits:
            self.calls.append(list(messages))
            raise RateLimitedError("groq: HTTP 429", retry_after_s=self.waits.pop(0))
        return await super().complete(model, messages, schema)


async def test_rate_limited_call_is_retried() -> None:
    provider = RateLimitedProvider(VALID, waits=[0, 0, 0])
    gateway = LLMGateway(provider, CostLedger(1.0), PRICES)

    verdict = await gateway.structured(agent="judge", model="m", schema=Verdict, messages=MESSAGES)

    assert verdict.passed is True
    assert [c.ok for c in gateway.ledger.calls] == [False, False, False, True]


async def test_rate_limit_wait_does_not_count_against_the_timeout() -> None:
    provider = RateLimitedProvider(VALID, waits=[0.3])
    gateway = LLMGateway(provider, CostLedger(1.0), PRICES, timeout_s=0.1)
    loop = asyncio.get_running_loop()
    start = loop.time()

    await gateway.structured(agent="judge", model="m", schema=Verdict, messages=MESSAGES)

    assert loop.time() - start >= 0.25  # it really waited, for longer than the timeout


async def test_rate_limit_gives_up_after_three_retries() -> None:
    provider = RateLimitedProvider(VALID, waits=[0, 0, 0, 0])
    gateway = LLMGateway(provider, CostLedger(1.0), PRICES)

    with pytest.raises(LLMError, match="HTTP 429"):
        await gateway.structured(agent="judge", model="m", schema=Verdict, messages=MESSAGES)

    assert len(provider.calls) == 4


async def test_long_rate_limit_wait_fails_at_once() -> None:
    provider = RateLimitedProvider(VALID, waits=[600])
    gateway = LLMGateway(provider, CostLedger(1.0), PRICES)

    with pytest.raises(LLMError, match="HTTP 429"):
        await gateway.structured(agent="judge", model="m", schema=Verdict, messages=MESSAGES)

    assert len(provider.calls) == 1


async def test_rate_limit_does_not_use_up_the_repair_retry() -> None:
    provider = RateLimitedProvider(INVALID, VALID, waits=[0])
    gateway = LLMGateway(provider, CostLedger(1.0), PRICES)

    verdict = await gateway.structured(agent="judge", model="m", schema=Verdict, messages=MESSAGES)

    assert verdict.passed is True
    assert len(provider.calls) == 3
