import { useEffect, useState } from 'react'
import { api, fmt, fmtDate, fmtPct, sign, type Run, type RunSummary } from '../api'
import { LinesChart } from './Charts'

const COLORS = ['#22d3ee', '#a855f7', '#22c55e', '#f5b942', '#f43f5e', '#6d7cff', '#2dd4bf', '#f472b6']

const CMP: [string, string, (v: unknown) => string][] = [
  ['net_profit', 'Net P&L', (v) => fmt(v)], ['total_return_pct', 'Return', (v) => fmtPct(v)], ['benchmark_return_pct', 'Buy & hold', (v) => fmtPct(v)],
  ['cagr_pct', 'CAGR', (v) => fmtPct(v)], ['max_drawdown_pct', 'Max DD', (v) => fmtPct(v)], ['max_drawdown_duration_days', 'Longest DD (days)', (v) => fmt(v, 1)],
  ['sharpe_ratio', 'Sharpe', (v) => fmt(v)], ['sortino_ratio', 'Sortino', (v) => fmt(v)], ['volatility_annual_pct', 'Volatility', (v) => fmtPct(v)],
  ['total_trades', 'Trades', (v) => fmt(v, 0)], ['win_rate_pct', 'Win rate', (v) => fmtPct(v, 1)], ['profit_factor', 'Profit factor', (v) => fmt(v)],
  ['expectancy', 'Expectancy', (v) => fmt(v)], ['fees', 'Fees', (v) => fmt(v)], ['funding', 'Funding', (v) => fmt(v)], ['exposure_pct', 'Exposure', (v) => fmtPct(v, 1)],
]

export function RunsPage({ onOpen }: { onOpen: (id: string) => void }) {
  const [runs, setRuns] = useState<RunSummary[] | null>(null)
  const [sel, setSel] = useState<string[]>([])
  const [cmp, setCmp] = useState<Run[]>([])
  const [err, setErr] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const load = () => api.runs().then(setRuns).catch((e) => setErr(e.message))
  useEffect(() => { load() }, [])

  const compare = async () => {
    setLoading(true); setErr(null)
    try { setCmp(await Promise.all(sel.map((id) => api.run(id)))) } catch (e) { setErr((e as Error).message) } finally { setLoading(false) }
  }
  const del = async (id: string) => {
    if (!confirm('Delete this saved run? This cannot be undone.')) return
    await api.deleteRun(id); setSel(sel.filter((x) => x !== id)); setCmp(cmp.filter((r) => r.id !== id)); load()
  }

  if (err) return <div className="note error">{err}</div>
  if (!runs) return <div className="empty"><span className="spinner" /> Loading runs…</div>
  if (runs.length === 0) return <div className="panel empty">No saved runs yet. Run a backtest from <strong>New backtest</strong>.</div>
  return (
    <div className="stack">
      <div className="panel">
        <div className="panel-head"><h2 className="grow">Saved runs</h2>
          <button className="btn primary" disabled={sel.length < 1 || loading} onClick={compare}>{loading ? <span className="spinner" /> : `Compare selected (${sel.length})`}</button>
          <a href={sel.length ? `/api/summary.csv?ids=${sel.join(',')}` : undefined} download><button className="btn" disabled={!sel.length}>Export summary CSV</button></a>
        </div>
        <div className="scroll"><table className="t">
          <thead><tr><th></th><th>Run</th><th>Market</th><th>TF</th><th>Range</th><th>Data</th><th className="num">Net P&L</th><th className="num">Return</th><th className="num">Max DD</th><th className="num">Sharpe</th><th className="num">Trades</th><th></th></tr></thead>
          <tbody>{runs.map((r) => (
            <tr key={r.id}>
              <td><input type="checkbox" checked={sel.includes(r.id)} onChange={(e) => setSel(e.target.checked ? [...sel, r.id] : sel.filter((x) => x !== r.id))} /></td>
              <td><button className="link" onClick={() => onOpen(r.id)}>{r.name}</button><div className="muted small">{fmtDate(r.created_at)}{r.validation && r.validation !== 'none' ? ` · ${r.validation.replace('_', '-')}` : ''}</div></td>
              <td>{r.symbol}</td><td>{r.timeframe}</td><td className="small">{r.first_bar?.slice(0, 10)} → {r.last_bar?.slice(0, 10)}</td>
              <td>{r.synthetic ? <span className="badge synthetic">synthetic</span> : <span className="small">{r.source}</span>}</td>
              <td className={`num ${sign(r.metrics.net_profit)}`}>{fmt(r.metrics.net_profit)}</td><td className="num">{fmtPct(r.metrics.total_return_pct)}</td>
              <td className="num">{fmtPct(r.metrics.max_drawdown_pct)}</td><td className="num">{fmt(r.metrics.sharpe_ratio)}</td><td className="num">{fmt(r.metrics.total_trades, 0)}</td>
              <td><button className="btn small danger" onClick={() => del(r.id)}>Delete</button></td>
            </tr>))}
          </tbody>
        </table></div>
      </div>

      {cmp.length > 0 && (
        <div className="panel">
          <h2 style={{ marginBottom: 12 }}>Comparison</h2>
          {cmp.some((r) => r.synthetic_data) && <div className="synthetic-banner" style={{ marginBottom: 10 }}>Includes runs on SYNTHETIC fixture data.</div>}
          {new Set(cmp.map((r) => r.execution_assumptions.account_currency)).size > 1 && <div className="note warning small" style={{ marginBottom: 10 }}>These runs use different account currencies; compare percentages, not amounts.</div>}
          <LinesChart percent lines={cmp.map((r, i) => ({
            title: `#${i + 1}`, color: COLORS[i % COLORS.length],
            data: r.equity.map(([t, v]) => [t, (v / r.metrics.initial_capital - 1) * 100] as [number, number]),
          }))} />
          <div className="legend">{cmp.map((r, i) => <span key={r.id}><i style={{ background: COLORS[i % COLORS.length] }} />#{i + 1} {r.name}</span>)}</div>
          <div className="scroll" style={{ marginTop: 12 }}><table className="t">
            <thead><tr><th>Metric</th>{cmp.map((r, i) => <th key={r.id} className="num">#{i + 1}</th>)}</tr></thead>
            <tbody>
              <tr><td>Instrument</td>{cmp.map((r) => <td key={r.id} className="num">{r.instrument.symbol}</td>)}</tr>
              <tr><td>Timeframe</td>{cmp.map((r) => <td key={r.id} className="num">{r.data.timeframe}</td>)}</tr>
              <tr><td>Range</td>{cmp.map((r) => <td key={r.id} className="num small">{r.data.first_bar?.slice(0, 10)} → {r.data.last_bar?.slice(0, 10)}</td>)}</tr>
              <tr><td>Strategy</td>{cmp.map((r) => <td key={r.id} className="num small">{r.request.strategy.name}</td>)}</tr>
              <tr><td>Parameters</td>{cmp.map((r) => <td key={r.id} className="num small mono">{JSON.stringify(r.request.strategy.parameters ?? {})}</td>)}</tr>
              <tr><td>Costs</td>{cmp.map((r) => <td key={r.id} className="num small">{r.request.execution.fee_bps} bps · {r.request.execution.commission_per_contract}/ct · {r.request.execution.slippage_value} {r.request.execution.slippage_type}</td>)}</tr>
              {CMP.map(([k, l, f]) => <tr key={k}><td>{l}</td>{cmp.map((r) => <td key={r.id} className="num">{f(r.metrics[k])}</td>)}</tr>)}
              <tr><td>Out-of-sample net</td>{cmp.map((r) => <td key={r.id} className="num">{r.validation?.oos_metrics ? fmt(r.validation.oos_metrics.net_profit) : '—'}</td>)}</tr>
            </tbody>
          </table></div>
        </div>
      )}
    </div>
  )
}
