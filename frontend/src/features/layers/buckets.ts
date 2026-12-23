/**
 * Axe de temps d'une période : TOUTES les barres demandées, même sans mesure, avec le nombre d'heures attendues dans chacune.
 *
 * Les séries sont demandées à l'API heure par heure, puis regroupées ici : c'est la seule façon de savoir combien d'heures d'une
 * barre sont réellement mesurées, et (en euros) combien ont un prix. Les jours sont ceux de l'usine, jamais ceux du navigateur.
 */
import type { SeriesFlow } from '../../api/types'
import { HOUR, addDays, daysBetween, localDate, parseDate, startOfLocalDay, toApiTime } from '../../lib/time'

export type Granularity = 'hour' | 'day' | 'week' | 'month'

/**
 * Période la plus longue qu'on dessine. Au-delà, rien n'est calculé : pendant la saisie d'une date, le champ propose des années
 * comme 0002, et parcourir des millions d'heures figerait la page.
 */
export const MAX_PERIOD_DAYS = 1100

/** `from` et `to` inclus (dates locales saisies) : une période à l'endroit, et pas plus longue que `MAX_PERIOD_DAYS`. */
export function isDrawableRange(from: string, to: string): boolean {
  const days = daysBetween(from, to) + 1
  return days >= 1 && days <= MAX_PERIOD_DAYS
}

export interface Axis {
  /** Étiquette de chaque barre : instant ISO (pas horaire) ou 'AAAA-MM-JJ' du premier jour. */
  times: string[]
  /** Heures que la période contient dans chaque barre (23 ou 25 un jour de changement d'heure). */
  expected: number[]
  /** Début d'heure (ms) -> rang de la barre qui la contient. */
  slot: Map<number, number>
}

export interface Coverage {
  /** Heures couvertes sur toute la période. */
  hours: number
  /** Heures que compte la période. */
  total: number
  /** Début de la première heure couverte et fin de la dernière (ms) ; null s'il n'y en a aucune. */
  first: number | null
  end: number | null
  perBucket: number[]
}

/** NaN pour un texte vide (projet sans aucune mesure : il n'y a pas de période), que le garde-fou de `buildAxis` arrête. */
const instant = (text: string, tz: string): number => {
  if (!text) return NaN
  return text.includes('T') ? Date.parse(text) : startOfLocalDay(text, tz)
}

function bucketDate(date: string, granularity: Granularity): string {
  if (granularity === 'month') return `${date.slice(0, 7)}-01`
  if (granularity === 'week') {
    const { y, m, d } = parseDate(date)
    return addDays(date, -((new Date(Date.UTC(y, m - 1, d)).getUTCDay() + 6) % 7))
  }
  return date
}

/** Début de l'heure en cours : les heures à partir de là ne sont pas terminées, elles ne peuvent pas encore avoir de valeur. */
export const currentHour = (): number => Math.floor(Date.now() / HOUR) * HOUR

/**
 * `period` : `from` inclus, `to` exclu, en dates locales ou en instants ISO (période « 24 h »). `until` (`currentHour()`) : l'axe s'arrête là, une heure
 * à venir n'est pas une heure sans valeur. Le jour en cours garde ses 24 heures attendues : sa barre reste marquée incomplète.
 */
export function buildAxis(period: { from: string; to: string }, granularity: Granularity, tz: string, until = Infinity): Axis {
  const axis: Axis = { times: [], expected: [], slot: new Map() }
  const end = instant(period.to, tz)
  const start = Math.ceil(instant(period.from, tz) / HOUR) * HOUR
  // Garde-fou (période vide ou démesurée, dates illisibles) : un axe vide plutôt qu'une boucle sans fin. +1 jour : changement d'heure.
  if (!((end - start) / HOUR <= (MAX_PERIOD_DAYS + 1) * 24)) return axis
  let current = ''
  for (let t = start; t < end; t += HOUR) {
    const key = granularity === 'hour' ? toApiTime(t) : bucketDate(localDate(t, tz), granularity)
    if (key !== current) {
      if (t >= until) break
      current = key
      axis.times.push(key)
      axis.expected.push(0)
    }
    axis.expected[axis.times.length - 1] += 1
    if (t < until) axis.slot.set(t, axis.times.length - 1)
  }
  return axis
}

/** Regroupe des séries HORAIRES sur l'axe. Une barre sans aucune valeur n'a pas de point (absent n'est jamais 0). */
export function rebucket(flows: SeriesFlow[], axis: Axis): SeriesFlow[] {
  return flows.map((flow) => {
    const sums = new Map<number, { v: number; hours: number }>()
    for (const p of flow.points) {
      const i = axis.slot.get(Date.parse(p.t))
      if (i === undefined || p.v === null) continue
      const s = sums.get(i) ?? { v: 0, hours: 0 }
      s.v += p.v
      s.hours += 1
      sums.set(i, s)
    }
    return { ...flow, points: [...sums.entries()].sort((a, b) => a[0] - b[0]).map(([i, s]) => ({ t: axis.times[i], v: s.v, hours: s.hours })) }
  })
}

function summarize(covered: Iterable<number>, axis: Axis): Coverage {
  const out: Coverage = { hours: 0, total: axis.slot.size, first: null, end: null, perBucket: new Array<number>(axis.times.length).fill(0) }
  for (const t of covered) {
    out.hours += 1
    out.perBucket[axis.slot.get(t)!] += 1
    if (out.first === null || t < out.first) out.first = t
    if (out.end === null || t + HOUR > out.end) out.end = t + HOUR
  }
  return out
}

/** Heures où au moins un des flux (séries horaires) a une valeur. */
export function measuredCoverage(flows: SeriesFlow[], axis: Axis): Coverage {
  const hours = new Set<number>()
  for (const f of flows) {
    for (const p of f.points) {
      const t = Date.parse(p.t)
      if (p.v !== null && axis.slot.has(t)) hours.add(t)
    }
  }
  return summarize(hours, axis)
}

/**
 * Prix connus (séries horaires en euros : `v` vaut null sans tarif). `full` : heures dont TOUS les flux mesurés ont un prix ;
 * `some` : heures qui ont un montant à montrer (les complètes, et celles où au moins un flux a un montant non nul). Une heure de
 * `some` hors de `full` porte un montant partiel. Un flux à 0 € (solaire) ne suffit pas : à côté de flux sans prix il n'y a rien à voir.
 */
export function priceCoverage(costFlows: SeriesFlow[], axis: Axis): { full: Coverage; some: Coverage } {
  const full = new Map<number, boolean>()
  const some = new Set<number>()
  for (const f of costFlows) {
    for (const p of f.points) {
      const t = Date.parse(p.t)
      if (!axis.slot.has(t)) continue
      full.set(t, (full.get(t) ?? true) && p.v !== null)
      if (p.v !== null && p.v !== 0) some.add(t)
    }
  }
  const complete = [...full].filter(([, ok]) => ok).map(([t]) => t)
  for (const t of complete) some.add(t)
  return { full: summarize(complete, axis), some: summarize(some, axis) }
}
