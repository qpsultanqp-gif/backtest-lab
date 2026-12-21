import { useMemo, useState } from 'react'
import { api, fmt, fmtDate, fmtPct, fmtPrice, sign, type Metrics, type Run, type Trade, type ZoneReport } from '../api'
import { Icon } from './icons'
import { LinesChart, PriceChart } from './Charts'
import { InstrumentSpec, Warnings } from './common'
import { CoverageBox } from './MarketSection'

function Card({ k, v, cls }: { k: string; v: string; cls?: string }) {
  return <div className="card"><div className="k">{k}</div><div className={`v ${cls ?? ''}`}>{v}</div></div>
}

const METRIC_ROWS: [string, string, (v: unknown, ccy: string) => string][] = [
  ['net_profit', 'Net profit / loss', (v, c) => `${fmt(v)} ${c}`],
  ['gross_pnl', 'Gross P&L (before fees & funding)', (v, c) => `${fmt(v)} ${c}`],
  ['fees', 'Commissions & fees', (v, c) => `${fmt(v)} ${c}`],
  ['funding', 'Funding (net, + = received)', (v, c) => `${fmt(v)} ${c}`],
  ['slippage_cost', 'Slippage & spread cost (est., in prices)', (v, c) => `${fmt(v)} ${c}`],
  ['total_return_pct', 'Total return', (v) => fmtPct(v)],
  ['cagr_pct', 'CAGR', (v) => fmtPct(v)],
  ['benchmark_return_pct', 'Benchmark: buy & hold', (v) => fmtPct(v)],
  ['total_trades', 'Total trades', (v) => fmt(v, 0)],
  ['win_rate_pct', 'Win rate', (v) => fmtPct(v, 1)],
  ['avg_win', 'Average win', (v, c) => `${fmt(v)} ${c}`],
  ['avg_loss', 'Average loss', (v, c) => `${fmt(v)} ${c}`],
  ['profit_factor', 'Profit factor', (v) => fmt(v)],
  ['expectancy', 'Expectancy (avg net per trade)', (v, c) => `${fmt(v)} ${c}`],
  ['largest_win', 'Largest win', (v, c) => `${fmt(v)} ${c}`],
  ['largest_loss', 'Largest loss', (v, c) => `${fmt(v)} ${c}`],
  ['avg_trade_duration_hours', 'Average trade duration', (v) => (typeof v === 'number' ? (v >= 48 ? `${fmt(v / 24, 1)} days` : `${fmt(v, 1)} h`) : '—')],
  ['max_drawdown', 'Max drawdown', (v, c) => `${fmt(v)} ${c}`],
  ['max_drawdown_pct', 'Max drawdown %', (v) => fmtPct(v)],
  ['max_drawdown_duration_days', 'Longest drawdown', (v) => `${fmt(v, 1)} days`],
  ['volatility_annual_pct', 'Volatility (annualised)', (v) => fmtPct(v)],
  ['sharpe_ratio', 'Sharpe ratio', (v) => fmt(v)],
  ['sortino_ratio', 'Sortino ratio', (v) => fmt(v)],
  ['exposure_pct', 'Time in market', (v) => fmtPct(v, 1)],
]

export function MetricsTable({ m, ccy }: { m: Metrics; ccy: string }) {
  return (
    <table className="t kv"><tbody>
      {METRIC_ROWS.map(([k, label, f]) => k in m ? <tr key={k}><td>{label}</td><td className={`num ${['net_profit', 'total_return_pct', 'expectancy', 'gross_pnl', 'funding'].includes(k) ? sign(m[k]) : ''}`}>{f(m[k], ccy)}</td></tr> : null)}
    </tbody></table>
  )
}

function LongShort({ m, ccy }: { m: Metrics; ccy: string }) {
  const rows: [string, string, (v: unknown) => string][] = [
    ['total_trades', 'Trades', (v) => fmt(v, 0)], ['net_pnl', `Net P&L (${ccy})`, (v) => fmt(v)], ['win_rate_pct', 'Win rate', (v) => fmtPct(v, 1)],
    ['profit_factor', 'Profit factor', (v) => fmt(v)], ['expectancy', `Expectancy (${ccy})`, (v) => fmt(v)],
    ['avg_win', 'Avg win', (v) => fmt(v)], ['avg_loss', 'Avg loss', (v) => fmt(v)], ['fees', 'Fees', (v) => fmt(v)], ['funding', 'Funding', (v) => fmt(v)],
  ]
  return (
    <table className="t"><thead><tr><th></th><th className="num">Long</th><th className="num">Short</th></tr></thead><tbody>
      {rows.map(([k, l, f]) => <tr key={k}><td>{l}</td><td className="num">{f(m.long?.[k])}</td><td className="num">{f(m.short?.[k])}</td></tr>)}
    </tbody></table>
  )
}

export function TradeLedger({ trades, csvHref, ccy }: { trades: Trade[]; csvHref: string; ccy: string }) {
  const [q, setQ] = useState('')
  const [dir, setDir] = useState('all')
  const list = useMemo(() => {
    const s = q.trim().toLowerCase()
    return trades.filter((t) => (dir === 'all' || t.direction === dir) &&
      (!s || [t.id, t.entry_time, t.exit_time, t.entry_reason, t.exit_reason, t.contracts].join(' ').toLowerCase().includes(s)))
  }, [trades, q, dir])
  return (
    <div className="stack">
      <div className="row">
        <input placeholder="Search trades (date, reason, contract, #id)…" value={q} onChange={(e) => setQ(e.target.value)} style={{ flex: 1, minWidth: 200 }} />
        <select value={dir} onChange={(e) => setDir(e.target.value)}><option value="all">All</option><option value="long">Long</option><option value="short">Short</option></select>
        <a href={csvHref} download><button className="btn">Export trades CSV</button></a>
        <span className="muted small">{list.length} of {trades.length} · amounts in {ccy} · times UTC</span>
      </div>
      <div className="scroll">
        <table className="t">
          <thead><tr>
            <th>#</th>{trades.some((t) => t.fold) && <th>Fold</th>}{trades.some((t) => t.cycle) && <><th>Cycle</th><th>Leg</th><th className="num">Lots</th></>}<th>Side</th><th>Entry time</th><th className="num">Entry</th><th>Exit time</th><th className="num">Exit</th>
            <th className="num">Size</th><th>Exit reason</th><th className="num">Gross P&L</th><th className="num">Fees</th><th className="num">Funding</th><th className="num">Net P&L</th><th className="num">Bars</th><th>Contracts</th>
          </tr></thead>
          <tbody>
            {list.slice(0, 2000).map((t) => (
              <tr key={`${t.fold ?? 0}-${t.id}`}>
                <td>{t.id}</td>{trades.some((x) => x.fold) && <td>{t.fold}</td>}{trades.some((x) => x.cycle) && <><td>{t.cycle}</td><td>{t.leg}</td><td className="num">{t.lots}</td></>}
                <td>{t.direction}</td><td className="small">{fmtDate(t.entry_time)}</td><td className="num">{fmtPrice(t.entry_price)}</td>
                <td className="small">{fmtDate(t.exit_time)}</td><td className="num">{fmtPrice(t.exit_price)}</td><td className="num">{fmt(t.qty, t.qty % 1 ? 3 : 0)}</td>
                <td className="small">{t.exit_reason.replaceAll('_', ' ')}</td>
                <td className={`num ${sign(t.gross_pnl)}`}>{fmt(t.gross_pnl)}</td><td className="num">{fmt(t.fees)}</td><td className="num">{fmt(t.funding)}</td>
                <td className={`num ${sign(t.net_pnl)}`}>{fmt(t.net_pnl)}</td><td className="num">{t.bars_held}</td>
                <td className="small">{t.contracts}{t.rolls ? ` (${t.rolls} roll${t.rolls > 1 ? 's' : ''})` : ''}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {list.length > 2000 && <div className="muted small" style={{ padding: 8 }}>Showing first 2,000 rows; export CSV for all.</div>}
        {list.length === 0 && <div className="empty">No trades{trades.length ? ' match the filter' : ' were taken in this run'}.</div>}
      </div>
    </div>
  )
}

function inline(s: string): React.ReactNode[] {
  return s.split(/(\*\*[^*]+\*\*)/g).map((part, i) => part.startsWith('**') && part.endsWith('**') ? <b key={i}>{part.slice(2, -2)}</b> : part)
}

export function Markdown({ text }: { text: string }) {
  const out: React.ReactNode[] = []
  let list: string[] = []
  const flush = () => { if (list.length) { out.push(<ul key={out.length}>{list.map((l, i) => <li key={i}>{inline(l)}</li>)}</ul>); list = [] } }
  for (const raw of text.split('\n')) {
    const line = raw.trim()
    if (/^[-*•]\s+/.test(line)) { list.push(line.replace(/^[-*•]\s+/, '')); continue }
    if (/^\d+[.)]\s+/.test(line) && !line.startsWith('#')) { list.push(line.replace(/^\d+[.)]\s+/, '')); continue }
    flush()
    if (!line) continue
    if (line.startsWith('#')) out.push(<h3 key={out.length}>{inline(line.replace(/^#+\s*/, ''))}</h3>)
    else out.push(<p key={out.length}>{inline(line)}</p>)
  }
  flush()
  return <>{out}</>
}

function InsightsPanel({ run }: { run: Run }) {
  const [ai, setAi] = useState<string | null>(run.ai_explanation ?? null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const explain = async () => {
    setBusy(true); setErr(null)
    try { setAi((await api.explainRun(run.id)).text) } catch (e) { setErr((e as Error).message) } finally { setBusy(false) }
  }
  return (
    <div className="panel">
      <div className="panel-head"><h3 className="grow">Smart insights</h3>
        <button className="btn ai small" onClick={explain} disabled={busy}>{busy ? <><span className="spinner" /> Analysing…</> : <><Icon.spark /> {ai ? 'Refresh AI review' : 'Explain with AI'}</>}</button></div>
      <div className="grid3">
        {(run.insights ?? []).map((i, k) => <div key={k} className={`insight ${i.level}`}><b>{i.title}</b><span className="small">{i.text}</span></div>)}
      </div>
      {err && <div className="note error small" style={{ marginTop: 10 }}>{err}</div>}
      {ai && <div className="ai-box" style={{ marginTop: 14 }}><h4>AI review · hypothetical results, not advice</h4><Markdown text={ai} /></div>}
    </div>
  )
}

function ZonePanel({ z, ccy }: { z: ZoneReport; ccy: string }) {
  const cyc = z.cycles
  const tp = cyc.filter((c) => c.exit_reason === 'cycle_take_profit').length
  const stopped = cyc.filter((c) => c.exit_reason === 'max_legs_stop').length
  const maxCount = Math.max(1, ...Object.values(z.legs_histogram))
  const [showAll, setShowAll] = useState(false)
  const list = showAll ? cyc : [...cyc].sort((a, b) => a.net_pnl - b.net_pnl).slice(0, 15)
  return (
    <div className="panel">
      <div className="panel-head"><h3 className="grow">Zone recovery cycles</h3>
        <span className="muted small">gap {fmt(z.gap_price, 4)} · take profit {fmt(z.tp_price, 4)} in price · legs {z.qty_per_leg.map((q) => fmt(q, q % 1 ? 3 : 0)).join(' / ')} {z.qty_unit}</span></div>
      <div className="grid4" style={{ marginBottom: 14 }}>
        <div className="card"><div className="k">Cycles</div><div className="v">{cyc.length}</div><div className="small muted">{tp} take-profit · {stopped} stopped out</div></div>
        <div className="card"><div className="k">Worst / best cycle</div><div className="v" style={{ fontSize: 17 }}><span className="neg">{fmt(z.worst_cycle)}</span> / <span className="pos">{fmt(z.best_cycle)}</span></div><div className="small muted">{ccy}</div></div>
        <div className="card"><div className="k">Peak exposure</div><div className="v" style={{ fontSize: 17 }}>{fmt(z.peak_gross_lots, 2)} lots</div><div className="small muted">net {fmt(z.peak_net_lots, 2)} lots · {fmt(z.peak_notional_to_equity, 1)}x equity</div></div>
        <div className="card"><div className="k">Lowest equity</div><div className="v" style={{ fontSize: 17 }}>{fmt(z.min_equity)}</div><div className="small muted">worst open loss {fmt(z.worst_open_pnl)}</div></div>
      </div>
      <h4 style={{ marginBottom: 8 }}>How many legs each cycle needed</h4>
      <div className="stack" style={{ gap: 5, marginBottom: 14 }}>
        {Object.entries(z.legs_histogram).map(([k, v]) => (
          <div key={k} className="row" style={{ gap: 10, flexWrap: 'nowrap' }}>
            <span className="small mono" style={{ width: 54 }}>{k} leg{k === '1' ? '' : 's'}</span>
            <div style={{ flex: 1, background: '#0a1122', borderRadius: 6, height: 16, overflow: 'hidden' }}>
              <div style={{ width: `${(v / maxCount) * 100}%`, height: '100%', background: Number(k) === z.qty_per_leg.length ? 'linear-gradient(90deg,#f43f5e,#fb7185)' : 'linear-gradient(90deg,#6d7cff,#22d3ee)' }} />
            </div>
            <span className="small num" style={{ width: 40 }}>{v}</span>
          </div>))}
      </div>
      <div className="row" style={{ justifyContent: 'space-between', marginBottom: 6 }}><h4>{showAll ? 'All cycles' : '15 worst cycles'}</h4>
        <button className="btn small ghost" onClick={() => setShowAll(!showAll)}>{showAll ? 'Show worst 15' : `Show all ${cyc.length}`}</button></div>
      <div className="scroll" style={{ maxHeight: 360 }}><table className="t">
        <thead><tr><th>#</th><th>Start</th><th>End</th><th className="num">Legs</th><th className="num">Peak lots</th><th>Outcome</th><th className="num">Fees</th><th className="num">Funding</th><th className="num">Net P&L</th></tr></thead>
        <tbody>{list.map((c) => (
          <tr key={c.id}><td>{c.id}</td><td className="small">{fmtDate(c.entry_time)}</td><td className="small">{fmtDate(c.exit_time)}</td><td className="num">{c.legs}</td>
            <td className="num">{fmt(c.peak_gross_lots, 2)}</td><td className="small">{c.exit_reason.replaceAll('_', ' ')}</td><td className="num">{fmt(c.fees)}</td>
            <td className="num">{fmt(c.funding)}</td><td className={`num ${sign(c.net_pnl)}`}>{fmt(c.net_pnl)}</td></tr>))}
        </tbody></table></div>
      <div className="muted small" style={{ marginTop: 8 }}>{z.path_assumption} Statistics above the charts count each cycle as one trade; the ledger lists every leg.</div>
    </div>
  )
}

export function Results({ run }: { run: Run }) {
  const [markers, setMarkers] = useState(run.trades.length <= 60)
  const [tab, setTab] = useState<'overview' | 'trades' | 'report' | 'validation'>('overview')
  const m = run.metrics
  const ccy = run.execution_assumptions.account_currency
  return (
    <div>
      <div className="panel">
        <div className="row" style={{ justifyContent: 'space-between' }}>
          <div>
            <h2>{run.name}</h2>
            <div className="muted small">{run.instrument.exchange} · {run.instrument.symbol} · {run.data.timeframe} · {fmtDate(run.data.first_bar)} → {fmtDate(run.data.last_bar)} · run {run.id} at {fmtDate(run.created_at)}</div>
          </div>
          <a href={`/api/summary.csv?ids=${run.id}`} download><button className="btn">Export summary CSV</button></a>
        </div>
        {run.synthetic_data && <div className="synthetic-banner" style={{ marginTop: 12 }}>Run on the SYNTHETIC development fixture. These numbers describe a random walk, not any market.</div>}
        <div className="note warning small" style={{ marginTop: 12 }}>{run.disclaimer}</div>
      </div>

      <div className="cards">
        <Card k="Net P&L" v={`${fmt(m.net_profit)}`} cls={sign(m.net_profit)} />
        <Card k="Return" v={fmtPct(m.total_return_pct)} cls={sign(m.total_return_pct)} />
        <Card k="Buy & hold" v={fmtPct(m.benchmark_return_pct)} />
        <Card k="Max DD" v={fmtPct(m.max_drawdown_pct)} cls="neg" />
        <Card k="Sharpe" v={fmt(m.sharpe_ratio)} />
        <Card k="Profit factor" v={fmt(m.profit_factor)} />
        <Card k={run.zone ? 'Cycles' : 'Trades'} v={fmt(m.total_trades, 0)} />
        <Card k="Win rate" v={fmtPct(m.win_rate_pct, 1)} />
      </div>

      <div className="section-tabs">
        <button className={tab === 'overview' ? 'active' : ''} onClick={() => setTab('overview')}>Charts &amp; metrics</button>
        <button className={tab === 'trades' ? 'active' : ''} onClick={() => setTab('trades')}>Trade ledger ({run.trades.length})</button>
        <button className={tab === 'report' ? 'active' : ''} onClick={() => setTab('report')}>Run report &amp; assumptions</button>
        {run.validation && <button className={tab === 'validation' ? 'active' : ''} onClick={() => setTab('validation')}>In-/out-of-sample</button>}
      </div>

      {run.warnings.length > 0 && tab !== 'report' && <div style={{ marginBottom: 14 }}><Warnings items={run.warnings} /></div>}

      {tab === 'overview' && (
        <>
          <InsightsPanel run={run} />
          {run.zone && <ZonePanel z={run.zone} ccy={ccy} />}
          <div className="panel">
            <div className="panel-head"><h3 className="grow">Price and trades</h3><span className="muted small">times UTC · ▲ long entry, ▼ short entry, ● exit</span>
              <label className="check"><input type="checkbox" checked={markers} onChange={(e) => setMarkers(e.target.checked)} /> Trade markers</label></div>
            <PriceChart bars={run.chart.bars} trades={run.trades} markers={markers} />
            {!markers && run.trades.length > 60 && <div className="muted small">Markers are hidden by default for {run.trades.length} trades; tick “Trade markers” to show them.</div>}
            {run.chart.note && <div className="muted small">{run.chart.note}</div>}
          </div>
          <div className="grid2">
            <div className="panel">
              <h3>Equity vs buy &amp; hold ({ccy})</h3>
              <LinesChart lines={[{ data: run.equity, color: '#22d3ee', title: 'Strategy' }, { data: run.benchmark, color: '#7486ab', title: 'Buy & hold' }]} small />
              <div className="legend"><span><i style={{ background: '#22d3ee' }} />Strategy</span><span><i style={{ background: '#7486ab' }} />Buy &amp; hold (no costs)</span></div>
            </div>
            <div className="panel">
              <h3>Drawdown (%)</h3>
              <LinesChart lines={[{ data: run.drawdown_pct, color: '#f43f5e', title: 'Drawdown', area: true }]} small percent />
            </div>
          </div>
          <div className="grid2">
            <div className="panel"><h3 style={{ marginBottom: 10 }}>Performance</h3><MetricsTable m={m} ccy={ccy} /></div>
            <div className="panel">
              <h3 style={{ marginBottom: 10 }}>Long / short breakdown</h3><LongShort m={m} ccy={ccy} />
              <h4 style={{ margin: '16px 0 6px' }}>How the risk metrics are calculated</h4>
              <ul className="small" style={{ paddingLeft: 18, margin: 0 }}>
                <li>{m.assumptions.returns_basis}</li>
                <li>Sharpe = {m.assumptions.sharpe_formula}; periods/year = {m.assumptions.periods_per_year}; risk-free = {fmtPct((m.assumptions.risk_free_rate_annual ?? 0) * 100)} p.a.</li>
                <li>{m.assumptions.drawdown_basis}</li>
                <li>{m.assumptions.benchmark}</li>
              </ul>
            </div>
          </div>
        </>
      )}

      {tab === 'trades' && <div className="panel"><TradeLedger trades={run.trades} csvHref={`/api/runs/${run.id}/trades.csv`} ccy={ccy} /></div>}

      {tab === 'report' && <Report run={run} />}

      {tab === 'validation' && run.validation && <ValidationReport run={run} />}
    </div>
  )
}

function Report({ run }: { run: Run }) {
  const ex = run.execution_assumptions
  const s = run.request.strategy
  return (
    <div className="stack">
      <div className="grid2">
        <div className="panel"><h3 style={{ marginBottom: 10 }}>Instrument</h3><InstrumentSpec inst={run.instrument} /></div>
        <div className="panel"><h3 style={{ marginBottom: 10 }}>Data</h3><CoverageBox meta={run.data} />
          {run.data.roll && (
            <div style={{ marginTop: 10 }}>
              <div className="small">{run.data.roll.description}</div>
              {run.data.roll.events.length > 0 && <table className="t" style={{ marginTop: 8 }}><thead><tr><th>Roll at close of</th><th>From → to</th><th className="num">Old</th><th className="num">New</th><th className="num">Adj.</th></tr></thead>
                <tbody>{run.data.roll.events.map((e, i) => <tr key={i}><td className="small">{fmtDate(e.time)}</td><td>{e.from_contract} → {e.to_contract}</td><td className="num">{fmtPrice(e.old_price)}</td><td className="num">{fmtPrice(e.new_price)}</td><td className="num">{fmt(e.adjustment, 4)}</td></tr>)}</tbody></table>}
            </div>
          )}
        </div>
      </div>
      <div className="grid2">
        <div className="panel">
          <h3 style={{ marginBottom: 10 }}>Strategy rules (as tested)</h3>
          <table className="rules"><tbody>{Object.entries(run.strategy_readable).map(([k, v]) => <tr key={k}><th>{k.replaceAll('_', ' ')}</th><td>{v}</td></tr>)}</tbody></table>
          {s.source_text && <><h4 style={{ margin: '14px 0 6px' }}>Original description</h4><div className="small" style={{ whiteSpace: 'pre-wrap' }}>{s.source_text}</div></>}
          <details style={{ marginTop: 10 }}><summary>Saved strategy definition (JSON)</summary><pre className="mono small" style={{ whiteSpace: 'pre-wrap' }}>{JSON.stringify(s, null, 2)}</pre></details>
        </div>
        <div className="panel">
          <h3 style={{ marginBottom: 10 }}>Execution &amp; costs</h3>
          <table className="t kv"><tbody>
            <tr><td>Initial capital</td><td>{fmt(ex.initial_capital)} {ex.account_currency}</td></tr>
            <tr><td>Order fills</td><td>{ex.fill_rule_text}</td></tr>
            <tr><td>Intrabar</td><td>{ex.intrabar_text} {ex.gaps}</td></tr>
            <tr><td>Commission</td><td>{fmt(run.costs.commission_per_contract_per_side)} per contract/unit per side</td></tr>
            <tr><td>Exchange fee</td><td>{fmt(run.costs.fee_bps_per_side)} bps of notional per side</td></tr>
            <tr><td>Slippage</td><td>{run.costs.slippage}</td></tr>
            <tr><td>Spread</td><td>{run.costs.spread}</td></tr>
            <tr><td>Funding</td><td>{run.costs.funding}</td></tr>
            <tr><td>Margin</td><td>{ex.margin} Peak notional / equity: {fmt(run.max_leverage_used)}x</td></tr>
            <tr><td>Event counts</td><td className="small">{Object.entries(run.counters).filter(([, v]) => v).map(([k, v]) => `${k.replaceAll('_', ' ')}: ${v}`).join(' · ') || 'none'}</td></tr>
            <tr><td>Reproducibility</td><td className="small">Run created {fmtDate(run.created_at)}; strategy, settings and data metadata are stored with the run (id {run.id}). Binance data is cached locally after download.</td></tr>
          </tbody></table>
        </div>
      </div>
      <Warnings items={run.warnings} />
    </div>
  )
}

function ValidationReport({ run }: { run: Run }) {
  const v = run.validation!
  const ccy = run.execution_assumptions.account_currency
  const k: [string, string, (x: unknown) => string][] = [
    ['net_profit', 'Net P&L', (x) => fmt(x)], ['total_return_pct', 'Return', (x) => fmtPct(x)], ['sharpe_ratio', 'Sharpe', (x) => fmt(x)],
    ['max_drawdown_pct', 'Max DD', (x) => fmtPct(x)], ['profit_factor', 'PF', (x) => fmt(x)], ['total_trades', 'Trades', (x) => fmt(x, 0)],
  ]
  return (
    <div className="stack">
      <div className="note warning">{v.warning}</div>
      <div className="panel">
        <h3 style={{ marginBottom: 10 }}>{v.mode === 'walk_forward' ? 'Walk-forward folds' : 'Train / test'} · objective: {v.objective} · {v.combinations_tested} combination(s)</h3>
        <div className="scroll"><table className="t">
          <thead><tr><th>Fold</th><th>Train (in-sample)</th><th>Test (out-of-sample)</th><th>Chosen params</th>
            {k.map(([, l]) => <th key={`i${l}`} className="num">IS {l}</th>)}{k.map(([, l]) => <th key={`o${l}`} className="num">OOS {l}</th>)}</tr></thead>
          <tbody>{v.folds.map((f) => (
            <tr key={f.fold}><td>{f.fold}</td><td className="small">{f.train[0].slice(0, 10)} → {f.train[1].slice(0, 10)}</td><td className="small">{f.test[0].slice(0, 10)} → {f.test[1].slice(0, 10)}</td>
              <td className="small mono">{Object.keys(f.best_params).length ? JSON.stringify(f.best_params) : '(fixed)'}{f.selection_note && <div className="neg">{f.selection_note}</div>}</td>
              {k.map(([key, , fn]) => <td key={`i${key}`} className="num">{fn(f.in_sample[key])}</td>)}
              {k.map(([key, , fn]) => <td key={`o${key}`} className={`num ${key === 'net_profit' ? sign(f.out_of_sample[key]) : ''}`}>{fn(f.out_of_sample[key])}</td>)}
            </tr>))}
          </tbody>
        </table></div>
      </div>
      {v.oos_metrics && (
        <div className="grid2">
          <div className="panel"><h3 style={{ marginBottom: 10 }}>Combined out-of-sample</h3><MetricsTable m={v.oos_metrics} ccy={ccy} /></div>
          <div className="panel"><h3>Out-of-sample equity (stitched)</h3><LinesChart lines={[{ data: v.oos_equity, color: '#22c55e', title: 'OOS equity' }]} small /></div>
        </div>
      )}
      <div className="panel"><h3 style={{ marginBottom: 10 }}>Out-of-sample trades</h3><TradeLedger trades={v.oos_trades} csvHref={`/api/runs/${run.id}/trades.csv?oos=true`} ccy={ccy} /></div>
    </div>
  )
}
