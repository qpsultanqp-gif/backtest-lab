"""Zone Recovery (hedged, sequence-sized) cycle engine.

A cycle:
  * Leg 1 opens (long by default) at the start price A. The lower line is B = A - gap.
  * Whenever the most recent leg is long and price falls to B, a SHORT leg opens; whenever the most recent
    leg is short and price rises to A, a LONG leg opens. Earlier legs stay open (hedged). Leg sizes follow
    the lot sequence (e.g. 0.01, 0.02, 0.04 ...).
  * When price reaches the upper TakeProfit (A + tp) or the lower TakeProfit (B - tp), ALL legs close
    together and the cycle ends.
  * If the trigger for a leg beyond the sequence is hit, the cycle is closed there (default) or held.

Intrabar order (bars only give open/high/low/close): the price is assumed to travel
open -> low -> high -> close on an up bar (close >= open) and open -> high -> low -> close on a down bar,
crossing every level on the way. A gap between the previous close and this open fills any crossed level
at the open. Finer timeframes make this assumption matter less. Stop-type entries and stop-outs pay
slippage; take-profit closes are limit fills at the level (or better on a gap).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from ..instruments import Instrument
from ..strategy.schema import Strategy, ZoneRecoveryConfig
from ..timeframes import to_delta
from .engine import Engine, EngineResult, ExecutionConfig, _round_qty


@dataclass
class Leg:
    n: int
    d: int
    qty: float
    lots: float
    price: float
    time: pd.Timestamp
    bar: int
    fees: float = 0.0
    funding: float = 0.0
    slip: float = 0.0


@dataclass
class Cycle:
    id: int
    start_time: pd.Timestamp
    start_bar: int
    A: float
    B: float
    first_dir: int
    equity_at_start: float
    legs: list[Leg] = field(default_factory=list)
    max_legs: int = 0
    peak_gross_lots: float = 0.0
    peak_net_lots: float = 0.0
    worst_open_pnl: float = 0.0
    peak_notional: float = 0.0
    gap: float = 0.0
    tp: float = 0.0
    trail: float = 0.0
    trail_dir: int = 0          # +1 after crossing the upper TP, -1 after the lower TP, 0 = not trailing
    trail_floor: float = 0.0    # the TP level that was crossed
    peak: float = 0.0
    tp_touched_at: float = 0.0


class ZoneRecoveryEngine:
    def __init__(self, instrument: Instrument, strategy: Strategy, cfg: ExecutionConfig):
        if strategy.zone_recovery is None:
            raise ValueError("strategy has no zone recovery settings")
        if instrument.is_inverse:
            raise ValueError("Zone recovery mode supports linear contracts only (not COIN-M inverse contracts).")
        self.inst, self.s, self.cfg = instrument, strategy, cfg
        self.z: ZoneRecoveryConfig = strategy.zone_recovery
        self.h = Engine(instrument, strategy, cfg)  # money helpers: pnl, fee, adverse slippage, notional
        self.ps = self.z.point_size or instrument.tick_size or 0.01
        self.gap = self.z.gap_points * self.ps
        self.tp = self.z.take_profit_points * self.ps
        mult = float(instrument.contract_multiplier or 1.0)
        step = instrument.qty_step if instrument.qty_step else (1.0 if instrument.venue in ("cme", "ice") else None)
        self.qtys: list[float] = []
        self.warnings: list[str] = []
        for lots in self.z.lot_sequence:
            raw = lots * self.z.units_per_lot / mult
            q = _round_qty(raw, step)
            if abs(q - raw) > 1e-9 * max(1.0, raw):
                self.warnings.append(f"{lots:g} lots = {raw:g} {instrument.qty_unit} was rounded to {q:g} (exchange step {step}).")
            self.qtys.append(q)
        if self.qtys[0] <= 0 or (instrument.min_qty and self.qtys[0] < instrument.min_qty - 1e-12):
            raise ValueError(f"The first leg ({self.z.lot_sequence[0]:g} lots = {self.z.lot_sequence[0] * self.z.units_per_lot / mult:g} "
                             f"{instrument.qty_unit}) is below {instrument.symbol}'s minimum order size ({instrument.min_qty}). "
                             "Change 'units per lot' or the lot sequence, or pick another instrument.")

    def run(self, bars: pd.DataFrame, funding: pd.DataFrame | None, trade_start=None, trade_end=None,
            initial_capital: float | None = None) -> tuple[EngineResult, dict]:
        z, h, cfg = self.z, self.h, self.cfg
        idx = bars.index
        n = len(bars)
        O, H, L, C = (bars[f"x_{k}"].to_numpy(float) for k in ("open", "high", "low", "close"))
        tf = to_delta(self.s.timeframe)
        win = np.ones(n, dtype=bool)
        if trade_start is not None:
            win &= idx >= trade_start
        if trade_end is not None:
            win &= idx < trade_end
        last_bar = int(np.where(win)[0][-1]) if win.any() else -1

        fund_by_bar: dict[int, list[tuple[float, float]]] = {}
        if cfg.include_funding and funding is not None and len(funding) and self.inst.has_funding:
            pos_ = idx.searchsorted(funding.index, side="right") - 1
            for k, (ft, row) in enumerate(funding.iterrows()):
                b = int(pos_[k])
                if 0 <= b < n and ft < idx[b] + tf:
                    mark = row.get("mark_price")
                    fund_by_bar.setdefault(b, []).append((float(row["rate"]), float(mark) if mark is not None and not pd.isna(mark) and float(mark) > 0 else float("nan")))

        # --- prior-completed-day statistics (no look-ahead): ATR and trend, keyed by each bar's UTC date
        day = idx.normalize()
        need_daily = z.gap_mode == "atr" or (z.first_direction == "trend" and z.trend_timeframe == "1d")
        atr_bar = trend_bar = None
        if need_daily:
            dly = pd.DataFrame({"h": bars["high"].to_numpy(float), "l": bars["low"].to_numpy(float), "c": bars["close"].to_numpy(float)},
                               index=idx).groupby(day).agg(h=("h", "max"), l=("l", "min"), c=("c", "last"))
            pc = dly["c"].shift(1)
            trng = pd.concat([dly["h"] - dly["l"], (dly["h"] - pc).abs(), (dly["l"] - pc).abs()], axis=1).max(axis=1)
            atr_d = trng.rolling(z.atr_days, min_periods=z.atr_days).mean().shift(1)   # known at the start of each day
            ema_d = dly["c"].ewm(span=z.trend_days, adjust=False, min_periods=z.trend_days).mean()
            trend_d = np.sign(dly["c"] - ema_d).shift(1)
            atr_bar = atr_d.reindex(day).to_numpy(float)
            trend_bar = trend_d.reindex(day).to_numpy(float)
        if z.first_direction == "trend" and z.trend_timeframe != "1d":
            htf = to_delta(z.trend_timeframe)
            c_h = bars["close"].astype(float).groupby(idx.floor(htf)).last()
            ema_h = c_h.ewm(span=z.trend_days, adjust=False, min_periods=z.trend_days).mean()
            sig = np.sign(c_h - ema_h).to_numpy(float)
            # a candle is usable from its close onwards: last candle with start + htf <= this bar's open
            k = (c_h.index + htf).searchsorted(idx, side="right") - 1
            trend_bar = np.where(k >= 0, sig[np.maximum(k, 0)], np.nan)
        start_ok = np.ones(n, dtype=bool)
        if z.start_hours is not None or z.no_start_weekdays:
            loc = idx.tz_convert(z.start_tz)
            hh = np.asarray(loc.hour + loc.minute / 60.0, dtype=float)
            if z.start_hours is not None:
                a_, b_ = z.start_hours
                start_ok &= ((hh >= a_) & (hh < b_)) if a_ < b_ else ((hh >= a_) | (hh < b_))
            if z.no_start_weekdays:
                start_ok &= ~np.isin(np.asarray(loc.weekday), z.no_start_weekdays)

        capital = float(initial_capital if initial_capital is not None else cfg.initial_capital)
        cash = capital
        cyc: Cycle | None = None
        cycles_done: list[dict] = []
        leg_rows: list[dict] = []
        equity = np.full(n, np.nan)
        netpos = np.zeros(n)
        eq_low = np.full(n, np.nan)   # equity at each bar's worst price for the open legs
        counters = {"cycles": 0, "cycles_take_profit": 0, "cycles_stopped": 0, "cycles_open_at_end": 0, "legs": 0,
                    "skipped_equity_depleted": 0, "gap_fills": 0}
        ruined = False
        armed = True  # a new cycle may start
        next_id = 1
        funding_total = 0.0
        max_lev = 0.0
        min_equity = capital
        path_note_needed = False

        def open_pnl(price: float) -> float:
            return sum(h.pnl(l.d, l.qty, l.price, price) for l in cyc.legs) if cyc else 0.0

        def cycle_params(i: int) -> tuple[int, float, float] | None:
            if z.first_direction == "trend":
                tr = trend_bar[i]
                if np.isnan(tr):
                    return None
                d = 1 if tr >= 0 else -1
            else:
                d = 1 if z.first_direction == "long" else -1
            if z.gap_mode == "atr":
                a = atr_bar[i]
                if np.isnan(a) or a <= 0:
                    return None
                return d, z.gap_atr_mult * a, z.tp_atr_mult * a, z.trail_atr_mult * a
            return d, self.gap, self.tp, z.trail_points * self.ps

        def start_cycle(i: int, raw_level: float, gapped: bool) -> None:
            nonlocal cyc, cash, next_id
            prm = cycle_params(i)
            if prm is None:
                return
            d, gap, tpd, trl = prm
            A = raw_level if d > 0 else raw_level + gap
            B = A - gap
            cyc = Cycle(id=next_id, start_time=idx[i], start_bar=i, A=A, B=B, first_dir=d, equity_at_start=cash, gap=gap, tp=tpd, trail=trl)
            next_id += 1
            add_leg(i, d, raw_level, gapped)

        def add_leg(i: int, d: int, raw: float, gapped: bool) -> None:
            nonlocal cash, max_lev
            k = len(cyc.legs)
            q = self.qtys[k]
            px = h.adverse(raw, d)
            f = h.fee(q, px)
            cash -= f
            if gapped:
                counters["gap_fills"] += 1
            cyc.legs.append(Leg(n=k + 1, d=d, qty=q, lots=z.lot_sequence[k], price=px, time=idx[i], bar=i, fees=f,
                                slip=abs(px - raw) * q * h.mult))
            counters["legs"] += 1
            cyc.max_legs = max(cyc.max_legs, len(cyc.legs))
            gross = sum(l.lots for l in cyc.legs)
            net = sum(l.d * l.lots for l in cyc.legs)
            cyc.peak_gross_lots = max(cyc.peak_gross_lots, gross)
            cyc.peak_net_lots = max(cyc.peak_net_lots, abs(net))
            notional = sum(h.notional(l.qty, raw) for l in cyc.legs)
            cyc.peak_notional = max(cyc.peak_notional, notional)
            eq = cash + open_pnl(raw)
            if eq > 0:
                max_lev = max(max_lev, notional / eq)

        def close_cycle(i: int, raw: float, reason: str, limit: bool) -> None:
            nonlocal cash, cyc, armed
            gross_total = fees_total = fund_total = slip_total = 0.0
            for l in cyc.legs:
                px = raw if limit else h.adverse(raw, -l.d)
                g = h.pnl(l.d, l.qty, l.price, px)
                f = h.fee(l.qty, px)
                cash += g - f
                l.fees += f
                l.slip += abs(px - raw) * l.qty * h.mult
                gross_total += g
                fees_total += l.fees
                fund_total += l.funding
                slip_total += l.slip
                leg_rows.append({
                    "id": len(leg_rows) + 1, "cycle": cyc.id, "leg": l.n, "fold": None,
                    "direction": "long" if l.d > 0 else "short", "lots": l.lots,
                    "entry_time": l.time.isoformat(), "entry_price": l.price, "exit_time": idx[i].isoformat(), "exit_price": px,
                    "qty": l.qty, "contracts": "", "rolls": 0, "entry_reason": f"zone leg {l.n}", "exit_reason": reason,
                    "initial_stop": None, "initial_target": None, "bars_held": i - l.bar + 1,
                    "duration_hours": (idx[i] - l.time).total_seconds() / 3600,
                    "gross_pnl": g, "fees": l.fees, "funding": l.funding, "slippage_cost": l.slip,
                    "net_pnl": g - l.fees + l.funding, "return_pct": None, "mae": 0.0, "mfe": 0.0,
                })
            net = gross_total - fees_total + fund_total
            counters["cycles"] += 1
            if reason == "cycle_take_profit":
                counters["cycles_take_profit"] += 1
            elif reason == "trailing_stop":
                counters["cycles_take_profit"] += 1
            elif reason in ("max_legs_stop", "cycle_loss_stop", "cycle_time_stop"):
                counters["cycles_stopped"] += 1
            elif reason == "end_of_data":
                counters["cycles_open_at_end"] += 1
            cycles_done.append({
                "id": cyc.id, "direction": "long" if cyc.first_dir > 0 else "short",
                "entry_time": cyc.start_time.isoformat(), "exit_time": idx[i].isoformat(),
                "duration_hours": (idx[i] - cyc.start_time).total_seconds() / 3600, "bars_held": i - cyc.start_bar + 1,
                "legs": cyc.max_legs, "peak_gross_lots": round(cyc.peak_gross_lots, 6), "peak_net_lots": round(cyc.peak_net_lots, 6),
                "peak_notional": cyc.peak_notional, "worst_open_pnl": cyc.worst_open_pnl,
                "upper_line": cyc.A, "lower_line": cyc.B, "gap": cyc.gap, "tp": cyc.tp, "trailed": cyc.trail_dir != 0,
                "beyond_tp": (abs(raw - cyc.tp_touched_at) if cyc.trail_dir else 0.0), "exit_reason": reason, "exit_price": raw,
                "gross_pnl": gross_total, "fees": fees_total, "funding": fund_total, "slippage_cost": slip_total,
                "net_pnl": net, "return_pct": net / cyc.equity_at_start * 100 if cyc.equity_at_start > 0 else None,
            })
            cyc = None
            if not z.restart or (z.max_cycles and counters["cycles"] >= z.max_cycles):
                armed = False

        def process(i: int, a: float, b: float, gap_seg: bool) -> None:
            """Move price from a to b, firing every level crossed, in order."""
            nonlocal path_note_needed
            if a == b and not gap_seg:
                return
            up = b > a
            cur = a
            for _ in range(60):
                if cyc is not None and cyc.trail_dir:
                    # trailing after a TakeProfit cross: favourable moves raise the stop, adverse moves may hit it
                    fav = (up and cyc.trail_dir > 0) or ((not up) and cyc.trail_dir < 0)
                    if fav:
                        cyc.peak = max(cyc.peak, b) if cyc.trail_dir > 0 else min(cyc.peak, b)
                        return
                    stop = cyc.peak - cyc.trail if cyc.trail_dir > 0 else cyc.peak + cyc.trail
                    if z.trail_lock_tp:
                        stop = max(stop, cyc.trail_floor) if cyc.trail_dir > 0 else min(stop, cyc.trail_floor)
                    hit = (b <= stop <= cur and b < cur) if cyc.trail_dir > 0 else (cur <= stop <= b and b > cur)
                    if hit or (gap_seg and ((cyc.trail_dir > 0 and b <= stop) or (cyc.trail_dir < 0 and b >= stop))):
                        close_cycle(i, b if gap_seg else stop, "trailing_stop", limit=False)
                        cur = stop
                        continue  # flat now; a new cycle may start on a later bar
                    return
                levels: list[tuple[float, str]] = []
                if cyc is None:
                    if armed and z.start == "price_level" and not ruined and win[i]:
                        levels.append((float(z.entry_level), "start"))
                else:
                    last = cyc.legs[-1].d
                    upper_tp, lower_tp = cyc.A + cyc.tp, cyc.B - cyc.tp
                    if up:
                        levels.append((upper_tp, "tp"))
                        if last < 0:
                            levels.append((cyc.A, "trigger"))
                    else:
                        levels.append((lower_tp, "tp"))
                        if last > 0:
                            levels.append((cyc.B, "trigger"))
                if up:
                    hits = [(p, k) for p, k in levels if cur < p <= b]
                    hits.sort(key=lambda x: x[0])
                else:
                    hits = [(p, k) for p, k in levels if b <= p < cur]
                    hits.sort(key=lambda x: -x[0])
                if not hits:
                    return
                p, kind = hits[0]
                fill = b if gap_seg else p  # a gap fills at the bar's open
                if kind == "start":
                    start_cycle(i, fill, gap_seg)
                elif kind == "tp":
                    if z.trail_after_tp:
                        cyc.trail_dir = 1 if up else -1
                        cyc.trail_floor = p
                        cyc.peak = fill
                        cyc.tp_touched_at = p
                    else:
                        close_cycle(i, fill, "cycle_take_profit", limit=True)
                else:
                    if len(cyc.legs) < len(self.qtys):
                        add_leg(i, 1 if up else -1, fill, gap_seg)
                        if not gap_seg and len(levels) > 1:
                            path_note_needed = True
                    elif z.after_max_legs == "close_cycle":
                        close_cycle(i, fill, "max_legs_stop", limit=False)
                    else:
                        # hold: nothing more to open; only take-profits remain
                        pass
                # continue past this level (a gap fills every crossed level at the open, in order)
                cur = p

        prev_close = None
        for i in range(n):
            if i > last_bar:
                equity[i] = equity[i - 1] if i else capital
                continue
            # funding on all open legs (held through the funding timestamp)
            if cyc is not None:
                for rate, mark in fund_by_bar.get(i, []):
                    m = mark if not np.isnan(mark) else O[i]
                    for l in cyc.legs:
                        pay = -l.d * h.notional(l.qty, m) * rate
                        l.funding += pay
                        cash += pay
                        funding_total += pay
            # immediate start at this bar's open
            if cyc is None and armed and z.start == "immediate" and win[i] and not ruined and start_ok[i]:
                start_cycle(i, O[i], False)
            elif prev_close is not None and win[i]:
                process(i, prev_close, O[i], gap_seg=True)
            if win[i]:
                pts = [O[i], L[i], H[i], C[i]] if C[i] >= O[i] else [O[i], H[i], L[i], C[i]]
                for a, b in zip(pts[:-1], pts[1:]):
                    process(i, a, b, gap_seg=False)
            eq_worst = np.inf
            if cyc is not None:
                worst_px = L[i] if sum(l.d * l.qty for l in cyc.legs) > 0 else H[i]
                cyc.worst_open_pnl = min(cyc.worst_open_pnl, open_pnl(worst_px))
                eq_worst = cash + open_pnl(worst_px)
                # risk stops are checked at the bar's worst price (stop order) and close at the bar close otherwise
                if z.cycle_stop_pct and cyc.equity_at_start > 0:
                    lim = -cyc.equity_at_start * z.cycle_stop_pct / 100
                    if open_pnl(worst_px) <= lim:
                        # find the price where the loss limit is hit (open P&L is linear in price)
                        net_q = sum(l.d * l.qty for l in cyc.legs) * h.mult
                        px_hit = C[i]
                        if net_q != 0:
                            base = open_pnl(0.0)
                            px_hit = (lim - base) / net_q
                            lo_, hi_ = min(O[i], worst_px), max(O[i], worst_px)
                            px_hit = min(max(px_hit, lo_), hi_)
                            if (net_q > 0 and O[i] <= px_hit) or (net_q < 0 and O[i] >= px_hit):
                                px_hit = O[i]  # gapped through the limit
                        close_cycle(i, px_hit, "cycle_loss_stop", limit=False)
                if cyc is not None and z.max_cycle_hours and (idx[i] + tf - cyc.start_time).total_seconds() / 3600 >= z.max_cycle_hours:
                    close_cycle(i, C[i], "cycle_time_stop", limit=False)
            eq = cash + (open_pnl(C[i]) if cyc else 0.0)
            min_equity = min(min_equity, eq)
            if eq <= 0 and not ruined:
                ruined = True
                self.warnings.append(f"Equity reached zero at {idx[i]}: the open cycle was closed and trading stopped "
                                     "(margin calls/liquidation would have happened earlier in reality).")
                if cyc is not None:
                    close_cycle(i, C[i], "equity_depleted", limit=False)
                armed = False
                eq = cash
            if i == last_bar and cyc is not None:
                close_cycle(i, C[i], "end_of_data" if i == n - 1 else "window_end", limit=False)
                eq = cash
            equity[i] = eq
            eq_low[i] = min(eq, eq_worst)
            netpos[i] = sum(l.d * l.qty for l in cyc.legs) if cyc else 0.0
            prev_close = C[i]

        traded = win.copy()
        gref = float(np.median([c["gap"] for c in cycles_done])) if (z.gap_mode == "atr" and cycles_done) else self.gap
        big = int(((H - L) >= gref)[traded].sum()) if traded.any() else 0
        big_share = big / max(1, int(traded.sum()))
        if big_share > 0.2:
            self.warnings.append(f"{big_share * 100:.0f}% of bars move more than the recovery gap ({gref:g}) within one bar, so several "
                                 "levels often fire inside a single bar and their order is assumed. Results on this timeframe are "
                                 "approximate: re-run on 1m bars to check them.")
        if path_note_needed:
            self.warnings.append("Some bars triggered more than one zone level. Their order inside a bar is assumed "
                                 "(open->low->high->close on up bars); use a finer timeframe to reduce this uncertainty.")
        eq = pd.Series(equity, index=idx).ffill().fillna(capital)
        r = (pd.Series(bars["close"].to_numpy(float), index=idx).diff() / pd.Series(C, index=idx).shift(1)).fillna(0.0)
        if trade_start is not None:
            r[idx < trade_start] = 0.0
        if trade_end is not None:
            r[idx >= trade_end] = 0.0
        bench = capital * (1 + r).cumprod()

        legs_hist: dict[int, int] = {}
        for c in cycles_done:
            legs_hist[c["legs"]] = legs_hist.get(c["legs"], 0) + 1
        nmax = len(self.qtys)
        peak_eq = np.maximum.accumulate(np.maximum(eq.to_numpy(), capital))
        stops = [c for c in cycles_done if c["exit_reason"] in ("max_legs_stop", "cycle_loss_stop", "cycle_time_stop")]
        report = {
            "settings": z.model_dump(), "point_size": self.ps, "gap_price": self.gap, "tp_price": self.tp,
            "qty_per_leg": self.qtys, "qty_unit": self.inst.qty_unit,
            "cycles": cycles_done,
            "legs_histogram": {str(k): legs_hist.get(k, 0) for k in range(1, nmax + 1)},
            "reached_last_leg": legs_hist.get(nmax, 0),
            "worst_cycle": min((c["net_pnl"] for c in cycles_done), default=None),
            "best_cycle": max((c["net_pnl"] for c in cycles_done), default=None),
            "worst_open_pnl": min((c["worst_open_pnl"] for c in cycles_done), default=None),
            "peak_gross_lots": max((c["peak_gross_lots"] for c in cycles_done), default=0),
            "peak_net_lots": max((c["peak_net_lots"] for c in cycles_done), default=0),
            "peak_notional_to_equity": max_lev,
            "min_equity": min_equity,
            "max_drawdown_intrabar_pct": float(np.nanmin(eq_low / peak_eq - 1) * 100) if n else 0.0,
            "stopped_by_reason": {r: sum(c["exit_reason"] == r for c in stops) for r in sorted({c["exit_reason"] for c in stops})},
            "worst_stop_pct_of_equity": min((c["return_pct"] for c in stops if c["return_pct"] is not None), default=None),
            "bars_wider_than_gap_pct": big_share * 100,
            "path_assumption": "Intrabar order assumed open->low->high->close (up bar) / open->high->low->close (down bar).",
        }
        res = EngineResult(trades=leg_rows, equity=eq, position=pd.Series(netpos, index=idx), benchmark=bench,
                           counters=counters, warnings=self.warnings, account_currency=self.inst.settlement_currency,
                           max_leverage_used=max_lev, funding_total=funding_total)
        return res, report
