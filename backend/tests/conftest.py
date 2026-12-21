import os
import tempfile

import numpy as np
import pandas as pd
import pytest

_tmp = tempfile.mkdtemp(prefix="bt_test_")
os.environ["BT_DATA_DIR"] = _tmp
os.environ["BT_BINANCE_ENABLED"] = "0"

from backtester.config import reset_settings  # noqa: E402

reset_settings()


def make_bars(closes, start="2024-01-01", freq="1h", opens=None, highs=None, lows=None, tz="UTC"):
    closes = np.asarray(closes, dtype=float)
    idx = pd.date_range(start, periods=len(closes), freq=freq, tz=tz)
    opens = np.asarray(opens if opens is not None else np.concatenate([[closes[0]], closes[:-1]]), dtype=float)
    highs = np.asarray(highs if highs is not None else np.maximum(opens, closes), dtype=float)
    lows = np.asarray(lows if lows is not None else np.minimum(opens, closes), dtype=float)
    df = pd.DataFrame({"open": opens, "high": highs, "low": lows, "close": closes, "volume": 1.0}, index=idx)
    return df


@pytest.fixture
def bars_factory():
    return make_bars
