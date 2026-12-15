import hashlib
import re
import unicodedata
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from evalcrest.corpus import Chunk
from evalcrest.graph.state import CaseInput, Expected, Provenance, TestCase
from evalcrest.llm.gateway import LLMError, LLMGateway, Message
from evalcrest.prompts import load_prompt

# Characters PDFs and models write differently for the same thing.
_LOOKALIKES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-"})
_LINE_END_HYPHEN = re.compile(r"(\w)-\s*\n\s*(\w)")
_WHITESPACE = re.compile(r"\s+")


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


def _normalize(text: str) -> str:
    """Fold case, lookalike characters and whitespace so the same words compare equal."""
    text = unicodedata.normalize("NFKC", text).translate(_LOOKALIKES)
    return _WHITESPACE.sub(" ", text).strip().lower()


def _page_variants(text: str) -> tuple[str, str]:
    """The page with a line-end hyphen read as a word break ("for-\\nce" -> "force"), and kept."""
    joined = _LINE_END_HYPHEN.sub(r"\1\2", text)
    kept = _LINE_END_HYPHEN.sub(r"\1-\2", text)
    return _normalize(joined), _normalize(kept)


def _case_id(question: str) -> str:
    """A stable ID from the question's text, so separate batches never reuse an ID."""
    digest = hashlib.sha256(_normalize(question).encode()).hexdigest()
    return f"sb-normal-{digest[:8]}"


async def design_normal_cases(
    gateway: LLMGateway, model: str, chunks: list[Chunk], per_chunk: int
) -> DesignResult:
    """Ask the model for `per_chunk` questions per page and keep those grounded in that page.

    A question is kept only if every `must_include` phrase appears on its page, ignoring
    case, line breaks and lookalike characters. The same question twice in one batch is
    rejected. A failed LLM call rejects that page and moves on; a budget stop is raised.
    """
    prompt = load_prompt("test_designer", "normal")
    cases: list[TestCase] = []
    rejected: list[str] = []
    seen_ids: set[str] = set()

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

        page_variants = _page_variants(chunk.text)
        for draft in batch.questions:
            missing = [
                p
                for p in draft.must_include
                if not _normalize(p) or not any(_normalize(p) in page for page in page_variants)
            ]
            if missing:
                rejected.append(f"{chunk.source_id}: {missing} not on the page")
                continue
            case_id = _case_id(draft.question)
            if case_id in seen_ids:
                rejected.append(f"{chunk.source_id}: duplicate question {draft.question!r}")
                continue
            try:
                case = TestCase(
                    id=case_id,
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
            seen_ids.add(case_id)
            cases.append(case)
    return DesignResult(cases=cases, rejected=rejected)
