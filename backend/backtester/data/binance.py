"""Binance USDⓈ-M and COIN-M futures public market data.

Documented public REST endpoints (no API key required):
  USDⓈ-M: GET {fapi}/fapi/v1/exchangeInfo, /fapi/v1/klines (limit<=1500), /fapi/v1/fundingRate (limit<=1000)
  COIN-M: GET {dapi}/dapi/v1/exchangeInfo, /dapi/v1/klines (limit<=1500), /dapi/v1/fundingRate (limit<=1000)
Kline array order: [openTime, open, high, low, close, volume, closeTime, quoteVolume,
                    trades, takerBuyBase, takerBuyQuote, ignore]

Klines are LAST-TRADE-price candles. Binance may block some jurisdictions (HTTP 451) -
the error is surfaced verbatim to the user rather than retried.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

import httpx
import pandas as pd

from ..config import get_settings
from ..instruments import DateRange, Instrument
from ..timeframes import normalize, to_delta
from .base import DataMeta, DataProvider, DataUnavailable, DataWarning, MarketData, ProgressFn, _noop

Market = Literal["usdm", "coinm"]

GOLD_BASES = {"XAU": "spot gold price (TradFi perpetual)", "PAXG": "PAX Gold token", "XAUT": "Tether Gold token"}
DOLLAR_INDEX_BASES = {"DXY", "USDX"}
EXCHANGE_INFO_TTL = 3600


class BinanceClient:
    def __init__(self, client: httpx.Client | None = None, sleep=time.sleep):
        s = get_settings()
        self.bases = {"usdm": s.binance_usdm_base.rstrip("/"), "coinm": s.binance_coinm_base.rstrip("/")}
        self.prefix = {"usdm": "/fapi/v1", "coinm": "/dapi/v1"}
        self.client = client or httpx.Client(timeout=s.http_timeout, headers={"User-Agent": "backtest-lab/1.0"})
        self.sleep = sleep

    def _get(self, market: Market, path: str, params: dict | None = None):
        url = f"{self.bases[market]}{self.prefix[market]}{path}"
        for attempt in range(5):
            try:
                r = self.client.get(url, params=params)
            except httpx.HTTPError as e:
                # network-level failures: retry once only, so an unreachable host fails fast
                if attempt >= 1:
                    raise DataUnavailable(f"Could not reach Binance ({url}): {e.__class__.__name__}: {e}") from e
                self.sleep(1.0)
                continue
            if r.status_code == 200:
                return r.json()
            if r.status_code in (418, 429):
                wait = float(r.headers.get("Retry-After", 5 * (attempt + 1)))
                if attempt == 4:
                    raise DataUnavailable(f"Binance rate limit hit (HTTP {r.status_code}). Try again later.")
                self.sleep(min(wait, 60))
                continue
            if r.status_code == 451:
                raise DataUnavailable(
                    "Binance refused the request from this location (HTTP 451 - restricted jurisdiction). "
                    "Use CSV import with data you are entitled to, or run from an eligible location."
                )
            if r.status_code >= 500 and attempt < 4:
                self.sleep(2 * (attempt + 1))
                continue
            try:
                detail = r.json()
            except Exception:
                detail = r.text[:200]
            raise DataUnavailable(f"Binance returned HTTP {r.status_code} for {path}: {detail}")
        raise DataUnavailable("Binance request failed after retries.")  # pragma: no cover

    # ---------- discovery ----------
    def exchange_info(self, market: Market) -> dict:
        return self._get(market, "/exchangeInfo")

    def klines(self, market: Market, symbol: str, interval: str, start: pd.Timestamp, end: pd.Timestamp,
               progress: ProgressFn = _noop) -> pd.DataFrame:
        interval = normalize(interval)
        step = to_delta(interval)
        start_ms = int(start.timestamp() * 1000)
        end_ms = int(end.timestamp() * 1000) - 1
        # COIN-M klines accept at most a 200-day window between startTime and endTime.
        max_window_ms = int(pd.Timedelta(days=199).total_seconds() * 1000) if market == "coinm" else None
        rows: list[list] = []
        cursor = start_ms
        total = max(end_ms - start_ms, 1)
        while cursor <= end_ms:
            params = {"symbol": symbol, "interval": interval, "startTime": cursor, "limit": 1500}
            window_end = end_ms if max_window_ms is None else min(end_ms, cursor + max_window_ms)
            params["endTime"] = window_end
            batch = self._get(market, "/klines", params)
            if not batch:
                if max_window_ms is not None and window_end < end_ms:
                    cursor = window_end + 1
                    continue
                break
            rows.extend(batch)
            last_open = int(batch[-1][0])
            nxt = last_open + int(step.total_seconds() * 1000)
            if nxt <= cursor:
                break
            cursor = nxt
            progress(f"Downloaded {len(rows)} bars from Binance", min(0.99, (cursor - start_ms) / total))
        if not rows:
            return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
        df = pd.DataFrame(rows).iloc[:, :7]
        df.columns = ["open_time", "open", "high", "low", "close", "volume", "close_time"]
        now_ms = int(time.time() * 1000)
        df = df[df["close_time"].astype("int64") < now_ms]  # closed bars only
        df.index = pd.to_datetime(df["open_time"].astype("int64"), unit="ms", utc=True)
        df.index.name = "time"
        df = df[["open", "high", "low", "close", "volume"]].astype(float)
        return df[~df.index.duplicated(keep="last")]

    def funding(self, market: Market, symbol: str, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
        start_ms = int(start.timestamp() * 1000)
        end_ms = int(end.timestamp() * 1000)
        out: list[dict] = []
        cursor = start_ms
        while cursor <= end_ms:
            batch = self._get(market, "/fundingRate",
                              {"symbol": symbol, "startTime": cursor, "endTime": end_ms, "limit": 1000})
            if not batch:
                break
            out.extend(batch)
            last = int(batch[-1]["fundingTime"])
            if last < cursor or len(batch) < 1000:
                break
            cursor = last + 1
        if not out:
            return pd.DataFrame(columns=["rate", "mark_price"], index=pd.DatetimeIndex([], tz="UTC", name="time"))
        df = pd.DataFrame(out)
        idx = pd.to_datetime(df["fundingTime"].astype("int64"), unit="ms", utc=True)
        mark = pd.to_numeric(df.get("markPrice", pd.Series([None] * len(df))), errors="coerce")
        res = pd.DataFrame({"rate": pd.to_numeric(df["fundingRate"]).values, "mark_price": mark.values}, index=idx)
        res.index.name = "time"
        return res[~res.index.duplicated(keep="last")].sort_index()


def _filters(sym: dict) -> dict[str, dict]:
    return {f.get("filterType"): f for f in sym.get("filters", [])}


def _f(x) -> float | None:
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def instrument_from_symbol(sym: dict, market: Market) -> Instrument:
    flt = _filters(sym)
    ctype = str(sym.get("contractType", ""))
    perpetual = "PERPETUAL" in ctype.upper()
    base = sym.get("baseAsset", "")
    quote = sym.get("quoteAsset", "")
    margin = sym.get("marginAsset", quote)
    lot = flt.get("MARKET_LOT_SIZE") or flt.get("LOT_SIZE") or {}
    groups = ["crypto"]
    notes: list[str] = []
    underlying = base
    utype = sym.get("underlyingType")
    if utype:
        notes.append(f"Binance underlyingType: {utype}" + (f" / {sym.get('underlyingSubType')}" if sym.get("underlyingSubType") else ""))
    if base in GOLD_BASES:
        groups = ["gold"]
        underlying = f"{base} - {GOLD_BASES[base]}"
        if base == "XAU":
            notes.append("Binance TradFi perpetual tracking the gold price, settled in the margin asset shown. "
                         "Not a COMEX contract; no expiry; funding applies.")
        else:
            notes.append(f"Perpetual future on the {GOLD_BASES[base]} ({base}). It tracks the token's market price, "
                         "which can differ from spot gold or COMEX futures.")
    if base in DOLLAR_INDEX_BASES:
        groups = ["dollar_index"]
    if market == "usdm":
        notes.append(f"Quoted and settled in {quote}/{margin} (a stablecoin), not U.S. dollars. "
                     "This is a dollar-denominated pair, not a U.S. Dollar Index contract.")
    else:
        notes.append(f"Inverse contract: each contract has a fixed USD face value; P&L and margin are in {margin}.")
    deliv = sym.get("deliveryDate")
    delivery_date = None
    if deliv and not perpetual and int(deliv) < 4_000_000_000_000:
        delivery_date = pd.to_datetime(int(deliv), unit="ms", utc=True).isoformat()
    onboard = sym.get("onboardDate")
    rng = DateRange(
        start=pd.to_datetime(int(onboard), unit="ms", utc=True).isoformat() if onboard else None,
        end=delivery_date,
        note="Start = Binance onboardDate (listing). Actual kline coverage is confirmed when data is fetched.",
    )
    venue = "binance_usdm" if market == "usdm" else "binance_coinm"
    tick = _f(flt.get("PRICE_FILTER", {}).get("tickSize"))
    contract_size = _f(sym.get("contractSize")) if market == "coinm" else 1.0
    return Instrument(
        id=f"{venue.upper()}:{sym['symbol']}",
        symbol=sym["symbol"],
        name=f"{sym['symbol']} {'perpetual' if perpetual else ctype.replace('_', ' ').lower()}",
        exchange="Binance USDⓈ-M Futures" if market == "usdm" else "Binance COIN-M Futures",
        venue=venue,
        instrument_type="perpetual" if perpetual else "delivery_future",
        groups=groups,
        underlying=underlying,
        quote_currency=quote if market == "usdm" else "USD",
        settlement_currency=margin,
        contract_multiplier=contract_size or 1.0,
        is_inverse=market == "coinm",
        tick_size=tick,
        tick_value=(tick * (contract_size or 1.0)) if (tick and market == "usdm") else None,
        min_qty=_f(lot.get("minQty")),
        qty_step=_f(lot.get("stepSize")),
        min_notional=_f(flt.get("MIN_NOTIONAL", {}).get("notional")),
        qty_unit=base if market == "usdm" else "contracts",
        trading_hours="24/7",
        timezone="UTC",
        delivery_date=delivery_date,
        has_funding=perpetual,
        data_sources=["binance_api", "csv"],
        data_availability="Free public Binance klines and funding-rate history (no API key). Some locations are blocked by Binance.",
        available_range=rng,
        spec_source="Binance exchangeInfo (live)",
        spec_checked="",
        notes=notes + [f"contractType: {ctype}", f"status: {sym.get('status')}"],
        status=str(sym.get("status", "")).lower(),
    )


class BinanceCatalog:
    """Cached exchangeInfo discovery. Falls back to the last good cache (flagged stale)."""

    def __init__(self, client: BinanceClient | None = None):
        self.client = client

    def _cache_path(self, market: Market) -> Path:
        return get_settings().cache_dir / f"binance_{market}_exchangeInfo.json"

    def load(self, market: Market, refresh: bool = False) -> tuple[list[Instrument], dict]:
        status = {"market": market, "ok": False, "stale": False, "fetched_at": None, "error": None}
        path = self._cache_path(market)
        cached = None
        if path.exists():
            cached = json.loads(path.read_text())
        fresh_enough = cached and (time.time() - cached.get("_fetched", 0) < EXCHANGE_INFO_TTL)
        info = None
        if fresh_enough and not refresh:
            info = cached
        elif get_settings().binance_enabled:
            try:
                client = self.client or BinanceClient()
                info = client.exchange_info(market)
                info["_fetched"] = time.time()
                path.write_text(json.dumps(info))
            except DataUnavailable as e:
                status["error"] = str(e)
                if cached:
                    info = cached
                    status["stale"] = True
        else:
            status["error"] = "Binance integration disabled (BT_BINANCE_ENABLED=0)."
        if not info:
            return [], status
        status["ok"] = True
        status["fetched_at"] = datetime.fromtimestamp(info.get("_fetched", 0), tz=timezone.utc).isoformat()
        out = []
        for sym in info.get("symbols", []):
            try:
                out.append(instrument_from_symbol(sym, market))
            except Exception:  # pragma: no cover - skip malformed entries, never invent
                continue
        return out, status


class BinanceProvider(DataProvider):
    name = "Binance public REST API"
    kind = "exchange_api_free"

    def __init__(self, client: BinanceClient | None = None):
        self.client = client or BinanceClient()

    def fetch(self, instrument: Instrument, timeframe: str, start: pd.Timestamp, end: pd.Timestamp,
              progress: ProgressFn = _noop) -> MarketData:
        if instrument.venue not in ("binance_usdm", "binance_coinm"):
            raise DataUnavailable(f"{instrument.symbol} is not a Binance instrument.")
        market: Market = "usdm" if instrument.venue == "binance_usdm" else "coinm"
        timeframe = normalize(timeframe)
        bars = self._cached_klines(market, instrument.symbol, timeframe, start, end, progress)
        bars = bars[(bars.index >= start) & (bars.index < end)]
        warns: list[DataWarning] = []
        funding = pd.DataFrame(columns=["rate", "mark_price"], index=pd.DatetimeIndex([], tz="UTC"))
        if instrument.has_funding:
            progress("Downloading funding-rate history", None)
            try:
                funding = self.client.funding(market, instrument.symbol, start, end)
            except DataUnavailable as e:
                warns.append(DataWarning(code="funding_unavailable", severity="warning",
                                         message=f"Funding history could not be downloaded: {e}. "
                                                 "Funding will be excluded and the report will say so."))
        url = f"{self.client.bases[market]}{self.client.prefix[market]}/klines"
        meta = DataMeta(
            instrument_id=instrument.id, source_kind="exchange_api_free", source_name=self.name,
            source_detail=f"{url} interval={timeframe}", timeframe=timeframe,
            requested_start=start.isoformat(), requested_end=end.isoformat(),
            fetched_at=datetime.now(timezone.utc).isoformat(),
            price_basis="Binance last-trade-price klines",
            funding_source=f"{self.client.bases[market]}{self.client.prefix[market]}/fundingRate" if instrument.has_funding else None,
            n_funding_events=int(len(funding)), warnings=warns,
        )
        return MarketData(bars=bars, meta=meta, funding=funding)

    def _cached_klines(self, market: Market, symbol: str, tf: str, start, end, progress) -> pd.DataFrame:
        path = get_settings().cache_dir / f"binance_{market}_{symbol}_{tf}.csv"
        step = to_delta(tf)
        cached = pd.DataFrame()
        if path.exists():
            cached = pd.read_csv(path, index_col=0)
            cached.index = pd.to_datetime(cached.index, utc=True)
        parts = [cached] if not cached.empty else []
        if cached.empty:
            parts.append(self.client.klines(market, symbol, tf, start, end, progress))
        else:
            if start < cached.index[0]:
                parts.append(self.client.klines(market, symbol, tf, start, cached.index[0], progress))
            # always refresh the tail (the last cached bar may have been the latest closed bar then)
            # (start from the cached tail, not from `start`, so the cache never contains holes)
            tail_start = cached.index[-1] + step
            if tail_start < end:
                parts.append(self.client.klines(market, symbol, tf, tail_start, end, progress))
        df = pd.concat([p for p in parts if not p.empty]) if any(not p.empty for p in parts) else pd.DataFrame(
            columns=["open", "high", "low", "close", "volume"])
        if not df.empty:
            df = df[~df.index.duplicated(keep="last")].sort_index()
            df.to_csv(path)
        return df
