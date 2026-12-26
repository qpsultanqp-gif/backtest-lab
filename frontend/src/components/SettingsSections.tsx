import { useEffect, useState } from 'react'
import type { Execution, Instrument, Strategy, Validation } from '../api'

export function defaultExecution(inst: Instrument | null): Execution {
  const binance = inst?.venue === 'binance_usdm' || inst?.venue === 'binance_coinm'
  const futures = inst?.venue === 'cme' || inst?.venue === 'ice'
  return {
    initial_capital: inst?.is_inverse ? 1 : 100000,
    fill_rule: 'next_open', intrabar_priority: 'stop_first',
    slippage_type: binance ? 'bps' : 'ticks', slippage_value: binance ? 2 : 1,
    spread_type: 'ticks', spread_value: 0,
    commission_per_contract: futures ? 2.5 : 0,
    fee_bps: binance || inst?.venue === 'dev' ? 5 : 0,
    include_funding: true, risk_free_rate: 0, annualization: 'auto',
  }
}

export function ExecutionSection({ exec, setExec, inst }: { exec: Execution; setExec: (e: Execution) => void; inst: Instrument | null }) {
  const u = (patch: Partial<Execution>) => setExec({ ...exec, ...patch })
  const num = (k: keyof Execution) => (e: React.ChangeEvent<HTMLInputElement>) => u({ [k]: Number(e.target.value) } as Partial<Execution>)
  const ccy = inst?.settlement_currency ?? ''
  return (
    <div className="stack">
      <div className="grid4">
        <label className="f">Initial capital ({ccy})<input type="number" min={0} step="any" value={exec.initial_capital} onChange={num('initial_capital')} /></label>
        <label className="f">Order fill rule
          <select value={exec.fill_rule} onChange={(e) => u({ fill_rule: e.target.value as Execution['fill_rule'] })}>
            <option value="next_open">Next bar open (default)</option>
            <option value="next_close">Next bar close</option>
          </select>
        </label>
        <label className="f">Stop &amp; target in same bar
          <select value={exec.intrabar_priority} onChange={(e) => u({ intrabar_priority: e.target.value as Execution['intrabar_priority'] })}>
            <option value="stop_first">Stop fills first (conservative)</option>
            <option value="target_first">Target fills first (optimistic)</option>
          </select>
        </label>
        <label className="f">Annualisation
          <select value={exec.annualization} onChange={(e) => u({ annualization: e.target.value as Execution['annualization'] })}>
            <option value="auto">Auto (365 for 24/7, 252 for sessions)</option>
            <option value="252">252 days</option>
            <option value="365">365 days</option>
          </select>
        </label>
        <label className="f">Commission per contract/unit per side ({ccy})<input type="number" min={0} step="any" value={exec.commission_per_contract} onChange={num('commission_per_contract')} />
          <span className="hint">{inst?.venue === 'cme' || inst?.venue === 'ice' ? 'Default 2.50 is an assumption (broker + exchange + clearing). Use your actual rate.' : 'All-in per-contract charge, if any.'}</span></label>
        <label className="f">Exchange/taker fee (bps of notional, per side)<input type="number" min={0} step="any" value={exec.fee_bps} onChange={num('fee_bps')} />
          <span className="hint">{inst?.venue?.startsWith('binance') ? 'Default 5 bps is an assumed taker rate. Check your Binance fee tier.' : 'e.g. 5 = 0.05%'}</span></label>
        <label className="f">Slippage per fill
          <div className="row"><input type="number" min={0} step="any" value={exec.slippage_value} onChange={num('slippage_value')} style={{ width: 90 }} />
            <select value={exec.slippage_type} onChange={(e) => u({ slippage_type: e.target.value as Execution['slippage_type'] })}><option value="ticks">ticks</option><option value="bps">bps</option></select></div>
          <span className="hint">Applied to market and stop fills, not take-profit limits.</span></label>
        <label className="f">Bid/ask spread (full)
          <div className="row"><input type="number" min={0} step="any" value={exec.spread_value} onChange={num('spread_value')} style={{ width: 90 }} />
            <select value={exec.spread_type} onChange={(e) => u({ spread_type: e.target.value as Execution['spread_type'] })}><option value="ticks">ticks</option><option value="bps">bps</option></select></div>
          <span className="hint">OHLC data has no quotes: this is an assumption. Half is paid per fill.</span></label>
        <label className="f">Risk-free rate (annual, for Sharpe)<input type="number" step="0.001" value={exec.risk_free_rate} onChange={num('risk_free_rate')} /></label>
        <label className="check" style={{ alignSelf: 'end' }}><input type="checkbox" checked={exec.include_funding} disabled={!inst?.has_funding} onChange={(e) => u({ include_funding: e.target.checked })} />
          Include funding payments {inst && !inst.has_funding ? '(n/a — not a perpetual)' : ''}</label>
      </div>
      <div className="note small">
        Signals are evaluated at bar close; orders fill on a later bar. Stops/targets are resting orders checked against each bar's high/low; a gap through a level fills at the open.
        Margin, liquidation and borrowing are not modelled.
      </div>
    </div>
  )
}

export function RiskSection({ strategy, onChange }: { strategy: Strategy; onChange: (s: Strategy) => void }) {
  const sz = strategy.sizing ?? { type: 'fixed_qty', value: 1, max_leverage: 10 }
  const sl = strategy.stop_loss ?? { type: 'none', value: 0 }
  const tp = strategy.take_profit ?? { type: 'none', value: 0 }
  const setK = (k: string, v: Record<string, unknown>) => onChange({ ...strategy, [k]: { ...strategy[k], ...v } })
  return (
    <div className="grid3">
      <label className="f">Position sizing
        <div className="row">
          <select value={sz.type} onChange={(e) => setK('sizing', { type: e.target.value })}>
            <option value="fixed_qty">Fixed contracts / units</option>
            <option value="fixed_notional">Fixed notional</option>
            <option value="percent_equity">% of equity (notional)</option>
            <option value="risk_percent">Risk % of equity to stop</option>
          </select>
          <input type="number" step="any" style={{ width: 90 }} value={typeof sz.value === 'number' ? sz.value : 0} onChange={(e) => setK('sizing', { value: Number(e.target.value) })} />
        </div>
      </label>
      <label className="f">Stop loss
        <div className="row">
          <select value={sl.type} onChange={(e) => setK('stop_loss', { type: e.target.value })}>
            {['none', 'percent', 'atr', 'points', 'ticks', 'level'].map((x) => <option key={x}>{x}</option>)}
          </select>
          {sl.type === 'level' ? <>
            <input style={{ width: 90 }} placeholder="long: id.low" value={(sl as Record<string, unknown>).long_level as string ?? ''} onChange={(e) => setK('stop_loss', { long_level: e.target.value || null })} />
            <input style={{ width: 90 }} placeholder="short: id.high" value={(sl as Record<string, unknown>).short_level as string ?? ''} onChange={(e) => setK('stop_loss', { short_level: e.target.value || null })} />
          </> : <input type="number" step="any" style={{ width: 90 }} value={typeof sl.value === 'number' ? sl.value : 0} disabled={sl.type === 'none'} onChange={(e) => setK('stop_loss', { value: Number(e.target.value) })} />}
        </div>
        {sl.type === 'level' && <span className="hint">Stop at an indicator value, e.g. asia.low / asia.high for a session range.</span>}
      </label>
      <label className="f">Take profit
        <div className="row">
          <select value={tp.type} onChange={(e) => setK('take_profit', { type: e.target.value })}>
            {['none', 'percent', 'atr', 'points', 'ticks', 'r_multiple'].map((x) => <option key={x}>{x}</option>)}
          </select>
          <input type="number" step="any" style={{ width: 90 }} value={typeof tp.value === 'number' ? tp.value : 0} disabled={tp.type === 'none'} onChange={(e) => setK('take_profit', { value: Number(e.target.value) })} />
        </div>
      </label>
      <label className="f">Max entries per day
        <input type="number" min={0} step={1} placeholder="no limit" value={strategy.max_entries_per_day ?? ''} onChange={(e) => onChange({ ...strategy, max_entries_per_day: e.target.value ? Number(e.target.value) : null })} />
      </label>
      <label className="f">Leverage cap (for % sizing)<input type="number" min={0.1} step="any" value={sz.max_leverage ?? 10} onChange={(e) => setK('sizing', { max_leverage: Number(e.target.value) })} /></label>
    </div>
  )
}

export function ValidationSection({ v, setV, strategy }: { v: Validation; setV: (v: Validation) => void; strategy: Strategy | null }) {
  if (strategy?.mode === 'zone_recovery') v = { ...v, grid: {} }
  const params = Object.keys(strategy?.parameters ?? {})
  const u = (patch: Partial<Validation>) => setV({ ...v, ...patch })
  const combos = Object.values(v.grid).reduce((a, x) => a * Math.max(1, x.length), 1)
  return (
    <div className="stack">
      <div className="grid4">
        <label className="f">Mode
          <select value={v.mode} onChange={(e) => u({ mode: e.target.value as Validation['mode'] })}>
            <option value="none">Off — single backtest</option>
            <option value="train_test">Train / test split</option>
            <option value="walk_forward">Walk-forward</option>
          </select>
        </label>
        {v.mode !== 'none' && <>
          <label className="f">{v.mode === 'train_test' ? 'Training share' : 'Training window share'}<input type="number" min={0.2} max={0.9} step={0.05} value={v.train_fraction} onChange={(e) => u({ train_fraction: Number(e.target.value) })} /></label>
          {v.mode === 'walk_forward' && <label className="f">Folds<input type="number" min={2} max={12} value={v.folds} onChange={(e) => u({ folds: Number(e.target.value) })} /></label>}
          {v.mode === 'walk_forward' && <label className="check" style={{ alignSelf: 'end' }}><input type="checkbox" checked={v.anchored} onChange={(e) => u({ anchored: e.target.checked })} /> Anchored (expanding) training window</label>}
          <label className="f">Objective
            <select value={v.objective} onChange={(e) => u({ objective: e.target.value })}>
              <option value="sharpe_ratio">Sharpe ratio</option><option value="net_profit">Net profit</option>
              <option value="profit_factor">Profit factor</option><option value="return_over_max_dd">Return / max DD</option>
            </select>
          </label>
          <label className="f">Min trades in-sample<input type="number" min={0} value={v.min_trades} onChange={(e) => u({ min_trades: Number(e.target.value) })} /></label>
        </>}
      </div>
      {v.mode !== 'none' && (
        <>
          {params.length === 0 ? (
            <div className="note small">This strategy has no named parameters, so in-sample and out-of-sample periods use the same rules (no optimisation). To optimise, add parameters in the rules JSON (e.g. <code>"parameters": {'{"fast": 20}'}</code> and <code>"period": "$fast"</code>).</div>
          ) : (
            <div className="grid3">
              {params.map((k) => (
                <label key={k} className="f">Grid for <code>${k}</code> (comma-separated; current {strategy!.parameters[k]})
                  <input placeholder={`${strategy!.parameters[k]}`} defaultValue={(v.grid[k] ?? []).join(', ')} onBlur={(e) => {
                    const vals = e.target.value.split(',').map((x) => x.trim()).filter((x) => x !== '').map(Number).filter((x) => Number.isFinite(x))
                    const g = { ...v.grid }
                    if (vals.length) g[k] = vals; else delete g[k]
                    u({ grid: g })
                  }} />
                </label>
              ))}
            </div>
          )}
          <div className="note warning small">
            <strong>Optimisation can overfit.</strong> {combos > 1 ? `${combos} combinations will be tried on each training window. ` : ''}
            The best in-sample combination is usually luckier than it is good: judge the strategy on the out-of-sample results, and remember that
            repeatedly re-running until out-of-sample looks good turns it into in-sample too.
          </div>
        </>
      )}
    </div>
  )
}

export function ZoneSection({ strategy, onChange, inst }: { strategy: Strategy; onChange: (s: Strategy) => void; inst: Instrument | null }) {
  const z = strategy.zone_recovery ?? {}
  const set = (patch: Record<string, unknown>) => onChange({ ...strategy, zone_recovery: { ...z, ...patch } })
  const ps = z.point_size ?? inst?.tick_size ?? 0.01
  const mult = inst?.contract_multiplier ?? 1
  const seq: number[] = z.lot_sequence ?? []
  const unit = inst?.qty_unit ?? 'units'
  const [seqText, setSeqText] = useState(seq.join(', '))
  useEffect(() => { setSeqText((z.lot_sequence ?? []).join(', ')) }, [z.lot_sequence])
  const num = (k: string) => (e: React.ChangeEvent<HTMLInputElement>) => set({ [k]: e.target.value === '' ? null : Number(e.target.value) })
  const total = seq.reduce((a, b) => a + b, 0)
  return (
    <div className="stack">
      <div className="grid4">
        <label className="f">First leg<select value={z.first_direction === "trend" && z.trend_timeframe === "4h" ? "trend4h" : z.first_direction} onChange={(e) => set(e.target.value === "trend4h" ? { first_direction: "trend", trend_timeframe: "4h", trend_days: 50 } : { first_direction: e.target.value, trend_timeframe: "1d", trend_days: 20 })}><option value="long">Buy (long)</option><option value="short">Sell (short)</option><option value="trend">Follow daily trend</option><option value="trend4h">Follow 4-hour trend</option></select></label>
        <label className="f">Cycle start
          <select value={z.start} onChange={(e) => set({ start: e.target.value })}>
            <option value="immediate">Next bar open, restart after each cycle</option>
            <option value="price_level">When price reaches an entry level</option>
          </select></label>
        <label className="f">Initial entry level<input type="number" step="any" disabled={z.start !== 'price_level'} value={z.entry_level ?? ''} onChange={num('entry_level')} placeholder="price" /></label>
        <label className="f">After the last leg
          <select value={z.after_max_legs} onChange={(e) => set({ after_max_legs: e.target.value })}>
            <option value="close_cycle">Close the cycle at the next trigger (stop-out)</option>
            <option value="hold">Hold legs until a take-profit</option>
          </select></label>
        <label className="f">Gap & take-profit size
          <select value={z.gap_mode ?? 'points'} onChange={(e) => set({ gap_mode: e.target.value })}>
            <option value="points">Fixed points</option>
            <option value="atr">Adaptive: x daily ATR</option>
          </select></label>
        {(z.gap_mode ?? 'points') === 'atr' ? <>
          <label className="f">Recovery gap (x daily ATR)<input type="number" min={0} step="any" value={z.gap_atr_mult ?? 0.25} onChange={num('gap_atr_mult')} />
            <span className="hint">fixed for each cycle from the prior {z.atr_days ?? 14} days</span></label>
          <label className="f">Take profit (x daily ATR)<input type="number" min={0} step="any" value={z.tp_atr_mult ?? 0.25} onChange={num('tp_atr_mult')} /></label>
          <label className="f">ATR days<input type="number" min={2} step={1} value={z.atr_days ?? 14} onChange={num('atr_days')} /></label>
        </> : <>
          <label className="f">Recovery gap (points)<input type="number" min={0} step="any" value={z.gap_points} onChange={num('gap_points')} />
            <span className="hint">= {(z.gap_points * ps).toLocaleString()} in price</span></label>
          <label className="f">Take profit (points beyond the zone)<input type="number" min={0} step="any" value={z.take_profit_points} onChange={num('take_profit_points')} />
            <span className="hint">= {(z.take_profit_points * ps).toLocaleString()} in price</span></label>
        </>}
        <label className="f">Trailing take-profit
          <select value={z.trail_after_tp ? 'on' : 'off'} onChange={(e) => set({ trail_after_tp: e.target.value === 'on' })}>
            <option value="off">Off: close at the take-profit</option>
            <option value="on">On: trail after crossing it (up or down)</option>
          </select></label>
        {z.trail_after_tp && <>
          {(z.gap_mode ?? 'points') === 'atr'
            ? <label className="f">Trail distance (x daily ATR)<input type="number" min={0} step="any" value={z.trail_atr_mult ?? 0.2} onChange={num('trail_atr_mult')} /></label>
            : <label className="f">Trail distance (points)<input type="number" min={0} step="any" value={z.trail_points ?? 200} onChange={num('trail_points')} /></label>}
          <label className="f">Lock take-profit level
            <select value={(z.trail_lock_tp ?? true) ? 'on' : 'off'} onChange={(e) => set({ trail_lock_tp: e.target.value === 'on' })}>
              <option value="on">On: stop never below the TP line (recommended)</option>
              <option value="off">Off</option>
            </select></label>
        </>}
        <label className="f">Cycle loss cap (% of equity)<input type="number" min={0} step="any" value={z.cycle_stop_pct ?? ''} placeholder="none" onChange={num('cycle_stop_pct')} />
          <span className="hint">closes the whole cycle at this loss</span></label>
        <label className="f">Point size (price per point)<input type="number" min={0} step="any" value={z.point_size ?? ''} placeholder={String(inst?.tick_size ?? 0.01)} onChange={num('point_size')} />
          <span className="hint">{z.point_size ? 'fixed' : `follows instrument (${inst?.tick_size ?? 0.01})`} · MT5 gold usually 0.01</span></label>
        <label className="f">Units per lot<input type="number" min={0} step="any" value={z.units_per_lot} onChange={num('units_per_lot')} />
          <span className="hint">XAUUSD: 100 oz per lot</span></label>
      </div>
      <label className="f">Lot sequence (one value per leg, comma-separated)
        <input value={seqText} onChange={(e) => setSeqText(e.target.value)} onBlur={() => {
          const v = seqText.split(',').map((x) => Number(x.trim())).filter((x) => Number.isFinite(x) && x > 0)
          if (v.length) set({ lot_sequence: v })
        }} />
        <span className="hint">{seq.length} legs · first leg {(seq[0] * z.units_per_lot / mult).toLocaleString()} {unit} · all legs open = {total.toLocaleString()} lots ({(total * z.units_per_lot / mult).toLocaleString()} {unit})</span>
      </label>
      <div className="note warning small"><strong>High-risk structure.</strong> Each hedge leg is larger than the last, so exposure grows quickly in a trending market. The report shows every cycle, how deep it went, and the worst loss. Margin calls and liquidation are not modelled.</div>
    </div>
  )
}
