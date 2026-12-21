"""Gold session strategies (prebuilt: they use session-time rules the text reader cannot express)."""
T = lambda: {"type": "time", "field": "time_of_day", "tz": "America/New_York"}
WD = {"type": "time", "field": "weekday", "tz": "America/New_York"}
P = lambda o=0: {"type": "price", "field": "close", "offset": o}
V = lambda v: {"type": "value", "value": v}
C = lambda l, op, r: {"type": "compare", "left": l, "op": op, "right": r}
ALL = lambda *c: {"type": "all", "conditions": list(c)}
ANY = lambda *c: {"type": "any", "conditions": list(c)}
at = lambda h: ALL(C(T(), ">=", V(h)), C(T(), "<", V(h + 0.25)), C(WD, "<", V(5)))


def ny_momentum(exit_h=16, on_bars=44, stop=None, lev=1.0, longs=True, fade=True, name=None, trend_days=20):
    """15m bars. Overnight = 21:00 NY (44 bars before 08:00) -> 08:00 NY."""
    short = [ALL(at(8), C(P(), "<", P(on_bars)))]
    if fade:  # 08->09 rally fade, only on days the overnight move was not down
        short.append(ALL(at(9), C(P(), ">", P(4)), C(P(4), ">=", P(on_bars + 4))))
    s = {"name": name or "SA94 Gold NY Session Momentum", "timeframe": "15m", "direction": "both" if longs else "short",
         "indicators": [{"id": "trend", "type": "sma", "params": {"period": trend_days}, "timeframe": "1d"}],
         "entry_short": ANY(*short) if len(short) > 1 else short[0],
         "exit_short": C(T(), ">=", V(exit_h)),
         "reverse_on_opposite_entry": False, "max_entries_per_day": 2,
         "sizing": {"type": "percent_equity", "value": 100 * lev, "max_leverage": max(lev, 1)}}
    if longs:
        s["entry_long"] = ALL(at(8), C(P(), ">", P(on_bars)), C(P(), ">", {"type": "indicator", "id": "trend"}))
        s["exit_long"] = C(T(), ">=", V(exit_h))
    if stop:
        s["stop_loss"] = stop
    return s


def T_(tz):
    return {"type": "time", "field": "time_of_day", "tz": tz}


def london_breakout(tp_r=2.0, end_entry=11, exit_h=16, longs=True, shorts=True, name=None):
    """Asian range 00:00-07:00 London; trade a 15m close beyond it 07:00-11:00 London; stop at the other side."""
    L = "Europe/London"
    win = ALL(C(T_(L), ">", V(7)), C(T_(L), "<=", V(end_entry)), C({"type": "time", "field": "weekday", "tz": L}, "<", V(5)))
    rng = lambda f: {"type": "indicator", "id": "asia", "field": f}
    s = {"name": name or "Asian range breakout (London open)", "timeframe": "15m",
         "direction": "both" if longs and shorts else ("long" if longs else "short"),
         "indicators": [{"id": "asia", "type": "session_range", "params": {"start": 0, "end": 7}, "tz": L}],
         "stop_loss": {"type": "level", "long_level": "asia.low", "short_level": "asia.high"},
         "take_profit": {"type": "r_multiple", "value": tp_r}, "max_entries_per_day": 1, "reverse_on_opposite_entry": False,
         "sizing": {"type": "risk_percent", "value": 1.0, "max_leverage": 10}}
    if longs:
        s["entry_long"] = ALL(win, C(P(), "crosses_above", rng("high")))
        s["exit_long"] = C(T_(L), ">=", V(exit_h))
    if shorts:
        s["entry_short"] = ALL(win, C(P(), "crosses_below", rng("low")))
        s["exit_short"] = C(T_(L), ">=", V(exit_h))
    return s


def ny_orb(start=9.5, end=10.0, tp_r=2.0, exit_h=12, longs=True, shorts=True, name=None, tf="5m"):
    """New York opening range [start, end) NY time; first break until exit_h; stop at the other side."""
    N = "America/New_York"
    win = ALL(C(T_(N), ">", V(end)), C(T_(N), "<", V(exit_h)), C({"type": "time", "field": "weekday", "tz": N}, "<", V(5)))
    rng = lambda f: {"type": "indicator", "id": "orb", "field": f}
    s = {"name": name or f"NY opening range breakout {start:g}-{end:g}", "timeframe": tf,
         "direction": "both" if longs and shorts else ("long" if longs else "short"),
         "indicators": [{"id": "orb", "type": "session_range", "params": {"start": start, "end": end}, "tz": N}],
         "stop_loss": {"type": "level", "long_level": "orb.low", "short_level": "orb.high"},
         "take_profit": {"type": "r_multiple", "value": tp_r}, "max_entries_per_day": 1, "reverse_on_opposite_entry": False,
         "sizing": {"type": "risk_percent", "value": 1.0, "max_leverage": 10}}
    if longs:
        s["entry_long"] = ALL(win, C(P(), "crosses_above", rng("high")))
        s["exit_long"] = C(T_(N), ">=", V(exit_h))
    if shorts:
        s["entry_short"] = ALL(win, C(P(), "crosses_below", rng("low")))
        s["exit_short"] = C(T_(N), ">=", V(exit_h))
    return s
