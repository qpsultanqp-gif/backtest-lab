import { useMemo, useState } from 'react'
import { api, fmtDate, type DataMeta, type DataRequest, type Dataset, type Discovery, type Instrument } from '../api'
import { InstrumentSpec, Warnings } from './common'

const GROUPS: { id: string; label: string; test: (i: Instrument) => boolean }[] = [
  { id: 'gold', label: 'Gold', test: (i) => i.groups.includes('gold') },
  { id: 'nasdaq', label: 'Nasdaq', test: (i) => i.groups.includes('nasdaq') },
  { id: 'dollar', label: 'Dollar', test: (i) => i.groups.includes('dollar_index') },
  { id: 'fx', label: 'FX / spot gold', test: (i) => i.venue === 'fx' },
  { id: 'stocks', label: 'US stocks', test: (i) => i.venue === 'stock' },
  { id: 'usdm', label: 'Binance USDⓈ-M', test: (i) => i.venue === 'binance_usdm' },
  { id: 'coinm', label: 'Binance COIN-M', test: (i) => i.venue === 'binance_coinm' },
  { id: 'dev', label: 'Dev fixtures (synthetic)', test: (i) => i.synthetic },
]

interface Props {
  addInstrument: (sym: string) => Promise<string | null>
  instruments: Instrument[]; discovery: Discovery[]; datasets: Dataset[]
  instrument: Instrument | null; setInstrumentId: (id: string) => void
  data: DataRequest; setData: (d: DataRequest) => void
  timeframe: string; setTimeframe: (tf: string) => void; timeframes: string[]
  onRefresh: () => void; refreshing: boolean
  check: DataMeta | null; setCheck: (m: DataMeta | null) => void
}

export function MarketSection(p: Props) {
  const [group, setGroup] = useState('gold')
  const [q, setQ] = useState('')
  const [checking, setChecking] = useState(false)
  const [checkErr, setCheckErr] = useState<string | null>(null)
  const g = GROUPS.find((x) => x.id === group)!
  const list = useMemo(() => {
    const s = q.trim().toUpperCase()
    return p.instruments.filter((i) => g.test(i) && (!s || i.symbol.includes(s) || i.name.toUpperCase().includes(s)))
  }, [p.instruments, g, q])
  const inst = p.instrument
  const dsForInst = p.datasets.filter((d) => inst && d.instrument_id === inst.id)
  const canBinance = !!inst?.data_sources.includes('binance_api')
  const canTD = !!inst?.data_sources.includes('twelvedata')
  const [addSym, setAddSym] = useState('')
  const [addErr, setAddErr] = useState<string | null>(null)
  const selectedDs = dsForInst.find((d) => d.id === p.data.dataset_id)
  const isRolled = inst?.instrument_type === 'expiring_future' && selectedDs?.series_type === 'per_contract'
  const update = (patch: Partial<DataRequest>) => { p.setData({ ...p.data, ...patch }); p.setCheck(null) }
  const binanceStatus = p.discovery.filter((d) => (group === 'usdm' && d.market === 'usdm') || (group === 'coinm' && d.market === 'coinm') || (['gold', 'dollar'].includes(group)))

  const runCheck = async () => {
    setChecking(true); setCheckErr(null); p.setCheck(null)
    try {
      const r = await api.checkData({ ...p.data, timeframe: p.timeframe })
      p.setCheck(r.meta)
    } catch (e) { setCheckErr((e as Error).message) } finally { setChecking(false) }
  }

  return (
    <div className="grid2">
      <div className="stack">
        <div className="tabs">
          {GROUPS.map((x) => <button key={x.id} className={group === x.id ? 'active' : ''} onClick={() => setGroup(x.id)}>{x.label}</button>)}
        </div>
        {group === 'dollar' && (
          <div className="note small">
            <strong>“Dollar” can mean two different things.</strong> The <em>U.S. Dollar Index future</em> (DX, ICE Futures U.S.) tracks the dollar against
            a basket of six currencies. <em>Dollar-denominated pairs</em> are different: Binance USDⓈ-M contracts are quoted in USDT/USDC stablecoins, and
            COIN-M contracts have a USD face value but settle in the coin. Only DX is listed here; pick dollar-quoted pairs from the Binance tabs.
          </div>
        )}
        {group === 'gold' && (
          <div className="note small">
            COMEX gold futures (GC, MGC) need CSV data; the gold ETF GLD is under US stocks. On Binance, <code>XAU</code> perpetuals track the gold price; <code>PAXG</code>/<code>XAUT</code>{' '}
            perpetuals track gold-backed <em>tokens</em>, which can deviate from spot gold. Binance items appear only if listed in Binance's live exchangeInfo.
          </div>
        )}
        {(group === 'usdm' || group === 'coinm' || group === 'gold' || group === 'dollar') && binanceStatus.map((d) => (
          d.ok ? (d.stale ? <div key={d.market} className="note warning small">Binance {d.market.toUpperCase()} list is from cache ({fmtDate(d.fetched_at)}); refresh failed: {d.error}</div> : null)
            : <div key={d.market} className="note warning small">Binance {d.market === 'usdm' ? 'USDⓈ-M' : 'COIN-M'} contracts could not be discovered: {(d.error ?? 'unknown error').replace(/\.$/, '')}. They are not listed rather than guessed.</div>
        ))}
        {group === 'stocks' && (
          <div className="stack">
            <div className="note small">US stocks and ETFs use the free <b>Twelve Data</b> API (add the key in Settings), or your own CSV. Whole shares only; dividends and borrow fees are not modelled.</div>
            <div className="row">
              <input placeholder="Add any ticker, e.g. TSLA" value={addSym} onChange={(e) => setAddSym(e.target.value.toUpperCase())} style={{ flex: 1 }} />
              <button className="btn" disabled={!addSym} onClick={async () => { setAddErr(await p.addInstrument(addSym)); setAddSym('') }}>Add</button>
            </div>
            {addErr && <div className="note error small">{addErr}</div>}
          </div>
        )}
        <div className="row">
          <input placeholder="Search symbol…" value={q} onChange={(e) => setQ(e.target.value)} style={{ flex: 1 }} />
          <button className="btn small" onClick={p.onRefresh} disabled={p.refreshing}>{p.refreshing ? <span className="spinner" /> : 'Refresh Binance list'}</button>
        </div>
        <div className="inst-list">
          {list.length === 0 && <div className="empty small">No instruments in this group{q ? ' match your search' : ''}.</div>}
          {list.slice(0, 300).map((i) => (
            <div key={i.id} className={`inst-item${inst?.id === i.id ? ' sel' : ''}`} onClick={() => { p.setInstrumentId(i.id); p.setCheck(null) }}>
              <span className="sym">{i.symbol}</span>
              <span className="small">{i.name}<div className="muted">{i.exchange}</div></span>
              <span className="row">{i.synthetic ? <span className="badge synthetic">synthetic</span> : i.data_sources.includes('binance_api') ? <span className="badge free">free API</span> : i.data_sources.includes('twelvedata') ? <span className="badge cyan">free key</span> : <span className="badge csv">CSV</span>}</span>
            </div>
          ))}
          {list.length > 300 && <div className="muted small" style={{ padding: 8 }}>{list.length - 300} more — refine the search.</div>}
        </div>
      </div>

      <div className="stack">
        {!inst ? <div className="empty">Select an instrument.</div> : (
          <>
            <h3>{inst.symbol} <span className="muted" style={{ fontWeight: 400 }}>· {inst.name}</span></h3>
            <InstrumentSpec inst={inst} />
            <hr style={{ border: 'none', borderTop: '1px solid var(--line)', width: '100%' }} />
            <div className="grid2">
              <label className="f">Data source
                <select value={p.data.source === 'binance' || p.data.source === 'twelvedata' ? p.data.source : (p.data.dataset_id ?? '')} onChange={(e) => {
                  const v = e.target.value
                  update(v === 'binance' ? { source: 'binance', dataset_id: null } : v === 'twelvedata' ? { source: 'twelvedata', dataset_id: null } : { source: 'dataset', dataset_id: v || null })
                }}>
                  {canBinance && <option value="binance">Binance public API (free, live download)</option>}
                  {canTD && <option value="twelvedata">Twelve Data API (free key)</option>}
                  <option value="">{dsForInst.length ? '— choose an imported dataset —' : '— no imported dataset —'}</option>
                  {dsForInst.map((d) => <option key={d.id} value={d.id}>{d.synthetic ? '[SYNTHETIC] ' : ''}{d.original_filename} · {d.timeframe} · {d.first_bar.slice(0, 10)}→{d.last_bar.slice(0, 10)}</option>)}
                </select>
              </label>
              <label className="f">Timeframe <span className="hint">also the strategy timeframe</span>
                <select value={p.timeframe} onChange={(e) => { p.setTimeframe(e.target.value); p.setCheck(null) }}>
                  {p.timeframes.map((t) => <option key={t}>{t}</option>)}
                </select>
              </label>
              <label className="f">Start (UTC)<input type="date" value={p.data.start ?? ''} onChange={(e) => update({ start: e.target.value })} /></label>
              <label className="f">End (UTC, exclusive)<input type="date" value={p.data.end ?? ''} onChange={(e) => update({ end: e.target.value })} /></label>
            </div>
            {!canBinance && !canTD && dsForInst.length === 0 && (
              <div className="note warning small">No data available for {inst.symbol} yet. {inst.data_availability} Use <strong>Data import</strong> (top bar) to add a CSV.</div>
            )}
            {isRolled && (
              <div className="grid3">
                <label className="f">Roll trigger
                  <select value={p.data.roll_method} onChange={(e) => update({ roll_method: e.target.value as DataRequest['roll_method'] })}>
                    <option value="calendar">Calendar (days before expiry)</option>
                    <option value="volume">Volume crossover</option>
                  </select>
                </label>
                <label className="f">Business days before last trade
                  <input type="number" min={0} max={30} value={p.data.roll_days_before_expiry} disabled={p.data.roll_method !== 'calendar'}
                    onChange={(e) => update({ roll_days_before_expiry: Number(e.target.value) })} />
                </label>
                <label className="f">Signal-series adjustment
                  <select value={p.data.roll_adjustment} onChange={(e) => update({ roll_adjustment: e.target.value as DataRequest['roll_adjustment'] })}>
                    <option value="additive">Back-adjusted (difference)</option>
                    <option value="ratio">Back-adjusted (ratio)</option>
                    <option value="none">None (raw chain)</option>
                  </select>
                </label>
                <div className="note small" style={{ gridColumn: '1 / -1' }}>Signals use the adjusted continuous series; fills, stops and P&L use the real prices of the contract held. Open positions are rolled at the roll bar's close and pay costs on both legs.</div>
              </div>
            )}
            {selectedDs && inst.instrument_type === 'expiring_future' && selectedDs.series_type !== 'per_contract' && (
              <div className="note warning small">This dataset is a continuous series ({selectedDs.series_type.replaceAll('_', ' ')}). Rolls cannot be modelled explicitly; the report will flag this.</div>
            )}
            <div className="row">
              <button className="btn" onClick={runCheck} disabled={checking || (p.data.source === 'dataset' && !p.data.dataset_id)}>
                {checking ? <><span className="spinner" /> Checking data…</> : 'Check data coverage'}
              </button>
              <span className="muted small">Optional: loads the data and reports coverage and quality issues before you run.</span>
            </div>
            {checkErr && <div className="note error">{checkErr}</div>}
            {p.check && <CoverageBox meta={p.check} />}
          </>
        )}
      </div>
    </div>
  )
}

export function CoverageBox({ meta }: { meta: DataMeta }) {
  return (
    <div className="stack">
      {meta.synthetic && <div className="synthetic-banner">SYNTHETIC DEVELOPMENT FIXTURE — not market data.</div>}
      <table className="t kv"><tbody>
        <tr><td>Source</td><td>{meta.source_kind_label} — {meta.source_name}</td></tr>
        <tr><td>Detail</td><td className="small">{meta.source_detail}</td></tr>
        <tr><td>Coverage</td><td>{fmtDate(meta.first_bar)} → {fmtDate(meta.last_bar)} · {meta.n_bars.toLocaleString()} {meta.timeframe} bars</td></tr>
        <tr><td>Series</td><td>{meta.series_type.replaceAll('_', ' ')} · {meta.price_basis}</td></tr>
        <tr><td>Funding events</td><td>{meta.n_funding_events}{meta.funding_source ? ` (${meta.funding_source})` : ''}</td></tr>
        {meta.roll && <tr><td>Rolls</td><td>{meta.roll.events.length} roll(s): {meta.roll.events.map((e) => `${e.from_contract}→${e.to_contract}`).join(', ') || 'none in range'}</td></tr>}
      </tbody></table>
      <Warnings items={meta.warnings} title={meta.warnings.length ? 'Data quality' : undefined} />
      {meta.warnings.length === 0 && <div className="note small">No data-quality issues detected.</div>}
    </div>
  )
}
