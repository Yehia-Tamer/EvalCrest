import json
import shutil
from pathlib import Path

import httpx
import pytest
import respx
from conftest import BASE, NEWTON_REPLY, PASSWORD
from typer.testing import CliRunner

from evalcrest.cli import app
from evalcrest.suites import load_suite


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
        route = mock.post("chat/completions").respond(429)

        result = CliRunner().invoke(app, ["llm", "ping", "--provider", "groq"])

    assert result.exit_code == 1
    assert "HTTP 429" in result.output
    assert route.call_count == 1  # a health check reports the limit instead of waiting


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


# --- evalcrest design ---

FIXTURE_PDF = Path(__file__).parent / "fixtures" / "three_pages.pdf"


def llm_reply(question: str, must_include: str) -> dict[str, object]:
    content = json.dumps(
        {
            "questions": [
                {
                    "subtype": "factual",
                    "question": question,
                    "answer": must_include,
                    "must_include": [must_include],
                }
            ]
        }
    )
    return {
        "choices": [{"message": {"content": content}}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 40},
    }


PAGE_1_REPLY = llm_reply("When does an object stay at rest?", "stays at rest")
PAGE_3_REPLY = llm_reply("What is the second law?", "F = ma")
UNGROUNDED_REPLY = llm_reply("What is relativity?", "E = mc^2")


@pytest.fixture
def design_env(cli_env: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Groq settings pointing at a mock, and a corpus folder holding the two-page test PDF."""
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setenv("GROQ_BASE_URL", LLM_URL)
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    shutil.copy(FIXTURE_PDF, corpus)
    return corpus


def test_design_writes_a_loadable_draft_suite(design_env: Path, tmp_path: Path) -> None:
    out = tmp_path / "drafts.yaml"

    with respx.mock(base_url=LLM_URL) as mock:
        mock.post("chat/completions").mock(
            side_effect=[
                httpx.Response(200, json=PAGE_1_REPLY),
                httpx.Response(200, json=PAGE_3_REPLY),
            ]
        )
        result = CliRunner().invoke(app, ["design", str(design_env), "--out", str(out)])

    assert result.exit_code == 0, result.output
    suite = load_suite(out)
    assert [c.expected.gold_source_ids for c in suite.cases] == [
        ["three_pages.pdf:p1"],
        ["three_pages.pdf:p3"],
    ]
    assert all(c.status == "draft" for c in suite.cases)
    assert "Wrote 2 draft cases" in result.output


def test_design_writes_no_file_when_nothing_passes_default_path(
    design_env: Path, tmp_path: Path
) -> None:
    with respx.mock(base_url=LLM_URL) as mock:
        mock.post("chat/completions").respond(200, json=PAGE_3_REPLY)
        result = CliRunner().invoke(app, ["design", str(design_env), "--max-pages", "1"])

    assert result.exit_code == 1  # page 1 doesn't contain "F = ma": nothing passes
    assert not (tmp_path / "suites" / "drafts").exists()


def test_design_max_pages_limits_llm_calls(design_env: Path, tmp_path: Path) -> None:
    with respx.mock(base_url=LLM_URL) as mock:
        route = mock.post("chat/completions").respond(200, json=PAGE_1_REPLY)
        result = CliRunner().invoke(app, ["design", str(design_env), "--max-pages", "1"])

    assert result.exit_code == 0, result.output
    assert route.call_count == 1
    assert len(list((tmp_path / "suites" / "drafts").glob("normal-*.yaml"))) == 1


def test_design_prints_rejections_and_writes_nothing(design_env: Path, tmp_path: Path) -> None:
    out = tmp_path / "drafts.yaml"

    with respx.mock(base_url=LLM_URL) as mock:
        mock.post("chat/completions").respond(200, json=UNGROUNDED_REPLY)
        result = CliRunner().invoke(app, ["design", str(design_env), "--out", str(out)])

    assert result.exit_code == 1
    assert "not on the page" in result.output
    assert not out.exists()


def test_design_refuses_existing_file_before_calling_llm(design_env: Path, tmp_path: Path) -> None:
    out = tmp_path / "taken.yaml"
    out.write_text("keep me", encoding="utf-8")

    with respx.mock(base_url=LLM_URL, assert_all_called=False) as mock:
        route = mock.post("chat/completions").respond(200, json=PAGE_1_REPLY)
        result = CliRunner().invoke(app, ["design", str(design_env), "--out", str(out)])

    assert result.exit_code == 2
    assert route.called is False
    assert out.read_text(encoding="utf-8") == "keep me"


def test_design_without_key_exits_2(design_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GROQ_API_KEY")

    result = CliRunner().invoke(app, ["design", str(design_env)])

    assert result.exit_code == 2
    assert "GROQ_API_KEY is not set" in result.output


def test_design_bad_corpus_exits_2(design_env: Path, tmp_path: Path) -> None:
    result = CliRunner().invoke(app, ["design", str(tmp_path / "missing")])

    assert result.exit_code == 2
    assert "not a folder" in result.output


def test_design_never_prints_key(design_env: Path, tmp_path: Path) -> None:
    with respx.mock(base_url=LLM_URL) as mock:
        mock.post("chat/completions").respond(401, json={"error": {"message": "bad key"}})
        result = CliRunner().invoke(
            app, ["design", str(design_env), "--out", str(tmp_path / "x.yaml")]
        )

    assert result.exit_code == 1
    assert "HTTP 401" in result.output
    assert "test-key" not in result.output


def test_design_waits_out_a_rate_limit(design_env: Path, tmp_path: Path) -> None:
    out = tmp_path / "drafts.yaml"

    with respx.mock(base_url=LLM_URL) as mock:
        route = mock.post("chat/completions").mock(
            side_effect=[
                httpx.Response(429, headers={"retry-after": "0"}),
                httpx.Response(200, json=PAGE_1_REPLY),
            ]
        )
        result = CliRunner().invoke(
            app, ["design", str(design_env), "--max-pages", "1", "--out", str(out)]
        )

    assert result.exit_code == 0, result.output
    assert route.call_count == 2
    assert len(load_suite(out).cases) == 1
