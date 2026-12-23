import { LineChart } from 'echarts/charts'
import { GridComponent, MarkAreaComponent, MarkLineComponent, MarkPointComponent, TooltipComponent } from 'echarts/components'
import * as echarts from 'echarts/core'
import { CanvasRenderer } from 'echarts/renderers'
import { useEffect, useMemo, useRef } from 'react'
import { useStockLevel } from '../../api/queries'
import { useAuth } from '../../auth/AuthContext'
import { canSeeCosts } from '../../auth/model'
import { ErrorText } from '../../components/ErrorText'
import { useT } from '../../i18n'
import { fmtNumber, prettyUnit } from '../../lib/format'
import { fmtBucket } from '../../lib/time'
import { fmtInstant } from '../admin/model'
import type { ResolvedTheme } from '../../state/theme'
import { CHART_INK } from '../layers/palette'
import { useRefills } from './hooks'
import { buildAxis, currentHour } from '../layers/buckets'
import { alignLevels, gapRuns, refillMarks, splitEstimated } from './stockLevel'

echarts.use([LineChart, GridComponent, TooltipComponent, MarkLineComponent, MarkPointComponent, MarkAreaComponent, CanvasRenderer])

const esc = (s: string) => s.replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]!)

/**
 * Courbe du niveau d'un stock sur la période de la fiche : niveau en fin d'heure (ou de jour) relevé par le capteur de niveau, déduit (« ≈ ») ou calculé.
 * Les pleins (détectés ou livrés) sont marqués d'un repère « +quantité ». Une période sans niveau n'est pas dessinée à zéro : le trou reste un trou. La capacité du stock est tracée en pointillés quand elle est connue.
 */
export function StockLevelCard({ entity, period, timezone, theme, unit }: {
  entity: string; period: { from: string; to: string; days: number }; timezone: string; theme: ResolvedTheme; unit: (resource: string) => string
}) {
  const t = useT()
  // Le niveau est relevé à l'heure : on le montre heure par heure jusqu'à 7 jours, puis jour par jour.
  const granularity = period.days <= 7 ? 'hour' : 'day'
  const until = currentHour()
  const axis = useMemo(() => buildAxis(period, granularity, timezone, until), [period, granularity, timezone, until])
  const q = useStockLevel(entity, period.from, period.to, granularity)
  // Les pleins (prix compris) sont réservés à `finance.read` : sans ce droit la courbe est la même, sans repères.
  const refills = useRefills(canSeeCosts(useAuth().state)).data?.rows
  const host = useRef<HTMLDivElement>(null)
  const chart = useRef<echarts.ECharts | null>(null)
  const data = q.data?.rows
  const resource = q.data?.meta.resource ?? data?.[0]?.resource ?? ''
  // La période choisie reste entière : une case sans relevé reste vide, jamais à zéro.
  const rows = useMemo(() => alignLevels(axis, data ?? [], granularity), [axis, data, granularity])
  const withLevel = rows.some((r) => r.level !== null)
  const known = rows.filter((r) => r.level !== null).length
  const firstKnown = rows.findIndex((r) => r.level !== null)
  const u = prettyUnit(unit(resource))
  const estimated = rows.some((r) => r.level !== null && r.estimated)
  const split = useMemo(() => splitEstimated(rows), [rows])
  const marks = useMemo(() => refillMarks(rows, refills ?? [], entity, resource, granularity), [rows, refills, entity, resource, granularity])

  const option = useMemo(() => {
    const k = CHART_INK[theme]
    const labels = axis.times.map((time) => fmtBucket(time, granularity, timezone))
    const gaps = gapRuns(rows.map((r) => r.level)).filter(([a, b]) => b - a + 1 >= Math.max(2, rows.length * 0.04))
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
          const mark = marks.find((m) => m.index === p.dataIndex)
          return `<div class="tt"><div class="tt-head">${esc(labels[p.dataIndex])}</div>`
            + `<div class="tt-row"><span class="tt-name">${esc(t('fiche.level.level'))}</span><b>${r.estimated ? '≈ ' : ''}${fmtNumber(r.level)} ${esc(u)}${pct}</b></div>`
            + (r.estimated && r.since ? `<div class="tt-row"><span class="tt-name">${esc(t('fiche.level.lastReading', { when: fmtInstant(r.since, timezone) }))}</span></div>` : '')
            + (mark ? `<div class="tt-row"><span class="tt-name">${esc(t('fiche.level.refill'))}</span><b>+${fmtNumber(mark.quantity)} ${esc(u)}</b></div>` : '') + '</div>'
        },
      },
      xAxis: { type: 'category', data: axis.times, boundaryGap: false, axisLine: { lineStyle: { color: k.line } }, axisTick: { show: false },
               axisLabel: { color: k.ink2, hideOverlap: true, margin: 10, formatter: (time: string) => labels[axis.times.indexOf(time)] ?? '' } },
      yAxis: { type: 'value', min: 0, ...(capacity ? { max: capacity } : {}), name: u, nameTextStyle: { color: k.ink2, align: 'left', padding: [0, 0, 0, -4] },
               axisLabel: { color: k.ink2, formatter: (v: number) => fmtNumber(v) }, splitLine: { lineStyle: { color: k.line } } },
      series: [{
        type: 'line', name: t('fiche.level.level'), data: split.measured, connectNulls: false, showSymbol: rows.length <= 48, symbolSize: 5,
        lineStyle: { color: k.accent, width: 2 }, itemStyle: { color: k.accent },
        areaStyle: { color: k.accent, opacity: 0.1 },
        markArea: gaps.length === 0 ? undefined : {
          silent: true, itemStyle: { color: k.line, opacity: 0.55 }, label: { show: true, color: k.ink2, fontSize: 12, position: 'inside', formatter: t('fiche.level.noReading') },
          data: gaps.map(([a, b]) => [{ xAxis: axis.times[a] }, { xAxis: axis.times[b] }]),
        },
        markPoint: marks.length === 0 ? undefined : {
          symbol: 'circle', symbolSize: 11, itemStyle: { color: k.accent, borderColor: k.surface, borderWidth: 2 },
          label: { show: true, position: 'top', distance: 6, color: k.ink, fontWeight: 600, fontSize: 12, formatter: (p: { data: { quantity: number } }) => `+${fmtNumber(p.data.quantity)} ${u}` },
          data: marks.map((m) => ({ coord: [rows[m.index].t, m.level], quantity: m.quantity })),
        },
        markLine: capacity ? { silent: true, symbol: 'none', label: { show: true, formatter: `${t('fiche.level.capacity')} ${fmtNumber(capacity)}`, color: k.ink2, position: 'insideEndTop' },
                               lineStyle: { color: k.muted, type: 'dashed' }, data: [{ yAxis: capacity }] } : undefined,
      }, ...(split.estimated.some((v) => v !== null) ? [{
        // Heures estimées (≈) : pointillés.
        type: 'line', name: t('fiche.level.level'), data: split.estimated, connectNulls: false, showSymbol: rows.length <= 48, symbolSize: 5,
        lineStyle: { color: k.accent, width: 2, type: 'dashed' }, itemStyle: { color: k.accent, opacity: 0.7 }, areaStyle: { color: k.accent, opacity: 0.1 },
      }] : [])],
    }
  }, [rows, split, axis, granularity, timezone, theme, t, u, marks])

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
      <div className="card-head"><h2>{t('fiche.level.title')}{u ? ` · ${u}` : ''}{estimated && withLevel ? ' ≈' : ''}</h2></div>
      {q.isLoading ? <p className="muted">{t('app.loading.title')}</p>
        : withLevel ? <div ref={host} role="img" aria-label={t('fiche.level.title')} style={{ height: 280 }} />
        : <p className="muted">{t('fiche.level.empty')}</p>}
      {withLevel && rows.some((r) => r.estimated && r.since) && <p className="muted gap-help">{t('fiche.level.dashed')}</p>}
      {withLevel && known < rows.length && (
        <p className="muted gap-help">
          {[firstKnown > 0 ? t('fiche.level.noDataBefore', { when: fmtBucket(axis.times[firstKnown], granularity, timezone) }) : '', t('fiche.level.known', { n: known, total: rows.length })]
            .filter(Boolean).map((x) => (x.endsWith('.') ? x : `${x}.`)).join(' ')}
        </p>
      )}
    </section>
  )
}
