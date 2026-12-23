/**
 * Chiffres de la vue d'ensemble d'une ressource : « qui consomme ? », « d'où vient-elle ? » et la part consommée usine fermée.
 * Tout est calculé à partir des séries HORAIRES (quantités, ou montants en euros).
 */
import type { SiteSchedule } from '../../api/alertTypes'
import type { SeriesFlow } from '../../api/types'
import { HOUR, localDate, parseDate, zonedParts } from '../../lib/time'
import type { Axis } from './buckets'
import { shownFlows, type EntityInfo } from './buildLayers'
import type { Gap } from './unattributed'

const minutes = (hhmm: string): number => Number(hhmm.slice(0, 2)) * 60 + Number(hhmm.slice(3, 5))

/** Minutes ouvertes de [a, b[ le jour local `date`. Même règle que le serveur (`flowmon/schedule.py`). */
function openMinutes(schedule: SiteSchedule, date: string, a: number, b: number): number {
  if (b <= a) return 0
  const days = (from: string, to: string) => Date.parse(to) - Date.parse(from)
  // Plusieurs périodes couvrent le jour : la plus courte l'emporte, puis l'ouverture, puis la plus récemment commencée.
  const exception = schedule.closures
    .filter((c) => c.from <= date && date <= c.to)
    .sort((x, y) => days(x.from, x.to) - days(y.from, y.to) || Number(x.kind === 'closed') - Number(y.kind === 'closed') || y.from.localeCompare(x.from))[0]
  if (exception) return exception.kind === 'closed' ? 0 : b - a
  const { y, m, d } = parseDate(date)
  const weekday = String(((new Date(Date.UTC(y, m - 1, d)).getUTCDay() + 6) % 7) + 1)
  return (schedule.weekly[weekday] ?? []).reduce((sum, [from, to]) => sum + Math.max(0, Math.min(b, minutes(to)) - Math.max(a, minutes(from))), 0)
}

/** Heures de l'axe pendant lesquelles l'usine est fermée du début à la fin. Une heure en partie ouverte compte comme ouverte. */
export function closedHours(schedule: SiteSchedule, axis: Axis, tz: string): Set<number> {
  const out = new Set<number>()
  for (const t of axis.slot.keys()) {
    const p = zonedParts(t, tz)
    const start = p.h * 60 + p.min
    let open = openMinutes(schedule, localDate(t, tz), start, Math.min(start + 60, 1440))
    if (start + 60 > 1440) open += openMinutes(schedule, localDate(t + HOUR, tz), 0, start + 60 - 1440)
    if (open === 0) out.add(t)
  }
  return out
}

/** Barres de l'axe entièrement fermées (fond grisé du graphique). */
export function closedBuckets(axis: Axis, closed: ReadonlySet<number>): boolean[] {
  const open = new Array<number>(axis.times.length).fill(0)
  const elapsed = new Array<number>(axis.times.length).fill(0)
  for (const [t, i] of axis.slot) {
    elapsed[i] += 1
    if (!closed.has(t)) open[i] += 1
  }
  // Jour en cours : fermé jusqu'ici ne dit pas fermé toute la journée.
  return open.map((n, i) => n === 0 && axis.expected[i] > 0 && elapsed[i] === axis.expected[i])
}

/** Deux barres, « ouverte » puis « fermée » : donne au calcul de l'écart d'un relais sa part usine fermée. */
export function openClosedAxis(axis: Axis, closed: ReadonlySet<number>): Axis {
  const slot = new Map<number, number>()
  const expected = [0, 0]
  for (const t of axis.slot.keys()) {
    const i = closed.has(t) ? 1 : 0
    slot.set(t, i)
    expected[i] += 1
  }
  return { times: ['open', 'closed'], expected, slot }
}

export interface Amount {
  total: number
  /** Part consommée pendant que l'usine est fermée. */
  closed: number
  /** Part (0..1) du total issue de valeurs estimées. */
  estimated: number
}

export interface Row extends Amount {
  entity: string
  /** Heures de la période où au moins un de ses flux a une valeur. */
  hours: number
}

function add(into: Amount, flow: SeriesFlow, axis: Axis, closed: ReadonlySet<number>, money: boolean): boolean {
  let sum = 0
  let any = false
  for (const p of flow.points) {
    const t = Date.parse(p.t)
    if (p.v === null || !axis.slot.has(t)) continue
    // En euros, un revenu compte comme un montant, sans signe.
    const v = money ? Math.abs(p.v) : p.v
    any = true
    sum += v
    if (closed.has(t)) into.closed += v
  }
  const total = into.total + sum
  if (total !== 0) into.estimated = (into.estimated * into.total + (flow.estimated_share ?? 0) * sum) / total
  into.total = total
  return any
}

/** Quantité d'un flux sur la période ; `any` faux : aucune valeur (ce n'est pas 0). */
export function amountOf(flow: SeriesFlow, axis: Axis, closed: ReadonlySet<number>): Amount & { any: boolean } {
  const amount: Amount = { total: 0, closed: 0, estimated: 0 }
  const any = add(amount, flow, axis, closed, false)
  return { ...amount, any }
}

export interface RankingOptions {
  hiddenEntities: ReadonlySet<string>
  showLosses: boolean
  info: ReadonlyMap<string, EntityInfo>
  axis: Axis
  closed: ReadonlySet<number>
  money?: boolean
}

/** Consommateurs de la ressource, du plus gros au plus petit ; `silent` : ceux qui n'ont aucune valeur sur la période. */
export function consumers(flows: SeriesFlow[], o: RankingOptions): { rows: Row[]; silent: string[] } {
  const rows = new Map<string, Row>()
  const heard = new Set<string>()
  const hours = new Map<string, Set<number>>()
  for (const flow of shownFlows(flows, { mode: 'consumption', hiddenEntities: o.hiddenEntities, showLosses: o.showLosses, info: o.info })) {
    let row = rows.get(flow.to_entity)
    if (!row) rows.set(flow.to_entity, (row = { entity: flow.to_entity, total: 0, closed: 0, estimated: 0, hours: 0 }))
    const seen = hours.get(flow.to_entity) ?? new Set<number>()
    hours.set(flow.to_entity, seen)
    for (const p of flow.points) if (p.v !== null && o.axis.slot.has(Date.parse(p.t))) seen.add(Date.parse(p.t))
    row.hours = seen.size
    if (add(row, flow, o.axis, o.closed, o.money ?? false)) heard.add(flow.to_entity)
  }
  return {
    rows: [...rows.values()].filter((r) => heard.has(r.entity)).sort((a, b) => b.total - a.total || a.entity.localeCompare(b.entity)),
    silent: [...rows.keys()].filter((e) => !heard.has(e)),
  }
}

export interface Source extends Amount {
  entity: string
  /** Aucune valeur sur la période : ce n'est pas 0. */
  silent: boolean
  /** En euros : mesurée, mais sans prix. */
  unpriced?: boolean
}

export interface Supply {
  /** `entered` : une origine est hors de l'usine ; `stock` : sort d'un stock ; `produced` : fabriquée sur place. */
  kind: 'entered' | 'stock' | 'produced'
  sources: Source[]
  total: number
}

/**
 * D'où vient la ressource : les flux qui partent d'une ORIGINE (hors de l'usine, ou qui ne reçoit cette ressource qu'en stock, ou pas du
 * tout). Un flux vers une autre origine n'est pas un apport : livraison dans un stock, surplus renvoyé au réseau.
 * L'apport décrit la ressource : les filtres (équipements, pertes) ne le changent pas, sinon les parts « de l'apport » seraient fausses.
 */
export function supplyOf(flows: SeriesFlow[], external: ReadonlySet<string>, o: Pick<RankingOptions, 'info' | 'axis' | 'closed' | 'money'>): Supply {
  const origin = (e: string) => external.has(e) || flows.every((f) => f.to_entity !== e || f.usage === 'storage')
  const gives = new Set(flows.map((f) => f.from_entity))
  const sources = new Map<string, Source>()
  for (const f of flows) {
    if (!o.info.has(f.from_entity)) continue
    if (!origin(f.from_entity) || (gives.has(f.to_entity) && origin(f.to_entity))) continue
    let s = sources.get(f.from_entity)
    if (!s) sources.set(f.from_entity, (s = { entity: f.from_entity, total: 0, closed: 0, estimated: 0, silent: true }))
    if (add(s, f, o.axis, o.closed, o.money ?? false)) s.silent = false
  }
  const list = [...sources.values()].sort((a, b) => b.total - a.total || a.entity.localeCompare(b.entity))
  const stocked = (e: string) => flows.some((f) => f.to_entity === e && f.usage === 'storage')
  const kind = list.some((s) => external.has(s.entity)) ? 'entered' : list.some((s) => stocked(s.entity)) ? 'stock' : 'produced'
  return { kind, sources: list, total: list.reduce((a, s) => a + s.total, 0) }
}

/**
 * Heures sur lesquelles tout le monde se compare quand la ressource passe par un relais : celles où l'écart est calculable (tous les
 * Input du relais mesurés). Sans elles, un équipement mesuré plus longtemps paraîtrait consommer davantage. Null : pas de relais.
 */
export function commonHours(gaps: Gap[]): Set<number> | null {
  if (gaps.length === 0) return null
  return new Set([...gaps[0].byHour.keys()].filter((t) => gaps.every((g) => g.byHour.has(t))))
}

/** Les mêmes flux, limités à ces heures. */
export function onlyHours(flows: SeriesFlow[], hours: ReadonlySet<number>): SeriesFlow[] {
  return flows.map((f) => ({ ...f, points: f.points.filter((p) => hours.has(Date.parse(p.t))) }))
}

export interface GapFigures {
  /** Null : aucune heure à montrer (en euros : aucune heure avec un prix). */
  total: number | null
  closed: number
  /** Par barre de l'axe, jamais négatif. */
  perBucket: number[]
}

/** Prix unitaire de la ressource à chaque heure : celui de ce qui SORT du relais, à défaut de ce qui y entre. */
function hourlyPrice(quantities: SeriesFlow[], costs: SeriesFlow[], relay: string): Map<number, number> {
  const side = (pick: (f: SeriesFlow) => boolean) => {
    const sums = new Map<number, { q: number; c: number }>()
    const byFlow = new Map(costs.map((f) => [f.flow_code, new Map(f.points.map((p) => [Date.parse(p.t), p.v]))]))
    for (const f of quantities.filter(pick)) {
      for (const p of f.points) {
        const t = Date.parse(p.t)
        const cost = byFlow.get(f.flow_code)?.get(t)
        if (p.v === null || p.v === 0 || cost === undefined || cost === null) continue
        const s = sums.get(t) ?? { q: 0, c: 0 }
        sums.set(t, { q: s.q + p.v, c: s.c + Math.abs(cost) })
      }
    }
    return sums
  }
  const price = new Map<number, number>()
  for (const sums of [side((f) => f.to_entity === relay), side((f) => f.from_entity === relay)]) {
    for (const [t, s] of sums) price.set(t, s.c / s.q)               // les sorties, lues en dernier, l'emportent
  }
  return price
}

/**
 * « Non mesuré » sur les heures retenues : en quantités, ou en euros quand `money` est fourni (chaque heure au prix de cette heure ;
 * une heure sans prix n'est pas comptée). Une estimation : ce courant n'a pas de compteur, donc pas de tarif à lui.
 */
export function gapFigures(
  gaps: Gap[], hours: ReadonlySet<number>, axis: Axis, closed: ReadonlySet<number>,
  money?: { quantities: SeriesFlow[]; costs: SeriesFlow[] },
): GapFigures {
  const perBucket = new Array<number>(axis.times.length).fill(0)
  let total = 0
  let shut = 0
  let counted = 0
  for (const g of gaps) {
    const price = money ? hourlyPrice(money.quantities.filter((f) => f.resource === g.resource), money.costs, g.entity) : null
    for (const [t, quantity] of g.byHour) {
      if (!hours.has(t)) continue
      const unit = price ? price.get(t) : 1
      if (unit === undefined) continue
      const v = quantity * unit
      counted += 1
      total += v
      if (closed.has(t)) shut += v
      perBucket[axis.slot.get(t)!] += v
    }
  }
  const positive = Math.max(0, total)
  return { total: counted > 0 ? positive : null, closed: Math.min(Math.max(0, shut), positive), perBucket: perBucket.map((v) => Math.max(0, v)) }
}
