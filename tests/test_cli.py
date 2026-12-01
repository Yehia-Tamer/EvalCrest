from pathlib import Path

import pytest
import respx
from conftest import BASE, NEWTON_REPLY
from typer.testing import CliRunner

from evalcrest.cli import app


def test_check_unknown_target_exits_2() -> None:
    name = "unknown-target"

    result = CliRunner().invoke(app, ["target", "check", name])

    assert result.exit_code == 2
    assert name in result.output


def test_check_studybuddy_ok_exits_0(
    studybuddy: respx.MockRouter, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)

    monkeypatch.setenv("STUDYBUDDY_URL", BASE)
    monkeypatch.setenv("STUDYBUDDY_USERNAME", "test-user")
    monkeypatch.setenv("STUDYBUDDY_PASSWORD", "not-a-real-password")
    monkeypatch.setenv("STUDYBUDDY_DOCUMENT_ID", "4")

    result = CliRunner().invoke(app, ["target", "check", "studybuddy"])

    assert result.exit_code == 0
    assert NEWTON_REPLY["content"] in result.output
    assert "  - physics_notes.pdf:p2" in result.output.splitlines()
