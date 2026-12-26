"""Versioned local token rate-card loader and cost estimator."""

from __future__ import annotations

import json
from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache
from importlib import resources

from pydantic import BaseModel, ConfigDict


class ModelRate(BaseModel):
    """Per-1,000-token input and output rate in modeled USD."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    input_per_1k_usd: Decimal
    output_per_1k_usd: Decimal
    synthetic: bool = False


class RateCard(BaseModel):
    """Versioned table of local modeled token rates."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    version: str
    description: str
    models: dict[str, ModelRate]


_QUANT = Decimal("0.000001")
_ONE_THOUSAND = Decimal("1000")


@lru_cache(maxsize=8)
def load_rate_card(version: str = "llm-usd-v1") -> RateCard:
    """Load a bundled versioned rate card JSON from `awpo.rate_cards`."""
    filename = f"{version}.json"
    data = resources.files("awpo.rate_cards").joinpath(filename).read_text(encoding="utf-8")
    return RateCard.model_validate(json.loads(data))


def estimate_step_cost_usd(
    *,
    model_name: str | None,
    tokens_in: int,
    tokens_out: int,
    rate_card_version: str = "llm-usd-v1",
) -> Decimal:
    """Compute modeled USD cost for a step under the selected versioned rate card."""
    if not model_name or (tokens_in == 0 and tokens_out == 0):
        return Decimal("0")
    card = load_rate_card(rate_card_version)
    rate = card.models.get(model_name)
    if rate is None:
        return Decimal("0")
    in_cost = (Decimal(tokens_in) / _ONE_THOUSAND) * rate.input_per_1k_usd
    out_cost = (Decimal(tokens_out) / _ONE_THOUSAND) * rate.output_per_1k_usd
    return (in_cost + out_cost).quantize(_QUANT, rounding=ROUND_HALF_UP)
