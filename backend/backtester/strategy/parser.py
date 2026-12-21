"""Deterministic plain-language -> Strategy interpreter.

It recognises a documented subset of trading language (see SUPPORTED_PHRASES). Anything it
cannot interpret, or that is ambiguous in a way that would change results, becomes a
clarification question; the strategy is not runnable until every blocking question is resolved
(by choosing an option, rephrasing, or editing the rules directly). Smaller gaps are filled with
stated, editable assumptions.
"""
from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from ..timeframes import TIMEFRAMES, to_delta
from .render import describe
from .schema import Sizing, Strategy

SUPPORTED_PHRASES = [
    "Entries: 'buy / go long when ...', 'sell short / go short when ...'",
    "Exits: 'exit long / sell when ...', 'cover / exit short when ...', 'exit when the opposite happens'",
    "Moving averages: '20 EMA', 'SMA(50)', '200-day moving average', '50 EMA on the 4h'",
    "Oscillators: 'RSI below 30', 'RSI(7) crosses above 70', 'MACD crosses above signal', 'MACD histogram turns positive'",
    "Bands/channels: 'close below the lower Bollinger band (20, 2)', 'breaks above the 20-bar high'",
    "Comparisons: above/below/crosses above/crosses below/rises above/falls below/>, <, >=, <=; combine with and/or",
    "Risk: 'stop loss 2%', '1.5 ATR stop', 'stop 40 ticks', 'take profit 3%', '2R target', 'trailing stop 1%', 'exit after 24 bars'",
    "Sizing: 'risk 1% per trade', '2 contracts', '50% of equity', '$10000 notional'",
    "Timeframe: 'on the 1h chart', '15 minute bars', 'daily candles'; direction: 'long only', 'short only', 'long and short'",
]


class QOption(BaseModel):
    id: str
    label: str


class Question(BaseModel):
    id: str
    text: str
    options: list[QOption] = Field(default_factory=list)
    blocking: bool = True


class ParseResult(BaseModel):
    ok: bool
    strategy: dict | None = None
    readable: dict | None = None
    assumptions: list[str] = Field(default_factory=list)
    questions: list[Question] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    supported_phrases: list[str] = Field(default_factory=lambda: list(SUPPORTED_PHRASES))


NUM = r"\d+(?:\.\d+)?"
UNIT_TF = {"m": "m", "min": "m", "mins": "m", "minute": "m", "minutes": "m", "h": "h", "hr": "h", "hrs": "h",
           "hour": "h", "hours": "h", "d": "d", "day": "d", "days": "d"}


def _tf_from_words(n: str | None, unit: str) -> str | None:
    unit = unit.lower().strip()
    if unit in ("daily",):
        return "1d"
    if unit in ("hourly",):
        return "1h"
    if unit.startswith("four"):
        return "4h"
    if unit.startswith("one"):
        return "1h"
    u = UNIT_TF.get(unit)
    if not u:
        return None
    tf = f"{int(float(n or 1))}{u}"
    return tf if tf in TIMEFRAMES else None


class _Builder:
    def __init__(self, base_tf: str):
        self.base_tf = base_tf
        self.indicators: dict[str, dict] = {}
        self.assumptions: list[str] = []
        self.last_macd: str | None = None

    def assume(self, msg: str) -> None:
        if msg not in self.assumptions:
            self.assumptions.append(msg)

    def ind(self, typ: str, params: dict, source: str = "close", tf: str | None = None) -> str:
        if tf == self.base_tf:
            tf = None
        key = "_".join([typ] + [f"{v:g}" if isinstance(v, float) else str(v) for v in params.values()]
                       + ([source] if source not in ("close",) else []) + ([tf] if tf else []))
        iid = re.sub(r"[^a-z0-9_]", "_", key.lower()).replace(".", "_")[:32]
        if iid not in self.indicators:
            d = {"id": iid, "type": typ, "source": source, "params": params}
            if tf:
                d["timeframe"] = tf
            self.indicators[iid] = d
        return iid

    def unit_tf(self, unit: str | None) -> str | None:
        """'20-day high' on an hourly chart -> compute on completed daily bars."""
        if not unit:
            return None
        u = unit.rstrip("s")
        if u == "day" and self.base_tf != "1d":
            if to_delta(self.base_tf) < to_delta("1d"):
                self.assume("Lengths given in days on an intraday chart are computed on completed daily (UTC) bars.")
                return "1d"
        if u == "hour" and to_delta(self.base_tf) < to_delta("1h"):
            self.assume("Lengths given in hours on a sub-hourly chart are computed on completed 1h bars.")
            return "1h"
        return None

    # ---------------- operands ----------------
    def operand(self, p: str, ref: dict | None = None) -> dict | None:
        p = p.strip().strip(",").strip()
        p = re.sub(r"^(?:the|its|a|an|price'?s?|current)\s+", "", p)
        p = re.sub(r"^(?:the|its)\s+", "", p)
        p = re.sub(r"\s+(?:level|line|value|mark)$", "", p) if not re.search(r"signal\s+line$|macd\s+line$", p) else p
        if p in ("", "price", "close", "closing price", "the close", "last price", "bar close", "candle close", "it closes"):
            return {"type": "price", "field": "close"}
        if p in ("zero", "0"):
            return {"type": "value", "value": 0.0}
        if re.fullmatch(r"-?" + NUM, p):
            return {"type": "value", "value": float(p)}
        m = re.fullmatch(r"(?:previous|prior|last|yesterday'?s?)\s+(?:bar'?s?\s+|candle'?s?\s+|day'?s?\s+)?(high|low|close|open)", p)
        if m:
            return {"type": "price", "field": m.group(1), "offset": 1}
        if p in ("open", "high", "low", "volume"):
            return {"type": "price", "field": p}
        # moving averages
        tf = None
        mtf = re.match(r"^(?P<n>\d+)?\s*-?\s*(?P<u>m|min|minute|h|hr|hour|d|day|daily|hourly|four[- ]hour)\s+(?=.*(?:ema|sma|wma|ma|moving average))", p)
        mtf_suffix = re.search(r"\s+on\s+(?:the\s+)?(?P<n>\d+)?\s*-?\s*(?P<u>m|min|minute|minutes|h|hr|hour|hours|d|day|daily|hourly|four[- ]hour)\s*(?:chart|timeframe|bars|candles)?$", p)
        if mtf_suffix:
            tf = _tf_from_words(mtf_suffix.group("n"), mtf_suffix.group("u"))
            p = p[: mtf_suffix.start()].strip()
        ma = re.fullmatch(
            r"(?:(?P<n1>\d+)\s*-?\s*(?P<u1>period|bar|day|hour|candle)?s?\s*-?\s*(?P<k1>exponential moving average|simple moving average|weighted moving average|moving average|ema|sma|wma|ma))"
            r"|(?:(?P<k2>ema|sma|wma|ma)\s*\(?\s*(?P<n2>\d+)\s*\)?)", p)
        if not ma and mtf and not mtf_suffix:
            rest = p[mtf.end():].strip()
            ma2 = re.fullmatch(r"(?P<n1>\d+)\s*-?\s*(?P<k1>ema|sma|wma|ma|moving average)|(?P<k2>ema|sma|wma|ma)\s*\(?\s*(?P<n2>\d+)\s*\)?", rest)
            if ma2:
                tf = _tf_from_words(mtf.group("n"), mtf.group("u"))
                ma = ma2
        if ma:
            gd = ma.groupdict()
            n = int(gd.get("n1") or gd.get("n2"))
            kind = (gd.get("k1") or gd.get("k2") or "").lower()
            typ = {"ema": "ema", "exponential moving average": "ema", "sma": "sma", "simple moving average": "sma",
                   "wma": "wma", "weighted moving average": "wma"}.get(kind)
            if typ is None:
                typ = "sma"
                self.assume("'MA' / 'moving average' without a type is interpreted as a simple moving average (SMA).")
            if tf is None:
                tf = self.unit_tf(gd.get("u1"))
            if tf and tf != self.base_tf and to_delta(tf) > to_delta(self.base_tf):
                self.assume("Higher-timeframe indicators only use completed higher-timeframe bars (no look-ahead).")
            elif tf and to_delta(tf) < to_delta(self.base_tf):
                return None
            return {"type": "indicator", "id": self.ind(typ, {"period": n}, tf=tf)}
        m = re.fullmatch(r"rsi\s*(?:\(\s*(\d+)\s*\)|(\d+))?", p) or re.fullmatch(r"(\d+)\s*-?\s*(?:period\s+)?rsi", p)
        if m:
            n = next((g for g in m.groups() if g), None)
            if n is None:
                self.assume("RSI period not stated: using 14.")
                n = 14
            return {"type": "indicator", "id": self.ind("rsi", {"period": int(n)})}
        m = re.fullmatch(r"macd\s*(?:\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\))?\s*(line|histogram|hist|signal(?:\s+line)?)?", p)
        if m:
            f, s, g, part = m.groups()
            if not f:
                self.assume("MACD parameters not stated: using (12, 26, 9).")
            iid = self.ind("macd", {"fast": int(f or 12), "slow": int(s or 26), "signal": int(g or 9)})
            self.last_macd = iid
            field = "line" if not part or part == "line" else ("hist" if part.startswith("hist") else "signal")
            return {"type": "indicator", "id": iid, "field": field}
        if re.fullmatch(r"(?:macd\s+)?signal(?:\s+line)?", p):
            iid = self.last_macd or self.ind("macd", {"fast": 12, "slow": 26, "signal": 9})
            return {"type": "indicator", "id": iid, "field": "signal"}
        m = re.fullmatch(r"(?:(upper|lower|middle|mid)\s+(?:bollinger\s+)?band|bollinger\s+(upper|lower|middle|mid)(?:\s+band)?)"
                         r"\s*(?:\(\s*(\d+)\s*,\s*(" + NUM + r")\s*\))?", p)
        if m:
            which = (m.group(1) or m.group(2)).replace("mid", "middle").replace("middledle", "middle")
            n, k = m.group(3), m.group(4)
            if not n:
                self.assume("Bollinger Band settings not stated: using (20, 2).")
            iid = self.ind("bbands", {"period": int(n or 20), "mult": float(k or 2)})
            return {"type": "indicator", "id": iid, "field": which}
        m = re.fullmatch(r"atr\s*(?:\(\s*(\d+)\s*\))?", p)
        if m:
            return {"type": "indicator", "id": self.ind("atr", {"period": int(m.group(1) or 14)})}
        m = (re.fullmatch(r"(?:(?:previous|prior|last|past)\s+)?(\d+)\s*-?\s*(bar|candle|period|day|hour|session)s?\s+(highest\s+high|lowest\s+low|high|low|highest\s+close|lowest\s+close)", p)
             or re.fullmatch(r"(highest\s+high|lowest\s+low|high|low|highest\s+close|lowest\s+close)\s+of\s+(?:the\s+)?(?:last|past|previous|prior)\s+(\d+)\s+(bar|candle|period|day|hour|session)s?", p))
        if m:
            g = m.groups()
            if g[0].isdigit():
                n, unit, what = g
            else:
                what, n, unit = g
            kind = "highest" if "high" in what else "lowest"
            src = "close" if "close" in what else ("high" if kind == "highest" else "low")
            tf = self.unit_tf(unit)
            self.assume(f"'{n}-{unit} {what}' uses the {n} completed bars BEFORE the current bar (offset 1), "
                        "so a breakout compares the current close with prior extremes.")
            return {"type": "indicator", "id": self.ind(kind, {"period": int(n)}, source=src, tf=tf), "offset": 1}
        return None

    # ---------------- atoms ----------------
    CMP = [
        (r"\s+cross(?:es|ed|ing)?\s+(?:back\s+)?(?:above|over)\s+", "crosses_above"),
        (r"\s+cross(?:es|ed|ing)?\s+(?:back\s+)?(?:below|under)\s+", "crosses_below"),
        (r"\s+(?:rises|rise|moves|move|goes|go|climbs|climb|gets|get)\s+(?:back\s+)?(?:above|over)\s+", "crosses_above"),
        (r"\s+(?:falls|fall|drops|drop|moves|move|goes|go|dips|dip|gets|get)\s+(?:back\s+)?(?:below|under)\s+", "crosses_below"),
        (r"\s*(?:\bbreaks?|\bcloses?)\s+(?:out\s+)?(?:above|over)\s+", ">"),
        (r"\s*(?:\bbreaks?|\bcloses?)\s+(?:down\s+)?(?:below|under)\s+", "<"),
        (r"\s*>=\s*|\s+is\s+at\s+least\s+|\s+(?:is\s+)?greater\s+than\s+or\s+equal\s+to\s+", ">="),
        (r"\s*<=\s*|\s+is\s+at\s+most\s+|\s+(?:is\s+)?less\s+than\s+or\s+equal\s+to\s+", "<="),
        (r"\s*>\s*|\s+(?:is\s+|are\s+|stays\s+|trades\s+|remains\s+|holds\s+)?(?:above|over|greater\s+than|higher\s+than|more\s+than)\s+", ">"),
        (r"\s*<\s*|\s+(?:is\s+|are\s+|stays\s+|trades\s+|remains\s+|holds\s+)?(?:below|under|less\s+than|lower\s+than)\s+", "<"),
    ]

    def atom(self, a: str, ref: dict | None) -> dict | None:
        a = a.replace("\u00a7", ",").strip().strip(",").strip()
        a = re.sub(r"^(?:the\s+)?(?:price\s+)?(?=closes?\s)", "", a)
        if re.fullmatch(r"(?:the\s+)?opposite(?:\s+(?:signal|crossover|cross|condition|happens|occurs|setup))?(?:\s+happens|\s+occurs)?", a):
            if ref and ref.get("type") != "compare":
                self.assume("'Opposite signal' reverses the entry's first crossing comparison only.")
            return self.flip(ref)
        m = re.fullmatch(r"(?:the\s+)?(macd\s+)?histogram\s+(turns|is|crosses)\s+(positive|negative|above\s+zero|below\s+zero)", a)
        if m:
            iid = self.last_macd or self.ind("macd", {"fast": 12, "slow": 26, "signal": 9})
            if not self.last_macd:
                self.assume("MACD parameters not stated: using (12, 26, 9).")
            pos = "positive" in m.group(3) or "above" in m.group(3)
            op = ("crosses_above" if pos else "crosses_below") if m.group(2) != "is" else (">" if pos else "<")
            return {"type": "compare", "left": {"type": "indicator", "id": iid, "field": "hist"}, "op": op,
                    "right": {"type": "value", "value": 0.0}}
        m = re.fullmatch(r"(rsi\s*(?:\(\s*\d+\s*\)|\d+)?)\s+(?:is\s+)?(oversold|overbought)", a)
        if m:
            left = self.operand(m.group(1))
            lvl = 30.0 if m.group(2) == "oversold" else 70.0
            self.assume(f"'{m.group(2)}' is interpreted as RSI {'<' if lvl == 30 else '>'} {lvl:g}.")
            return {"type": "compare", "left": left, "op": "<" if lvl == 30 else ">", "right": {"type": "value", "value": lvl}}
        for pat, op in self.CMP:
            parts = re.split(pat, " " + a + " ", maxsplit=1)
            if len(parts) == 2:
                lp, rp = parts[0].strip(), parts[1].strip()
                pr = self.primary(ref)
                if lp in ("it", "they", "this", "that") and pr:
                    if pr is not ref:
                        self.assume("'it' in the exit rule refers to the entry's crossing condition: "
                                    + "the first crossing comparison of the entry rule.")
                    left, right = pr["left"], pr["right"]
                    if rp and rp not in ("it", "them"):
                        right = self.operand(rp)
                else:
                    left = self.operand(lp)
                    right = self.operand(rp)
                if left is None or right is None:
                    return None
                if left.get("type") == "value" and right.get("type") == "value":
                    return None
                if op in (">", "<") and re.search(r"\b(?:breaks?|closes?)\b", a):
                    self.assume("'breaks/closes above/below' is evaluated on the bar's close.")
                if op.startswith("crosses") and re.search(r"\b(?:rises?|falls?|drops?|dips?|climbs?|moves?|goes|go|gets?)\b", a):
                    self.assume("'rises above / falls below' is treated as a cross (was on the other side on the previous bar).")
                return {"type": "compare", "left": left, "op": op, "right": right}
        return None

    @staticmethod
    def primary(ref: dict | None) -> dict | None:
        """The compare an exit like 'when it crosses below' refers to: the first crossing (else first) comparison."""
        if not ref:
            return None
        if ref.get("type") == "compare":
            return ref
        flat, stack = [], [ref]
        while stack:
            c = stack.pop(0)
            if c.get("type") == "compare":
                flat.append(c)
            elif c.get("type") in ("all", "any"):
                stack.extend(c["conditions"])
        return next((c for c in flat if c["op"].startswith("crosses")), flat[0] if flat else None)

    @staticmethod
    def flip(ref: dict | None) -> dict | None:
        ref = _Builder.primary(ref)
        if not ref:
            return None
        op = {"crosses_above": "crosses_below", "crosses_below": "crosses_above", ">": "<", "<": ">",
              ">=": "<", "<=": ">"}[ref["op"]]
        return {"type": "compare", "left": ref["left"], "op": op, "right": ref["right"]}

    def condition(self, text: str, ref: dict | None) -> tuple[dict | None, list[str]]:
        text = text.strip().strip(",").strip()
        # protect commas inside parentheses, e.g. "bollinger band (20, 2)"
        text = re.sub(r"\(([^)]*)\)", lambda m: "(" + m.group(1).replace(",", "\u00a7") + ")", text)
        ors = [x for x in re.split(r"\s+or\s+", text) if x.strip()]
        groups, bad = [], []
        for o in ors:
            ands = [x for x in re.split(r"\s+and\s+|\s*,\s*(?:and\s+)?|\s+while\s+|\s+but\s+", o) if x.strip()]
            conds = []
            for a in ands:
                c = self.atom(a, ref)
                if c is None:
                    bad.append(a.strip())
                else:
                    conds.append(c)
            if conds:
                groups.append(conds[0] if len(conds) == 1 else {"type": "all", "conditions": conds})
        if bad or not groups:
            return None, bad or [text]
        return (groups[0] if len(groups) == 1 else {"type": "any", "conditions": groups}), []


# ---------------- global (non-condition) extractions ----------------
LEAD = r"(?:(?:with|using|use|set|place|and|plus|a|an)\s+)*"
TRAIL_RE = re.compile(LEAD + r"(?:trail(?:ing)?[- ]stop(?:[- ]loss)?\s*(?:of|at|=|:)?\s*(?P<v>" + NUM + r")\s*x?\s*(?P<u>%|percent|atrs?)?"
                      r"|(?P<v2>" + NUM + r")\s*(?P<u2>%|percent|x?\s*atrs?)\s+trail(?:ing)?[- ]stop(?:[- ]loss)?)")
STOP_RE = re.compile(LEAD + r"(?:(?:stop(?:[- ]?loss)?|sl)\s*(?:of|at|is|=|:)?\s*(?P<v>" + NUM + r")\s*x?\s*(?P<u>%|percent|atrs?(?:\s*\(\s*\d+\s*\))?|points?|pts|ticks?)?"
                     r"|(?P<v2>" + NUM + r")\s*x?\s*(?P<u2>%|percent|atrs?|points?|pts|ticks?)?\s*(?:initial\s+)?stop(?:[- ]?loss)?)")
TP_RE = re.compile(LEAD + r"(?:(?:(?:take[- ]?profit|profit[- ]target|target|tp)\s*(?:of|at|is|=|:)?\s*)?(?P<v3>" + NUM + r")\s*:\s*1\b\s*(?:reward(?:[- ]to[- ]risk)?|risk[- ]reward|r:r|rr)?(?:\s+(?:target|ratio|take[- ]profit))?"
                   r"|(?:take[- ]?profit|profit[- ]target|target|tp)\s*(?:of|at|is|=|:)?\s*(?P<v>" + NUM + r")\s*x?\s*(?P<u>%|percent|atrs?|points?|pts|ticks?|r\b|times\s+(?:the\s+)?risk|x\s+risk)?"
                   r"|(?P<v2>" + NUM + r")\s*(?P<u2>%|percent|r|atrs?|points?|ticks?)\s+(?:take[- ]?profit|profit[- ]target|target)"
                   r"|reward[- ]to[- ]risk\s+(?:ratio\s+)?(?:of\s+)?(?P<v4>" + NUM + r"))")
SIZE_RES = [
    (re.compile(LEAD + r"risk(?:ing)?\s+(?P<v>" + NUM + r")\s*%(?:\s+of\s+(?:the\s+|my\s+)?(?:equity|capital|account|balance))?(?:\s+per\s+trade|\s+on\s+each\s+trade)?"), "risk_percent"),
    (re.compile(LEAD + r"(?:trade\s+|buy\s+|sell\s+|size\s+of\s+|position\s+size\s+(?:of\s+)?)?(?P<v>\d+)\s+(?:micro\s+|mini\s+)?contracts?\b"), "fixed_qty"),
    (re.compile(LEAD + r"(?:position\s+size\s+(?:of\s+)?|allocate\s+|invest\s+)?(?P<v>" + NUM + r")\s*%\s+of\s+(?:the\s+|my\s+)?(?:equity|capital|account|balance|portfolio)"), "percent_equity"),
    (re.compile(LEAD + r"\$\s?(?P<v>[\d,]+(?:\.\d+)?)\s*(?:notional|per\s+trade|position|worth)"), "fixed_notional"),
    (re.compile(LEAD + r"(?:position\s+size|size)\s*(?:of|=|:)?\s*(?P<v>" + NUM + r")\s*(?:units?|coins?|btc|eth)"), "fixed_qty"),
]
TF_RE = re.compile(r"(?:\b(?:on|using|use|trade)\s+)?(?:the\s+|a\s+)?(?:(?P<n>\d+)\s*-?\s*|\b)(?P<u>minutes?|mins?|min|m|hours?|hrs?|hr|h|days?|d|daily|hourly|four[- ]hour|one[- ]hour)\s*(?:chart|timeframe|time\s+frame|bars|candles|candlesticks)\b"
                   r"|\btime\s*frame\s*(?:of|is|=|:)?\s*(?P<n2>\d+)\s*(?P<u2>m|h|d|min|hour|day)s?\b")
TIME_EXIT_RES = [
    re.compile(LEAD + r"(?:exit|close|get\s+out)\s+(?:the\s+)?(?:trade|position)?\s*after\s+(?P<v>\d+)\s+(?P<u>bars?|candles?|hours?|days?)"),
    re.compile(LEAD + r"(?:hold|holding)\s+(?:for\s+)?(?:at\s+most|max(?:imum)?|up\s+to|no\s+more\s+than)\s+(?P<v>\d+)\s+(?P<u>bars?|candles?|hours?|days?)"),
    re.compile(LEAD + r"max(?:imum)?\s+(?:holding\s+)?(?:period|time|hold)\s+(?:of\s+)?(?P<v>\d+)\s+(?P<u>bars?|candles?|hours?|days?)"),
]
DIR_RES = [
    (re.compile(r"\b(?:long\s+only|only\s+(?:go\s+)?long|longs\s+only|no\s+shorts?|no\s+short\s+(?:trades|selling))\b"), "long"),
    (re.compile(r"\b(?:short\s+only|only\s+(?:go\s+)?short|shorts\s+only|no\s+longs?)\b"), "short"),
    (re.compile(r"\b(?:long\s+and\s+short|both\s+(?:long\s+and\s+short|directions|sides)|trade\s+both\s+ways)\b"), "both"),
]
INTENTS = [
    ("exit_short", r"\b(?:buy\s+to\s+cover|cover(?:\s+(?:the\s+|any\s+|my\s+)?shorts?)?|exit\s+(?:the\s+|a\s+|my\s+|any\s+)?shorts?|close\s+(?:the\s+|a\s+|my\s+|any\s+)?shorts?(?:\s+positions?)?|short\s+exit)\b"),
    ("exit_long", r"\b(?:exit\s+(?:the\s+|a\s+|my\s+|any\s+)?longs?(?:\s+positions?)?|close\s+(?:the\s+|a\s+|my\s+|any\s+)?longs?(?:\s+positions?)?|sell\s+(?:the\s+|my\s+)?longs?|long\s+exit)\b"),
    ("entry_short", r"\b(?:sell\s+short|short[- ]sell|go\s+short|enter\s+(?:a\s+)?short(?:\s+position)?|open\s+(?:a\s+)?short(?:\s+position)?|short\s+entry|^short)\b"),
    ("entry_long", r"\b(?:buy|go\s+long|enter\s+(?:a\s+)?long(?:\s+position)?|open\s+(?:a\s+)?long(?:\s+position)?|long\s+entry|^long|enter|get\s+in)\b"),
    ("exit_any", r"\b(?:exit(?:\s+(?:the\s+)?(?:position|trade))?|close\s+(?:the\s+|out\s+(?:the\s+)?)?(?:position|trade)|close\s+out|get\s+out|flatten|take\s+profits?)\b"),
    ("sell", r"\bsell\b"),
]
FAST_SLOW_RE = re.compile(r"\b(?P<w>fast(?:er)?|slow(?:er)?|short(?:er)?[- ]term|long(?:er)?[- ]term)\s+(?P<k>ema|sma|wma|ma|moving\s+average)s?\b")


def _norm(text: str) -> str:
    t = text.replace("’", "'").replace("–", "-").replace("—", "-").replace("≥", ">=").replace("≤", "<=")
    t = re.sub(r"[ \t]+", " ", t.lower())
    return t


def _cleanup(s: str) -> str:
    s = re.sub(r"\s+", " ", s).strip(" ,;:-")
    s = re.sub(r"^(?:and|then|also|plus|with|using|a|an)\s+", "", s)
    s = re.sub(r"\s+(?:and|with|using|a|an|then)$", "", s)
    return s.strip(" ,;:-")


ZONE_RE = re.compile(r"recovery\s*(?:gap|cycle|zone)|zone\s*recovery|recoverygap|hedge\s*trades?")


def parse_zone(raw: str, t: str, timeframe: str, name: str | None, tick: float | None) -> ParseResult:
    """Zone-recovery (hedged, sequence-sized) description -> zone_recovery strategy."""
    assumptions: list[str] = []
    errors: list[str] = []
    num = r"(\d+(?:\.\d+)?)"
    gap = None
    for rx in (r"recovery\s*gap\D{0,25}?" + num + r"\s*points?", r"recoverygap\D{0,25}?" + num + r"\s*points?",
               num + r"\s*points?\s*\(?\s*the\s*recovery\s*gap", r"gap\s*(?:is|of|=|:)\s*" + num + r"\s*points?",
               r"against\s+you\s+by\s+" + num + r"\s*points?"):
        m = re.search(rx, t)
        if m:
            gap = float(m.group(1))
            break
    if gap is None:
        gap = 200.0
        assumptions.append("No recovery gap found: using 200 points.")
    lots = [float(x) for x in re.findall(num + r"\s*lots?\b", t)]
    seq: list[float] = []
    for x in lots:
        if not seq or x != seq[-1]:
            seq.append(x)
    if not seq:
        seq = [0.01, 0.02, 0.04, 0.08, 0.16, 0.32, 0.64, 1.28]
        assumptions.append("No lot sequence found: using 0.01 doubling to 1.28 (8 legs).")
    elif len(seq) == 1:
        seq = [seq[0] * 2 ** k for k in range(8)]
        assumptions.append(f"Only a starting size was given: doubling from {seq[0]:g} for 8 legs.")
    tp = None
    m = re.search(r"take\s*-?\s*profit\D{0,20}?" + num + r"\s*points?", t)
    if m:
        tp = float(m.group(1))
    else:
        tp = gap
        assumptions.append(f"Take profit not given as a number: using {tp:g} points beyond each zone line "
                           "(equal to the recovery gap). Change it under Zone recovery settings.")
    tf = timeframe
    mt = TF_RE.search(t)
    if mt and _tf_from_words(mt.group("n") or mt.group("n2"), mt.group("u") or mt.group("u2")):
        tf = _tf_from_words(mt.group("n") or mt.group("n2"), mt.group("u") or mt.group("u2"))
    else:
        assumptions.append(f"Timeframe not given: using the selected timeframe ({timeframe}). Levels are checked inside "
                           "each bar, so a finer timeframe (1m-15m) gives a more accurate simulation.")
    entry = None
    m = re.search(r"entry\s*(?:level|price)\s*(?:of|at|is|=|:)?\s*" + num, t)
    if m:
        entry = float(m.group(1))
    else:
        assumptions.append("No initial entry price given: each cycle starts at the next bar's open, and a new cycle "
                           "starts after the previous one closes ('no recovery cycle is active').")
    first = "short" if re.match(r"\W*(?:sell|go short|short)\b", t) else "long"
    ps = None
    mps = re.search(r"(?:1\s*point|point\s*size)\s*(?:is|=|:)?\s*" + num, t)
    if mps:
        ps = float(mps.group(1))
    else:
        assumptions.append("1 point = the selected instrument's tick size (0.01 on XAUUSDT, 0.10 on COMEX GC). "
                           "It follows the instrument you pick; set 'Point size' to fix it to your broker's point.")
    assumptions.append("1 lot = 100 units (the usual XAUUSD contract: 100 oz), so 0.01 lots = 1 oz. Change 'units per lot' if your broker differs.")
    assumptions.append(f"After the last leg ({seq[-1]:g} lots), if the next recovery trigger is hit, the whole cycle is closed at a loss. "
                       "You can switch this to 'hold' in the settings.")
    assumptions.append("All open legs close together when either TakeProfit level is reached.")
    sd = {"name": name or "Zone recovery cycle", "source_text": raw, "timeframe": tf, "mode": "zone_recovery",
          "direction": "both",
          "zone_recovery": {"first_direction": first, "start": "price_level" if entry else "immediate", "entry_level": entry,
                            "gap_points": gap, "take_profit_points": tp, "point_size": ps, "lot_sequence": seq[:20],
                            "units_per_lot": 100, "after_max_legs": "close_cycle", "restart": True}}
    if len(seq) > 20:
        errors.append("The lot sequence has more than 20 legs; at most 20 are supported.")
    try:
        s = Strategy.model_validate(sd)
    except ValidationError as e:
        return ParseResult(ok=False, assumptions=assumptions,
                           errors=[er.get("msg", str(er)).replace("Value error, ", "") for er in e.errors()])
    if errors:
        return ParseResult(ok=False, assumptions=assumptions, errors=errors)
    return ParseResult(ok=True, strategy=s.model_dump(), readable=describe(s), assumptions=assumptions)


def parse_strategy(text: str, timeframe: str = "1h", default_sizing: dict | None = None,
                   resolutions: dict[str, str] | None = None, name: str | None = None,
                   instrument_tick_size: float | None = None) -> ParseResult:
    resolutions = resolutions or {}
    if ZONE_RE.search(_norm(text or "")):
        return parse_zone(text, _norm(text), timeframe, name, instrument_tick_size)
    questions: list[Question] = []
    errors: list[str] = []
    raw = text or ""
    t = _norm(raw)
    if not t.strip():
        return ParseResult(ok=False, errors=["Enter a strategy description."])

    # ---- fast/slow MA without periods: material ambiguity
    fs = FAST_SLOW_RE.findall(t)
    if fs:
        choice = resolutions.get("ma_periods")
        if choice:
            fast, slow = choice.split("_")
            def _rep(m):
                w = m.group("w")
                n = fast if (w.startswith("fast") or w.startswith("short")) else slow
                return f"{n} {m.group('k')}"
            t = FAST_SLOW_RE.sub(_rep, t)
        else:
            questions.append(Question(id="ma_periods", text="Which periods should the fast and slow moving averages use?",
                                      options=[QOption(id="9_21", label="9 / 21"), QOption(id="20_50", label="20 / 50"),
                                               QOption(id="50_200", label="50 / 200")]))

    # ---- timeframe
    tf = timeframe
    m = TF_RE.search(t)
    b0 = _Builder(timeframe)
    if m:
        cand = _tf_from_words(m.group("n") or m.group("n2"), m.group("u") or m.group("u2"))
        if cand:
            tf = cand
            t = t[: m.start()] + " . " + t[m.end():]
        else:
            questions.append(Question(id="timeframe", blocking=True,
                                      text=f"The timeframe '{m.group(0).strip()}' is not supported. Supported: {', '.join(TIMEFRAMES)}."))
    else:
        b0.assume(f"No timeframe in the text: using the selected test timeframe ({timeframe}).")
    b = _Builder(tf)
    b.assumptions = b0.assumptions

    strat: dict[str, Any] = {"name": name or "Interpreted strategy", "source_text": raw, "timeframe": tf}

    # ---- trailing, stop, target
    def unit_q(qid: str, what: str, value: str) -> str | None:
        r = resolutions.get(qid)
        if r:
            return r
        questions.append(Question(id=qid, text=f"The {what} of {value} has no unit. Is it percent, price points, ticks or ATR multiples?",
                                  options=[QOption(id="percent", label=f"{value}%"), QOption(id="points", label=f"{value} price points"),
                                           QOption(id="ticks", label=f"{value} ticks"), QOption(id="atr", label=f"{value} x ATR(14)")]))
        return None

    def unit_map(u: str | None) -> str | None:
        if not u:
            return None
        u = u.strip()
        if u in ("%", "percent"):
            return "percent"
        if "atr" in u:
            return "atr"
        if u.startswith("point") or u == "pts":
            return "points"
        if u.startswith("tick"):
            return "ticks"
        if u in ("r",) or "risk" in u:
            return "r_multiple"
        return None

    m = TRAIL_RE.search(t)
    if m:
        v = m.group("v") or m.group("v2")
        u = unit_map(m.group("u") or m.group("u2")) or unit_q("trail_unit", "trailing stop", v)
        if u in ("points", "ticks"):
            errors.append("Trailing stops support percent or ATR units only.")
        elif u:
            strat["trailing_stop"] = {"type": u, "value": float(v)}
        t = t[: m.start()] + " . " + t[m.end():]
    m = STOP_RE.search(t)
    if m:
        v = m.group("v") or m.group("v2")
        u = unit_map(m.group("u") or m.group("u2")) or unit_q("stop_unit", "stop loss", v)
        if u == "r_multiple":
            errors.append("A stop loss cannot be expressed in R.")
        elif u:
            strat["stop_loss"] = {"type": u, "value": float(v)}
            ap = re.search(r"atr\s*\(\s*(\d+)\s*\)", m.group(0))
            if ap:
                strat["stop_loss"]["atr_period"] = int(ap.group(1))
        t = t[: m.start()] + " . " + t[m.end():]
    m = TP_RE.search(t)
    if m:
        if m.group("v3") or m.group("v4"):
            strat["take_profit"] = {"type": "r_multiple", "value": float(m.group("v3") or m.group("v4"))}
        else:
            v = m.group("v") or m.group("v2")
            u = unit_map(m.group("u") or m.group("u2")) or unit_q("tp_unit", "take profit", v)
            if u:
                strat["take_profit"] = {"type": u, "value": float(v)}
        t = t[: m.start()] + " . " + t[m.end():]
    for key in ("stop_loss", "take_profit"):
        if strat.get(key, {}).get("type") == "ticks" and not instrument_tick_size:
            b.assume("Tick-based distances use the selected instrument's tick size.")
    if strat.get("stop_loss", {}).get("type") == "atr" or strat.get("take_profit", {}).get("type") == "atr":
        b.assume("ATR-based stops/targets use ATR(14) measured at the signal bar unless a period is given.")

    # ---- sizing
    for rx, kind in SIZE_RES:
        m = rx.search(t)
        if m:
            v = float(m.group("v").replace(",", ""))
            strat["sizing"] = {"type": kind, "value": v}
            t = t[: m.start()] + " . " + t[m.end():]
            break
    if "sizing" not in strat:
        ds = default_sizing or {"type": "fixed_qty", "value": 1}
        strat["sizing"] = dict(ds)
        lbl = {"fixed_qty": f"{ds['value']:g} contract(s)/unit(s)", "percent_equity": f"{ds['value']:g}% of equity",
               "risk_percent": f"risk {ds['value']:g}% per trade", "fixed_notional": f"{ds['value']:g} notional"}[ds["type"]]
        b.assume(f"No position size in the text: using {lbl} (edit under Sizing).")

    # ---- time exit
    for rx in TIME_EXIT_RES:
        m = rx.search(t)
        if m:
            n, u = int(m.group("v")), m.group("u").rstrip("s")
            bars = n
            if u in ("hour", "day"):
                per = to_delta("1h" if u == "hour" else "1d") * n
                bars = max(1, int(per / to_delta(tf)))
                b.assume(f"'{n} {u}s' converted to {bars} {tf} bars.")
            strat["max_bars_in_trade"] = bars
            t = t[: m.start()] + " . " + t[m.end():]
            break

    # ---- explicit direction
    explicit_dir = None
    for rx, d in DIR_RES:
        m = rx.search(t)
        if m:
            explicit_dir = d
            t = t[: m.start()] + " . " + t[m.end():]
            break

    # leftover risk words we failed to read
    for kw, qid in (("stop", "stop_unparsed"), ("target", "tp_unparsed"), ("take profit", "tp_unparsed"), ("risk", "risk_unparsed")):
        if re.search(rf"\b{kw}\b", t) and qid not in [q.id for q in questions]:
            snippet = re.search(rf"[^.;\n]*\b{kw}\b[^.;\n]*", t).group(0).strip()
            questions.append(Question(id=qid, text=f"I couldn't interpret '{snippet}'. Supported forms: 'stop loss 2%', "
                                      "'1.5 ATR stop', 'take profit 3%', '2R target', 'risk 1% per trade'. Rephrase it, or set it in the rules editor."))

    # ---- clauses
    clauses = re.split(
        r"[;!?\n]+|\.(?!\d)|(?<!\d)\."
        r"|,\s*(?:and\s+|then\s+)?(?=(?:exit|sell|close\s+(?:the|a|my|any|out|longs?|shorts?|positions?|trades?)|cover|buy|go\s+long|go\s+short|short\s+when|enter|open\s+a|take\s+profits?\s+when)\b)"
        r"|\s+(?:and\s+then|then)\s+"
        r"|\s+and\s+(?=(?:exit|sell|close\s+(?:the|a|my|any|out|longs?|shorts?|positions?|trades?)|cover|go\s+short|go\s+long|short\s+when|buy|enter)\b)", t)
    has_short_language = bool(re.search(INTENTS[2][1], t)) or explicit_dir in ("short", "both")
    pending: dict[str, list[tuple[int, str]]] = {k: [] for k in ("entry_long", "entry_short", "exit_long", "exit_short", "exit_any")}
    carry: str | None = None
    for i, cl in enumerate(clauses):
        cl = _cleanup(cl or "")
        if not cl or re.fullmatch(r"(?:the|a|an|and|with|use|using|per\s+trade|trade|of|on)+", cl):
            continue
        intent, match = None, None
        for name_, rx in INTENTS:
            mm = re.search(rx, cl)
            if mm:
                intent, match = name_, mm
                break
        if intent is None and re.match(r"(?:if|when(?:ever)?|once)\s+", cl) and carry is None:
            carry = cl
            continue
        if intent is not None and carry and not _cleanup(cl[: match.start()] + " " + cl[match.end():]):
            cl = cl + " " + carry
            match = re.search(dict(INTENTS)[intent], cl)
        elif carry:
            questions.append(Question(id=f"clause_{i - 1}", text=f"I couldn't tell what to do with: '{carry}'. Start the sentence with "
                                      "'Buy when', 'Go short when', 'Exit long when', 'Cover when' or 'Exit when'."))
        carry = None
        if intent is None:
            questions.append(Question(id=f"clause_{i}", text=f"I couldn't tell what to do with: '{cl}'. Start the sentence with "
                                      "'Buy when', 'Go short when', 'Exit long when', 'Cover when' or 'Exit when'."))
            continue
        cond = _cleanup(cl[: match.start()] + " " + cl[match.end():])
        cond = re.sub(r"^(?:(?:a|an|the)\s+)?(?:position|trade|positions|trades)?\s*", "", cond)
        cond = re.sub(r"^(?:when(?:ever)?|if|once|as\s+soon\s+as|after)\s+", "", cond)
        cond = re.sub(r"^(?:on|at|upon)\s+(?=(?:the\s+|an?\s+)?opposite)", "", cond)
        cond = re.sub(r"\s+(?:when(?:ever)?|if|once)\s+", " ", cond)
        cond = re.sub(r",?\s*(?:when(?:ever)?|if|once)$", "", cond)
        cond = _cleanup(cond)
        if intent == "sell":
            if has_short_language:
                r = resolutions.get(f"sell_{i}")
                if r:
                    intent = r
                else:
                    questions.append(Question(id=f"sell_{i}", text=f"In '{cl}', does 'sell' mean close a long position, or open a short?",
                                              options=[QOption(id="exit_long", label="Close the long"), QOption(id="entry_short", label="Open a short")]))
                    continue
            else:
                intent = "exit_long"
                b.assume(f"'sell' in '{cl}' is interpreted as closing long positions (no short selling described).")
        if not cond:
            questions.append(Question(id=f"nocond_{i}", text=f"'{cl}' has no condition. Add one, e.g. '... when RSI crosses above 70'."))
            continue
        pending[intent].append((i, cond))

    if carry:
        questions.append(Question(id="clause_end", text=f"I couldn't tell what to do with: '{carry}'. Start the sentence with "
                                  "'Buy when', 'Go short when', 'Exit long when', 'Cover when' or 'Exit when'."))

    # entries first (exits may refer to them)
    built: dict[str, dict | None] = {}
    for key in ("entry_long", "entry_short"):
        conds = []
        for i, c in pending[key]:
            cond, bad = b.condition(c, None)
            if bad and not (fs and "ma_periods" not in resolutions and all(FAST_SLOW_RE.search(x) for x in bad)):
                questions.append(Question(id=f"unparsed_{i}", text=f"I couldn't interpret: {', '.join(repr(x) for x in bad)}. "
                                          "Rephrase with supported indicators and comparisons, or edit the rules directly."))
            elif cond:
                conds.append(cond)
        built[key] = None if not conds else (conds[0] if len(conds) == 1 else {"type": "any", "conditions": conds})

    direction = explicit_dir
    inferred = "both" if built["entry_long"] and built["entry_short"] else ("long" if built["entry_long"] else ("short" if built["entry_short"] else None))
    if direction and inferred and direction != inferred and direction != "both":
        errors.append(f"The text says '{direction} only' but describes {inferred} entries.")
    if direction == "both" and inferred in ("long", "short"):
        errors.append("The text says long and short but only one entry direction is described.")
    direction = direction if direction and direction != "both" else inferred
    if direction is None and not [q for q in questions]:
        errors.append("No entry rule found. Describe when to buy and/or go short.")

    if pending["exit_any"]:
        if direction == "both":
            for i, c in pending["exit_any"]:
                r = resolutions.get(f"exitany_{i}")
                if not r:
                    questions.append(Question(id=f"exitany_{i}", text=f"Does the exit rule '{c}' apply to long trades, short trades, or both?",
                                              options=[QOption(id="both", label="Both"), QOption(id="exit_long", label="Longs only"),
                                                       QOption(id="exit_short", label="Shorts only")]))
                    continue
                targets = ["exit_long", "exit_short"] if r == "both" else [r]
                for tg in targets:
                    pending[tg].append((i, c))
        else:
            tg = "exit_short" if direction == "short" else "exit_long"
            pending[tg] += pending["exit_any"]

    for key, ref_key in (("exit_long", "entry_long"), ("exit_short", "entry_short")):
        conds = []
        ref = built.get(ref_key)
        for i, c in pending[key]:
            cond, bad = b.condition(c, ref)
            if bad:
                questions.append(Question(id=f"unparsed_x{i}", text=f"I couldn't interpret the exit condition: {', '.join(repr(x) for x in bad)}. "
                                          "Rephrase it (e.g. 'exit when RSI crosses above 70' or 'exit on the opposite crossover')."))
            elif cond:
                conds.append(cond)
        built[key] = None if not conds else (conds[0] if len(conds) == 1 else {"type": "any", "conditions": conds})

    has_generic_exit = any(k in strat for k in ("stop_loss", "take_profit", "trailing_stop", "max_bars_in_trade"))
    for d, ek, nk in (("long", "exit_long", "entry_long"), ("short", "exit_short", "entry_short")):
        if direction in (d, "both") and built.get(nk) and not built.get(ek) and not has_generic_exit and direction != "both":
            r = resolutions.get(f"noexit_{d}")
            flip = _Builder.flip(built[nk])
            if r == "flip" and flip:
                built[ek] = flip
                b.assume(f"{d.title()} trades exit when the entry condition reverses.")
            elif r == "bars20":
                strat["max_bars_in_trade"] = 20
            else:
                opts = ([QOption(id="flip", label="When the entry condition reverses")] if flip else []) + \
                       [QOption(id="bars20", label="After 20 bars")]
                questions.append(Question(id=f"noexit_{d}", text=f"No exit is described for {d} trades. How should they exit?", options=opts))
    if direction == "both" and not built.get("exit_long") and not built.get("exit_short") and not has_generic_exit:
        b.assume("Long and short with no separate exit rules: each opposite entry signal closes and reverses the position.")

    if direction:
        strat["direction"] = direction
    for k in ("entry_long", "exit_long", "entry_short", "exit_short"):
        if built.get(k):
            strat[k] = built[k]
    strat["indicators"] = list(b.indicators.values())
    b.assume("Signals are evaluated at each bar's close and orders fill on a later bar per the Execution settings (default: next bar's open).")

    blocking = [q for q in questions if q.blocking]
    if errors or blocking:
        return ParseResult(ok=False, strategy=None, assumptions=b.assumptions, questions=questions, errors=errors)
    try:
        s = Strategy.model_validate(strat)
    except ValidationError as e:
        msgs = [err.get("msg", str(err)).replace("Value error, ", "") for err in e.errors()]
        return ParseResult(ok=False, assumptions=b.assumptions, questions=questions, errors=msgs)
    return ParseResult(ok=True, strategy=s.model_dump(), readable=describe(s), assumptions=b.assumptions,
                       questions=questions, errors=[])


SAMPLE_STRATEGY_NAME = "SAMPLE - EMA crossover (workflow demo only, not a recommendation)"
SAMPLE_STRATEGY_TEXT = (
    "Buy when the 20 EMA crosses above the 50 EMA and RSI(14) is above 50. "
    "Exit long when the 20 EMA crosses below the 50 EMA. "
    "Use a 2 ATR stop and a 3R target. Risk 1% per trade. Long only."
)
