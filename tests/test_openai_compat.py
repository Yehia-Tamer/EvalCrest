import json

import httpx
import pytest
import respx
from pydantic import BaseModel, SecretStr

from evalcrest.llm.gateway import LLMError, Message
from evalcrest.llm.openai_compat import OpenAICompatibleProvider

BASE_URL = "https://llm.test/v1"
MESSAGES = [Message(role="user", content="Did it pass?")]
OK_BODY = {
    "choices": [{"message": {"content": '{"passed": true}'}}],
    "usage": {"prompt_tokens": 12, "completion_tokens": 3},
}

EMPTY_BODY = {
    "choices": [{"message": {"content": None}}],
    "usage": {"prompt_tokens": 12, "completion_tokens": 3},
}

EMPTY_USAGE = {
    "choices": [{"message": {"content": '{"passed": true}'}}],
    "usage": None,
}


class Verdict(BaseModel):
    passed: bool


def make_provider() -> OpenAICompatibleProvider:
    return OpenAICompatibleProvider("groq", BASE_URL, SecretStr("test-key"))


async def test_successful_reply_is_returned() -> None:
    with respx.mock(base_url=BASE_URL) as mock:
        mock.post("/chat/completions").respond(200, json=OK_BODY)

        async with make_provider() as provider:
            reply = await provider.complete("m", MESSAGES, Verdict)

    assert reply.text == '{"passed": true}'
    assert reply.input_tokens == 12
    assert reply.output_tokens == 3


async def test_request_is_built_correctly() -> None:
    with respx.mock(base_url=BASE_URL) as mock:
        route = mock.post("/chat/completions").respond(200, json=OK_BODY)

        async with make_provider() as provider:
            await provider.complete("m", MESSAGES, Verdict)

    request = route.calls.last.request
    body = json.loads(request.content)

    assert request.headers["Authorization"] == "Bearer test-key"
    assert body["model"] == "m"
    assert body["messages"] == [{"role": "user", "content": "Did it pass?"}]
    assert body["response_format"]["json_schema"]["name"] == "Verdict"


async def test_empty_content_is_accepted() -> None:
    with respx.mock(base_url=BASE_URL) as mock:
        mock.post("/chat/completions").respond(200, json=EMPTY_BODY)

        async with make_provider() as provider:
            reply = await provider.complete("m", MESSAGES, Verdict)

    assert reply.text == ""


async def test_no_usage_becomes_llm_error() -> None:
    with respx.mock(base_url=BASE_URL) as mock:
        mock.post("/chat/completions").respond(200, json=EMPTY_USAGE)

        async with make_provider() as provider:
            with pytest.raises(LLMError, match="no token usage"):
                await provider.complete("m", MESSAGES, Verdict)


async def test_http_429_response_becomes_llm_error() -> None:
    with respx.mock(base_url=BASE_URL) as mock:
        mock.post("/chat/completions").respond(429)

        async with make_provider() as provider:
            with pytest.raises(LLMError, match="groq: HTTP 429"):
                await provider.complete("m", MESSAGES, Verdict)


async def test_connection_error_becomes_llm_error() -> None:
    with respx.mock(base_url=BASE_URL) as mock:
        mock.post("/chat/completions").mock(side_effect=httpx.ConnectError("refused"))

        async with make_provider() as provider:
            with pytest.raises(LLMError, match="groq: request failed \\(ConnectError\\)"):
                await provider.complete("m", MESSAGES, Verdict)


async def test_key_never_leaks() -> None:
    with respx.mock(base_url=BASE_URL) as mock:
        mock.post("/chat/completions").respond(429)

        async with make_provider() as provider:
            with pytest.raises(LLMError) as exc_info:
                await provider.complete("m", MESSAGES, Verdict)

    assert "test-key" not in str(exc_info.value)


async def test_provider_error_message_is_shown() -> None:
    with respx.mock(base_url=BASE_URL) as mock:
        mock.post("/chat/completions").respond(
            404, json={"error": {"message": "No endpoints found"}}
        )

        async with make_provider() as provider:
            with pytest.raises(LLMError, match="HTTP 404: No endpoints found"):
                await provider.complete("m", MESSAGES, Verdict)


async def test_non_json_body_shows_valid_error() -> None:
    with respx.mock(base_url=BASE_URL) as mock:
        mock.post("/chat/completions").respond(502, text="<html>Bad Gateway</html>")

        async with make_provider() as provider:
            with pytest.raises(LLMError) as exc_info:
                await provider.complete("m", MESSAGES, Verdict)

    assert str(exc_info.value) == "groq: HTTP 502"


async def test_long_provider_message_is_cut() -> None:
    with respx.mock(base_url=BASE_URL) as mock:
        mock.post("/chat/completions").respond(404, json={"error": {"message": "x" * 500}})

        async with make_provider() as provider:
            with pytest.raises(LLMError) as exc_info:
                await provider.complete("m", MESSAGES, Verdict)

    assert str(exc_info.value).count("x") == 200
