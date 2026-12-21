"""User settings, including optional API keys, stored locally in <data dir>/settings.json.

Keys are only ever sent from the browser/window to this local server, are never returned to the
UI in full (only "set" + last 4 characters), never logged, and never written into run reports.
Environment variables override the file (BT_TWELVEDATA_API_KEY, BT_FINNHUB_API_KEY, ANTHROPIC_API_KEY).
"""
from __future__ import annotations

import json
import os
import threading
from typing import Any

from pydantic import BaseModel, Field

from .config import get_settings

KEY_FIELDS = {
    "twelvedata_api_key": "BT_TWELVEDATA_API_KEY",
    "finnhub_api_key": "BT_FINNHUB_API_KEY",
    "anthropic_api_key": "ANTHROPIC_API_KEY",
}

DEFAULT_FEEDS = [
    {"name": "Federal Reserve - press releases", "url": "https://www.federalreserve.gov/feeds/press_all.xml", "region": "US"},
    {"name": "Federal Reserve - speeches", "url": "https://www.federalreserve.gov/feeds/speeches.xml", "region": "US"},
    {"name": "BLS - principal economic indicators", "url": "https://www.bls.gov/feed/bls_latest.rss", "region": "US"},
    {"name": "ECB - press releases & speeches", "url": "https://www.ecb.europa.eu/rss/press.html", "region": "EU"},
    {"name": "ECB - statistical releases", "url": "https://www.ecb.europa.eu/rss/statpress.html", "region": "EU"},
]


class UserSettings(BaseModel):
    twelvedata_api_key: str = ""
    finnhub_api_key: str = ""
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-5-5"
    watchlist_stocks: list[str] = Field(default_factory=lambda: ["AAPL", "MSFT", "NVDA", "SPY", "QQQ", "GLD"])
    watchlist_crypto: list[str] = Field(default_factory=lambda: ["BTCUSDT", "ETHUSDT", "XAUUSDT", "SOLUSDT", "BNBUSDT"])
    news_feeds: list[dict] = Field(default_factory=lambda: [dict(f) for f in DEFAULT_FEEDS])
    theme: str = "dark"


_lock = threading.Lock()


def _path():
    return get_settings().data_dir / "settings.json"


def load() -> UserSettings:
    p = _path()
    data: dict[str, Any] = {}
    if p.exists():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    s = UserSettings.model_validate({k: v for k, v in data.items() if k in UserSettings.model_fields})
    for field, env in KEY_FIELDS.items():
        if os.environ.get(env):
            setattr(s, field, os.environ[env])
    return s


def save(update: dict[str, Any]) -> UserSettings:
    with _lock:
        p = _path()
        current = {}
        if p.exists():
            try:
                current = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                current = {}
        for k, v in update.items():
            if k not in UserSettings.model_fields:
                continue
            if k in KEY_FIELDS:
                if v is None:
                    continue  # unchanged
                v = str(v).strip()
            if k in ("watchlist_stocks", "watchlist_crypto"):
                v = [str(x).strip().upper() for x in v if str(x).strip()][:30]
            current[k] = v
        UserSettings.model_validate(current)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(current, indent=2), encoding="utf-8")
        tmp.replace(p)
        try:
            os.chmod(p, 0o600)
        except OSError:
            pass
    return load()


def public_view(s: UserSettings | None = None) -> dict[str, Any]:
    s = s or load()
    d = s.model_dump()
    for field, env in KEY_FIELDS.items():
        val = d.pop(field)
        d[field] = {"set": bool(val), "hint": ("…" + val[-4:]) if len(val) >= 8 else ("set" if val else ""),
                    "from_env": bool(os.environ.get(env))}
    return d
