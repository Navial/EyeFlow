import { useMemo } from 'react'
import { useT } from '../../i18n'
import { fmtQty } from '../../lib/format'
import { fmtBucket, fmtDay, zonedParts } from '../../lib/time'
import type { ResolvedTheme } from '../../state/theme'
import { baseOption, esc, row, useEchart } from '../costs/CostCharts'
import { CATEGORICAL } from '../layers/palette'
import type { Comparison } from './model'

/** Styles de trait des sources : couleur ET style changent d'une série à l'autre (la référence, elle, est pleine, épaisse et de la couleur du texte). */
const LINE_STYLES = ['solid', 'dashed', 'dotted'] as const

/**
 * Référence et sources d'un flux sur la période, heure par heure. Un instant sans valeur est un trou dans la ligne, jamais un zéro.
 * Lisible en thème sombre (couleurs de la palette catégorielle, texte du thème) et sur téléphone (légende défilante, grille serrée).
 */
export function SourcesChart({ comparison, unit, timezone, theme, granularity }: {
  comparison: Comparison
  unit: string
  timezone: string
  theme: ResolvedTheme
  granularity: 'hour' | 'day'
}) {
  const t = useT()
  const option = useMemo(() => {
    const { k, ...base } = baseOption(theme)
    const palette = CATEGORICAL[theme]
    const labels = comparison.times.map((x) => fmtBucket(x, granularity, timezone))
    let n = 0
    const style = comparison.series.map((s) => {
      if (s.isReference) return { color: k.ink, type: 'solid' as const, width: 3 }
      const i = n++
      return { color: palette[i % palette.length], type: LINE_STYLES[i % LINE_STYLES.length], width: 2 }
    })
    // Étiquettes de l'axe : un repère par jour (minuit local) quand on lit heure par heure.
    const midnight = (i: number) => granularity === 'day' || zonedParts(Date.parse(comparison.times[i]), timezone).h === 0
    return {
      ...base,
      grid: { left: 4, right: 12, top: 44, bottom: 8, containLabel: true },
      legend: { type: 'scroll', top: 0, left: 0, right: 0, itemWidth: 24, itemHeight: 8, itemGap: 12, textStyle: { color: k.ink, fontSize: 12 }, pageTextStyle: { color: k.ink2 }, pageIconColor: k.ink2 },
      tooltip: {
        ...base.tooltip, trigger: 'axis',
        formatter: (raw: unknown) => {
          const ps = raw as { dataIndex: number; seriesIndex: number }[]
          const i = ps[0]?.dataIndex ?? 0
          const lines = comparison.series.map((s, si) => row(style[si].color, s.name, s.values[i] === null || s.values[i] === undefined ? '—' : esc(fmtQty(s.values[i], unit))))
          return `<div class="tt"><div class="tt-head">${esc(labels[i] ?? '')}</div>${lines.join('')}</div>`
        },
      },
      xAxis: {
        type: 'category', data: labels, boundaryGap: false, axisLine: { lineStyle: { color: k.muted } }, axisTick: { show: false },
        axisLabel: {
          color: k.ink2, hideOverlap: true, margin: 8, interval: (i: number) => midnight(i),
          formatter: (_v: string, i: number) => fmtDay(Date.parse(comparison.times[i]), timezone),
        },
      },
      yAxis: { type: 'value', scale: false, axisLabel: { color: k.ink2 }, splitLine: { lineStyle: { color: k.line } } },
      series: comparison.series.map((s, si) => ({
        name: s.name, type: 'line', data: s.values, showSymbol: false, connectNulls: false, symbol: 'circle', symbolSize: 5,
        z: s.isReference ? 5 : 3, color: style[si].color, itemStyle: { color: style[si].color },
        lineStyle: { width: style[si].width, type: style[si].type, color: style[si].color },
      })),
    }
  }, [comparison, unit, timezone, theme, granularity])
  return useEchart(option, t('sources.chart.aria'))
}
