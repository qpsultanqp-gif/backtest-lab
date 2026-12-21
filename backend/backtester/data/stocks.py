"""US stocks/ETFs via the Twelve Data REST API (free Basic key: 8 credits/min, 800/day).

GET https://api.twelvedata.com/time_series?symbol=AAPL&interval=1h&outputsize=5000&start_date=...&end_date=...
    &timezone=UTC&order=asc&apikey=KEY
-> {"meta": {...symbol, interval, currency, exchange, exchange_timezone, type}, "values": [{datetime, open, high,
    low, close, volume}], "status": "ok"}  |  errors: {"code": 4xx, "message": "...", "status": "error"}
"""
from __future__ import annotations

import re
import time
from datetime import datetime, timezone

import httpx
import pandas as pd

from .. import settings_store
from ..config import get_settings
from ..instruments import DateRange, Instrument
from ..timeframes import normalize, to_delta
from .base import DataMeta, DataProvider, DataUnavailable, DataWarning, MarketData, ProgressFn, _noop

TD_INTERVAL = {"1m": "1min", "5m": "5min", "15m": "15min", "30m": "30min", "1h": "1h", "2h": "2h", "4h": "4h", "1d": "1day"}
SYMBOL_RE = re.compile(r"^[A-Z][A-Z0-9.\-]{0,9}$")


def make_stock_instrument(symbol: str) -> Instrument:
    sym = symbol.strip().upper()
    if not SYMBOL_RE.match(sym):
        raise DataUnavailable(f"'{symbol}' is not a valid US stock/ETF ticker (letters, digits, '.', '-').")
    has_key = bool(settings_store.load().twelvedata_api_key)
    return Instrument(
        id=f"STOCK:{sym}", symbol=sym, name=f"{sym} (US stock / ETF)", exchange="US equities (exchange confirmed by Twelve Data on download)",
        venue="stock", instrument_type="stock", groups=["stocks"], underlying=f"{sym} shares", quote_currency="USD",
        settlement_currency="USD", contract_multiplier=1, tick_size=0.01, tick_value=0.01, min_qty=1, qty_step=1,
        qty_unit="shares", trading_hours="Regular session Mon-Fri 09:30-16:00 America/New_York (intraday bars cover the regular session)",
        timezone="America/New_York", data_sources=["twelvedata", "csv"],
        data_availability=("Twelve Data free key configured: up to 5,000 bars per request, 8 requests/min, 800/day."
                           if has_key else "Add a free Twelve Data API key in Settings to download history, or import a CSV."),
        available_range=DateRange(note="Coverage is confirmed when data is downloaded."),
        spec_source="Twelve Data (symbol-level)", spec_checked="",
        notes=["Whole shares only; fractional shares, short-borrow fees, dividends and corporate-action adjustments are not modelled.",
               "Prices are as returned by Twelve Data (check whether your plan's history is split-adjusted)."],
    )


class TwelveDataProvider(DataProvider):
    name = "Twelve Data REST API"
    kind = "exchange_api_free"

    def __init__(self, client: httpx.Client | None = None, sleep=time.sleep):
        self.client = client or httpx.Client(timeout=get_settings().http_timeout)
        self.sleep = sleep

    def _get(self, params: dict) -> dict:
        for attempt in range(3):
            try:
                r = self.client.get("https://api.twelvedata.com/time_series", params=params)
            except httpx.HTTPError as e:
                raise DataUnavailable(f"Could not reach Twelve Data: {e.__class__.__name__}") from e
            try:
                data = r.json()
            except Exception:
                raise DataUnavailable(f"Twelve Data returned HTTP {r.status_code} (not JSON).")
            if isinstance(data, dict) and data.get("status") == "error":
                code = data.get("code")
                if code == 429 and attempt < 2:
                    self.sleep(62)  # free plan: credits reset every minute
                    continue
                msg = data.get("message", "unknown error")
                if code in (401, 403):
                    raise DataUnavailable(f"Twelve Data rejected the API key or plan: {msg}")
                raise DataUnavailable(f"Twelve Data: {msg}")
            return data
        raise DataUnavailable("Twelve Data rate limit persisted; try again in a minute.")

    def fetch(self, instrument: Instrument, timeframe: str, start: pd.Timestamp, end: pd.Timestamp,
              progress: ProgressFn = _noop) -> MarketData:
        key = settings_store.load().twelvedata_api_key
        if not key:
            raise DataUnavailable("No Twelve Data API key. Add a free key in Settings (twelvedata.com/register) or import a CSV.")
        tf = normalize(timeframe)
        if tf not in TD_INTERVAL:
            raise DataUnavailable(f"Twelve Data does not provide {tf} bars. Use one of: {', '.join(TD_INTERVAL)}.")
        frames, meta_td = [], {}
        cur_end = end
        for page in range(8):
            params = {"symbol": instrument.symbol, "interval": TD_INTERVAL[tf], "outputsize": 5000, "timezone": "UTC",
                      "order": "asc", "start_date": start.strftime("%Y-%m-%d %H:%M:%S"),
                      "end_date": cur_end.strftime("%Y-%m-%d %H:%M:%S"), "apikey": key}
            progress(f"Downloading {instrument.symbol} from Twelve Data (page {page + 1})", min(0.3, 0.05 * (page + 1)))
            data = self._get(params)
            meta_td = data.get("meta", meta_td) or meta_td
            vals = data.get("values") or []
            if not vals:
                break
            df = pd.DataFrame(vals)
            idx = pd.to_datetime(df["datetime"], utc=True)
            out = pd.DataFrame({c: pd.to_numeric(df[c], errors="coerce") for c in ("open", "high", "low", "close")}, )
            out["volume"] = pd.to_numeric(df["volume"], errors="coerce").fillna(0) if "volume" in df.columns else 0.0
            out.index = idx
            frames.append(out)
            first = out.index.min()
            if len(vals) < 5000 or first <= start:
                break
            cur_end = first - pd.Timedelta(seconds=1)
        if not frames:
            raise DataUnavailable(f"Twelve Data returned no {tf} bars for {instrument.symbol} in that range.")
        bars = pd.concat(frames).sort_index()
        bars = bars[~bars.index.duplicated(keep="last")]
        bars = bars[(bars.index >= start) & (bars.index < end)]
        bars.index.name = "time"
        warns = []
        if tf != "1d" and meta_td.get("exchange_timezone"):
            warns.append(DataWarning(code="stock_session", severity="info",
                                     message=f"Intraday bars cover the regular session ({meta_td.get('exchange_timezone')}); "
                                             "overnight gaps are expected and not flagged."))
        meta = DataMeta(
            instrument_id=instrument.id, source_kind="exchange_api_free", source_name=self.name,
            source_detail=(f"https://api.twelvedata.com/time_series interval={TD_INTERVAL[tf]} · exchange={meta_td.get('exchange')} "
                           f"· currency={meta_td.get('currency')} · type={meta_td.get('type')}"),
            timeframe=tf, requested_start=start.isoformat(), requested_end=end.isoformat(),
            fetched_at=datetime.now(timezone.utc).isoformat(), price_basis="Twelve Data OHLCV (free Basic plan)", warnings=warns,
        )
        return MarketData(bars=bars, meta=meta)
