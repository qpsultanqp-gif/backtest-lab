"""Performance metrics. Assumptions are returned alongside the numbers."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd


def _f(x) -> float | None:
    if x is None:
        return None
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if (math.isnan(x) or math.isinf(x)) else x


def drawdown(equity: pd.Series) -> tuple[pd.Series, pd.Series]:
    peak = equity.cummax()
    dd = equity - peak
    ddp = (equity / peak - 1) * 100
    return dd, ddp


def max_dd_duration(equity: pd.Series) -> tuple[float, str | None, str | None]:
    """Longest time (days) spent below a previous equity peak (to recovery, or to the end if unrecovered)."""
    if equity.empty:
        return 0.0, None, None
    peak = equity.cummax()
    under = equity < peak - 1e-9
    best, best_s, best_e = pd.Timedelta(0), None, None
    start = None
    prev_t = equity.index[0]
    for t, u in under.items():
        if u and start is None:
            start = prev_t
        if not u and start is not None:
            if t - start > best:
                best, best_s, best_e = t - start, start, t
            start = None
        prev_t = t
    if start is not None and equity.index[-1] - start > best:
        best, best_s, best_e = equity.index[-1] - start, start, equity.index[-1]
    return best.total_seconds() / 86400, (best_s.isoformat() if best_s is not None else None), (best_e.isoformat() if best_e is not None else None)


def trade_stats(trades: list[dict]) -> dict:
    n = len(trades)
    if n == 0:
        return {"total_trades": 0, "winning_trades": 0, "losing_trades": 0, "win_rate_pct": None, "avg_win": None,
                "avg_loss": None, "profit_factor": None, "expectancy": None, "largest_win": None, "largest_loss": None,
                "avg_trade_duration_hours": None, "avg_bars_held": None, "net_pnl": 0.0, "gross_pnl": 0.0,
                "fees": 0.0, "funding": 0.0, "slippage_cost": 0.0}
    net = np.array([t["net_pnl"] for t in trades])
    wins, losses = net[net > 0], net[net < 0]
    gp, gl = wins.sum(), -losses.sum()
    dur = [t["duration_hours"] for t in trades if t.get("duration_hours") is not None]
    return {
        "total_trades": n,
        "winning_trades": int(len(wins)),
        "losing_trades": int(len(losses)),
        "win_rate_pct": len(wins) / n * 100,
        "avg_win": _f(wins.mean()) if len(wins) else None,
        "avg_loss": _f(losses.mean()) if len(losses) else None,
        "profit_factor": _f(gp / gl) if gl > 0 else (None if gp == 0 else float("inf")),
        "expectancy": _f(net.mean()),
        "largest_win": _f(net.max()) if net.max() > 0 else None,
        "largest_loss": _f(net.min()) if net.min() < 0 else None,
        "avg_trade_duration_hours": _f(np.mean(dur)) if dur else None,
        "avg_bars_held": _f(np.mean([t["bars_held"] for t in trades])),
        "net_pnl": _f(net.sum()),
        "gross_pnl": _f(sum(t["gross_pnl"] for t in trades)),
        "fees": _f(sum(t["fees"] for t in trades)),
        "funding": _f(sum(t["funding"] for t in trades)),
        "slippage_cost": _f(sum(t["slippage_cost"] for t in trades)),
    }


def compute_metrics(equity: pd.Series, trades: list[dict], benchmark: pd.Series, position: pd.Series,
                    initial_capital: float, periods_per_year: int, risk_free_rate: float = 0.0,
                    window: tuple[pd.Timestamp | None, pd.Timestamp | None] = (None, None)) -> dict:
    ws, we = window
    eq = equity
    if ws is not None:
        eq = eq[eq.index >= ws]
    if we is not None:
        eq = eq[eq.index < we]
    if eq.empty:
        return {"error": "empty equity curve"}
    start_eq = initial_capital
    end_eq = float(eq.iloc[-1])
    ts = trade_stats(trades)
    # trade P&L vs equity reconcile (funding paid while flat is impossible; rounding only)
    total_return = (end_eq / start_eq - 1) * 100
    days = max((eq.index[-1] - eq.index[0]).total_seconds() / 86400, 1e-9)
    cagr = ((end_eq / start_eq) ** (365.25 / days) - 1) * 100 if end_eq > 0 and days >= 30 else None
    dd, ddp = drawdown(pd.concat([pd.Series([start_eq], index=[eq.index[0] - pd.Timedelta(seconds=1)]), eq]))
    dd_days, dd_from, dd_to = max_dd_duration(eq)
    daily = eq.resample("1D").last().dropna()
    daily = pd.concat([pd.Series([start_eq], index=[daily.index[0] - pd.Timedelta(days=1)]), daily])
    rets = daily.pct_change().dropna()
    rf_d = risk_free_rate / periods_per_year
    vol = _f(rets.std(ddof=1) * math.sqrt(periods_per_year) * 100) if len(rets) > 2 else None
    sharpe = sortino = None
    if len(rets) > 2 and rets.std(ddof=1) > 0:
        sharpe = _f((rets.mean() - rf_d) / rets.std(ddof=1) * math.sqrt(periods_per_year))
        downside = np.minimum(rets - rf_d, 0)
        dd_dev = math.sqrt((downside ** 2).mean())
        sortino = _f((rets.mean() - rf_d) / dd_dev * math.sqrt(periods_per_year)) if dd_dev > 0 else None
    b = benchmark
    if ws is not None:
        b = b[b.index >= ws]
    if we is not None:
        b = b[b.index < we]
    bench_ret = _f((b.iloc[-1] / initial_capital - 1) * 100) if len(b) else None
    pos = position.reindex(eq.index).fillna(0)
    longs = [t for t in trades if t["direction"] == "long"]
    shorts = [t for t in trades if t["direction"] == "short"]
    max_dd = _f(dd.min())
    return {
        "initial_capital": start_eq,
        "final_equity": end_eq,
        "net_profit": _f(end_eq - start_eq),
        "total_return_pct": _f(total_return),
        "cagr_pct": _f(cagr),
        "benchmark_return_pct": bench_ret,
        "max_drawdown": max_dd,
        "max_drawdown_pct": _f(ddp.min()),
        "max_drawdown_duration_days": _f(dd_days),
        "max_drawdown_duration_from": dd_from,
        "max_drawdown_duration_to": dd_to,
        "volatility_annual_pct": vol,
        "sharpe_ratio": sharpe,
        "sortino_ratio": sortino,
        "return_over_max_dd": _f(total_return / abs(ddp.min())) if ddp.min() < 0 else None,
        "exposure_pct": _f((pos != 0).mean() * 100),
        **{k: v for k, v in ts.items()},
        "long": trade_stats(longs),
        "short": trade_stats(shorts),
        "assumptions": {
            "returns_basis": "Daily (UTC) close-to-close returns of the mark-to-market equity curve (bar closes).",
            "periods_per_year": periods_per_year,
            "risk_free_rate_annual": risk_free_rate,
            "sharpe_formula": "mean(daily return - rf/periods) / stdev(daily return) * sqrt(periods_per_year)",
            "drawdown_basis": "Equity marked at bar closes; intrabar drawdowns are not captured.",
            "benchmark": "Buy-and-hold of the instrument's price over the same window (no costs, funding or leverage; "
                         "roll gaps excluded for rolled futures).",
            "expectancy": "Average net P&L per trade (account currency).",
        },
    }
