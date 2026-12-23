"""FastAPI application. Research tool only: there are no order-placement endpoints."""
from __future__ import annotations

import logging
import threading
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ValidationError

from . import ai, insights, live, settings_store, storage
from .config import FRONTEND_DIST, get_settings
from .data.base import SOURCE_KIND_LABELS, DataUnavailable
from .data.csv_import import CsvImportError, delete_dataset, list_datasets, save_dataset
from .data.service import DataRequest, get_registry, install_dev_fixtures, load_market_data
from .engine.runner import BacktestRequest, run_backtest
from .strategy.examples import EXAMPLES, GUIDE
from .strategy.parser import SAMPLE_STRATEGY_NAME, SAMPLE_STRATEGY_TEXT, SUPPORTED_PHRASES, parse_strategy
from .strategy.render import describe
from .strategy.schema import Strategy
from .timeframes import TIMEFRAMES

log = logging.getLogger("backtester")
from contextlib import asynccontextmanager


@asynccontextmanager
async def _lifespan(_app):
    install_dev_fixtures()
    yield


APP_VERSION = "2.3.0"
app = FastAPI(title="Backtest Lab", version=APP_VERSION, lifespan=_lifespan,
              description="Historical strategy research. Hypothetical results only; no live trading.")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                   allow_methods=["*"], allow_headers=["*"])

_pool = ThreadPoolExecutor(max_workers=2)
_jobs: dict[str, dict] = {}
_jobs_lock = threading.Lock()


def _bad(e: Exception, code: int = 400):
    if isinstance(e, ValidationError):
        msgs = [f"{'.'.join(str(x) for x in err['loc'])}: {err['msg'].replace('Value error, ', '')}" for err in e.errors()]
        raise HTTPException(code, detail="; ".join(msgs))
    raise HTTPException(code, detail=str(e))


@app.get("/api/health")
def health():
    s = get_settings()
    return {"ok": True, "binance_enabled": s.binance_enabled, "dev_fixtures": s.enable_dev_fixtures,
            "timeframes": list(TIMEFRAMES), "source_kinds": SOURCE_KIND_LABELS}


@app.get("/api/instruments")
def instruments(refresh: bool = False):
    insts, status = get_registry().list(refresh=refresh)
    return {"instruments": [i.model_dump() for i in insts], "discovery": status}


@app.get("/api/instruments/{iid:path}")
def instrument(iid: str):
    try:
        return get_registry().get(iid).model_dump()
    except DataUnavailable as e:
        _bad(e, 404)


# ---------------- data ----------------
@app.get("/api/datasets")
def datasets():
    return [d.model_dump() for d in list_datasets()]


@app.post("/api/datasets")
async def upload_dataset(
    file: UploadFile = File(...),
    instrument_id: str = Form(...),
    series_type: str = Form("single"),
    source_description: str = Form(""),
    source_timezone: str = Form("UTC"),
    timestamp_is: str = Form("open"),
    timeframe: str = Form(""),
    funding_file: UploadFile | None = File(None),
):
    if series_type not in ("single", "per_contract", "continuous_unadjusted", "continuous_back_adjusted", "continuous_unknown"):
        raise HTTPException(400, "invalid series_type")
    if timestamp_is not in ("open", "close"):
        raise HTTPException(400, "timestamp_is must be 'open' or 'close'")
    try:
        inst = get_registry().get(instrument_id)
    except DataUnavailable as e:
        _bad(e, 404)
    if inst.synthetic:
        raise HTTPException(400, "Synthetic development instruments cannot receive imported data.")
    if inst.instrument_type != "expiring_future" and series_type != "single":
        series_type = "single"
    content = await file.read()
    if len(content) > 200 * 1024 * 1024:
        raise HTTPException(413, "File too large (200 MB limit).")
    fcontent = await funding_file.read() if funding_file is not None else None
    try:
        from .data.csv_import import valid_timezone
        if not valid_timezone(source_timezone):
            raise ValueError(f"Unknown time zone '{source_timezone}'")
        meta = save_dataset(content, file.filename or "upload.csv", instrument_id, series_type, source_description,
                            source_timezone, timestamp_is, timeframe or None, fcontent or None)
    except (CsvImportError, ValueError, KeyError) as e:
        _bad(e)
    except Exception as e:  # zoneinfo errors etc.
        _bad(ValueError(f"Import failed: {e}"))
    return meta.model_dump()


@app.delete("/api/datasets/{did}")
def remove_dataset(did: str):
    if did.startswith("dev-"):
        raise HTTPException(400, "Development fixtures cannot be deleted from the UI.")
    try:
        delete_dataset(did)
    except CsvImportError as e:
        _bad(e, 404)
    return {"ok": True}


@app.post("/api/data/check")
def data_check(req: DataRequest):
    try:
        md, inst = load_market_data(req)
    except (DataUnavailable, ValueError) as e:
        _bad(e)
    meta = md.meta.model_dump()
    meta["source_kind_label"] = SOURCE_KIND_LABELS.get(meta["source_kind"], meta["source_kind"])
    return {"meta": meta, "instrument": inst.model_dump()}


# ---------------- strategy ----------------
class ParseBody(BaseModel):
    text: str
    timeframe: str = "1h"
    default_sizing: dict | None = None
    resolutions: dict[str, str] = {}
    name: str | None = None
    tick_size: float | None = None


@app.get("/api/strategy/sample")
def sample():
    return {"name": SAMPLE_STRATEGY_NAME, "text": SAMPLE_STRATEGY_TEXT, "supported_phrases": SUPPORTED_PHRASES}


@app.post("/api/strategy/parse")
def parse(body: ParseBody):
    try:
        return parse_strategy(body.text, body.timeframe, body.default_sizing, body.resolutions, body.name,
                              body.tick_size).model_dump()
    except ValueError as e:
        _bad(e)


@app.post("/api/strategy/validate")
def validate(strategy: dict):
    try:
        s = Strategy.model_validate(strategy)
    except ValidationError as e:
        msgs = [f"{'.'.join(str(x) for x in err['loc'])}: {err['msg'].replace('Value error, ', '')}" for err in e.errors()]
        return {"ok": False, "errors": msgs}
    return {"ok": True, "strategy": s.model_dump(), "readable": describe(s)}


@app.get("/api/strategies")
def strategies():
    return storage.list_strategies()


@app.post("/api/strategies")
def save_strategy(strategy: dict, id: str | None = None):
    try:
        s = Strategy.model_validate(strategy)
        return storage.save_strategy(s.model_dump(), id)
    except (ValidationError, KeyError) as e:
        _bad(e)


@app.delete("/api/strategies/{sid}")
def delete_strategy(sid: str):
    try:
        storage.delete_strategy(sid)
    except KeyError as e:
        _bad(e, 404)
    return {"ok": True}


# ---------------- runs ----------------
def _execute(job_id: str, req: BacktestRequest) -> None:
    def progress(msg: str, frac: float | None = None):
        with _jobs_lock:
            _jobs[job_id]["message"] = msg
            if frac is not None:
                _jobs[job_id]["progress"] = round(float(frac), 3)

    try:
        run = run_backtest(req, progress)
        run["insights"] = insights.run_insights(run)
        storage.save_run(run)
        with _jobs_lock:
            _jobs[job_id].update(status="done", progress=1.0, message="Done", run_id=run["id"])
    except (DataUnavailable, ValueError) as e:
        with _jobs_lock:
            _jobs[job_id].update(status="error", message=str(e))
    except Exception as e:  # surfaced as a plain-language error; details in server log
        log.error("run failed: %s", traceback.format_exc())
        with _jobs_lock:
            _jobs[job_id].update(status="error", message=f"Unexpected error ({e.__class__.__name__}): {e}")


@app.post("/api/runs")
def start_run(req: dict):
    try:
        breq = BacktestRequest.model_validate(req)
    except ValidationError as e:
        _bad(e)
    job_id = uuid.uuid4().hex[:12]
    with _jobs_lock:
        _jobs[job_id] = {"id": job_id, "status": "running", "progress": 0.0, "message": "Queued", "run_id": None}
    _pool.submit(_execute, job_id, breq)
    return {"job_id": job_id}


@app.get("/api/jobs/{job_id}")
def job(job_id: str):
    with _jobs_lock:
        j = _jobs.get(job_id)
        if not j:
            raise HTTPException(404, "job not found")
        return dict(j)


@app.get("/api/runs")
def runs():
    return storage.list_runs()


@app.get("/api/runs/{rid}")
def get_run(rid: str):
    try:
        r = storage.get_run(rid)
    except KeyError:
        raise HTTPException(404, "run not found")
    if "insights" not in r:
        r["insights"] = insights.run_insights(r)
    return r


@app.post("/api/runs/{rid}/explain")
def explain_run(rid: str):
    try:
        r = storage.get_run(rid)
    except KeyError:
        raise HTTPException(404, "run not found")
    try:
        text = ai.explain_run(r)
    except ai.AIUnavailable as e:
        raise HTTPException(400, str(e))
    r["ai_explanation"] = text
    storage.save_run(r)
    return {"text": text}


@app.delete("/api/runs/{rid}")
def delete_run(rid: str):
    try:
        storage.delete_run(rid)
    except KeyError:
        raise HTTPException(404, "run not found")
    return {"ok": True}


@app.get("/api/runs/{rid}/trades.csv", response_class=PlainTextResponse)
def trades_csv(rid: str, oos: bool = False):
    try:
        r = storage.get_run(rid)
    except KeyError:
        raise HTTPException(404, "run not found")
    trades = (r.get("validation") or {}).get("oos_trades", []) if oos else r["trades"]
    return PlainTextResponse(storage.trades_csv(trades), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="trades_{rid}{"_oos" if oos else ""}.csv"'})


@app.get("/api/summary.csv", response_class=PlainTextResponse)
def summary_csv(ids: str = Query(..., description="comma-separated run ids")):
    runs_ = []
    for rid in [x for x in ids.split(",") if x][:50]:
        try:
            runs_.append(storage.get_run(rid))
        except KeyError:
            raise HTTPException(404, f"run {rid} not found")
    return PlainTextResponse(storage.summary_csv(runs_), media_type="text/csv",
                             headers={"Content-Disposition": 'attachment; filename="run_summary.csv"'})


# ---------------- settings, live data, AI, library ----------------
@app.get("/api/about")
def about():
    return {"name": "Backtest Lab", "version": APP_VERSION, "built_by": "SA 94",
            "notice": "Research tool. Hypothetical results only; no live trading or investment advice."}


@app.get("/api/settings")
def get_user_settings():
    return settings_store.public_view()


@app.put("/api/settings")
def put_user_settings(body: dict):
    try:
        s = settings_store.save(body)
    except (ValidationError, ValueError) as e:
        _bad(e)
    live.set_client(None)  # clear caches so new keys apply immediately
    return settings_store.public_view(s)


def _syms(q: str | None, default: list[str]) -> list[str]:
    return [x.strip().upper() for x in (q.split(",") if q else default) if x.strip()][:30]


@app.get("/api/live/crypto")
def live_crypto(symbols: str | None = None):
    return live.crypto_tickers(_syms(symbols, settings_store.load().watchlist_crypto))


@app.get("/api/live/stocks")
def live_stocks(symbols: str | None = None):
    return live.stock_quotes(_syms(symbols, settings_store.load().watchlist_stocks))


@app.get("/api/live/news")
def live_news():
    return live.news()


@app.get("/api/strategy/examples")
def strategy_examples():
    return {"examples": EXAMPLES, "guide": GUIDE}


class AIBody(BaseModel):
    text: str
    timeframe: str = "1h"
    default_sizing: dict | None = None
    answers: dict[str, str] = {}
    name: str | None = None


@app.post("/api/ai/strategy")
def ai_strategy(body: AIBody):
    try:
        return ai.build_strategy(body.text, body.timeframe, body.default_sizing, body.answers, body.name)
    except ai.AIUnavailable as e:
        raise HTTPException(400, str(e))


# ---------------- frontend (production build) ----------------
DIST = Path(FRONTEND_DIST)
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            raise HTTPException(404)
        f = DIST / path
        if path and f.is_file() and DIST in f.resolve().parents:
            return FileResponse(f)
        return FileResponse(DIST / "index.html")
