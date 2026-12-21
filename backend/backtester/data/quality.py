"""Data validation. Problems become visible warnings; nothing is silently fixed."""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..instruments import Instrument
from ..timeframes import to_delta
from .base import DataWarning

ET = "America/New_York"


def _session_closed(ts: pd.Timestamp, instrument: Instrument) -> bool:
    """True when the exchange is normally closed at `ts` (weekly + daily breaks only, no holidays)."""
    if instrument.venue in ("binance_usdm", "binance_coinm") or "24/7" in instrument.trading_hours:
        return False
    if instrument.venue == "stock":
        t = ts.tz_convert(ET)
        m = t.hour * 60 + t.minute
        return t.weekday() >= 5 or m < 9 * 60 + 30 or m >= 16 * 60
    if instrument.venue == "dev":
        t = ts.tz_convert("UTC")
        return t.weekday() >= 5
    t = ts.tz_convert(ET)
    wd, minutes = t.weekday(), t.hour * 60 + t.minute
    if wd == 5:
        return True
    if wd == 4 and minutes >= 17 * 60:
        return True
    if wd == 6 and minutes < 18 * 60:
        return True
    if instrument.venue == "ice":
        return 17 * 60 <= minutes < 20 * 60 and wd != 6
    return 17 * 60 <= minutes < 18 * 60


def _gap_expected(start: pd.Timestamp, end: pd.Timestamp, instrument: Instrument, tf: pd.Timedelta) -> bool:
    if tf >= pd.Timedelta(days=1):
        # daily bars: weekends expected for session-based markets
        if instrument.venue in ("binance_usdm", "binance_coinm"):
            return False
        days = pd.date_range(start.normalize(), end.normalize() - pd.Timedelta(days=1), freq="D")
        return all(d.weekday() >= 5 for d in days) if len(days) else True
    step = min(tf, pd.Timedelta(minutes=30))
    t = start
    n = 0
    while t < end and n < 2000:
        if not _session_closed(t, instrument):
            return False
        t += step
        n += 1
    return True


def check_bars(
    df: pd.DataFrame,
    timeframe: str,
    instrument: Instrument,
    requested_start: pd.Timestamp | None = None,
    requested_end: pd.Timestamp | None = None,
    price_cols: tuple[str, ...] = ("open", "high", "low", "close"),
    check_positive: bool = True,
) -> tuple[pd.DataFrame, list[DataWarning]]:
    """Validate OHLC bars. Returns (cleaned_df, warnings).

    Cleaning is limited to: sorting, dropping exact duplicate timestamps (keeping the last
    row), and dropping rows with missing or internally inconsistent OHLC. Every change is
    reported. Outliers are only flagged, never removed.
    """
    warns: list[DataWarning] = []
    tf = to_delta(timeframe)
    if df.empty:
        warns.append(DataWarning(code="no_data", severity="error", message="No bars in the selected range."))
        return df, warns

    if not df.index.is_monotonic_increasing:
        df = df.sort_index()
        warns.append(DataWarning(code="unsorted", severity="info", message="Bars were not in time order and were sorted."))

    dup_mask = df.index.duplicated(keep="last")
    if dup_mask.any():
        dups = df.index[dup_mask]
        conflicting = 0
        for ts in dups.unique()[:5000]:
            rows = df.loc[[ts], list(price_cols)]
            if len(rows.drop_duplicates()) > 1:
                conflicting += 1
        warns.append(DataWarning(
            code="duplicate_timestamps", severity="warning",
            message=f"{int(dup_mask.sum())} duplicate timestamps removed (kept the last row). "
                    f"{conflicting} of them had conflicting prices.",
            count=int(dup_mask.sum()), examples=[str(t) for t in dups[:5]],
        ))
        df = df[~dup_mask]

    nan_mask = df[list(price_cols)].isna().any(axis=1)
    if nan_mask.any():
        warns.append(DataWarning(
            code="missing_values", severity="warning",
            message=f"{int(nan_mask.sum())} bars with missing OHLC values were dropped.",
            count=int(nan_mask.sum()), examples=[str(t) for t in df.index[nan_mask][:5]],
        ))
        df = df[~nan_mask]

    o, h, low, c = (df[k] for k in price_cols)
    bad = (h < np.maximum(o, c) - 1e-12) | (low > np.minimum(o, c) + 1e-12) | (h < low)
    if check_positive:
        bad |= (low <= 0)
    if bad.any():
        warns.append(DataWarning(
            code="invalid_ohlc", severity="warning",
            message=f"{int(bad.sum())} bars had inconsistent OHLC (high below open/close, low above open/close, "
                    "or non-positive prices) and were dropped.",
            count=int(bad.sum()), examples=[str(t) for t in df.index[bad][:5]],
        ))
        df = df[~bad]

    if len(df) < 2:
        warns.append(DataWarning(code="insufficient_history", severity="error",
                                 message=f"Only {len(df)} valid bars - not enough to backtest."))
        return df, warns

    # misaligned timestamps
    epoch = pd.Timestamp("1970-01-01", tz="UTC")
    if tf <= pd.Timedelta(hours=1):
        offs = ((df.index - epoch) % tf) != pd.Timedelta(0)
        if offs.any():
            warns.append(DataWarning(
                code="misaligned_timestamps", severity="warning",
                message=f"{int(offs.sum())} bar timestamps are not aligned to the {timeframe} grid. "
                        "Check the timestamp convention (bar open vs close) and time zone.",
                count=int(offs.sum()), examples=[str(t) for t in df.index[offs][:5]],
            ))

    # gaps
    diffs = df.index.to_series().diff().iloc[1:]
    gap_idx = diffs[diffs > tf]
    unexpected: list[tuple[pd.Timestamp, pd.Timestamp]] = []
    missing_bars = 0
    for end_ts, d in list(gap_idx.items())[:5000]:
        start_ts = end_ts - d + tf
        if not _gap_expected(start_ts, end_ts, instrument, tf):
            unexpected.append((start_ts, end_ts))
            missing_bars += int(d / tf) - 1
    if len(gap_idx) > 5000:
        warns.append(DataWarning(code="many_gaps", severity="warning",
                                 message=f"{len(gap_idx)} gaps found; only the first 5000 were classified."))
    if unexpected:
        warns.append(DataWarning(
            code="missing_bars", severity="warning",
            message=f"{len(unexpected)} unexpected gaps (~{missing_bars} missing bars) outside normal trading-session "
                    "breaks. They may be exchange holidays, outages or missing data. Signals and fills skip them "
                    "(next available bar is used).",
            count=missing_bars, examples=[f"{a} -> {b}" for a, b in unexpected[:5]],
        ))

    # outliers: robust z-score of log returns of close
    if check_positive:
        r = np.log(df[price_cols[3]]).diff().dropna()
        if len(r) > 30:
            med = r.median()
            mad = (r - med).abs().median() * 1.4826
            if mad > 0:
                z = (r - med).abs() / mad
                out = z[z > 15]
                if len(out):
                    warns.append(DataWarning(
                        code="outliers", severity="warning",
                        message=f"{len(out)} bars have close-to-close moves more than 15 robust standard deviations "
                                "from typical. They were NOT removed - inspect them (bad ticks vs. real events).",
                        count=len(out), examples=[f"{t} ({r[t]*100:+.2f}%)" for t in out.index[:5]],
                    ))

    # coverage
    if requested_start is not None and df.index[0] - requested_start > max(tf * 2, pd.Timedelta(days=3)):
        warns.append(DataWarning(
            code="late_start", severity="warning",
            message=f"Data starts at {df.index[0]}, later than the requested start {requested_start} "
                    "(listing date, provider coverage, or file contents).",
        ))
    if requested_end is not None and requested_end - (df.index[-1] + tf) > max(tf * 2, pd.Timedelta(days=3)):
        warns.append(DataWarning(
            code="early_end", severity="warning",
            message=f"Data ends at {df.index[-1]}, earlier than the requested end {requested_end}.",
        ))
    if len(df) < 200:
        warns.append(DataWarning(
            code="short_history", severity="warning",
            message=f"Only {len(df)} bars. Indicator warm-up will consume part of this and statistics will be unreliable.",
        ))
    return df, warns
