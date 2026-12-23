"""CSV import for user-supplied historical data.

Accepted bar file columns (case-insensitive, extra columns ignored):
  timestamp | time | datetime | date (+ optional separate 'time' column) - required
  open, high, low, close                                                - required
  volume                                                                - optional
  contract   e.g. GCZ2025 / NQH26 - optional; enables per-contract roll handling
  expiry     last trade date of that contract (YYYY-MM-DD)             - optional
Timestamps may be ISO-8601 strings or Unix epoch seconds/milliseconds. Naive timestamps are
interpreted in the time zone you choose at import. Choose whether each timestamp is the
bar's OPEN or CLOSE time; everything is stored as bar-open UTC.

Funding file columns: time | fundingTime, rate | fundingRate, optional mark_price | markPrice.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import uuid
from datetime import datetime, timezone
from typing import Literal

import numpy as np
import pandas as pd
from pydantic import BaseModel, Field

from ..config import get_settings
from ..timeframes import TIMEFRAMES, normalize, to_delta
from .base import DataWarning

TIME_COLS = ["timestamp", "datetime", "time", "date", "open_time", "ts", "date_time"]


class DatasetMeta(BaseModel):
    id: str
    instrument_id: str
    kind: Literal["bars"] = "bars"
    series_type: Literal["per_contract", "continuous_unadjusted", "continuous_back_adjusted", "continuous_unknown", "single"]
    timeframe: str
    source_description: str
    source_kind: Literal["user_csv", "dev_fixture_synthetic"] = "user_csv"
    original_filename: str
    sha256: str
    uploaded_at: str
    rows: int
    first_bar: str
    last_bar: str
    contracts: list[str] = Field(default_factory=list)
    timestamp_convention: str
    source_timezone: str
    warnings: list[DataWarning] = Field(default_factory=list)
    has_funding: bool = False
    funding_rows: int = 0
    synthetic: bool = False


class CsvImportError(ValueError):
    pass


def _lower_cols(df: pd.DataFrame) -> pd.DataFrame:
    df.columns = [re.sub(r"\s+", "_", str(c).strip().strip("<>").strip().lower()) for c in df.columns]
    return df


# Broker-terminal time zones that have no single IANA name.
# Most MT4/MT5 brokers run "New York close" server time: UTC+2 in winter, UTC+3 in summer, switching on US DST dates,
# so server time = New York time + 7 hours.
SPECIAL_TZ = {"MT5_SERVER_NY+7": ("America/New_York", 7)}
BROKER_TZ_LABELS = {"MT5_SERVER_NY+7": "MT4/MT5 broker server time (UTC+2 winter / UTC+3 summer)"}


def valid_timezone(tz: str) -> bool:
    if tz in SPECIAL_TZ:
        return True
    import zoneinfo
    try:
        zoneinfo.ZoneInfo(tz)
        return True
    except Exception:
        return False


def _decode(content: bytes) -> str:
    """MT5 exports can be UTF-16 (with BOM); others UTF-8 or ANSI."""
    if content[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return content.decode("utf-16")
    if content[:3] == b"\xef\xbb\xbf":
        return content[3:].decode("utf-8")
    try:
        return content.decode("utf-8")
    except UnicodeDecodeError:
        return content.decode("latin-1")


_DATE_START = re.compile(r"^\s*\d{4}[.\-/]?\d{2}[.\-/]?\d{2}")


def _read_table(content: bytes) -> pd.DataFrame:
    """Read standard CSV plus MetaTrader 4/5 and HistData exports (tab/semicolon/comma, with or without header)."""
    text = _decode(content)
    first = next((ln for ln in text.splitlines() if ln.strip()), "")
    sep = "\t" if "\t" in first else (";" if first.count(";") >= 3 else ",")
    if _DATE_START.match(first):  # no header row: MT4 History Center or HistData
        cells = first.split(sep)
        if len(cells) >= 6 and re.fullmatch(r"\s*\d{1,2}:\d{2}(:\d{2})?\s*", cells[1]):
            names = ["date", "time", "open", "high", "low", "close", "volume", "x1", "x2"][:len(cells)]
        else:
            names = ["timestamp", "open", "high", "low", "close", "volume", "x1", "x2"][:len(cells)]
        df = pd.read_csv(io.StringIO(text), sep=sep, header=None, names=names, dtype=str)
    else:
        df = pd.read_csv(io.StringIO(text), sep=sep, dtype=str)
    df = _lower_cols(df)
    if "volume" not in df.columns:
        for alt in ("tickvol", "tick_volume", "vol", "real_volume"):
            if alt in df.columns:
                df = df.rename(columns={alt: "volume"})
                break
    return df


def _normalise_ts_text(s: pd.Series) -> pd.Series:
    s = s.astype(str).str.strip()
    # MT4/MT5: 2021.12.20 00:00[:00]  ->  2021-12-20 00:00[:00]
    s = s.str.replace(r"^(\d{4})\.(\d{2})\.(\d{2})", r"\1-\2-\3", regex=True)
    # HistData: 20211220 000000  ->  2021-12-20 00:00:00
    s = s.str.replace(r"^(\d{4})(\d{2})(\d{2})[ T](\d{2})(\d{2})(\d{2})$", r"\1-\2-\3 \4:\5:\6", regex=True)
    return s


def parse_timestamps(raw: pd.Series, tz: str) -> pd.DatetimeIndex:
    s = raw.copy()
    if not pd.api.types.is_numeric_dtype(s) and not s.astype(str).str.fullmatch(r"\d{9,13}(\.\d+)?").all():
        s = _normalise_ts_text(s)
    if pd.api.types.is_numeric_dtype(s) or s.astype(str).str.fullmatch(r"\d{9,13}(\.\d+)?").all():
        v = pd.to_numeric(s)
        unit = "ms" if v.abs().median() > 1e11 else "s"
        return pd.DatetimeIndex(pd.to_datetime(v, unit=unit, utc=True))
    try:
        idx = pd.to_datetime(s, utc=False, format="mixed")
    except (ValueError, TypeError) as e:
        raise CsvImportError(f"Could not parse timestamps (e.g. '{s.iloc[0]}'): {e}") from e
    idx = pd.DatetimeIndex(idx)
    if idx.tz is None and tz in SPECIAL_TZ:
        base, shift = SPECIAL_TZ[tz]
        idx = (idx - pd.Timedelta(hours=shift)).tz_localize(base, ambiguous="infer", nonexistent="shift_forward")
    if idx.tz is None:
        try:
            idx = idx.tz_localize(tz, ambiguous="infer", nonexistent="shift_forward")
        except Exception:
            idx = idx.tz_localize(tz, ambiguous="NaT", nonexistent="shift_forward")
    return idx.tz_convert("UTC")


def read_bars_csv(content: bytes, source_timezone: str = "UTC", timestamp_is: str = "open",
                  timeframe: str | None = None) -> tuple[pd.DataFrame, str, list[DataWarning]]:
    warns: list[DataWarning] = []
    try:
        df = _read_table(content)
    except Exception as e:
        raise CsvImportError(f"Not a readable CSV file: {e}") from e
    if df.empty:
        raise CsvImportError("The CSV file has no rows.")
    tcol = "date" if ("date" in df.columns and "time" in df.columns) else next((c for c in TIME_COLS if c in df.columns), None)
    if tcol is None:
        raise CsvImportError(f"No timestamp column. Expected one of: {', '.join(TIME_COLS)}. Found: {', '.join(df.columns)}")
    if tcol == "date" and "time" in df.columns:
        ts_raw = df["date"].astype(str) + " " + df["time"].astype(str)
    else:
        ts_raw = df[tcol]
    missing = [c for c in ("open", "high", "low", "close") if c not in df.columns]
    if missing:
        raise CsvImportError(f"Missing required column(s): {', '.join(missing)}.")
    idx = parse_timestamps(ts_raw, source_timezone)
    nat = idx.isna()
    out = pd.DataFrame(index=idx)
    for c in ("open", "high", "low", "close"):
        out[c] = pd.to_numeric(df[c], errors="coerce").values
    out["volume"] = pd.to_numeric(df["volume"], errors="coerce").fillna(0).values if "volume" in df.columns else 0.0
    if "contract" in df.columns:
        out["contract"] = df["contract"].astype(str).str.strip().str.upper().values
    if "expiry" in df.columns:
        out["expiry"] = pd.to_datetime(df["expiry"], errors="coerce").dt.strftime("%Y-%m-%d").values
    if nat.any():
        warns.append(DataWarning(code="bad_timestamps", message=f"{int(nat.sum())} rows had unparseable timestamps and were dropped.",
                                 count=int(nat.sum())))
        out = out[~nat]
    out.index.name = "time"
    out = out.sort_index(kind="stable")

    # infer timeframe
    key = out.index if "contract" not in out.columns else out[out["contract"] == out["contract"].iloc[0]].index
    diffs = pd.Series(key).diff().dropna()
    inferred = None
    if len(diffs):
        mode = diffs.mode().iloc[0]
        inferred = next((k for k, v in TIMEFRAMES.items() if v == mode), None)
    if timeframe:
        tf = normalize(timeframe)
        if inferred and inferred != tf:
            warns.append(DataWarning(code="timeframe_mismatch", severity="warning",
                                     message=f"You selected {tf} but the most common bar spacing is {inferred}."))
    else:
        if not inferred:
            raise CsvImportError("Could not infer the bar timeframe; please select it explicitly.")
        tf = inferred
    if timestamp_is == "close":
        out.index = out.index - to_delta(tf)
    return out, tf, warns


def read_funding_csv(content: bytes, source_timezone: str = "UTC") -> pd.DataFrame:
    df = _lower_cols(pd.read_csv(io.BytesIO(content)))
    tcol = next((c for c in ("fundingtime", "funding_time", "time", "timestamp", "datetime") if c in df.columns), None)
    rcol = next((c for c in ("fundingrate", "funding_rate", "rate") if c in df.columns), None)
    if not tcol or not rcol:
        raise CsvImportError("Funding CSV needs a time column (time/fundingTime) and a rate column (rate/fundingRate).")
    idx = parse_timestamps(df[tcol], source_timezone)
    mcol = next((c for c in ("markprice", "mark_price") if c in df.columns), None)
    out = pd.DataFrame({"rate": pd.to_numeric(df[rcol], errors="coerce").values,
                        "mark_price": pd.to_numeric(df[mcol], errors="coerce").values if mcol else np.nan}, index=idx)
    out.index.name = "time"
    return out.dropna(subset=["rate"]).sort_index()


def save_dataset(content: bytes, filename: str, instrument_id: str, series_type: str, source_description: str,
                 source_timezone: str, timestamp_is: str, timeframe: str | None,
                 funding_content: bytes | None = None, source_kind: str = "user_csv",
                 dataset_id: str | None = None) -> DatasetMeta:
    bars, tf, warns = read_bars_csv(content, source_timezone, timestamp_is, timeframe)
    if series_type == "per_contract" and "contract" not in bars.columns:
        raise CsvImportError("Per-contract import needs a 'contract' column (e.g. GCZ2025).")
    if series_type != "per_contract" and "contract" in bars.columns and bars["contract"].nunique() > 1:
        warns.append(DataWarning(code="contract_column_ignored", severity="info",
                                 message="File has several contracts; choose 'per-contract' to enable roll handling."))
    funding = None
    if funding_content:
        funding = read_funding_csv(funding_content, source_timezone)
    s = get_settings()
    did = dataset_id or uuid.uuid4().hex[:12]
    folder = s.datasets_dir / did
    folder.mkdir(parents=True, exist_ok=True)
    bars.to_csv(folder / "bars.csv")
    if funding is not None:
        funding.to_csv(folder / "funding.csv")
    meta = DatasetMeta(
        id=did, instrument_id=instrument_id, series_type=series_type, timeframe=tf,
        source_description=source_description or "User-supplied CSV (source not described)",
        source_kind=source_kind, original_filename=filename, sha256=hashlib.sha256(content).hexdigest(),
        uploaded_at=datetime.now(timezone.utc).isoformat(), rows=len(bars),
        first_bar=bars.index[0].isoformat(), last_bar=bars.index[-1].isoformat(),
        contracts=sorted(bars["contract"].unique().tolist()) if "contract" in bars.columns else [],
        timestamp_convention=f"bar {timestamp_is} time", source_timezone=source_timezone, warnings=warns,
        has_funding=funding is not None, funding_rows=0 if funding is None else len(funding),
        synthetic=source_kind == "dev_fixture_synthetic",
    )
    (folder / "meta.json").write_text(meta.model_dump_json(indent=2))
    return meta


def list_datasets() -> list[DatasetMeta]:
    out = []
    for p in sorted(get_settings().datasets_dir.glob("*/meta.json")):
        try:
            out.append(DatasetMeta.model_validate(json.loads(p.read_text())))
        except Exception:
            continue
    return out


def load_dataset(did: str) -> tuple[DatasetMeta, pd.DataFrame, pd.DataFrame | None]:
    if not re.fullmatch(r"[a-zA-Z0-9_\-]{1,64}", did):
        raise CsvImportError("Invalid dataset id.")
    folder = get_settings().datasets_dir / did
    if not (folder / "meta.json").exists():
        raise CsvImportError(f"Dataset '{did}' not found.")
    meta = DatasetMeta.model_validate(json.loads((folder / "meta.json").read_text()))
    bars = pd.read_csv(folder / "bars.csv", index_col=0, keep_default_na=False, na_values=[""])
    bars.index = pd.to_datetime(bars.index, utc=True)
    if "contract" in bars.columns:
        bars["contract"] = bars["contract"].astype(str)
    funding = None
    if (folder / "funding.csv").exists():
        funding = pd.read_csv(folder / "funding.csv", index_col=0)
        funding.index = pd.to_datetime(funding.index, utc=True)
    return meta, bars, funding


def delete_dataset(did: str) -> None:
    import shutil

    load_dataset(did)
    shutil.rmtree(get_settings().datasets_dir / did)
