"""Data-provider abstractions shared by every source."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Callable, Literal

import pandas as pd
from pydantic import BaseModel, Field

from ..instruments import Instrument

SourceKind = Literal["exchange_api_free", "paid_provider", "user_csv", "dev_fixture_synthetic"]

SOURCE_KIND_LABELS: dict[str, str] = {
    "exchange_api_free": "Free public exchange API",
    "paid_provider": "Paid data provider",
    "user_csv": "User-supplied CSV",
    "dev_fixture_synthetic": "SYNTHETIC development fixture - not market data",
}

ProgressFn = Callable[[str, float | None], None]


def _noop(msg: str, frac: float | None = None) -> None:  # pragma: no cover - trivial
    pass


class DataWarning(BaseModel):
    code: str
    severity: Literal["info", "warning", "error"] = "warning"
    message: str
    count: int | None = None
    examples: list[str] = Field(default_factory=list)


class RollEvent(BaseModel):
    time: str  # timestamp of the last bar in the old contract (roll executed at its close)
    from_contract: str
    to_contract: str
    old_price: float
    new_price: float
    adjustment: float  # additive gap or ratio factor


class RollInfo(BaseModel):
    method: str
    adjustment: str
    days_before_expiry: int | None = None
    events: list[RollEvent] = Field(default_factory=list)
    contracts: list[dict] = Field(default_factory=list)
    description: str = ""


class DataMeta(BaseModel):
    instrument_id: str
    source_kind: SourceKind
    source_name: str
    source_detail: str = ""
    timeframe: str
    requested_start: str | None = None
    requested_end: str | None = None
    first_bar: str | None = None
    last_bar: str | None = None
    n_bars: int = 0
    fetched_at: str = ""
    synthetic: bool = False
    series_type: str = "single"  # single | rolled_per_contract | continuous_unknown | continuous_back_adjusted | continuous_unadjusted
    price_basis: str = "trade price OHLC"
    funding_source: str | None = None
    n_funding_events: int = 0
    warnings: list[DataWarning] = Field(default_factory=list)
    roll: RollInfo | None = None


@dataclass
class MarketData:
    """Bars indexed by bar-open time (UTC, tz-aware).

    Columns:
      open/high/low/close/volume  - the SIGNAL series (back-adjusted for rolled futures)
      x_open/x_high/x_low/x_close - EXECUTABLE prices of the contract actually traded
      contract                    - contract code traded on that bar ('' when not applicable)
      roll_out_price/roll_in_price - set on the last bar of an expiring contract: old and new
                                    contract closes used to roll an open position at that close
    """

    bars: pd.DataFrame
    meta: DataMeta
    funding: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(columns=["rate", "mark_price"]))


def ensure_exec_columns(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    for c in ("open", "high", "low", "close"):
        if f"x_{c}" not in df.columns:
            df[f"x_{c}"] = df[c]
    if "volume" not in df.columns:
        df["volume"] = 0.0
    if "contract" not in df.columns:
        df["contract"] = ""
    for c in ("roll_out_price", "roll_in_price"):
        if c not in df.columns:
            df[c] = float("nan")
    return df


class DataProvider(ABC):
    """Interface every data source implements. The engine only sees MarketData."""

    name: str = "base"
    kind: SourceKind = "user_csv"

    @abstractmethod
    def fetch(
        self,
        instrument: Instrument,
        timeframe: str,
        start: pd.Timestamp,
        end: pd.Timestamp,
        progress: ProgressFn = _noop,
    ) -> MarketData:
        ...


class DataUnavailable(Exception):
    """Raised with a plain-language explanation when data cannot be supplied."""
