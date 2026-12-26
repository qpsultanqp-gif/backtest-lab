"""Constrained, declarative strategy representation.

Strategies are data, never code: a fixed set of indicators, operands and comparison
operators combined with all/any/not. Look-ahead is impossible by construction - operands
can only reference the current or past bars (offset >= 0) and higher-timeframe indicators
only expose completed bars.
"""
from __future__ import annotations

import re
from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, Field, field_validator, model_validator

from ..timeframes import normalize

IndicatorType = Literal["sma", "ema", "wma", "rsi", "macd", "bbands", "atr", "highest", "lowest", "roc", "stdev", "session_range"]
TimeZone = Literal["UTC", "Europe/London", "America/New_York", "Asia/Tokyo"]
TimeField = Literal["hour", "minute", "weekday", "time_of_day"]
PriceField = Literal["open", "high", "low", "close", "volume", "hl2", "hlc3"]

INDICATOR_PARAMS: dict[str, dict[str, tuple[float, float, float]]] = {
    # name: {param: (default, min, max)}
    "sma": {"period": (20, 1, 2000)},
    "ema": {"period": (20, 1, 2000)},
    "wma": {"period": (20, 1, 2000)},
    "rsi": {"period": (14, 2, 500)},
    "macd": {"fast": (12, 1, 500), "slow": (26, 2, 1000), "signal": (9, 1, 500)},
    "bbands": {"period": (20, 2, 1000), "mult": (2.0, 0.1, 10)},
    "atr": {"period": (14, 1, 500)},
    "highest": {"period": (20, 1, 2000)},
    "lowest": {"period": (20, 1, 2000)},
    "roc": {"period": (10, 1, 2000)},
    "stdev": {"period": (20, 2, 2000)},
    # high/low of the most recent COMPLETED window [start, end) (hours, in the indicator's tz)
    "session_range": {"start": (0, 0, 24), "end": (7, 0, 24)},
}
INDICATOR_FIELDS: dict[str, list[str]] = {
    "macd": ["line", "signal", "hist"],
    "bbands": ["upper", "middle", "lower"],
    "session_range": ["high", "low", "mid", "width"],
}
INTEGER_PARAMS = {"period", "fast", "slow", "signal"}
ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
ParamValue = Union[float, int, str]


class IndicatorSpec(BaseModel):
    id: str
    type: IndicatorType
    source: PriceField = "close"
    params: dict[str, ParamValue] = Field(default_factory=dict)
    timeframe: str | None = Field(default=None, description="Optional higher timeframe; only completed higher-TF bars are used.")
    tz: TimeZone = Field(default="UTC", description="Time zone for session_range hours (daylight saving handled).")

    @field_validator("id")
    @classmethod
    def _id(cls, v: str) -> str:
        if not ID_RE.match(v):
            raise ValueError("indicator id must be lowercase letters/digits/underscore, starting with a letter (max 32)")
        return v

    @field_validator("timeframe")
    @classmethod
    def _tf(cls, v: str | None) -> str | None:
        return normalize(v) if v else None

    @model_validator(mode="after")
    def _params(self) -> "IndicatorSpec":
        allowed = INDICATOR_PARAMS[self.type]
        for k in self.params:
            if k not in allowed:
                raise ValueError(f"{self.type} has no parameter '{k}' (allowed: {', '.join(allowed)})")
        for k, (default, lo, hi) in allowed.items():
            v = self.params.get(k, default)
            if isinstance(v, str):
                if not re.fullmatch(r"\$[a-z][a-z0-9_]{0,31}", v):
                    raise ValueError(f"{self.id}.{k}: use a number or a $parameter reference")
                continue
            if not (lo <= float(v) <= hi):
                raise ValueError(f"{self.id}.{k}={v} is outside the allowed range [{lo}, {hi}]")
            if k in INTEGER_PARAMS and float(v) != int(v):
                raise ValueError(f"{self.id}.{k} must be a whole number")
        return self


class IndicatorOperand(BaseModel):
    type: Literal["indicator"] = "indicator"
    id: str
    field: str | None = None
    offset: int = Field(default=0, ge=0, le=1000, description="Bars back; negative (future) offsets are not allowed.")


class PriceOperand(BaseModel):
    type: Literal["price"] = "price"
    field: PriceField = "close"
    offset: int = Field(default=0, ge=0, le=1000)


class ValueOperand(BaseModel):
    type: Literal["value"] = "value"
    value: float


class TimeOperand(BaseModel):
    """Clock time at the CLOSE of the bar (when the signal is evaluated; fills happen at that moment or later).
    weekday: 0 = Monday ... 6 = Sunday. time_of_day: hours as a decimal (13.5 = 13:30)."""
    type: Literal["time"] = "time"
    field: TimeField = "hour"
    tz: TimeZone = "UTC"


class ParamOperand(BaseModel):
    type: Literal["param"] = "param"
    name: str


Operand = Annotated[Union[IndicatorOperand, PriceOperand, ValueOperand, ParamOperand, TimeOperand], Field(discriminator="type")]
CompareOp = Literal[">", "<", ">=", "<=", "crosses_above", "crosses_below"]


class Compare(BaseModel):
    type: Literal["compare"] = "compare"
    left: Operand
    op: CompareOp
    right: Operand


class AllOf(BaseModel):
    type: Literal["all"] = "all"
    conditions: list["Condition"] = Field(min_length=1, max_length=20)


class AnyOf(BaseModel):
    type: Literal["any"] = "any"
    conditions: list["Condition"] = Field(min_length=1, max_length=20)


class Not(BaseModel):
    type: Literal["not"] = "not"
    condition: "Condition"


Condition = Annotated[Union[Compare, AllOf, AnyOf, Not], Field(discriminator="type")]
AllOf.model_rebuild()
AnyOf.model_rebuild()
Not.model_rebuild()


class StopSpec(BaseModel):
    type: Literal["none", "percent", "atr", "points", "ticks", "level"] = "none"
    value: ParamValue = 0
    atr_period: int = Field(default=14, ge=1, le=500)
    long_level: str | None = Field(default=None, description="level stop: indicator for long stops, e.g. 'asia.low'")
    short_level: str | None = Field(default=None, description="level stop: indicator for short stops, e.g. 'asia.high'")


class TakeProfitSpec(BaseModel):
    type: Literal["none", "percent", "atr", "points", "ticks", "r_multiple"] = "none"
    value: ParamValue = 0
    atr_period: int = Field(default=14, ge=1, le=500)


class TrailingSpec(BaseModel):
    type: Literal["none", "percent", "atr"] = "none"
    value: ParamValue = 0
    atr_period: int = Field(default=14, ge=1, le=500)


class Sizing(BaseModel):
    type: Literal["fixed_qty", "fixed_notional", "percent_equity", "risk_percent"] = "fixed_qty"
    value: ParamValue = 1
    max_leverage: float = Field(default=10.0, gt=0, le=125,
                                description="Cap on position notional / equity for percent_equity and risk_percent sizing.")


class ZoneRecoveryConfig(BaseModel):
    """Hedged zone-recovery (martingale-style) cycle. Distances are in instrument POINTS (point_size each)."""
    first_direction: Literal["long", "short", "trend"] = Field(
        default="long", description="trend: leg 1 follows the daily trend (prior day's close vs its EMA of trend_days closes)")
    trend_days: int = Field(default=20, ge=2, le=400, description="EMA length in trend_timeframe bars (days by default)")
    trend_timeframe: Literal["1d", "4h"] = Field(
        default="1d", description="Candles the trend is read from. Only completed candles are used (4h candles are aligned to 00:00 UTC)")
    start: Literal["immediate", "price_level"] = Field(
        default="immediate", description="immediate: open leg 1 at the next bar open (and again after each cycle); "
                                          "price_level: open leg 1 when price reaches entry_level")
    entry_level: float | None = Field(default=None, gt=0)
    gap_points: float = Field(default=200, gt=0, description="RecoveryGAP between the long line and the short line")
    take_profit_points: float = Field(default=200, gt=0, description="Distance beyond each zone line where the whole cycle closes")
    point_size: float | None = Field(default=None, gt=0, description="Price value of 1 point; default = instrument tick size")
    lot_sequence: list[float] = Field(default_factory=lambda: [0.01, 0.02, 0.04, 0.08, 0.16, 0.32, 0.64, 1.28],
                                      min_length=1, max_length=20)
    units_per_lot: float = Field(default=100, gt=0, description="Underlying units in 1 lot (e.g. 100 oz for XAUUSD)")
    after_max_legs: Literal["close_cycle", "hold"] = Field(
        default="close_cycle", description="When the trigger for a leg beyond the sequence is hit: close the whole "
                                           "cycle at that price, or hold the legs until a take-profit or the end")
    restart: bool = True
    max_cycles: int | None = Field(default=None, ge=1, le=100000)
    # --- adaptive options (all optional; defaults reproduce the classic fixed-points behaviour) ---
    gap_mode: Literal["points", "atr"] = Field(
        default="points", description="atr: gap and take-profit are multiples of the prior completed days' average true range, "
                                      "fixed for each cycle when it starts")
    gap_atr_mult: float = Field(default=0.25, gt=0, le=10, description="gap = this x daily ATR (atr mode)")
    tp_atr_mult: float = Field(default=0.25, gt=0, le=20, description="take-profit distance = this x daily ATR (atr mode)")
    atr_days: int = Field(default=14, ge=2, le=200)
    start_hours: tuple[float, float] | None = Field(
        default=None, description="Only start NEW cycles when the clock (start_tz) is within [from, to) hours; open cycles always continue")
    start_tz: Literal["UTC", "Europe/London", "America/New_York", "Asia/Tokyo"] = "America/New_York"
    no_start_weekdays: list[int] = Field(default_factory=list, description="0=Mon..6=Sun: no new cycles on these days (start_tz)")
    cycle_stop_pct: float | None = Field(
        default=None, gt=0, le=100, description="Close the whole cycle if its open loss reaches this % of equity at cycle start")
    max_cycle_hours: float | None = Field(default=None, gt=0, le=10000, description="Close a cycle still open after this many hours")
    # trailing take-profit: when price crosses a TakeProfit level (up or down) the cycle is NOT closed; a stop trails the move
    trail_after_tp: bool = Field(default=False, description="Trail a stop after either TakeProfit level is crossed instead of closing there")
    trail_atr_mult: float = Field(default=0.2, gt=0, le=20, description="Trail distance = this x daily ATR (atr gap mode)")
    trail_points: float = Field(default=200, gt=0, description="Trail distance in points (points gap mode)")
    trail_lock_tp: bool = Field(default=True, description="The trailing stop never goes below the TakeProfit level it crossed")

    @field_validator("lot_sequence")
    @classmethod
    def _lots(cls, v: list[float]) -> list[float]:
        if any(x <= 0 for x in v):
            raise ValueError("every lot size must be positive")
        return v

    @model_validator(mode="after")
    def _start(self) -> "ZoneRecoveryConfig":
        if self.start == "price_level" and self.entry_level is None:
            raise ValueError("price_level start needs an entry_level")
        return self


class Strategy(BaseModel):
    schema_version: Literal[1] = 1
    mode: Literal["rules", "zone_recovery"] = "rules"
    zone_recovery: ZoneRecoveryConfig | None = None
    name: str = Field(default="Untitled strategy", max_length=120)
    description: str = Field(default="", max_length=4000)
    source_text: str = Field(default="", max_length=8000)
    timeframe: str = "1h"
    direction: Literal["long", "short", "both"] = "long"
    parameters: dict[str, float] = Field(default_factory=dict)
    indicators: list[IndicatorSpec] = Field(default_factory=list, max_length=40)
    entry_long: Condition | None = None
    exit_long: Condition | None = None
    entry_short: Condition | None = None
    exit_short: Condition | None = None
    stop_loss: StopSpec = Field(default_factory=StopSpec)
    take_profit: TakeProfitSpec = Field(default_factory=TakeProfitSpec)
    trailing_stop: TrailingSpec = Field(default_factory=TrailingSpec)
    max_bars_in_trade: int | None = Field(default=None, ge=1, le=100000)
    max_entries_per_day: int | None = Field(default=None, ge=1, le=100,
                                            description="Cap on new entries per UTC calendar day.")
    reverse_on_opposite_entry: bool = Field(
        default=True, description="If both directions are enabled, an opposite entry signal closes and reverses.")
    sizing: Sizing = Field(default_factory=Sizing)

    @field_validator("timeframe")
    @classmethod
    def _tf(cls, v: str) -> str:
        return normalize(v)

    @field_validator("parameters")
    @classmethod
    def _params(cls, v: dict[str, float]) -> dict[str, float]:
        for k in v:
            if not ID_RE.match(k):
                raise ValueError(f"parameter name '{k}' must be lowercase letters/digits/underscore")
        return v

    @model_validator(mode="after")
    def _validate_refs(self) -> "Strategy":
        if self.mode == "zone_recovery":
            if self.zone_recovery is None:
                raise ValueError("zone_recovery mode needs zone_recovery settings")
            self.direction = "both"
            return self
        ids = [i.id for i in self.indicators]
        if len(ids) != len(set(ids)):
            raise ValueError("indicator ids must be unique")
        by_id = {i.id: i for i in self.indicators}
        for ind in self.indicators:
            for k, v in ind.params.items():
                if isinstance(v, str) and v[1:] not in self.parameters:
                    raise ValueError(f"{ind.id}.{k} references unknown parameter {v}")
        for spec in (self.stop_loss, self.take_profit, self.trailing_stop, self.sizing):
            if isinstance(spec.value, str):
                if not re.fullmatch(r"\$[a-z][a-z0-9_]{0,31}", spec.value) or spec.value[1:] not in self.parameters:
                    raise ValueError(f"unknown parameter reference {spec.value}")
        counter = {"n": 0}

        def walk(c: Any, depth: int) -> None:
            counter["n"] += 1
            if depth > 8:
                raise ValueError("conditions are nested too deeply (max 8)")
            if counter["n"] > 200:
                raise ValueError("too many conditions (max 200)")
            if isinstance(c, Compare):
                for o in (c.left, c.right):
                    if isinstance(o, IndicatorOperand):
                        if o.id not in by_id:
                            raise ValueError(f"condition references unknown indicator '{o.id}'")
                        fields = INDICATOR_FIELDS.get(by_id[o.id].type)
                        if fields and o.field not in fields:
                            raise ValueError(f"indicator '{o.id}' ({by_id[o.id].type}) needs field one of {fields}")
                        if not fields and o.field:
                            raise ValueError(f"indicator '{o.id}' has no field '{o.field}'")
                    if isinstance(o, ParamOperand) and o.name not in self.parameters:
                        raise ValueError(f"condition references unknown parameter '{o.name}'")
                if isinstance(c.left, (ValueOperand, ParamOperand)) and isinstance(c.right, (ValueOperand, ParamOperand)):
                    raise ValueError("a comparison needs at least one price or indicator operand")
            elif isinstance(c, (AllOf, AnyOf)):
                for x in c.conditions:
                    walk(x, depth + 1)
            elif isinstance(c, Not):
                walk(c.condition, depth + 1)

        for c in (self.entry_long, self.exit_long, self.entry_short, self.exit_short):
            if c is not None:
                walk(c, 0)
        if self.direction in ("long", "both") and self.entry_long is None:
            raise ValueError("direction includes long but there is no long entry rule")
        if self.direction in ("short", "both") and self.entry_short is None:
            raise ValueError("direction includes short but there is no short entry rule")
        has_generic_exit = (self.stop_loss.type != "none" or self.take_profit.type != "none"
                            or self.trailing_stop.type != "none" or self.max_bars_in_trade)
        if self.direction in ("long", "both") and self.exit_long is None and not has_generic_exit and not (
                self.direction == "both" and self.reverse_on_opposite_entry):
            raise ValueError("long trades have no exit (add an exit rule, stop, target, trailing stop or time exit)")
        if self.direction in ("short", "both") and self.exit_short is None and not has_generic_exit and not (
                self.direction == "both" and self.reverse_on_opposite_entry):
            raise ValueError("short trades have no exit (add an exit rule, stop, target, trailing stop or time exit)")
        if self.stop_loss.type == "level":
            need = []
            if self.direction in ("long", "both"):
                need.append(("long_level", self.stop_loss.long_level))
            if self.direction in ("short", "both"):
                need.append(("short_level", self.stop_loss.short_level))
            for name, ref in need:
                if not ref:
                    raise ValueError(f"a level stop needs {name} (e.g. 'range.low')")
                iid, _, fld = ref.partition(".")
                if iid not in by_id:
                    raise ValueError(f"level stop references unknown indicator '{iid}'")
                fields = INDICATOR_FIELDS.get(by_id[iid].type)
                if (fields and fld not in fields) or (not fields and fld):
                    raise ValueError(f"level stop '{ref}': valid fields are {fields or 'none'}")
        if self.sizing.type == "risk_percent" and self.stop_loss.type == "none":
            raise ValueError("risk-percent sizing needs a stop loss to define the risk per unit")
        if self.take_profit.type == "r_multiple" and self.stop_loss.type == "none":
            raise ValueError("an R-multiple take profit needs a stop loss")
        return self


def resolve_parameters(strategy: Strategy, overrides: dict[str, float] | None = None) -> Strategy:
    """Return a copy with every $parameter reference replaced by its numeric value."""
    params = dict(strategy.parameters)
    if overrides:
        for k, v in overrides.items():
            if k not in params:
                raise ValueError(f"unknown parameter '{k}'")
            params[k] = float(v)
    data = strategy.model_dump()
    data["parameters"] = params

    def sub(v):
        if isinstance(v, str) and v.startswith("$"):
            return params[v[1:]]
        return v

    for ind in data["indicators"]:
        ind["params"] = {k: sub(v) for k, v in ind["params"].items()}
        for k in list(ind["params"]):
            if k in INTEGER_PARAMS:
                ind["params"][k] = int(round(float(ind["params"][k])))
    for key in ("stop_loss", "take_profit", "trailing_stop", "sizing"):
        data[key]["value"] = sub(data[key]["value"])

    def walk(c):
        if c is None:
            return
        if c["type"] == "compare":
            for side in ("left", "right"):
                o = c[side]
                if o["type"] == "param":
                    c[side] = {"type": "value", "value": params[o["name"]]}
        elif c["type"] in ("all", "any"):
            for x in c["conditions"]:
                walk(x)
        elif c["type"] == "not":
            walk(c["condition"])

    for key in ("entry_long", "exit_long", "entry_short", "exit_short"):
        walk(data[key])
    return Strategy.model_validate(data)
