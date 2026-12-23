import { BarChart, CustomChart, LineChart } from 'echarts/charts'
import { DataZoomComponent, GridComponent, LegendComponent, TooltipComponent } from 'echarts/components'
import * as echarts from 'echarts/core'
import { CanvasRenderer } from 'echarts/renderers'
import { useEffect, useMemo, useRef, useState } from 'react'
import { useT } from '../../i18n'
import { fmtNumber, prettyUnit } from '../../lib/format'
import { fmtBucket } from '../../lib/time'
import type { ResolvedTheme } from '../../state/theme'
import type { LayerModel, Mode } from './buildLayers'
import { CHART_INK } from './palette'
import { hatchPattern } from './hatch'

echarts.use([BarChart, LineChart, CustomChart, GridComponent, TooltipComponent, LegendComponent, DataZoomComponent, CanvasRenderer])

export type ChartStyle = 'area' | 'bar'

interface Props {
  model: LayerModel
  granularity: string
  timezone: string
  style: ChartStyle
  mode: Mode
  theme: ResolvedTheme
  /**
   * Ce que chaque barre contient vraiment, en heures. `present` : avec une valeur à dessiner (0 = barre vide) ; `covered` : complètes
   * (en euros : tous les flux ont un prix) ; `expected` : attendues ; `measured` : mesurées (distingue « pas de mesures » de « pas de
   * prix »). Absent : rien à signaler.
   */
  fill?: { present: number[]; covered: number[]; expected: number[]; measured: number[]; closed?: boolean[] }
}

/** Opacité des fonds : usine fermée, aucune valeur. La légende sous le graphique reprend les mêmes. */
const SHADE = { closed: 0.18, empty: 0.07 }

interface TipParam { seriesName: string; value: number; color: string }

const esc = (s: string) => s.replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]!)

export function LayersChart({ model, granularity, timezone, style, mode, theme, fill }: Props) {
  const t = useT()
  const host = useRef<HTMLDivElement>(null)
  const chart = useRef<echarts.ECharts | null>(null)

  const [width, setWidth] = useState(0)
  // Une barre de moins de 10 px n'a pas de bordure : elle la hacherait ou l'effacerait. (~60 px pour l'axe, 18 % d'écart entre barres.)
  const bordered = style === 'bar' && ((width - 60) / Math.max(model.times.length, 1)) * 0.82 >= 10

  useEffect(() => {
    if (!host.current) return
    const c = echarts.init(host.current, undefined, { renderer: 'canvas' })
    chart.current = c
    const ro = new ResizeObserver(([entry]) => { c.resize(); setWidth(entry.contentRect.width) })
    ro.observe(host.current)
    return () => { ro.disconnect(); c.dispose(); chart.current = null }
  }, [])

  const option = useMemo(() => {
    const k = CHART_INK[theme]
    const unit = prettyUnit(model.unit)
    const raw = model.times.map((t) => fmtBucket(t, granularity, timezone))
    // Le dimanche du passage à l'heure d'hiver, 02 h existe deux fois : on distingue les deux.
    const labels = raw.map((l, i) => (raw.indexOf(l) !== i || raw.lastIndexOf(l) !== i ? `${l} (${t(raw.indexOf(l) === i ? 'time.summer' : 'time.winter')})` : l))
    const zoom = model.times.length > 36
    // Barre vide : rien à dessiner. Barre incomplète : une partie seulement de ses heures (sans objet au pas horaire).
    const isEmpty = (i: number) => fill !== undefined && fill.present[i] === 0
    const isPartial = (i: number) => fill !== undefined && fill.present[i] > 0 && fill.covered[i] < fill.expected[i]
    const position = new Map(model.times.map((time, i) => [time, i]))
    const emptyLabel = (i: number) => t(fill!.measured[i] > 0 ? 'chart.noPrice' : 'chart.noData')
    const partialLabel = (i: number) => t('chart.partial', { n: fill!.covered[i], total: fill!.expected[i] })
        // Barre entièrement hors des heures d'ouverture : fond grisé et mention sous la date (au pas du jour ou plus).
    const isClosed = (i: number) => fill?.closed?.[i] === true
    const shaded = model.times.map((_, i) => i).filter((i) => isEmpty(i) || isClosed(i))
    // « Non attribué » : hachures, pour ne jamais passer pour un équipement.
    const patterns = new Map(model.layers.filter((l) => l.unattributed).map((l) => [l.key, hatchPattern(l.color, window.devicePixelRatio || 1)]))
    const fmtTip = (raw: unknown): string => {
      const params = (raw as (TipParam & { dataIndex: number; seriesType?: string })[]).filter((p) => p.seriesType !== 'custom')
      if (!params.length) return ''
      const rows = params.filter((p) => typeof p.value === 'number' && p.value !== 0).sort((a, b) => Math.abs(b.value) - Math.abs(a.value))
      const line = (p: TipParam) =>
        `<div class="tt-row"><span class="tt-sw" style="background:${p.color}"></span><span class="tt-name">${esc(p.seriesName)}</span><b>${fmtNumber(Math.abs(p.value))} ${unit}</b></div>`
      const group = (title: string, items: TipParam[]) => {
        if (items.length === 0) return ''
        const total = items.reduce((a, p) => a + Math.abs(p.value), 0)
        return `<div class="tt-group"><span>${title}</span><b>${fmtNumber(total)} ${unit}</b></div>${items.map(line).join('')}`
      }
      const at = params[0].dataIndex
      const state = isEmpty(at) ? emptyLabel(at).replace('\n', ' ') : isPartial(at) ? partialLabel(at) : ''
      let html = `<div class="tt"><div class="tt-head">${esc(labels[at] ?? '')}${state ? ` · ${esc(state)}` : ''}</div>`
      if (isEmpty(at)) return `${html}</div>`
      if (mode === 'balance') {
        html += group(t('io.output'), rows.filter((p) => p.value > 0)) + group(t('io.input'), rows.filter((p) => p.value < 0))
      } else {
        html += rows.map(line).join('')
        html += `<div class="tt-group"><span>${esc(t('chart.total'))}</span><b>${fmtNumber(rows.reduce((a, p) => a + Math.abs(p.value), 0))} ${unit}</b></div>`
      }
      return `${html}</div>`
    }
    return {
      animation: model.times.length * model.layers.length < 4000,
      animationDuration: 300,
      backgroundColor: 'transparent',
      textStyle: { fontFamily: "'IBM Plex Sans', system-ui, sans-serif", color: k.ink2 },
      // Le graphique est un canvas : sa description accessible est l'aria-label traduit du conteneur (l'aria d'ECharts parle anglais).
      aria: { enabled: false },
      grid: { left: 4, right: 18, top: 44, bottom: zoom ? 62 : 14, containLabel: true },
      legend: {
        data: model.layers.map((l) => l.name),
        type: 'scroll', top: 0, left: 0, right: 0, itemWidth: 12, itemHeight: 12, itemGap: 16, icon: 'roundRect',
        textStyle: { color: k.ink, fontSize: 13 }, pageIconColor: k.ink2, pageIconInactiveColor: k.muted, pageTextStyle: { color: k.ink2 },
      },
      tooltip: {
        trigger: 'axis', confine: true, backgroundColor: k.surface, borderColor: k.line, borderWidth: 1, padding: 0,
        extraCssText: 'box-shadow:0 6px 24px rgba(0,0,0,.18);border-radius:8px;', textStyle: { color: k.ink },
        axisPointer: { type: style === 'bar' ? 'shadow' : 'line', lineStyle: { color: k.muted, width: 1 }, shadowStyle: { color: 'rgba(120,130,140,.12)' } },
        formatter: fmtTip,
      },
      xAxis: {
        // Les catégories sont les clés (uniques) des barres : avec le zoom, l'index reçu par le formateur repart du début de la fenêtre.
        type: 'category', data: model.times, boundaryGap: style === 'bar',
        axisLine: { lineStyle: { color: mode === 'balance' ? k.muted : k.line } }, axisTick: { show: false },
        axisLabel: {
          color: k.ink2, hideOverlap: true, margin: 10,
          // Une barre incomplète le dit sous sa date (« 5 h/24 »).
          formatter: (time: string) => {
            const i = position.get(time)!
            if (granularity === 'hour') return labels[i]
            return [labels[i], isPartial(i) ? partialLabel(i) : '', isClosed(i) ? t('chart.closed') : ''].filter(Boolean).join('\n')
          },
        },
        position: mode === 'balance' ? 'bottom' : 'bottom',
      },
      yAxis: {
        type: 'value',
        name: unit, nameTextStyle: { color: k.ink2, align: 'left', padding: [0, 0, 0, -4] },
        axisLabel: { color: k.ink2, formatter: (v: number) => fmtNumber(Math.abs(v)) },
        splitLine: { lineStyle: { color: k.line } },
      },
      dataZoom: zoom
        ? [
            { type: 'inside', zoomOnMouseWheel: 'ctrl', moveOnMouseMove: true },
            { type: 'slider', height: 22, bottom: 8, borderColor: k.line, backgroundColor: 'transparent', fillerColor: 'rgba(29,78,137,.14)',
              dataBackground: { lineStyle: { color: k.line }, areaStyle: { color: k.line } }, handleStyle: { color: k.accent, borderColor: k.accent },
              textStyle: { color: k.ink2 }, brushSelect: false, labelFormatter: (i: number) => labels[i] ?? '' },
          ]
        : [],
      series: [
        ...model.layers.map((l) => {
          const pattern = patterns.get(l.key)
          const paint = pattern ?? l.color
          return {
            name: l.name,
            type: style === 'bar' ? 'bar' : 'line',
            stack: 'layers',
            // Sans mesure il n'y a pas de valeur (ni 0 ni trait qui descend à 0) ; une barre incomplète est atténuée.
            data: l.values.map((v, i) => (isEmpty(i) ? null : style === 'bar' && granularity !== 'hour' && isPartial(i) ? { value: v, itemStyle: { opacity: 0.55 } } : v)),
            symbol: 'none',
            smooth: false,
            color: l.color,
            itemStyle: { color: paint, borderColor: k.surface, borderWidth: bordered ? 1.5 : 0 },
            lineStyle: { width: 1.5, color: l.color },
            areaStyle: style === 'area' ? { color: paint, opacity: 0.86 } : undefined,
            barCategoryGap: '18%',
            emphasis: { focus: 'series', lineStyle: { width: 2 } },
          }
        }),
        ...(shaded.length > 0
          ? [{
              type: 'custom', silent: true, z: 0, animation: false,
              data: shaded.map((i) => [i, 0]),
              encode: { x: 0, y: 1 },
              renderItem: (params: { coordSys: unknown }, api: { value: (d: number) => number; coord: (v: number[]) => number[]; size: (v: number[]) => number[] }) => {
                const grid = params.coordSys as { x: number; y: number; width: number; height: number }
                const x = api.coord([api.value(0), 0])[0]
                const width = api.size([1, 0])[0]
                // Bords arrondis au pixel : deux cases voisines se touchent sans se recouvrir, une fermeture est une seule bande unie.
                const left = Math.max(Math.round(x - width / 2), grid.x)
                const right = Math.min(Math.round(x + width / 2), grid.x + grid.width)
                const rect = { type: 'rect', shape: { x: left, y: grid.y, width: Math.max(right - left, 0), height: grid.height }, style: { fill: k.muted, opacity: isClosed(api.value(0)) ? SHADE.closed : SHADE.empty } }
                const text = { type: 'text', style: { text: emptyLabel(api.value(0)), x, y: grid.y + grid.height / 2, fill: k.muted, align: 'center', verticalAlign: 'middle', fontSize: 11 } }
                return { type: 'group', children: isEmpty(api.value(0)) && width >= 56 ? [rect, text] : [rect] }
              },
            }]
          : []),
      ],
    }
  }, [model, granularity, timezone, style, mode, theme, fill, bordered, t])

  useEffect(() => {
    chart.current?.setOption(option, { notMerge: true })
  }, [option])

  const closedShown = fill?.closed?.some(Boolean) === true
  const emptyShown = fill !== undefined && fill.present.some((n, i) => n === 0 && !fill.closed?.[i])
  const key = (opacity: number, label: string) => (
    <span className="shade-key"><i style={{ background: CHART_INK[theme].muted, opacity }} aria-hidden="true" />{label}</span>
  )

  return (
    <>
    <div className={`chart-wrap${model.times.length > 36 ? ' has-zoom' : ''}`}>
      <div ref={host} className="chart" role="img" aria-label={t('chart.aria')} />
      {mode === 'balance' && model.layers.length > 0 && (
        <>
          <span className="axis-tag tag-top">▲ {t('io.output')}</span>
          <span className="axis-tag tag-bottom">▼ {t('io.input')}</span>
        </>
      )}
    </div>
    {(closedShown || emptyShown) && (
      <p className="muted gap-help">
        {closedShown && key(SHADE.closed, t('cons.legend.closed'))}
        {emptyShown && key(SHADE.empty, t('cons.legend.empty'))}
      </p>
    )}
    </>
  )
}
