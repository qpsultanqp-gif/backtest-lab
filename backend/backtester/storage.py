"""JSON file storage for runs and saved strategies (local, single-user)."""
from __future__ import annotations

import csv
import io
import json
import re
import uuid
from datetime import datetime, timezone

from .config import get_settings

ID_RE = re.compile(r"^[a-f0-9]{8,32}$")


def _check(i: str) -> str:
    if not ID_RE.match(i):
        raise KeyError("invalid id")
    return i


SUMMARY_KEYS = ("net_profit", "total_return_pct", "max_drawdown_pct", "sharpe_ratio", "profit_factor",
                "total_trades", "win_rate_pct", "benchmark_return_pct")


def save_run(run: dict) -> None:
    d = get_settings().runs_dir
    (d / f"{run['id']}.json").write_text(json.dumps(run, default=str))
    summary = {
        "id": run["id"], "name": run["name"], "created_at": run["created_at"],
        "instrument_id": run["instrument"]["id"], "symbol": run["instrument"]["symbol"],
        "timeframe": run["data"]["timeframe"], "first_bar": run["data"]["first_bar"], "last_bar": run["data"]["last_bar"],
        "source": run["data"]["source_kind_label"], "synthetic": run["synthetic_data"],
        "strategy_name": run["request"]["strategy"]["name"], "validation": (run.get("validation") or {}).get("mode"),
        "metrics": {k: run["metrics"].get(k) for k in SUMMARY_KEYS},
    }
    (d / f"{run['id']}.summary.json").write_text(json.dumps(summary, default=str))


def list_runs() -> list[dict]:
    out = []
    for p in get_settings().runs_dir.glob("*.summary.json"):
        try:
            out.append(json.loads(p.read_text()))
        except Exception:
            continue
    return sorted(out, key=lambda r: r["created_at"], reverse=True)


def get_run(rid: str) -> dict:
    p = get_settings().runs_dir / f"{_check(rid)}.json"
    if not p.exists():
        raise KeyError(rid)
    return json.loads(p.read_text())


def delete_run(rid: str) -> None:
    d = get_settings().runs_dir
    for p in (d / f"{_check(rid)}.json", d / f"{rid}.summary.json"):
        if p.exists():
            p.unlink()


TRADE_COLUMNS = ["id", "fold", "direction", "entry_time", "entry_price", "exit_time", "exit_price", "qty", "contracts", "rolls",
                 "entry_reason", "exit_reason", "initial_stop", "initial_target", "bars_held", "duration_hours",
                 "gross_pnl", "fees", "funding", "slippage_cost", "net_pnl", "return_pct", "mae", "mfe"]


def trades_csv(trades: list[dict]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=TRADE_COLUMNS, extrasaction="ignore")
    w.writeheader()
    for t in trades:
        w.writerow(t)
    return buf.getvalue()


def summary_csv(runs: list[dict]) -> str:
    buf = io.StringIO()
    keys = ["run_id", "name", "created_at", "instrument", "timeframe", "first_bar", "last_bar", "data_source",
            "synthetic_data", "strategy", "fill_rule", "fee_bps", "commission_per_contract", "slippage", "funding_included"]
    mkeys = ["initial_capital", "final_equity", "net_profit", "gross_pnl", "fees", "funding", "slippage_cost",
             "total_return_pct", "cagr_pct", "benchmark_return_pct", "total_trades", "win_rate_pct", "avg_win", "avg_loss",
             "profit_factor", "expectancy", "largest_win", "largest_loss", "avg_trade_duration_hours",
             "max_drawdown", "max_drawdown_pct", "max_drawdown_duration_days", "volatility_annual_pct",
             "sharpe_ratio", "sortino_ratio", "exposure_pct"]
    w = csv.writer(buf)
    w.writerow(keys + mkeys + ["long_trades", "long_net_pnl", "short_trades", "short_net_pnl"])
    for r in runs:
        ex = r["request"]["execution"]
        m = r["metrics"]
        w.writerow([r["id"], r["name"], r["created_at"], r["instrument"]["id"], r["data"]["timeframe"],
                    r["data"]["first_bar"], r["data"]["last_bar"], r["data"]["source_kind_label"], r["synthetic_data"],
                    r["request"]["strategy"]["name"], ex["fill_rule"], ex["fee_bps"], ex["commission_per_contract"],
                    f"{ex['slippage_value']} {ex['slippage_type']}", r["costs"]["funding"]]
                   + [m.get(k) for k in mkeys]
                   + [m["long"]["total_trades"], m["long"]["net_pnl"], m["short"]["total_trades"], m["short"]["net_pnl"]])
    return buf.getvalue()


# ---------- saved strategies ----------
def save_strategy(strategy: dict, sid: str | None = None) -> dict:
    sid = _check(sid) if sid else uuid.uuid4().hex[:12]
    rec = {"id": sid, "saved_at": datetime.now(timezone.utc).isoformat(), "strategy": strategy}
    (get_settings().strategies_dir / f"{sid}.json").write_text(json.dumps(rec, indent=2))
    return rec


def list_strategies() -> list[dict]:
    out = []
    for p in get_settings().strategies_dir.glob("*.json"):
        try:
            out.append(json.loads(p.read_text()))
        except Exception:
            continue
    return sorted(out, key=lambda r: r["saved_at"], reverse=True)


def delete_strategy(sid: str) -> None:
    p = get_settings().strategies_dir / f"{_check(sid)}.json"
    if p.exists():
        p.unlink()
