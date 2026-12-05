from collections.abc import Mapping

from pydantic import BaseModel, ConfigDict, Field


class ModelPrice(BaseModel):
    """USD per million tokens for one model, from the provider's own pricing page."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    input_per_mtok: float = Field(ge=0)
    output_per_mtok: float = Field(ge=0)


class UnknownModelError(Exception):
    """No price is known for this model, so its cost can't be computed."""


def cost_usd(
    prices: Mapping[str, ModelPrice], model: str, input_tokens: int, output_tokens: int
) -> float:
    """Cost of one LLM call in USD."""
    if input_tokens < 0 or output_tokens < 0:
        raise ValueError(
            f"token counts can't be negative (input={input_tokens}, output={output_tokens})"
        )
    if model not in prices:
        raise UnknownModelError(f"{model} not found in given prices.")
    price = prices[model]
    return (input_tokens * price.input_per_mtok + output_tokens * price.output_per_mtok) / 1_000_000
