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

IndicatorType = Literal["sma", "ema", "wma", "rsi", "macd", "bbands", "atr", "highest", "lowest", "roc", "stdev"]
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
}
INDICATOR_FIELDS: dict[str, list[str]] = {
    "macd": ["line", "signal", "hist"],
    "bbands": ["upper", "middle", "lower"],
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


class ParamOperand(BaseModel):
    type: Literal["param"] = "param"
    name: str


Operand = Annotated[Union[IndicatorOperand, PriceOperand, ValueOperand, ParamOperand], Field(discriminator="type")]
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
    type: Literal["none", "percent", "atr", "points", "ticks"] = "none"
    value: ParamValue = 0
    atr_period: int = Field(default=14, ge=1, le=500)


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


class Strategy(BaseModel):
    schema_version: Literal[1] = 1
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
