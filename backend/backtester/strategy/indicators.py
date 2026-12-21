"""Causal technical indicators. Every value at bar t uses only bars <= t."""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..timeframes import resample_ohlcv, to_delta
from .schema import INDICATOR_PARAMS, IndicatorSpec


def price_series(df: pd.DataFrame, field: str) -> pd.Series:
    if field == "hl2":
        return (df["high"] + df["low"]) / 2
    if field == "hlc3":
        return (df["high"] + df["low"] + df["close"]) / 3
    return df[field].astype(float)


def sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n, min_periods=n).mean()


def ema(s: pd.Series, n: int) -> pd.Series:
    """EMA seeded with the SMA of the first n values (common charting convention)."""
    out = pd.Series(np.nan, index=s.index)
    vals = s.to_numpy(dtype=float)
    valid = np.where(~np.isnan(vals))[0]
    if len(valid) < n:
        return out
    start = valid[0]
    seed_end = start + n
    if np.isnan(vals[start:seed_end]).any():
        # fall back to pandas ewm if there are interior NaNs
        e = s.ewm(span=n, adjust=False, min_periods=n).mean()
        return e
    alpha = 2.0 / (n + 1)
    res = np.full(len(vals), np.nan)
    res[seed_end - 1] = vals[start:seed_end].mean()
    for i in range(seed_end, len(vals)):
        v = vals[i]
        res[i] = res[i - 1] if np.isnan(v) else alpha * v + (1 - alpha) * res[i - 1]
    return pd.Series(res, index=s.index)


def wilder(s: pd.Series, n: int) -> pd.Series:
    """Wilder smoothing (RMA) seeded with the SMA of the first n values."""
    vals = s.to_numpy(dtype=float)
    res = np.full(len(vals), np.nan)
    valid = np.where(~np.isnan(vals))[0]
    if len(valid) < n:
        return pd.Series(res, index=s.index)
    start = valid[0]
    res[start + n - 1] = np.nanmean(vals[start:start + n])
    for i in range(start + n, len(vals)):
        v = vals[i]
        res[i] = res[i - 1] if np.isnan(v) else (res[i - 1] * (n - 1) + v) / n
    return pd.Series(res, index=s.index)


def wma(s: pd.Series, n: int) -> pd.Series:
    w = np.arange(1, n + 1, dtype=float)
    return s.rolling(n, min_periods=n).apply(lambda x: np.dot(x, w) / w.sum(), raw=True)


def rsi(s: pd.Series, n: int) -> pd.Series:
    d = s.diff()
    gain = wilder(d.clip(lower=0).iloc[1:], n).reindex(s.index)
    loss = wilder((-d).clip(lower=0).iloc[1:], n).reindex(s.index)
    rs = gain / loss
    out = 100 - 100 / (1 + rs)
    out[(loss == 0) & (gain > 0)] = 100.0
    out[(loss == 0) & (gain == 0)] = 50.0
    return out


def true_range(df: pd.DataFrame) -> pd.Series:
    pc = df["close"].shift(1)
    tr = pd.concat([df["high"] - df["low"], (df["high"] - pc).abs(), (df["low"] - pc).abs()], axis=1).max(axis=1)
    tr.iloc[0] = df["high"].iloc[0] - df["low"].iloc[0]
    return tr


def atr(df: pd.DataFrame, n: int) -> pd.Series:
    return wilder(true_range(df), n)


def _p(spec: IndicatorSpec, k: str):
    v = spec.params.get(k, INDICATOR_PARAMS[spec.type][k][0])
    if isinstance(v, str):
        raise ValueError(f"unresolved parameter {v} in indicator {spec.id}")
    return v


def compute_on(df: pd.DataFrame, spec: IndicatorSpec) -> dict[str | None, pd.Series]:
    t = spec.type
    src = price_series(df, spec.source)
    if t in ("sma", "ema", "wma"):
        n = int(_p(spec, "period"))
        return {None: {"sma": sma, "ema": ema, "wma": wma}[t](src, n)}
    if t == "rsi":
        return {None: rsi(src, int(_p(spec, "period")))}
    if t == "macd":
        f, sl, sg = int(_p(spec, "fast")), int(_p(spec, "slow")), int(_p(spec, "signal"))
        line = ema(src, f) - ema(src, sl)
        signal = ema(line, sg)
        return {"line": line, "signal": signal, "hist": line - signal}
    if t == "bbands":
        n, m = int(_p(spec, "period")), float(_p(spec, "mult"))
        mid = sma(src, n)
        sd = src.rolling(n, min_periods=n).std(ddof=0)
        return {"upper": mid + m * sd, "middle": mid, "lower": mid - m * sd}
    if t == "atr":
        return {None: atr(df, int(_p(spec, "period")))}
    if t == "highest":
        n = int(_p(spec, "period"))
        return {None: src.rolling(n, min_periods=n).max()}
    if t == "lowest":
        n = int(_p(spec, "period"))
        return {None: src.rolling(n, min_periods=n).min()}
    if t == "roc":
        n = int(_p(spec, "period"))
        return {None: (src / src.shift(n) - 1) * 100}
    if t == "stdev":
        n = int(_p(spec, "period"))
        return {None: src.rolling(n, min_periods=n).std(ddof=1)}
    if t == "session_range":
        return session_range(df, float(_p(spec, "start")), float(_p(spec, "end")), spec.tz)
    raise ValueError(f"unknown indicator {t}")


def session_range(df: pd.DataFrame, start: float, end: float, tz: str = "UTC") -> dict[str, pd.Series]:
    """High/low of the most recent COMPLETED session window [start, end) (local hours, by bar open time).

    The value appears at the close of the window's last bar and is held until the next window completes,
    so a bar never sees a range that is still forming (no look-ahead). Windows may wrap midnight (start > end).
    """
    if start == end:
        raise ValueError("session_range start and end must differ")
    loc = df.index.tz_convert(tz) if df.index.tz is not None else df.index.tz_localize("UTC").tz_convert(tz)
    h = np.asarray(loc.hour + loc.minute / 60.0, dtype=float)
    inside = (h >= start) & (h < end) if start < end else (h >= start) | (h < end)
    inside_s = pd.Series(inside, index=df.index)
    first = inside_s & ~inside_s.shift(1, fill_value=False)
    last = inside_s & ~inside_s.shift(-1, fill_value=False)
    # a window still open at the end of the data is not complete
    last.iloc[-1] = False
    sid = first.cumsum().where(inside_s)
    hi = df["high"].groupby(sid).transform("max")
    lo = df["low"].groupby(sid).transform("min")
    hi_s = hi.where(last).ffill()
    lo_s = lo.where(last).ffill()
    return {"high": hi_s, "low": lo_s, "mid": (hi_s + lo_s) / 2, "width": hi_s - lo_s}


def compute_indicator(df: pd.DataFrame, spec: IndicatorSpec, base_tf: str) -> dict[str | None, pd.Series]:
    """Compute an indicator on the base bars, or on completed higher-timeframe bars aligned without look-ahead."""
    if not spec.timeframe or spec.timeframe == base_tf:
        return compute_on(df, spec)
    htf, btf = to_delta(spec.timeframe), to_delta(base_tf)
    if htf < btf:
        raise ValueError(f"indicator '{spec.id}' timeframe {spec.timeframe} is finer than the strategy timeframe {base_tf}")
    if htf % btf != pd.Timedelta(0):
        raise ValueError(f"indicator '{spec.id}' timeframe {spec.timeframe} must be a multiple of {base_tf}")
    cols = [c for c in ("open", "high", "low", "close", "volume") if c in df.columns]
    hdf = resample_ohlcv(df[cols], spec.timeframe)
    if len(hdf) and df.index[0] > hdf.index[0]:
        hdf = hdf.iloc[1:]  # first higher-TF bar is incomplete
    res = compute_on(hdf, spec)
    # Each higher-TF value becomes known when its bar CLOSES (open + htf). A base bar may use it
    # only if the base bar closes at or after that moment.
    avail = hdf.index + htf
    base_close = df.index + btf
    out = {}
    for k, s in res.items():
        h = pd.DataFrame({"avail": avail, "v": s.to_numpy()}).dropna(subset=["avail"])
        b = pd.DataFrame({"t": base_close})
        m = pd.merge_asof(b, h, left_on="t", right_on="avail", direction="backward")
        out[k] = pd.Series(m["v"].to_numpy(), index=df.index)
    return out


def warmup_bars(spec: IndicatorSpec, base_tf: str) -> int:
    mult = 1
    if spec.timeframe and spec.timeframe != base_tf:
        mult = int(to_delta(spec.timeframe) / to_delta(base_tf))
    p = INDICATOR_PARAMS[spec.type]
    vals = []
    for k in p:
        v = spec.params.get(k, p[k][0])
        if not isinstance(v, str):
            vals.append(float(v))
    n = max(vals) if vals else 1
    if spec.type == "macd":
        n = float(spec.params.get("slow", 26)) + float(spec.params.get("signal", 9))
    if spec.type == "session_range":
        return int(24 * 60 / max(1, to_delta(base_tf).total_seconds() / 60)) + 1
    if spec.type in ("ema", "rsi", "atr", "macd"):
        n *= 3  # recursive filters need extra history to stabilise
    return int(n * mult) + mult
