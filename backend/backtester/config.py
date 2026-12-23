"""Runtime configuration, read only from environment variables.

No secrets are hard-coded. Binance public market data needs no credentials.
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

FROZEN = bool(getattr(sys, "frozen", False))
# Read-only resources (built UI, dev fixtures). In the packaged .exe they live in the bundle.
RESOURCE_ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent.parent))
BACKEND_ROOT = RESOURCE_ROOT / "backend"
FRONTEND_DIST = RESOURCE_ROOT / "frontend" / "dist"


def _default_data_dir() -> Path:
    if FROZEN:  # writable per-user folder, never inside the bundle
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return Path(base) / "BacktestLab"
    return BACKEND_ROOT / "var"


def _path(env: str, default: Path) -> Path:
    p = Path(os.environ.get(env, str(default))).expanduser().resolve()
    p.mkdir(parents=True, exist_ok=True)
    return p


@dataclass
class Settings:
    data_dir: Path = field(default_factory=lambda: _path("BT_DATA_DIR", _default_data_dir()))
    binance_usdm_base: str = field(
        default_factory=lambda: os.environ.get("BT_BINANCE_USDM_BASE", "https://fapi.binance.com")
    )
    binance_coinm_base: str = field(
        default_factory=lambda: os.environ.get("BT_BINANCE_COINM_BASE", "https://dapi.binance.com")
    )
    binance_enabled: bool = field(
        default_factory=lambda: os.environ.get("BT_BINANCE_ENABLED", "1") not in ("0", "false", "False")
    )
    http_timeout: float = field(default_factory=lambda: float(os.environ.get("BT_HTTP_TIMEOUT", "20")))
    max_bars: int = field(default_factory=lambda: int(os.environ.get("BT_MAX_BARS", "3000000")))
    enable_dev_fixtures: bool = field(
        default_factory=lambda: os.environ.get("BT_ENABLE_DEV_FIXTURES", "1") not in ("0", "false", "False")
    )

    @property
    def cache_dir(self) -> Path:
        return _path("BT_CACHE_DIR", self.data_dir / "cache")

    @property
    def datasets_dir(self) -> Path:
        p = self.data_dir / "datasets"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def runs_dir(self) -> Path:
        p = self.data_dir / "runs"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def strategies_dir(self) -> Path:
        p = self.data_dir / "strategies"
        p.mkdir(parents=True, exist_ok=True)
        return p


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings


def reset_settings() -> None:
    """Used by tests after changing environment variables."""
    global _settings
    _settings = None
