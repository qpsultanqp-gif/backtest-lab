# Backtest Lab — built by SA 94

A local research tool for backtesting rule-based trading strategies on exchange-traded futures (COMEX gold, Nasdaq-100, U.S. Dollar Index) and Binance USDⓈ-M / COIN-M futures.

You describe a strategy in plain language. The app turns it into explicit, validated rules, asks for clarification when something is ambiguous, and runs it against historical data with explicit costs, funding and roll handling. It then shows a transparent report.

> **Research tool only.** Results are hypothetical. They depend on data quality and on fill and cost assumptions, and they do not predict future performance. Nothing here is investment advice. The app has no order-placement code and never connects to a trading account.

## Quick start

Requirements: Python 3.11+ (tested on 3.13) and Node.js 20.19+ or 22.12+ (tested on 22).

```bash
./scripts/setup.sh        # creates backend/.venv, installs Python + npm deps, builds the UI
./scripts/start.sh        # serves API + built UI at http://127.0.0.1:8000
```

Development mode, with hot reload on both sides:

```bash
./scripts/dev.sh          # API on :8000 (uvicorn --reload), UI on http://localhost:5173 (proxies /api)
```

Tests:

```bash
cd backend && .venv/bin/python -m pytest -q
```

To try the workflow right away, open **New backtest → Dev fixtures (synthetic) → SYNTH-PERP**. Then click **Load sample (demo only)**, tick the review box and click **Run backtest**. The fixture is a seeded random walk. It is labelled SYNTHETIC everywhere it appears and is not market data.

## Windows program (.exe)

`BacktestLab.exe` is a single file. You don't need to install Python or Node.js to use it. Double-click it and the app opens maximised in its **own native window**, using Microsoft Edge WebView2, which is built into Windows 10 and 11. Closing the window stops the app. If WebView2 is missing, the app falls back to your browser and shows a small control window. Runs, strategies, imported datasets and the Binance cache are stored in `%LOCALAPPDATA%\BacktestLab`. The server listens on `127.0.0.1` only. If the app is already running, starting it again just opens the browser.

**Building the .exe** (Windows 10/11 x64, internet access required):

1. Unzip the project.
2. Double-click **`BUILD_EXE.bat`**.
3. The result is `dist\BacktestLab.exe`. The build takes about 2–5 minutes the first time.

The script uses an installed Python 3.11+ if it finds one. Otherwise it downloads a private CPython 3.12 into `build\python`; nothing is installed system-wide. It then creates a build environment, runs the test suite, and packages the app with PyInstaller (`packaging/backtest_lab.spec`). A prebuilt web UI ships in `frontend\dist`, so Node.js is not needed.

Alternatively, push the project to GitHub and run the **build-windows-exe** workflow (`.github/workflows/build-windows.yml`). It produces the .exe as a downloadable build artifact.

**First launch.** The .exe is not code-signed, so Windows SmartScreen may show "Windows protected your PC". Click **More info → Run anyway**. Some antivirus tools also flag unsigned single-file PyInstaller programs. If yours does, build it yourself as above and allow it, or use `scripts/start.sh` / `uvicorn` from source.

## What's new in 2.0

- **Native desktop window** with a dark, modern interface and SA 94 branding.
- **Dashboard:**
  - live Binance futures prices (no key needed, refreshed every 10 s)
  - US stock and ETF quotes (free Finnhub or Twelve Data key)
  - market-session clocks
  - an economic news feed from the Federal Reserve, BLS and ECB (no key needed), plus Finnhub market headlines (free key)
- **US stocks and ETFs** can be backtested using Twelve Data history (free key), or from your own CSV.
- **Strategy library:** a how-to guide, a vocabulary reference, and 10 example strategies you can load with one click. The examples are educational, not recommendations.
- **AI assistant (optional, your own Anthropic key):**
  - turns free-form descriptions into the same validated rules the engine uses, asking clarification questions when something is ambiguous
  - writes a plain-language review of a finished backtest
- **Smart insights** on every run, with no key needed: cost drag, sample size, concentration of results, long vs short, drawdown, and in-sample vs out-of-sample.

**API keys** are entered in **Settings** and stored only on your computer, in `%LOCALAPPDATA%\BacktestLab\settings.json`. The app never shows a key in full again. All keys are optional:

| Key | Free tier | What it enables |
|---|---|---|
| Twelve Data | 8 requests/min, 800/day | US stock quotes and history |
| Finnhub | ~60 requests/min | Faster stock quotes, market headlines |
| Anthropic | Pay as you go | AI strategy assistant and AI result review |

## Workflow

1. **Market & data.** Pick an instrument. Every instrument shows its exchange, type, quote/settlement currency, multiplier, tick, minimum order, trading hours and time zone, available range, data source and spec source. Choose the data source and the date range. **Check data coverage** reports gaps, duplicates, outliers and coverage before you run.
2. **Strategy.** Write rules in plain language, or load a saved strategy. **Interpret rules** shows the entry, exit, stops, targets, sizing, timeframe and indicators, plus every assumption made. Ambiguities that would change results become questions you must answer before the run is allowed. You can edit the validated rules JSON directly; it is data, never executed code. You must tick *I have reviewed these rules* before running.
3. **Execution, costs & risk.** Set capital, fill rule, stop/target priority, slippage, spread, commission, exchange fee, funding, sizing, stop and target.
4. **Validation (optional).** Choose a train/test split or walk-forward, with an optional parameter grid. The app warns that optimisation can overfit and reports in-sample and out-of-sample results separately.
5. **Run.** The run shows progress, then the results: summary cards, price chart with trade markers, equity vs buy-and-hold, drawdown, full metrics, long/short breakdown, a searchable trade ledger, and a run report (instrument, data and coverage, roll events, rules, execution assumptions, costs, warnings).

**Runs & compare** lists saved runs, overlays equity curves (% return), compares metrics side by side and exports a summary CSV. **Data import** handles CSV uploads.

## Data integrations: what actually works

| Source | Status | Notes |
|---|---|---|
| **Binance USDⓈ-M & COIN-M public REST** (`exchangeInfo`, `klines`, `fundingRate`) | Implemented. Tested against the documented response formats with mocked HTTP. **Not verified live**: the development environment could not reach Binance. | Free, no API key. Instruments are discovered from live `exchangeInfo` and cached for 1 hour. If discovery fails, Binance markets are listed as unavailable, never guessed. Binance returns HTTP 451 for restricted jurisdictions; the app shows that error as is. Downloaded bars are cached in `backend/var/cache/`. |
| **CSV import** (bars, optional per-contract, optional funding) | Implemented and tested end to end. | The only built-in route for CME/COMEX/ICE futures. You need data you are licensed to use. |
| **Paid futures data vendors** (e.g. for GC/MGC/NQ/MNQ/DX) | **Not implemented.** | Add a provider by implementing `DataProvider.fetch()` in `backend/backtester/data/` (see `binance.py`). Credentials go in environment variables only. |
| **Synthetic dev fixtures** | Implemented. | `backend/fixtures/dev/`, generated by `scripts/make_fixtures.py`. Labelled SYNTHETIC in every view, report and CSV. |

**Credentials and subscriptions.** Binance public market data needs none. Exchange-traded futures need historical data you obtain yourself, for example from a market-data vendor or your broker. CME and ICE data is generally not free.

## Supported markets

**Exchange-traded futures (static catalog; specs were checked against the official pages on 2026-12-21, and each instrument links its source):**

| Symbol | Exchange | Multiplier | Tick | Roll months | Last trade rule |
|---|---|---|---|---|---|
| GC | COMEX (CME Group) | 100 oz | 0.10 = $10 | G J M Q V Z | 3rd-last business day of delivery month |
| MGC | COMEX (CME Group) | 10 oz | 0.10 = $1 | G J M Q V Z | 3rd-last business day of delivery month |
| NQ | CME | $20 × index | 0.25 = $5 | H M U Z | 3rd Friday |
| MNQ | CME | $2 × index | 0.25 = $0.50 | H M U Z | 3rd Friday |
| DX | **ICE Futures U.S.** | $1,000 × index | 0.005 = $5 | H M U Z | 2 business days before the 3rd Wednesday |

**Binance:** every USDⓈ-M and COIN-M contract in the live `exchangeInfo`, including perpetuals and quarterly delivery contracts.

- **Gold.** XAUUSDT is a Binance "TradFi" USDⓈ-M perpetual tracking the gold price, launched January 2026. PAXG- and XAUT-based perpetuals track gold-backed *tokens*, and the app labels them that way. Gold-related contracts appear only if `exchangeInfo` lists them.
- **"Dollar"** is shown as two distinct things. The U.S. Dollar Index future is DX on ICE. Dollar-denominated pairs are different: USDⓈ-M contracts are quoted in USDT/USDC stablecoins, not USD, and COIN-M contracts have a USD face value but settle in the coin. No Binance Dollar Index contract is assumed to exist.

## Importing CSV data

**Bars file:**

```
timestamp,open,high,low,close,volume,contract,expiry
2025-10-01 14:00,....,....,....,....,1520,GCZ2025,2025-12-26
```

- **Timestamp.** One of `timestamp`, `time`, `datetime`, `date` (optionally with a separate `time` column), `open_time`, or Unix seconds/milliseconds.
- **Time zone and convention.** At import you choose the time zone of naive timestamps and whether each timestamp marks the bar's open or close. Everything is stored as bar-open UTC.
- **Required columns:** `open, high, low, close`. **Optional:** `volume`.
- **Per-contract data** (recommended for expiring futures). Add `contract` (e.g. `GCZ2025`, `NQH26`) and, if known, `expiry`, the last trade date. Without `expiry`, the date is estimated from the exchange rule *without holidays*. Include overlapping bars for consecutive contracts around each roll.
- **Continuous series.** Declare whether the series is back-adjusted, unadjusted or unknown. The report warns that rolls cannot be modelled explicitly.
- **Funding file** (perpetuals, optional): `time, rate[, mark_price]`.

A dataset is tied to the instrument it was imported for. Using it for a different market is refused.

## Configuration (environment variables)

See `.env.example`. None of them are secrets.

| Variable | Default | Meaning |
|---|---|---|
| `BT_DATA_DIR` | `backend/var` | Runs, strategies, datasets, cache |
| `BT_BINANCE_ENABLED` | `1` | Set `0` to disable Binance discovery and downloads |
| `BT_BINANCE_USDM_BASE` / `BT_BINANCE_COINM_BASE` | `https://fapi.binance.com` / `https://dapi.binance.com` | API base URLs |
| `BT_HTTP_TIMEOUT` | `20` | Seconds |
| `BT_MAX_BARS` | `600000` | Refuses ranges larger than this |
| `BT_ENABLE_DEV_FIXTURES` | `1` | Set `0` to hide the synthetic fixtures |

## Project layout

```
backend/backtester/
  instruments.py          static futures catalog, expiry rules
  data/                   provider interface, Binance client, CSV import, quality checks, rolls, service
  strategy/               rule schema (validated), indicators, evaluator, plain-language parser, renderer
  engine/                 bar engine, metrics, runner (train/test, walk-forward)
  storage.py, api.py      JSON storage, FastAPI routes (no order endpoints)
backend/tests/            pytest suite (48 tests)
backend/fixtures/dev/     SYNTHETIC fixtures (dev only)
frontend/src/             React + TypeScript UI (Vite, lightweight-charts)
docs/ASSUMPTIONS.md       execution model, metric definitions, limitations
backend/desktop.py        desktop launcher used by the .exe
packaging/                PyInstaller spec, icon, Windows build script (BUILD_EXE.bat calls it)
```

See **[docs/ASSUMPTIONS.md](docs/ASSUMPTIONS.md)** for the execution model, metric formulas and known limitations.

## v2.2 — session-time rules (gold day trading)

- **Time conditions**: `{"type": "time", "field": "hour" | "minute" | "weekday" | "time_of_day", "tz": "UTC" | "Europe/London" | "America/New_York" | "Asia/Tokyo"}`. The value is the clock time at the **close** of the bar, when the signal is evaluated; orders fill at the next bar's open (that same moment). Daylight saving is handled.
- **Session range indicator**: `session_range` with `start`/`end` hours and a `tz`; fields `high`, `low`, `mid`, `width`. It shows the most recent *completed* window only, so there is no look-ahead (covered by tests).
- **Level stop**: `stop_loss: {"type": "level", "long_level": "asia.low", "short_level": "asia.high"}` puts the stop at an indicator value (e.g. the other side of a range). R-multiple targets use that distance.
- **Max entries per day** (UTC calendar day).
- Library → **Gold sessions**: NY session momentum, Asian-range (London) breakout, NY opening-range breakout. Each card shows its two-year test result, including the failures.

## v2.3 — FX broker data (MT5 / MT4 / HistData) and spot gold

- New instrument **FX:XAUUSD** (spot gold vs USD, FX broker / CFD): no expiry, no funding, FX hours (Sun 18:00 – Fri 17:00 New York). Quantity is in ounces: 1 MT5 lot = 100 oz.
- CSV import now reads **MetaTrader 5 "Export Bars"** files directly (tab-separated, `<DATE> <TIME> ... <TICKVOL> <SPREAD>`, UTF-16 or UTF-8), MetaTrader 4 History Center exports, and HistData files.
- Time zone **"MT4/MT5 broker server time (UTC+2 winter / +3 summer)"** converts the usual "New York close" broker server clock to UTC, following US daylight-saving dates.

### Getting 5 years of XAUUSD from MT5
1. In MT5 press **Ctrl+U** (View → Symbols) → select **XAUUSD** → **Bars** tab.
2. Pick the timeframe (M15 or H1 for multi-year tests), set the start date 5 years back and the end date to today, click **Request**.
3. Click **Export Bars** and save the CSV.
4. Backtest Lab → **Data** → Import CSV → instrument **FX:XAUUSD** → time zone **MT4/MT5 broker server time** (check your broker's server time; most use UTC+2/+3) → timestamps are **bar open** → import.

## v2.4 — adaptive zone recovery

- Zone recovery can size its gap and take-profit from volatility: `gap_mode: "atr"` with `gap_atr_mult` / `tp_atr_mult` x the prior `atr_days` completed days' average daily range (fixed per cycle, no look-ahead).
- `first_direction: "trend"` (prior day's close vs EMA), `start_hours` + `start_tz` + `no_start_weekdays` (when new cycles may start), `cycle_stop_pct` (loss cap per cycle, % of equity), `max_cycle_hours`.
- Library → **SA94 Adaptive Zone Recovery (gold)**, built from 5 years of XAUUSD 1-minute data, with its test results on the card.
- Bar limit per run raised to 3,000,000 so 5 years of 1-minute data can be tested in one run.

## v2.5 — trailing take-profit for zone recovery

- `trail_after_tp`: when price crosses the upper or lower TakeProfit, the cycle stays open and a stop trails the move (`trail_atr_mult` x daily ATR in adaptive mode, or `trail_points`). With `trail_lock_tp` (default) the stop never goes below the TakeProfit line it crossed. All legs close together when it is hit.
- Library → **SA94 Adaptive Zone Recovery + Trailing (gold)**: 2022-2026 on 1m XAUUSD with standard costs +129%, max drawdown -14% (fixed TP: +101%, -22%).
- Safety stops in that run: 17 of 1,817 cycles, all from needing a 7th leg. They lost 2.7-8.7% of equity each; the 20% cycle cap never triggered.
- The first leg can follow the 4-hour trend (`first_direction: trend`, `trend_timeframe: 4h`), read from closed 4-hour candles only. On the same data it did worse than always buying first.
