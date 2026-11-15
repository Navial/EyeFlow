import { useMemo } from 'react'
import { useT } from '../../i18n'
import { fmtUnitPrice } from '../../lib/format'
import { fmtBucket } from '../../lib/time'
import type { ResolvedTheme } from '../../state/theme'
import type { PriceCurveRow } from '../../api/types'
import { baseOption, esc, row, useEchart } from '../costs/CostCharts'
import { curvePoints } from './model'

/**
 * Prix effectif d'une ligne de prix, jour par jour (moyenne ; les jours où le prix varie montrent aussi le minimum et le maximum).
 * Un jour sans aucune heure chiffrée est un TROU dans la courbe, jamais un zéro : un coût inconnu n'est pas un coût nul.
 */
export function PriceChart({ rows, currency, unit, color, timezone, theme }: {
  rows: readonly PriceCurveRow[]; currency: string; unit: string; color: string; timezone: string; theme: ResolvedTheme
}) {
  const t = useT()
  const option = useMemo(() => {
    const { k, ...base } = baseOption(theme)
    const pts = curvePoints(rows)
    const labels = pts.map((p) => fmtBucket(p.day, 'day', timezone))
    const varies = pts.some((p) => p.min !== null && p.max !== null && p.max - p.min > 1e-9)
    const line = (name: string, key: 'avg' | 'min' | 'max', dashed: boolean) => ({
      name, type: 'line', data: pts.map((p) => p[key]), showSymbol: pts.length < 40 && !dashed, connectNulls: false, symbolSize: 6,
      color: dashed ? k.muted : color, lineStyle: { width: dashed ? 1 : 2.5, type: dashed ? 'dashed' : 'solid', color: dashed ? k.muted : color }, itemStyle: { color: dashed ? k.muted : color },
    })
    return {
      ...base,
      grid: { left: 4, right: 18, top: varies ? 36 : 14, bottom: 14, containLabel: true },
      legend: varies ? { top: 0, left: 0, itemWidth: 18, itemHeight: 3, textStyle: { color: k.ink, fontSize: 13 } } : { show: false },
      tooltip: {
        ...base.tooltip, trigger: 'axis',
        formatter: (raw: unknown) => {
          const ps = raw as { dataIndex: number }[]
          const i = ps[0]?.dataIndex ?? 0
          const p = pts[i]
          const r = rows[i]
          if (!p || !r) return ''
          if (p.avg === null) return `<div class="tt"><div class="tt-head">${esc(labels[i])}</div><div class="tt-row">${esc(t('prices.chart.hole'))}</div></div>`
          const partial = r.priced_hours < r.hours ? `<div class="tt-row muted">${esc(t('prices.chart.partial', { n: r.priced_hours, total: r.hours }))}</div>` : ''
          return `<div class="tt"><div class="tt-head">${esc(labels[i])}</div>${row(color, t('prices.chart.avg'), fmtUnitPrice(p.avg, currency, unit))}`
            + (p.min !== null && p.max !== null && p.max - p.min > 1e-9 ? row(k.muted, t('prices.chart.min'), fmtUnitPrice(p.min, currency, unit)) + row(k.muted, t('prices.chart.max'), fmtUnitPrice(p.max, currency, unit)) : '')
            + `${partial}</div>`
        },
      },
      xAxis: { type: 'category', data: labels, boundaryGap: false, axisLine: { lineStyle: { color: k.muted } }, axisTick: { show: false }, axisLabel: { color: k.ink2, hideOverlap: true, margin: 10 } },
      yAxis: { type: 'value', scale: true, axisLabel: { color: k.ink2, formatter: (v: number) => fmtUnitPrice(v, currency, unit).split('/')[0] }, splitLine: { lineStyle: { color: k.line } } },
      series: varies ? [line(t('prices.chart.avg'), 'avg', false), line(t('prices.chart.min'), 'min', true), line(t('prices.chart.max'), 'max', true)] : [line(t('prices.chart.avg'), 'avg', false)],
    }
  }, [rows, currency, unit, color, timezone, theme, t])
  return useEchart(option, t('prices.chart.aria'))
}
