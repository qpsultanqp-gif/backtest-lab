// Typed API client for the local backtesting service.

export interface DateRange { start?: string | null; end?: string | null; note?: string }
export interface Instrument {
  id: string; symbol: string; name: string; exchange: string; venue: string
  instrument_type: 'expiring_future' | 'perpetual' | 'delivery_future' | 'stock' | 'spot_fx'
  groups: string[]; underlying: string; quote_currency: string; settlement_currency: string
  contract_multiplier: number; is_inverse: boolean; tick_size?: number | null; tick_value?: number | null
  min_qty?: number | null; qty_step?: number | null; min_notional?: number | null; qty_unit: string
  trading_hours: string; timezone: string; expiry_rule?: string | null; contract_months?: string | null
  delivery_date?: string | null; has_funding: boolean; data_sources: string[]; data_availability: string
  available_range?: DateRange | null; spec_source: string; spec_checked: string; notes: string[]; status: string
  synthetic: boolean
}
export interface Discovery { market: string; ok: boolean; stale: boolean; fetched_at?: string | null; error?: string | null; count: number }
export interface DataWarning { code: string; severity: 'info' | 'warning' | 'error'; message: string; count?: number | null; examples?: string[] }
export interface Dataset {
  id: string; instrument_id: string; series_type: string; timeframe: string; source_description: string
  source_kind: string; original_filename: string; sha256: string; uploaded_at: string; rows: number
  first_bar: string; last_bar: string; contracts: string[]; timestamp_convention: string; source_timezone: string
  warnings: DataWarning[]; has_funding: boolean; funding_rows: number; synthetic: boolean
}
export interface DataRequest {
  instrument_id: string; source: 'binance' | 'dataset' | 'twelvedata'; dataset_id?: string | null; timeframe: string
  start?: string | null; end?: string | null
  roll_method: 'calendar' | 'volume'; roll_days_before_expiry: number; roll_adjustment: 'additive' | 'ratio' | 'none'
}
export interface DataMeta {
  instrument_id: string; source_kind: string; source_kind_label?: string; source_name: string; source_detail: string
  timeframe: string; requested_start?: string; requested_end?: string; first_bar?: string; last_bar?: string
  n_bars: number; fetched_at: string; synthetic: boolean; series_type: string; price_basis: string
  funding_source?: string | null; n_funding_events: number; warnings: DataWarning[]
  roll?: { method: string; adjustment: string; days_before_expiry?: number | null; description: string
    events: { time: string; from_contract: string; to_contract: string; old_price: number; new_price: number; adjustment: number }[]
    contracts: { contract: string; expiry: string; active_from?: string; active_to?: string; bars: number }[] } | null
}
export interface QOption { id: string; label: string }
export interface Question { id: string; text: string; options: QOption[]; blocking: boolean }
export type Strategy = Record<string, any>
export interface ParseResult {
  ok: boolean; strategy?: Strategy | null; readable?: Record<string, string> | null
  assumptions: string[]; questions: Question[]; errors: string[]; supported_phrases: string[]
}
export interface Execution {
  initial_capital: number; fill_rule: 'next_open' | 'next_close'; intrabar_priority: 'stop_first' | 'target_first'
  slippage_type: 'ticks' | 'bps'; slippage_value: number; spread_type: 'ticks' | 'bps'; spread_value: number
  commission_per_contract: number; fee_bps: number; include_funding: boolean; risk_free_rate: number
  annualization: 'auto' | '252' | '365'
}
export interface Validation {
  mode: 'none' | 'train_test' | 'walk_forward'; train_fraction: number; folds: number; anchored: boolean
  grid: Record<string, number[]>; objective: string; min_trades: number
}
export interface Job { id: string; status: 'running' | 'done' | 'error'; progress: number; message: string; run_id?: string | null }
export type Metrics = Record<string, any>
export interface Trade {
  id: number; fold?: number; direction: string; entry_time: string; exit_time: string; entry_price: number; exit_price: number
  qty: number; contracts: string; rolls: number; entry_reason: string; exit_reason: string; initial_stop?: number | null
  initial_target?: number | null; bars_held: number; duration_hours: number; gross_pnl: number; fees: number; funding: number
  slippage_cost: number; net_pnl: number; return_pct: number; mae: number; mfe: number; cycle?: number; leg?: number; lots?: number
}
export interface Run {
  id: string; name: string; created_at: string; completed_at: string; synthetic_data: boolean
  request: { data: DataRequest; strategy: Strategy; execution: Execution; validation: Validation; name: string }
  instrument: Instrument; data: DataMeta; strategy_readable: Record<string, string>
  execution_assumptions: Record<string, any>; costs: Record<string, any>; metrics: Metrics
  counters: Record<string, number>; max_leverage_used: number; warnings: DataWarning[]; trades: Trade[]
  equity: [number, number][]; drawdown_pct: [number, number][]; benchmark: [number, number][]
  chart: { bars: { time: number; open: number; high: number; low: number; close: number }[]; note?: string | null }
  validation: null | {
    mode: string; objective: string; combinations_tested: number; warning: string
    folds: { fold: number; train: [string, string]; test: [string, string]; best_params: Record<string, number>
      selection_note: string; in_sample: Metrics; out_of_sample: Metrics
      grid_results: { params: Record<string, number>; objective: number | null; net_profit: number; sharpe_ratio: number; total_trades: number }[] }[]
    oos_metrics: Metrics | null; oos_trades: Trade[]; oos_equity: [number, number][]
  }
  disclaimer: string
  insights?: Insight[]
  ai_explanation?: string
  zone?: ZoneReport | null
}
export interface ZoneCycle { id: number; direction: string; entry_time: string; exit_time: string; duration_hours: number; legs: number
  peak_gross_lots: number; peak_net_lots: number; worst_open_pnl: number; upper_line: number; lower_line: number; exit_reason: string
  exit_price: number; gross_pnl: number; fees: number; funding: number; net_pnl: number; return_pct: number | null }
export interface ZoneReport { settings: Record<string, any>; point_size: number; gap_price: number; tp_price: number; qty_per_leg: number[]; qty_unit: string
  cycles: ZoneCycle[]; legs_histogram: Record<string, number>; reached_last_leg: number; worst_cycle: number | null; best_cycle: number | null
  worst_open_pnl: number | null; peak_gross_lots: number; peak_net_lots: number; peak_notional_to_equity: number; min_equity: number; path_assumption: string }
export interface RunSummary {
  id: string; name: string; created_at: string; instrument_id: string; symbol: string; timeframe: string
  first_bar: string; last_bar: string; source: string; synthetic: boolean; strategy_name: string
  validation?: string | null; metrics: Metrics
}

export interface Insight { level: 'good' | 'info' | 'warn'; title: string; text: string }
export interface KeyState { set: boolean; hint: string; from_env: boolean }
export interface UserSettings {
  twelvedata_api_key: KeyState; finnhub_api_key: KeyState; anthropic_api_key: KeyState; anthropic_model: string
  watchlist_stocks: string[]; watchlist_crypto: string[]; news_feeds: { name: string; url: string; region?: string }[]; theme: string
}
export interface Tick { symbol: string; name?: string; price?: number | null; change?: number | null; change_pct?: number | null
  high?: number | null; low?: number | null; prev_close?: number | null; missing?: boolean; market_open?: boolean; time?: string | null }
export interface LiveResp { ok: boolean; source?: string; fetched_at?: string; items: Tick[]; error?: string; needs_key?: boolean; warnings?: string[] }
export interface NewsItem { title: string; url: string; summary: string; time?: string | null; source: string; region?: string; kind: string }
export interface NewsResp { fetched_at: string; items: NewsItem[]; sources: { source: string; ok: boolean; error?: string; count?: number; needs_key?: boolean }[] }
export interface Example { id: string; title: string; category: string; level: string; markets: string; timeframe: string; text: string; explain: string; strategy?: Strategy; tested?: string }

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  let r: Response
  try {
    r = await fetch(path, init)
  } catch {
    throw new Error('Cannot reach the backtesting service. Is the backend running on port 8000?')
  }
  if (!r.ok) {
    let msg = `${r.status} ${r.statusText}`
    try {
      const j = await r.json()
      if (j.detail) msg = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail)
    } catch { /* not JSON */ }
    throw new Error(msg)
  }
  return r.json() as Promise<T>
}
const json = (body: unknown): RequestInit => ({ method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })

export const api = {
  health: () => req<{ ok: boolean; binance_enabled: boolean; timeframes: string[] }>('/api/health'),
  instruments: (refresh = false) => req<{ instruments: Instrument[]; discovery: Discovery[] }>(`/api/instruments${refresh ? '?refresh=true' : ''}`),
  datasets: () => req<Dataset[]>('/api/datasets'),
  uploadDataset: (fd: FormData) => req<Dataset>('/api/datasets', { method: 'POST', body: fd }),
  deleteDataset: (id: string) => req<{ ok: boolean }>(`/api/datasets/${id}`, { method: 'DELETE' }),
  checkData: (d: DataRequest) => req<{ meta: DataMeta; instrument: Instrument }>('/api/data/check', json(d)),
  sample: () => req<{ name: string; text: string; supported_phrases: string[] }>('/api/strategy/sample'),
  parse: (body: { text: string; timeframe: string; default_sizing?: Record<string, unknown>; resolutions: Record<string, string>; name?: string; tick_size?: number | null }) =>
    req<ParseResult>('/api/strategy/parse', json(body)),
  validate: (s: Strategy) => req<{ ok: boolean; errors?: string[]; strategy?: Strategy; readable?: Record<string, string> }>('/api/strategy/validate', json(s)),
  strategies: () => req<{ id: string; saved_at: string; strategy: Strategy }[]>('/api/strategies'),
  saveStrategy: (s: Strategy) => req<{ id: string }>('/api/strategies', json(s)),
  deleteStrategy: (id: string) => req<{ ok: boolean }>(`/api/strategies/${id}`, { method: 'DELETE' }),
  startRun: (body: unknown) => req<{ job_id: string }>('/api/runs', json(body)),
  job: (id: string) => req<Job>(`/api/jobs/${id}`),
  runs: () => req<RunSummary[]>('/api/runs'),
  run: (id: string) => req<Run>(`/api/runs/${id}`),
  deleteRun: (id: string) => req<{ ok: boolean }>(`/api/runs/${id}`, { method: 'DELETE' }),
  explainRun: (id: string) => req<{ text: string }>(`/api/runs/${id}/explain`, { method: 'POST' }),
  settings: () => req<UserSettings>('/api/settings'),
  saveSettings: (s: Record<string, unknown>) => req<UserSettings>('/api/settings', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(s) }),
  crypto: () => req<LiveResp>('/api/live/crypto'),
  stocks: () => req<LiveResp>('/api/live/stocks'),
  news: () => req<NewsResp>('/api/live/news'),
  examples: () => req<{ examples: Example[]; guide: { structure: string[]; vocabulary: [string, string][]; tips: string[] } }>('/api/strategy/examples'),
  aiStrategy: (body: { text: string; timeframe: string; default_sizing?: Record<string, unknown>; answers: Record<string, string>; name?: string }) =>
    req<ParseResult & { engine?: string }>('/api/ai/strategy', json(body)),
  about: () => req<{ name: string; version: string; built_by: string; notice: string }>('/api/about'),
  instrument: (id: string) => req<Instrument>(`/api/instruments/${encodeURIComponent(id)}`),
}

// ---------- formatting ----------
export const fmt = (v: unknown, d = 2): string => {
  if (v === null || v === undefined || v === '') return '—'
  if (typeof v === 'number') {
    if (!isFinite(v)) return v > 0 ? '∞' : '−∞'
    return v.toLocaleString(undefined, { minimumFractionDigits: d, maximumFractionDigits: d })
  }
  return String(v)
}
export const fmtPct = (v: unknown, d = 2) => (v === null || v === undefined ? '—' : `${fmt(v, d)}%`)
export const fmtDate = (s?: string | null) => (s ? s.replace('T', ' ').replace(/:00\+00:00$/, ' UTC').replace(/\+00:00$/, ' UTC') : '—')
export const fmtPrice = (v: unknown) => {
  if (typeof v !== 'number') return fmt(v)
  const a = Math.abs(v)
  return fmt(v, a >= 1000 ? 2 : a >= 1 ? 4 : 6)
}
export const sign = (v: unknown) => (typeof v === 'number' ? (v > 0 ? 'pos' : v < 0 ? 'neg' : '') : '')

export const timeAgo = (iso?: string | null) => {
  if (!iso) return ''
  const s = (Date.now() - Date.parse(iso)) / 1000
  if (!isFinite(s)) return ''
  if (s < 60) return 'just now'
  if (s < 3600) return `${Math.floor(s / 60)} min ago`
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`
  return `${Math.floor(s / 86400)} d ago`
}
