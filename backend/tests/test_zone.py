"""Zone recovery engine: legs, sequence sizing, take-profit, stop-out, hold, gaps, costs, parsing, end-to-end."""
import pytest

from backtester.data.base import ensure_exec_columns
from backtester.engine.engine import ExecutionConfig
from backtester.engine.zone import ZoneRecoveryEngine
from backtester.strategy.parser import parse_strategy
from backtester.strategy.schema import Strategy

from .conftest import make_bars
from .test_engine import inst


def zone(**kw):
    z = {"gap_points": 10, "take_profit_points": 10, "point_size": 1.0, "lot_sequence": [1, 2, 4], "units_per_lot": 1}
    z.update(kw)
    return Strategy.model_validate({"mode": "zone_recovery", "timeframe": "1h", "zone_recovery": z})


def bars(rows):
    o, h, l, c = zip(*rows)
    return ensure_exec_columns(make_bars(list(c), opens=list(o), highs=list(h), lows=list(l)))


I = inst(tick_size=1.0, qty_step=1, min_qty=1)
CFG = ExecutionConfig(slippage_value=0, fee_bps=0, initial_capital=10_000)


def test_three_legs_then_take_profit():
    b = bars([(100, 100, 100, 100),   # leg 1 long @100 (A=100, B=90)
              (100, 100, 89, 92),     # down bar: hits B=90 -> leg 2 short x2 @90
              (92, 101, 92, 101),     # up bar: hits A=100 -> leg 3 long x4 @100
              (101, 111, 101, 111),   # hits upper TP 110 -> close all
              (111, 111, 111, 111)])  # new cycle at open, closed at end of data
    res, rep = ZoneRecoveryEngine(I, zone(), CFG).run(b, None)
    c1 = rep["cycles"][0]
    assert c1["legs"] == 3 and c1["exit_reason"] == "cycle_take_profit" and c1["exit_price"] == 110
    # +10 (1 long 100->110) -40 (2 short 90->110) +40 (4 long 100->110) = +10
    assert c1["net_pnl"] == pytest.approx(10)
    legs = [t for t in res.trades if t["cycle"] == 1]
    assert [(t["direction"], t["qty"], t["entry_price"]) for t in legs] == [("long", 1, 100), ("short", 2, 90), ("long", 4, 100)]
    assert rep["cycles"][1]["exit_reason"] == "end_of_data"
    assert res.equity.iloc[-1] == pytest.approx(10_010)
    assert rep["legs_histogram"] == {"1": 1, "2": 0, "3": 1}


def test_stop_out_after_last_leg_and_hold_mode():
    rows = [(100, 100, 100, 100), (100, 100, 89, 92), (92, 101, 92, 101), (101, 111, 101, 111)]
    res, rep = ZoneRecoveryEngine(I, zone(lot_sequence=[1, 2], restart=False), CFG).run(bars(rows), None)
    c = rep["cycles"][0]
    # leg 3 would open at A=100: cycle closed there: 0 (long 100->100) - 20 (2 short 90->100)
    assert c["exit_reason"] == "max_legs_stop" and c["net_pnl"] == pytest.approx(-20)
    res2, rep2 = ZoneRecoveryEngine(I, zone(lot_sequence=[1, 2], after_max_legs="hold", restart=False), CFG).run(bars(rows), None)
    c2 = rep2["cycles"][0]
    # held until the upper TP 110: +10 - 40 = -30
    assert c2["exit_reason"] == "cycle_take_profit" and c2["net_pnl"] == pytest.approx(-30)


def test_lower_take_profit_and_gap_fill():
    rows = [(100, 100, 100, 100),
            (85, 86, 84, 85),   # gaps below B=90: short leg x2 fills at the open 85
            (85, 85, 79, 79)]   # lower TP = 80 -> close all at 80
    res, rep = ZoneRecoveryEngine(I, zone(restart=False), CFG).run(bars(rows), None)
    c = rep["cycles"][0]
    assert [t["entry_price"] for t in res.trades] == [100, 85]
    assert res.counters["gap_fills"] == 1
    # long 1: 100->80 = -20 ; short 2: 85->80 = +10  => -10
    assert c["exit_reason"] == "cycle_take_profit" and c["exit_price"] == 80 and c["net_pnl"] == pytest.approx(-10)


def test_costs_per_leg_and_price_level_start():
    cfg = ExecutionConfig(slippage_value=1, slippage_type="ticks", fee_bps=10, initial_capital=10_000)
    rows = [(120, 120, 120, 120), (120, 120, 99, 99), (99, 111, 99, 111)]
    s = zone(start="price_level", entry_level=100, restart=False)
    res, rep = ZoneRecoveryEngine(I, s, cfg).run(bars(rows), None)
    c = rep["cycles"][0]
    assert res.trades[0]["entry_time"].startswith("2024-01-01T01")  # started when price reached 100
    assert res.trades[0]["entry_price"] == 101  # stop-type entry pays 1 tick
    # TP is a limit fill at 110 (no slippage): gross 9; fees 10 bps on 101 and 110
    assert c["gross_pnl"] == pytest.approx(9) and c["fees"] == pytest.approx((101 + 110) * 0.001)


def test_lot_conversion_and_minimum():
    x = inst(tick_size=0.01, qty_step=0.001, min_qty=0.001, contract_multiplier=1)
    e = ZoneRecoveryEngine(x, zone(units_per_lot=100, lot_sequence=[0.01, 0.02, 1.28]), CFG)
    assert e.qtys == [1.0, 2.0, 128.0]
    with pytest.raises(ValueError, match="minimum order size"):
        ZoneRecoveryEngine(inst(min_qty=10, qty_step=1), zone(units_per_lot=1), CFG)


USER_TEXT = """* Buy when price reaches the initial entry level and no recovery cycle is active.
* Go short when an open long position moves against you by 200 points (the RecoveryGAP).
* Buy when an open short position moves back against you by 200 points (the RecoveryGAP).
* Exit long when price reaches the upper TakeProfit level (be my aim).
* Cover when price reaches the lower TakeProfit level (be my aim).
* Position size starts at 0.01 lots for trade 1, then scales sequentially to 0.02 lots, 0.04 lots, 0.08 lots, 0.16 lots, 0.32 lots, 0.64 lots, and 1.28 lots across alternating hedge trades.
* Recovery gap is 200 points between opposite legs.
* Take profit is be my aim.
* Timeframe is be my aim.
* Risk profile is high-risk, high-reward.
* Direction is long and short."""


def test_user_strategy_parses_and_runs_end_to_end():
    from backtester.data.service import DataRequest, install_dev_fixtures
    from backtester.engine.runner import BacktestRequest, run_backtest

    r = parse_strategy(USER_TEXT, "15m", None, None, "SA94 zone", 0.01)
    assert r.ok
    z = r.strategy["zone_recovery"]
    assert z["gap_points"] == 200 and z["lot_sequence"] == [0.01, 0.02, 0.04, 0.08, 0.16, 0.32, 0.64, 1.28]
    assert r.strategy["timeframe"] == "15m" and any("Take profit" in a for a in r.assumptions)
    install_dev_fixtures()
    s = dict(r.strategy, timeframe="1h")
    s["zone_recovery"] = dict(z, units_per_lot=1, point_size=0.01)
    run = run_backtest(BacktestRequest(
        data=DataRequest(instrument_id="DEV:SYNTH-PERP", source="dataset", dataset_id="dev-synth-perp-1h",
                         start="2024-01-01", end="2024-04-01"),
        strategy=s, execution={"fee_bps": 5}))
    assert run["zone"]["cycles"] and run["metrics"]["total_trades"] == len(run["zone"]["cycles"])
    assert any(w["code"] == "zone_recovery_risk" for w in run["warnings"])
    assert sum(c["net_pnl"] for c in run["zone"]["cycles"]) == pytest.approx(run["metrics"]["net_profit"], abs=1e-6)


def test_zone_parse_point_size_follows_instrument():
    text = "Buy when price reaches the initial entry level. Go short when an open long moves against you by 200 points (the RecoveryGAP). Position size 0.01 lots then 0.02, 0.04."
    s = parse_strategy(text, "15m", None, None, "z", 0.1).strategy
    assert s["mode"] == "zone_recovery"
    assert s["zone_recovery"]["point_size"] is None  # engine uses the selected instrument's tick
    s2 = parse_strategy(text + " 1 point = 0.01", "15m", None, None, "z", 0.1).strategy
    assert s2["zone_recovery"]["point_size"] == 0.01
