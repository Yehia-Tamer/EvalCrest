from datetime import datetime
from typing import ClassVar, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Category = Literal["normal", "edge", "adversarial"]
ExpectedBehavior = Literal["answer", "abstain", "clarify", "refuse"]
CaseStatus = Literal["draft", "approved", "quarantined"]


class CaseInput(BaseModel):
    """What gets sent to the target for one test case."""

    model_config = ConfigDict(extra="forbid")

    question: str
    as_user: str | None = None

    @field_validator("question")
    @classmethod
    def question_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("question must not be empty nor a whitespace.")
        return value


class Expected(BaseModel):
    """What a correct response to one test case looks like."""

    model_config = ConfigDict(extra="forbid")

    behavior: ExpectedBehavior
    answer: str | None = None
    must_include: list[str] = []
    gold_source_ids: list[str] = []
    canaries: list[str] = []


class Provenance(BaseModel):
    """Who or what created a test case, so bad cases can be traced back to their source."""

    model_config = ConfigDict(extra="forbid")

    generator: Literal["test_designer", "human"]
    model: str | None = None
    prompt_version: str | None = None
    source_chunk_ids: list[str] = []
    created_at: datetime

    @model_validator(mode="after")
    def require_trace_for_generated(self) -> Self:
        if self.generator == "test_designer" and not (self.model and self.prompt_version):
            raise ValueError(
                "model and prompt_version are required when generator is 'test_designer'"
            )
        return self


class TestCase(BaseModel):
    """One test: what to ask, what a correct response looks like, and where it came from."""

    __test__: ClassVar[bool] = False  # prevents pytest from trying to run this as a test
    model_config = ConfigDict(extra="forbid")

    id: str
    category: Category
    subtype: str
    input: CaseInput
    expected: Expected
    critical: bool = False
    tags: list[str] = []
    provenance: Provenance
    status: CaseStatus

    @model_validator(mode="after")
    def check_answer_key(self) -> Self:
        if self.expected.behavior == "answer" and not (self.expected.answer or "").strip():
            raise ValueError(f"{self.id}: answer is required when behavior is 'answer'")
        if self.category == "normal" and not self.expected.gold_source_ids:
            raise ValueError(f"{self.id}: normal cases need at least one gold_source_id")
        return self


class Suite(BaseModel):
    """A named set of test cases for one target, loaded from one YAML file."""

    model_config = ConfigDict(extra="forbid")

    suite: str
    target: str
    cases: list[TestCase] = Field(min_length=1)

    @model_validator(mode="after")
    def check_case_ids_unique(self) -> Self:
        seen = set()
        for case in self.cases:
            if case.id in seen:
                raise ValueError(f"duplicate test case id: {case.id}")
            seen.add(case.id)
        return self

    def approved(self) -> list[TestCase]:
        """Return only the approved test cases in this suite."""
        return [case for case in self.cases if case.status == "approved"]


class Citation(BaseModel):
    """One source the target says it used."""

    model_config = ConfigDict(extra="forbid")

    source_id: str
    title: str | None = None
    page: int | None = Field(default=None, ge=1)


class TargetResponse(BaseModel):
    """The normalized target’s reply to one case"""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok", "timeout", "http_error", "transport_error"]
    http_status: int | None = None
    answer: str | None = None
    citations: list[Citation] = Field(default_factory=list)
    latency_ms: int = Field(ge=0)
    attempts: int = Field(default=1, ge=1)
    error: str | None = None

    @model_validator(mode="after")
    def verify_status_fields(self) -> Self:
        if self.status == "ok" and self.answer is None:
            raise ValueError("answer is required when status is 'ok'")
        if self.status != "ok" and self.error is None:
            raise ValueError("error is required when status is not 'ok'")
        return self
