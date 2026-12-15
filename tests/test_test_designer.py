import pytest
from pydantic import BaseModel

from evalcrest.agents.test_designer.normal import design_normal_cases
from evalcrest.corpus import Chunk
from evalcrest.llm.cost import ModelPrice
from evalcrest.llm.gateway import LLMGateway, Message, ProviderReply
from evalcrest.llm.ledger import BudgetExceededError, CostLedger, LLMCall

MODEL = "test-model"
PRICES = {MODEL: ModelPrice(input_per_mtok=0.0, output_per_mtok=0.0)}

PAGE_1 = Chunk(
    source_id="notes.pdf:p1",
    filename="notes.pdf",
    page=1,
    text="First law: an object stays at rest unless a force acts on it.",
)
PAGE_2 = Chunk(source_id="notes.pdf:p2", filename="notes.pdf", page=2, text="Second law: F = ma.")

BATCH_P1 = (
    '{"questions": [{"subtype": "factual", "question": "When does an object stay at rest?", '
    '"answer": "Unless a force acts on it.", "must_include": ["stays at rest"]}]}'
)
BATCH_P2 = (
    '{"questions": [{"subtype": "numeric", "question": "What is the formula of the second law?", '
    '"answer": "F = ma", "must_include": ["F = ma"]}]}'
)
INVALID = '{"questions": "not a list"}'


class FakeProvider:
    """Returns scripted replies in order and remembers what it was sent."""

    def __init__(self, *texts: str) -> None:
        self.texts = list(texts)
        self.calls: list[list[Message]] = []

    async def complete(
        self, model: str, messages: list[Message], schema: type[BaseModel]
    ) -> ProviderReply:
        self.calls.append(list(messages))
        return ProviderReply(text=self.texts.pop(0), input_tokens=100, output_tokens=50)


def make_gateway(*replies: str) -> LLMGateway:
    return LLMGateway(FakeProvider(*replies), CostLedger(1.0), PRICES)


def batch(must_include: str, answer: str = "F = ma") -> str:
    """One question for page 2, with the must_include phrase and answer you choose."""
    return (
        '{"questions": [{"subtype": "numeric", "question": "What is the second law?", '
        f'"answer": "{answer}", "must_include": ["{must_include}"]}}]}}'
    )


# --- Good drafts ---


async def test_good_questions_become_draft_cases() -> None:
    gateway = make_gateway(BATCH_P1, BATCH_P2)  # one reply per page, in page order

    result = await design_normal_cases(gateway, MODEL, [PAGE_1, PAGE_2], per_chunk=1)

    assert len(result.cases) == 2
    assert all(c.status == "draft" for c in result.cases)
    assert result.rejected == []


async def test_gold_sources_come_from_the_chunk() -> None:
    gateway = make_gateway(BATCH_P2)

    result = await design_normal_cases(gateway, MODEL, [PAGE_2], per_chunk=1)

    assert result.cases[0].expected.gold_source_ids == ["notes.pdf:p2"]


async def test_provenance_is_filled_in() -> None:
    gateway = make_gateway(BATCH_P2)

    result = await design_normal_cases(gateway, MODEL, [PAGE_2], per_chunk=1)

    provenance = result.cases[0].provenance
    assert provenance.model == "test-model"
    assert provenance.prompt_version == "test_designer.normal@1.2.0"


# --- The grounding check ---


async def test_ungrounded_phrase_is_rejected() -> None:
    gateway = make_gateway(batch(must_include="E = mc^2"))

    result = await design_normal_cases(gateway, MODEL, [PAGE_2], per_chunk=1)

    assert result.cases == []
    assert len(result.rejected) == 1
    assert "p2" in result.rejected[0]


async def test_grounding_ignores_case() -> None:
    gateway = make_gateway(batch(must_include="SeCoNd LaW"))  # "second law" in different capitals

    result = await design_normal_cases(gateway, MODEL, [PAGE_2], per_chunk=1)

    assert len(result.cases) == 1


def page(text: str) -> Chunk:
    return Chunk(source_id="notes.pdf:p3", filename="notes.pdf", page=3, text=text)


async def test_grounding_ignores_line_breaks() -> None:
    gateway = make_gateway(batch(must_include="unbalanced force"))

    result = await design_normal_cases(
        gateway, MODEL, [page("It moves under an unbalanced\nforce.")], per_chunk=1
    )

    assert len(result.cases) == 1


async def test_grounding_joins_words_hyphenated_at_a_line_end() -> None:
    gateway = make_gateway(batch(must_include="acceleration"))

    result = await design_normal_cases(
        gateway, MODEL, [page("Force equals mass times accel-\neration.")], per_chunk=1
    )

    assert len(result.cases) == 1


async def test_grounding_keeps_a_real_hyphen_at_a_line_end() -> None:
    gateway = make_gateway(batch(must_include="well-known"))

    result = await design_normal_cases(
        gateway, MODEL, [page("Newton's laws are well-\nknown.")], per_chunk=1
    )

    assert len(result.cases) == 1


async def test_grounding_ignores_ligatures_and_curly_quotes() -> None:
    gateway = make_gateway(batch(must_include="Newton's first law"))

    result = await design_normal_cases(
        gateway, MODEL, [page("Newton\u2019s \ufb01rst law")], per_chunk=1
    )

    assert len(result.cases) == 1


async def test_blank_phrase_is_rejected() -> None:
    gateway = make_gateway(batch(must_include="   "))

    result = await design_normal_cases(gateway, MODEL, [PAGE_2], per_chunk=1)

    assert result.cases == []


# --- Case IDs ---


async def test_ids_do_not_repeat_across_batches() -> None:
    first = await design_normal_cases(make_gateway(BATCH_P1), MODEL, [PAGE_1], per_chunk=1)
    second = await design_normal_cases(make_gateway(BATCH_P2), MODEL, [PAGE_2], per_chunk=1)

    assert first.cases[0].id != second.cases[0].id


async def test_same_question_gets_the_same_id() -> None:
    first = await design_normal_cases(make_gateway(BATCH_P2), MODEL, [PAGE_2], per_chunk=1)
    second = await design_normal_cases(make_gateway(BATCH_P2), MODEL, [PAGE_2], per_chunk=1)

    assert first.cases[0].id == second.cases[0].id
    assert first.cases[0].id.startswith("sb-normal-")


async def test_duplicate_question_in_one_batch_is_rejected() -> None:
    gateway = make_gateway(BATCH_P2, BATCH_P2)

    result = await design_normal_cases(gateway, MODEL, [PAGE_2, PAGE_2], per_chunk=1)

    assert len(result.cases) == 1
    assert "duplicate" in result.rejected[0]


# --- Failures don't stop the run, except the budget ---


async def test_failed_chunk_does_not_stop_the_run() -> None:
    gateway = make_gateway(INVALID, INVALID, BATCH_P2)

    result = await design_normal_cases(gateway, MODEL, [PAGE_1, PAGE_2], per_chunk=1)

    assert len(result.cases) == 1
    assert "notes.pdf:p1" in result.rejected[0]


async def test_budget_stop_is_not_swallowed() -> None:
    gateway = make_gateway(BATCH_P2)
    gateway.ledger.record(
        LLMCall(
            agent="x",
            model=MODEL,
            input_tokens=0,
            output_tokens=0,
            cost_usd=1.0,
            latency_ms=0,
            ok=True,
        )
    )

    with pytest.raises(BudgetExceededError):
        await design_normal_cases(gateway, MODEL, [PAGE_2], per_chunk=1)


async def test_invalid_draft_after_good_one_is_rejected_once() -> None:
    two_questions = (
        '{"questions": ['
        '{"subtype": "numeric", "question": "What is the second law?", '
        '"answer": "F = ma", "must_include": ["F = ma"]}, '
        '{"subtype": "numeric", "question": "State the second law.", '
        '"answer": "", "must_include": ["F = ma"]}'
        "]}"
    )
    gateway = make_gateway(two_questions)

    result = await design_normal_cases(gateway, MODEL, [PAGE_2], per_chunk=2)

    assert [c.input.question for c in result.cases] == ["What is the second law?"]
    assert len(result.rejected) == 1
