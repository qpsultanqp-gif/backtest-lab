"""Human-readable rendering of a Strategy (used in the UI and saved reports)."""
from __future__ import annotations

from .schema import (INDICATOR_PARAMS, AllOf, AnyOf, Compare, IndicatorOperand, Not, ParamOperand, PriceOperand,
                     Strategy, ValueOperand)

OPS = {">": "is above", "<": "is below", ">=": "is at or above", "<=": "is at or below",
       "crosses_above": "crosses above", "crosses_below": "crosses below"}


def indicator_label(spec) -> str:
    p = INDICATOR_PARAMS[spec.type]
    vals = [str(spec.params.get(k, p[k][0])) for k in p]
    src = "" if spec.source == "close" or spec.type == "atr" else f" of {spec.source}"
    tf = f" [{spec.timeframe}]" if spec.timeframe else ""
    return f"{spec.type.upper()}({', '.join(vals)}){src}{tf}"


def operand_label(o, s: Strategy) -> str:
    if isinstance(o, ValueOperand):
        return f"{o.value:g}"
    if isinstance(o, ParamOperand):
        return f"${o.name}"
    off = f" {o.offset} bar{'s' if o.offset != 1 else ''} ago" if getattr(o, "offset", 0) else ""
    if isinstance(o, PriceOperand):
        return f"{o.field}{off}"
    if isinstance(o, IndicatorOperand):
        spec = next(i for i in s.indicators if i.id == o.id)
        f = f".{o.field}" if o.field else ""
        return f"{indicator_label(spec)}{f}{off}"
    return "?"


def condition_text(c, s: Strategy) -> str:
    if c is None:
        return "-"
    if isinstance(c, Compare):
        return f"{operand_label(c.left, s)} {OPS[c.op]} {operand_label(c.right, s)}"
    if isinstance(c, AllOf):
        return "(" + " AND ".join(condition_text(x, s) for x in c.conditions) + ")" if len(c.conditions) > 1 else condition_text(c.conditions[0], s)
    if isinstance(c, AnyOf):
        return "(" + " OR ".join(condition_text(x, s) for x in c.conditions) + ")" if len(c.conditions) > 1 else condition_text(c.conditions[0], s)
    if isinstance(c, Not):
        return f"NOT {condition_text(c.condition, s)}"
    return "?"


def describe(s: Strategy) -> dict[str, str]:
    def stop(sp, kind):
        if sp.type == "none":
            return "none"
        unit = {"percent": "% from entry", "atr": f" x ATR({sp.atr_period})", "points": " price points",
                "ticks": " ticks", "r_multiple": " x initial risk (R)"}[sp.type]
        return f"{kind}{sp.value}{unit}"

    sz = s.sizing
    sizing = {
        "fixed_qty": f"fixed {sz.value} contract(s)/units",
        "fixed_notional": f"fixed notional {sz.value} (quote currency)",
        "percent_equity": f"{sz.value}% of current equity as notional (cap {sz.max_leverage}x)",
        "risk_percent": f"risk {sz.value}% of current equity between entry and stop (cap {sz.max_leverage}x notional)",
    }[sz.type]
    return {
        "timeframe": s.timeframe,
        "direction": {"long": "Long only", "short": "Short only", "both": "Long and short"}[s.direction],
        "entry_long": condition_text(s.entry_long, s) if s.direction != "short" else "(long trades disabled)",
        "exit_long": condition_text(s.exit_long, s) if s.direction != "short" else "(long trades disabled)",
        "entry_short": condition_text(s.entry_short, s) if s.direction != "long" else "(short trades disabled)",
        "exit_short": condition_text(s.exit_short, s) if s.direction != "long" else "(short trades disabled)",
        "stop_loss": stop(s.stop_loss, ""),
        "take_profit": stop(s.take_profit, ""),
        "trailing_stop": stop(s.trailing_stop, ""),
        "time_exit": f"after {s.max_bars_in_trade} bars" if s.max_bars_in_trade else "none",
        "sizing": sizing,
        "indicators": "; ".join(f"{i.id} = {indicator_label(i)}" for i in s.indicators) or "none",
        "reversal": ("opposite entry closes and reverses the position" if s.reverse_on_opposite_entry
                     else "opposite entry is ignored while in a position") if s.direction == "both" else "n/a",
    }
