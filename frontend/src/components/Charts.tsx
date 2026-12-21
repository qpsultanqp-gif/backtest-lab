import { useEffect, useRef } from 'react'
import {
  AreaSeries, CandlestickSeries, ColorType, createChart, createSeriesMarkers, LineSeries,
  type IChartApi, type SeriesMarker, type Time, type UTCTimestamp,
} from 'lightweight-charts'
import type { Trade } from '../api'

const base = {
  layout: { background: { type: ColorType.Solid, color: 'rgba(0,0,0,0)' }, textColor: '#8fa2c8', fontSize: 11 },
  grid: { vertLines: { color: 'rgba(120,140,190,0.08)' }, horzLines: { color: 'rgba(120,140,190,0.08)' } },
  rightPriceScale: { borderColor: '#22304f' },
  timeScale: { borderColor: '#22304f', timeVisible: true, secondsVisible: false, minBarSpacing: 0.001 },
  crosshair: { mode: 1 },
}

function useChart(ref: React.RefObject<HTMLDivElement | null>, build: (c: IChartApi) => void, deps: unknown[]) {
  useEffect(() => {
    if (!ref.current) return
    const chart = createChart(ref.current, { ...base, autoSize: true })
    build(chart)
    chart.timeScale().fitContent()
    return () => chart.remove()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps)
}

function nearestBarTime(times: number[], t: number): number {
  // bars are labelled by open time; a trade inside an aggregated bar maps to that bar
  let lo = 0, hi = times.length - 1, ans = times[0]
  while (lo <= hi) {
    const mid = (lo + hi) >> 1
    if (times[mid] <= t) { ans = times[mid]; lo = mid + 1 } else hi = mid - 1
  }
  return ans
}

export function PriceChart({ bars, trades, markers: showMarkers = true }: { bars: { time: number; open: number; high: number; low: number; close: number }[]; trades: Trade[]; markers?: boolean }) {
  const ref = useRef<HTMLDivElement>(null)
  useChart(ref, (chart) => {
    const s = chart.addSeries(CandlestickSeries, {
      upColor: '#22c55e', downColor: '#f43f5e', borderVisible: false, wickUpColor: '#22c55e', wickDownColor: '#f43f5e',
      priceFormat: { type: 'price', precision: 4, minMove: 0.0001 },
    })
    s.setData(bars.map((b) => ({ ...b, time: b.time as UTCTimestamp })))
    if (!bars.length || !showMarkers) return
    const times = bars.map((b) => b.time)
    const markers: SeriesMarker<Time>[] = []
    for (const t of trades.slice(0, 4000)) {
      const et = nearestBarTime(times, Date.parse(t.entry_time) / 1000)
      const long = t.direction === 'long'
      markers.push({ time: et as UTCTimestamp, position: long ? 'belowBar' : 'aboveBar', color: long ? '#22d3ee' : '#c084fc',
        shape: long ? 'arrowUp' : 'arrowDown', text: trades.length > 40 ? '' : (t as Trade & { leg?: number }).leg ? `L${(t as Trade & { leg?: number }).leg}` : `${long ? 'L' : 'S'}#${t.id}` })
      if (t.exit_time) {
        const xt = nearestBarTime(times, Date.parse(t.exit_time) / 1000)
        markers.push({ time: xt as UTCTimestamp, position: long ? 'aboveBar' : 'belowBar', color: t.net_pnl >= 0 ? '#4ade80' : '#fb7185',
          shape: 'circle', text: trades.length > 40 ? '' : `x${t.id}` })
      }
    }
    markers.sort((a, b) => (a.time as number) - (b.time as number))
    createSeriesMarkers(s, markers)
  }, [bars, trades, showMarkers])
  return <div ref={ref} className="chart-box" />
}

export interface LineDef { data: [number, number][]; color: string; title: string; area?: boolean }

export function LinesChart({ lines, small, percent }: { lines: LineDef[]; small?: boolean; percent?: boolean }) {
  const ref = useRef<HTMLDivElement>(null)
  useChart(ref, (chart) => {
    for (const l of lines) {
      const data = l.data.filter((p) => p[1] !== null).map(([t, v]) => ({ time: t as UTCTimestamp, value: v }))
      const opts = { color: l.color, lineWidth: 2 as const, title: l.title, priceFormat: percent ? { type: 'percent' as const } : { type: 'price' as const, precision: 2, minMove: 0.01 } }
      if (l.area) {
        const s = chart.addSeries(AreaSeries, { ...opts, lineColor: l.color, topColor: 'rgba(244,63,94,0.04)', bottomColor: 'rgba(244,63,94,0.4)', invertFilledArea: true })
        s.setData(data)
      } else {
        chart.addSeries(LineSeries, opts).setData(data)
      }
    }
  }, [lines])
  return <div ref={ref} className={`chart-box${small ? ' small' : ''}`} />
}
