import json
from pathlib import Path

import httpx
import pytest
import respx
from conftest import BASE, NEWTON_REPLY, PASSWORD
from typer.testing import CliRunner

from evalcrest.cli import app


@pytest.fixture
def cli_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Set up environment variables for the CLI tests."""
    monkeypatch.chdir(tmp_path)

    monkeypatch.setenv("STUDYBUDDY_URL", BASE)
    monkeypatch.setenv("STUDYBUDDY_USERNAME", "test-user")
    monkeypatch.setenv("STUDYBUDDY_PASSWORD", PASSWORD)
    monkeypatch.setenv("STUDYBUDDY_DOCUMENT_ID", "4")


def test_check_unknown_target_exits_2() -> None:
    name = "unknown-target"

    result = CliRunner().invoke(app, ["target", "check", name])

    assert result.exit_code == 2
    assert name in result.output


def test_check_studybuddy_ok_exits_0(studybuddy: respx.MockRouter, cli_env: None) -> None:

    result = CliRunner().invoke(app, ["target", "check", "studybuddy"])

    assert result.exit_code == 0
    assert NEWTON_REPLY["content"] in result.output
    assert "  - physics_notes.pdf:p2" in result.output.splitlines()


def test_check_unreachable_exits_1_without_asking(
    studybuddy: respx.MockRouter, cli_env: None
) -> None:
    studybuddy["health"].mock(return_value=httpx.Response(500))

    result = CliRunner().invoke(app, ["target", "check", "studybuddy"])

    assert result.exit_code == 1
    assert BASE in result.output
    assert studybuddy["login"].called is False


def test_check_http_error_exits_1(studybuddy: respx.MockRouter, cli_env: None) -> None:
    studybuddy["message"].mock(return_value=httpx.Response(500))

    result = CliRunner().invoke(app, ["target", "check", "studybuddy"])

    assert result.exit_code == 1
    assert "http_error" in result.output


def test_check_wrong_password_exits_1(studybuddy: respx.MockRouter, cli_env: None) -> None:
    studybuddy["login"].mock(return_value=httpx.Response(401))

    result = CliRunner().invoke(app, ["target", "check", "studybuddy"])

    assert result.exit_code == 1
    assert "login rejected for user 'test-user'" in result.output
    assert isinstance(result.exception, SystemExit)


def test_check_bad_config_exits_2_without_leaking_password(
    cli_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("STUDYBUDDY_DOCUMENT_ID")

    result = CliRunner().invoke(app, ["target", "check", "studybuddy"])

    assert result.exit_code == 2
    assert "studybuddy_document_id" in result.output
    assert PASSWORD not in result.output


LLM_URL = "https://llm.test/v1"
PONG_REPLY = {
    "choices": [{"message": {"content": '{"ok": true, "message": "pong"}'}}],
    "usage": {"prompt_tokens": 20, "completion_tokens": 8},
}


def test_ping_succeeds(cli_env: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setenv("GROQ_BASE_URL", LLM_URL)

    with respx.mock(base_url=LLM_URL) as mock:
        mock.post("/chat/completions").respond(200, json=PONG_REPLY)

        result = CliRunner().invoke(app, ["llm", "ping", "--provider", "groq"])

    assert result.exit_code == 0
    assert "ok=True" in result.output


def test_ping_without_key_exits_2(cli_env: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_BASE_URL", LLM_URL)

    result = CliRunner().invoke(app, ["llm", "ping", "--provider", "groq"])

    assert result.exit_code == 2
    assert "GROQ_API_KEY is not set" in result.output


def test_ping_provider_error_exits_1(cli_env: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setenv("GROQ_BASE_URL", LLM_URL)

    with respx.mock(base_url=LLM_URL) as mock:
        mock.post("chat/completions").respond(429)

        result = CliRunner().invoke(app, ["llm", "ping", "--provider", "groq"])

    assert result.exit_code == 1
    assert "HTTP 429" in result.output


def test_ping_unknown_provider_exits_2(cli_env: None, monkeypatch: pytest.MonkeyPatch) -> None:
    result = CliRunner().invoke(app, ["llm", "ping", "--provider", "nope"])

    assert result.exit_code == 2
    assert "nope" in result.output


def test_ping_never_prints_key(cli_env: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setenv("GROQ_BASE_URL", LLM_URL)

    with respx.mock(base_url=LLM_URL) as mock:
        mock.post("chat/completions").respond(429)

        result = CliRunner().invoke(app, ["llm", "ping", "--provider", "groq"])

    assert result.exit_code == 1
    assert "HTTP 429" in result.output
    assert "test-key" not in result.output


def test_openrouter_ping_uses_judge_model(cli_env: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setenv("OPENROUTER_BASE_URL", LLM_URL)

    with respx.mock(base_url=LLM_URL) as mock:
        route = mock.post("chat/completions").respond(200, json=PONG_REPLY)

        result = CliRunner().invoke(app, ["llm", "ping", "--provider", "openrouter"])

    body = json.loads(route.calls.last.request.content)

    assert result.exit_code == 0
    assert body["model"] == "nvidia/nemotron-3-ultra-550b-a55b:free"
