"""Timeframe helpers. All bar timestamps in the app are bar OPEN times in UTC."""
from __future__ import annotations

import pandas as pd

# Binance interval strings are used as the canonical names.
TIMEFRAMES: dict[str, pd.Timedelta] = {
    "1m": pd.Timedelta(minutes=1),
    "3m": pd.Timedelta(minutes=3),
    "5m": pd.Timedelta(minutes=5),
    "15m": pd.Timedelta(minutes=15),
    "30m": pd.Timedelta(minutes=30),
    "1h": pd.Timedelta(hours=1),
    "2h": pd.Timedelta(hours=2),
    "4h": pd.Timedelta(hours=4),
    "6h": pd.Timedelta(hours=6),
    "8h": pd.Timedelta(hours=8),
    "12h": pd.Timedelta(hours=12),
    "1d": pd.Timedelta(days=1),
}

ALIASES = {
    "1min": "1m", "5min": "5m", "15min": "15m", "30min": "30m",
    "60m": "1h", "1hr": "1h", "hourly": "1h", "1 hour": "1h", "4hr": "4h",
    "daily": "1d", "1day": "1d", "d": "1d", "day": "1d",
}


def normalize(tf: str) -> str:
    t = tf.strip().lower()
    t = ALIASES.get(t, t)
    if t not in TIMEFRAMES:
        raise ValueError(f"Unsupported timeframe '{tf}'. Supported: {', '.join(TIMEFRAMES)}")
    return t


def to_delta(tf: str) -> pd.Timedelta:
    return TIMEFRAMES[normalize(tf)]


def pandas_rule(tf: str) -> str:
    d = to_delta(tf)
    return f"{int(d.total_seconds())}s"


def resample_ohlcv(df: pd.DataFrame, tf: str) -> pd.DataFrame:
    """Aggregate OHLCV bars (index = bar open time, UTC) to a coarser timeframe.

    Bars are labelled by their open time. Daily bars are anchored at 00:00 UTC.
    """
    rule = pandas_rule(tf)
    agg = {"open": "first", "high": "max", "low": "min", "close": "last"}
    if "volume" in df.columns:
        agg["volume"] = "sum"
    out = df.resample(rule, label="left", closed="left", origin="epoch").agg(agg)
    return out.dropna(subset=["open", "high", "low", "close"])
