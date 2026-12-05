import pytest
from pydantic import BaseModel

from evalcrest.llm.cost import ModelPrice, UnknownModelError
from evalcrest.llm.gateway import LLMError, LLMGateway, Message, ProviderReply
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
    """Returns scripted replies in order and remembers what it was sent."""

    def __init__(self, *texts: str) -> None:
        self.texts = list(texts)
        self.calls: list[list[Message]] = []

    async def complete(
        self, model: str, messages: list[Message], schema: type[BaseModel]
    ) -> ProviderReply:
        self.calls.append(list(messages))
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
