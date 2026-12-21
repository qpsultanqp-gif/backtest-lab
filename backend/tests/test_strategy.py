"""Strategy parsing, validation, indicators and look-ahead safety."""
import numpy as np
import pandas as pd
import pytest
from pydantic import ValidationError

from backtester.strategy.evaluator import compute_signals
from backtester.strategy.indicators import compute_indicator, ema, rsi, sma
from backtester.strategy.parser import SAMPLE_STRATEGY_TEXT, parse_strategy
from backtester.strategy.schema import IndicatorSpec, Strategy, resolve_parameters

from .conftest import make_bars


# ---------- parser ----------
def test_sample_strategy_parses_fully():
    r = parse_strategy(SAMPLE_STRATEGY_TEXT, "1h")
    assert r.ok, (r.errors, r.questions)
    s = Strategy.model_validate(r.strategy)
    assert s.direction == "long"
    assert s.entry_long.type == "all"
    assert s.stop_loss.type == "atr" and s.stop_loss.value == 2
    assert s.take_profit.type == "r_multiple" and s.take_profit.value == 3
    assert s.sizing.type == "risk_percent" and s.sizing.value == 1
    assert {i.id for i in s.indicators} == {"ema_20", "ema_50", "rsi_14"}


def test_parser_timeframe_breakout_and_htf():
    r = parse_strategy("On the 4h chart, go long when close breaks above the 20-bar high and price is above the "
                       "200-day SMA. Exit after 30 bars. Stop loss 1.5%. Take profit 2:1. 2 contracts.", "1h")
    assert r.ok
    s = Strategy.model_validate(r.strategy)
    assert s.timeframe == "4h"
    hh = next(i for i in s.indicators if i.type == "highest")
    assert hh.source == "high"
    # breakout compares against PRIOR bars (offset 1), never including the current bar
    comp = s.entry_long.conditions[0]
    assert comp.right.offset == 1
    sma = next(i for i in s.indicators if i.type == "sma")
    assert sma.timeframe == "1d"
    assert s.max_bars_in_trade == 30 and s.take_profit.type == "r_multiple" and s.sizing.value == 2


def test_ambiguous_sell_asks_question_and_resolution_applies():
    text = "Buy when RSI below 30. Go short when RSI above 70. Sell when RSI crosses above 50."
    r = parse_strategy(text, "1h")
    assert not r.ok
    q = [q for q in r.questions if q.id.startswith("sell_")]
    assert q and {o.id for o in q[0].options} == {"exit_long", "entry_short"}
    r2 = parse_strategy(text + " stop loss 2%", "1h", resolutions={q[0].id: "exit_long"})
    assert r2.ok, (r2.errors, r2.questions)


def test_unitless_stop_and_fast_slow_are_clarified():
    r = parse_strategy("Buy when the fast EMA crosses above the slow EMA. stop loss 2", "1h")
    ids = {q.id for q in r.questions}
    assert {"ma_periods", "stop_unit"} <= ids and not r.ok
    r2 = parse_strategy("Buy when the fast EMA crosses above the slow EMA. stop loss 2", "1h",
                        resolutions={"ma_periods": "20_50", "stop_unit": "percent"})
    assert r2.ok
    assert {k: v for k, v in r2.strategy["stop_loss"].items() if v is not None} == {"type": "percent", "value": 2.0, "atr_period": 14}


def test_unknown_condition_blocks_with_question():
    r = parse_strategy("buy when the trend is strong", "1h")
    assert not r.ok and any("couldn't interpret" in q.text for q in r.questions)


def test_missing_exit_is_asked():
    r = parse_strategy("Buy when price crosses above the 50 EMA.", "1h")
    q = next(q for q in r.questions if q.id == "noexit_long")
    assert "flip" in {o.id for o in q.options}
    r2 = parse_strategy("Buy when price crosses above the 50 EMA.", "1h", resolutions={"noexit_long": "flip"})
    assert r2.ok and r2.strategy["exit_long"]["op"] == "crosses_below"


def test_assumptions_are_reported():
    r = parse_strategy("Buy when RSI is oversold. Sell when RSI crosses above 50.", "1h")
    assert r.ok
    joined = " ".join(r.assumptions)
    assert "RSI period not stated" in joined and "oversold" in joined


# ---------- validation (safe representation) ----------
def base_strategy(**over):
    d = {"timeframe": "1h", "direction": "long",
         "indicators": [{"id": "f", "type": "sma", "params": {"period": 3}}],
         "entry_long": {"type": "compare", "left": {"type": "price", "field": "close"}, "op": ">",
                        "right": {"type": "indicator", "id": "f"}},
         "exit_long": {"type": "compare", "left": {"type": "price", "field": "close"}, "op": "<",
                       "right": {"type": "indicator", "id": "f"}}}
    d.update(over)
    return d


def test_negative_offset_rejected():
    d = base_strategy()
    d["entry_long"]["right"]["offset"] = -1
    with pytest.raises(ValidationError):
        Strategy.model_validate(d)


def test_unknown_indicator_and_bad_params_rejected():
    d = base_strategy()
    d["entry_long"]["right"]["id"] = "nope"
    with pytest.raises(ValidationError, match="unknown indicator"):
        Strategy.model_validate(d)
    with pytest.raises(ValidationError):
        Strategy.model_validate(base_strategy(indicators=[{"id": "f", "type": "sma", "params": {"period": 0}}]))
    with pytest.raises(ValidationError):
        Strategy.model_validate(base_strategy(indicators=[{"id": "f", "type": "sma", "params": {"period": "__import__('os')"}}]))
    with pytest.raises(ValidationError):  # arbitrary indicator types are not allowed
        Strategy.model_validate(base_strategy(indicators=[{"id": "f", "type": "eval", "params": {}}]))


def test_no_exit_and_risk_without_stop_rejected():
    d = base_strategy()
    d.pop("exit_long")
    with pytest.raises(ValidationError, match="no exit"):
        Strategy.model_validate(d)
    with pytest.raises(ValidationError, match="needs a stop"):
        Strategy.model_validate(base_strategy(sizing={"type": "risk_percent", "value": 1}))


def test_parameters_resolve():
    d = base_strategy(parameters={"n": 5.0}, indicators=[{"id": "f", "type": "sma", "params": {"period": "$n"}}])
    s = Strategy.model_validate(d)
    r = resolve_parameters(s, {"n": 7})
    assert r.indicators[0].params["period"] == 7
    with pytest.raises(ValueError):
        resolve_parameters(s, {"zzz": 1})


# ---------- indicators ----------
def test_sma_ema_rsi_values():
    s = pd.Series([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], dtype=float)
    assert sma(s, 3).iloc[2] == pytest.approx(2.0)
    e = ema(s, 3)
    assert np.isnan(e.iloc[1]) and e.iloc[2] == pytest.approx(2.0) and e.iloc[3] == pytest.approx(3.0)
    up = pd.Series(np.arange(30, dtype=float))
    assert rsi(up, 14).iloc[-1] == pytest.approx(100.0)
    # Wilder RSI reference value (textbook example, 14 periods)
    closes = pd.Series([44.34, 44.09, 44.15, 43.61, 44.33, 44.83, 45.10, 45.42, 45.84, 46.08, 45.89, 46.03, 45.61,
                        46.28, 46.28, 46.00, 46.03, 46.41, 46.22, 45.64])
    assert rsi(closes, 14).iloc[14] == pytest.approx(70.46, abs=0.05)


def test_indicators_are_causal():
    df = make_bars(np.linspace(100, 200, 300) + np.sin(np.arange(300)) * 5)
    s = Strategy.model_validate(base_strategy(indicators=[
        {"id": "f", "type": "ema", "params": {"period": 10}},
        {"id": "m", "type": "macd"},
        {"id": "b", "type": "bbands"}]))
    full = compute_signals(s, df)
    cut = 200
    part = compute_signals(s, df.iloc[:cut])
    for k in full.indicators:
        a = full.indicators[k].iloc[:cut].to_numpy()
        b = part.indicators[k].to_numpy()
        np.testing.assert_allclose(a, b, equal_nan=True, err_msg=k)
    np.testing.assert_array_equal(full.entry_long[:cut], part.entry_long)


def test_higher_timeframe_uses_only_completed_bars():
    closes = np.arange(1, 49, dtype=float)  # 48 hourly bars
    df = make_bars(closes, start="2024-01-01 00:00")
    spec = IndicatorSpec(id="h", type="sma", params={"period": 1}, timeframe="4h")
    v = compute_indicator(df, spec, "1h")[None]
    # the 4h bar 00:00-04:00 closes at 04:00, so its close (bar 03:00 close = 4) is first usable on the bar
    # that closes at 04:00, i.e. the 03:00 bar - never earlier
    assert np.isnan(v.iloc[2])
    assert v.iloc[3] == 4.0
    assert v.iloc[6] == 4.0  # still the completed 00-04 bar while 04-08 is forming
    assert v.iloc[7] == 8.0
