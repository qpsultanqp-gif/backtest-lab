import type { DataWarning, Instrument } from '../api'

export function Warnings({ items, title }: { items: DataWarning[]; title?: string }) {
  if (!items?.length) return null
  const sev = items.some((w) => w.severity === 'error') ? 'error' : items.some((w) => w.severity === 'warning') ? 'warning' : ''
  return (
    <div className={`note ${sev}`}>
      <strong>{title ?? 'Data and run warnings'}</strong>
      <ul>
        {items.map((w, i) => (
          <li key={i}>
            {w.message}
            {w.examples && w.examples.length > 0 && <div className="ex">e.g. {w.examples.slice(0, 3).join(' · ')}</div>}
          </li>
        ))}
      </ul>
    </div>
  )
}

export function SourceBadge({ kind }: { kind: string }) {
  const map: Record<string, [string, string]> = {
    binance_api: ['free', 'Free exchange API'],
    twelvedata: ['cyan', 'Twelve Data (free key)'],
    exchange_api_free: ['free', 'Free exchange API'],
    csv: ['csv', 'User CSV'],
    user_csv: ['csv', 'User-supplied CSV'],
    paid_provider: ['paid', 'Paid provider'],
    dev_fixture: ['synthetic', 'SYNTHETIC fixture'],
    dev_fixture_synthetic: ['synthetic', 'SYNTHETIC — not market data'],
  }
  const [cls, label] = map[kind] ?? ['', kind]
  return <span className={`badge ${cls}`}>{label}</span>
}

export const typeLabel = (i: Instrument) =>
  i.instrument_type === 'expiring_future' ? 'Expiring future' : i.instrument_type === 'perpetual' ? 'Perpetual future' : i.instrument_type === 'stock' ? 'Stock / ETF' : i.instrument_type === 'spot_fx' ? 'Spot FX / CFD' : 'Delivery (quarterly) future'

export function InstrumentSpec({ inst }: { inst: Instrument }) {
  return (
    <dl className="spec">
      <dt>Exchange</dt><dd>{inst.exchange}</dd>
      <dt>Type</dt><dd>{typeLabel(inst)}{inst.is_inverse ? ' · inverse (coin-margined)' : ''}{inst.synthetic ? ' · SYNTHETIC' : ''}</dd>
      <dt>Underlying</dt><dd>{inst.underlying}</dd>
      <dt>Quote / settlement</dt><dd>{inst.quote_currency} / {inst.settlement_currency}</dd>
      <dt>{inst.is_inverse ? 'Contract face value' : 'Multiplier'}</dt>
      <dd>{inst.contract_multiplier}{inst.is_inverse ? ' USD per contract' : ` × price per ${inst.qty_unit === 'contracts' ? 'contract' : inst.qty_unit}`}</dd>
      <dt>Tick size / value</dt><dd>{inst.tick_size ?? '—'}{inst.tick_value ? ` = ${inst.tick_value} ${inst.settlement_currency}` : ''}</dd>
      <dt>Min order / step</dt><dd>{inst.min_qty ?? '—'} / {inst.qty_step ?? '—'} {inst.qty_unit}{inst.min_notional ? ` · min notional ${inst.min_notional}` : ''}</dd>
      <dt>Trading hours</dt><dd>{inst.trading_hours} ({inst.timezone})</dd>
      {inst.contract_months && <><dt>Roll months</dt><dd>{inst.contract_months} · expiry rule: {inst.expiry_rule?.replaceAll('_', ' ')}</dd></>}
      {inst.delivery_date && <><dt>Delivery</dt><dd>{inst.delivery_date}</dd></>}
      <dt>Funding</dt><dd>{inst.has_funding ? 'Yes (perpetual)' : 'No'}</dd>
      <dt>Available range</dt><dd>{inst.available_range ? `${inst.available_range.start?.slice(0, 10) ?? '?'} → ${inst.available_range.end?.slice(0, 10) ?? 'present'}` : 'Depends on the data you import'}{inst.available_range?.note ? <div className="muted small">{inst.available_range.note}</div> : null}</dd>
      <dt>Data source</dt><dd><div className="row">{inst.data_sources.map((d) => <SourceBadge key={d} kind={d} />)}</div><div className="muted small">{inst.data_availability}</div></dd>
      <dt>Spec source</dt><dd className="small">{inst.spec_source.startsWith('http') ? <a href={inst.spec_source} target="_blank" rel="noreferrer">{inst.spec_source}</a> : inst.spec_source}{inst.spec_checked ? ` (checked ${inst.spec_checked})` : ''}</dd>
      {inst.notes.length > 0 && <><dt>Notes</dt><dd><ul style={{ margin: 0, paddingLeft: 16 }}>{inst.notes.map((n, i) => <li key={i} className="small">{n}</li>)}</ul></dd></>}
    </dl>
  )
}
