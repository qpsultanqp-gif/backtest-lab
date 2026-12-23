"""MetaTrader 5 / MetaTrader 4 / HistData export formats and broker server time."""
import pandas as pd

from backtester.data.csv_import import read_bars_csv, valid_timezone

MT5 = ("<DATE>\t<TIME>\t<OPEN>\t<HIGH>\t<LOW>\t<CLOSE>\t<TICKVOL>\t<VOL>\t<SPREAD>\n"
       "2026.01.05\t00:00:00\t2650.10\t2652.00\t2649.50\t2651.20\t812\t0\t15\n"
       "2026.01.05\t00:15:00\t2651.20\t2653.40\t2650.80\t2653.00\t640\t0\t14\n"
       "2026.01.05\t00:30:00\t2653.00\t2653.10\t2651.00\t2651.50\t590\t0\t16\n")


def test_mt5_utf16_tab_export_and_server_time_winter():
    bars, tf, _ = read_bars_csv(MT5.encode("utf-16"), "MT5_SERVER_NY+7", "open")
    assert tf == "15m"
    # winter: server = UTC+2 -> 00:00 server is 22:00 UTC the day before
    assert bars.index[0] == pd.Timestamp("2026-01-04 22:00", tz="UTC")
    assert bars["volume"].iloc[0] == 812  # TICKVOL used when there is no real volume column
    assert bars["close"].iloc[1] == 2653.00


def test_mt5_server_time_summer_utf8():
    txt = MT5.replace("2026.01.05", "2026.07.06")
    bars, _, _ = read_bars_csv(txt.encode("utf-8"), "MT5_SERVER_NY+7", "open")
    assert bars.index[0] == pd.Timestamp("2026-07-05 21:00", tz="UTC")  # summer: UTC+3


def test_mt5_daily_export_without_time_column():
    txt = ("<DATE>\t<OPEN>\t<HIGH>\t<LOW>\t<CLOSE>\t<TICKVOL>\t<VOL>\t<SPREAD>\n"
           "2026.01.05\t2650\t2670\t2640\t2660\t90000\t0\t15\n2026.01.06\t2660\t2680\t2655\t2675\t91000\t0\t15\n")
    bars, tf, _ = read_bars_csv(txt.encode(), "UTC", "open")
    assert tf == "1d" and len(bars) == 2


def test_mt4_history_center_headerless():
    txt = "2026.01.05,00:00,2650.10,2652.00,2649.50,2651.20,812\n2026.01.05,01:00,2651.20,2653.40,2650.80,2653.00,640\n"
    bars, tf, _ = read_bars_csv(txt.encode(), "UTC", "open")
    assert tf == "1h" and bars.index[1] == pd.Timestamp("2026-01-05 01:00", tz="UTC")


def test_histdata_semicolon_headerless():
    txt = "20260105 000000;2650.10;2652.00;2649.50;2651.20;0\n20260105 000100;2651.20;2653.40;2650.80;2653.00;0\n"
    bars, tf, _ = read_bars_csv(txt.encode(), "America/New_York", "open")  # HistData uses EST without DST; NY is close
    assert tf == "1m" and bars["high"].iloc[1] == 2653.40


def test_special_timezone_is_valid():
    assert valid_timezone("MT5_SERVER_NY+7") and valid_timezone("Europe/Athens") and not valid_timezone("Mars/Base")


def test_upload_mt5_file_to_fx_xauusd_via_api():
    from fastapi.testclient import TestClient
    from backtester.api import app
    c = TestClient(app)
    r = c.post("/api/datasets", data={"instrument_id": "FX:XAUUSD", "source_timezone": "MT5_SERVER_NY+7", "timestamp_is": "open",
                                      "source_description": "MT5 export test"},
               files={"file": ("XAUUSD_M15.csv", MT5.encode("utf-16"), "text/csv")})
    assert r.status_code == 200, r.text
    meta = r.json()
    assert meta["timeframe"] == "15m" and meta["rows"] == 3 and meta["first_bar"].startswith("2026-01-04T22:00")
    c.delete(f"/api/datasets/{meta['id']}")
