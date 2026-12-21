"""Bar-by-bar backtest engine.

Order timing (documented in docs/ASSUMPTIONS.md):
  * Signals are computed from the SIGNAL series up to and including the close of bar t.
  * Market orders created at the close of bar t fill at the OPEN of bar t+1 (default) or the
    CLOSE of bar t+1 ('next_close'). They never fill on bar t.
  * Position size is computed with information available at bar t's close (equity, close, ATR).
  * Stop-loss / take-profit / trailing stops are resting orders evaluated against the high/low of
    each bar the position is held (including the fill bar when filling at the open). If the bar
    opens beyond the level, the fill is at the open (gap). If both stop and target are touched in
    the same bar, the configured priority decides (default: stop first - conservative).
  * Trailing stops ratchet using highs/lows of bars already completed (never the current bar).
  * Funding is charged on positions held at each funding timestamp.
  * Expiring futures: open positions are rolled at the close of the old contract's last active bar.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Literal

import numpy as np
import pandas as pd
from pydantic import BaseModel, Field

from ..instruments import Instrument
from ..strategy.evaluator import SignalSet
from ..strategy.indicators import atr as atr_fn
from ..strategy.schema import Strategy
from ..timeframes import to_delta


class ExecutionConfig(BaseModel):
    initial_capital: float = Field(default=100_000, gt=0)
    fill_rule: Literal["next_open", "next_close"] = "next_open"
    intrabar_priority: Literal["stop_first", "target_first"] = "stop_first"
    slippage_type: Literal["ticks", "bps"] = "ticks"
    slippage_value: float = Field(default=1.0, ge=0, le=10_000)
    spread_type: Literal["ticks", "bps"] = "ticks"
    spread_value: float = Field(default=0.0, ge=0, le=10_000, description="Full bid/ask spread; half is paid per fill.")
    commission_per_contract: float = Field(default=0.0, ge=0, description="Per contract/unit per side, account currency.")
    fee_bps: float = Field(default=0.0, ge=0, le=1000, description="Per side, basis points of notional.")
    include_funding: bool = True
    risk_free_rate: float = Field(default=0.0, ge=-0.1, le=0.5)
    annualization: Literal["auto", "252", "365"] = "auto"


@dataclass
class Trade:
    id: int
    direction: str
    entry_time: pd.Timestamp
    entry_price: float
    qty: float
    entry_reason: str
    contract: str
    equity_at_entry: float
    initial_stop: float | None = None
    initial_target: float | None = None
    exit_time: pd.Timestamp | None = None
    exit_price: float | None = None
    exit_reason: str = ""
    bars_held: int = 0
    gross_pnl: float = 0.0
    fees: float = 0.0
    funding: float = 0.0
    slippage_cost: float = 0.0
    rolls: int = 0
    contracts: list[str] = field(default_factory=list)
    mae: float = 0.0  # max adverse excursion (account currency, price-only)
    mfe: float = 0.0
    first_entry_price: float = 0.0


class EngineResult(BaseModel):
    model_config = {"arbitrary_types_allowed": True}
    trades: list[dict]
    equity: pd.Series
    position: pd.Series
    benchmark: pd.Series
    counters: dict[str, int]
    warnings: list[str]
    account_currency: str
    max_leverage_used: float
    funding_total: float
    zone: dict | None = None


def _round_qty(q: float, step: float | None) -> float:
    if not step or step <= 0:
        return q
    n = math.floor(q / step + 1e-9)
    return round(n * step, 12)


class Engine:
    def __init__(self, instrument: Instrument, strategy: Strategy, cfg: ExecutionConfig):
        self.inst = instrument
        self.s = strategy
        self.cfg = cfg
        self.mult = float(instrument.contract_multiplier or 1.0)
        self.inverse = bool(instrument.is_inverse)
        self.tick = instrument.tick_size or 0.0
        default_step = 1.0 if instrument.venue in ("cme", "ice") else None
        self.step = instrument.qty_step if instrument.qty_step else default_step
        self.min_qty = instrument.min_qty or 0.0
        self.account_ccy = instrument.settlement_currency

    # ---------- money helpers ----------
    def pnl(self, direction: int, qty: float, entry: float, exit_: float) -> float:
        if self.inverse:
            return direction * qty * self.mult * (1.0 / entry - 1.0 / exit_)
        return direction * qty * self.mult * (exit_ - entry)

    def notional(self, qty: float, price: float) -> float:
        """Position value in ACCOUNT currency."""
        return qty * self.mult / price if self.inverse else qty * self.mult * price

    def fee(self, qty: float, price: float) -> float:
        return self.notional(qty, price) * self.cfg.fee_bps / 1e4 + qty * self.cfg.commission_per_contract

    def adverse(self, price: float, side: int) -> float:
        """Apply slippage + half spread against the trader. side=+1 buy, -1 sell."""
        c = self.cfg
        def dist(t, v):
            if v <= 0:
                return 0.0
            if t == "ticks":
                return v * (self.tick or 0.0)
            return price * v / 1e4
        d = dist(c.slippage_type, c.slippage_value) + dist(c.spread_type, c.spread_value) / 2
        return price + side * d

    def _distance(self, spec_type: str, value: float, price: float, atr_v: float) -> float | None:
        if spec_type == "percent":
            return price * value / 100
        if spec_type == "atr":
            return value * atr_v if not np.isnan(atr_v) else None
        if spec_type == "points":
            return value
        if spec_type == "ticks":
            return value * self.tick if self.tick else None
        return None

    # ---------- main loop ----------
    def run(self, bars: pd.DataFrame, sig: SignalSet, funding: pd.DataFrame | None,
            trade_start: pd.Timestamp | None = None, trade_end: pd.Timestamp | None = None,
            initial_capital: float | None = None) -> EngineResult:
        s, cfg = self.s, self.cfg
        n = len(bars)
        idx = bars.index
        tf = to_delta(s.timeframe)
        O, H, L, C = (bars[f"x_{k}"].to_numpy(float) for k in ("open", "high", "low", "close"))
        roll_out = bars["roll_out_price"].to_numpy(float)
        roll_in = bars["roll_in_price"].to_numpy(float)
        contract = bars["contract"].astype(str).to_numpy()
        sig_close = bars["close"].to_numpy(float)
        # ATRs used by stops/targets: measured on the signal series (a price distance)
        atr_periods = {sp.atr_period for sp in (s.stop_loss, s.take_profit, s.trailing_stop) if sp.type == "atr"}
        atrs = {p: atr_fn(bars[["open", "high", "low", "close"]], p).to_numpy(float) for p in atr_periods}

        in_window = np.ones(n, dtype=bool)
        if trade_start is not None:
            in_window &= idx >= trade_start
        if trade_end is not None:
            in_window &= idx < trade_end
        last_trade_bar = int(np.where(in_window)[0][-1]) if in_window.any() else -1

        # funding events mapped to bars: (bar index, at_open flag, rate, mark)
        fund_by_bar: dict[int, list[tuple[bool, float, float]]] = {}
        if cfg.include_funding and funding is not None and len(funding) and self.inst.has_funding:
            pos_ = idx.searchsorted(funding.index, side="right") - 1
            for k, (ft, row) in enumerate(funding.iterrows()):
                b = int(pos_[k])
                if b < 0 or b >= n or ft >= idx[b] + tf:
                    continue
                mark = row.get("mark_price")
                fund_by_bar.setdefault(b, []).append((ft == idx[b], float(row["rate"]),
                                                      float(mark) if mark is not None and not pd.isna(mark) and float(mark) > 0 else float("nan")))

        capital = float(initial_capital if initial_capital is not None else cfg.initial_capital)
        cash = capital
        pos = 0.0  # signed qty
        tr: Trade | None = None
        trades: list[Trade] = []
        stop = tp = np.nan
        trail_ref = np.nan
        bars_in_trade = 0
        pending: str | None = None
        pending_ctx: dict = {}
        equity = np.full(n, np.nan)
        position = np.zeros(n)
        lvl_long = lvl_short = None
        if s.stop_loss.type == "level":
            def _lvl(ref):
                if not ref:
                    return None
                ser = sig.indicators.get(ref)
                if ser is None:
                    raise ValueError(f"level stop indicator '{ref}' not found")
                return ser.to_numpy(float)
            lvl_long, lvl_short = _lvl(s.stop_loss.long_level), _lvl(s.stop_loss.short_level)
        day_key = idx.normalize()
        entries_by_day: dict = {}
        counters = {"skipped_bad_stop_level": 0, "skipped_daily_limit": 0, "skipped_min_qty": 0, "skipped_min_notional": 0, "skipped_no_stop_distance": 0,
                    "conflicting_signals": 0, "stops": 0, "targets": 0, "trailing_stops": 0, "rolls": 0,
                    "skipped_equity_depleted": 0, "gap_fills": 0}
        warnings: list[str] = []
        max_lev = 0.0
        funding_total = 0.0
        next_id = 1
        ruined = False

        def direction() -> int:
            return 1 if pos > 0 else (-1 if pos < 0 else 0)

        def close_position(i: int, raw_price: float, reason: str, apply_slippage: bool = True) -> None:
            nonlocal pos, cash, tr, stop, tp, trail_ref, bars_in_trade
            if tr is None or pos == 0:
                return
            d = direction()
            qty = abs(pos)
            px = self.adverse(raw_price, -d) if apply_slippage else raw_price
            g = self.pnl(d, qty, tr.entry_price, px)
            f = self.fee(qty, px)
            tr.gross_pnl += g
            tr.fees += f
            tr.slippage_cost += abs(px - raw_price) * qty * (self.mult if not self.inverse else self.mult / raw_price ** 2)
            cash += g - f
            tr.exit_time = idx[i]
            tr.exit_price = px
            tr.exit_reason = reason
            tr.bars_held = bars_in_trade
            trades.append(tr)
            tr = None
            pos = 0.0
            stop = tp = trail_ref = np.nan
            bars_in_trade = 0

        def current_equity(i: int, price: float) -> float:
            if pos == 0 or tr is None:
                return cash
            return cash + self.pnl(direction(), abs(pos), tr.entry_price, price)

        def open_position(i: int, raw_price: float, d: int, ctx: dict, reason: str) -> None:
            nonlocal pos, cash, tr, stop, tp, trail_ref, bars_in_trade, next_id, max_lev
            sb = ctx["signal_bar"]
            eq = ctx["equity"]
            ref_px = C[sb]
            if eq <= 0:
                counters["skipped_equity_depleted"] += 1
                return
            if s.max_entries_per_day and entries_by_day.get(day_key[i], 0) >= s.max_entries_per_day:
                counters["skipped_daily_limit"] += 1
                return
            atr_stop = atrs.get(s.stop_loss.atr_period, np.full(n, np.nan))[sb] if s.stop_loss.type == "atr" else np.nan
            level = np.nan
            if s.stop_loss.type == "level":
                arr = lvl_long if d > 0 else lvl_short
                level = arr[sb] if arr is not None else np.nan
                if np.isnan(level) or (d > 0 and level >= ref_px) or (d < 0 and level <= ref_px):
                    counters["skipped_bad_stop_level"] += 1
                    return
                stop_dist = abs(ref_px - level)
            else:
                stop_dist = self._distance(s.stop_loss.type, float(s.stop_loss.value), ref_px, atr_stop)
            sz = s.sizing
            v = float(sz.value)
            if sz.type == "fixed_qty":
                qty = v
            elif sz.type == "fixed_notional":  # quote currency (USD face for inverse)
                qty = v / self.mult if self.inverse else v / (ref_px * self.mult)
            elif sz.type == "percent_equity":
                target = eq * v / 100
                qty = target * ref_px / self.mult if self.inverse else target / (ref_px * self.mult)
            else:  # risk_percent
                if not stop_dist or stop_dist <= 0:
                    counters["skipped_no_stop_distance"] += 1
                    return
                risk_amt = eq * v / 100
                if self.inverse:
                    stop_px = ref_px - d * stop_dist
                    per = self.mult * abs(1 / stop_px - 1 / ref_px) if stop_px > 0 else 0
                else:
                    per = stop_dist * self.mult
                if per <= 0:
                    counters["skipped_no_stop_distance"] += 1
                    return
                qty = risk_amt / per
            if sz.type in ("percent_equity", "risk_percent"):
                cap_qty = (eq * sz.max_leverage * ref_px / self.mult) if self.inverse else (eq * sz.max_leverage / (ref_px * self.mult))
                qty = min(qty, cap_qty)
            qty = _round_qty(qty, self.step)
            if qty <= 0 or (self.min_qty and qty < self.min_qty - 1e-12):
                counters["skipped_min_qty"] += 1
                return
            px = self.adverse(raw_price, d)
            if self.inst.min_notional and not self.inverse and qty * self.mult * px < self.inst.min_notional:
                counters["skipped_min_notional"] += 1
                return
            f = self.fee(qty, px)
            cash -= f
            pos = d * qty
            tr = Trade(id=next_id, direction="long" if d > 0 else "short", entry_time=idx[i], entry_price=px, qty=qty,
                       entry_reason=reason, contract=contract[i], equity_at_entry=eq, fees=f,
                       slippage_cost=abs(px - raw_price) * qty * (self.mult if not self.inverse else self.mult / raw_price ** 2),
                       contracts=[contract[i]] if contract[i] else [], first_entry_price=px)
            next_id += 1
            entries_by_day[day_key[i]] = entries_by_day.get(day_key[i], 0) + 1
            lev = self.notional(qty, px) / eq
            max_lev = max(max_lev, lev)
            # protective levels from the actual fill price
            if s.stop_loss.type == "level":
                sd = abs(px - level) or None
                stop = level  # a gap through the level stops out on this bar's check
            else:
                sd = self._distance(s.stop_loss.type, float(s.stop_loss.value), px, atr_stop)
                stop = px - d * sd if sd else np.nan
            atr_tp = atrs.get(s.take_profit.atr_period, np.full(n, np.nan))[sb] if s.take_profit.type == "atr" else np.nan
            if s.take_profit.type == "r_multiple":
                tp = px + d * float(s.take_profit.value) * sd if sd else np.nan
            else:
                td = self._distance(s.take_profit.type, float(s.take_profit.value), px, atr_tp)
                tp = px + d * td if td else np.nan
            tr.initial_stop = None if np.isnan(stop) else float(stop)
            tr.initial_target = None if np.isnan(tp) else float(tp)
            trail_ref = px
            bars_in_trade = 0

        def execute_pending(i: int, price: float) -> None:
            nonlocal pending, pending_ctx
            if pending is None:
                return
            p, ctx = pending, pending_ctx
            pending, pending_ctx = None, {}
            if p == "exit":
                close_position(i, price, ctx.get("reason", "signal"))
            elif p in ("long", "short"):
                d = 1 if p == "long" else -1
                if pos != 0 and direction() != d:
                    close_position(i, price, "reverse")
                    ctx = dict(ctx, equity=cash)
                if pos == 0:
                    open_position(i, price, d, ctx, ctx.get("reason", "signal"))

        def trailing_level(d: int) -> float:
            ts = s.trailing_stop
            if ts.type == "none" or np.isnan(trail_ref):
                return np.nan
            if ts.type == "percent":
                dist = trail_ref * float(ts.value) / 100
            else:
                a = atrs.get(ts.atr_period)
                prev = max(0, cur_i - 1)
                dist = float(ts.value) * a[prev] if a is not None and not np.isnan(a[prev]) else np.nan
            return trail_ref - d * dist if not np.isnan(dist) else np.nan

        cur_i = 0
        for i in range(n):
            cur_i = i
            opened_this_open = False
            # 1) funding at the bar's open timestamp: applies to the position held BEFORE the open fill
            for at_open, rate, mark in fund_by_bar.get(i, []):
                if at_open and pos != 0 and tr is not None:
                    m = mark if not np.isnan(mark) else O[i]
                    pay = -direction() * self.notional(abs(pos), m) * rate
                    cash += pay
                    tr.funding += pay
                    funding_total += pay
            # 2) orders from the previous close
            if cfg.fill_rule == "next_open" and pending is not None:
                had = pos
                execute_pending(i, O[i])
                opened_this_open = pos != 0 and (had == 0 or np.sign(had) != np.sign(pos))
            # 3) funding inside the bar
            for at_open, rate, mark in fund_by_bar.get(i, []):
                if not at_open and pos != 0 and tr is not None:
                    m = mark if not np.isnan(mark) else C[i]
                    pay = -direction() * self.notional(abs(pos), m) * rate
                    cash += pay
                    tr.funding += pay
                    funding_total += pay
            # 4) resting stop / target / trailing orders
            if pos != 0 and tr is not None:
                d = direction()
                trl = trailing_level(d)
                eff_stop = stop
                stop_kind = "stop_loss"
                if not np.isnan(trl) and (np.isnan(eff_stop) or (trl - eff_stop) * d > 0):
                    eff_stop, stop_kind = trl, "trailing_stop"
                hit_stop = not np.isnan(eff_stop) and ((L[i] <= eff_stop) if d > 0 else (H[i] >= eff_stop))
                hit_tp = not np.isnan(tp) and ((H[i] >= tp) if d > 0 else (L[i] <= tp))
                if hit_stop and hit_tp:
                    if cfg.intrabar_priority == "stop_first":
                        hit_tp = False
                    else:
                        hit_stop = False
                if hit_stop:
                    gap = (O[i] <= eff_stop) if d > 0 else (O[i] >= eff_stop)
                    fill = O[i] if (gap and not opened_this_open) else eff_stop
                    if gap and not opened_this_open:
                        counters["gap_fills"] += 1
                    counters["stops" if stop_kind == "stop_loss" else "trailing_stops"] += 1
                    bars_in_trade += 1
                    close_position(i, fill, stop_kind)
                elif hit_tp:
                    gap = (O[i] >= tp) if d > 0 else (O[i] <= tp)
                    fill = O[i] if (gap and not opened_this_open) else tp
                    counters["targets"] += 1
                    bars_in_trade += 1
                    close_position(i, fill, "take_profit", apply_slippage=False)
            # 5) fills at this bar's close
            if cfg.fill_rule == "next_close" and pending is not None:
                execute_pending(i, C[i])
            # MAE / MFE and trailing reference (after the bar completes)
            if pos != 0 and tr is not None:
                d = direction()
                best = H[i] if d > 0 else L[i]
                worst = L[i] if d > 0 else H[i]
                tr.mfe = max(tr.mfe, self.pnl(d, abs(pos), tr.entry_price, best))
                tr.mae = min(tr.mae, self.pnl(d, abs(pos), tr.entry_price, worst))
                if not np.isnan(trail_ref):
                    trail_ref = max(trail_ref, H[i]) if d > 0 else min(trail_ref, L[i])
                bars_in_trade += 1
            # 6) roll an open position at this close (old contract -> new contract)
            if pos != 0 and tr is not None and not np.isnan(roll_out[i]) and i < n - 1:
                d = direction()
                qty = abs(pos)
                out_px = self.adverse(roll_out[i], -d)
                in_px = self.adverse(roll_in[i], d)
                g = self.pnl(d, qty, tr.entry_price, out_px)
                f = self.fee(qty, out_px) + self.fee(qty, in_px)
                tr.gross_pnl += g
                tr.fees += f
                cash += g - f
                shift = roll_in[i] - roll_out[i]
                stop = stop + shift if not np.isnan(stop) else stop
                tp = tp + shift if not np.isnan(tp) else tp
                trail_ref = trail_ref + shift if not np.isnan(trail_ref) else trail_ref
                tr.entry_price = in_px  # remaining leg is now in the new contract
                tr.rolls += 1
                tr.contracts.append(contract[i + 1])
                counters["rolls"] += 1
            # 7) equity / ruin
            eq_now = current_equity(i, C[i])
            equity[i] = eq_now
            position[i] = pos
            if eq_now <= 0 and not ruined:
                ruined = True
                warnings.append(f"Equity reached zero or below at {idx[i]}; no further entries were taken.")
                if pos != 0:
                    close_position(i, C[i], "equity_depleted")
                    equity[i] = cash
            # 8) end of window / data
            if i == last_trade_bar:
                pending = None
                if pos != 0:
                    close_position(i, C[i], "end_of_data" if i == n - 1 else "window_end")
                    equity[i] = cash
                    position[i] = 0
                continue
            if i > last_trade_bar or not in_window[i] or ruined:
                continue
            # 9) signals at this close -> orders for the next bar
            d = direction()
            ctx = {"signal_bar": i, "equity": eq_now}
            if d == 0:
                el, es = bool(sig.entry_long[i]) and s.direction in ("long", "both"), bool(sig.entry_short[i]) and s.direction in ("short", "both")
                if el and es:
                    counters["conflicting_signals"] += 1
                elif el:
                    pending, pending_ctx = "long", dict(ctx, reason="signal")
                elif es:
                    pending, pending_ctx = "short", dict(ctx, reason="signal")
            else:
                ex = bool(sig.exit_long[i]) if d > 0 else bool(sig.exit_short[i])
                rev = (s.direction == "both" and s.reverse_on_opposite_entry and
                       (bool(sig.entry_short[i]) if d > 0 else bool(sig.entry_long[i])))
                time_up = s.max_bars_in_trade is not None and bars_in_trade >= s.max_bars_in_trade
                if rev:
                    pending, pending_ctx = ("short" if d > 0 else "long"), dict(ctx, reason="reverse_signal")
                elif ex:
                    pending, pending_ctx = "exit", {"reason": "exit_signal"}
                elif time_up:
                    pending, pending_ctx = "exit", {"reason": "time_exit"}

        if tr is not None and pos != 0:  # pragma: no cover - safety net
            close_position(n - 1, C[n - 1], "end_of_data")
            equity[n - 1] = cash

        eq = pd.Series(equity, index=idx).ffill().fillna(capital)
        # buy-and-hold benchmark on the instrument (price return, no costs/funding/leverage)
        prev_exec = pd.Series(C, index=idx).shift(1)
        r = (pd.Series(sig_close, index=idx).diff() / prev_exec).fillna(0.0)
        if self.inverse:
            warnings.append("Benchmark for inverse contracts is the USD price return, not the coin-denominated return.")
        if trade_start is not None:
            r[idx < trade_start] = 0.0
        if trade_end is not None:
            r[idx >= trade_end] = 0.0
        bench = capital * (1 + r).cumprod()

        out = []
        for t in trades:
            net = t.gross_pnl - t.fees + t.funding
            out.append({
                "id": t.id, "direction": t.direction,
                "entry_time": t.entry_time.isoformat(), "exit_time": t.exit_time.isoformat() if t.exit_time is not None else None,
                "entry_price": t.first_entry_price, "exit_price": t.exit_price, "qty": t.qty,
                "contracts": ",".join(t.contracts), "rolls": t.rolls,
                "entry_reason": t.entry_reason, "exit_reason": t.exit_reason,
                "initial_stop": t.initial_stop, "initial_target": t.initial_target,
                "bars_held": t.bars_held,
                "duration_hours": (t.exit_time - t.entry_time).total_seconds() / 3600 if t.exit_time is not None else None,
                "gross_pnl": t.gross_pnl, "fees": t.fees, "funding": t.funding, "slippage_cost": t.slippage_cost,
                "net_pnl": net, "return_pct": net / t.equity_at_entry * 100 if t.equity_at_entry else None,
                "mae": t.mae, "mfe": t.mfe,
            })
        return EngineResult(trades=out, equity=eq, position=pd.Series(position, index=idx), benchmark=bench,
                            counters=counters, warnings=warnings, account_currency=self.account_ccy,
                            max_leverage_used=max_lev, funding_total=funding_total)
