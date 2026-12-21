"""Order timing, stops, fees, slippage, funding, inverse contracts and rolls."""
import numpy as np
import pandas as pd
import pytest

from backtester.data.base import ensure_exec_columns
from backtester.data.rolls import build_rolled_series
from backtester.engine.engine import Engine, ExecutionConfig
from backtester.instruments import Instrument, estimated_last_trade_date
from backtester.strategy.evaluator import SignalSet
from backtester.strategy.schema import Strategy

from .conftest import make_bars


def inst(**kw):
    d = dict(id="T:X", symbol="X", name="x", exchange="t", venue="dev", instrument_type="perpetual",
             underlying="x", quote_currency="USD", settlement_currency="USD", contract_multiplier=1.0,
             tick_size=0.5, qty_step=1, min_qty=1, trading_hours="24/7", has_funding=False)
    d.update(kw)
    return Instrument(**d)


def strat(**kw):
    d = {"timeframe": "1h", "direction": "long", "indicators": [],
         "entry_long": {"type": "compare", "left": {"type": "price", "field": "close"}, "op": ">", "right": {"type": "value", "value": 0}},
         "exit_long": {"type": "compare", "left": {"type": "price", "field": "close"}, "op": "<", "right": {"type": "value", "value": 0}},
         "sizing": {"type": "fixed_qty", "value": 1}}
    d.update(kw)
    return Strategy.model_validate(d)


def sigs(n, el=(), xl=(), es=(), xs=()):
    def arr(ix):
        a = np.zeros(n, dtype=bool)
        a[list(ix)] = True
        return a
    return SignalSet(arr(el), arr(xl), arr(es), arr(xs), {})


def run(df, s, sig, cfg=None, instrument=None, funding=None):
    return Engine(instrument or inst(), s, cfg or ExecutionConfig(slippage_value=0)).run(ensure_exec_columns(df), sig, funding)


# ---------- order timing ----------
def test_signal_fills_next_bar_open_not_same_bar():
    df = make_bars([100, 101, 102, 103, 104, 105], opens=[100, 100.5, 101.5, 102.5, 103.5, 104.5])
    r = run(df, strat(), sigs(6, el=[1], xl=[3]))
    t = r.trades[0]
    assert t["entry_time"] == df.index[2].isoformat() and t["entry_price"] == 101.5
    assert t["exit_time"] == df.index[4].isoformat() and t["exit_price"] == 103.5
    assert t["gross_pnl"] == pytest.approx(2.0)


def test_next_close_fill_rule():
    df = make_bars([100, 101, 102, 103, 104, 105])
    r = run(df, strat(), sigs(6, el=[1], xl=[3]), ExecutionConfig(fill_rule="next_close", slippage_value=0))
    t = r.trades[0]
    assert t["entry_price"] == 102 and t["exit_price"] == 104


def test_signal_on_last_bar_never_fills_and_open_position_closes_at_end():
    df = make_bars([100, 101, 102, 103])
    r = run(df, strat(), sigs(4, el=[3]))
    assert r.trades == []
    r2 = run(df, strat(), sigs(4, el=[0]))
    assert r2.trades[0]["exit_reason"] == "end_of_data" and r2.trades[0]["exit_price"] == 103


# ---------- stops & targets ----------
def test_stop_fill_and_gap_through_stop():
    s = strat(stop_loss={"type": "points", "value": 5}, exit_long=None)
    # entry at open of bar 1 = 100; stop 95; bar 2 low 94 -> stop at 95
    df = make_bars([100, 99, 96, 97], opens=[100, 100, 98, 96], lows=[99, 98, 94, 95], highs=[101, 101, 99, 98])
    r = run(df, s, sigs(4, el=[0]))
    assert r.trades[0]["exit_reason"] == "stop_loss" and r.trades[0]["exit_price"] == 95
    # gap: bar 2 opens at 90, below the stop -> fill at the open (worse)
    df2 = make_bars([100, 99, 91, 92], opens=[100, 100, 90, 91], lows=[99, 98, 89, 90], highs=[101, 101, 92, 93])
    r2 = run(df2, s, sigs(4, el=[0]))
    assert r2.trades[0]["exit_price"] == 90 and r2.counters["gap_fills"] == 1


def test_stop_first_when_both_touched_same_bar():
    s = strat(stop_loss={"type": "points", "value": 5}, take_profit={"type": "points", "value": 5}, exit_long=None)
    df = make_bars([100, 100, 100], opens=[100, 100, 100], highs=[100, 100, 106], lows=[100, 100, 94])
    r = run(df, s, sigs(3, el=[0]))
    assert r.trades[0]["exit_reason"] == "stop_loss"
    r2 = run(df, s, sigs(3, el=[0]), ExecutionConfig(intrabar_priority="target_first", slippage_value=0))
    assert r2.trades[0]["exit_reason"] == "take_profit" and r2.trades[0]["exit_price"] == 105


def test_short_trade_pnl_and_target():
    s = strat(direction="short", entry_long=None, exit_long=None,
              entry_short={"type": "compare", "left": {"type": "price", "field": "close"}, "op": ">", "right": {"type": "value", "value": 0}},
              take_profit={"type": "percent", "value": 10})
    df = make_bars([100, 100, 95, 85], opens=[100, 100, 99, 94], lows=[99, 99, 94, 85], highs=[101, 101, 100, 95])
    r = run(df, s, sigs(4, es=[0]))
    t = r.trades[0]
    assert t["direction"] == "short" and t["exit_reason"] == "take_profit" and t["exit_price"] == 90
    assert t["gross_pnl"] == pytest.approx(10)


def test_trailing_stop_uses_completed_bars_only():
    s = strat(trailing_stop={"type": "percent", "value": 10}, exit_long=None)
    df = make_bars([100, 110, 120, 107], opens=[100, 100, 110, 119], highs=[100, 111, 121, 119], lows=[100, 99, 109, 106])
    r = run(df, s, sigs(4, el=[0]))
    # after bar 2 the high-water mark is 121 -> trail 108.9; bar 3 low 106 hits it
    assert r.trades[0]["exit_reason"] == "trailing_stop"
    assert r.trades[0]["exit_price"] == pytest.approx(108.9)


def test_time_exit():
    df = make_bars(np.full(10, 100.0))
    r = run(df, strat(max_bars_in_trade=3, exit_long=None), sigs(10, el=[0]))
    assert r.trades[0]["exit_reason"] == "time_exit" and r.trades[0]["bars_held"] == 3


# ---------- costs ----------
def test_commission_fee_bps_and_slippage_ticks():
    df = make_bars([100, 100, 100, 100], opens=[100, 100, 100, 100])
    cfg = ExecutionConfig(commission_per_contract=2.0, fee_bps=10, slippage_type="ticks", slippage_value=2)
    r = run(df, strat(sizing={"type": "fixed_qty", "value": 3}), sigs(4, el=[0], xl=[1]), cfg,
            inst(contract_multiplier=10, tick_size=0.25))
    t = r.trades[0]
    assert t["entry_price"] == 100.5 and t["exit_price"] == 99.5  # 2 ticks against each side
    assert t["gross_pnl"] == pytest.approx(-1.0 * 3 * 10)
    fees = 3 * 2.0 * 2 + (100.5 * 30 + 99.5 * 30) * 0.001
    assert t["fees"] == pytest.approx(fees)
    assert t["net_pnl"] == pytest.approx(-30 - fees)
    assert r.equity.iloc[-1] == pytest.approx(100_000 - 30 - fees)


def test_spread_half_per_side_bps():
    df = make_bars([100, 100, 100], opens=[100, 100, 100])
    cfg = ExecutionConfig(slippage_value=0, spread_type="bps", spread_value=20)
    r = run(df, strat(), sigs(3, el=[0], xl=[1]), cfg, inst(qty_step=None, min_qty=None))
    assert r.trades[0]["entry_price"] == pytest.approx(100.1)
    assert r.trades[0]["exit_price"] == pytest.approx(99.9)


def test_take_profit_fills_without_slippage():
    s = strat(take_profit={"type": "points", "value": 2}, exit_long=None)
    df = make_bars([100, 101, 103], opens=[100, 100, 101], highs=[100, 101, 103])
    r = run(df, s, sigs(3, el=[0]), ExecutionConfig(slippage_value=1))
    assert r.trades[0]["entry_price"] == 100.5 and r.trades[0]["exit_price"] == 102.5


# ---------- sizing ----------
def test_risk_percent_sizing_uses_signal_bar_info_and_rounds():
    s = strat(stop_loss={"type": "points", "value": 10}, sizing={"type": "risk_percent", "value": 1, "max_leverage": 100}, exit_long=None)
    df = make_bars([100, 100, 100], opens=[100, 100, 100])
    r = run(df, s, sigs(3, el=[0]), instrument=inst(contract_multiplier=20))
    # risk 1000 / (10 points * 20) = 5 contracts
    assert r.trades[0]["qty"] == 5


def test_min_qty_skips_trade():
    s = strat(sizing={"type": "fixed_notional", "value": 50})
    df = make_bars([100, 100, 100])
    r = run(df, s, sigs(3, el=[0], xl=[1]))
    assert r.trades == [] and r.counters["skipped_min_qty"] == 1


# ---------- funding ----------
def funding_df(times, rates, marks=None):
    return pd.DataFrame({"rate": rates, "mark_price": marks if marks is not None else [np.nan] * len(rates)},
                        index=pd.DatetimeIndex(pd.to_datetime(times, utc=True)))


def test_funding_long_pays_short_receives_and_only_while_held():
    df = make_bars(np.full(6, 100.0), start="2024-01-01 06:00")
    i = inst(has_funding=True, qty_step=None, min_qty=None)
    f = funding_df(["2024-01-01 08:00", "2024-01-01 16:00"], [0.001, 0.001])
    # entry at 07:00 open, exit at 10:00 open: holds through the 08:00 funding only
    r = run(df, strat(sizing={"type": "fixed_qty", "value": 2}), sigs(6, el=[0], xl=[3]), instrument=i, funding=f)
    assert r.trades[0]["funding"] == pytest.approx(-0.2)
    s = strat(direction="short", entry_long=None, exit_long=None, sizing={"type": "fixed_qty", "value": 2},
              entry_short={"type": "compare", "left": {"type": "price", "field": "close"}, "op": ">", "right": {"type": "value", "value": 0}},
              exit_short={"type": "compare", "left": {"type": "price", "field": "close"}, "op": "<", "right": {"type": "value", "value": 0}})
    r2 = run(df, s, sigs(6, es=[0], xs=[3]), instrument=i, funding=f)
    assert r2.trades[0]["funding"] == pytest.approx(0.2)


def test_position_opened_at_funding_timestamp_is_not_charged():
    df = make_bars(np.full(4, 100.0), start="2024-01-01 07:00")
    i = inst(has_funding=True)
    f = funding_df(["2024-01-01 08:00"], [0.01], marks=[100.0])
    r = run(df, strat(), sigs(4, el=[0], xl=[2]), instrument=i, funding=f)  # fills at 08:00 open
    assert r.trades[0]["funding"] == 0.0
    r2 = run(df, strat(), sigs(4, el=[0], xl=[2]), ExecutionConfig(include_funding=False, slippage_value=0), i, f)
    assert r2.funding_total == 0.0


def test_inverse_contract_pnl_in_coin():
    i = inst(contract_multiplier=100, is_inverse=True, settlement_currency="BTC", qty_step=1, min_qty=1)
    df = make_bars([20000, 20000, 25000, 25000], opens=[20000, 20000, 25000, 25000])
    r = Engine(i, strat(sizing={"type": "fixed_qty", "value": 10}), ExecutionConfig(slippage_value=0, initial_capital=1.0)).run(
        ensure_exec_columns(df), sigs(4, el=[0], xl=[1]), None)
    # 10 contracts * $100 * (1/20000 - 1/25000) = 0.01 BTC
    assert r.trades[0]["gross_pnl"] == pytest.approx(0.01)


# ---------- rolls ----------
def contract_frame():
    rows = []
    idx_a = pd.date_range("2024-03-01", "2024-03-15 20:00", freq="4h", tz="UTC")
    idx_b = pd.date_range("2024-03-01", "2024-03-29", freq="4h", tz="UTC")
    for c, idx, px in (("XH24", idx_a, 100.0), ("XM24", idx_b, 110.0)):
        df = make_bars(np.full(len(idx), px), start=idx[0], freq="4h")
        df.index = idx
        df["contract"] = c
        rows.append(df)
    return pd.concat(rows).sort_index()


def test_roll_schedule_and_back_adjustment():
    i = inst(instrument_type="expiring_future", expiry_rule="third_friday", venue="cme")
    rolled, info, warns = build_rolled_series(contract_frame(), i, "calendar", 2, "additive")
    assert estimated_last_trade_date("third_friday", 2024, 3).isoformat() == "2024-03-15"
    ev = info.events[0]
    assert (ev.from_contract, ev.to_contract) == ("XH24", "XM24") and ev.adjustment == pytest.approx(10)
    switch = pd.Timestamp("2024-03-13", tz="UTC")  # 2 business days before 15 Mar
    assert (rolled.loc[rolled.index < switch, "contract"] == "XH24").all()
    assert (rolled.loc[rolled.index >= switch, "contract"] == "XM24").all()
    # signals see a continuous series; fills see the real contract prices
    assert rolled["close"].nunique() == 1 and rolled["close"].iloc[0] == 110
    assert rolled.loc[rolled.index < switch, "x_close"].iloc[0] == 100


def test_position_is_rolled_with_costs_and_pnl_preserved():
    i = inst(instrument_type="expiring_future", expiry_rule="third_friday", venue="cme", contract_multiplier=10, tick_size=0.5)
    rolled, info, _ = build_rolled_series(contract_frame(), i, "calendar", 2, "additive")
    n = len(rolled)
    cfg = ExecutionConfig(commission_per_contract=1.0, slippage_value=0)
    r = Engine(i, strat(), cfg).run(rolled, sigs(n, el=[0]), None)
    t = r.trades[0]
    assert t["rolls"] == 1 and t["contracts"] == "XH24,XM24"
    # flat prices in each contract: no P&L from the roll gap itself, only commissions (entry, roll out, roll in, exit)
    assert t["gross_pnl"] == pytest.approx(0.0)
    assert t["fees"] == pytest.approx(4.0)
    assert r.counters["rolls"] == 1


def test_roll_without_overlap_reports_error():
    df = contract_frame()
    df = df[~((df["contract"] == "XM24") & (df.index < pd.Timestamp("2024-03-14", tz="UTC")))]
    i = inst(instrument_type="expiring_future", expiry_rule="third_friday", venue="cme")
    _, _, warns = build_rolled_series(df, i, "calendar", 2, "additive")
    assert any(w.code == "roll_no_overlap" for w in warns)
