"""Time-of-day rules, session ranges (no look-ahead), level stops and the daily entry cap."""
import numpy as np
import pandas as pd

from backtester.engine.engine import Engine, ExecutionConfig
from backtester.data.base import ensure_exec_columns
from backtester.strategy.evaluator import compute_signals, time_values
from backtester.strategy.indicators import session_range
from backtester.strategy.schema import Strategy

from .conftest import make_bars
from .test_engine import inst


def test_time_values_use_bar_close_and_dst():
    idx = pd.date_range("2026-07-01 12:00", periods=2, freq="15min", tz="UTC")
    assert list(time_values(idx, "15m", "time_of_day", "UTC")) == [12.25, 12.5]
    # 12:45 UTC bar closes 13:00 UTC = 09:00 New York in summer (EDT), 08:00 in winter (EST)
    s = pd.DatetimeIndex([pd.Timestamp("2026-07-01 12:45", tz="UTC"), pd.Timestamp("2026-01-05 12:45", tz="UTC")])
    assert list(time_values(s, "15m", "hour", "America/New_York")) == [9, 8]
    assert time_values(pd.DatetimeIndex([pd.Timestamp("2026-01-05 00:00", tz="UTC")]), "1h", "weekday", "UTC")[0] == 0


def test_session_range_only_after_window_completes():
    n = 48
    highs = np.arange(n, dtype=float) + 100
    df = make_bars(highs - 0.5, start="2026-03-02", freq="1h", highs=highs, lows=highs - 1)
    r = session_range(df, 0, 7)  # bars 00:00..06:00
    hi = r["high"]
    assert hi.iloc[:6].isna().all()          # not known while the window is still forming
    assert hi.iloc[6] == highs[6]            # known at the close of the 06:00 bar (07:00)
    assert (hi.iloc[6:24] == highs[6]).all() # held for the rest of the day
    assert hi.iloc[30] == highs[30]          # next day's window
    assert r["low"].iloc[6] == highs[0] - 1
    # changing a future bar never changes an earlier value
    df2 = df.copy(); df2.iloc[20, df2.columns.get_loc("high")] = 1e9
    assert session_range(df2, 0, 7)["high"].iloc[:24].equals(hi.iloc[:24])


def test_session_range_wraps_midnight():
    df = make_bars(np.full(48, 10.0), start="2026-03-02", freq="1h")
    r = session_range(df, 22, 2)
    assert np.isnan(r["high"].iloc[0])  # 00:00-01:00 belong to a window that started before the data
    assert not np.isnan(r["high"].iloc[25])


def test_time_rule_and_level_stop_and_daily_cap():
    n = 72
    closes = np.full(n, 100.0)
    lows = closes - 0.5
    closes[8:] = 105.0  # breakout above the 00-07 range after London open
    lows[10] = 98.0     # dips below the range low on bar 10 -> stop at the level
    df = make_bars(closes, start="2026-03-02", freq="1h", lows=lows, highs=np.maximum(closes, closes) + 0.5)
    s = Strategy.model_validate({
        "timeframe": "1h", "direction": "long",
        "indicators": [{"id": "asia", "type": "session_range", "params": {"start": 0, "end": 7}}],
        "entry_long": {"type": "all", "conditions": [
            {"type": "compare", "left": {"type": "price", "field": "close"}, "op": ">", "right": {"type": "indicator", "id": "asia", "field": "high"}},
            {"type": "compare", "left": {"type": "time", "field": "hour"}, "op": ">=", "right": {"type": "value", "value": 8}},
            {"type": "compare", "left": {"type": "time", "field": "hour"}, "op": "<", "right": {"type": "value", "value": 12}}]},
        "exit_long": {"type": "compare", "left": {"type": "time", "field": "hour"}, "op": ">=", "right": {"type": "value", "value": 20}},
        "stop_loss": {"type": "level", "long_level": "asia.low"},
        "max_entries_per_day": 1, "sizing": {"type": "fixed_qty", "value": 1}})
    sig = compute_signals(s, df)
    eng = Engine(inst(tick_size=0.01, qty_step=1, min_qty=1), s, ExecutionConfig(slippage_value=0))
    res = eng.run(ensure_exec_columns(df), sig, None)
    day1 = [t for t in res.trades if pd.Timestamp(t["entry_time"]).day == 2]
    assert len(day1) == 1                       # capped at one entry per day despite repeated signals
    t = day1[0]
    assert pd.Timestamp(t["entry_time"]) == pd.Timestamp("2026-03-02 09:00", tz="UTC")  # signal at the 08:00 bar's close
    assert t["initial_stop"] == 99.5            # range low (00-07 lows = 99.5)
    assert t["exit_reason"] == "stop_loss" and t["exit_price"] == 99.5
    assert res.counters["skipped_daily_limit"] > 0


def test_level_stop_validation():
    import pytest
    with pytest.raises(Exception):
        Strategy.model_validate({"timeframe": "1h", "direction": "long", "indicators": [],
                                 "entry_long": {"type": "compare", "left": {"type": "price", "field": "close"}, "op": ">", "right": {"type": "value", "value": 0}},
                                 "stop_loss": {"type": "level", "long_level": "nope.low"}})
