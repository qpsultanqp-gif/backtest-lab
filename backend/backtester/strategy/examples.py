"""Educational strategy examples. They demonstrate the rule language; none is a recommendation."""

EXAMPLES = [
    {"id": "ema_cross", "title": "EMA trend crossover", "category": "Trend following", "level": "Beginner",
     "markets": "Any", "timeframe": "1h",
     "text": "Buy when the 20 EMA crosses above the 50 EMA. Exit long when the 20 EMA crosses below the 50 EMA. Stop loss 2%. Long only.",
     "explain": "Enters when a fast average crosses above a slow one, exits on the reverse cross, with a fixed 2% protective stop."},
    {"id": "golden_cross_daily", "title": "Golden cross (daily)", "category": "Trend following", "level": "Beginner",
     "markets": "Stocks, gold, indices", "timeframe": "1d",
     "text": "On the daily chart, buy when the 50 SMA crosses above the 200 SMA. Sell when the 50 SMA crosses below the 200 SMA. Use 100% of equity.",
     "explain": "The classic 50/200-day moving-average cross on daily bars, fully invested while long."},
    {"id": "rsi_reversion", "title": "RSI mean reversion", "category": "Mean reversion", "level": "Beginner",
     "markets": "Liquid stocks/ETFs", "timeframe": "1h",
     "text": "Buy when RSI(14) crosses above 30 and close is above the 200 SMA. Sell when RSI(14) crosses above 70. Stop loss 3%. Exit after 48 bars.",
     "explain": "Buys a recovery from oversold only while the longer trend is up; exits when overbought, on a stop, or after 48 bars."},
    {"id": "bollinger_bounce", "title": "Bollinger band bounce", "category": "Mean reversion", "level": "Intermediate",
     "markets": "Range-bound markets", "timeframe": "4h",
     "text": "On the 4h chart, buy when close is below the lower Bollinger band (20, 2) and RSI is below 35. Exit when close crosses above the middle Bollinger band. 1.5 ATR stop. Risk 1% per trade.",
     "explain": "Fades stretched moves below the lower band and targets a return to the middle band, sizing each trade to risk 1% of equity."},
    {"id": "donchian_breakout", "title": "20-bar breakout (Donchian)", "category": "Breakout", "level": "Intermediate",
     "markets": "Futures, crypto", "timeframe": "4h",
     "text": "On the 4h chart, go long when close breaks above the 20-bar high. Go short when close breaks below the 20-bar low. Exit after 30 bars. Stop loss 2 ATR. Take profit 3R. Risk 1% per trade.",
     "explain": "Trades breakouts of the prior 20-bar range in both directions, with ATR stops, a 3R target and a time exit."},
    {"id": "macd_momentum", "title": "MACD momentum with trend filter", "category": "Momentum", "level": "Intermediate",
     "markets": "Any", "timeframe": "1h",
     "text": "If MACD crosses above its signal line and close > 200 EMA, buy. Exit when it crosses below. Trailing stop 2%. 50% of equity.",
     "explain": "Momentum entries on a MACD signal cross, only above the 200 EMA; 'it crosses below' reuses the MACD/signal pair."},
    {"id": "mtf_pullback", "title": "Multi-timeframe pullback", "category": "Multi-timeframe", "level": "Advanced",
     "markets": "Trending markets", "timeframe": "1h",
     "text": "Buy when price is above the 50 EMA on the 4h and RSI(7) crosses above 40. Exit long when RSI(7) crosses above 75. 1.5 ATR stop. 2R target. Risk 0.5% per trade.",
     "explain": "Uses a completed 4-hour trend filter with an hourly pullback trigger; higher-timeframe values never peek at unfinished bars."},
    {"id": "long_short_ema", "title": "Always-in long/short EMA", "category": "Long / short", "level": "Intermediate",
     "markets": "Futures, crypto perps", "timeframe": "1h",
     "text": "Go long when the 9 EMA crosses above the 21 EMA. Go short when the 9 EMA crosses below the 21 EMA. Long and short. 1 contract.",
     "explain": "Reverses on every cross, so it is always in the market; useful to see how costs and funding affect a busy system."},
    {"id": "gold_breakout_daily", "title": "Gold daily range breakout", "category": "Breakout", "level": "Intermediate",
     "markets": "Gold (GC/MGC, XAUUSDT)", "timeframe": "1d",
     "text": "On the daily chart, buy when close breaks above the 55-bar high. Exit long when close breaks below the 20-bar low. Stop loss 2.5 ATR. 1 contract.",
     "explain": "A turtle-style daily breakout: enter on a 55-day high, exit on a 20-day low."},
    {"id": "nasdaq_intraday_rsi", "title": "Nasdaq intraday RSI fade", "category": "Mean reversion", "level": "Advanced",
     "markets": "NQ/MNQ, QQQ", "timeframe": "15m",
     "text": "On the 15 minute chart, buy when RSI(5) is below 20 and close is above the 50 EMA on the 1h. Sell when RSI(5) crosses above 60. Stop 1%. Exit after 16 bars. 2 contracts.",
     "explain": "Short-term oversold dips inside an hourly uptrend, held for at most 16 bars (4 hours)."},
]

EXAMPLES.append(
    {"id": "zone_recovery", "title": "Zone recovery (hedged lot sequence)", "category": "Recovery / hedging", "level": "Advanced",
     "markets": "Gold (XAUUSDT), FX-style perps", "timeframe": "15m",
     "text": "Buy when price reaches the initial entry level and no recovery cycle is active. Go short when an open long position moves "
             "against you by 200 points (the RecoveryGAP). Buy when an open short position moves back against you by 200 points. "
             "Close all legs at the upper or lower TakeProfit, 200 points beyond the zone. Position size 0.01 lots, then 0.02 lots, "
             "0.04 lots, 0.08 lots, 0.16 lots, 0.32 lots, 0.64 lots and 1.28 lots. Recovery gap is 200 points.",
     "explain": "HIGH RISK. Each hedge leg doubles in size; most cycles close small wins, while a strong trend can produce one large loss. "
                "Included so you can measure that risk, not as a recommendation."})

GUIDE = {
    "structure": [
        "Write one rule per sentence. Start entries with 'Buy when…' / 'Go short when…' and exits with 'Exit long when…', 'Cover when…' or 'Exit when…'.",
        "Combine conditions with 'and' / 'or'. Put risk rules (stop, target, size, timeframe) in their own sentences.",
        "Be explicit about units: '2%', '1.5 ATR', '40 ticks', '3R'. The app asks if something is ambiguous.",
    ],
    "vocabulary": [
        ["Moving averages", "20 EMA · SMA(50) · 200-day moving average · 50 EMA on the 4h"],
        ["Oscillators", "RSI(14) below 30 · RSI crosses above 70 · RSI is oversold"],
        ["MACD", "MACD crosses above its signal line · MACD histogram turns positive"],
        ["Bands & channels", "close below the lower Bollinger band (20, 2) · breaks above the 20-bar high"],
        ["Comparisons", "above · below · crosses above · crosses below · rises above · falls below · > < >= <="],
        ["Stops & targets", "stop loss 2% · 1.5 ATR stop · stop 40 ticks · take profit 3% · 2R target · trailing stop 1%"],
        ["Time exit", "exit after 24 bars · hold for at most 3 days"],
        ["Position size", "risk 1% per trade · 2 contracts · 50% of equity · $10000 notional"],
        ["Timeframe & direction", "on the 4h chart · 15 minute bars · daily candles · long only · long and short"],
    ],
    "tips": [
        "Breakout levels like '20-bar high' use the 20 bars BEFORE the current one, so there is no look-ahead.",
        "Orders fill on the next bar's open by default - change it under Execution.",
        "To optimise a number, make it a parameter in the rules JSON (\"$fast\") and add a grid in Validation.",
        "With an Anthropic API key in Settings, the AI assistant can interpret free-form descriptions too.",
    ],
}

# --- gold session strategies (prebuilt rules; tested on Binance XAUUSDT 2026 and PAXGUSDT 2025) ---
from .gold_sessions import london_breakout, ny_momentum, ny_orb  # noqa: E402

EXAMPLES.extend([
    {"id": "gold_ny_momentum", "title": "Gold NY session momentum", "category": "Gold sessions", "level": "Advanced",
     "markets": "Gold (XAUUSDT, PAXGUSDT)", "timeframe": "15m",
     "text": "At 08:00 New York: if gold fell overnight (since 21:00 NY), go short; if it rose and is above its 20-day average, go long. "
             "At 09:00, short a first-hour rally on days without an overnight fall. Close everything at 16:00 New York. Weekdays only.",
     "explain": "Trades the US session in the direction of the overnight move. Found by scanning 2026 gold data.",
     "tested": "2026 XAUUSDT +43.9% (DD -9.9%, PF 1.55) but 2025 PAXGUSDT (unseen, rising market) -21.6%. Failed out-of-sample: "
               "the 2026 result came from that year's falling market.",
     "strategy": ny_momentum()},
    {"id": "gold_london_breakout", "title": "Gold Asian-range breakout (London open)", "category": "Gold sessions", "level": "Intermediate",
     "markets": "Gold (XAUUSDT, PAXGUSDT)", "timeframe": "15m",
     "text": "Mark the 00:00-07:00 London high and low. From 07:00 to 11:00 London, trade the first 15m close outside it. Stop at the other "
             "side of the range, target 1R, close at 16:00 London. One trade per day, risk 1% per trade.",
     "explain": "The classic London breakout of the Asian range, the most-cited gold day-trading setup.",
     "tested": "2026 XAUUSDT +18.4% (PF 1.6) but 2025 PAXGUSDT -16.5% (PF 0.6). Not robust across years.",
     "strategy": london_breakout(tp_r=1.0)},
    {"id": "gold_ny_orb", "title": "Gold New York opening-range breakout", "category": "Gold sessions", "level": "Intermediate",
     "markets": "Gold (XAUUSDT, PAXGUSDT)", "timeframe": "15m",
     "text": "Mark the 09:30-10:00 New York range. Until 12:00, trade the first break; stop at the other side, 2R target, exit 12:00. Risk 1%.",
     "explain": "Opening-range breakout at the US stock open.",
     "tested": "Lost in both years: 2026 -40.2%, 2025 -36.0% (PF 0.4). Kept as a reference for what fails.",
     "strategy": ny_orb(9.5, 10.0, tf="15m")},
])

EXAMPLES.append(
    {"id": "sa94_adaptive_zone", "title": "SA94 Adaptive Zone Recovery (gold)", "category": "Recovery / hedging", "level": "Advanced",
     "markets": "Spot gold FX:XAUUSD (also XAUUSDT)", "timeframe": "1m",
     "text": "Zone recovery whose gap and take-profit follow gold's volatility: both are 0.45 x the 14-day average daily range, fixed when "
             "each cycle starts. First leg buy; hedge legs 0.01, 0.02, 0.04, 0.08, 0.16, 0.32 lots (6 legs); after the 6th leg the next trigger "
             "closes the cycle; any cycle losing 20% of equity is closed. A new cycle starts right after the previous one ends.",
     "explain": "HIGH RISK. Built from 5 years of XAUUSD 1-minute data. A fixed $ gap fails because gold's daily range grew 5x from 2022 to 2026; "
                "scaling to ATR keeps the structure constant. Run it on 1m bars: coarser bars make zone results unreliable.",
     "tested": "1m bars, standard-account costs (0.23 spread + slippage), $10k: 2022-2026 +101%, max DD -22%, ~1.9 cycles/day, worst cycle -$2,334. "
               "All 6-leg settings from 0.35 to 0.5 x ATR were profitable in both 2022-24 and 2025-26, but the 6-leg choice was made after "
               "seeing 2025-26, and the 8-leg setting picked in advance lost 30% there. Swap and margin calls are not modelled.",
     "strategy": {"mode": "zone_recovery", "name": "SA94 Adaptive Zone Recovery (gold)", "timeframe": "1m",
                  "zone_recovery": {"first_direction": "long", "start": "immediate", "gap_mode": "atr", "gap_atr_mult": 0.45, "tp_atr_mult": 0.45,
                                    "atr_days": 14, "lot_sequence": [0.01, 0.02, 0.04, 0.08, 0.16, 0.32], "units_per_lot": 100,
                                    "after_max_legs": "close_cycle", "cycle_stop_pct": 20}}})

EXAMPLES.append(
    {"id": "sa94_adaptive_zone_trailing", "title": "SA94 Adaptive Zone Recovery + Trailing (gold)", "category": "Recovery / hedging", "level": "Advanced",
     "markets": "Spot gold FX:XAUUSD (also XAUUSDT)", "timeframe": "1m",
     "text": "SA94 Adaptive Zone Recovery with a trailing take-profit: when price crosses the upper or lower TakeProfit the cycle stays open and a stop "
             "trails 0.2 x the 14-day average daily range behind the best price, never below the TakeProfit line; all legs close when it is hit.",
     "explain": "HIGH RISK. Same zone engine (gap and TP = 0.45 x daily ATR, 6 legs 0.01-0.32 lots, 20% cycle loss cap) plus a locked trailing take-profit "
                "that lets breakouts run in either direction. Run it on 1m bars.",
     "tested": "1m bars, standard-account costs, $10k, 2022-2026: +129%, max DD -14% (fixed TP: +101%, -22%); no losing year. 17 of 1,817 "
               "cycles were stopped, all because a 7th leg was needed; they lost 2.7-8.7% of equity each (worst -$2,038) and the 20% cap never triggered. "
               "On a fresh $10k at 2026 volatility one stop can cost about 20%. Every locked trail distance "
               "tested (0.1-0.5 x ATR) beat the fixed TP. Settings were chosen on the full 5 years: forward-test on demo first. Swap and margin calls not modelled.",
     "strategy": {"mode": "zone_recovery", "name": "SA94 Adaptive Zone Recovery + Trailing (gold)", "timeframe": "1m",
                  "zone_recovery": {"first_direction": "long", "start": "immediate", "gap_mode": "atr", "gap_atr_mult": 0.45, "tp_atr_mult": 0.45,
                                    "atr_days": 14, "lot_sequence": [0.01, 0.02, 0.04, 0.08, 0.16, 0.32], "units_per_lot": 100,
                                    "after_max_legs": "close_cycle", "cycle_stop_pct": 20,
                                    "trail_after_tp": True, "trail_atr_mult": 0.2, "trail_lock_tp": True}}})
