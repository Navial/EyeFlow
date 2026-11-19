/**
 * Option ECharts (série `sankey`) à partir du modèle de `buildSankey`. Séparé du composant pour rester lisible.
 *
 * - Liens : couleur de la ressource (éclaircie en thème sombre), pertes HACHURÉES (motif de rayures de la même couleur).
 * - Mode prix, ressource sans prix : ruban GRIS hachuré (largeur indicative), étiqueté « Aucun prix » au lieu d'une quantité.
 * - Nœuds : voisins gris neutre, machine en couleur d'accent, nœud de pertes hachuré avec un contour couleur « perte ».
 * - Étiquettes de nœuds tronquées (`overflow: truncate`) : le nom complet est dans l'infobulle et le tableau.
 * - Quantité écrite sur un lien seulement s'il est assez épais pour la porter (sinon : survol / toucher).
 * - Aucune infobulle ECharts : l'infobulle est un composant React (traduit, avec pictogrammes, thème par variables CSS).
 */
import type { EChartsCoreOption } from 'echarts/core'
import { fmtEstQty } from '../../lib/provenance'
import type { ResolvedTheme } from '../../state/theme'
import { CENTER_ID, estimateScale, estimateThickness, type SankeyModel } from './buildSankey'
import { CHART_INK } from './palette'

/** Couleur « perte » du contour des nœuds de pertes (même teinte que `--danger` du thème). */
export const LOSS_INK: Record<ResolvedTheme, string> = { light: '#b3261e', dark: '#f2877f' }
const NODE_NEUTRAL: Record<ResolvedTheme, string> = { light: '#8795a3', dark: '#6f7d8b' }
/** Épaisseur minimale (px) d'un lien pour y écrire sa quantité. */
export const MIN_LABEL_PX = 15
/** Épaisseur minimale (px) d'un lien de perte pour y dessiner des rayures. */
export const MIN_HATCH_PX = 7

export interface SankeyLayout {
  width: number
  /** Hauteur du conteneur (px) ; le diagramme occupe cette hauteur moins les marges. */
  height: number
  compact: boolean
  labelWidth: number
  nodeGap: number
  nodeWidth: number
  fontSize: number
}

export const MARGIN_Y = 8
const FONT = "'IBM Plex Sans', system-ui, sans-serif"

let measureCtx: CanvasRenderingContext2D | null | undefined
/** Largeur (px) d'un texte dans la police du diagramme ; estimation grossière hors navigateur (tests). */
export function textWidth(text: string, size: number, weight = 400): number {
  if (typeof document === 'undefined') return text.length * size * 0.58
  if (measureCtx === undefined) measureCtx = document.createElement('canvas').getContext('2d')
  if (!measureCtx) return text.length * size * 0.58
  measureCtx.font = `${weight} ${size}px ${FONT}`
  return measureCtx.measureText(text).width
}

/** Dimensions selon la largeur disponible (téléphone : étiquettes plus étroites, nœuds plus fins) et le nombre de nœuds par colonne. */
export function sankeyLayout(width: number, model: Pick<SankeyModel, 'nodes'>): SankeyLayout {
  const compact = width < 560
  const per = (side: string) => model.nodes.filter((n) => n.side === side).length
  const rows = Math.max(per('in'), per('out'), 1)
  // Peu de nœuds (un silo : une entrée, une sortie) : un diagramme moins haut, sinon un énorme bloc de couleur.
  const floor = rows <= 2 ? 240 : compact ? 300 : 320
  const height = Math.round(Math.min(compact ? 560 : 580, Math.max(floor, 80 + rows * (compact ? 46 : 44))))
  return {
    width, height, compact,
    labelWidth: Math.round(Math.min(200, Math.max(62, width * (compact ? 0.235 : 0.17)))),
    nodeGap: compact ? 12 : 16, nodeWidth: compact ? 14 : 18, fontSize: compact ? 11 : 12.5,
  }
}

/** Rayures diagonales de la couleur du lien sur un fond léger de la même couleur (pertes). Le motif suit la densité de pixels de l'écran. */
export function hatchPattern(color: string, dpr: number): { image: HTMLCanvasElement; repeat: 'repeat'; scaleX: number; scaleY: number } | string {
  if (typeof document === 'undefined') return color
  const size = 9, k = Math.max(1, dpr)
  const canvas = document.createElement('canvas')
  canvas.width = canvas.height = Math.round(size * k)
  const g = canvas.getContext('2d')
  if (!g) return color
  g.scale(k, k)
  g.globalAlpha = 0.2
  g.fillStyle = color
  g.fillRect(0, 0, size, size)
  g.globalAlpha = 0.95
  g.strokeStyle = color
  g.lineWidth = 2.6
  g.beginPath()
  // trois segments pour que le motif se raccorde d'une tuile à l'autre
  g.moveTo(-2, size + 2); g.lineTo(size + 2, -2)
  g.moveTo(-2, 2); g.lineTo(2, -2)
  g.moveTo(size - 2, size + 2); g.lineTo(size + 2, size - 2)
  g.stroke()
  return { image: canvas, repeat: 'repeat', scaleX: 1 / k, scaleY: 1 / k }
}

export interface OptionInput {
  model: SankeyModel
  theme: ResolvedTheme
  layout: SankeyLayout
  /** Couleur de ressource adaptée au thème. */
  tint: (color: string) => string
  dpr: number
  /** Texte d'un ruban sans prix (mode prix), écrit à la place d'une quantité. */
  noPriceLabel?: string
}

export function buildSankeyOption({ model, theme, layout, tint, dpr, noPriceLabel = '' }: OptionInput): EChartsCoreOption {
  const ink = CHART_INK[theme]
  const innerHeight = layout.height - 2 * MARGIN_Y
  const thickness = estimateThickness(model, innerHeight, layout.nodeGap)
  const { centerPx } = estimateScale(model, innerHeight, layout.nodeGap)
  const nodeName = new Map(model.nodes.map((n) => [n.id, n.name]))
  const patterns = new Map<string, ReturnType<typeof hatchPattern>>()
  const hatch = (color: string) => {
    let p = patterns.get(color)
    if (!p) patterns.set(color, (p = hatchPattern(color, dpr)))
    return p
  }
  const sideMargin = layout.labelWidth + 12
  const lineH = Math.round(layout.fontSize * 1.25)
  // Hauteur approximative (px) de chaque nœud voisin : somme de ses liens à l'échelle du diagramme.
  const { ky } = estimateScale(model, innerHeight, layout.nodeGap)
  const nodePx = new Map<string, number>()
  for (const l of model.links) {
    const id = l.direction === 'in' ? l.source : l.target
    nodePx.set(id, (nodePx.get(id) ?? 0) + l.value * ky)
  }

  const data = model.nodes.map((n) => {
    const center = n.id === CENTER_ID
    const label = center
      ? {
        position: 'inside', rotate: 90, color: theme === 'dark' ? '#0f1418' : '#ffffff', fontWeight: 600, fontSize: layout.fontSize,
        overflow: 'truncate', width: Math.max(40, centerPx - 14),
      }
      : {
        position: n.side === 'in' ? 'left' : 'right', color: ink.ink, fontSize: layout.fontSize, width: layout.labelWidth, distance: 6,
        // Un nœud assez haut a droit à deux lignes ; un nœud mince garde une ligne tronquée (…) pour ne pas empiéter sur ses voisins.
        // On ne casse que sur les espaces : si un mot entier ne tient pas dans la largeur, on tronque (jamais de coupure au milieu d'un mot).
        ...((nodePx.get(n.id) ?? 0) >= lineH * 2 + 4 && n.name.split(/\s+/).every((w) => textWidth(w, layout.fontSize) <= layout.labelWidth - 2)
          ? { overflow: 'break', lineOverflow: 'truncate', lineHeight: lineH, height: lineH * 2 }
          : { overflow: 'truncate' }),
      }
    const itemStyle = center
      ? { color: ink.accent, borderWidth: 0 }
      : n.lossOnly
        ? { color: hatch(LOSS_INK[theme]), borderColor: LOSS_INK[theme], borderWidth: 1.5, borderType: 'dashed' }
        : { color: NODE_NEUTRAL[theme], borderWidth: 0 }
    return {
      name: n.id, depth: n.side === 'in' ? 0 : n.side === 'center' ? 1 : 2, itemStyle, label,
      cursor: n.selectable ? 'pointer' : 'default',
    }
  })

  const links = model.links.map((l) => {
    const color = tint(model.resources.find((r) => r.code === l.resource)?.color ?? '#8a95a1')
    if (!l.priced) return { id: l.id, source: l.source, target: l.target, value: l.value, lineStyle: { color: hatch(NODE_NEUTRAL[theme]), opacity: 1 } }
    return {
      id: l.id, source: l.source, target: l.target, value: l.value,
      // Pertes : rayures de la couleur de la ressource ; trop mince pour des rayures lisibles (< 7 px), le lien devient un trait plein légèrement plus soutenu.
      lineStyle: l.isLoss
        ? ((thickness.get(l.id) ?? 0) < MIN_HATCH_PX ? { color, opacity: 0.9 } : { color: hatch(color), opacity: 1 })
        : { color, opacity: theme === 'dark' ? 0.62 : 0.55 },
    }
  })
  // Une quantité n'est écrite que sur un lien assez épais ET assez long (entre le nœud central et le nœud voisin) pour la porter ; sinon : survol, toucher, tableau.
  // trois colonnes de nœuds (entrées, machine, sorties) : un lien s'étend sur la moitié de la largeur libre entre elles
  const span = (layout.width - 2 * sideMargin - 3 * layout.nodeWidth) / 2
  const edgeFont = layout.fontSize - 0.5
  const edgeText = model.links.map((l) => {
    if ((thickness.get(l.id) ?? 0) < MIN_LABEL_PX) return ''
    const text = l.priced ? fmtEstQty(l.total, l.unit, l.estimatedShare) : noPriceLabel
    if (!text) return ''
    return textWidth(text, edgeFont, 500) + 18 <= span ? text : ''
  })

  return {
    animation: false,
    backgroundColor: 'transparent',
    textStyle: { fontFamily: FONT, color: ink.ink2 },
    // Canvas : sa description accessible est l'aria-label traduit du conteneur, et le tableau « Totaux » donne les mêmes flux.
    aria: { enabled: false },
    series: [{
      type: 'sankey',
      orient: 'horizontal',
      left: sideMargin, right: sideMargin, top: MARGIN_Y, bottom: MARGIN_Y,
      nodeWidth: layout.nodeWidth, nodeGap: layout.nodeGap,
      nodeAlign: 'justify',
      // 0 itération : on garde l'ordre voulu des nœuds (familles de ressources, pertes en bas) au lieu de laisser ECharts le réarranger.
      layoutIterations: 0,
      draggable: false,
      roam: false,
      lineStyle: { curveness: 0.5 },
      emphasis: { focus: 'adjacency', lineStyle: { opacity: 0.85 } },
      blur: { lineStyle: { opacity: 0.12 }, itemStyle: { opacity: 0.35 }, label: { opacity: 0.5 } },
      label: { fontSize: layout.fontSize, color: ink.ink, formatter: (p: { name: string }) => nodeName.get(p.name) ?? p.name },
      edgeLabel: {
        show: true, fontSize: edgeFont, color: ink.ink, fontWeight: 500,
        textBorderColor: ink.surface, textBorderWidth: 3,
        formatter: (p: { dataIndex: number }) => edgeText[p.dataIndex] ?? '',
      },
      data,
      links,
    }],
  }
}
