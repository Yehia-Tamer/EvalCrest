from pathlib import Path

import pytest
from pydantic import ValidationError

from evalcrest.suites import SuiteError, load_suite, suite_version
from evalcrest.suites import write_suite as save_suite

SAMPLE_SUITE = Path(__file__).parent.parent / "suites" / "examples" / "sample.yaml"

VALID_YAML = """\
suite: sample
target: studybuddy
cases:
  - id: sb-normal-0001
    category: normal
    subtype: factual
    input:
      question: "What is Newton's second law?"
    expected:
      behavior: answer
      answer: "Force equals mass times acceleration (F = ma)."
      must_include: ["F = ma"]
      gold_source_ids: ["physics_notes.pdf:p2"]
    provenance:
      generator: human
      created_at: 2026-12-02T10:00:00Z
    status: approved
"""

REFORMATTED_YAML = """\
# Same suite, different formatting.
target: studybuddy
suite: sample

cases:
- status: approved
  id: sb-normal-0001
  subtype: factual
  category: normal
  critical: false
  input: {question: "What is Newton's second law?"}
  expected:
    gold_source_ids:
      - physics_notes.pdf:p2
    behavior: answer
    must_include: [F = ma]
    answer: Force equals mass times acceleration (F = ma).
  provenance: {generator: human, created_at: "2026-12-02T10:00:00Z"}
"""


def write_suite(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "suite.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_valid_suite_loads(tmp_path: Path) -> None:
    suite = load_suite(write_suite(tmp_path, VALID_YAML))

    assert suite.suite == "sample"
    assert [c.id for c in suite.cases] == ["sb-normal-0001"]


def test_missing_file_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "nope.yaml"

    with pytest.raises(SuiteError, match="cannot read file"):
        load_suite(path)


def test_broken_yaml_is_rejected(tmp_path: Path) -> None:
    path = write_suite(tmp_path, "suite: [unclosed list\n")

    with pytest.raises(SuiteError, match="invalid YAML"):
        load_suite(path)


def test_python_tag_is_rejected(tmp_path: Path) -> None:
    path = write_suite(tmp_path, 'suite: !!python/object/apply:os.system ["echo hacked"]\n')

    with pytest.raises(SuiteError, match="invalid YAML"):
        load_suite(path)


@pytest.mark.parametrize("text", ["", "- a\n- b\n"], ids=["empty", "list"])
def test_non_mapping_is_rejected(tmp_path: Path, text: str) -> None:
    path = write_suite(tmp_path, text)

    with pytest.raises(SuiteError, match="expected a YAML mapping"):
        load_suite(path)


def test_invalid_case_names_file_and_case(tmp_path: Path) -> None:
    text = VALID_YAML.replace('gold_source_ids: ["physics_notes.pdf:p2"]', "gold_source_ids: []")
    path = write_suite(tmp_path, text)

    with pytest.raises(SuiteError) as exc_info:
        load_suite(path)

    message = str(exc_info.value)
    assert str(path) in message
    assert "sb-normal-0001" in message
    assert isinstance(exc_info.value.__cause__, ValidationError)


def test_version_is_12_hex_chars(tmp_path: Path) -> None:
    version = suite_version(load_suite(write_suite(tmp_path, VALID_YAML)))

    assert len(version) == 12
    assert all(c in "0123456789abcdef" for c in version)


def test_reformatting_keeps_version(tmp_path: Path) -> None:
    original = load_suite(write_suite(tmp_path, VALID_YAML))
    reformatted = load_suite(write_suite(tmp_path, REFORMATTED_YAML))

    assert suite_version(original) == suite_version(reformatted)


def test_changed_question_changes_version(tmp_path: Path) -> None:
    original = load_suite(write_suite(tmp_path, VALID_YAML))
    edited_text = VALID_YAML.replace("second law", "first law")
    edited = load_suite(write_suite(tmp_path, edited_text))

    assert suite_version(original) != suite_version(edited)


def test_example_suite_loads() -> None:
    suite = load_suite(SAMPLE_SUITE)

    assert [c.category for c in suite.cases] == ["normal", "edge"]
    assert len(suite.approved()) == 2


# --- write_suite ---


def test_written_suite_loads_back_unchanged(tmp_path: Path) -> None:
    suite = load_suite(SAMPLE_SUITE)
    path = tmp_path / "drafts" / "copy.yaml"  # the folder doesn't exist yet

    save_suite(suite, path)

    assert load_suite(path) == suite
    assert suite_version(load_suite(path)) == suite_version(suite)


def test_write_suite_never_overwrites(tmp_path: Path) -> None:
    path = tmp_path / "taken.yaml"
    path.write_text("keep me", encoding="utf-8")

    with pytest.raises(SuiteError, match="already exists"):
        save_suite(load_suite(SAMPLE_SUITE), path)

    assert path.read_text(encoding="utf-8") == "keep me"
