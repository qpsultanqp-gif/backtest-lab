import { useEffect, useState } from 'react'
import { api, type Instrument, type ParseResult, type Strategy } from '../api'
import { Icon } from './icons'

interface Props {
  instrument: Instrument | null
  timeframe: string
  setTimeframe: (tf: string) => void
  strategy: Strategy | null
  setStrategy: (s: Strategy | null, readable?: Record<string, string> | null) => void
  readable: Record<string, string> | null
  confirmed: boolean
  setConfirmed: (b: boolean) => void
  aiEnabled: boolean
  inject: { text: string; name: string; timeframe: string; nonce: number; strategy?: Strategy } | null
}

export const defaultSizing = (inst: Instrument | null) =>
  !inst || inst.venue === 'cme' || inst.venue === 'ice' || inst.instrument_type === 'expiring_future'
    ? { type: 'fixed_qty', value: 1 } : { type: 'percent_equity', value: 100 }

const RULE_ROWS: [string, string][] = [
  ['mode', 'Mode'],
  ['timeframe', 'Timeframe'], ['direction', 'Direction'], ['entry_long', 'Long entry'], ['exit_long', 'Long exit'],
  ['entry_short', 'Short entry'], ['exit_short', 'Short exit'], ['stop_loss', 'Stop loss'], ['take_profit', 'Take profit'], ['max_entries_per_day', 'Max entries / day'],
  ['trailing_stop', 'Trailing stop'], ['time_exit', 'Time exit'], ['sizing', 'Position sizing'], ['reversal', 'Opposite signal'],
  ['indicators', 'Indicators'],
]

export function StrategySection(p: Props) {
  const [text, setText] = useState('')
  const [name, setName] = useState('My strategy')
  const [resolutions, setResolutions] = useState<Record<string, string>>({})
  const [result, setResult] = useState<ParseResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [json, setJson] = useState('')
  const [jsonErr, setJsonErr] = useState<string[] | null>(null)
  const [saved, setSaved] = useState<{ id: string; saved_at: string; strategy: Strategy }[]>([])
  const [phrases, setPhrases] = useState<string[]>([])
  const [msg, setMsg] = useState<string | null>(null)
  const [engine, setEngine] = useState<'rules' | 'ai'>('rules')
  const [aiAnswers, setAiAnswers] = useState<Record<string, string>>({})

  useEffect(() => { api.strategies().then(setSaved).catch(() => {}); api.sample().then((s) => setPhrases(s.supported_phrases)).catch(() => {}) }, [])
  useEffect(() => { if (p.strategy) setJson(JSON.stringify(p.strategy, null, 2)) }, [p.strategy])

  useEffect(() => {
    if (!p.inject) return
    setText(p.inject.text); setName(p.inject.name); setResolutions({})
    if (p.inject.strategy) loadPrebuilt(p.inject.strategy)
    else interpret({}, p.inject.text, p.inject.name, p.inject.timeframe)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [p.inject?.nonce])

  const interpretAI = async (answers = aiAnswers) => {
    setBusy(true); setErr(null); setMsg(null); setEngine('ai')
    try {
      const r = await api.aiStrategy({ text, timeframe: p.timeframe, default_sizing: defaultSizing(p.instrument), answers, name })
      setResult({ ...r, supported_phrases: r.supported_phrases ?? [] })
      p.setConfirmed(false)
      if (r.ok && r.strategy) {
        p.setStrategy(r.strategy, r.readable)
        if (r.strategy.timeframe !== p.timeframe) p.setTimeframe(r.strategy.timeframe)
      } else p.setStrategy(null)
    } catch (e) { setErr((e as Error).message) } finally { setBusy(false) }
  }

  // Library strategies that use rules the plain-language reader can't express (session times, level stops)
  const loadPrebuilt = async (s: Strategy) => {
    setBusy(true); setErr(null); setMsg(null); setEngine('rules')
    try {
      const r = await api.validate(s)
      setResult({ ok: r.ok, strategy: r.strategy ?? null, readable: r.readable ?? null, assumptions: ['Loaded exactly as built in the library (session-time rules).'],
        questions: [], errors: r.errors ?? [], supported_phrases: [] } as never)
      p.setConfirmed(false)
      if (r.ok && r.strategy) {
        p.setStrategy(r.strategy, r.readable)
        if (r.strategy.timeframe !== p.timeframe) p.setTimeframe(r.strategy.timeframe)
      } else p.setStrategy(null)
    } catch (e) { setErr((e as Error).message) } finally { setBusy(false) }
  }

  const interpret = async (res = resolutions, t = text, n = name, tf = p.timeframe) => {
    setBusy(true); setErr(null); setMsg(null); setEngine('rules')
    try {
      const r = await api.parse({ text: t, timeframe: tf, default_sizing: defaultSizing(p.instrument), resolutions: res, name: n, tick_size: p.instrument?.tick_size })
      setResult(r)
      p.setConfirmed(false)
      if (r.ok && r.strategy) {
        p.setStrategy(r.strategy, r.readable)
        if (r.strategy.timeframe !== p.timeframe) p.setTimeframe(r.strategy.timeframe)
      } else p.setStrategy(null)
    } catch (e) { setErr((e as Error).message) } finally { setBusy(false) }
  }

  const answer = (qid: string, opt: string) => {
    if (engine === 'ai') {
      const q = result?.questions.find((x) => x.id === qid)
      const lbl = q?.options.find((o) => o.id === opt)?.label ?? opt
      const a = { ...aiAnswers, [q?.text ?? qid]: lbl }
      setAiAnswers(a)
      interpretAI(a)
      return
    }
    const r = { ...resolutions, [qid]: opt }
    setResolutions(r)
    interpret(r)
  }

  const loadSample = async () => {
    const s = await api.sample()
    setText(s.text); setName(s.name); setResolutions({})
    interpret({}, s.text, s.name)
  }

  const applyJson = async () => {
    setJsonErr(null)
    let obj: Strategy
    try { obj = JSON.parse(json) } catch (e) { setJsonErr([`Invalid JSON: ${(e as Error).message}`]); return }
    const r = await api.validate(obj)
    if (!r.ok) { setJsonErr(r.errors ?? ['invalid']); return }
    p.setStrategy(r.strategy!, r.readable)
    p.setConfirmed(false)
    if (r.strategy!.timeframe !== p.timeframe) p.setTimeframe(r.strategy!.timeframe)
    setResult((x) => x ? { ...x, ok: true, questions: [], errors: [] } : { ok: true, assumptions: [], questions: [], errors: [], supported_phrases: [] })
    setMsg('Rules updated from the editor.')
  }

  const save = async () => {
    if (!p.strategy) return
    await api.saveStrategy({ ...p.strategy, name })
    setSaved(await api.strategies()); setMsg('Strategy saved.')
  }
  const load = async (id: string) => {
    const rec = saved.find((s) => s.id === id)
    if (!rec) return
    const r = await api.validate(rec.strategy)
    if (r.ok) {
      setName(rec.strategy.name); setText(rec.strategy.source_text ?? ''); setResult(null)
      p.setStrategy(r.strategy!, r.readable); p.setConfirmed(false)
      if (r.strategy!.timeframe !== p.timeframe) p.setTimeframe(r.strategy!.timeframe)
    } else setErr(`Saved strategy no longer validates: ${r.errors?.join('; ')}`)
  }

  const blocking = result?.questions.filter((q) => q.blocking) ?? []

  return (
    <div className="stack">
      <div className="grid2">
        <div className="stack">
          <label className="f">Strategy name<input value={name} onChange={(e) => setName(e.target.value)} /></label>
          <label className="f">Describe the strategy in plain language
            <textarea rows={7} value={text} onChange={(e) => setText(e.target.value)}
              placeholder="e.g. On the 1h chart, buy when the 20 EMA crosses above the 50 EMA and RSI(14) is above 50. Exit long when the 20 EMA crosses below the 50 EMA. Use a 2 ATR stop and a 3R target. Risk 1% per trade." />
          </label>
          <div className="row">
            <button className="btn primary" onClick={() => { setAiAnswers({}); interpret() }} disabled={busy || !text.trim()}>{busy && engine === 'rules' ? <><span className="spinner" /> Interpreting…</> : 'Interpret rules'}</button>
            <button className="btn ai" onClick={() => { setAiAnswers({}); interpretAI({}) }} disabled={busy || !text.trim() || !p.aiEnabled}
              title={p.aiEnabled ? 'Use the AI assistant' : 'Add an Anthropic API key in Settings to enable'}>{busy && engine === 'ai' ? <><span className="spinner" /> Thinking…</> : <><Icon.spark /> Interpret with AI</>}</button>
            <button className="btn" onClick={loadSample}>Load sample (demo only)</button>
            {saved.length > 0 && (
              <select defaultValue="" onChange={(e) => e.target.value && load(e.target.value)}>
                <option value="">Load saved…</option>
                {saved.map((s) => <option key={s.id} value={s.id}>{s.strategy.name}</option>)}
              </select>
            )}
          </div>
          {!p.aiEnabled && <div className="muted small">Tip: add an Anthropic key in Settings to let the AI assistant interpret free-form descriptions. Browse <b>Strategy Library</b> for ready-made examples.</div>}
          <div className="muted small">The sample exists to demonstrate the workflow. It is not a recommendation and is not expected to be profitable.</div>
          {phrases.length > 0 && (
            <details><summary>What can I write?</summary><ul className="small">{phrases.map((x, i) => <li key={i}>{x}</li>)}</ul>
              <div className="small muted">Anything else can be expressed by editing the rules JSON directly (indicators: sma, ema, wma, rsi, macd, bbands, atr, highest, lowest, roc, stdev).</div></details>
          )}
        </div>

        <div className="stack">
          {err && <div className="note error">{err}</div>}
          {result?.errors.length ? <div className="note error"><strong>Cannot build a valid strategy</strong><ul>{result.errors.map((e, i) => <li key={i}>{e}</li>)}</ul></div> : null}
          {blocking.length > 0 && <strong>Please clarify before backtesting:</strong>}
          {result?.questions.map((q) => (
            <div key={q.id} className="question">
              <p>{q.text}</p>
              {q.options.length > 0 && <div className="row">{q.options.map((o) => <button key={o.id} className="btn small" onClick={() => answer(q.id, o.id)}>{o.label}</button>)}</div>}
              {q.options.length === 0 && <div className="small muted">Edit the description and interpret again, or edit the rules JSON below.</div>}
            </div>
          ))}
          {p.strategy && p.readable && (
            <>
              <h4>Interpreted rules</h4>
              <table className="rules"><tbody>
                {RULE_ROWS.map(([k, label]) => p.readable![k] && p.readable![k] !== 'n/a' ? <tr key={k}><th>{label}</th><td>{p.readable![k]}</td></tr> : null)}
              </tbody></table>
              {Object.keys(p.strategy.parameters ?? {}).length > 0 && <div className="small">Parameters: <code>{JSON.stringify(p.strategy.parameters)}</code></div>}
            </>
          )}
          {result && result.assumptions.length > 0 && (
            <div className="note small"><strong>Assumptions (edit the text or rules to change them)</strong><ul>{result.assumptions.map((a, i) => <li key={i}>{a}</li>)}</ul></div>
          )}
          {p.strategy && (
            <div className="row">
              <label className="check"><input type="checkbox" checked={p.confirmed} onChange={(e) => p.setConfirmed(e.target.checked)} /> I have reviewed these rules and assumptions</label>
              <button className="btn small" onClick={save}>Save strategy</button>
            </div>
          )}
          {msg && <div className="small pos">{msg}</div>}
        </div>
      </div>

      {p.strategy && (
        <details>
          <summary>Edit rules directly (validated JSON — no code is executed)</summary>
          <div className="stack" style={{ marginTop: 8 }}>
            <textarea className="code" rows={16} value={json} onChange={(e) => setJson(e.target.value)} />
            <div className="small muted">Tip: add <code>"parameters": {'{"fast": 20}'}</code> and use <code>"$fast"</code> in an indicator period to make it optimisable in walk-forward tests. Offsets must be ≥ 0 (bars back).</div>
            <div className="row"><button className="btn" onClick={applyJson}>Validate &amp; apply</button></div>
            {jsonErr && <div className="note error"><ul>{jsonErr.map((e, i) => <li key={i}>{e}</li>)}</ul></div>}
          </div>
        </details>
      )}
    </div>
  )
}
