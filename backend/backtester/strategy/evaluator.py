"""Compile validated strategy conditions to boolean signal arrays."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .indicators import compute_indicator, price_series
from .schema import AllOf, AnyOf, Compare, IndicatorOperand, Not, PriceOperand, Strategy, ValueOperand


class SignalSet:
    def __init__(self, entry_long, exit_long, entry_short, exit_short, indicators: dict[str, pd.Series]):
        self.entry_long = entry_long
        self.exit_long = exit_long
        self.entry_short = entry_short
        self.exit_short = exit_short
        self.indicators = indicators


def _operand(o, df: pd.DataFrame, ind: dict[tuple[str, str | None], pd.Series]) -> np.ndarray:
    if isinstance(o, ValueOperand):
        return np.full(len(df), float(o.value))
    if isinstance(o, PriceOperand):
        s = price_series(df, o.field)
        return s.shift(o.offset).to_numpy(dtype=float) if o.offset else s.to_numpy(dtype=float)
    if isinstance(o, IndicatorOperand):
        s = ind[(o.id, o.field)]
        return s.shift(o.offset).to_numpy(dtype=float) if o.offset else s.to_numpy(dtype=float)
    raise ValueError("unresolved parameter operand")  # resolve_parameters() must run first


def _eval(c, df, ind) -> tuple[np.ndarray, np.ndarray]:
    """Return (value, valid). Invalid (warm-up / NaN) bars never produce True, even under NOT."""
    if isinstance(c, Compare):
        a, b = _operand(c.left, df, ind), _operand(c.right, df, ind)
        valid = ~np.isnan(a) & ~np.isnan(b)
        with np.errstate(invalid="ignore"):
            if c.op == ">":
                v = a > b
            elif c.op == "<":
                v = a < b
            elif c.op == ">=":
                v = a >= b
            elif c.op == "<=":
                v = a <= b
            else:
                pa, pb = np.roll(a, 1), np.roll(b, 1)
                pa[0] = np.nan
                pb[0] = np.nan
                pvalid = ~np.isnan(pa) & ~np.isnan(pb)
                if c.op == "crosses_above":
                    v = (a > b) & (pa <= pb)
                else:
                    v = (a < b) & (pa >= pb)
                valid = valid & pvalid
        return v & valid, valid
    if isinstance(c, AllOf):
        vs = [_eval(x, df, ind) for x in c.conditions]
        return np.logical_and.reduce([v for v, _ in vs]), np.logical_and.reduce([k for _, k in vs])
    if isinstance(c, AnyOf):
        vs = [_eval(x, df, ind) for x in c.conditions]
        return np.logical_or.reduce([v for v, _ in vs]), np.logical_and.reduce([k for _, k in vs])
    if isinstance(c, Not):
        v, k = _eval(c.condition, df, ind)
        return (~v) & k, k
    raise ValueError("unknown condition")


def compute_signals(strategy: Strategy, df: pd.DataFrame) -> SignalSet:
    """`df` holds the SIGNAL series (back-adjusted for rolled futures). Signals at bar t use data <= t."""
    ind: dict[tuple[str, str | None], pd.Series] = {}
    flat: dict[str, pd.Series] = {}
    for spec in strategy.indicators:
        res = compute_indicator(df, spec, strategy.timeframe)
        for k, s in res.items():
            ind[(spec.id, k)] = s
            flat[spec.id if k is None else f"{spec.id}.{k}"] = s
    n = len(df)
    false = np.zeros(n, dtype=bool)

    def ev(c):
        return false.copy() if c is None else _eval(c, df, ind)[0]

    return SignalSet(ev(strategy.entry_long), ev(strategy.exit_long), ev(strategy.entry_short),
                     ev(strategy.exit_short), flat)
