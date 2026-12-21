"""Expiring-futures roll handling.

Input: per-contract bars (column 'contract'). Output: a single bar frame where
  * open/high/low/close = BACK-ADJUSTED continuous series, used only for signals/indicators;
  * x_open/x_high/x_low/x_close = the real prices of the contract held on that bar, used for fills,
    stops, mark-to-market and P&L;
  * roll_out_price/roll_in_price on the last bar of each expiring contract = closes of the old
    and new contract at that bar. An open position is rolled at that close (two trades, with costs).

Roll methods:
  calendar - switch to the next contract N business days before the (estimated or supplied) last trade date
  volume   - switch on the first day the next contract's daily volume exceeds the current one's,
             but no later than 1 business day before expiry
Adjustment methods (signal series only): additive (difference) back-adjustment, ratio back-adjustment, or none.
"""
from __future__ import annotations

from typing import Literal

import pandas as pd

from ..instruments import Instrument, contract_month_from_code, estimated_last_trade_date
from .base import DataWarning, RollEvent, RollInfo

RollMethod = Literal["calendar", "volume"]
Adjustment = Literal["additive", "ratio", "none"]


def contract_expiries(bars: pd.DataFrame, instrument: Instrument) -> dict[str, pd.Timestamp]:
    out: dict[str, pd.Timestamp] = {}
    for c, grp in bars.groupby("contract"):
        exp = None
        if "expiry" in grp.columns:
            vals = grp["expiry"].dropna()
            vals = vals[vals.astype(str).str.len() > 0]
            if len(vals):
                exp = pd.Timestamp(vals.iloc[0], tz="UTC")
        if exp is None:
            if not instrument.expiry_rule:
                raise ValueError(f"No expiry rule for {instrument.symbol}; add an 'expiry' column to the CSV.")
            y, m = contract_month_from_code(c)
            exp = pd.Timestamp(estimated_last_trade_date(instrument.expiry_rule, y, m), tz="UTC")
        out[c] = exp
    return out


def build_rolled_series(
    bars: pd.DataFrame,
    instrument: Instrument,
    method: RollMethod = "calendar",
    days_before_expiry: int = 5,
    adjustment: Adjustment = "additive",
) -> tuple[pd.DataFrame, RollInfo, list[DataWarning]]:
    warns: list[DataWarning] = []
    if "contract" not in bars.columns:
        raise ValueError("Per-contract data requires a 'contract' column.")
    expiries = contract_expiries(bars, instrument)
    order = sorted(expiries, key=lambda c: (expiries[c], c))
    by_c = {c: g.drop(columns=[k for k in ("contract", "expiry") if k in g.columns]).sort_index()
            for c, g in bars.groupby("contract")}

    # --- switch times: first bar timestamp at which contract i+1 becomes active
    switches: list[pd.Timestamp] = []
    for i in range(len(order) - 1):
        cur, nxt = order[i], order[i + 1]
        cal = (expiries[cur] - pd.offsets.BDay(days_before_expiry)).normalize()
        switch = cal
        if method == "volume":
            dv_cur = by_c[cur]["volume"].resample("1D").sum()
            dv_nxt = by_c[nxt]["volume"].resample("1D").sum()
            joined = pd.concat([dv_cur, dv_nxt], axis=1, keys=["c", "n"]).fillna(0)
            cross = joined[(joined["n"] > joined["c"]) & (joined["n"] > 0)]
            latest = (expiries[cur] - pd.offsets.BDay(1)).normalize()
            if switches:
                cross = cross[cross.index >= switches[-1]]
            # switch the day AFTER volume crossed (the crossing is only known at that day's close)
            switch = min(cross.index[0] + pd.Timedelta(days=1), latest) if len(cross) else latest
        if switches and switch <= switches[-1]:
            switch = switches[-1] + pd.Timedelta(days=1)
        switches.append(switch)

    # --- assemble active segments
    segments = []
    bounds = [pd.Timestamp.min.tz_localize("UTC")] + switches + [pd.Timestamp.max.tz_localize("UTC")]
    contracts_info = []
    for i, c in enumerate(order):
        seg = by_c[c][(by_c[c].index >= bounds[i]) & (by_c[c].index < bounds[i + 1])].copy()
        seg["contract"] = c
        contracts_info.append({
            "contract": c, "expiry": expiries[c].date().isoformat(),
            "active_from": seg.index[0].isoformat() if len(seg) else None,
            "active_to": seg.index[-1].isoformat() if len(seg) else None, "bars": int(len(seg)),
        })
        if len(seg) == 0:
            warns.append(DataWarning(code="empty_contract_segment", severity="warning",
                                     message=f"Contract {c} has no bars in its active window; it was skipped."))
            continue
        segments.append(seg)
    if not segments:
        raise ValueError("No usable per-contract data after applying the roll schedule.")
    df = pd.concat(segments).sort_index()
    df = df[~df.index.duplicated(keep="last")]
    for col in ("open", "high", "low", "close"):
        df[f"x_{col}"] = df[col]
    df["roll_out_price"] = float("nan")
    df["roll_in_price"] = float("nan")

    # --- roll gaps measured at the last bar of the old contract (both contracts' closes at that time)
    events: list[RollEvent] = []
    contract_col = df["contract"].values
    change_pos = [k for k in range(1, len(df)) if contract_col[k] != contract_col[k - 1]]
    adj_points: list[tuple[int, float]] = []
    for k in change_pos:
        old_c, new_c = contract_col[k - 1], contract_col[k]
        t_last = df.index[k - 1]
        old_px = float(df["x_close"].iloc[k - 1])
        new_hist = by_c[new_c]["close"]
        new_hist = new_hist[new_hist.index <= t_last]
        if new_hist.empty:
            warns.append(DataWarning(
                code="roll_no_overlap", severity="error",
                message=f"Cannot roll {old_c} -> {new_c}: no {new_c} price at or before {t_last}. "
                        "Import overlapping data for consecutive contracts."))
            continue
        if (t_last - new_hist.index[-1]) > pd.Timedelta(days=3):
            warns.append(DataWarning(code="roll_stale_price", severity="warning",
                                     message=f"Roll {old_c} -> {new_c} uses a {new_c} price from {new_hist.index[-1]}, "
                                             f"more than 3 days before the roll bar {t_last}."))
        new_px = float(new_hist.iloc[-1])
        df.iloc[k - 1, df.columns.get_loc("roll_out_price")] = old_px
        df.iloc[k - 1, df.columns.get_loc("roll_in_price")] = new_px
        a = (new_px - old_px) if adjustment != "ratio" else (new_px / old_px)
        events.append(RollEvent(time=t_last.isoformat(), from_contract=old_c, to_contract=new_c,
                                old_price=old_px, new_price=new_px, adjustment=a if adjustment != "none" else 0.0))
        adj_points.append((k, a))

    # --- back-adjust the signal series (latest contract unadjusted; earlier history shifted)
    if adjustment != "none" and adj_points:
        n = len(df)
        if adjustment == "additive":
            cum = pd.Series(0.0, index=range(n))
            for k, a in adj_points:
                cum.iloc[:k] += a
            for col in ("open", "high", "low", "close"):
                df[col] = df[col].values + cum.values
        else:
            cum = pd.Series(1.0, index=range(n))
            for k, a in adj_points:
                cum.iloc[:k] *= a
            for col in ("open", "high", "low", "close"):
                df[col] = df[col].values * cum.values
        if adjustment == "additive" and (df["low"] <= 0).any():
            warns.append(DataWarning(code="negative_adjusted_prices", severity="warning",
                                     message="The additive back-adjusted signal series goes to zero or below. "
                                             "Percent-based signal conditions are distorted; consider ratio adjustment."))
    elif adjustment == "none" and adj_points:
        warns.append(DataWarning(code="unadjusted_signals", severity="warning",
                                 message="Signal series is NOT adjusted: roll gaps appear as price jumps to indicators."))

    desc = (f"Signals use a {'back-adjusted (' + adjustment + ')' if adjustment != 'none' else 'raw, unadjusted'} "
            f"continuous series. Fills, stops and P&L use the actual contract held. "
            f"Roll: {method}" + (f", {days_before_expiry} business days before last trade" if method == "calendar" else
                                 ", when next contract's daily volume exceeds the current one") +
            ". Open positions are closed in the old contract and re-opened in the new one at the roll bar's close, "
            "paying costs on both legs. Last-trade dates are estimated from exchange rules unless the CSV supplies "
            "an 'expiry' column; exchange holidays are not modelled.")
    info = RollInfo(method=method, adjustment=adjustment,
                    days_before_expiry=days_before_expiry if method == "calendar" else None,
                    events=events, contracts=contracts_info, description=desc)
    return df, info, warns
