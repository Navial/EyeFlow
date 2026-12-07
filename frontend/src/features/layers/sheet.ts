/**
 * Fiche d'un équipement : ce qu'il a en Input et en Output, et son rendement. Calculs purs, à partir des séries HORAIRES de ses flux.
 * Rien n'est inventé : une valeur absente reste absente, et un rendement n'existe que pour une conversion déclarée dans la configuration.
 */
import type { SeriesFlow } from '../../api/types'
import type { Axis } from './buckets'
import { amountOf } from './figures'

export interface Line {
  flow: string
  /** L'autre bout du flux : l'origine d'un Input, la destination d'un Output. */
  neighbour: string
  /** Null : aucune valeur sur la période (ce n'est pas 0). */
  total: number | null
  /** Heures de la période qui ont une valeur : en dessous de la durée de la période, le total est partiel. */
  hours: number
  closed: number
  /** Part (0..1) issue de valeurs estimées. */
  estimated: number
  isLoss: boolean
  /** Livraison ou remplissage d'un stock : « usine fermée » n'y a pas le sens d'une consommation. */
  toStock: boolean
}

export interface Group {
  resource: string
  unit: string
  /** Somme des lignes qui ont une valeur ; null si aucune n'en a. */
  total: number | null
  closed: number
  estimated: number
  lines: Line[]
}

export interface SheetOptions {
  axis: Axis
  closed: ReadonlySet<number>
  hiddenEntities: ReadonlySet<string>
  showLosses: boolean
}

/** Les flux de l'équipement d'un côté, groupés par ressource (dans l'ordre de `order`), le plus gros flux d'abord. */
export function sideOf(flows: SeriesFlow[], entity: string, side: 'in' | 'out', order: string[], o: SheetOptions): Group[] {
  const groups = new Map<string, Group>()
  for (const f of flows) {
    if ((side === 'in' ? f.to_entity : f.from_entity) !== entity) continue
    const neighbour = side === 'in' ? f.from_entity : f.to_entity
    if (o.hiddenEntities.has(neighbour) || (f.is_loss && !o.showLosses)) continue
    const a = amountOf(f, o.axis, o.closed)
    let g = groups.get(f.resource)
    if (!g) groups.set(f.resource, (g = { resource: f.resource, unit: f.unit, total: null, closed: 0, estimated: 0, lines: [] }))
    const hours = f.points.filter((p) => p.v !== null && o.axis.slot.has(Date.parse(p.t))).length
    g.lines.push({ flow: f.flow_code, neighbour, total: a.any ? a.total : null, hours, closed: a.closed, estimated: a.estimated, isLoss: f.is_loss, toStock: f.usage === 'storage' })
    if (!a.any) continue
    const total = (g.total ?? 0) + a.total
    if (total !== 0) g.estimated = (g.estimated * (g.total ?? 0) + a.estimated * a.total) / total
    g.total = total
    g.closed += a.closed
  }
  const rank = (code: string) => { const i = order.indexOf(code); return i < 0 ? order.length : i }
  for (const g of groups.values()) g.lines.sort((a, b) => (b.total ?? -Infinity) - (a.total ?? -Infinity) || a.neighbour.localeCompare(b.neighbour))
  return [...groups.values()].sort((a, b) => rank(a.resource) - rank(b.resource))
}

export interface Ratio {
  /** Quantités des heures retenues. */
  input: number
  output: number
  /** Null : aucune heure où tout est mesuré, ou aucun Input consommé pendant ces heures. */
  value: number | null
  hours: number
  estimated: number
}

/**
 * Rendement réel d'une conversion déclarée (« mazout -> vapeur ») : sortie utile (hors pertes) divisée par l'Input consommé.
 * Seules comptent les heures où TOUS ces flux ont une valeur : sinon on diviserait des heures différentes les unes par les autres.
 */
export function conversionRatio(flows: SeriesFlow[], entity: string, input: string, output: string, axis: Axis): Ratio | null {
  const inputs = flows.filter((f) => f.to_entity === entity && f.resource === input)
  const outputs = flows.filter((f) => f.from_entity === entity && f.resource === output && !f.is_loss)
  if (inputs.length === 0 || outputs.length === 0) return null
  const hourly = (f: SeriesFlow) => {
    const m = new Map<number, number>()
    for (const p of f.points) {
      const t = Date.parse(p.t)
      if (p.v !== null && axis.slot.has(t)) m.set(t, p.v)
    }
    return { values: m, estimated: f.estimated_share ?? 0 }
  }
  const all = [...inputs, ...outputs].map(hourly)
  const common = [...all[0].values.keys()].filter((t) => all.every((s) => s.values.has(t)))
  const sum = (series: ReturnType<typeof hourly>[]) => series.reduce((a, s) => a + common.reduce((b, t) => b + s.values.get(t)!, 0), 0)
  const used = sum(all.slice(0, inputs.length))
  const made = sum(all.slice(inputs.length))
  const weight = all.map((s) => common.reduce((b, t) => b + s.values.get(t)!, 0))
  const weights = weight.reduce((a, w) => a + w, 0)
  return {
    input: used, output: made, hours: common.length, value: common.length > 0 && used > 0 ? made / used : null,
    estimated: weights > 0 ? all.reduce((a, s, i) => a + s.estimated * weight[i], 0) / weights : 0,
  }
}
