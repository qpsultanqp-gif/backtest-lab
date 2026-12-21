import { useEffect, useState } from 'react'
import { api, type Example, type UserSettings } from '../api'
import { Icon } from './icons'

export function Library({ onUse }: { onUse: (e: Example) => void }) {
  const [data, setData] = useState<Awaited<ReturnType<typeof api.examples>> | null>(null)
  const [cat, setCat] = useState('All')
  useEffect(() => { api.examples().then(setData).catch(() => {}) }, [])
  if (!data) return <div className="empty"><span className="spinner" /></div>
  const cats = ['All', ...Array.from(new Set(data.examples.map((e) => e.category)))]
  const list = data.examples.filter((e) => cat === 'All' || e.category === cat)
  return (
    <div className="stack">
      <div className="panel">
        <div className="panel-head"><h2 className="grow">How to write a strategy</h2><span className="badge cyan">plain English → exact rules</span></div>
        <div className="grid2">
          <div className="stack">
            <h4>Structure</h4>
            <ol style={{ margin: 0, paddingLeft: 20 }}>{data.guide.structure.map((s, i) => <li key={i} style={{ marginBottom: 6 }}>{s}</li>)}</ol>
            <h4 style={{ marginTop: 6 }}>Tips</h4>
            <ul style={{ margin: 0, paddingLeft: 20 }} className="small">{data.guide.tips.map((s, i) => <li key={i} style={{ marginBottom: 4 }}>{s}</li>)}</ul>
          </div>
          <div>
            <h4 style={{ marginBottom: 8 }}>Vocabulary you can use</h4>
            <table className="t vocab"><tbody>{data.guide.vocabulary.map(([k, v]) => <tr key={k}><td>{k}</td><td className="mono small">{v}</td></tr>)}</tbody></table>
          </div>
        </div>
      </div>
      <div className="row" style={{ justifyContent: 'space-between' }}>
        <div className="tabs" style={{ margin: 0 }}>{cats.map((c) => <button key={c} className={cat === c ? 'active' : ''} onClick={() => setCat(c)}>{c}</button>)}</div>
        <span className="muted small">Examples teach the rule language. They are not recommendations and are not expected to be profitable.</span>
      </div>
      <div className="ex-grid">
        {list.map((e) => (
          <div key={e.id} className="ex-card">
            <div className="row" style={{ justifyContent: 'space-between' }}>
              <h3>{e.title}</h3><span className={`badge ${e.level === 'Beginner' ? 'free' : e.level === 'Advanced' ? 'synthetic' : 'csv'}`}>{e.level}</span>
            </div>
            <div className="row" style={{ gap: 6 }}><span className="badge">{e.category}</span><span className="badge">{e.timeframe}</span><span className="badge">{e.markets}</span></div>
            <div className="txt">{e.text}</div>
            <div className="small muted">{e.explain}</div>
            {e.tested && <div className="small" style={{ color: 'var(--warn, #f5a623)' }}><b>Tested:</b> {e.tested}</div>}
            <div className="row"><button className="btn primary" onClick={() => onUse(e)}><Icon.backtest /> Use this strategy</button>
              <button className="btn ghost small" onClick={() => navigator.clipboard?.writeText(e.text)}>Copy text</button></div>
          </div>
        ))}
      </div>
    </div>
  )
}

const KEYS: { field: 'twelvedata_api_key' | 'finnhub_api_key' | 'anthropic_api_key'; label: string; what: string; url: string }[] = [
  { field: 'twelvedata_api_key', label: 'Twelve Data', what: 'US stock & ETF quotes and history for backtests (free plan: 8 requests/min, 800/day).', url: 'https://twelvedata.com/register' },
  { field: 'finnhub_api_key', label: 'Finnhub', what: 'Faster live stock quotes and live market headlines (free plan ~60 requests/min).', url: 'https://finnhub.io/register' },
  { field: 'anthropic_api_key', label: 'Anthropic (Claude)', what: 'AI strategy assistant and AI review of results. Usage is billed by Anthropic to your account.', url: 'https://console.anthropic.com/' },
]

export function SettingsPage({ settings, onSaved }: { settings: UserSettings | null; onSaved: (s: UserSettings) => void }) {
  const [keys, setKeys] = useState<Record<string, string>>({})
  const [stocks, setStocks] = useState('')
  const [crypto, setCrypto] = useState('')
  const [model, setModel] = useState('')
  const [feeds, setFeeds] = useState<{ name: string; url: string; region?: string }[]>([])
  const [msg, setMsg] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => {
    if (!settings) return
    setStocks(settings.watchlist_stocks.join(', ')); setCrypto(settings.watchlist_crypto.join(', '))
    setModel(settings.anthropic_model); setFeeds(settings.news_feeds)
  }, [settings])
  if (!settings) return <div className="empty"><span className="spinner" /></div>
  const save = async (patch: Record<string, unknown>) => {
    setMsg(null); setErr(null)
    try { const s = await api.saveSettings(patch); onSaved(s); setKeys({}); setMsg('Saved.') } catch (e) { setErr((e as Error).message) }
  }
  const split = (s: string) => s.split(',').map((x) => x.trim().toUpperCase()).filter(Boolean)
  return (
    <div className="stack">
      <div className="panel">
        <div className="panel-head"><h2 className="grow">Data & AI connections</h2><span className="muted small">Keys are stored only on this computer and never shown again in full.</span></div>
        <div className="grid3">
          {KEYS.map((k) => {
            const st = settings[k.field]
            return (
              <div key={k.field} className="card stack" style={{ gap: 8 }}>
                <div className="row" style={{ justifyContent: 'space-between' }}><b>{k.label}</b>
                  <span className="pill"><span className={`dot ${st.set ? 'on' : 'warn'}`} />{st.set ? `connected ${st.hint}` : 'not set'}</span></div>
                <div className="small muted">{k.what}</div>
                <a className="small" href={k.url} target="_blank" rel="noreferrer">Get a key →</a>
                <div className="key-row">
                  <input type="password" autoComplete="off" placeholder={st.set ? 'Enter a new key to replace' : 'Paste API key'} value={keys[k.field] ?? ''}
                    onChange={(e) => setKeys({ ...keys, [k.field]: e.target.value })} disabled={st.from_env} />
                  <button className="btn primary small" disabled={!keys[k.field] || st.from_env} onClick={() => save({ [k.field]: keys[k.field] })}>Save</button>
                </div>
                {st.set && !st.from_env && <button className="btn small danger" onClick={() => save({ [k.field]: '' })}>Remove key</button>}
                {st.from_env && <div className="small muted">Set by an environment variable.</div>}
              </div>
            )
          })}
        </div>
        <div className="grid2" style={{ marginTop: 14 }}>
          <label className="f">Claude model for the AI assistant<input value={model} onChange={(e) => setModel(e.target.value)} /></label>
          <div className="row" style={{ alignItems: 'end' }}><button className="btn" onClick={() => save({ anthropic_model: model })}>Save model</button></div>
        </div>
        {msg && <div className="small pos" style={{ marginTop: 8 }}>{msg}</div>}
        {err && <div className="note error" style={{ marginTop: 8 }}>{err}</div>}
      </div>

      <div className="panel">
        <div className="panel-head"><h2 className="grow">Watchlists</h2></div>
        <div className="grid2">
          <label className="f">US stocks & ETFs (comma-separated) <span className="hint">also listed under Stocks when you set up a backtest</span>
            <input value={stocks} onChange={(e) => setStocks(e.target.value)} /></label>
          <label className="f">Binance USDⓈ-M futures symbols<input value={crypto} onChange={(e) => setCrypto(e.target.value)} /></label>
        </div>
        <div className="row" style={{ marginTop: 10 }}><button className="btn primary" onClick={() => save({ watchlist_stocks: split(stocks), watchlist_crypto: split(crypto) })}>Save watchlists</button></div>
      </div>

      <div className="panel">
        <div className="panel-head"><h2 className="grow">News sources</h2><span className="muted small">RSS/Atom feeds over https</span></div>
        <table className="t"><tbody>
          {feeds.map((f, i) => (
            <tr key={i}><td style={{ width: '30%' }}><input value={f.name} onChange={(e) => setFeeds(feeds.map((x, j) => j === i ? { ...x, name: e.target.value } : x))} style={{ width: '100%' }} /></td>
              <td><input value={f.url} onChange={(e) => setFeeds(feeds.map((x, j) => j === i ? { ...x, url: e.target.value } : x))} style={{ width: '100%' }} /></td>
              <td style={{ width: 90 }}><button className="btn small danger" onClick={() => setFeeds(feeds.filter((_, j) => j !== i))}>Remove</button></td></tr>
          ))}
        </tbody></table>
        <div className="row" style={{ marginTop: 10 }}>
          <button className="btn" onClick={() => setFeeds([...feeds, { name: 'New feed', url: 'https://' }])}>Add feed</button>
          <button className="btn primary" onClick={() => save({ news_feeds: feeds.filter((f) => f.url.startsWith('https://')) })}>Save news sources</button>
        </div>
      </div>
    </div>
  )
}

export function About() {
  const [a, setA] = useState<{ version: string } | null>(null)
  useEffect(() => { api.about().then(setA).catch(() => {}) }, [])
  return (
    <div className="stack">
      <div className="hero">
        <div className="glow" />
        <div className="row" style={{ gap: 16 }}>
          <div className="logo-mark" style={{ width: 64, height: 64, fontSize: 20, borderRadius: 18 }}>SA94</div>
          <div><h1>Backtest Lab</h1><div className="muted">Version {a?.version ?? '…'} · Built by <b style={{ color: '#fff' }}>SA 94</b></div></div>
        </div>
        <p style={{ marginTop: 16 }}>A desktop research workstation for testing rule-based strategies on futures, Binance perpetuals and US stocks, with transparent costs, no look-ahead, and honest reporting.</p>
      </div>
      <div className="grid2">
        <div className="panel"><h3 style={{ marginBottom: 8 }}>What it does</h3>
          <ul className="small" style={{ paddingLeft: 18, margin: 0 }}>
            <li>Plain-English strategies → validated rules (built-in parser or optional AI assistant)</li>
            <li>Realistic execution: next-bar fills, stops/targets/gaps, fees, slippage, spread, funding, futures rolls</li>
            <li>Full metrics, equity & drawdown charts, trade ledger, insights, train/test & walk-forward</li>
            <li>Live dashboard: crypto & stock quotes, central-bank and statistics news</li>
          </ul></div>
        <div className="panel"><h3 style={{ marginBottom: 8 }}>Important</h3>
          <div className="small">Backtests are hypothetical. Results depend on data quality and on fill and cost assumptions, and past performance does not predict future results.
            Nothing in this app is investment advice, and it never places orders. Market data and news belong to their providers; follow each provider's terms.</div></div>
      </div>
    </div>
  )
}
