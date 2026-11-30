from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


@dataclass(frozen=True)
class Mandate:
    name: str
    weight: Decimal
    symbols: tuple[str, ...]
    min_holding_days: int = 0


MANDATES = {
    "technology": Mandate("Technology", Decimal(".30"), ("AAPL", "MSFT", "NVDA")),
    "crypto": Mandate("Crypto", Decimal(".30"), ("BTC/USD", "ETH/USD")),
    "energy-power": Mandate("Energy & Power", Decimal(".20"), ("XOM", "NEE")),
    "pharma-biotech": Mandate("Pharma & Biotech", Decimal(".10"), ("JNJ", "MRNA")),
    "long-term": Mandate("Long-Term Investing", Decimal(".10"), ("SPY", "VTI"), 30),
}


class Quote(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    price: Decimal = Field(gt=0)
    change_pct: Decimal


class Proposal(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    symbol: str = Field(min_length=1, max_length=16)
    side: Literal["buy", "sell"]
    quantity: Decimal = Field(gt=0, max_digits=16, decimal_places=8)
    confidence: Decimal = Field(ge=0, le=1)
    stop_loss_pct: Decimal | None = Field(default=None, gt=0, le=25)
    thesis: str = Field(min_length=10, max_length=800)


class AgentResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    proposals: list[Proposal] = Field(max_length=8)


class Snapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")
    quotes: dict[str, Quote]
    headlines: list[str] = Field(default_factory=list, max_length=20)
    equities_open: bool = True


class RunRequest(BaseModel):
    snapshot: Snapshot | None = None
