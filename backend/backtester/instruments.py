"""Instrument catalog.

* Exchange-traded futures (CME Group / ICE) are a small static catalog. Each entry records
  the official spec page it was checked against and the date it was checked. Specs can
  change: re-verify before relying on them. No price data ships for these; data comes from
  user-supplied CSV files (see data/csv_import.py) or a provider you add.
* Binance USDⓈ-M and COIN-M contracts are discovered at runtime from the public
  exchangeInfo endpoints (data/binance.py) - nothing about them is hard-coded except
  the labelling rules for gold-related and dollar-related symbols.
* DEV:* instruments exist only to exercise the app with the synthetic development fixture.
"""
from __future__ import annotations

from datetime import date
from typing import Literal

import pandas as pd
from pydantic import BaseModel, Field

InstrumentType = Literal["expiring_future", "perpetual", "delivery_future", "stock", "spot_fx"]


class DateRange(BaseModel):
    start: str | None = None
    end: str | None = None
    note: str = ""


class Instrument(BaseModel):
    id: str
    symbol: str
    name: str
    exchange: str
    venue: Literal["cme", "ice", "binance_usdm", "binance_coinm", "stock", "fx", "dev"]
    instrument_type: InstrumentType
    groups: list[str] = Field(default_factory=list)
    underlying: str
    quote_currency: str
    settlement_currency: str
    contract_multiplier: float = Field(
        description="Units of underlying per 1 contract/qty unit. For inverse (COIN-M) contracts: USD face value per contract."
    )
    is_inverse: bool = False
    tick_size: float | None = None
    tick_value: float | None = None
    min_qty: float | None = None
    qty_step: float | None = None
    min_notional: float | None = None
    qty_unit: str = "contracts"
    trading_hours: str = ""
    timezone: str = "UTC"
    expiry_rule: str | None = None
    contract_months: str | None = None
    delivery_date: str | None = None
    has_funding: bool = False
    data_sources: list[str] = Field(default_factory=list)
    data_availability: str = ""
    available_range: DateRange | None = None
    spec_source: str = ""
    spec_checked: str = ""
    notes: list[str] = Field(default_factory=list)
    status: str = "listed"
    synthetic: bool = False


CHECKED = "2026-12-21"

CME_GLOBEX_HOURS = "Sun-Fri 18:00-17:00 America/New_York, daily 60-minute break from 17:00 ET (CME Globex)"

STATIC_FUTURES: list[Instrument] = [
    Instrument(
        id="CME:GC", symbol="GC", name="COMEX Gold futures (100 oz)",
        exchange="COMEX (CME Group)", venue="cme", instrument_type="expiring_future",
        groups=["gold"], underlying="Gold", quote_currency="USD", settlement_currency="USD",
        contract_multiplier=100, tick_size=0.10, tick_value=10.0, min_qty=1, qty_step=1,
        trading_hours=CME_GLOBEX_HOURS, timezone="America/New_York",
        expiry_rule="third_last_business_day", contract_months="GJMQVZ",
        data_sources=["csv"],
        data_availability="No free official historical feed is built in. Import CSV from your data vendor (per-contract files recommended for correct rolls) or add a paid provider.",
        spec_source="https://www.cmegroup.com/trading/metals/files/fact-card-gold-futures-options.pdf",
        spec_checked=CHECKED,
        notes=[
            "Roll chain uses the actively traded Feb/Apr/Jun/Aug/Oct/Dec months; other months are listed but less liquid.",
            "Last trade: third-last business day of the delivery month. Exchange holidays are not modelled; supply an 'expiry' column in your CSV for exact dates.",
        ],
    ),
    Instrument(
        id="CME:MGC", symbol="MGC", name="COMEX Micro Gold futures (10 oz)",
        exchange="COMEX (CME Group)", venue="cme", instrument_type="expiring_future",
        groups=["gold"], underlying="Gold", quote_currency="USD", settlement_currency="USD",
        contract_multiplier=10, tick_size=0.10, tick_value=1.0, min_qty=1, qty_step=1,
        trading_hours=CME_GLOBEX_HOURS, timezone="America/New_York",
        expiry_rule="third_last_business_day", contract_months="GJMQVZ",
        data_sources=["csv"],
        data_availability="No free official historical feed is built in. Import CSV from your data vendor or add a paid provider.",
        spec_source="https://www.cmegroup.com/trading/metals/files/PM264-e-micro-gold-and-silver-futures.pdf",
        spec_checked=CHECKED,
        notes=["Listed for Feb/Apr/Jun/Aug/Oct/Dec delivery. Last trade: third-last business day of the delivery month."],
    ),
    Instrument(
        id="FX:XAUUSD", symbol="XAUUSD", name="Spot gold vs US dollar (FX broker / CFD)",
        exchange="OTC FX market (broker quotes, e.g. Dukascopy)", venue="fx", instrument_type="spot_fx",
        groups=["gold"], underlying="Gold (1 troy oz)", quote_currency="USD", settlement_currency="USD",
        contract_multiplier=1, tick_size=0.01, tick_value=0.01, min_qty=1, qty_step=1,
        trading_hours="Sun 18:00 - Fri 17:00 New York, daily break 17:00-18:00", timezone="America/New_York",
        data_sources=["csv"],
        data_availability="Import a broker CSV (e.g. Dukascopy history). Quantity is in ounces: 1 MT4/MT5 lot = 100 oz, 0.01 lot = 1 oz.",
        spec_source="https://www.dukascopy.com/swiss/english/marketwatch/historical/",
        spec_checked=CHECKED,
        notes=["Spot/CFD: no expiry and no funding. Overnight swap is not modelled; model costs with spread and commission.",
               "Broker prices differ slightly between brokers; results are approximate for any single broker."],
    ),
    Instrument(
        id="CME:NQ", symbol="NQ", name="E-mini Nasdaq-100 futures",
        exchange="CME", venue="cme", instrument_type="expiring_future",
        groups=["nasdaq"], underlying="Nasdaq-100 Index", quote_currency="USD (index points)", settlement_currency="USD",
        contract_multiplier=20, tick_size=0.25, tick_value=5.0, min_qty=1, qty_step=1,
        trading_hours=CME_GLOBEX_HOURS, timezone="America/New_York",
        expiry_rule="third_friday", contract_months="HMUZ",
        data_sources=["csv"],
        data_availability="No free official historical feed is built in. Import CSV from your data vendor or add a paid provider.",
        spec_source="https://www.cmegroup.com/markets/equities/nasdaq/e-mini-nasdaq-100.contractSpecs.html",
        spec_checked=CHECKED,
        notes=["Quarterly Mar/Jun/Sep/Dec; final settlement on the third Friday of the contract month."],
    ),
    Instrument(
        id="CME:MNQ", symbol="MNQ", name="Micro E-mini Nasdaq-100 futures",
        exchange="CME", venue="cme", instrument_type="expiring_future",
        groups=["nasdaq"], underlying="Nasdaq-100 Index", quote_currency="USD (index points)", settlement_currency="USD",
        contract_multiplier=2, tick_size=0.25, tick_value=0.5, min_qty=1, qty_step=1,
        trading_hours=CME_GLOBEX_HOURS, timezone="America/New_York",
        expiry_rule="third_friday", contract_months="HMUZ",
        data_sources=["csv"],
        data_availability="No free official historical feed is built in. Import CSV from your data vendor or add a paid provider.",
        spec_source="https://www.cmegroup.com/markets/equities/nasdaq/micro-e-mini-nasdaq-100.contractSpecs.html",
        spec_checked=CHECKED,
        notes=["$2 x Nasdaq-100 Index, minimum tick 0.25 index points ($0.50)."],
    ),
    Instrument(
        id="ICE:DX", symbol="DX", name="U.S. Dollar Index futures (USDX)",
        exchange="ICE Futures U.S.", venue="ice", instrument_type="expiring_future",
        groups=["dollar_index"], underlying="ICE U.S. Dollar Index (basket of 6 currencies)",
        quote_currency="USD (index points)", settlement_currency="USD",
        contract_multiplier=1000, tick_size=0.005, tick_value=5.0, min_qty=1, qty_step=1,
        trading_hours="Sun 18:00 ET open; Mon-Fri 20:00-17:00 America/New_York (ICE)", timezone="America/New_York",
        expiry_rule="two_business_days_before_third_wednesday", contract_months="HMUZ",
        data_sources=["csv"],
        data_availability="ICE data is not free. Import CSV from your data vendor or add a paid provider.",
        spec_source="https://www.ice.com/products/194/US-Dollar-Index-Futures",
        spec_checked=CHECKED,
        notes=[
            "This is the U.S. Dollar INDEX future, traded on ICE Futures U.S. (not CME).",
            "Last trade: 10:16 ET two days before the settlement date (third Wednesday of the contract month).",
        ],
    ),
]

DEV_INSTRUMENTS: list[Instrument] = [
    Instrument(
        id="DEV:SYNTH-PERP", symbol="SYNTH-PERP", name="SYNTHETIC perpetual - development fixture only",
        exchange="None (synthetic)", venue="dev", instrument_type="perpetual",
        groups=["dev"], underlying="Synthetic random walk", quote_currency="USD", settlement_currency="USD",
        contract_multiplier=1, tick_size=0.01, tick_value=0.01, min_qty=0.001, qty_step=0.001,
        qty_unit="units", trading_hours="24/7", timezone="UTC", has_funding=True,
        data_sources=["dev_fixture"],
        data_availability="Synthetic, generated by scripts/make_fixtures.py. NOT market data.",
        spec_source="n/a", spec_checked="n/a", synthetic=True,
        notes=["For testing the workflow only. Results say nothing about any real market."],
    ),
    Instrument(
        id="DEV:SYNTH-FUT", symbol="SYNTH-FUT", name="SYNTHETIC expiring future - development fixture only",
        exchange="None (synthetic)", venue="dev", instrument_type="expiring_future",
        groups=["dev"], underlying="Synthetic random walk", quote_currency="USD", settlement_currency="USD",
        contract_multiplier=10, tick_size=0.1, tick_value=1.0, min_qty=1, qty_step=1,
        trading_hours="24/5 (synthetic)", timezone="UTC", expiry_rule="third_friday", contract_months="HMUZ",
        data_sources=["dev_fixture"],
        data_availability="Synthetic per-contract fixture to exercise roll handling. NOT market data.",
        spec_source="n/a", spec_checked="n/a", synthetic=True,
        notes=["For testing roll logic only."],
    ),
]

MONTH_CODES = "FGHJKMNQUVXZ"


def contract_month_from_code(code: str) -> tuple[int, int]:
    """'GCZ2025' / 'GCZ25' / 'Z25' -> (2025, 12)."""
    import re

    m = re.search(r"([FGHJKMNQUVXZ])(\d{2,4})$", code.strip().upper())
    if not m:
        raise ValueError(f"Cannot parse contract month from '{code}'. Expected e.g. GCZ2025 or NQH26.")
    month = MONTH_CODES.index(m.group(1)) + 1
    yr = int(m.group(2))
    if yr < 100:
        yr += 2000
    return yr, month


def _business_days(year: int, month: int) -> pd.DatetimeIndex:
    start = pd.Timestamp(year=year, month=month, day=1)
    end = start + pd.offsets.MonthEnd(0)
    return pd.bdate_range(start, end)


def _third_weekday(year: int, month: int, weekday: int) -> pd.Timestamp:
    d = pd.Timestamp(year=year, month=month, day=1)
    offset = (weekday - d.weekday()) % 7
    return d + pd.Timedelta(days=offset + 14)


def estimated_last_trade_date(rule: str, year: int, month: int) -> date:
    """Rule-based last trade date. Ignores exchange holidays (documented limitation)."""
    if rule == "third_last_business_day":
        return _business_days(year, month)[-3].date()
    if rule == "third_friday":
        return _third_weekday(year, month, 4).date()
    if rule == "two_business_days_before_third_wednesday":
        wed = _third_weekday(year, month, 2)
        return (wed - pd.offsets.BDay(2)).date()
    raise ValueError(f"Unknown expiry rule {rule}")


def static_instruments(include_dev: bool) -> list[Instrument]:
    out = [i.model_copy(deep=True) for i in STATIC_FUTURES]
    if include_dev:
        out += [i.model_copy(deep=True) for i in DEV_INSTRUMENTS]
    return out
