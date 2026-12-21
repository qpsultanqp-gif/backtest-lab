"""Deterministic 'smart insights' for a finished run (no AI key needed). Neutral, factual observations only."""
from __future__ import annotations


def _n(x, d=0.0):
    return x if isinstance(x, (int, float)) and x == x else d


def run_insights(run: dict) -> list[dict]:
    m = run.get("metrics", {})
    out: list[dict] = []

    def add(level: str, title: str, text: str):
        out.append({"level": level, "title": title, "text": text})

    zone = run.get("zone")
    trades = zone["cycles"] if zone else run.get("trades", [])
    n = _n(m.get("total_trades"))
    ccy = run.get("execution_assumptions", {}).get("account_currency", "")
    if run.get("synthetic_data"):
        add("warn", "Synthetic data", "This run used the synthetic development fixture. The numbers describe a random walk, not a market.")
    if n == 0:
        add("warn", "No trades", "The rules never triggered in this period. Check the conditions, the timeframe and the date range.")
        return out
    if zone:
        nl = len(zone.get("qty_per_leg", []))
        last = zone.get("reached_last_leg", 0)
        worst = zone.get("worst_cycle")
        wins = [c["net_pnl"] for c in trades if c["net_pnl"] > 0]
        avgw = sum(wins) / len(wins) if wins else 0
        add("warn" if last else "info", "Cycle depth", f"{int(n)} cycles; {last} reached all {nl} legs. Legs used: "
            + ", ".join(f"{k} legs x{v}" for k, v in zone.get("legs_histogram", {}).items() if v) + ".")
        if worst is not None and worst < 0 and avgw > 0:
            add("warn", "Worst cycle vs typical win", f"The worst cycle lost {abs(worst):,.2f} {ccy}, about {abs(worst) / avgw:,.0f}x "
                "an average winning cycle. This is the typical risk of sequence-sized recovery systems.")
        one = [c for c in trades if c.get("legs") == 1 and c.get("exit_reason") == "cycle_take_profit"]
        if one:
            g = sum(c["gross_pnl"] for c in one) / len(one)
            cost = sum(c["fees"] + c.get("slippage_cost", 0) for c in one) / len(one)
            if cost >= g > 0:
                add("warn", "Take profit smaller than costs", f"A 1-leg cycle that reaches take profit gains {g:,.2f} {ccy} on average but pays "
                    f"{cost:,.2f} {ccy} in fees and slippage, so even winning cycles lose. Lower costs or a wider gap/take profit change this.")
        if zone.get("bars_wider_than_gap_pct", 0) > 20:
            add("warn", "Timeframe too coarse for the gap", f"{zone['bars_wider_than_gap_pct']:.0f}% of bars are wider than the recovery gap. "
                "Re-run on 1m bars for a more reliable result.")
        add("info", "Peak exposure", f"Up to {zone.get('peak_gross_lots', 0):g} lots open at once (net {zone.get('peak_net_lots', 0):g} lots); "
            f"peak open notional {zone.get('peak_notional_to_equity', 0):.1f}x equity; lowest equity {zone.get('min_equity', 0):,.2f} {ccy}.")
    if n < 30:
        add("warn", "Small sample", f"Only {int(n)} trades. Win rate and profit factor can change a lot with a few more trades; "
                                     "test a longer period or other markets before drawing conclusions.")
    gross = _n(m.get("gross_pnl"))
    costs = _n(m.get("fees")) + _n(m.get("slippage_cost"))
    if gross > 0 and costs > 0:
        share = costs / gross * 100
        add("warn" if share > 50 else "info", "Cost drag",
            f"Fees and slippage were about {share:.0f}% of gross profit ({costs:,.2f} {ccy}). "
            + ("Results are highly sensitive to cost assumptions." if share > 50 else "Try doubling slippage to test sensitivity."))
    elif gross <= 0 < costs:
        add("info", "Costs", f"Gross P&L was already negative before {costs:,.2f} {ccy} of fees and slippage.")
    fund = _n(m.get("funding"))
    if abs(fund) > 0 and abs(_n(m.get("net_profit"))) > 0:
        add("info", "Funding", f"Funding contributed {fund:+,.2f} {ccy} ({'received' if fund > 0 else 'paid'}) on perpetual positions.")
    wins = sorted([t["net_pnl"] for t in trades if t["net_pnl"] > 0], reverse=True)
    net = _n(m.get("net_profit"))
    if net > 0 and len(wins) >= 3:
        top = sum(wins[:3])
        if top > net * 0.6:
            add("warn", "Concentrated results", f"The 3 best trades made {top / net * 100:.0f}% of the net result. "
                                               "Removing a few outliers could change the picture.")
    lg, sh = m.get("long") or {}, m.get("short") or {}
    if lg.get("total_trades") and sh.get("total_trades"):
        if (_n(lg.get("net_pnl")) > 0) != (_n(sh.get("net_pnl")) > 0):
            better = "long" if _n(lg.get("net_pnl")) > _n(sh.get("net_pnl")) else "short"
            add("info", "Long vs short", f"The {better} side carried the result; the other side lost "
                                         f"{min(_n(lg.get('net_pnl')), _n(sh.get('net_pnl'))):,.2f} {ccy}.")
    aw, al = _n(m.get("avg_win")), abs(_n(m.get("avg_loss")))
    if aw and al:
        add("info", "Payoff profile", f"Average win is {aw / al:.2f}x the average loss with a {_n(m.get('win_rate_pct')):.1f}% win rate.")
    bench, ret, expo = m.get("benchmark_return_pct"), _n(m.get("total_return_pct")), _n(m.get("exposure_pct"))
    if isinstance(bench, (int, float)):
        add("info", "Versus buy & hold", f"Strategy {ret:+.2f}% vs buy & hold {bench:+.2f}% while in the market {expo:.0f}% of the time "
                                         "(buy & hold excludes costs).")
    dd = abs(_n(m.get("max_drawdown_pct")))
    if dd > 0 and ret > 0 and dd > ret:
        add("warn", "Drawdown vs return", f"Max drawdown ({dd:.1f}%) was larger than the total return ({ret:.1f}%).")
    reasons: dict[str, int] = {}
    for t in trades:
        reasons[t["exit_reason"]] = reasons.get(t["exit_reason"], 0) + 1
    if reasons:
        top_r = max(reasons, key=reasons.get)
        add("info", "How trades ended", ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in sorted(reasons.items(), key=lambda x: -x[1]))
            + f". Most common: {top_r.replace('_', ' ')}.")
    v = run.get("validation")
    if v and v.get("folds"):
        is_s = [f["in_sample"].get("sharpe_ratio") for f in v["folds"] if isinstance(f["in_sample"].get("sharpe_ratio"), (int, float))]
        oos = (v.get("oos_metrics") or {}).get("sharpe_ratio")
        if is_s and isinstance(oos, (int, float)):
            avg = sum(is_s) / len(is_s)
            lvl = "warn" if oos < avg * 0.5 else "info"
            add(lvl, "In- vs out-of-sample", f"Average in-sample Sharpe {avg:.2f} vs combined out-of-sample {oos:.2f} "
                                             f"across {len(v['folds'])} fold(s) and {v['combinations_tested']} parameter set(s).")
    dw = [w for w in run.get("warnings", []) if w.get("severity") == "warning"]
    if dw:
        add("warn", "Data & run warnings", f"{len(dw)} warning(s) - review them in the report before trusting the numbers.")
    return out
