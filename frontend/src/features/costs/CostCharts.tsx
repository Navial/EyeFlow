import { BarChart, LineChart } from 'echarts/charts'
import { GridComponent, LegendComponent, TooltipComponent } from 'echarts/components'
import * as echarts from 'echarts/core'
import { CanvasRenderer } from 'echarts/renderers'
import { useEffect, useMemo, useRef } from 'react'
import { useT } from '../../i18n'
import { fmtMoney } from '../../lib/format'
import { fmtBucket } from '../../lib/time'
import type { ResolvedTheme } from '../../state/theme'
import { CATEGORICAL, CHART_INK } from '../layers/palette'
import type { CompareModel, MachineCost, StackModel } from './model'

echarts.use([BarChart, LineChart, GridComponent, TooltipComponent, LegendComponent, CanvasRenderer])

const esc = (s: string) => s.replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]!)

/** Un graphique ECharts qui se redimensionne avec son conteneur et se redessine quand `option` change. */
function useEchart(option: echarts.EChartsCoreOption, label: string) {
  const host = useRef<HTMLDivElement>(null)
  const chart = useRef<echarts.ECharts | null>(null)
  useEffect(() => {
    if (!host.current) return
    const c = echarts.init(host.current, undefined, { renderer: 'canvas' })
    chart.current = c
    const ro = new ResizeObserver(() => c.resize())
    ro.observe(host.current)
    return () => { ro.disconnect(); c.dispose(); chart.current = null }
  }, [])
  useEffect(() => { chart.current?.setOption(option, { notMerge: true }) }, [option])
  return <div ref={host} className="chart" role="img" aria-label={label} />
}

const baseOption = (theme: ResolvedTheme) => {
  const k = CHART_INK[theme]
  return {
    k,
    animationDuration: 300,
    backgroundColor: 'transparent',
    textStyle: { fontFamily: "'IBM Plex Sans', system-ui, sans-serif", color: k.ink2 },
    aria: { enabled: false },
    tooltip: {
      confine: true, backgroundColor: k.surface, borderColor: k.line, borderWidth: 1, padding: 0,
      extraCssText: 'box-shadow:0 6px 24px rgba(0,0,0,.18);border-radius:8px;', textStyle: { color: k.ink },
    },
  }
}

interface TipParam { seriesName: string; value: number; color: string; dataIndex: number }
const row = (color: string, name: string, value: string) =>
  `<div class="tt-row"><span class="tt-sw" style="background:${color}"></span><span class="tt-name">${esc(name)}</span><b>${value}</b></div>`

/** Facture par période, empilée par ressource ; l'injection (revenu) descend sous zéro. */
export function BillChart({ model, granularity, timezone, currency, theme }: {
  model: StackModel; granularity: string; timezone: string; currency: string; theme: ResolvedTheme
}) {
  const t = useT()
  const option = useMemo(() => {
    const { k, ...base } = baseOption(theme)
    const labels = model.times.map((x) => fmtBucket(x, granularity, timezone))
    return {
      ...base,
      grid: { left: 4, right: 18, top: 44, bottom: 14, containLabel: true },
      legend: { type: 'scroll', top: 0, left: 0, right: 0, itemWidth: 12, itemHeight: 12, itemGap: 16, icon: 'roundRect', textStyle: { color: k.ink, fontSize: 13 } },
      tooltip: {
        ...base.tooltip, trigger: 'axis', axisPointer: { type: 'shadow', shadowStyle: { color: 'rgba(120,130,140,.12)' } },
        formatter: (raw: unknown) => {
          const ps = (raw as TipParam[]).filter((p) => p.value !== 0).sort((a, b) => Math.abs(b.value) - Math.abs(a.value))
          if (!ps.length) return ''
          const net = ps.reduce((a, p) => a + p.value, 0)
          return `<div class="tt"><div class="tt-head">${esc(labels[ps[0].dataIndex] ?? '')}</div>${ps.map((p) => row(p.color, p.seriesName, fmtMoney(p.value, currency))).join('')}`
            + `<div class="tt-group"><span>${esc(t('costs.net'))}</span><b>${fmtMoney(net, currency)}</b></div></div>`
        },
      },
      xAxis: { type: 'category', data: labels, axisLine: { lineStyle: { color: k.muted } }, axisTick: { show: false }, axisLabel: { color: k.ink2, hideOverlap: true, margin: 10 } },
      yAxis: { type: 'value', axisLabel: { color: k.ink2, formatter: (v: number) => fmtMoney(v, currency) }, splitLine: { lineStyle: { color: k.line } } },
      series: model.series.map((s) => ({
        name: s.name, type: 'bar', stack: 'bill', data: s.values, color: s.color, barCategoryGap: '22%',
        itemStyle: { color: s.color, borderColor: k.surface, borderWidth: 1.5 }, emphasis: { focus: 'series' },
      })),
    }
  }, [model, granularity, timezone, currency, theme, t])
  return useEchart(option, t('costs.chart.bill.aria'))
}

/** Écart cumulé de chaque contrat avec la référence : sous zéro = économie accumulée depuis le début de la période. */
export function CompareChart({ model, labelOf, granularity, timezone, currency, theme }: {
  model: CompareModel; labelOf: (scenario: string) => string; granularity: string; timezone: string; currency: string; theme: ResolvedTheme
}) {
  const t = useT()
  const option = useMemo(() => {
    const { k, ...base } = baseOption(theme)
    const labels = model.times.map((x) => fmtBucket(x, granularity, timezone))
    const colors = CATEGORICAL[theme]
    const signed = (v: number) => `${v > 0 ? '+' : v < 0 ? '−' : ''}${fmtMoney(Math.abs(v), currency)}`
    return {
      ...base,
      grid: { left: 4, right: 18, top: 44, bottom: 14, containLabel: true },
      legend: { top: 0, left: 0, itemWidth: 14, itemHeight: 3, itemGap: 18, textStyle: { color: k.ink, fontSize: 13 } },
      tooltip: {
        ...base.tooltip, trigger: 'axis', axisPointer: { type: 'line', lineStyle: { color: k.muted, width: 1 } },
        formatter: (raw: unknown) => {
          const ps = (raw as TipParam[]).slice().sort((a, b) => a.value - b.value)
          if (!ps.length) return ''
          return `<div class="tt"><div class="tt-head">${esc(labels[ps[0].dataIndex] ?? '')}</div>${ps.map((p) => row(p.color, p.seriesName, signed(p.value))).join('')}</div>`
        },
      },
      xAxis: { type: 'category', data: labels, boundaryGap: false, axisLine: { show: false }, axisTick: { show: false }, axisLabel: { color: k.ink2, hideOverlap: true, margin: 10 } },
      yAxis: { type: 'value', axisLabel: { color: k.ink2, formatter: (v: number) => signed(v) }, splitLine: { lineStyle: { color: k.line } } },
      series: model.gap.map((c, i) => ({
        name: labelOf(c.scenario), type: 'line', data: c.values, symbol: 'none', color: colors[(i + 1) % colors.length],
        lineStyle: { width: 2.5, color: colors[(i + 1) % colors.length] }, emphasis: { focus: 'series' },
        // La référence est la ligne zéro : au-dessus, le contrat coûte plus cher ; en dessous, il fait économiser.
        markLine: i === 0 ? { silent: true, symbol: 'none', label: { show: false }, lineStyle: { color: k.muted, width: 1.5, type: 'solid' }, data: [{ yAxis: 0 }] } : undefined,
      })),
    }
  }, [model, labelOf, granularity, timezone, currency, theme, t])
  return useEchart(option, t('costs.chart.compare.aria'))
}

/** Coût de la consommation de chaque machine, en barres horizontales ; la couleur de chaque segment est celle de sa ressource. */
export function MachineChart({ machines, looks, currency, theme }: {
  machines: MachineCost[]; looks: Map<string, { name: string; color: string }>; currency: string; theme: ResolvedTheme
}) {
  const t = useT()
  const option = useMemo(() => {
    const { k, ...base } = baseOption(theme)
    const resources = [...new Set(machines.flatMap((m) => m.byResource.map((r) => r.resource)))]
    const names = machines.map((m) => m.name)
    return {
      ...base,
      grid: { left: 4, right: 24, top: 40, bottom: 10, containLabel: true },
      legend: { type: 'scroll', top: 0, left: 0, right: 0, itemWidth: 12, itemHeight: 12, itemGap: 16, icon: 'roundRect', textStyle: { color: k.ink, fontSize: 13 } },
      tooltip: {
        ...base.tooltip, trigger: 'axis', axisPointer: { type: 'shadow', shadowStyle: { color: 'rgba(120,130,140,.12)' } },
        formatter: (raw: unknown) => {
          const ps = (raw as TipParam[]).filter((p) => p.value > 0).sort((a, b) => b.value - a.value)
          if (!ps.length) return ''
          return `<div class="tt"><div class="tt-head">${esc(names[ps[0].dataIndex] ?? '')}</div>${ps.map((p) => row(p.color, p.seriesName, fmtMoney(p.value, currency))).join('')}`
            + `<div class="tt-group"><span>${esc(t('chart.total'))}</span><b>${fmtMoney(ps.reduce((a, p) => a + p.value, 0), currency)}</b></div></div>`
        },
      },
      xAxis: { type: 'value', splitNumber: 3, axisLabel: { color: k.ink2, hideOverlap: true, formatter: (v: number) => fmtMoney(v, currency) }, splitLine: { lineStyle: { color: k.line } } },
      yAxis: { type: 'category', inverse: true, data: names, axisLine: { lineStyle: { color: k.line } }, axisTick: { show: false }, axisLabel: { color: k.ink, width: 140, overflow: 'truncate' } },
      series: resources.map((code) => ({
        name: looks.get(code)?.name ?? code, type: 'bar', stack: 'machine', barCategoryGap: '30%', color: looks.get(code)?.color ?? '#8a95a1',
        itemStyle: { color: looks.get(code)?.color ?? '#8a95a1', borderColor: k.surface, borderWidth: 1.5 }, emphasis: { focus: 'series' },
        data: machines.map((m) => m.byResource.find((r) => r.resource === code)?.cost ?? 0),
      })),
    }
  }, [machines, looks, currency, theme, t])
  return useEchart(option, t('costs.chart.machines.aria'))
}
