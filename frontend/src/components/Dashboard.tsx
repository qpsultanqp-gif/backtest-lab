import { useEffect, useState } from 'react'
import { api, fmt, fmtPct, sign, timeAgo, type LiveResp, type NewsResp, type RunSummary, type UserSettings } from '../api'
import { Icon } from './icons'

function priceFmt(v?: number | null) {
  if (typeof v !== 'number') return '—'
  return v.toLocaleString(undefined, { maximumFractionDigits: v >= 1000 ? 2 : v >= 1 ? 3 : 6 })
}

function Ticks({ data, empty }: { data: LiveResp | null; empty: React.ReactNode }) {
  if (!data) return <div className="empty"><span className="spinner" /></div>
  if (!data.ok) return <div className="note warning small">{data.error}{data.needs_key ? <> {empty}</> : null}</div>
  return (
    <div className="tick-grid">
      {data.items.map((t) => (
        <div key={t.symbol} className={`tick ${typeof t.change_pct === 'number' ? (t.change_pct >= 0 ? 'up' : 'down') : ''}`}>
          <div className="s"><span>{t.symbol}</span>{t.market_open === false && <span className="muted">closed</span>}</div>
          {t.missing ? <div className="muted small" style={{ marginTop: 6 }}>Not listed / no data</div> : <>
            <div className="p">{priceFmt(t.price)}</div>
            <div className={`c ${sign(t.change_pct)}`}>{typeof t.change_pct === 'number' ? `${t.change_pct >= 0 ? '▲' : '▼'} ${fmt(Math.abs(t.change_pct))}%` : '—'}
              {t.name && <span className="muted" style={{ fontWeight: 400 }}> · {t.name.slice(0, 18)}</span>}</div>
          </>}
        </div>
      ))}
    </div>
  )
}

const SESSIONS = [
  { name: 'New York (NYSE/Nasdaq)', tz: 'America/New_York', open: [9, 30], close: [16, 0], days: [1, 2, 3, 4, 5] },
  { name: 'CME Globex', tz: 'America/New_York', globex: true },
  { name: 'London (LSE)', tz: 'Europe/London', open: [8, 0], close: [16, 30], days: [1, 2, 3, 4, 5] },
  { name: 'Tokyo (TSE)', tz: 'Asia/Tokyo', open: [9, 0], close: [15, 30], days: [1, 2, 3, 4, 5] },
  { name: 'Crypto (Binance)', tz: 'UTC', always: true },
] as const

function sessionState(s: (typeof SESSIONS)[number], now: Date) {
  const parts = new Intl.DateTimeFormat('en-US', { timeZone: s.tz, weekday: 'short', hour: '2-digit', minute: '2-digit', hour12: false }).formatToParts(now)
  const get = (t: string) => parts.find((p) => p.type === t)?.value ?? ''
  const wd = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'].indexOf(get('weekday'))
  const mins = (Number(get('hour')) % 24) * 60 + Number(get('minute'))
  const local = `${get('hour')}:${get('minute')}`
  if ('always' in s) return { open: true, local }
  if ('globex' in s) {
    const closed = wd === 6 || (wd === 5 && mins >= 17 * 60) || (wd === 0 && mins < 18 * 60) || (mins >= 17 * 60 && mins < 18 * 60)
    return { open: !closed, local }
  }
  const o = s.open[0] * 60 + s.open[1], c = s.close[0] * 60 + s.close[1]
  return { open: (s.days as readonly number[]).includes(wd) && mins >= o && mins < c, local }
}

export function Dashboard({ go, settings }: { go: (p: string) => void; settings: UserSettings | null }) {
  const [crypto, setCrypto] = useState<LiveResp | null>(null)
  const [stocks, setStocks] = useState<LiveResp | null>(null)
  const [news, setNews] = useState<NewsResp | null>(null)
  const [runs, setRuns] = useState<RunSummary[]>([])
  const [now, setNow] = useState(new Date())
  const [filter, setFilter] = useState<'all' | 'official' | 'market'>('all')

  useEffect(() => {
    const c = () => api.crypto().then(setCrypto).catch((e) => setCrypto({ ok: false, items: [], error: e.message }))
    const s = () => api.stocks().then(setStocks).catch((e) => setStocks({ ok: false, items: [], error: e.message }))
    const n = () => api.news().then(setNews).catch(() => {})
    const r = () => api.runs().then(setRuns).catch(() => {})
    c(); s(); n(); r()
    const t1 = setInterval(c, 10000), t2 = setInterval(s, 60000), t3 = setInterval(n, 180000), t4 = setInterval(() => setNow(new Date()), 15000), t5 = setInterval(r, 20000)
    return () => { clearInterval(t1); clearInterval(t2); clearInterval(t3); clearInterval(t4); clearInterval(t5) }
  }, [settings])

  const last = runs[0]
  const items = (news?.items ?? []).filter((x) => filter === 'all' || x.kind === filter)
  const keyPill = (ok: boolean | undefined, label: string) => <span className="pill"><span className={`dot ${ok ? 'on' : 'warn'}`} />{label}</span>

  return (
    <div>
      <div className="hero">
        <div className="glow" />
        <h4 style={{ color: '#a5f3fc' }}>Strategy research workstation</h4>
        <h1 style={{ marginTop: 6 }}>Design, test and understand trading strategies <span className="grad-text">before</span> risking anything.</h1>
        <p>Describe a strategy in plain English, test it on gold, Nasdaq, dollar-index futures, Binance perpetuals or US stocks with realistic costs, and study a transparent report.</p>
        <div className="row">
          <button className="btn primary big" onClick={() => go('backtest')}><Icon.backtest /> New backtest</button>
          <button className="btn big" onClick={() => go('library')}><Icon.library /> Strategy examples</button>
        </div>
        <div className="mark">BUILT BY SA 94</div>
      </div>

      <div className="kpis">
        <div className="card"><div className="k">Saved runs</div><div className="v">{runs.length}</div></div>
        <div className="card"><div className="k">Last run</div><div className={`v ${sign(last?.metrics?.total_return_pct)}`} style={{ fontSize: 17 }}>{last ? `${fmtPct(last.metrics.total_return_pct)} · ${last.symbol}` : '—'}</div></div>
        <div className="card"><div className="k">Data connections</div><div className="row" style={{ marginTop: 8, gap: 6 }}>
          {keyPill(crypto?.ok, 'Binance')}{keyPill(settings?.twelvedata_api_key.set || settings?.finnhub_api_key.set, 'Stock quotes')}{keyPill(settings?.twelvedata_api_key.set, 'Stock history')}{keyPill(settings?.finnhub_api_key.set, 'News')}</div></div>
        <div className="card"><div className="k">AI assistant</div><div className="row" style={{ marginTop: 8 }}>
          {settings?.anthropic_api_key.set ? <span className="pill"><span className="dot on" />Enabled</span> : <button className="btn small" onClick={() => go('settings')}><Icon.spark /> Enable in Settings</button>}</div></div>
      </div>

      <div className="grid2">
        <div className="stack">
          <div className="panel">
            <div className="panel-head"><h2 className="grow">Crypto & Binance futures <span className="badge free">live</span></h2>
              <span className="muted small">{crypto?.fetched_at ? `updated ${timeAgo(crypto.fetched_at)} · every 10 s` : ''}</span></div>
            <Ticks data={crypto} empty={null} />
            {crypto?.source && <div className="muted small" style={{ marginTop: 8 }}>Source: {crypto.source}</div>}
          </div>
          <div className="panel">
            <div className="panel-head"><h2 className="grow">US stocks & ETFs</h2>
              <span className="muted small">{stocks?.fetched_at ? `updated ${timeAgo(stocks.fetched_at)}` : ''}</span></div>
            <Ticks data={stocks} empty={<button className="link" onClick={() => go('settings')}>Open Settings →</button>} />
            {stocks?.source && <div className="muted small" style={{ marginTop: 8 }}>Source: {stocks.source} · free plans can be delayed or limited; check the provider's terms.</div>}
          </div>
          <div className="panel">
            <div className="panel-head"><h2 className="grow">Market sessions</h2><span className="muted small">regular hours, holidays not shown</span></div>
            <div className="sessions">
              {SESSIONS.map((s) => {
                const st = sessionState(s, now)
                return <div key={s.name} className="session"><b>{s.name}</b><span className="row" style={{ gap: 6 }}><span className={`dot ${st.open ? 'on' : 'off'}`} />{st.open ? 'Open' : 'Closed'} · {st.local}</span></div>
              })}
            </div>
          </div>
        </div>

        <div className="panel">
          <div className="panel-head"><h2 className="grow">Economic & market news</h2>
            <div className="tabs" style={{ margin: 0 }}>
              {(['all', 'official', 'market'] as const).map((f) => <button key={f} className={filter === f ? 'active' : ''} onClick={() => setFilter(f)}>{f === 'all' ? 'All' : f === 'official' ? 'Central banks & stats' : 'Markets'}</button>)}
            </div>
          </div>
          {!news && <div className="empty"><span className="spinner" /> Loading news…</div>}
          {news && items.length === 0 && <div className="empty">No headlines from the selected sources right now.</div>}
          <div className="news" style={{ maxHeight: 760, overflow: 'auto' }}>
            {items.map((n, i) => (
              <div key={i} className="news-item">
                <a href={n.url} target="_blank" rel="noreferrer">{n.title}</a>
                <span />
                {n.summary && <div className="sum">{n.summary}</div>}
                <div className="meta"><span className={`badge ${n.kind === 'official' ? 'cyan' : 'csv'}`}>{n.source}</span>{n.time && <span>{timeAgo(n.time)}</span>}</div>
              </div>
            ))}
          </div>
          {news && (
            <details style={{ marginTop: 10 }}><summary>Source status</summary>
              <ul className="small">{news.sources.map((s) => <li key={s.source}><span className={`dot ${s.ok ? 'on' : s.needs_key ? 'warn' : 'off'}`} /> {s.source}: {s.ok ? `${s.count} items` : s.error}</li>)}</ul>
              <div className="muted small">Headlines link to the original publisher. News is information, not a trading signal.</div>
            </details>
          )}
        </div>
      </div>
    </div>
  )
}
