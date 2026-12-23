import { useState } from 'react'
import { api, fmtDate, type Dataset, type Instrument } from '../api'
import { Warnings } from './common'

const TZS: [string, string][] = [['UTC', 'UTC'], ['MT5_SERVER_NY+7', 'MT4/MT5 broker server time (UTC+2 winter / +3 summer)'], ['America/New_York', 'America/New_York'], ['America/Chicago', 'America/Chicago'], ['Europe/London', 'Europe/London'], ['Europe/Athens', 'Europe/Athens (EET)'], ['Etc/GMT+5', 'EST without daylight saving (HistData files)'], ['Asia/Singapore', 'Asia/Singapore'], ['Asia/Tokyo', 'Asia/Tokyo']]

export function DataPage({ instruments, datasets, reload, timeframes }: { instruments: Instrument[]; datasets: Dataset[]; reload: () => void; timeframes: string[] }) {
  const importable = instruments.filter((i) => !i.synthetic && (i.venue === 'cme' || i.venue === 'ice' || i.groups.includes('gold') || i.groups.includes('dollar_index')))
  const [iid, setIid] = useState(importable[0]?.id ?? '')
  const [other, setOther] = useState('')
  const [series, setSeries] = useState('per_contract')
  const [tsIs, setTsIs] = useState('open')
  const [tz, setTz] = useState('UTC')
  const [tf, setTf] = useState('')
  const [desc, setDesc] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [ffile, setFfile] = useState<File | null>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [last, setLast] = useState<Dataset | null>(null)
  const targetId = other.trim() || iid
  const target = instruments.find((i) => i.id === targetId)
  const expiring = target?.instrument_type === 'expiring_future'

  const submit = async () => {
    if (!file || !targetId) return
    setBusy(true); setErr(null); setLast(null)
    const fd = new FormData()
    fd.append('file', file)
    fd.append('instrument_id', targetId)
    fd.append('series_type', expiring ? series : 'single')
    fd.append('timestamp_is', tsIs)
    fd.append('source_timezone', tz)
    fd.append('timeframe', tf)
    fd.append('source_description', desc)
    if (ffile) fd.append('funding_file', ffile)
    try { setLast(await api.uploadDataset(fd)); reload() } catch (e) { setErr((e as Error).message) } finally { setBusy(false) }
  }
  const del = async (id: string) => {
    if (!confirm('Delete this imported dataset? Runs already saved keep their results.')) return
    try { await api.deleteDataset(id); reload() } catch (e) { setErr((e as Error).message) }
  }

  return (
    <div className="stack">
      <div className="panel">
        <h2 style={{ marginBottom: 12 }}>Import historical data (CSV)</h2>
        <div className="grid2">
          <div className="stack">
            <label className="f">Instrument
              <select value={iid} onChange={(e) => { setIid(e.target.value); setOther('') }}>
                {importable.map((i) => <option key={i.id} value={i.id}>{i.symbol} — {i.name} ({i.exchange})</option>)}
              </select>
            </label>
            <label className="f">…or another instrument id <span className="hint">e.g. BINANCE_USDM:BTCUSDT (must exist in the instrument list)</span>
              <input value={other} onChange={(e) => setOther(e.target.value)} placeholder="optional" />
            </label>
            {expiring && (
              <label className="f">What does the file contain?
                <select value={series} onChange={(e) => setSeries(e.target.value)}>
                  <option value="per_contract">Individual contracts (has a 'contract' column) — enables explicit rolls</option>
                  <option value="continuous_back_adjusted">Continuous, back-adjusted</option>
                  <option value="continuous_unadjusted">Continuous, unadjusted front-month chain</option>
                  <option value="continuous_unknown">Continuous, adjustment unknown</option>
                </select>
              </label>
            )}
            <div className="grid2">
              <label className="f">Timestamp marks the bar's
                <select value={tsIs} onChange={(e) => setTsIs(e.target.value)}><option value="open">open</option><option value="close">close</option></select>
              </label>
              <label className="f">Time zone of naive timestamps
                <select value={tz} onChange={(e) => setTz(e.target.value)}>{TZS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
              </label>
              <label className="f">Bar timeframe
                <select value={tf} onChange={(e) => setTf(e.target.value)}><option value="">Detect automatically</option>{timeframes.map((t) => <option key={t}>{t}</option>)}</select>
              </label>
            </div>
            <label className="f">Source description <span className="hint">vendor, product, licence — stored with every run</span>
              <input value={desc} onChange={(e) => setDesc(e.target.value)} placeholder="e.g. Vendor X, GC 1-minute, per contract, exported 2026-12-01" />
            </label>
            <label className="f">Bars CSV<input type="file" accept=".csv,text/csv" onChange={(e) => setFile(e.target.files?.[0] ?? null)} /></label>
            {target?.has_funding && <label className="f">Funding-rate CSV (optional, perpetuals)<input type="file" accept=".csv,text/csv" onChange={(e) => setFfile(e.target.files?.[0] ?? null)} /></label>}
            <div className="row"><button className="btn primary" onClick={submit} disabled={!file || !targetId || busy}>{busy ? <><span className="spinner" /> Importing…</> : 'Import'}</button></div>
            {err && <div className="note error">{err}</div>}
            {last && <div className="note">Imported <strong>{last.original_filename}</strong> for {last.instrument_id}: {last.rows.toLocaleString()} rows, {last.timeframe}, {fmtDate(last.first_bar)} → {fmtDate(last.last_bar)}{last.contracts.length ? `, contracts ${last.contracts.join(', ')}` : ''}.</div>}
            {last && <Warnings items={last.warnings} title="Import notes" />}
          </div>
          <div className="small">
            <h4 style={{ marginBottom: 6 }}>CSV format</h4>
            <pre className="mono small" style={{ background: '#f6f8fb', padding: 10, borderRadius: 8, overflow: 'auto' }}>{`timestamp,open,high,low,close,volume,contract,expiry
2025-10-01 14:00,3868.5,3871.2,3860.1,3866.0,1520,GCZ2025,2025-12-26
2025-10-01 14:00,3893.0,3895.4,3885.2,3890.7,210,GCG2026,`}</pre>
            <ul style={{ paddingLeft: 18 }}>
              <li>Required: a timestamp column (<code>timestamp</code>, <code>time</code>, <code>datetime</code>, <code>date</code> [+ <code>time</code>], or Unix seconds/ms) and <code>open, high, low, close</code>. Optional: <code>volume</code>.</li>
              <li>Per-contract files: add <code>contract</code> (e.g. <code>GCZ2025</code>, <code>NQH26</code>). Supply <code>expiry</code> (last trade date) if you have it; otherwise it is estimated from the exchange rule without holidays.</li>
              <li>Include overlapping data for consecutive contracts around each roll so the roll gap can be measured.</li>
              <li>Funding CSV: <code>time, rate</code> (e.g. 0.0001 = 0.01%), optional <code>mark_price</code>.</li>
              <li>Only import data you are licensed to use. The example numbers above are illustrative of the format, not real prices.</li>
            </ul>
          </div>
        </div>
      </div>

      <div className="panel">
        <h2 style={{ marginBottom: 12 }}>Datasets</h2>
        {datasets.length === 0 ? <div className="empty">No datasets yet.</div> : (
          <div className="scroll"><table className="t">
            <thead><tr><th>File</th><th>Instrument</th><th>Type</th><th>TF</th><th>Range</th><th className="num">Rows</th><th>Source</th><th></th></tr></thead>
            <tbody>{datasets.map((d) => (
              <tr key={d.id}>
                <td>{d.original_filename}<div className="muted small mono">{d.id}</div></td><td>{d.instrument_id}</td>
                <td className="small">{d.series_type.replaceAll('_', ' ')}{d.contracts.length ? ` (${d.contracts.length} contracts)` : ''}</td><td>{d.timeframe}</td>
                <td className="small">{d.first_bar.slice(0, 10)} → {d.last_bar.slice(0, 10)}</td><td className="num">{d.rows.toLocaleString()}</td>
                <td className="small">{d.synthetic ? <span className="badge synthetic">SYNTHETIC fixture</span> : <span className="badge csv">User CSV</span>} {d.source_description}</td>
                <td>{!d.synthetic && <button className="btn small danger" onClick={() => del(d.id)}>Delete</button>}</td>
              </tr>))}
            </tbody>
          </table></div>
        )}
      </div>
    </div>
  )
}
