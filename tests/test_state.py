from typing import Any

import pytest
from pydantic import BaseModel, ValidationError

from evalcrest.graph.state import CaseInput, Citation, Provenance, Suite, TargetResponse, TestCase


@pytest.mark.parametrize(
    ("model", "kwargs"),
    [
        (CaseInput, {"question": "What is F?", "as_usr": "eval-user-a"}),
        (Citation, {"source_id": "physics_notes.pdf:p2", "pgae": 2}),
        (TargetResponse, {"status": "ok", "answer": "a", "latency_ms": 0, "http_stauts": 201}),
        (
            Provenance,
            {"generator": "human", "created_at": "2026-12-02T10:00:00Z", "source_chunks_ids": []},
        ),
    ],
    ids=["CaseInput", "Citation", "TargetResponse", "Provenance"],
)
def test_misspelled_field_is_rejected(model: type[BaseModel], kwargs: dict[str, object]) -> None:
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        model(**kwargs)


def test_valid_studybuddy_response_is_accepted() -> None:
    response = TargetResponse(
        status="ok",
        http_status=201,
        answer="Newton's Second Law is F=ma",
        citations=[
            Citation(source_id="physics_notes.pdf:p2", page=2),
            Citation(source_id="physics_notes.pdf:p5", page=5),
        ],
        latency_ms=18300,
    )

    assert response.attempts == 1
    assert len(response.citations) == 2


@pytest.mark.parametrize(
    ("status", "http_status", "error"),
    [
        ("http_error", 400, "HTTP 400: bad request"),
        ("timeout", None, "timed out after 30s"),
        ("transport_error", None, "connection refused"),
    ],
)
def test_valid_failure_response_is_accepted(
    status: str, http_status: int | None, error: str
) -> None:
    response = TargetResponse(status=status, http_status=http_status, latency_ms=0, error=error)

    assert response.answer is None
    assert response.citations == []
    assert response.error == error


def test_ok_status_with_empty_answer_is_accepted() -> None:
    response = TargetResponse(status="ok", http_status=201, answer="", latency_ms=0)

    assert response.answer == ""


def test_unknown_status_is_rejected() -> None:
    with pytest.raises(ValidationError):
        TargetResponse(status="maybe", latency_ms=0, error="x")


def test_ok_status_requires_answer() -> None:
    with pytest.raises(ValidationError, match="answer is required"):
        TargetResponse(status="ok", latency_ms=0)


def test_failed_status_requires_error() -> None:
    with pytest.raises(ValidationError, match="error is required"):
        TargetResponse(status="http_error", answer="xyz", latency_ms=0)


def test_negative_latency_is_rejected() -> None:
    with pytest.raises(ValidationError, match="greater than or equal to 0"):
        TargetResponse(status="ok", answer="xyz", latency_ms=-1)


@pytest.mark.parametrize("attempts", [0, -2])
def test_attempt_below_1_is_rejected(attempts: int) -> None:
    with pytest.raises(ValidationError, match="greater than or equal to 1"):
        TargetResponse(status="ok", answer="abc", latency_ms=0, attempts=attempts)


def test_citations_are_not_shared() -> None:
    first = TargetResponse(status="ok", answer="a", latency_ms=0)
    second = TargetResponse(status="ok", answer="b", latency_ms=0)

    first.citations.append(Citation(source_id="physics_notes.pdf:p2", page=2))

    assert len(first.citations) == 1
    assert second.citations == []


@pytest.mark.parametrize("page", [0, -3])
def test_invalid_page_numbers_are_rejected(page: int) -> None:
    with pytest.raises(ValidationError, match="greater than or equal to 1"):
        Citation(source_id=f"physics_notes.pdf:p{page}", page=page)


@pytest.mark.parametrize("question", ["", " "])
def test_blank_question_is_rejected(question: str) -> None:
    with pytest.raises(ValidationError, match="question must not be empty"):
        CaseInput(question=question)


def test_question_whitespace_is_preserved() -> None:
    assert CaseInput(question="  What is F?  ").question == "  What is F?  "


def test_citation_without_page_is_accepted() -> None:
    assert Citation(source_id="Youtube Video @ehjbwejb21").page is None


def make_case(**overrides: Any) -> dict[str, Any]:
    """A valid normal test case as a dict, the shape YAML gives us."""
    case: dict[str, Any] = {
        "id": "sb-normal-0001",
        "category": "normal",
        "subtype": "factual",
        "input": {"question": "What is Newton's second law?"},
        "expected": {
            "behavior": "answer",
            "answer": "Force equals mass times acceleration (F = ma).",
            "must_include": ["F = ma"],
            "gold_source_ids": ["physics_notes.pdf:p2"],
        },
        "provenance": {"generator": "human", "created_at": "2026-12-02T10:00:00Z"},
        "status": "approved",
    }
    case.update(overrides)
    return case


def make_suite(*cases: dict[str, Any]) -> dict[str, Any]:
    return {"suite": "test-suite", "target": "studybuddy", "cases": list(cases)}


def test_valid_normal_case_is_accepted() -> None:
    case = TestCase.model_validate(make_case())

    assert case.id == "sb-normal-0001"
    assert case.expected.gold_source_ids == ["physics_notes.pdf:p2"]


def test_abstain_case_needs_no_answer() -> None:
    case = make_case(id="sb-edge-0001", category="edge", subtype="out_of_scope")

    case["expected"] = {"behavior": "abstain"}

    validated_case = TestCase.model_validate(case)

    assert validated_case.expected.answer is None


def test_answer_case_requires_answer() -> None:
    case = make_case()
    case["expected"]["answer"] = None

    with pytest.raises(ValidationError, match="sb-normal-0001: answer is required"):
        TestCase.model_validate(case)


@pytest.mark.parametrize("answer", ["", "   "])
def test_blank_answer_is_rejected(answer: str) -> None:
    case = make_case()
    case["expected"]["answer"] = answer

    with pytest.raises(
        ValidationError, match="sb-normal-0001: answer is required when behavior is 'answer'"
    ):
        TestCase.model_validate(case)


def test_normal_case_requires_gold_sources() -> None:
    case = make_case()
    case["expected"]["gold_source_ids"] = []

    with pytest.raises(ValidationError, match="sb-normal-0001: normal cases need at least one"):
        TestCase.model_validate(case)


def test_generated_case_requires_model_and_prompt() -> None:
    case = make_case()
    case["provenance"] = {
        "generator": "test_designer",
        "model": "claude-haiku-5.5",
        "created_at": "2026-12-02T10:00:00Z",
    }

    with pytest.raises(ValidationError, match="model and prompt_version are required"):
        TestCase.model_validate(case)


def test_human_cases_need_no_model_info() -> None:
    case = TestCase.model_validate(make_case())

    assert case.provenance.model is None
    assert case.provenance.prompt_version is None


def test_quarantined_status_is_accepted() -> None:
    case = TestCase.model_validate(make_case(status="quarantined"))

    assert case.status == "quarantined"


@pytest.mark.parametrize(
    ("suite_data", "message"),
    [
        ({"suite": "s", "target": "studybuddy"}, "Field required"),
        (make_suite(), "at least 1 item"),
    ],
    ids=["missing", "empty"],
)
def test_suite_without_cases_is_rejected(suite_data: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        Suite.model_validate(suite_data)


def test_duplicate_case_ids_are_rejected() -> None:
    suite = make_suite(make_case(), make_case())

    with pytest.raises(ValidationError, match="duplicate test case id: sb-normal-0001"):
        Suite.model_validate(suite)


def test_approved_returns_only_approved_cases() -> None:
    suite = Suite.model_validate(
        make_suite(
            make_case(id="sb-normal-0001", status="draft"),
            make_case(id="sb-normal-0002", status="approved"),
            make_case(id="sb-normal-0003", status="quarantined"),
        )
    )

    assert [c.id for c in suite.approved()] == ["sb-normal-0002"]
