"""Metrics, data quality, CSV import and Binance client (mocked HTTP using the documented formats)."""
import json

import httpx
import numpy as np
import pandas as pd
import pytest

from backtester.data.base import DataUnavailable
from backtester.data.binance import BinanceClient, instrument_from_symbol
from backtester.data.csv_import import CsvImportError, read_bars_csv
from backtester.data.quality import check_bars
from backtester.engine.metrics import compute_metrics, max_dd_duration, trade_stats
from backtester.instruments import STATIC_FUTURES

from .conftest import make_bars
from .test_engine import inst


# ---------- metrics ----------
def T(net, d="long", gross=None, h=1.0):
    return {"net_pnl": net, "gross_pnl": gross if gross is not None else net, "fees": 0.0, "funding": 0.0,
            "slippage_cost": 0.0, "direction": d, "duration_hours": h, "bars_held": 1}


def test_trade_stats():
    st = trade_stats([T(100), T(-50), T(200), T(-50, "short")])
    assert st["total_trades"] == 4 and st["win_rate_pct"] == 50
    assert st["profit_factor"] == pytest.approx(3.0)
    assert st["expectancy"] == pytest.approx(50.0)
    assert st["avg_win"] == 150 and st["avg_loss"] == -50
    assert st["largest_win"] == 200 and st["largest_loss"] == -50


def test_drawdown_sharpe_and_long_short_split():
    idx = pd.date_range("2024-01-01", periods=6, freq="1D", tz="UTC")
    eq = pd.Series([100, 110, 99, 120, 108, 130], index=idx, dtype=float)
    m = compute_metrics(eq, [T(10), T(-5, "short")], eq, pd.Series(1.0, index=idx), 100.0, 365)
    assert m["max_drawdown"] == pytest.approx(-12.0)  # 120 -> 108
    assert m["max_drawdown_pct"] == pytest.approx(-10.0)  # 110 -> 99 and 120 -> 108 are both -10%
    # the starting capital is prepended as the day-0 value
    rets = pd.Series([100, 100, 110, 99, 120, 108, 130], dtype=float).pct_change().dropna()
    exp = rets.mean() / rets.std(ddof=1) * np.sqrt(365)
    assert m["sharpe_ratio"] == pytest.approx(exp)
    assert m["long"]["total_trades"] == 1 and m["short"]["net_pnl"] == -5
    assert m["total_return_pct"] == pytest.approx(30.0)


def test_drawdown_duration_unrecovered():
    idx = pd.date_range("2024-01-01", periods=5, freq="1D", tz="UTC")
    d, s, e = max_dd_duration(pd.Series([1, 2, 1.5, 1.8, 1.9], index=idx))
    assert d == pytest.approx(3.0) and s.startswith("2024-01-02")


# ---------- data quality ----------
def test_quality_flags_duplicates_gaps_outliers_invalid():
    rng = np.random.default_rng(1)
    closes = 100 * np.exp(np.cumsum(rng.normal(0, 0.001, 400)))
    df = make_bars(closes)
    df.iloc[200, df.columns.get_loc("close")] *= 1.5  # outlier
    df.iloc[200, df.columns.get_loc("high")] = df.iloc[200]["close"]
    dup = df.iloc[[10]].copy()
    dup["close"] += 1
    dup["high"] = dup[["open", "close", "high"]].max(axis=1)
    df = pd.concat([df, dup])
    df = df.drop(df.index[50:55])  # gap
    bad = df.index[100]
    df.loc[bad, "high"] = df.loc[bad, "low"] - 1  # invalid OHLC
    out, warns = check_bars(df, "1h", inst())
    codes = {w.code for w in warns}
    assert {"duplicate_timestamps", "missing_bars", "outliers", "invalid_ohlc", "unsorted"} <= codes
    assert not out.index.duplicated().any() and bad not in out.index


def test_session_gaps_not_flagged_for_cme():
    gc = next(i for i in STATIC_FUTURES if i.symbol == "GC")
    # hourly bars Fri 2024-01-05 to Mon 2024-01-08 in ET session; weekend + daily break should be expected
    idx = pd.date_range("2024-01-04 23:00", "2024-01-09 21:00", freq="1h", tz="UTC")
    et = idx.tz_convert("America/New_York")
    keep = []
    for t in et:
        wd, h = t.weekday(), t.hour
        closed = wd == 5 or (wd == 4 and h >= 17) or (wd == 6 and h < 18) or h == 17
        keep.append(not closed)
    df = make_bars(np.full(int(sum(keep)), 2000.0))
    df.index = idx[np.array(keep)]
    _, warns = check_bars(df, "1h", gc)
    assert "missing_bars" not in {w.code for w in warns}


def test_insufficient_history_error():
    _, warns = check_bars(make_bars([1.0]), "1h", inst())
    assert any(w.severity == "error" for w in warns)


# ---------- CSV import ----------
def test_csv_import_timezone_and_close_convention():
    csv = b"Date,Time,Open,High,Low,Close,Volume\n2024-01-02,09:00,1,2,0.5,1.5,10\n2024-01-02,10:00,1.5,2,1,1.8,12\n"
    df, tf, _ = read_bars_csv(csv, "America/New_York", "close", None)
    assert tf == "1h"
    # 09:00 ET bar CLOSE -> 08:00 ET open -> 13:00 UTC
    assert df.index[0] == pd.Timestamp("2024-01-02 13:00", tz="UTC")


def test_csv_epoch_ms_and_errors():
    csv = b"open_time,open,high,low,close\n1704067200000,1,1,1,1\n1704070800000,1,1,1,1\n"
    df, tf, _ = read_bars_csv(csv)
    assert df.index[0] == pd.Timestamp("2024-01-01", tz="UTC") and tf == "1h"
    with pytest.raises(CsvImportError, match="Missing required"):
        read_bars_csv(b"time,open,high\n2024-01-01,1,2\n")


# ---------- Binance client (mocked transport, documented response formats) ----------
def kline(t_ms, o, h, l, c):
    return [t_ms, str(o), str(h), str(l), str(c), "10", t_ms + 3_599_999, "0", 5, "0", "0", "0"]


def test_binance_klines_pagination_funding_and_451():
    start = pd.Timestamp("2024-01-01", tz="UTC")
    base = int(start.timestamp() * 1000)
    calls = []

    def handler(req: httpx.Request):
        calls.append(req)
        p = dict(req.url.params)
        if req.url.path.endswith("/klines"):
            st = int(p["startTime"])
            n = 0 if st >= base + 3000 * 3_600_000 else 1500
            n = min(n, (base + 3000 * 3_600_000 - st) // 3_600_000)
            data = [kline(st + k * 3_600_000, 1, 2, 0.5, 1.5) for k in range(n)]
            return httpx.Response(200, json=data)
        if req.url.path.endswith("/fundingRate"):
            return httpx.Response(200, json=[{"symbol": "BTCUSDT", "fundingTime": base + 8 * 3_600_000,
                                              "fundingRate": "0.00010000", "markPrice": "42000.0"}])
        return httpx.Response(404)

    c = BinanceClient(httpx.Client(transport=httpx.MockTransport(handler)), sleep=lambda s: None)
    df = c.klines("usdm", "BTCUSDT", "1h", start, start + pd.Timedelta(hours=3000))
    assert len(df) == 3000 and df.index[0] == start and df.index.is_monotonic_increasing
    assert calls[0].url.path == "/fapi/v1/klines" and calls[0].url.params["limit"] == "1500"
    f = c.funding("usdm", "BTCUSDT", start, start + pd.Timedelta(days=1))
    assert f["rate"].iloc[0] == pytest.approx(0.0001) and f["mark_price"].iloc[0] == 42000

    blocked = BinanceClient(httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(451, json={}))),
                            sleep=lambda s: None)
    with pytest.raises(DataUnavailable, match="451"):
        blocked.exchange_info("usdm")


def test_binance_coinm_window_limit():
    seen = []

    def handler(req):
        p = dict(req.url.params)
        seen.append((int(p["startTime"]), int(p["endTime"])))
        return httpx.Response(200, json=[])

    c = BinanceClient(httpx.Client(transport=httpx.MockTransport(handler)), sleep=lambda s: None)
    start = pd.Timestamp("2023-01-01", tz="UTC")
    c.klines("coinm", "BTCUSD_PERP", "1d", start, start + pd.Timedelta(days=500))
    assert all(e - s <= 200 * 86_400_000 for s, e in seen) and len(seen) >= 3


def test_exchange_info_labelling_gold_and_inverse():
    usdm_gold = {"symbol": "XAUUSDT", "pair": "XAUUSDT", "contractType": "TRADIFI_PERPETUAL", "status": "TRADING",
                 "baseAsset": "XAU", "quoteAsset": "USDT", "marginAsset": "USDT", "onboardDate": 1767571200000,
                 "deliveryDate": 4133404800000, "underlyingType": "COMMODITY",
                 "filters": [{"filterType": "PRICE_FILTER", "tickSize": "0.01"},
                             {"filterType": "MARKET_LOT_SIZE", "minQty": "0.001", "stepSize": "0.001"},
                             {"filterType": "MIN_NOTIONAL", "notional": "5"}]}
    i = instrument_from_symbol(usdm_gold, "usdm")
    assert i.instrument_type == "perpetual" and i.has_funding and "gold" in i.groups
    assert i.min_qty == 0.001 and i.min_notional == 5 and i.quote_currency == "USDT"
    assert any("stablecoin" in n for n in i.notes)
    paxg = dict(usdm_gold, symbol="PAXGUSDT", baseAsset="PAXG", contractType="PERPETUAL")
    assert any("token" in n for n in instrument_from_symbol(paxg, "usdm").notes)
    coin = {"symbol": "BTCUSD_PERP", "contractType": "PERPETUAL", "status": "TRADING", "baseAsset": "BTC",
            "quoteAsset": "USD", "marginAsset": "BTC", "contractSize": 100, "onboardDate": 1597042800000,
            "filters": [{"filterType": "PRICE_FILTER", "tickSize": "0.1"}, {"filterType": "LOT_SIZE", "minQty": "1", "stepSize": "1"}]}
    ci = instrument_from_symbol(coin, "coinm")
    assert ci.is_inverse and ci.contract_multiplier == 100 and ci.settlement_currency == "BTC"


def test_binance_unreachable_fails_fast_and_is_reported():
    def boom(req):
        raise httpx.ConnectError("blocked", request=req)

    slept = []
    c = BinanceClient(httpx.Client(transport=httpx.MockTransport(boom)), sleep=slept.append)
    with pytest.raises(DataUnavailable, match="Could not reach Binance"):
        c.exchange_info("usdm")
    assert len(slept) == 1
