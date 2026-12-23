import { useMemo } from 'react'
import { useT } from '../../../i18n'
import { fmtExact, fmtQty } from '../../../lib/format'
import { fmtDay, zonedParts } from '../../../lib/time'
import type { ResolvedTheme } from '../../../state/theme'
import { baseOption, esc, row, useEchart } from '../../costs/CostCharts'
import { CATEGORICAL } from '../../layers/palette'
import type { ChartModel } from './model'
import { hourText } from './parts'

/**
 * Courbe de la période, heure par heure. Un trou est un trou de la ligne (jamais zéro). Les heures corrigées sont des points pleins,
 * les valeurs suspectes des losanges : la forme porte le sens, pas seulement la couleur.
 */
export function DataChart({ model, unit, timezone, theme }: { model: ChartModel; unit: string; timezone: string; theme: ResolvedTheme }) {
  const t = useT()
  const option = useMemo(() => {
    const { k, ...base } = baseOption(theme)
    const [main, corrected, suspect] = CATEGORICAL[theme]
    const midnight = (i: number) => zonedParts(Date.parse(model.times[i]), timezone).h === 0
    const labels = model.times.map((x) => hourText(x, timezone))
    return {
      ...base,
      grid: { left: 4, right: 12, top: 12, bottom: 8, containLabel: true },
      tooltip: {
        ...base.tooltip, trigger: 'axis',
        formatter: (raw: unknown) => {
          const ps = raw as { dataIndex: number }[]
          const i = ps[0]?.dataIndex ?? 0
          const v = model.values[i]
          const flag = model.corrected[i] !== null ? t('dataview.state.corrected') : model.suspect[i] !== null ? t('dataview.state.suspect') : ''
          return `<div class="tt"><div class="tt-head">${esc(labels[i] ?? '')}</div>${row(main, unit, v === null ? '—' : esc(fmtQty(v, unit)))}${flag ? `<div class="prov-tt-note">${esc(flag)}</div>` : ''}</div>`
        },
      },
      xAxis: {
        type: 'category', data: labels, boundaryGap: false, axisLine: { lineStyle: { color: k.muted } }, axisTick: { show: false },
        axisLabel: { color: k.ink2, hideOverlap: true, margin: 8, interval: (i: number) => midnight(i), formatter: (_v: string, i: number) => fmtDay(Date.parse(model.times[i]), timezone) },
      },
      yAxis: { type: 'value', axisLabel: { color: k.ink2, formatter: fmtExact }, splitLine: { lineStyle: { color: k.line } } },
      series: [
        { name: unit, type: 'line', data: model.values, showSymbol: false, connectNulls: false, z: 3, color: main, itemStyle: { color: main }, lineStyle: { width: 2, color: main } },
        { name: t('dataview.state.corrected'), type: 'line', data: model.corrected, symbol: 'circle', symbolSize: 9, z: 5, color: corrected, itemStyle: { color: corrected, borderColor: k.surface, borderWidth: 1 }, lineStyle: { width: 0, opacity: 0 }, tooltip: { show: false } },
        { name: t('dataview.state.suspect'), type: 'line', data: model.suspect, symbol: 'diamond', symbolSize: 11, z: 5, color: suspect, itemStyle: { color: suspect, borderColor: k.surface, borderWidth: 1 }, lineStyle: { width: 0, opacity: 0 }, tooltip: { show: false } },
      ],
    }
  }, [model, unit, timezone, theme, t])
  return useEchart(option, t('dataview.chart.aria'))
}
