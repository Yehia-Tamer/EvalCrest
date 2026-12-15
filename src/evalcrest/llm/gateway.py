import asyncio
import time
from collections.abc import Mapping
from typing import Literal, Protocol

import structlog
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from evalcrest.llm.cost import ModelPrice, UnknownModelError, cost_usd
from evalcrest.llm.ledger import CostLedger, LLMCall

# A longer wait means an hourly or daily limit, which waiting a little won't fix.
MAX_RATE_LIMIT_WAIT_S = 60.0

log = structlog.get_logger()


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


class RateLimitedError(LLMError):
    """The provider refused the call for now (HTTP 429) and said how long to wait."""

    def __init__(self, message: str, retry_after_s: float) -> None:
        super().__init__(message)
        self.retry_after_s = retry_after_s


class LLMGateway:
    """The one place Evalcrest calls an LLM: budget, validation, retry, cost."""

    def __init__(
        self,
        provider: Provider,
        ledger: CostLedger,
        prices: Mapping[str, ModelPrice],
        timeout_s: float = 30.0,
        rate_limit_retries: int = 3,
    ) -> None:
        if timeout_s <= 0:
            raise ValueError("Timeout must be greater than 0")

        self.timeout_s = timeout_s
        self.provider = provider
        self.ledger = ledger
        self.prices = prices
        self.rate_limit_retries = rate_limit_retries

    async def structured[T: BaseModel](
        self, *, agent: str, model: str, schema: type[T], messages: list[Message]
    ) -> T:
        if model not in self.prices:
            raise UnknownModelError(f"no price for model {model!r}")
        history = list(messages)
        for attempt in (1, 2):
            reply, latency_ms = await self._complete(agent, model, history, schema)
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

    async def _complete(
        self, agent: str, model: str, messages: list[Message], schema: type[BaseModel]
    ) -> tuple[ProviderReply, int]:
        """Get one raw reply and its latency, waiting and retrying while rate-limited."""
        retries_left = self.rate_limit_retries
        while True:
            self.ledger.check()
            start = time.perf_counter()
            try:
                async with asyncio.timeout(self.timeout_s):
                    reply = await self.provider.complete(model, messages, schema)
                return reply, _elapsed_ms(start)
            except TimeoutError as e:
                message = f"timed out after {self.timeout_s}s"
                self._record_failure(agent, model, start, message)
                raise LLMError(f"{agent}: {message}") from e
            except RateLimitedError as e:
                self._record_failure(agent, model, start, str(e))
                if retries_left == 0 or e.retry_after_s > MAX_RATE_LIMIT_WAIT_S:
                    raise
                wait_s = e.retry_after_s

            # Outside asyncio.timeout: waiting for the limit to reset isn't a stalled call.
            retries_left -= 1
            log.warning("llm_rate_limited", agent=agent, model=model, wait_s=wait_s)
            await asyncio.sleep(wait_s)

    def _record_failure(self, agent: str, model: str, start: float, error: str) -> None:
        """Record a call that got no reply, so it used no tokens we know of."""
        self.ledger.record(
            LLMCall(
                agent=agent,
                model=model,
                input_tokens=0,
                output_tokens=0,
                cost_usd=0.0,
                latency_ms=_elapsed_ms(start),
                ok=False,
                error=error,
            )
        )


def _elapsed_ms(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)
