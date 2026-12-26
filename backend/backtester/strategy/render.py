"""Human-readable rendering of a Strategy (used in the UI and saved reports)."""
from __future__ import annotations

from .schema import (INDICATOR_PARAMS, AllOf, AnyOf, Compare, IndicatorOperand, Not, ParamOperand, PriceOperand,
                     Strategy, TimeOperand, ValueOperand)

OPS = {">": "is above", "<": "is below", ">=": "is at or above", "<=": "is at or below",
       "crosses_above": "crosses above", "crosses_below": "crosses below"}


def indicator_label(spec) -> str:
    p = INDICATOR_PARAMS[spec.type]
    vals = [str(spec.params.get(k, p[k][0])) for k in p]
    src = "" if spec.source == "close" or spec.type == "atr" else f" of {spec.source}"
    tf = f" [{spec.timeframe}]" if spec.timeframe else ""
    if spec.type == "session_range":
        a, b = (float(spec.params.get(k, p[k][0])) for k in ("start", "end"))
        hm = lambda x: f"{int(x):02d}:{int(round((x % 1) * 60)):02d}"
        return f"SESSION RANGE {hm(a)}-{hm(b)} {spec.tz}"
    return f"{spec.type.upper()}({', '.join(vals)}){src}{tf}"


def operand_label(o, s: Strategy) -> str:
    if isinstance(o, TimeOperand):
        names = {"hour": "hour", "minute": "minute", "weekday": "weekday (0=Mon)", "time_of_day": "time of day (hours)"}
        return f"{names[o.field]} [{o.tz}, at bar close]"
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


def describe_zone(s: Strategy) -> dict[str, str]:
    z = s.zone_recovery
    ps = f"{z.point_size:g}" if z.point_size else "instrument tick size"
    seq = " → ".join(f"{x:g}" for x in z.lot_sequence)
    if z.gap_mode == "atr":
        gap_txt = f"{z.gap_atr_mult:g} x the {z.atr_days}-day average daily range"
        tp_txt = f"{z.tp_atr_mult:g} x the {z.atr_days}-day average daily range"
    else:
        gap_txt, tp_txt = f"{z.gap_points:g} points", f"{z.take_profit_points:g} points"
    if z.first_direction == "trend":
        first, fd = f"Buy or sell in the direction of the {'daily' if z.trend_timeframe == '1d' else z.trend_timeframe} trend", 0
    else:
        fd = 1 if z.first_direction == "long" else -1
        first = "Buy" if fd > 0 else "Sell short"
    start = (f"{first} at the next bar open (cycle restarts after each close)" if z.start == "immediate"
             else f"{first} when price reaches {z.entry_level:g}")
    if z.start_hours:
        start += f", only between {z.start_hours[0]:g}:00 and {z.start_hours[1]:g}:00 {z.start_tz}"
    stops = ["After the last leg, close the whole cycle if the next recovery trigger is hit"
             if z.after_max_legs == "close_cycle" else "After the last leg, hold until a take-profit or the end of data"]
    if z.cycle_stop_pct:
        stops.append(f"close the cycle if it loses {z.cycle_stop_pct:g}% of equity")
    if z.max_cycle_hours:
        stops.append(f"close the cycle after {z.max_cycle_hours:g} hours")
    return {
        "mode": "Zone recovery (hedged cycle)" + (", adaptive to volatility" if z.gap_mode == "atr" else ""),
        "timeframe": s.timeframe,
        "direction": "Long and short (both legs can be open at once)",
        "entry_long": start if fd >= 0 else f"Buy when an open short moves the recovery gap ({gap_txt}) against it",
        "entry_short": (f"Go short when an open long moves the recovery gap ({gap_txt}) against it" if fd >= 0 else start),
        "exit_long": (f"Upper TakeProfit ({tp_txt} above the upper line): " + ("start trailing" if z.trail_after_tp else "close ALL legs")),
        "exit_short": (f"Lower TakeProfit ({tp_txt} below the lower line): " + ("start trailing" if z.trail_after_tp else "close ALL legs")),
        "stop_loss": "; ".join(stops),
        "take_profit": f"{tp_txt} beyond the zone" + ("" if z.gap_mode == "atr" else f" (1 point = {ps})"),
        "sizing": f"Lots per leg: {seq} (1 lot = {z.units_per_lot:g} units)",
        "time_exit": f"{z.max_cycle_hours:g} hours per cycle" if z.max_cycle_hours else "none",
        "indicators": f"daily ATR({z.atr_days})" if z.gap_mode == "atr" else "none",
        "reversal": "n/a",
        "trailing_stop": (("After either TakeProfit is crossed, trail a stop "
                           + (f"{z.trail_atr_mult:g} x daily ATR" if z.gap_mode == "atr" else f"{z.trail_points:g} points")
                           + " behind the best price" + (", never below the TakeProfit line" if z.trail_lock_tp else "")
                           + "; close ALL legs when it is hit") if z.trail_after_tp else "none"),
    }


def describe(s: Strategy) -> dict[str, str]:
    if s.mode == "zone_recovery" and s.zone_recovery:
        return describe_zone(s)
    def stop(sp, kind):
        if sp.type == "none":
            return "none"
        if sp.type == "level":
            parts = [f"longs at {sp.long_level}" if sp.long_level else "", f"shorts at {sp.short_level}" if sp.short_level else ""]
            return "at indicator level: " + ", ".join(x for x in parts if x)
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
        "max_entries_per_day": str(s.max_entries_per_day) if s.max_entries_per_day else "n/a",
        "sizing": sizing,
        "indicators": "; ".join(f"{i.id} = {indicator_label(i)}" for i in s.indicators) or "none",
        "reversal": ("opposite entry closes and reverses the position" if s.reverse_on_opposite_entry
                     else "opposite entry is ignored while in a position") if s.direction == "both" else "n/a",
    }
