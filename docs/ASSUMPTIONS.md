# Execution model, metrics and limitations

## Timestamps and bars
- All bars are stored and displayed in **UTC**, labelled by the bar's **open** time.
- Higher-timeframe indicators (e.g. a daily SMA on an hourly strategy) use only **completed** higher-timeframe bars. A value becomes usable on the first base bar that closes at or after the higher-timeframe bar's close. Daily bars are UTC days.

## Signals and fills (no look-ahead)
- Conditions are evaluated on each bar's **close**, using data up to and including that bar. Every indicator is causal; the tests check that truncating future data never changes past values.
- Rule operands may reference past bars only (`offset ≥ 0`). Negative offsets are rejected by validation.
- Market orders created at the close of bar *t* fill at the **open of bar t+1** (default) or at the **close of bar t+1** (`next_close`). They never fill on bar *t*. A signal on the last bar never fills.
- Position size is computed from information known at the signal bar's close: equity, close and ATR.
- In walk-forward and train/test runs, data after a window's end is removed before signals are computed. Data before the window is used only for indicator warm-up.

## Stops, targets and exits
- Stop-loss, take-profit and trailing stops are resting orders checked against each bar's high and low while the position is open. With next-open fills, this includes the fill bar.
- If a bar **opens beyond** a stop, the fill is at the open (gap). A take-profit that is gapped through also fills at the open.
- If stop and target are both touched in one bar, the order between them is unknown. The default assumes the **stop first** (conservative); this is configurable.
- Trailing stops ratchet using the high or low of **completed** bars only.
- Slippage and half the spread are applied **against** the trader on market and stop fills. Take-profit (limit) fills get no slippage.
- Exit precedence at a close: an opposite entry (when reversal is enabled) comes first, then the exit rule, then the time exit. Open positions are closed at the last bar's close (`end_of_data`) or at the end of a validation window (`window_end`).
- If both long and short entries fire on the same bar while flat, no trade is taken, and the occurrence is counted and reported.

## Sizing and money
- **Linear contracts:** P&L = direction × qty × multiplier × (exit − entry), in the quote/settlement currency.
- **Inverse (COIN-M):** P&L = direction × contracts × face value (USD) × (1/entry − 1/exit), in the coin. Equity and fees are in the coin.
- **Sizing modes:** fixed contracts/units, fixed notional, % of equity, and risk % of equity (risk = distance to the initial stop). Percent modes are capped by a leverage limit.
- Quantities are rounded **down** to the instrument's step: 1 contract for CME/ICE, or Binance's `MARKET_LOT_SIZE`. Orders below the minimum quantity or minimum notional are skipped and counted.
- **Fees:** commission per contract per side, plus a bps-of-notional fee per side.
- **Margin, liquidation, borrowing and interest on cash are not modelled.** Equity is cash plus open P&L marked at bar closes. Peak notional/equity is reported, with a warning above 20×.

## Funding (perpetuals)
- Funding is charged at each funding timestamp to the position held at that moment. Longs pay when the rate is positive; shorts receive.
- Payment = position notional at the mark price × rate. The mark price comes from Binance's funding history when present; otherwise the bar open (for an event at the bar open) or the bar close is used.
- A position opened by a fill **at exactly** the funding timestamp is not charged. A position still open at that timestamp is charged.
- Funding history comes from Binance `/fundingRate` or an imported CSV. If none is available for a perpetual, the report says funding is **not included**.

## Expiring futures and rolls
- **Per-contract data:** contracts are chained in expiry order. The roll occurs N business days before the last trade date (default 5) or on a volume crossover, whichever method you pick.
- **Signals** use a **back-adjusted** continuous series: additive (default) or ratio adjustment, or none.
- **Fills, stops, P&L and charts** use the real prices of the contract held.
- An open position is rolled at the close of the old contract's last active bar. That is two fills, paying slippage, spread and fees on both legs. Stop and target levels shift by the roll gap. A rolled trade remains one ledger row, with its contracts and roll count shown.
- Last-trade dates are estimated from exchange rules (GC/MGC: third-last business day; NQ/MNQ: third Friday; DX: two business days before the third Wednesday). **Exchange holidays are not modelled.** Supply an `expiry` column for exact dates.
- **Continuous-only data** is flagged with a warning. Back-adjusted prices are not tradable prices, and an unadjusted chain contains artificial roll jumps.

## Data quality (always reported, never silently fixed)
- Duplicate timestamps are dropped, keeping the last row; conflicting duplicates are counted.
- Rows with missing or inconsistent OHLC are dropped, with a count.
- Gaps outside normal session breaks are reported. The breaks modelled are the CME daily 17:00–18:00 ET break plus the weekend, and ICE 17:00–20:00 ET; holidays are not modelled.
- Close-to-close moves above 15 robust standard deviations are **flagged, not removed**.
- The checks also report misaligned timestamps, late starts and early ends relative to the requested range, and short history. Insufficient history for indicator warm-up stops the run.
- **Survivorship:** Binance discovery lists only currently listed contracts. Delisted contracts cannot be selected, which matters for cross-sectional studies.

## Metrics
- **Net P&L** is the sum of trade net P&L: gross minus fees plus funding. **Gross P&L** is price P&L at actual fill prices, before fees and funding. **Slippage and spread cost** is an estimate of the price impact already included in the fills.
- **Return** = final equity / initial capital − 1. **CAGR** is shown for runs of 30 days or more.
- **Win rate, average win/loss, largest win/loss** are computed from net trade P&L. **Profit factor** = gross winning net P&L / gross losing net P&L. **Expectancy** = mean net P&L per trade.
- **Max drawdown** (currency and %) is measured on the equity curve at bar closes, from the initial capital. Intrabar drawdowns are not captured. **Longest drawdown** is the time from a peak until recovery, or until the end of the run if equity has not recovered.
- **Volatility, Sharpe and Sortino** use daily (UTC) close-to-close returns of the equity curve, annualised with 365 periods for 24/7 markets and 252 for session markets (configurable), with a configurable risk-free rate. Sharpe = mean(r − rf/N) / stdev(r) × √N.
- **Benchmark:** buy-and-hold of the instrument over the same window, without costs, funding or leverage. For rolled futures, roll gaps are excluded. For inverse contracts it is the USD price return.
- **Exposure** = share of bars with an open position.

## Natural-language interpretation
- A deterministic parser handles a documented phrase set (listed in the UI under *What can I write?*). It is not an AI model, and it does not guess.
- Anything outside that set becomes a blocking question. So do ambiguities that change results, such as "sell" when short selling is also described, a stop without a unit, "fast/slow" averages without periods, a missing exit, or a generic exit when both directions trade.
- Smaller gaps are filled with stated defaults, listed as assumptions you can edit: RSI 14, MACD (12, 26, 9), Bollinger (20, 2), "MA" meaning SMA, oversold < 30 and overbought > 70, and default sizing.
- Breakout levels such as "20-bar high" use the 20 bars **before** the current bar.

## Known limitations
- Bar data only: no tick or order-book simulation, partial fills, queue position or market impact beyond the configured slippage and spread.
- One position per strategy and instrument; no pyramiding and no portfolio of instruments in one run.
- No margin or liquidation model, and no exchange holiday calendars.
- Binance quarterly delivery contracts are tested individually; there is no automatic roll chain across Binance quarterlies.
- The Binance integration was not exercised against the live API during development, because the network was blocked. It was tested against the documented formats with mocked HTTP.
- Single-user, local file storage. There is no authentication, so do not expose the server to a network.
