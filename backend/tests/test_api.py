"""End-to-end API flow on the synthetic development fixture."""
import time

from fastapi.testclient import TestClient

from backtester.api import app
from backtester.data.service import install_dev_fixtures


def wait(client, job_id, timeout=60):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = client.get(f"/api/jobs/{job_id}").json()
        if j["status"] != "running":
            return j
        time.sleep(0.1)
    raise AssertionError("job timed out")


def test_end_to_end_parse_run_export():
    install_dev_fixtures()
    with TestClient(app) as c:
        insts = c.get("/api/instruments").json()
        ids = {i["id"] for i in insts["instruments"]}
        assert {"CME:GC", "CME:MGC", "CME:NQ", "CME:MNQ", "ICE:DX", "DEV:SYNTH-PERP"} <= ids
        assert all(not s["ok"] for s in insts["discovery"])  # Binance disabled in tests -> reported, not invented

        sample = c.get("/api/strategy/sample").json()
        p = c.post("/api/strategy/parse", json={"text": sample["text"], "timeframe": "1h"}).json()
        assert p["ok"], p
        chk = c.post("/api/data/check", json={"instrument_id": "DEV:SYNTH-PERP", "source": "dataset",
                                              "dataset_id": "dev-synth-perp-1h", "timeframe": "1h",
                                              "start": "2024-01-01", "end": "2024-07-01"}).json()
        assert chk["meta"]["synthetic"] and chk["meta"]["n_funding_events"] > 0

        body = {"data": {"instrument_id": "DEV:SYNTH-PERP", "source": "dataset", "dataset_id": "dev-synth-perp-1h",
                         "start": "2024-01-01", "end": "2024-07-01"},
                "strategy": p["strategy"], "execution": {"fee_bps": 5}}
        j = wait(c, c.post("/api/runs", json=body).json()["job_id"])
        assert j["status"] == "done", j
        run = c.get(f"/api/runs/{j['run_id']}").json()
        assert run["synthetic_data"] is True
        for k in ("net_profit", "gross_pnl", "total_return_pct", "benchmark_return_pct", "total_trades", "win_rate_pct",
                  "avg_win", "avg_loss", "profit_factor", "expectancy", "largest_win", "largest_loss",
                  "avg_trade_duration_hours", "max_drawdown", "max_drawdown_pct", "max_drawdown_duration_days",
                  "volatility_annual_pct", "sharpe_ratio", "long", "short", "funding", "fees"):
            assert k in run["metrics"], k
        assert run["request"]["strategy"]["source_text"] == sample["text"]
        csv = c.get(f"/api/runs/{run['id']}/trades.csv").text
        assert csv.splitlines()[0].startswith("id,fold,direction,entry_time")
        summ = c.get(f"/api/summary.csv?ids={run['id']}").text
        assert "sharpe_ratio" in summ.splitlines()[0]
        assert any(r["id"] == run["id"] for r in c.get("/api/runs").json())

        # dataset may not be re-used for a different instrument
        bad = dict(body, data=dict(body["data"], instrument_id="CME:GC"))
        j2 = wait(c, c.post("/api/runs", json=bad).json()["job_id"])
        assert j2["status"] == "error" and "not CME:GC" in j2["message"]


def test_validation_errors_are_plain_language():
    with TestClient(app) as c:
        r = c.post("/api/strategy/validate", json={"direction": "long", "entry_long": None})
        assert r.json()["ok"] is False and any("no long entry" in e for e in r.json()["errors"])
        r2 = c.post("/api/runs", json={"data": {"instrument_id": "DEV:SYNTH-PERP", "source": "dataset"},
                                       "strategy": {"direction": "long"}})
        assert r2.status_code == 400


def test_csv_upload_and_walk_forward():
    with TestClient(app) as c:
        csv = "timestamp,open,high,low,close,volume\n" + "\n".join(
            f"2024-01-{1 + i // 24:02d} {i % 24:02d}:00,{100 + i % 7},{102 + i % 7},{99 + i % 7},{101 + i % 5},1" for i in range(24 * 20))
        r = c.post("/api/datasets", files={"file": ("gc.csv", csv.encode(), "text/csv")},
                   data={"instrument_id": "CME:GC", "series_type": "continuous_unknown", "source_description": "test file"})
        assert r.status_code == 200, r.text
        meta = r.json()
        assert meta["rows"] == 480 and meta["source_kind"] == "user_csv"
        strat = {"name": "t", "timeframe": "1h", "direction": "long", "parameters": {"n": 5.0},
                 "indicators": [{"id": "m", "type": "sma", "params": {"period": "$n"}}],
                 "entry_long": {"type": "compare", "left": {"type": "price", "field": "close"}, "op": "crosses_above", "right": {"type": "indicator", "id": "m"}},
                 "exit_long": {"type": "compare", "left": {"type": "price", "field": "close"}, "op": "crosses_below", "right": {"type": "indicator", "id": "m"}}}
        body = {"data": {"instrument_id": "CME:GC", "source": "dataset", "dataset_id": meta["id"], "start": "2024-01-01", "end": "2024-02-01"},
                "strategy": strat, "execution": {"commission_per_contract": 2.5},
                "validation": {"mode": "walk_forward", "folds": 2, "grid": {"n": [3, 5, 8]}, "min_trades": 0}}
        j = wait(c, c.post("/api/runs", json=body).json()["job_id"])
        assert j["status"] == "done", j
        run = c.get(f"/api/runs/{j['run_id']}").json()
        assert any(w["code"] == "continuous_contract" for w in run["warnings"])
        v = run["validation"]
        assert v["combinations_tested"] == 3 and len(v["folds"]) == 2 and "overfits" in v["warning"]
        # out-of-sample windows follow their training windows and never overlap them
        for f in v["folds"]:
            assert f["train"][1] <= f["test"][0]
