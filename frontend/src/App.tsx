import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api, type DataMeta, type DataRequest, type Dataset, type Discovery, type Execution, type Instrument, type Job, type Run, type Strategy, type Validation } from './api'
import { DataPage } from './components/DataPage'
import { MarketSection } from './components/MarketSection'
import { Results } from './components/Results'
import { RunsPage } from './components/RunsPage'
import { defaultExecution, ExecutionSection, RiskSection, ValidationSection } from './components/SettingsSections'
import { StrategySection } from './components/StrategySection'

type Page = 'new' | 'results' | 'runs' | 'data'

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
  const [page, setPage] = useState<Page>('new')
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
    const patch: Partial<DataRequest> = { instrument_id: id, source: binance ? 'binance' : 'dataset', dataset_id: binance ? null : dsPick?.id ?? null }
    if (inst?.synthetic && dsPick) { patch.start = dsPick.first_bar.slice(0, 10); patch.end = '2025-01-01' }
    setData((d) => ({ ...d, ...patch }))
    setExec(defaultExecution(inst ?? null))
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

  const dataReady = !!instrument && (data.source === 'binance' || !!data.dataset_id) && !!data.start && !!data.end
  const running = job?.status === 'running'
  const blockers = [
    !instrument && 'choose an instrument',
    instrument && !dataReady && 'choose a data source and date range',
    !strategy && 'interpret a strategy (and answer any clarification questions)',
    strategy && !confirmed && 'confirm the interpreted rules',
  ].filter(Boolean) as string[]

  return (
    <>
      <header className="topbar">
        <div className="brand">
          <svg viewBox="0 0 32 32"><rect width="32" height="32" rx="7" fill="#24466f" /><path d="M6 22l6-7 5 4 9-11" fill="none" stroke="#7fd1ae" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" /></svg>
          Backtest Lab
        </div>
        <nav className="nav">
          <button className={page === 'new' ? 'active' : ''} onClick={() => setPage('new')}>New backtest</button>
          <button className={page === 'results' ? 'active' : ''} onClick={() => setPage('results')} disabled={!run}>Results</button>
          <button className={page === 'runs' ? 'active' : ''} onClick={() => setPage('runs')}>Runs &amp; compare</button>
          <button className={page === 'data' ? 'active' : ''} onClick={() => setPage('data')}>Data import</button>
        </nav>
        <div className="spacer" />
        <div className="status">Research tool · no live orders</div>
      </header>
      <div className="disclaimer">
        <strong>Hypothetical results only.</strong> Backtests depend on data quality, fill and cost assumptions, and do not predict future performance.
        Nothing here is investment advice or a claim that any strategy is profitable. This app never places orders.
      </div>
      <main>
        {loading && <div className="empty"><span className="spinner" /> Loading instruments…</div>}
        {bootErr && <div className="note error">{bootErr}</div>}

        {page === 'new' && !loading && (
          <>
            <Step n={1} title="Market & data" done={dataReady}>
              <MarketSection instruments={instruments} discovery={discovery} datasets={datasets} instrument={instrument}
                setInstrumentId={(id) => selectInstrument(id)} data={data} setData={setData} timeframe={timeframe} setTimeframe={changeTimeframe}
                timeframes={timeframes} onRefresh={async () => { setRefreshing(true); await loadAll(true); setRefreshing(false) }} refreshing={refreshing}
                check={check} setCheck={setCheck} />
            </Step>
            <Step n={2} title="Strategy" done={!!strategy && confirmed}>
              <StrategySection instrument={instrument} timeframe={timeframe} setTimeframe={changeTimeframe} strategy={strategy}
                setStrategy={setStrategy} readable={readable} confirmed={confirmed} setConfirmed={setConfirmed} />
            </Step>
            <Step n={3} title="Execution, costs & risk">
              {strategy && <><h4 style={{ marginBottom: 8 }}>Position sizing &amp; exits</h4><RiskSection strategy={strategy} onChange={changeRisk} />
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
    </>
  )
}
