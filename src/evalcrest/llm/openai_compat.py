import math
import re
from typing import Any

import httpx
from pydantic import BaseModel, SecretStr

from evalcrest.llm.gateway import LLMError, Message, ProviderReply, RateLimitedError

DEFAULT_RATE_LIMIT_WAIT_S = 10.0  # used when a 429 doesn't say how long to wait

_TRY_AGAIN = re.compile(r"try again in ((?:\d+(?:\.\d+)?(?:ms|h|m|s))+)")
_DURATION_PART = re.compile(r"(\d+(?:\.\d+)?)(ms|h|m|s)")
_UNIT_SECONDS = {"h": 3600.0, "m": 60.0, "s": 1.0, "ms": 0.001}
_ORG_ID = re.compile(r"\borg[-_]\w{10,}")


class OpenAICompatibleProvider:
    """Calls any OpenAI-compatible chat API (Groq, OpenRouter) and returns the raw reply."""

    def __init__(self, name: str, base_url: str, api_key: SecretStr) -> None:
        self.name = name
        self._client = httpx.AsyncClient(
            base_url=base_url,
            headers={"Authorization": f"Bearer {api_key.get_secret_value()}"},
            timeout=120.0,
        )

    async def __aenter__(self) -> "OpenAICompatibleProvider":
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self._client.aclose()

    async def complete(
        self, model: str, messages: list[Message], schema: type[BaseModel]
    ) -> ProviderReply:
        body: dict[str, Any] = {
            "model": model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": schema.__name__, "schema": schema.model_json_schema()},
            },
            "temperature": 0,
        }
        try:
            response = await self._client.post("/chat/completions", json=body)
            response.raise_for_status()
        except httpx.HTTPStatusError as e:
            message = f"{self.name}: HTTP {e.response.status_code}{_error_detail(e.response)}"
            if e.response.status_code == 429:
                raise RateLimitedError(message, _retry_after_s(e.response)) from e
            raise LLMError(message) from e
        except httpx.TransportError as e:
            raise LLMError(f"{self.name}: request failed ({type(e).__name__})") from e

        data = response.json()
        usage = data.get("usage")
        if usage is None:
            raise LLMError(f"{self.name}: reply has no token usage")
        return ProviderReply(
            text=data["choices"][0]["message"]["content"] or "",
            input_tokens=usage["prompt_tokens"],
            output_tokens=usage["completion_tokens"],
        )


def _error_message(response: httpx.Response) -> str:
    """The provider's own error message, or an empty string if it sent none."""
    try:
        return str(response.json()["error"]["message"])
    except (ValueError, KeyError, TypeError):
        return ""


def _error_detail(response: httpx.Response) -> str:
    """The error message for display: account ID hidden, cut to 200 characters."""
    message = _ORG_ID.sub("[org]", _error_message(response))
    return f": {message[:200]}" if message else ""


def _retry_after_s(response: httpx.Response) -> float:
    """How long a 429 asks us to wait: its header, else its message, else a default."""
    try:
        seconds = float(response.headers.get("retry-after", ""))
    except ValueError:  # missing, or a date
        seconds = math.nan
    if math.isfinite(seconds) and seconds >= 0:
        return seconds

    match = _TRY_AGAIN.search(_error_message(response))
    if match is None:
        return DEFAULT_RATE_LIMIT_WAIT_S
    return sum(float(n) * _UNIT_SECONDS[unit] for n, unit in _DURATION_PART.findall(match[1]))
