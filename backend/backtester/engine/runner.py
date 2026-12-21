"""Runs a full backtest request: data -> signals -> engine -> metrics (+ optional train/test or walk-forward)."""
from __future__ import annotations

import itertools
import uuid
from datetime import datetime, timezone
from typing import Literal

import numpy as np
import pandas as pd
from pydantic import BaseModel, Field

from ..data.base import SOURCE_KIND_LABELS, DataUnavailable, MarketData, ProgressFn, _noop
from ..data.service import DataRequest, load_market_data
from ..instruments import Instrument
from ..strategy.evaluator import compute_signals
from ..strategy.indicators import warmup_bars
from ..strategy.render import describe
from ..strategy.schema import Strategy, resolve_parameters
from ..timeframes import resample_ohlcv, to_delta
from .engine import Engine, EngineResult, ExecutionConfig
from .metrics import compute_metrics

MAX_RUNS = 600
OBJECTIVES = {
    "sharpe_ratio": "Sharpe ratio",
    "net_profit": "Net profit",
    "profit_factor": "Profit factor",
    "return_over_max_dd": "Return / max drawdown",
}


class ValidationConfig(BaseModel):
    mode: Literal["none", "train_test", "walk_forward"] = "none"
    train_fraction: float = Field(default=0.7, ge=0.2, le=0.9)
    folds: int = Field(default=4, ge=2, le=12)
    anchored: bool = False
    grid: dict[str, list[float]] = Field(default_factory=dict)
    objective: Literal["sharpe_ratio", "net_profit", "profit_factor", "return_over_max_dd"] = "sharpe_ratio"
    min_trades: int = Field(default=5, ge=0, le=1000)


class BacktestRequest(BaseModel):
    name: str = ""
    data: DataRequest
    strategy: Strategy
    execution: ExecutionConfig = Field(default_factory=ExecutionConfig)
    validation: ValidationConfig = Field(default_factory=ValidationConfig)


def periods_per_year(inst: Instrument, cfg: ExecutionConfig) -> int:
    if cfg.annualization != "auto":
        return int(cfg.annualization)
    return 365 if inst.venue in ("binance_usdm", "binance_coinm") or "24/7" in inst.trading_hours else 252


def _run_once(md: MarketData, inst: Instrument, strategy: Strategy, cfg: ExecutionConfig,
              trade_start=None, trade_end=None, capital=None) -> tuple[EngineResult, dict]:
    bars = md.bars
    if trade_end is not None:
        bars = bars[bars.index < trade_end]  # nothing after the window is even visible
    if strategy.mode == "zone_recovery":
        from .zone import ZoneRecoveryEngine

        eng, report = ZoneRecoveryEngine(inst, strategy, cfg).run(bars, md.funding, trade_start, trade_end, capital)
        eng.zone = report
        trades = report["cycles"]  # performance statistics are per CYCLE; legs are in the ledger
    else:
        sig = compute_signals(strategy, bars)
        eng = Engine(inst, strategy, cfg).run(bars, sig, md.funding, trade_start, trade_end, capital)
        trades = eng.trades
    m = compute_metrics(eng.equity, trades, eng.benchmark, eng.position,
                        capital if capital is not None else cfg.initial_capital,
                        periods_per_year(inst, cfg), cfg.risk_free_rate, (trade_start, trade_end))
    return eng, m


def _objective(m: dict, key: str, min_trades: int) -> float:
    if (m.get("total_trades") or 0) < min_trades:
        return -np.inf
    v = m.get(key)
    if v is None:
        return -np.inf
    return float(v) if np.isfinite(v) else 1e9


def _grid(cfg: ValidationConfig, strategy: Strategy) -> list[dict[str, float]]:
    if not cfg.grid:
        return [{}]
    for k, vals in cfg.grid.items():
        if k not in strategy.parameters:
            raise ValueError(f"Grid parameter '{k}' is not a strategy parameter. Define it under parameters and reference it as ${k}.")
        if not vals:
            raise ValueError(f"Grid parameter '{k}' has no values.")
    keys = list(cfg.grid)
    return [dict(zip(keys, combo)) for combo in itertools.product(*(cfg.grid[k] for k in keys))]


def _downsample_series(s: pd.Series, max_points: int = 4000) -> list[list]:
    if len(s) > max_points:
        step = int(np.ceil(len(s) / max_points))
        keep = s.iloc[::step]
        if keep.index[-1] != s.index[-1]:
            keep = pd.concat([keep, s.iloc[-1:]])
        s = keep
    return [[int(t.timestamp()), None if pd.isna(v) else round(float(v), 6)] for t, v in s.items()]


def _chart_bars(md: MarketData, max_bars: int = 15000) -> tuple[list[dict], str | None]:
    df = md.bars[["x_open", "x_high", "x_low", "x_close"]].rename(columns=lambda c: c[2:])
    note = None
    tf = md.meta.timeframe
    if len(df) > max_bars:
        for cand in ("15m", "30m", "1h", "2h", "4h", "6h", "12h", "1d"):
            if to_delta(cand) > to_delta(tf) and len(df) * to_delta(tf) / to_delta(cand) <= max_bars:
                df = resample_ohlcv(df, cand)
                note = f"Price chart aggregated to {cand} for display ({len(md.bars):,} bars); all calculations use {tf}."
                break
        else:
            df = resample_ohlcv(df, "1d")
            note = f"Price chart aggregated to 1d for display; calculations use {tf}."
    return [{"time": int(t.timestamp()), "open": float(r.open), "high": float(r.high), "low": float(r.low),
             "close": float(r.close)} for t, r in df.iterrows()], note


def run_backtest(req: BacktestRequest, progress: ProgressFn = _noop, provider=None) -> dict:
    started = datetime.now(timezone.utc)
    strategy = req.strategy
    data_req = req.data.model_copy(update={"timeframe": strategy.timeframe})
    md, inst = load_market_data(data_req, progress, provider)
    progress("Computing signals", 0.4)
    base = resolve_parameters(strategy)
    for ind in base.indicators:
        if ind.timeframe and to_delta(ind.timeframe) < to_delta(base.timeframe):
            raise ValueError(f"Indicator '{ind.id}' uses {ind.timeframe}, finer than the strategy timeframe {base.timeframe}.")
    warm = max([warmup_bars(i, base.timeframe) for i in base.indicators] + [1])
    if base.mode == "zone_recovery":
        warm = 1
    run_warnings = [w.model_dump() for w in md.meta.warnings]
    if len(md.bars) < warm + 20:
        raise DataUnavailable(f"Insufficient history: {len(md.bars)} bars, but the indicators need about {warm} bars "
                              "of warm-up plus room to trade. Extend the date range or shorten indicator periods.")
    if inst.venue in ("cme", "ice", "dev") and (base.stop_loss.type == "ticks" or base.take_profit.type == "ticks") and not inst.tick_size:
        raise ValueError("Tick-based stops need an instrument tick size.")

    progress("Running backtest", 0.5)
    eng, metrics = _run_once(md, inst, base, req.execution)
    if base.mode == "zone_recovery":
        z = eng.zone
        run_warnings.insert(0, {"code": "zone_recovery_risk", "severity": "warning", "message":
            f"Zone recovery increases exposure with every leg (up to {z['peak_gross_lots']:g} lots open at once in this test). "
            "A strong trend can close many winning cycles' gains in one losing cycle. Margin calls and liquidation are not "
            "modelled, so a real account could be stopped out earlier than shown."})
        if z["reached_last_leg"]:
            run_warnings.append({"code": "zone_last_leg", "severity": "warning",
                                 "message": f"{z['reached_last_leg']} cycle(s) used every leg of the lot sequence."})
    for k, v in eng.counters.items():
        if k.startswith("skipped") and v:
            run_warnings.append({"code": k, "severity": "warning", "message": {
                "skipped_min_qty": f"{v} entries skipped: computed size was below the minimum order size/step.",
                "skipped_bad_stop_level": f"{v} entries skipped: the stop level was missing or on the wrong side of price.",
                "skipped_daily_limit": f"{v} entries skipped: daily entry limit reached.",
                "skipped_min_notional": f"{v} entries skipped: order value below the exchange minimum notional.",
                "skipped_no_stop_distance": f"{v} entries skipped: stop distance unavailable (e.g. ATR warm-up).",
                "skipped_equity_depleted": f"{v} entries skipped: equity depleted.",
            }[k]})
    if eng.counters.get("conflicting_signals"):
        run_warnings.append({"code": "conflicting_signals", "severity": "info",
                             "message": f"{eng.counters['conflicting_signals']} bars had both long and short entry signals; no trade was taken."})
    if eng.max_leverage_used > 20:
        run_warnings.append({"code": "high_leverage", "severity": "warning",
                             "message": f"Peak position notional reached {eng.max_leverage_used:.1f}x equity. Margin calls and "
                                        "liquidation are NOT modelled."})
    if metrics.get("total_trades", 0) < 30 and base.mode != "zone_recovery":
        run_warnings.append({"code": "few_trades", "severity": "info",
                             "message": f"Only {metrics.get('total_trades', 0)} trades: the statistics have wide uncertainty."})
    for w in eng.warnings:
        run_warnings.append({"code": "engine", "severity": "warning", "message": w})

    validation = None
    if req.validation.mode != "none":
        progress("Running validation", 0.6)
        validation = run_validation(md, inst, strategy, req.execution, req.validation, progress)

    progress("Preparing report", 0.95)
    eq = eng.equity
    dd_pct = (eq / eq.cummax() - 1) * 100
    chart, chart_note = _chart_bars(md)
    run_id = uuid.uuid4().hex[:12]
    meta = md.meta.model_dump()
    meta["source_kind_label"] = SOURCE_KIND_LABELS.get(meta["source_kind"], meta["source_kind"])
    exec_cfg = req.execution.model_dump()
    cost_summary = {
        "commission_per_contract_per_side": req.execution.commission_per_contract,
        "fee_bps_per_side": req.execution.fee_bps,
        "slippage": f"{req.execution.slippage_value:g} {req.execution.slippage_type} per fill (stops and market orders; not on take-profit limit fills)",
        "spread": f"{req.execution.spread_value:g} {req.execution.spread_type} full spread (half per fill)" if req.execution.spread_value else "not modelled (0)",
        "funding": ("included from " + (md.meta.funding_source or "n/a")) if inst.has_funding and req.execution.include_funding and md.meta.n_funding_events else
                   ("not applicable (not a perpetual)" if not inst.has_funding else "NOT included"),
        "totals": {k: metrics.get(k) for k in ("fees", "funding", "slippage_cost")},
    }
    return {
        "id": run_id,
        "name": req.name or f"{strategy.name} - {inst.symbol} {strategy.timeframe}",
        "created_at": started.isoformat(),
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "app_version": "1.0.0",
        "synthetic_data": bool(md.meta.synthetic),
        "request": req.model_dump(),
        "instrument": inst.model_dump(),
        "data": meta,
        "strategy_readable": describe(base),
        "execution_assumptions": {
            **exec_cfg,
            "fill_rule_text": {"next_open": "Market orders fill at the open of the bar after the signal bar.",
                               "next_close": "Market orders fill at the close of the bar after the signal bar."}[req.execution.fill_rule],
            "intrabar_text": ("If stop and target are both touched in one bar, the stop is assumed to fill first."
                              if req.execution.intrabar_priority == "stop_first" else
                              "If stop and target are both touched in one bar, the target is assumed to fill first (optimistic)."),
            "gaps": "Stops/targets fill at the open when the bar opens beyond the level.",
            "margin": "Margin, liquidation and borrowing are not modelled. Equity is cash + open P&L.",
            "account_currency": eng.account_currency,
            "periods_per_year": periods_per_year(inst, req.execution),
        },
        "costs": cost_summary,
        "metrics": metrics,
        "counters": eng.counters,
        "max_leverage_used": eng.max_leverage_used,
        "warnings": run_warnings,
        "trades": eng.trades,
        "equity": _downsample_series(eq),
        "drawdown_pct": _downsample_series(dd_pct),
        "benchmark": _downsample_series(eng.benchmark),
        "chart": {"bars": chart, "note": chart_note},
        "validation": validation,
        "zone": eng.zone,
        "disclaimer": "Hypothetical backtest. Data quality, costs and fill assumptions materially affect outcomes. "
                      "Past performance does not predict future results. Not investment advice.",
    }


def run_validation(md: MarketData, inst: Instrument, strategy: Strategy, cfg: ExecutionConfig,
                   vcfg: ValidationConfig, progress: ProgressFn = _noop) -> dict:
    idx = md.bars.index
    n = len(idx)
    combos = _grid(vcfg, strategy)
    folds_spec: list[tuple[pd.Timestamp, pd.Timestamp, pd.Timestamp, pd.Timestamp]] = []
    if vcfg.mode == "train_test":
        cut = idx[int(n * vcfg.train_fraction)]
        folds_spec.append((idx[0], cut, cut, idx[-1] + to_delta(strategy.timeframe)))
    else:
        train_len = int(n * vcfg.train_fraction)
        test_len = max(1, (n - train_len) // vcfg.folds)
        for j in range(vcfg.folds):
            ts_i = train_len + j * test_len
            te_i = n if j == vcfg.folds - 1 else ts_i + test_len
            tr_s = 0 if vcfg.anchored else max(0, ts_i - train_len)
            folds_spec.append((idx[tr_s], idx[ts_i], idx[ts_i],
                               idx[te_i] if te_i < n else idx[-1] + to_delta(strategy.timeframe)))
    total_runs = len(combos) * len(folds_spec) + len(folds_spec)
    if total_runs > MAX_RUNS:
        raise ValueError(f"The grid needs {total_runs} backtests (limit {MAX_RUNS}). Reduce parameter values or folds.")
    folds = []
    oos_trades: list[dict] = []
    oos_equity_parts: list[pd.Series] = []
    capital = cfg.initial_capital
    done = 0
    for fi, (trs, tre, tss, tse) in enumerate(folds_spec):
        scored = []
        for combo in combos:
            s_c = resolve_parameters(strategy, combo)
            _, m = _run_once(md, inst, s_c, cfg, trs, tre, cfg.initial_capital)
            scored.append((combo, _objective(m, vcfg.objective, vcfg.min_trades), m))
            done += 1
            progress(f"Validation: fold {fi + 1}/{len(folds_spec)}, {done}/{total_runs} runs", 0.6 + 0.3 * done / total_runs)
        best_combo, best_score, best_is = max(scored, key=lambda x: x[1])
        no_valid = not np.isfinite(best_score)
        s_best = resolve_parameters(strategy, best_combo)
        eng, m_oos = _run_once(md, inst, s_best, cfg, tss, tse, capital)
        done += 1
        part = eng.equity[(eng.equity.index >= tss) & (eng.equity.index < tse)]
        if len(part):
            capital = float(part.iloc[-1])
            oos_equity_parts.append(part)
        for t in eng.trades:
            oos_trades.append(dict(t, fold=fi + 1))
        keep = ("net_profit", "total_return_pct", "sharpe_ratio", "max_drawdown_pct", "profit_factor", "total_trades", "win_rate_pct")
        folds.append({
            "fold": fi + 1,
            "train": [trs.isoformat(), tre.isoformat()],
            "test": [tss.isoformat(), tse.isoformat()],
            "best_params": best_combo,
            "selection_note": "No combination met the minimum-trades rule; first combination used." if no_valid else "",
            "in_sample": {k: best_is.get(k) for k in keep},
            "out_of_sample": {k: m_oos.get(k) for k in keep},
            "grid_results": [{"params": c, "objective": (None if not np.isfinite(sc) else sc),
                              **{k: mm.get(k) for k in ("net_profit", "sharpe_ratio", "total_trades")}} for c, sc, mm in scored],
        })
    oos_eq = pd.concat(oos_equity_parts) if oos_equity_parts else pd.Series(dtype=float)
    oos_metrics = None
    if len(oos_eq):
        oos_eq = oos_eq[~oos_eq.index.duplicated(keep="last")]
        pos = pd.Series(0.0, index=oos_eq.index)
        bench = pd.Series(cfg.initial_capital, index=oos_eq.index)
        oos_metrics = compute_metrics(oos_eq, oos_trades, bench, pos, cfg.initial_capital, periods_per_year(inst, cfg),
                                      cfg.risk_free_rate)
        oos_metrics["benchmark_return_pct"] = None
        oos_metrics["exposure_pct"] = None
    return {
        "mode": vcfg.mode,
        "objective": OBJECTIVES[vcfg.objective],
        "combinations_tested": len(combos),
        "folds": folds,
        "oos_metrics": oos_metrics,
        "oos_trades": oos_trades,
        "oos_equity": _downsample_series(oos_eq) if len(oos_eq) else [],
        "warning": (f"{len(combos)} parameter combinations were tried on in-sample data. Choosing the best of many "
                    "combinations overfits: expect out-of-sample results to be worse than in-sample, and treat even "
                    "out-of-sample results as optimistic if you iterate on them repeatedly.") if len(combos) > 1 else
                   "No parameter grid: the same parameters are evaluated in- and out-of-sample (no optimisation).",
    }
