import { LineChart } from 'echarts/charts'
import { GridComponent, MarkLineComponent, TooltipComponent } from 'echarts/components'
import * as echarts from 'echarts/core'
import { CanvasRenderer } from 'echarts/renderers'
import { useEffect, useMemo, useRef } from 'react'
import { useStockLevel } from '../../api/queries'
import { ErrorText } from '../../components/ErrorText'
import { useT } from '../../i18n'
import { fmtNumber, prettyUnit } from '../../lib/format'
import { fmtBucket } from '../../lib/time'
import type { ResolvedTheme } from '../../state/theme'
import { CHART_INK } from '../layers/palette'

echarts.use([LineChart, GridComponent, TooltipComponent, MarkLineComponent, CanvasRenderer])

const esc = (s: string) => s.replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]!)

/**
 * Courbe du niveau d'un stock sur la période de la fiche : niveau en fin d'heure (ou de jour) relevé par le capteur de niveau, déduit (« ≈ ») ou calculé.
 * Une période sans niveau n'est pas dessinée à zéro : le trou reste un trou. La capacité du stock est tracée en pointillés quand elle est connue.
 */
export function StockLevelCard({ entity, from, to, granularity, timezone, theme, unit }: {
  entity: string; from: string; to: string | undefined; granularity: string; timezone: string; theme: ResolvedTheme; unit: (resource: string) => string
}) {
  const t = useT()
  const q = useStockLevel(entity, from, to, granularity)
  const host = useRef<HTMLDivElement>(null)
  const chart = useRef<echarts.ECharts | null>(null)
  const rows = q.data?.rows ?? []
  const withLevel = rows.some((r) => r.level !== null)
  const resource = q.data?.meta.resource ?? rows[0]?.resource ?? ''
  const u = prettyUnit(unit(resource))
  const estimated = q.data?.meta.estimated === true

  const option = useMemo(() => {
    const k = CHART_INK[theme]
    const labels = rows.map((r) => fmtBucket(r.t, granularity, timezone))
    const capacity = rows.find((r) => r.capacity !== null)?.capacity ?? null
    return {
      animation: false,
      backgroundColor: 'transparent',
      textStyle: { fontFamily: "'IBM Plex Sans', system-ui, sans-serif", color: k.ink2 },
      grid: { left: 4, right: 18, top: 28, bottom: 14, containLabel: true },
      tooltip: {
        trigger: 'axis', confine: true, backgroundColor: k.surface, borderColor: k.line, borderWidth: 1, padding: 0,
        extraCssText: 'box-shadow:0 6px 24px rgba(0,0,0,.18);border-radius:8px;', textStyle: { color: k.ink },
        axisPointer: { type: 'line', lineStyle: { color: k.muted, width: 1 } },
        formatter: (raw: unknown) => {
          const p = (raw as { dataIndex: number }[])[0]
          const r = rows[p.dataIndex]
          if (!r || r.level === null) return ''
          const pct = capacity ? ` (${fmtNumber((r.level / capacity) * 100)} %)` : ''
          return `<div class="tt"><div class="tt-head">${esc(labels[p.dataIndex])}</div>`
            + `<div class="tt-row"><span class="tt-name">${esc(t('fiche.level.level'))}</span><b>${r.estimated ? '≈ ' : ''}${fmtNumber(r.level)} ${esc(u)}${pct}</b></div></div>`
        },
      },
      xAxis: { type: 'category', data: rows.map((r) => r.t), boundaryGap: false, axisLine: { lineStyle: { color: k.line } }, axisTick: { show: false },
               axisLabel: { color: k.ink2, hideOverlap: true, margin: 10, formatter: (time: string) => labels[rows.findIndex((r) => r.t === time)] ?? '' } },
      yAxis: { type: 'value', min: 0, ...(capacity ? { max: capacity } : {}), name: u, nameTextStyle: { color: k.ink2, align: 'left', padding: [0, 0, 0, -4] },
               axisLabel: { color: k.ink2, formatter: (v: number) => fmtNumber(v) }, splitLine: { lineStyle: { color: k.line } } },
      series: [{
        type: 'line', name: t('fiche.level.level'), data: rows.map((r) => r.level), connectNulls: false, showSymbol: rows.length <= 48, symbolSize: 5,
        lineStyle: { color: k.accent, width: 2, type: estimated ? 'dashed' : 'solid' }, itemStyle: { color: k.accent },
        areaStyle: { color: k.accent, opacity: 0.1 },
        markLine: capacity ? { silent: true, symbol: 'none', label: { show: true, formatter: `${t('fiche.level.capacity')} ${fmtNumber(capacity)}`, color: k.ink2, position: 'insideEndTop' },
                               lineStyle: { color: k.muted, type: 'dashed' }, data: [{ yAxis: capacity }] } : undefined,
      }],
    }
  }, [rows, granularity, timezone, theme, t, u, estimated])

  useEffect(() => {
    if (!host.current || !withLevel) return
    const c = echarts.init(host.current, undefined, { renderer: 'canvas' })
    chart.current = c
    const ro = new ResizeObserver(() => c.resize())
    ro.observe(host.current)
    return () => { ro.disconnect(); c.dispose(); chart.current = null }
  }, [withLevel])
  useEffect(() => { chart.current?.setOption(option, true) }, [option, withLevel])

  if (q.isError) return <section className="chart-card"><ErrorText error={q.error} /></section>
  return (
    <section className="chart-card">
      <div className="card-head"><h2>{t('fiche.level.title')}{u ? ` · ${u}` : ''}{estimated ? ' ≈' : ''}</h2></div>
      {q.isLoading ? <p className="muted">{t('app.loading.title')}</p>
        : withLevel ? <div ref={host} role="img" aria-label={t('fiche.level.title')} style={{ height: 280 }} />
        : <p className="muted">{t('fiche.level.empty')}</p>}
    </section>
  )
}
