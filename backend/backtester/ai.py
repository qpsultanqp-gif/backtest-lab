"""Optional AI assistant (Anthropic Claude API, your own key).

* build_strategy(): turns free-form text into the SAME validated rule schema the engine uses.
  The model never executes anything: its output is JSON that must pass Strategy validation.
* explain_run(): a neutral, plain-language review of a finished backtest (no advice, no forecasts).
Without a key, the deterministic parser and local insights are used instead.
"""
from __future__ import annotations

import json
import re

import httpx
from pydantic import ValidationError

from . import settings_store
from .config import get_settings
from .strategy.render import describe
from .strategy.schema import Strategy

API_URL = "https://api.anthropic.com/v1/messages"


class AIUnavailable(Exception):
    pass


_client: httpx.Client | None = None


def set_client(c: httpx.Client | None) -> None:
    global _client
    _client = c


def _call(system: str, user: str, max_tokens: int = 4000) -> str:
    s = settings_store.load()
    if not s.anthropic_api_key:
        raise AIUnavailable("No Anthropic API key. Add one in Settings to enable the AI assistant (the built-in parser still works).")
    c = _client or httpx.Client(timeout=max(60.0, get_settings().http_timeout))
    try:
        r = c.post(API_URL, headers={"x-api-key": s.anthropic_api_key, "anthropic-version": "2023-06-01",
                                     "content-type": "application/json"},
                   json={"model": s.anthropic_model or "claude-sonnet-5-5", "max_tokens": max_tokens, "system": system,
                         "messages": [{"role": "user", "content": user}]})
    except httpx.HTTPError as e:
        raise AIUnavailable(f"Could not reach the Anthropic API: {e.__class__.__name__}") from e
    try:
        data = r.json()
    except Exception:
        raise AIUnavailable(f"Anthropic API returned HTTP {r.status_code}.")
    if r.status_code != 200 or data.get("type") == "error":
        msg = (data.get("error") or {}).get("message") or f"HTTP {r.status_code}"
        if r.status_code in (401, 403):
            msg = "the API key was rejected (check it in Settings)"
        raise AIUnavailable(f"AI assistant error: {msg}")
    return "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")


def _json(text: str) -> dict:
    t = text.strip()
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", t, re.S)
    if m:
        t = m.group(1)
    else:
        a, b = t.find("{"), t.rfind("}")
        if a >= 0 and b > a:
            t = t[a:b + 1]
    return json.loads(t)


SCHEMA = json.dumps(Strategy.model_json_schema(), separators=(",", ":"))

STRATEGY_SYSTEM = f"""You convert a trader's plain-language strategy into a JSON rule definition for a backtesting engine.
Return ONLY one JSON object, no prose, with keys:
  "strategy": an object valid against the JSON Schema below, or null if a blocking question must be answered first,
  "assumptions": list of short strings stating every default or interpretation you applied,
  "questions": list of {{"id": str, "text": str, "options": [{{"id": str, "label": str}}]}} for ambiguities that would
               materially change results (missing exit, unclear direction, unit-less stop, undefined 'fast/slow' periods,
               vague terms like 'strong trend'). Ask at most 3, each concise. Empty list if none.
Rules:
- Use only indicator types, operands and operators allowed by the schema. Offsets are bars back (>= 0) - never use future data.
- Breakouts compare with highest/lowest using offset 1 (prior bars). Higher-timeframe indicators use the "timeframe" field.
- Indicator ids: lowercase snake_case. Put tunable numbers in "parameters" and reference them as "$name" when the user mentions optimising.
- Copy the user's text into "source_text". Keep "name" short.
- Never claim the strategy is profitable and never add advice. Do not invent rules the user did not imply; ask instead.
JSON Schema:
{SCHEMA}"""


def build_strategy(text: str, timeframe: str, default_sizing: dict | None, answers: dict[str, str] | None = None,
                   name: str | None = None) -> dict:
    ctx = {"selected_timeframe_if_text_has_none": timeframe,
           "default_sizing_if_text_has_none": default_sizing or {"type": "fixed_qty", "value": 1},
           "name": name or ""}
    user = f"Context: {json.dumps(ctx)}\nStrategy description:\n{text}"
    if answers:
        user += "\nThe user answered your earlier questions:\n" + "\n".join(f"- {k}: {v}" for k, v in answers.items())
    raw = _call(STRATEGY_SYSTEM, user)
    for attempt in range(2):
        try:
            obj = _json(raw)
        except Exception:
            if attempt:
                raise AIUnavailable("The AI response was not valid JSON. Try again or use the built-in parser.")
            raw = _call(STRATEGY_SYSTEM, user + "\n\nYour previous reply was not valid JSON. Reply with the JSON object only.")
            continue
        qs = [q for q in obj.get("questions") or [] if isinstance(q, dict) and q.get("text")]
        for i, q in enumerate(qs):
            q.setdefault("id", f"ai_q{i}")
            q["options"] = [o for o in q.get("options") or [] if isinstance(o, dict) and o.get("label")]
            for j, o in enumerate(q["options"]):
                o.setdefault("id", o["label"])
            q["blocking"] = True
        assumptions = [str(a) for a in obj.get("assumptions") or []][:20]
        sdef = obj.get("strategy")
        if qs or not sdef:
            return {"ok": False, "engine": "ai", "strategy": None, "readable": None, "assumptions": assumptions,
                    "questions": qs, "errors": [] if qs else ["The AI could not build a strategy from this text."]}
        sdef["source_text"] = text
        if name:
            sdef["name"] = name
        try:
            s = Strategy.model_validate(sdef)
        except ValidationError as e:
            errs = [f"{'.'.join(str(x) for x in er['loc'])}: {er['msg']}" for er in e.errors()][:8]
            if attempt:
                return {"ok": False, "engine": "ai", "assumptions": assumptions, "questions": [],
                        "errors": ["The AI produced rules that failed validation:"] + errs}
            raw = _call(STRATEGY_SYSTEM, user + "\n\nYour previous strategy failed validation with these errors; fix them and "
                        "reply with the corrected JSON object only:\n" + "\n".join(errs) + "\nPrevious JSON:\n" + json.dumps(sdef)[:6000])
            continue
        return {"ok": True, "engine": "ai", "strategy": s.model_dump(), "readable": describe(s),
                "assumptions": assumptions + ["Interpreted by the AI assistant; review every rule before running."],
                "questions": [], "errors": []}
    raise AIUnavailable("The AI assistant could not produce a valid strategy.")


EXPLAIN_SYSTEM = """You are a careful quantitative research reviewer. Explain a HYPOTHETICAL backtest to the user in clear, plain
language. Structure: 1) What happened (3-5 sentences). 2) What drove the result (costs, funding, long vs short, few big trades,
exposure vs buy-and-hold). 3) Reliability concerns (sample size, data warnings, synthetic data, overfitting, out-of-sample drop,
look-ahead is prevented by the engine). 4) Ideas to investigate next, phrased as research experiments (e.g. 'test on a different
period', 'raise slippage to check sensitivity'). Rules: never say the strategy is profitable or will make money, never recommend
trading it or give personalised financial advice, never predict markets. Mention that results are hypothetical once.
Use short markdown headings and bullets. Max ~350 words."""


def explain_run(run: dict) -> str:
    m = run.get("metrics", {})
    summary = {
        "instrument": run["instrument"]["symbol"], "exchange": run["instrument"]["exchange"],
        "timeframe": run["data"]["timeframe"], "range": [run["data"]["first_bar"], run["data"]["last_bar"]],
        "data_source": run["data"].get("source_kind_label"), "synthetic": run.get("synthetic_data"),
        "rules": run.get("strategy_readable"), "costs": run.get("costs"), "counters": run.get("counters"),
        "metrics": {k: v for k, v in m.items() if k not in ("assumptions",)},
        "warnings": [w.get("message") for w in run.get("warnings", [])][:15],
        "validation": None if not run.get("validation") else {
            "mode": run["validation"]["mode"], "combinations": run["validation"]["combinations_tested"],
            "folds": [{"is": f["in_sample"], "oos": f["out_of_sample"], "params": f["best_params"]} for f in run["validation"]["folds"]],
            "oos": {k: (run["validation"].get("oos_metrics") or {}).get(k) for k in ("net_profit", "sharpe_ratio", "max_drawdown_pct", "total_trades")}},
    }
    return _call(EXPLAIN_SYSTEM, "Backtest summary (JSON):\n" + json.dumps(summary, default=str)[:30000], max_tokens=1500)
