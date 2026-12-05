import asyncio
import time
from collections.abc import Mapping
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from evalcrest.llm.cost import ModelPrice, UnknownModelError, cost_usd
from evalcrest.llm.ledger import CostLedger, LLMCall


class Message(BaseModel):
    """One chat message sent to the model."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    role: Literal["system", "user", "assistant"]
    content: str


class ProviderReply(BaseModel):
    """What a provider returns: the model's raw text and the tokens it used."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    text: str  # raw JSON text, NOT yet validated
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)


class Provider(Protocol):
    """Anything that can send messages to a model and return its raw reply."""

    async def complete(
        self, model: str, messages: list[Message], schema: type[BaseModel]
    ) -> ProviderReply: ...


class LLMError(Exception):
    """An LLM call failed: it timed out, or still returned invalid output after one retry."""


class LLMGateway:
    """The one place Evalcrest calls an LLM: budget, validation, retry, cost."""

    def __init__(
        self,
        provider: Provider,
        ledger: CostLedger,
        prices: Mapping[str, ModelPrice],
        timeout_s: float = 30.0,
    ) -> None:
        if timeout_s <= 0:
            raise ValueError("Timeout must be greater than 0")

        self.timeout_s = timeout_s
        self.provider = provider
        self.ledger = ledger
        self.prices = prices

    async def structured[T: BaseModel](
        self, *, agent: str, model: str, schema: type[T], messages: list[Message]
    ) -> T:
        if model not in self.prices:
            raise UnknownModelError(f"no price for model {model!r}")
        history = list(messages)
        for attempt in (1, 2):
            self.ledger.check()
            start = time.perf_counter()
            try:
                async with asyncio.timeout(self.timeout_s):
                    reply = await self.provider.complete(model, history, schema)
            except TimeoutError as e:
                self.ledger.record(
                    LLMCall(
                        agent=agent,
                        model=model,
                        input_tokens=0,
                        output_tokens=0,
                        cost_usd=0.0,
                        latency_ms=int((time.perf_counter() - start) * 1000),
                        ok=False,
                        error=f"timed out after {self.timeout_s}s",
                    )
                )
                raise LLMError(f"{agent}: timed out after {self.timeout_s}s") from e
            latency_ms = int((time.perf_counter() - start) * 1000)
            cost = cost_usd(self.prices, model, reply.input_tokens, reply.output_tokens)
            try:
                result = schema.model_validate_json(reply.text)
            except ValidationError as e:
                self.ledger.record(
                    LLMCall(
                        agent=agent,
                        model=model,
                        input_tokens=reply.input_tokens,
                        output_tokens=reply.output_tokens,
                        cost_usd=cost,
                        latency_ms=latency_ms,
                        ok=False,
                        error=str(e),
                    )
                )
                if attempt == 2:
                    raise LLMError(f"{agent}: invalid output after retry") from e
                history += [
                    Message(role="assistant", content=reply.text),
                    Message(
                        role="user",
                        content=(
                            f"Your reply did not match the schema: {e}\n"
                            "Reply again with only valid JSON."
                        ),
                    ),
                ]
                continue

            self.ledger.record(
                LLMCall(
                    agent=agent,
                    model=model,
                    input_tokens=reply.input_tokens,
                    output_tokens=reply.output_tokens,
                    cost_usd=cost,
                    latency_ms=latency_ms,
                    ok=True,
                )
            )
            return result
        raise AssertionError("unreachable")
