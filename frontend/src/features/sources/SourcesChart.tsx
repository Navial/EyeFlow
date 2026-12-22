import { useMemo } from 'react'
import { useT } from '../../i18n'
import { fmtQty } from '../../lib/format'
import { fmtBucket, fmtDay, zonedParts } from '../../lib/time'
import type { ResolvedTheme } from '../../state/theme'
import { baseOption, esc, row, useEchart } from '../costs/CostCharts'
import { CATEGORICAL } from '../layers/palette'
import { comparisonStrokes, isLonePoint, type Comparison } from './model'

/**
 * Les sources d'un flux sur la période, une couleur par source. Trait ÉPAIS : la source que l'application utilise à cet instant ; POINTILLÉ : capteur silencieux
 * (moyenne entre deux lectures). Un instant sans valeur est un trou dans la ligne, jamais un zéro.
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
    const colors = comparison.series.map((s, i) => (s.code === '' ? k.ink : palette[i % palette.length]))
    // Case du jour incomplète (« 5 h/24 ») : un total partiel ne se lit pas comme une baisse. 23 h suffisent (changement d'heure).
    const partial = (h: number) => (granularity === 'day' && h > 0 && h < 23 ? ` <span class="tt-name">(${h} h/24)</span>` : '')
    // Étiquettes de l'axe : un repère par jour (minuit local) quand on lit heure par heure.
    const midnight = (i: number) => granularity === 'day' || zonedParts(Date.parse(comparison.times[i]), timezone).h === 0
    return {
      ...base,
      grid: { left: 4, right: 12, top: 44, bottom: 8, containLabel: true },
      legend: { type: 'scroll', data: comparison.series.map((s) => s.name), top: 0, left: 0, right: 0, itemWidth: 24, itemHeight: 8, itemGap: 12, textStyle: { color: k.ink, fontSize: 12 }, pageTextStyle: { color: k.ink2 }, pageIconColor: k.ink2 },
      tooltip: {
        ...base.tooltip, trigger: 'axis',
        formatter: (raw: unknown) => {
          const ps = raw as { dataIndex: number; seriesIndex: number }[]
          const i = ps[0]?.dataIndex ?? 0
          const lines = comparison.series.map((s, si) => {
            const v = s.values[i]
            return row(colors[si], s.used[i] ? `${s.name} · ${t('sources.chart.used')}` : s.name, v === null || v === undefined ? '—' : `${s.gap[i] ? '≈ ' : ''}${esc(fmtQty(v, unit))}${partial(s.hours[i])}`)
          })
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
      // Même nom pour les tracés d'une source : un clic sur la légende les masque ensemble.
      series: comparison.series.flatMap((s, si) => comparisonStrokes(s).map((x) => ({
        name: s.name, type: 'line', data: x.values, connectNulls: false, symbol: 'circle', showSymbol: true, showAllSymbol: true,
        symbolSize: (_v: unknown, p: { dataIndex: number }) => (isLonePoint(x.values, p.dataIndex) ? (x.bold ? 8 : 5) : 0),
        z: x.bold ? 5 : 3, color: colors[si], itemStyle: { color: colors[si] },
        lineStyle: { width: x.bold ? 4 : 1.5, type: x.dashed ? 'dashed' : 'solid', color: colors[si] },
      }))),
    }
  }, [comparison, unit, timezone, theme, granularity])
  return useEchart(option, t('sources.chart.aria'))
}
