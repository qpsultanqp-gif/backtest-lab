"""Settings, live data, stock provider, AI assistant (all HTTP mocked using documented formats), insights, examples."""
import json

import httpx
import pandas as pd
import pytest

from backtester import ai, insights, live, settings_store
from backtester.data.base import DataUnavailable
from backtester.data.stocks import TwelveDataProvider, make_stock_instrument
from backtester.strategy.examples import EXAMPLES
from backtester.strategy.parser import parse_strategy
from backtester.strategy.schema import Strategy


@pytest.fixture(autouse=True)
def clean_settings(monkeypatch):
    for env in settings_store.KEY_FIELDS.values():
        monkeypatch.delenv(env, raising=False)
    p = settings_store._path()
    if p.exists():
        p.unlink()
    live.set_client(None)
    ai.set_client(None)
    yield
    if p.exists():
        p.unlink()
    live.set_client(None)
    ai.set_client(None)


def mock(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_settings_keys_masked_and_persisted(monkeypatch):
    settings_store.save({"twelvedata_api_key": "abcd1234efgh", "watchlist_stocks": ["aapl", " msft "]})
    v = settings_store.public_view()
    assert v["twelvedata_api_key"] == {"set": True, "hint": "…efgh", "from_env": False}
    assert "abcd1234efgh" not in json.dumps(v)
    assert v["watchlist_stocks"] == ["AAPL", "MSFT"]
    settings_store.save({"twelvedata_api_key": None})  # None = unchanged
    assert settings_store.load().twelvedata_api_key == "abcd1234efgh"
    monkeypatch.setenv("BT_FINNHUB_API_KEY", "envkey123456")
    assert settings_store.public_view()["finnhub_api_key"]["from_env"] is True


RSS = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>Fed</title>
<item><title>Federal Reserve issues FOMC statement</title><link>https://www.federalreserve.gov/x.htm</link>
<description>&lt;p&gt;The Committee decided...&lt;/p&gt;</description><pubDate>Wed, 16 Dec 2026 19:00:00 GMT</pubDate></item>
</channel></rss>"""
ATOM = b"""<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><entry><title>ECB press release</title>
<link href="https://www.ecb.europa.eu/p.html"/><updated>2026-12-18T13:15:00Z</updated><summary>Monetary policy decisions</summary></entry></feed>"""


def test_parse_feeds_rss_atom_and_refuse_entities():
    a = live.parse_feed(RSS, "Fed")
    assert a[0]["title"].startswith("Federal Reserve") and a[0]["summary"] == "The Committee decided..."
    assert a[0]["time"].startswith("2026-12-16T19:00")
    b = live.parse_feed(ATOM, "ECB")
    assert b[0]["url"] == "https://www.ecb.europa.eu/p.html" and b[0]["time"].startswith("2026-12-18")
    with pytest.raises(ValueError):
        live.parse_feed(b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><rss/>', "bad")


def test_news_aggregates_official_and_finnhub():
    settings_store.save({"finnhub_api_key": "fhkey1234567", "news_feeds": [{"name": "Fed", "url": "https://fed.test/rss"}]})

    def h(req):
        if req.url.host == "fed.test":
            return httpx.Response(200, content=RSS)
        if req.url.path == "/api/v1/news":
            assert req.url.params["token"] == "fhkey1234567" and req.url.params["category"] == "general"
            return httpx.Response(200, json=[{"category": "top news", "datetime": 1797000000, "headline": "Stocks rally",
                                              "id": 1, "image": "", "related": "", "source": "Reuters", "summary": "s",
                                              "url": "https://example.com/a"}])
        return httpx.Response(404)

    live.set_client(mock(h))
    n = live.news()
    assert {x["kind"] for x in n["items"]} == {"official", "market"}
    assert all(s["ok"] for s in n["sources"])


def test_news_without_key_reports_needs_key_and_feed_errors():
    settings_store.save({"news_feeds": [{"name": "Down", "url": "https://down.test/rss"}, {"name": "Plain", "url": "http://x.test"}]})
    live.set_client(mock(lambda r: httpx.Response(503)))
    n = live.news()
    st = {s["source"]: s for s in n["sources"]}
    assert st["Down"]["ok"] is False and "https" in st["Plain"]["error"] and st["Finnhub market news"]["needs_key"]


def test_crypto_and_stock_quotes(monkeypatch):
    from backtester.config import get_settings
    monkeypatch.setattr(get_settings(), "binance_enabled", True)

    def h(req):
        if req.url.path == "/fapi/v1/ticker/24hr":
            return httpx.Response(200, json=[{"symbol": "BTCUSDT", "lastPrice": "90000.5", "priceChangePercent": "-1.25",
                                              "highPrice": "91000", "lowPrice": "89000", "quoteVolume": "1e9"}])
        if req.url.host == "api.twelvedata.com" and req.url.path == "/quote":
            return httpx.Response(200, json={
                "AAPL": {"symbol": "AAPL", "name": "Apple Inc", "exchange": "NASDAQ", "currency": "USD", "datetime": "2026-12-18",
                         "open": "1", "high": "2", "low": "0.5", "close": "1.5", "previous_close": "1.4", "change": "0.1",
                         "percent_change": "7.1", "is_market_open": False},
                "ZZZZ": {"code": 404, "message": "symbol not found", "status": "error"}})
        return httpx.Response(404)

    live.set_client(mock(h))
    c = live.crypto_tickers(["BTCUSDT", "NOPE"])
    assert c["items"][0]["price"] == 90000.5 and c["items"][1]["missing"]
    assert live.stock_quotes(["AAPL"])["needs_key"]
    settings_store.save({"twelvedata_api_key": "tdkey1234567"})
    q = live.stock_quotes(["AAPL", "ZZZZ"])
    assert q["items"][0]["change_pct"] == 7.1 and q["items"][1]["missing"]


def test_finnhub_quote_preferred_when_key_set():
    settings_store.save({"finnhub_api_key": "fhkey1234567", "twelvedata_api_key": "td"})

    def h(req):
        assert req.url.host == "finnhub.io"
        return httpx.Response(200, json={"c": 261.74, "d": 1.5, "dp": 0.58, "h": 263.3, "l": 260.68, "o": 261.07, "pc": 260.24, "t": 1797000000})

    live.set_client(mock(h))
    q = live.stock_quotes(["AAPL"])
    assert q["source"] == "Finnhub /quote" and q["items"][0]["price"] == 261.74


def test_twelvedata_provider_paginates_and_errors():
    settings_store.save({"twelvedata_api_key": "tdkey1234567"})
    calls = []

    def h(req):
        p = dict(req.url.params)
        calls.append(p)
        assert p["timezone"] == "UTC" and p["order"] == "asc" and p["interval"] == "1day"
        end = pd.Timestamp(p["end_date"], tz="UTC")
        days = pd.bdate_range(end - pd.Timedelta(days=7400), end, tz="UTC")[-5000:] if len(calls) == 1 else \
            pd.bdate_range(pd.Timestamp(p["start_date"], tz="UTC"), end, tz="UTC")
        vals = [{"datetime": d.strftime("%Y-%m-%d"), "open": "10", "high": "11", "low": "9", "close": "10.5", "volume": "100"} for d in days]
        return httpx.Response(200, json={"meta": {"symbol": "AAPL", "interval": "1day", "currency": "USD", "exchange": "NASDAQ",
                                                  "exchange_timezone": "America/New_York", "type": "Common Stock"},
                                         "values": vals, "status": "ok"})

    inst = make_stock_instrument("aapl")
    assert inst.id == "STOCK:AAPL" and inst.instrument_type == "stock"
    md = TwelveDataProvider(mock(h), sleep=lambda s: None).fetch(inst, "1d", pd.Timestamp("1990-01-01", tz="UTC"),
                                                                  pd.Timestamp("2026-12-01", tz="UTC"))
    assert len(calls) == 2 and md.bars.index.is_monotonic_increasing and not md.bars.index.duplicated().any()
    assert "NASDAQ" in md.meta.source_detail
    err = TwelveDataProvider(mock(lambda r: httpx.Response(200, json={"code": 401, "message": "bad key", "status": "error"})),
                             sleep=lambda s: None)
    with pytest.raises(DataUnavailable, match="rejected"):
        err.fetch(inst, "1d", pd.Timestamp("2024-01-01", tz="UTC"), pd.Timestamp("2024-02-01", tz="UTC"))
    with pytest.raises(DataUnavailable):
        make_stock_instrument("bad symbol!")


# ---------- AI assistant ----------
GOOD = {"strategy": {"name": "x", "timeframe": "1h", "direction": "long",
                     "indicators": [{"id": "e", "type": "ema", "params": {"period": 20}}],
                     "entry_long": {"type": "compare", "left": {"type": "price", "field": "close"}, "op": "crosses_above",
                                    "right": {"type": "indicator", "id": "e"}},
                     "exit_long": {"type": "compare", "left": {"type": "price", "field": "close"}, "op": "crosses_below",
                                   "right": {"type": "indicator", "id": "e"}}},
        "assumptions": ["used EMA"], "questions": []}


def ai_mock(replies):
    sent = []

    def h(req):
        body = json.loads(req.content)
        sent.append(body)
        assert req.headers["x-api-key"] == "sk-test-123456" and req.headers["anthropic-version"] == "2023-06-01"
        text = replies[min(len(sent) - 1, len(replies) - 1)]
        return httpx.Response(200, json={"type": "message", "content": [{"type": "text", "text": text}]})

    return mock(h), sent


def test_ai_requires_key():
    with pytest.raises(ai.AIUnavailable, match="No Anthropic API key"):
        ai.build_strategy("buy when", "1h", None)


def test_ai_builds_validated_strategy_and_repairs_once():
    settings_store.save({"anthropic_api_key": "sk-test-123456"})
    bad = json.loads(json.dumps(GOOD))
    bad["strategy"]["entry_long"]["right"]["id"] = "missing"
    c, sent = ai_mock(["```json\n" + json.dumps(bad) + "\n```", json.dumps(GOOD)])
    ai.set_client(c)
    r = ai.build_strategy("price crosses ema", "1h", None, name="Mine")
    assert r["ok"] and r["strategy"]["name"] == "Mine" and r["strategy"]["source_text"] == "price crosses ema"
    assert len(sent) == 2 and "failed validation" in sent[1]["messages"][0]["content"]
    Strategy.model_validate(r["strategy"])


def test_ai_questions_block():
    settings_store.save({"anthropic_api_key": "sk-test-123456"})
    c, _ = ai_mock([json.dumps({"strategy": None, "assumptions": [], "questions": [{"text": "Which periods?", "options": [{"label": "20/50"}]}]})])
    ai.set_client(c)
    r = ai.build_strategy("fast/slow cross", "1h", None)
    assert not r["ok"] and r["questions"][0]["blocking"] and r["questions"][0]["options"][0]["id"] == "20/50"


# ---------- examples & insights ----------
def test_all_examples_parse():
    from backtester.strategy.schema import Strategy
    for e in EXAMPLES:
        if "strategy" in e:  # prebuilt session strategies: validated, not parsed from text
            Strategy.model_validate(e["strategy"])
            continue
        r = parse_strategy(e["text"], e["timeframe"], {"type": "fixed_qty", "value": 1})
        assert r.ok, (e["id"], r.errors, r.questions)


def test_insights_flags():
    trades = [{"net_pnl": 500, "exit_reason": "take_profit"}, {"net_pnl": -50, "exit_reason": "stop_loss"},
              {"net_pnl": 300, "exit_reason": "exit_signal"}, {"net_pnl": 200, "exit_reason": "exit_signal"}]
    run = {"synthetic_data": True, "trades": trades, "warnings": [{"severity": "warning", "message": "gap"}],
           "execution_assumptions": {"account_currency": "USD"},
           "metrics": {"total_trades": 4, "gross_pnl": 1000, "fees": 600, "slippage_cost": 50, "net_profit": 950, "funding": 0,
                       "avg_win": 333, "avg_loss": -50, "win_rate_pct": 75, "benchmark_return_pct": 5, "total_return_pct": 0.95,
                       "exposure_pct": 20, "max_drawdown_pct": -2, "long": {"total_trades": 4, "net_pnl": 950}, "short": {}}}
    titles = {i["title"] for i in insights.run_insights(run)}
    assert {"Synthetic data", "Small sample", "Cost drag", "Concentrated results", "Versus buy & hold", "Drawdown vs return",
            "Data & run warnings"} <= titles
