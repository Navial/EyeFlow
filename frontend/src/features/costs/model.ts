import type { CostBillRow, CostEntityRow, CoverageResponse } from '../../api/types'
import { coverageShares, normShare, weightedShare } from '../../lib/provenance'

/** Une ressource telle que l'écran Coûts en a besoin (nom et couleur viennent de GET /resources). */
export interface ResourceLook { name: string; color: string }

/** Pas des barres selon la durée : par jour jusqu'à ~3 mois, puis par semaine, puis par mois. */
export function costGranularity(days: number): 'day' | 'week' | 'month' {
  if (days <= 100) return 'day'
  if (days <= 400) return 'week'
  return 'month'
}

export interface StackSeries {
  code: string; name: string; color: string; values: number[]; total: number
  /** Part (0..1) du MONTANT de chaque barre calculée sur des quantités estimées (même rang que `values`). */
  shares: number[]
}
export interface StackModel { times: string[]; series: StackSeries[]; net: number }

/** Barres empilées « facture par période » : une série par ressource (la plus chère en premier), un revenu (injection) est négatif. */
export function stackByResource(rows: CostBillRow[], looks: Map<string, ResourceLook>): StackModel {
  const times = [...new Set(rows.map((r) => r.t ?? ''))].sort()
  const index = new Map(times.map((t, i) => [t, i]))
  const by = new Map<string, number[]>()
  const parts = new Map<string, { weight: number; share: number | undefined }[][]>()
  for (const r of rows) {
    if (r.cost === null) continue
    let values = by.get(r.resource)
    if (!values) {
      by.set(r.resource, (values = times.map(() => 0)))
      parts.set(r.resource, times.map(() => []))
    }
    const i = index.get(r.t ?? '')!
    values[i] += r.cost
    parts.get(r.resource)![i].push({ weight: r.cost, share: r.estimated_share })
  }
  const series: StackSeries[] = [...by.entries()].map(([code, values]) => ({
    code, name: looks.get(code)?.name ?? code, color: looks.get(code)?.color ?? '#8a95a1', values, total: values.reduce((a, v) => a + v, 0),
    shares: parts.get(code)!.map((p) => weightedShare(p)),
  }))
  series.sort((a, b) => b.total - a.total)
  return { times, series, net: series.reduce((a, s) => a + s.total, 0) }
}

export interface ResourceCost {
  resource: string; quantity: number | null; cost: number | null; uncostedHours: number; share: number | null
  /** Part (0..1) du montant (à défaut de montant : de la quantité) calculée sur des quantités estimées. */
  estimatedShare: number
}

/** Totaux par ressource sur la période (tous les pas réunis), du plus cher au moins cher. `share` = part du total des achats. */
export function totalsByResource(rows: CostBillRow[]): ResourceCost[] {
  const by = new Map<string, { quantity: number | null; cost: number | null; uncosted: number; rows: CostBillRow[] }>()
  for (const r of rows) {
    const cur = by.get(r.resource) ?? { quantity: null, cost: null, uncosted: 0, rows: [] }
    cur.rows.push(r)
    if (r.quantity !== null) cur.quantity = (cur.quantity ?? 0) + r.quantity
    if (r.cost !== null) cur.cost = (cur.cost ?? 0) + r.cost
    cur.uncosted += r.uncosted_hours
    by.set(r.resource, cur)
  }
  const purchases = [...by.values()].reduce((a, v) => a + Math.max(v.cost ?? 0, 0), 0)
  return [...by.entries()]
    .map(([resource, v]) => ({
      resource, quantity: v.quantity, cost: v.cost, uncostedHours: v.uncosted, estimatedShare: billShare(v.rows),
      share: v.cost !== null && v.cost > 0 && purchases > 0 ? v.cost / purchases : null,
    }))
    .sort((a, b) => (b.cost ?? -Infinity) - (a.cost ?? -Infinity))
}

/**
 * Part estimée de lignes de facture : pondérée par le montant (valeur absolue) des lignes chiffrées ; sans aucun montant, par la quantité.
 * C'est la part du MONTANT que donne l'API (`estimated_share`), jamais une moyenne simple des périodes.
 */
export function billShare(rows: readonly CostBillRow[]): number {
  const priced = rows.filter((r) => r.cost !== null)
  return priced.length > 0
    ? weightedShare(priced.map((r) => ({ weight: r.cost, share: r.estimated_share })))
    : weightedShare(rows.map((r) => ({ weight: r.quantity, share: r.estimated_share })))
}

/** Part estimée de la facture : celle de l'API (`meta.estimated_share`), sinon calculée sur les lignes. */
export function netEstimatedShare(meta: { estimated_share?: number } | undefined, rows: readonly CostBillRow[]): number {
  return meta?.estimated_share !== undefined ? normShare(meta.estimated_share) : billShare(rows)
}

export interface MachineCost {
  entity: string; name: string; total: number
  byResource: { resource: string; cost: number; estimatedShare: number }[]
  /** Part (0..1) du coût de la machine calculée sur des quantités estimées (pondérée par le montant de chaque ressource). */
  estimatedShare: number
}

/** Coût de la consommation de chaque machine (ressources valorisées seulement), de la plus chère à la moins chère. */
export function machineCosts(rows: CostEntityRow[]): MachineCost[] {
  const by = new Map<string, MachineCost>()
  for (const r of rows) {
    if (r.cost === null) continue
    const cur = by.get(r.entity) ?? { entity: r.entity, name: r.entity_name, total: 0, byResource: [], estimatedShare: 0 }
    cur.total += r.cost
    cur.byResource.push({ resource: r.resource, cost: r.cost, estimatedShare: normShare(r.estimated_share) })
    by.set(r.entity, cur)
  }
  const out = [...by.values()].filter((m) => m.total > 0.005)
  for (const m of out) {
    m.byResource.sort((a, b) => b.cost - a.cost)
    m.estimatedShare = weightedShare(m.byResource.map((r) => ({ weight: r.cost, share: r.estimatedShare })))
  }
  return out.sort((a, b) => b.total - a.total)
}

/** Nombre d'heures sans tarif sur la période (coût inconnu) : à signaler plutôt que de les compter pour zéro. */
export function uncostedHours(rows: CostBillRow[]): number {
  return rows.reduce((a, r) => a + r.uncosted_hours, 0)
}

// ----------------------------------------------------------------------------- bandeau de couverture mesurée (GET /coverage)

export interface CoverageView {
  /** Parts (0..1) mesurée et estimée de la quantité de référence : leurs pourcentages arrondis se complètent. */
  measured: number
  estimated: number
  /** Ressources qui ont une part estimée, la plus estimée d'abord (les autres sont mesurées à 100 % : on ne les liste pas). */
  resources: { resource: string; name: string; measured: number; estimated: number }[]
}

/**
 * Ce que le bandeau affiche ; null = rien à montrer (pas de réponse, route absente, ou tout est mesuré : aucun changement visuel).
 */
export function coverageView(c: CoverageResponse | null | undefined): CoverageView | null {
  if (!c || typeof c.estimated_share !== 'number' || typeof c.measured_share !== 'number') return null
  const { measured, estimated } = coverageShares(c)
  if (estimated <= 0) return null
  const resources = (c.by_resource ?? [])
    .map((r) => ({ resource: r.resource, name: r.name || r.resource, ...coverageShares(r) }))
    .filter((r) => r.estimated > 0)
    .sort((a, b) => b.estimated - a.estimated || a.name.localeCompare(b.name))
  return { measured, estimated, resources }
}
