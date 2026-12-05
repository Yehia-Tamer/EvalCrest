import pytest

from evalcrest.llm.ledger import BudgetExceededError, CostLedger, LLMCall


def make_call(cost_usd: float, ok: bool = True) -> LLMCall:
    return LLMCall(
        agent="judge",
        model="m",
        input_tokens=10,
        output_tokens=5,
        cost_usd=cost_usd,
        latency_ms=100,
        ok=ok,
    )


def test_ledger_initialization() -> None:
    ledger = CostLedger(100.0)

    assert ledger.total_usd == 0.0
    assert ledger.calls == []


def test_recording_adds_up() -> None:
    ledger = CostLedger(100.0)

    ledger.record(make_call(0.10, True))
    ledger.record(make_call(0.25, True))

    assert ledger.total_usd == pytest.approx(0.35)


def test_total_under_budget_is_accepted() -> None:
    ledger = CostLedger(1.0)
    ledger.record(make_call(0.5, True))

    ledger.check()
    assert ledger.total_usd == pytest.approx(0.5)


def test_total_at_budget_is_rejected() -> None:
    ledger = CostLedger(1.0)
    ledger.record(make_call(1.0, True))

    with pytest.raises(BudgetExceededError, match="budget exceeded"):
        ledger.check()


def test_failed_calls_still_count() -> None:
    ledger = CostLedger(100.0)
    ledger.record(make_call(0.2, False))

    assert ledger.total_usd == pytest.approx(0.2)


@pytest.mark.parametrize("budget", [0.0, -1.0])
def test_bad_budget_is_rejected(budget: float) -> None:
    with pytest.raises(ValueError, match="greater than zero"):
        CostLedger(budget)


def test_free_calls_never_hit_budget() -> None:
    ledger = CostLedger(0.01)

    for _ in range(100):
        ledger.record(make_call(0.0, True))

    ledger.check()
    assert ledger.total_usd == 0.0
