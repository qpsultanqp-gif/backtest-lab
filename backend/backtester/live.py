"""Live market snapshot and news for the dashboard (read-only; nothing here trades).

Sources:
  * Crypto & Binance futures: Binance USDⓈ-M public 24h ticker (no key).
  * Stocks/ETFs: Finnhub /quote (free key, ~60 calls/min) if configured, else Twelve Data /quote
    (free key, 8 credits/min, 800/day). Results are cached to respect free-tier limits.
  * News: official RSS feeds (Federal Reserve, BLS, ECB - no key) + Finnhub general market news (free key).
Every response carries its source and fetch time; failures are reported per source, never hidden.
"""
from __future__ import annotations

import html
import re
import threading
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from . import settings_store
from .config import get_settings

UA = "BacktestLab/2.0 (desktop research app; contact: local user)"
_cache: dict[str, tuple[float, Any]] = {}
_lock = threading.Lock()
_client: httpx.Client | None = None


def client() -> httpx.Client:
    global _client
    if _client is None:
        _client = httpx.Client(timeout=get_settings().http_timeout, headers={"User-Agent": UA}, follow_redirects=True)
    return _client


def set_client(c: httpx.Client | None) -> None:
    global _client
    _client = c
    _cache.clear()


def _cached(key: str, ttl: float, fn):
    now = time.time()
    with _lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < ttl:
            return hit[1]
    val = fn()
    with _lock:
        _cache[key] = (now, val)
    return val


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _f(x):
    try:
        v = float(x)
        return v if v == v else None
    except (TypeError, ValueError):
        return None


# ---------------- crypto ----------------
def crypto_tickers(symbols: list[str]) -> dict:
    def fetch():
        if not get_settings().binance_enabled:
            return {"ok": False, "error": "Binance disabled (BT_BINANCE_ENABLED=0)", "items": []}
        base = get_settings().binance_usdm_base.rstrip("/")
        try:
            r = client().get(f"{base}/fapi/v1/ticker/24hr")
            if r.status_code == 451:
                return {"ok": False, "error": "Binance blocks this location (HTTP 451).", "items": []}
            r.raise_for_status()
            rows = {x["symbol"]: x for x in r.json()}
        except Exception as e:
            return {"ok": False, "error": f"Binance unreachable: {e.__class__.__name__}", "items": []}
        items = []
        for s in symbols:
            x = rows.get(s)
            if not x:
                items.append({"symbol": s, "missing": True})
                continue
            items.append({"symbol": s, "price": _f(x.get("lastPrice")), "change_pct": _f(x.get("priceChangePercent")),
                          "high": _f(x.get("highPrice")), "low": _f(x.get("lowPrice")), "quote_volume": _f(x.get("quoteVolume"))})
        return {"ok": True, "source": "Binance USDⓈ-M futures 24h ticker (last trade price)", "fetched_at": _now(), "items": items}

    return _cached("crypto:" + ",".join(symbols), 5, fetch)


# ---------------- stocks ----------------
def stock_quotes(symbols: list[str]) -> dict:
    s = settings_store.load()
    symbols = [x for x in symbols if re.fullmatch(r"[A-Z0-9.\-/:]{1,15}", x)][:30]
    if s.finnhub_api_key:
        return _cached("fh:" + ",".join(symbols), 20, lambda: _finnhub_quotes(symbols, s.finnhub_api_key))
    if s.twelvedata_api_key:
        # free plan: 8 credits/min -> cache a full watchlist for at least 75 s
        return _cached("td:" + ",".join(symbols), max(75, 8 * len(symbols)), lambda: _td_quotes(symbols, s.twelvedata_api_key))
    return {"ok": False, "needs_key": True, "items": [],
            "error": "Add a free Finnhub or Twelve Data API key in Settings to see live stock quotes."}


def _finnhub_quotes(symbols: list[str], key: str) -> dict:
    items, errors = [], []
    for sym in symbols:
        try:
            r = client().get("https://finnhub.io/api/v1/quote", params={"symbol": sym, "token": key})
            if r.status_code in (401, 403):
                return {"ok": False, "items": [], "error": "Finnhub rejected the API key (check it in Settings)."}
            if r.status_code == 429:
                errors.append("Finnhub rate limit reached; showing what loaded.")
                break
            r.raise_for_status()
            q = r.json()
            if not q or (q.get("c") in (0, None) and q.get("pc") in (0, None)):
                items.append({"symbol": sym, "missing": True})
                continue
            items.append({"symbol": sym, "price": _f(q.get("c")), "change": _f(q.get("d")), "change_pct": _f(q.get("dp")),
                          "high": _f(q.get("h")), "low": _f(q.get("l")), "open": _f(q.get("o")), "prev_close": _f(q.get("pc")),
                          "time": datetime.fromtimestamp(q["t"], tz=timezone.utc).isoformat() if q.get("t") else None})
        except Exception as e:
            errors.append(f"{sym}: {e.__class__.__name__}")
    return {"ok": True, "source": "Finnhub /quote", "fetched_at": _now(), "items": items, "warnings": errors}


def _td_quotes(symbols: list[str], key: str) -> dict:
    try:
        r = client().get("https://api.twelvedata.com/quote", params={"symbol": ",".join(symbols), "apikey": key})
        data = r.json()
    except Exception as e:
        return {"ok": False, "items": [], "error": f"Twelve Data unreachable: {e.__class__.__name__}"}
    if isinstance(data, dict) and data.get("status") == "error":
        return {"ok": False, "items": [], "error": f"Twelve Data: {data.get('message', 'error')}"}
    rows = {symbols[0]: data} if len(symbols) == 1 else data
    items = []
    for sym in symbols:
        q = rows.get(sym) if isinstance(rows, dict) else None
        if not q or q.get("status") == "error":
            items.append({"symbol": sym, "missing": True, "error": (q or {}).get("message")})
            continue
        items.append({"symbol": sym, "name": q.get("name"), "exchange": q.get("exchange"), "currency": q.get("currency"),
                      "price": _f(q.get("close")), "change": _f(q.get("change")), "change_pct": _f(q.get("percent_change")),
                      "high": _f(q.get("high")), "low": _f(q.get("low")), "open": _f(q.get("open")),
                      "prev_close": _f(q.get("previous_close")), "market_open": q.get("is_market_open"), "time": q.get("datetime")})
    return {"ok": True, "source": "Twelve Data /quote", "fetched_at": _now(), "items": items}


# ---------------- news ----------------
TAG_RE = re.compile(r"<[^>]+>")


def _clean(s: str | None, n: int = 280) -> str:
    if not s:
        return ""
    t = html.unescape(TAG_RE.sub(" ", s))
    t = re.sub(r"\s+", " ", t).strip()
    return t[: n - 1] + "…" if len(t) > n else t


def _parse_date(s: str | None) -> str | None:
    if not s:
        return None
    s = s.strip()
    try:
        return parsedate_to_datetime(s).astimezone(timezone.utc).isoformat()
    except Exception:
        pass
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(timezone.utc).isoformat()
    except Exception:
        return None


def parse_feed(xml_bytes: bytes, source: str, region: str = "") -> list[dict]:
    """Parse RSS 2.0, RSS 1.0 (RDF) or Atom without executing anything (defusedxml-style limits)."""
    if len(xml_bytes) > 5_000_000:
        raise ValueError("feed too large")
    if b"<!ENTITY" in xml_bytes[:4096]:
        raise ValueError("feed declares entities; refused")
    root = ET.fromstring(xml_bytes)
    items = []

    def local(tag: str) -> str:
        return tag.rsplit("}", 1)[-1]

    for el in root.iter():
        if local(el.tag) not in ("item", "entry"):
            continue
        rec: dict[str, str | None] = {}
        for ch in el:
            name = local(ch.tag)
            if name == "title":
                rec["title"] = ch.text
            elif name == "link":
                rec["link"] = ch.get("href") or ch.text
            elif name in ("description", "summary", "content") and not rec.get("summary"):
                rec["summary"] = ch.text
            elif name in ("pubDate", "date", "published", "updated") and not rec.get("date"):
                rec["date"] = ch.text
        if rec.get("title"):
            items.append({"title": _clean(rec.get("title"), 200), "url": (rec.get("link") or "").strip(),
                          "summary": _clean(rec.get("summary")), "time": _parse_date(rec.get("date")),
                          "source": source, "region": region, "kind": "official"})
    return items


def news(limit: int = 60) -> dict:
    s = settings_store.load()

    def fetch():
        out, status = [], []
        for feed in s.news_feeds[:15]:
            url = feed.get("url", "")
            if not url.startswith("https://"):
                status.append({"source": feed.get("name"), "ok": False, "error": "only https feeds are allowed"})
                continue
            try:
                r = client().get(url)
                r.raise_for_status()
                items = parse_feed(r.content, feed.get("name") or url, feed.get("region", ""))
                out += items[:25]
                status.append({"source": feed.get("name"), "ok": True, "count": len(items)})
            except Exception as e:
                status.append({"source": feed.get("name"), "ok": False, "error": f"{e.__class__.__name__}: {str(e)[:120]}"})
        if s.finnhub_api_key:
            try:
                r = client().get("https://finnhub.io/api/v1/news", params={"category": "general", "token": s.finnhub_api_key})
                r.raise_for_status()
                rows = r.json() or []
                for x in rows[:40]:
                    out.append({"title": _clean(x.get("headline"), 200), "url": x.get("url", ""), "summary": _clean(x.get("summary")),
                                "time": datetime.fromtimestamp(x["datetime"], tz=timezone.utc).isoformat() if x.get("datetime") else None,
                                "source": f"{x.get('source') or 'Finnhub'} (via Finnhub)", "region": "Markets", "kind": "market",
                                "image": x.get("image") or None})
                status.append({"source": "Finnhub market news", "ok": True, "count": len(rows)})
            except Exception as e:
                status.append({"source": "Finnhub market news", "ok": False, "error": f"{e.__class__.__name__}"})
        else:
            status.append({"source": "Finnhub market news", "ok": False, "needs_key": True,
                           "error": "Add a free Finnhub key in Settings for live market headlines."})
        out = [x for x in out if x.get("url", "").startswith(("https://", "http://"))]
        out.sort(key=lambda x: x.get("time") or "", reverse=True)
        return {"fetched_at": _now(), "items": out[:limit], "sources": status}

    return _cached("news", 180, fetch)
