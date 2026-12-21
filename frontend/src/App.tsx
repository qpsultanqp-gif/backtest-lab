import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api, type DataMeta, type DataRequest, type Dataset, type Discovery, type Example, type Execution, type Instrument, type Job, type Run, type Strategy, type UserSettings, type Validation } from './api'
import { Dashboard } from './components/Dashboard'
import { DataPage } from './components/DataPage'
import { Icon } from './components/icons'
import { About, Library, SettingsPage } from './components/LibrarySettingsAbout'
import { MarketSection } from './components/MarketSection'
import { Results } from './components/Results'
import { RunsPage } from './components/RunsPage'
import { defaultExecution, ExecutionSection, RiskSection, ValidationSection, ZoneSection } from './components/SettingsSections'
import { defaultSizing, StrategySection } from './components/StrategySection'

type Page = 'dashboard' | 'backtest' | 'results' | 'library' | 'runs' | 'data' | 'settings' | 'about'

const PAGES: { id: Page; label: string; icon: () => React.ReactElement; sub: string }[] = [
  { id: 'dashboard', label: 'Dashboard', icon: Icon.dashboard, sub: 'Live markets, sessions and economic news' },
  { id: 'backtest', label: 'New backtest', icon: Icon.backtest, sub: 'Market → strategy → costs → validation → run' },
  { id: 'results', label: 'Results', icon: Icon.results, sub: 'Charts, metrics, insights and trade ledger' },
  { id: 'library', label: 'Strategy library', icon: Icon.library, sub: 'How to write strategies, with ready-made examples' },
  { id: 'runs', label: 'Runs & compare', icon: Icon.runs, sub: 'Saved runs side by side' },
  { id: 'data', label: 'Data import', icon: Icon.data, sub: 'Bring your own CSV history' },
  { id: 'settings', label: 'Settings', icon: Icon.settings, sub: 'API keys, watchlists and news sources' },
  { id: 'about', label: 'About', icon: Icon.about, sub: 'Backtest Lab · built by SA 94' },
]

const today = new Date()
const iso = (d: Date) => d.toISOString().slice(0, 10)
const yearAgo = new Date(today.getTime() - 365 * 86400000)

function Step({ n, title, done, children, right }: { n: number; title: string; done?: boolean; children: React.ReactNode; right?: React.ReactNode }) {
  return (
    <section className="panel">
      <div className="panel-head"><div className={`step${done ? ' done' : ''}`}>{done ? '✓' : n}</div><h2 className="grow">{title}</h2>{right}</div>
      {children}
    </section>
  )
}

export default function App() {
  const [page, setPage] = useState<Page>('dashboard')
  const [userSettings, setUserSettings] = useState<UserSettings | null>(null)
  const [inject, setInject] = useState<{ text: string; name: string; timeframe: string; nonce: number; strategy?: Strategy } | null>(null)
  const [clock, setClock] = useState(new Date())
  const [instruments, setInstruments] = useState<Instrument[]>([])
  const [discovery, setDiscovery] = useState<Discovery[]>([])
  const [datasets, setDatasets] = useState<Dataset[]>([])
  const [timeframes, setTimeframes] = useState<string[]>(['1h'])
  const [bootErr, setBootErr] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [refreshing, setRefreshing] = useState(false)

  const [instrumentId, setInstrumentId] = useState<string>('')
  const [data, setData] = useState<DataRequest>({ instrument_id: '', source: 'dataset', dataset_id: null, timeframe: '1h', start: iso(yearAgo), end: iso(today), roll_method: 'calendar', roll_days_before_expiry: 5, roll_adjustment: 'additive' })
  const [timeframe, setTimeframe] = useState('1h')
  const [check, setCheck] = useState<DataMeta | null>(null)
  const [strategy, setStrategyState] = useState<Strategy | null>(null)
  const [readable, setReadable] = useState<Record<string, string> | null>(null)
  const [confirmed, setConfirmed] = useState(false)
  const [riskErr, setRiskErr] = useState<string | null>(null)
  const [exec, setExec] = useState<Execution>(defaultExecution(null))
  const [validation, setValidation] = useState<Validation>({ mode: 'none', train_fraction: 0.7, folds: 4, anchored: false, grid: {}, objective: 'sharpe_ratio', min_trades: 5 })
  const [runName, setRunName] = useState('')
  const [job, setJob] = useState<Job | null>(null)
  const [runErr, setRunErr] = useState<string | null>(null)
  const [run, setRun] = useState<Run | null>(null)
  const poll = useRef<number | null>(null)

  const instrument = useMemo(() => instruments.find((i) => i.id === instrumentId) ?? null, [instruments, instrumentId])

  const loadAll = useCallback(async (refresh = false) => {
    try {
      const [h, ins, ds] = await Promise.all([api.health(), api.instruments(refresh), api.datasets()])
      setTimeframes(h.timeframes); setInstruments(ins.instruments); setDiscovery(ins.discovery); setDatasets(ds); setBootErr(null)
      return { ins: ins.instruments, ds }
    } catch (e) { setBootErr((e as Error).message); return null } finally { setLoading(false) }
  }, [])

  useEffect(() => {
    api.settings().then(setUserSettings).catch(() => {})
    const t = setInterval(() => setClock(new Date()), 30000)
    return () => clearInterval(t)
  }, [])

  const addInstrument = async (sym: string): Promise<string | null> => {
    try {
      const inst = await api.instrument(`STOCK:${sym.trim().toUpperCase()}`)
      setInstruments((l) => (l.some((i) => i.id === inst.id) ? l : [...l, inst]))
      selectInstrument(inst.id, [...instruments.filter((i) => i.id !== inst.id), inst])
      return null
    } catch (e) { return (e as Error).message }
  }

  const useExample = (e: Example) => {
    setTimeframe(e.timeframe)
    setInject({ text: e.text, name: e.title, timeframe: e.timeframe, nonce: Date.now(), strategy: e.strategy })
    setPage('backtest'); window.scrollTo(0, 0)
  }

  useEffect(() => {
    loadAll().then((r) => {
      if (!r) return
      const first = r.ins.find((i) => i.id === 'CME:GC') ?? r.ins[0]
      if (first) selectInstrument(first.id, r.ins, r.ds)
    })
    return () => { if (poll.current) window.clearInterval(poll.current) }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const selectInstrument = (id: string, list = instruments, ds = datasets) => {
    const inst = list.find((i) => i.id === id)
    setInstrumentId(id)
    setCheck(null)
    const own = ds.filter((d) => d.instrument_id === id)
    const binance = inst?.data_sources.includes('binance_api')
    const dsPick = own[0]
    const td = inst?.data_sources.includes('twelvedata')
    const patch: Partial<DataRequest> = { instrument_id: id, source: binance ? 'binance' : td && !dsPick ? 'twelvedata' : 'dataset', dataset_id: binance || (td && !dsPick) ? null : dsPick?.id ?? null }
    if (inst?.synthetic && dsPick) { patch.start = dsPick.first_bar.slice(0, 10); patch.end = '2025-01-01' }
    setData((d) => ({ ...d, ...patch }))
    setExec(defaultExecution(inst ?? null))
    // position size chosen by default follows the newly selected market (explicit sizes are kept)
    const prev = list.find((i) => i.id === instrumentId) ?? null
    if (strategy && strategy.mode !== 'zone_recovery' && inst) {
      const a = defaultSizing(prev), b = defaultSizing(inst), cur = strategy.sizing ?? {}
      if (cur.type === a.type && Number(cur.value) === a.value && (a.type !== b.type || a.value !== b.value)) {
        api.validate({ ...strategy, sizing: { ...cur, ...b } }).then((v) => { if (v.ok) { setStrategy(v.strategy!, v.readable); setConfirmed(false) } })
      }
    }
  }

  const setStrategy = (s: Strategy | null, r?: Record<string, string> | null) => { setStrategyState(s); setReadable(r ?? null) }
  const changeTimeframe = async (tf: string) => {
    setTimeframe(tf)
    if (strategy && strategy.timeframe !== tf) {
      const v = await api.validate({ ...strategy, timeframe: tf })
      if (v.ok) { setStrategy(v.strategy!, v.readable); setConfirmed(false) }
    }
  }
  const changeRisk = async (s: Strategy) => {
    setRiskErr(null)
    const v = await api.validate(s)
    if (v.ok) { setStrategy(v.strategy!, v.readable); setConfirmed(false) } else setRiskErr(v.errors?.join('; ') ?? 'invalid')
  }

  const startRun = async () => {
    if (!strategy) return
    setRunErr(null); setJob(null)
    try {
      const { job_id } = await api.startRun({ name: runName, data: { ...data, timeframe }, strategy: { ...strategy, timeframe }, execution: exec, validation })
      setJob({ id: job_id, status: 'running', progress: 0, message: 'Queued' })
      poll.current = window.setInterval(async () => {
        try {
          const j = await api.job(job_id)
          setJob(j)
          if (j.status !== 'running') {
            window.clearInterval(poll.current!); poll.current = null
            if (j.status === 'done' && j.run_id) { setRun(await api.run(j.run_id)); setPage('results'); window.scrollTo(0, 0) }
            else setRunErr(j.message)
          }
        } catch (e) { window.clearInterval(poll.current!); poll.current = null; setRunErr((e as Error).message) }
      }, 600)
    } catch (e) { setRunErr((e as Error).message) }
  }

  const openRun = async (id: string) => { setRun(await api.run(id)); setPage('results'); window.scrollTo(0, 0) }

  const dataReady = !!instrument && (data.source !== 'dataset' || !!data.dataset_id) && !!data.start && !!data.end
  const running = job?.status === 'running'
  const blockers = [
    !instrument && 'choose an instrument',
    instrument && !dataReady && 'choose a data source and date range',
    !strategy && 'interpret a strategy (and answer any clarification questions)',
    strategy && !confirmed && 'confirm the interpreted rules',
  ].filter(Boolean) as string[]

  const cur = PAGES.find((x) => x.id === page)!
  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="logo"><div className="logo-mark">SA94</div><div className="logo-text"><b>Backtest Lab</b><span>Strategy research</span></div></div>
        {PAGES.slice(0, 6).map((x) => (
          <button key={x.id} className={`nav-item${page === x.id ? ' active' : ''}`} disabled={x.id === 'results' && !run} onClick={() => { setPage(x.id); window.scrollTo(0, 0) }}><x.icon />{x.label}</button>
        ))}
        <div className="nav-sep" />
        {PAGES.slice(6).map((x) => (
          <button key={x.id} className={`nav-item${page === x.id ? ' active' : ''}`} onClick={() => { setPage(x.id); window.scrollTo(0, 0) }}><x.icon />{x.label}</button>
        ))}
        <div className="grow" />
        <div className="signature"><b>Built by SA 94</b>Research tool · no live orders</div>
      </aside>
      <div className="content">
        <header className="topbar">
          <div className="title"><h1>{cur.label}</h1><div className="muted">{cur.sub}</div></div>
          {running && <span className="pill"><span className="spinner" /> Backtest running {Math.round((job?.progress ?? 0) * 100)}%</span>}
          <span className="pill">{clock.toLocaleString(undefined, { weekday: 'short', hour: '2-digit', minute: '2-digit' })} · {clock.toLocaleTimeString('en-GB', { timeZone: 'UTC', hour: '2-digit', minute: '2-digit' })} UTC</span>
        </header>
        <div className="disclaimer">
          <strong>Hypothetical results only.</strong> Backtests depend on data quality and on fill and cost assumptions, and do not predict future performance.
          Nothing here is investment advice, and this app never places orders.
        </div>
        <main>
        {loading && <div className="splash"><div><div className="logo-mark" style={{ width: 72, height: 72, fontSize: 22, margin: '0 auto 16px', borderRadius: 20 }}>SA94</div><span className="spinner" /> Loading Backtest Lab…</div></div>}
        {bootErr && <div className="note error">{bootErr}</div>}

        {page === 'dashboard' && !loading && <Dashboard go={(p) => setPage(p as Page)} settings={userSettings} />}
        {page === 'library' && <Library onUse={useExample} />}
        {page === 'settings' && <SettingsPage settings={userSettings} onSaved={(s) => { setUserSettings(s); loadAll() }} />}
        {page === 'about' && <About />}

        {page === 'backtest' && !loading && (
          <>
            <Step n={1} title="Market & data" done={dataReady}>
              <MarketSection addInstrument={addInstrument} instruments={instruments} discovery={discovery} datasets={datasets} instrument={instrument}
                setInstrumentId={(id) => selectInstrument(id)} data={data} setData={setData} timeframe={timeframe} setTimeframe={changeTimeframe}
                timeframes={timeframes} onRefresh={async () => { setRefreshing(true); await loadAll(true); setRefreshing(false) }} refreshing={refreshing}
                check={check} setCheck={setCheck} />
            </Step>
            <Step n={2} title="Strategy" done={!!strategy && confirmed}>
              <StrategySection instrument={instrument} timeframe={timeframe} setTimeframe={changeTimeframe} strategy={strategy}
                setStrategy={setStrategy} readable={readable} confirmed={confirmed} setConfirmed={setConfirmed}
                aiEnabled={!!userSettings?.anthropic_api_key.set} inject={inject} />
            </Step>
            <Step n={3} title="Execution, costs & risk">
              {strategy?.mode === 'zone_recovery' && <><h4 style={{ marginBottom: 8 }}>Zone recovery settings</h4><ZoneSection strategy={strategy} onChange={changeRisk} inst={instrument} />
                {riskErr && <div className="note error" style={{ marginTop: 8 }}>{riskErr}</div>}<div style={{ height: 16 }} /></>}
              {strategy && strategy.mode !== 'zone_recovery' && <><h4 style={{ marginBottom: 8 }}>Position sizing &amp; exits</h4><RiskSection strategy={strategy} onChange={changeRisk} />
                {riskErr && <div className="note error" style={{ marginTop: 8 }}>{riskErr}</div>}<div style={{ height: 16 }} /></>}
              <h4 style={{ marginBottom: 8 }}>Execution &amp; costs</h4>
              <ExecutionSection exec={exec} setExec={setExec} inst={instrument} />
            </Step>
            <Step n={4} title="Validation (optional)">
              <ValidationSection v={validation} setV={setValidation} strategy={strategy} />
            </Step>
            <Step n={5} title="Run">
              <div className="stack">
                <div className="row">
                  <input placeholder="Run name (optional)" value={runName} onChange={(e) => setRunName(e.target.value)} style={{ flex: 1, maxWidth: 420 }} />
                  <button className="btn primary big" onClick={startRun} disabled={blockers.length > 0 || running}>{running ? <><span className="spinner" /> Running…</> : 'Run backtest'}</button>
                </div>
                {blockers.length > 0 && <div className="muted small">To run: {blockers.join(', ')}.</div>}
                {job && running && (
                  <div className="stack"><div className="progress"><div style={{ width: `${Math.round(job.progress * 100)}%` }} /></div><div className="small muted">{job.message}</div></div>
                )}
                {runErr && <div className="note error"><strong>The backtest could not run.</strong> {runErr}</div>}
              </div>
            </Step>
          </>
        )}

        {page === 'results' && (run ? <Results run={run} /> : <div className="panel empty">No run selected yet.</div>)}
        {page === 'runs' && <RunsPage onOpen={openRun} />}
        {page === 'data' && <DataPage instruments={instruments} datasets={datasets} reload={() => loadAll()} timeframes={timeframes} />}
        </main>
      </div>
    </div>
  )
}
