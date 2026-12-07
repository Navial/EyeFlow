/**
 * « Non attribué » : ce qui entre dans un relais (tableau électrique, collecteur) et qu'aucune mesure ne retrouve à la sortie.
 *
 * Un relais, pour une ressource, est un équipement :
 *  - de l'intérieur de l'usine (pas dans une zone frontière) ;
 *  - dont TOUS les Input de cette ressource sont en `transit`, et qui a au moins un Output ;
 *  - hors boucle : un circuit qui revient sur lui-même (eau radiateur <-> formeuse) n'a pas d'entrée à répartir. Une boucle est
 *    INTERNE : un tableau qui reçoit du réseau et y injecte son surplus reste un relais (l'injection est un de ses Output).
 * Un stock (`storage`) n'est pas un relais : son écart est une variation de niveau.
 *
 * L'écart se calcule heure par heure : Input - Output (pertes déclarées comprises). Une heure où un des Input n'a pas de valeur n'est
 * pas calculée (absent n'est jamais 0) ; un Output sans valeur reste, lui, dans l'écart : c'est justement ce qu'on ne sait pas attribuer.
 */
import type { SeriesFlow } from '../../api/types'
import type { Axis } from './buckets'

export interface ZoneRef { code: string; parent_code: string | null; boundary?: 'in' | 'out' | null }
export interface EntityRef { code: string; zone_code: string | null }

export interface Relay { entity: string; resource: string }

export interface Gap extends Relay {
  /** Quantités entrées et sorties sur les heures calculées. */
  input: number
  output: number
  /** Écart signé par barre de l'axe (Input - Output). */
  perBucket: number[]
  /** Écart signé de chaque heure calculée : sert à chiffrer en euros et à comparer tout le monde sur les mêmes heures. */
  byHour: Map<number, number>
  /** Heures avec des mesures mais sans écart calculable (un Input manque). */
  skippedHours: number
  /** Origines d'un Input sans aucune mesure sur la période : il n'est pas compté, l'écart est donc un minimum. */
  silentFrom: string[]
}

/** Équipements de l'extérieur de l'usine : leur zone, ou une zone parente, est une zone frontière. */
export function externalEntities(zones: ZoneRef[], entities: EntityRef[]): Set<string> {
  const byCode = new Map(zones.map((z) => [z.code, z]))
  const outside = (code: string | null) => {
    for (let z = code ? byCode.get(code) : undefined, i = 0; z && i < 20; z = z.parent_code ? byCode.get(z.parent_code) : undefined, i++) {
      if (z.boundary) return true
    }
    return false
  }
  return new Set(entities.filter((e) => outside(e.zone_code)).map((e) => e.code))
}

/** Vrai si, en suivant les flux de transit depuis `start`, on revient à `start`. */
function onLoop(start: string, transit: SeriesFlow[]): boolean {
  const seen = new Set<string>()
  const queue = [start]
  while (queue.length > 0) {
    const from = queue.pop()!
    for (const f of transit) {
      if (f.from_entity !== from) continue
      if (f.to_entity === start) return true
      if (!seen.has(f.to_entity)) { seen.add(f.to_entity); queue.push(f.to_entity) }
    }
  }
  return false
}

export function findRelays(flows: SeriesFlow[], external: ReadonlySet<string>): Relay[] {
  const out: Relay[] = []
  for (const resource of new Set(flows.map((f) => f.resource))) {
    const own = flows.filter((f) => f.resource === resource)
    const transit = own.filter((f) => f.usage === 'transit')
    const inside = transit.filter((f) => !external.has(f.from_entity) && !external.has(f.to_entity))
    for (const entity of new Set(transit.map((f) => f.to_entity))) {
      if (external.has(entity)) continue
      if (own.some((f) => f.to_entity === entity && f.usage !== 'transit')) continue
      if (!own.some((f) => f.from_entity === entity)) continue
      if (onLoop(entity, inside)) continue
      out.push({ entity, resource })
    }
  }
  return out
}

/** `flows` : séries HORAIRES en quantités. Renvoie null si aucune heure n'est calculable. */
export function computeGap(flows: SeriesFlow[], relay: Relay, axis: Axis): Gap | null {
  const hourly = (f: SeriesFlow) => {
    const m = new Map<number, number>()
    for (const p of f.points) {
      const t = Date.parse(p.t)
      if (p.v !== null && axis.slot.has(t)) m.set(t, p.v)
    }
    return { flow: f, values: m }
  }
  const own = flows.filter((f) => f.resource === relay.resource)
  const inputs = own.filter((f) => f.to_entity === relay.entity).map(hourly)
  const outputs = own.filter((f) => f.from_entity === relay.entity).map(hourly)
  const live = inputs.filter((i) => i.values.size > 0)
  const hours = new Set<number>()
  for (const s of [...inputs, ...outputs]) for (const t of s.values.keys()) hours.add(t)

  const gap: Gap = {
    ...relay, input: 0, output: 0, perBucket: new Array<number>(axis.times.length).fill(0), byHour: new Map(), skippedHours: 0,
    silentFrom: inputs.filter((i) => i.values.size === 0).map((i) => i.flow.from_entity),
  }
  let computed = 0
  for (const t of hours) {
    if (live.length === 0 || live.some((i) => !i.values.has(t))) { gap.skippedHours += 1; continue }
    const entered = live.reduce((a, i) => a + i.values.get(t)!, 0)
    const left = outputs.reduce((a, o) => a + (o.values.get(t) ?? 0), 0)
    gap.input += entered
    gap.output += left
    gap.perBucket[axis.slot.get(t)!] += entered - left
    gap.byHour.set(t, entered - left)
    computed += 1
  }
  return computed > 0 ? gap : null
}

/**
 * Un écart n'a pas de sens quand une arrivée n'est jamais mesurée ET que les sorties dépassent ce qui reste : l'essentiel de l'apport
 * manque (compteur du réseau en panne, seul le solaire mesuré). Une arrivée muette avec un écart positif reste un minimum valable.
 */
export function isUsable(gap: Gap): boolean {
  return gap.silentFrom.length === 0 || gap.input - gap.output >= 0
}

export interface Unattributed {
  /** Écart affiché par barre : jamais négatif. */
  values: number[]
  /** Écart de la période (Input - Output sur les heures calculées), jamais négatif. */
  total: number
  /** Barres où les sorties mesurées dépassent l'entrée : affichées à 0, et signalées. */
  negativeBars: number
  skippedHours: number
  silentFrom: string[]
  entities: string[]
}

/** Réunit les écarts des relais d'une ressource en une seule couche. */
export function mergeGaps(gaps: Gap[], buckets: number): Unattributed | null {
  if (gaps.length === 0) return null
  const signed = new Array<number>(buckets).fill(0)
  for (const g of gaps) g.perBucket.forEach((v, i) => { signed[i] += v })
  return {
    values: signed.map((v) => Math.max(0, v)),
    total: Math.max(0, gaps.reduce((a, g) => a + g.input - g.output, 0)),
    // Un millième d'unité d'écart n'est qu'un reste d'arrondi des additions.
    negativeBars: signed.filter((v) => v < -0.001).length,
    skippedHours: gaps.reduce((a, g) => a + g.skippedHours, 0),
    silentFrom: [...new Set(gaps.flatMap((g) => g.silentFrom))],
    entities: gaps.map((g) => g.entity),
  }
}
