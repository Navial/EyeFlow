import type { Axis } from '../layers/buckets'
import type { Refill, StockLevelRow } from '../../api/types'

/** Un plein (détecté par le capteur de niveau ou livraison saisie) à marquer sur la courbe du niveau. */
export interface LevelMark { index: number; quantity: number; level: number; kind: Refill['kind'] }

/**
 * Où poser les pleins sur la courbe : à l'heure (ou au jour) de la ligne qui les contient, au niveau de cette ligne.
 * Un plein écarté (« ce n'est pas une livraison ») n'est pas marqué ; un plein hors période ou sans niveau ne l'est pas non plus (on ne dessine pas dans le vide).
 * Les pleins d'une même ligne sont additionnés (au pas du jour, deux pleins donnent un seul repère).
 */
export function refillMarks(rows: StockLevelRow[], refills: Refill[], entity: string, resource: string, granularity: string): LevelMark[] {
  const same = (rowT: string, refillT: string) => (granularity === 'hour' ? Date.parse(rowT) === Date.parse(refillT) : rowT.slice(0, 10) === refillT.slice(0, 10))
  const marks = new Map<number, LevelMark>()
  for (const f of refills) {
    if (f.entity !== entity || f.resource !== resource || f.status === 'dismissed') continue
    const index = rows.findIndex((r) => same(r.t, f.t))
    const level = index < 0 ? null : rows[index].level
    if (index < 0 || level === null) continue
    const seen = marks.get(index)
    marks.set(index, { index, level, quantity: (seen?.quantity ?? 0) + f.quantity, kind: seen && seen.kind !== f.kind ? 'refill' : f.kind })
  }
  return [...marks.values()].sort((a, b) => a.index - b.index)
}

/** Les lignes du niveau posées sur l'axe COMPLET de la période : une case sans relevé reste vide (`level: null`), jamais 0, et l'axe garde toute la période choisie. */
export function alignLevels(axis: Axis, rows: StockLevelRow[], granularity: string): StockLevelRow[] {
  const byIndex = new Map<number, StockLevelRow>()
  for (const r of rows) {
    const i = granularity === 'hour' ? axis.slot.get(Date.parse(r.t)) : axis.times.indexOf(r.t.slice(0, 10))
    if (i !== undefined && i >= 0) byIndex.set(i, r)
  }
  return axis.times.map((t, i) => byIndex.get(i) ?? { t, resource: rows[0]?.resource ?? '', level: null, level_min: null, level_max: null, net_change: null, capacity: rows[0]?.capacity ?? null, estimated: false })
}

/**
 * Sépare la courbe en deux : niveaux relevés (trait plein) et niveaux estimés (pointillés).
 * Les pointillés reprennent aussi le point relevé voisin pour que les deux tracés se rejoignent.
 */
export function splitEstimated(rows: StockLevelRow[]): { measured: (number | null)[]; estimated: (number | null)[] } {
  const isEst = (r: StockLevelRow | undefined) => r !== undefined && r.level !== null && r.estimated
  const measured = rows.map((r) => (r.level !== null && !r.estimated ? r.level : null))
  const estimated = rows.map((r, i) => (isEst(r) || (r.level !== null && (isEst(rows[i - 1]) || isEst(rows[i + 1]))) ? r.level : null))
  return { measured, estimated }
}

/** Plages consécutives sans relevé (indices de début et de fin inclus). */
export function gapRuns(levels: (number | null)[]): [number, number][] {
  const runs: [number, number][] = []
  let start = -1
  levels.forEach((v, i) => {
    if (v === null && start < 0) start = i
    if (v !== null && start >= 0) { runs.push([start, i - 1]); start = -1 }
  })
  if (start >= 0) runs.push([start, levels.length - 1])
  return runs
}
