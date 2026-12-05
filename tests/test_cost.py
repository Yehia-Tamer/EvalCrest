import pytest
from pydantic import ValidationError

from evalcrest.llm.cost import ModelPrice, UnknownModelError, cost_usd

PRICES = {"test-model": ModelPrice(input_per_mtok=1.0, output_per_mtok=5.0)}


@pytest.mark.parametrize(
    ("input_tokens", "output_tokens", "expected"),
    [(1_000_000, 0, 1.0), (0, 1_000_000, 5.0)],
    ids=["input", "output"],
)
def test_input_and_output_are_priced_separately(
    input_tokens: int, output_tokens: int, expected: float
) -> None:
    assert cost_usd(PRICES, "test-model", input_tokens, output_tokens) == pytest.approx(expected)


def test_mixed_call_cost() -> None:
    assert cost_usd(PRICES, "test-model", 2000, 500) == pytest.approx(0.0045)


def test_zero_tokens_cost_nothing() -> None:
    assert cost_usd(PRICES, "test-model", 0, 0) == 0.0


def test_unknown_model_is_rejected() -> None:
    with pytest.raises(UnknownModelError, match="typo-model"):
        cost_usd(PRICES, "typo-model", 0, 0)


@pytest.mark.parametrize(
    ("input_tokens", "output_tokens"), [(-1, 0), (0, -1)], ids=["input", "output"]
)
def test_negative_tokens_are_rejected(input_tokens: int, output_tokens: int) -> None:
    with pytest.raises(ValueError, match="can't be negative"):
        cost_usd(PRICES, "test-model", input_tokens, output_tokens)


def test_negative_prices_are_rejected() -> None:
    with pytest.raises(ValidationError, match="greater than or equal to 0"):
        ModelPrice(input_per_mtok=-1.0, output_per_mtok=0.0)


def test_free_model_price_is_accepted() -> None:
    free_prices = {"free-model": ModelPrice(input_per_mtok=0.0, output_per_mtok=0.0)}
    assert cost_usd(free_prices, "free-model", 1000, 1000) == 0.0


def test_price_is_frozen() -> None:
    price = ModelPrice(input_per_mtok=1.0, output_per_mtok=5.0)

    with pytest.raises(ValidationError):
        price.input_per_mtok = 0.0
