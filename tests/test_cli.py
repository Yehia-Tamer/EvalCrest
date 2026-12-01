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
