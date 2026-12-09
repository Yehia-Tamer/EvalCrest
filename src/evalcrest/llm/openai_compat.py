from typing import Any

import httpx
from pydantic import BaseModel, SecretStr

from evalcrest.llm.gateway import LLMError, Message, ProviderReply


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
            raise LLMError(
                f"{self.name}: HTTP {e.response.status_code}{_error_detail(e.response)}"
            ) from e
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


def _error_detail(response: httpx.Response) -> str:
    """The provider's own error message, if it sent one, cut to 200 characters."""
    try:
        message = response.json()["error"]["message"]
    except (ValueError, KeyError, TypeError):
        return ""
    return f": {str(message)[:200]}"
