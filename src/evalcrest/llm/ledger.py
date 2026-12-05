from pydantic import BaseModel, ConfigDict, Field


class LLMCall(BaseModel):
    """One LLM call as it was made: who asked, which model, what it cost."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    agent: str
    model: str
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    cost_usd: float = Field(ge=0)
    latency_ms: int = Field(ge=0)
    ok: bool
    error: str | None = None


class BudgetExceededError(Exception):
    """The run has spent its budget, so no more LLM calls are allowed."""


class CostLedger:
    """Running record of every LLM call in one run, with a budget limit."""

    def __init__(self, budget_usd: float) -> None:
        if budget_usd <= 0:
            raise ValueError("Budget should be greater than zero.")
        self.budget_usd = budget_usd
        self.calls: list[LLMCall] = []

    @property
    def total_usd(self) -> float:
        return sum(call.cost_usd for call in self.calls)

    def record(self, call: LLMCall) -> None:
        self.calls.append(call)

    def check(self) -> None:
        """Raise BudgetExceededError if the run may not make another call."""
        if self.total_usd >= self.budget_usd:
            raise BudgetExceededError(
                f"budget exceeded: spent ${self.total_usd:.4f} of ${self.budget_usd:.4f}"
            )
