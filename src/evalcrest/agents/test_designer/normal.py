from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from evalcrest.corpus import Chunk
from evalcrest.graph.state import CaseInput, Expected, Provenance, TestCase
from evalcrest.llm.gateway import LLMError, LLMGateway, Message
from evalcrest.prompts import load_prompt


class DraftQuestion(BaseModel):
    """One question as the model writes it, before Evalcrest checks it."""

    model_config = ConfigDict(extra="forbid")

    subtype: Literal["factual", "multi_hop", "numeric"]
    question: str
    answer: str
    must_include: list[str] = Field(min_length=1, max_length=3)


class DraftBatch(BaseModel):
    """What the model returns for one page."""

    questions: list[DraftQuestion]


class DesignResult(BaseModel):
    """Draft cases that passed the checks, and why the others were rejected."""

    cases: list[TestCase]
    rejected: list[str]


async def design_normal_cases(
    gateway: LLMGateway, model: str, chunks: list[Chunk], per_chunk: int
) -> DesignResult:
    prompt = load_prompt("test_designer", "normal")
    cases: list[TestCase] = []
    rejected: list[str] = []

    for chunk in chunks:
        messages = [
            Message(role="user", content=prompt.render(count=per_chunk, chunk_text=chunk.text))
        ]
        try:
            batch = await gateway.structured(
                agent="test_designer", model=model, schema=DraftBatch, messages=messages
            )
        except LLMError as e:
            rejected.append(f"{chunk.source_id}: {e}")
            continue

        for draft in batch.questions:
            missing = [
                p
                for p in draft.must_include
                if not p.strip() or p.lower() not in chunk.text.lower()
            ]
            if missing:
                rejected.append(f"{chunk.source_id}: {missing} not on the page")
                continue
            try:
                case = TestCase(
                    id=f"sb-normal-{len(cases) + 1:04d}",
                    category="normal",
                    subtype=draft.subtype,
                    input=CaseInput(question=draft.question),
                    expected=Expected(
                        behavior="answer",
                        answer=draft.answer,
                        must_include=draft.must_include,
                        gold_source_ids=[chunk.source_id],
                    ),
                    provenance=Provenance(
                        generator="test_designer",
                        model=model,
                        prompt_version=prompt.ref,
                        source_chunk_ids=[chunk.source_id],
                        created_at=datetime.now(UTC),
                    ),
                    status="draft",
                )
            except ValidationError as e:
                rejected.append(f"{chunk.source_id}: invalid draft ({e.error_count()} errors)")
                continue
            cases.append(case)
    return DesignResult(cases=cases, rejected=rejected)
