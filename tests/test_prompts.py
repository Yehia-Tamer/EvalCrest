from pathlib import Path

import pytest

from evalcrest.prompts import PromptError, load_prompt


def write_prompt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str) -> None:
    """Write a fake test_designer/normal.md and point the loader at it."""
    folder = tmp_path / "test_designer"
    folder.mkdir()
    (folder / "normal.md").write_text(text, encoding="utf-8")
    monkeypatch.setattr("evalcrest.prompts.PROMPTS_DIR", tmp_path)


def test_real_prompt_loads() -> None:
    prompt = load_prompt("test_designer", "normal")

    assert prompt.version == "1.0.0"
    assert "$chunk_text" in prompt.template


def test_ref_combines_agent_name_and_version() -> None:
    prompt = load_prompt("test_designer", "normal")

    assert prompt.ref == "test_designer.normal@1.0.0"


def test_render_fills_every_placeholder() -> None:
    prompt = load_prompt("test_designer", "normal")

    text = prompt.render(count=3, chunk_text="F = ma")

    assert "F = ma" in text
    assert "$" not in text


def test_render_with_missing_value_is_rejected() -> None:
    prompt = load_prompt("test_designer", "normal")

    with pytest.raises(PromptError, match="chunk_text"):
        prompt.render(count=3)


def test_missing_prompt_file_is_rejected() -> None:
    with pytest.raises(PromptError, match="cannot read prompt"):
        load_prompt("test_designer", None)


def test_missing_front_matter_is_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write_prompt(tmp_path, monkeypatch, "Just a prompt, no version.")

    with pytest.raises(PromptError, match="missing front matter"):
        load_prompt("test_designer", "normal")


def test_unclosed_front_matter_is_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write_prompt(tmp_path, monkeypatch, "---\nversion: 1.0.0\nPrompt text")

    with pytest.raises(PromptError, match="front matter is not closed"):
        load_prompt("test_designer", "normal")


@pytest.mark.parametrize("version", ["1.0", "new"])
def test_bad_version_is_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, version: str
) -> None:
    write_prompt(tmp_path, monkeypatch, f"---\nversion: {version}\n---\nPrompt text")

    with pytest.raises(PromptError, match="x.y.z"):
        load_prompt("test_designer", "normal")
