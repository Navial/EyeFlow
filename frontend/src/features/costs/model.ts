import type { CostBillRow, CostCompareResponse, CostEntityRow } from '../../api/types'

/** Une ressource telle que l'écran Coûts en a besoin (nom et couleur viennent de GET /resources). */
export interface ResourceLook { name: string; color: string }

/** Pas des barres selon la durée : par jour jusqu'à ~3 mois, puis par semaine, puis par mois. */
export function costGranularity(days: number): 'day' | 'week' | 'month' {
  if (days <= 100) return 'day'
  if (days <= 400) return 'week'
  return 'month'
}

export interface StackSeries { code: string; name: string; color: string; values: number[]; total: number }
export interface StackModel { times: string[]; series: StackSeries[]; net: number }

/** Barres empilées « facture par période » : une série par ressource (la plus chère en premier), un revenu (injection) est négatif. */
export function stackByResource(rows: CostBillRow[], looks: Map<string, ResourceLook>): StackModel {
  const times = [...new Set(rows.map((r) => r.t ?? ''))].sort()
  const index = new Map(times.map((t, i) => [t, i]))
  const by = new Map<string, number[]>()
  for (const r of rows) {
    if (r.cost === null) continue
    let values = by.get(r.resource)
    if (!values) by.set(r.resource, (values = times.map(() => 0)))
    values[index.get(r.t ?? '')!] += r.cost
  }
  const series: StackSeries[] = [...by.entries()].map(([code, values]) => ({
    code, name: looks.get(code)?.name ?? code, color: looks.get(code)?.color ?? '#8a95a1', values, total: values.reduce((a, v) => a + v, 0),
  }))
  series.sort((a, b) => b.total - a.total)
  return { times, series, net: series.reduce((a, s) => a + s.total, 0) }
}

export interface ResourceCost { resource: string; quantity: number | null; cost: number | null; uncostedHours: number; share: number | null }

/** Totaux par ressource sur la période (tous les pas réunis), du plus cher au moins cher. `share` = part du total des achats. */
export function totalsByResource(rows: CostBillRow[]): ResourceCost[] {
  const by = new Map<string, { quantity: number | null; cost: number | null; uncosted: number }>()
  for (const r of rows) {
    const cur = by.get(r.resource) ?? { quantity: null, cost: null, uncosted: 0 }
    if (r.quantity !== null) cur.quantity = (cur.quantity ?? 0) + r.quantity
    if (r.cost !== null) cur.cost = (cur.cost ?? 0) + r.cost
    cur.uncosted += r.uncosted_hours
    by.set(r.resource, cur)
  }
  const purchases = [...by.values()].reduce((a, v) => a + Math.max(v.cost ?? 0, 0), 0)
  return [...by.entries()]
    .map(([resource, v]) => ({
      resource, quantity: v.quantity, cost: v.cost, uncostedHours: v.uncosted,
      share: v.cost !== null && v.cost > 0 && purchases > 0 ? v.cost / purchases : null,
    }))
    .sort((a, b) => (b.cost ?? -Infinity) - (a.cost ?? -Infinity))
}

export interface ContractLine { scenario: string; net: number; diff: number; diffRatio: number | null; isReference: boolean }
export interface CompareModel {
  contracts: ContractLine[]
  times: string[]
  /** Facture cumulée au fil des périodes, par contrat : l'écart entre deux courbes est l'économie (ou le surcoût) accumulé. */
  cumulative: { scenario: string; values: number[] }[]
  /** Écart cumulé de chaque autre contrat avec la référence (négatif = économie) : c'est lui qu'on trace, car les factures cumulées se superposent presque. */
  gap: { scenario: string; values: number[] }[]
  /** Meilleur contrat par rapport à la référence ; null s'il n'y en a pas de moins cher ou un seul contrat. */
  best: ContractLine | null
}

export function compareModel(resp: CostCompareResponse | undefined): CompareModel {
  const empty: CompareModel = { contracts: [], times: [], cumulative: [], gap: [], best: null }
  if (!resp) return empty
  const reference = resp.meta.reference
  const contracts: ContractLine[] = resp.meta.summary.map((s) => {
    const base = s.net_total - s.difference_vs_first
    return {
      scenario: s.scenario, net: s.net_total, diff: s.difference_vs_first,
      diffRatio: Math.abs(base) > 0.005 ? s.difference_vs_first / base : null, isReference: s.scenario === reference,
    }
  })
  const times = [...new Set(resp.rows.map((r) => r.t ?? ''))].sort()
  const index = new Map(times.map((t, i) => [t, i]))
  const cumulative = contracts.map((c) => {
    const per = times.map(() => 0)
    for (const r of resp.rows) if (r.scenario === c.scenario && r.cost !== null) per[index.get(r.t ?? '')!] += r.cost
    let run = 0
    return { scenario: c.scenario, values: per.map((v) => (run += v)) }
  })
  const ref = cumulative.find((c) => c.scenario === reference) ?? cumulative[0]
  const gap = ref ? cumulative.filter((c) => c !== ref).map((c) => ({ scenario: c.scenario, values: c.values.map((v, i) => v - ref.values[i]) })) : []
  const cheaper = contracts.filter((c) => !c.isReference && c.diff < -0.005).sort((a, b) => a.diff - b.diff)
  return { contracts, times, cumulative, gap, best: cheaper[0] ?? null }
}

export interface MachineCost { entity: string; name: string; total: number; byResource: { resource: string; cost: number }[] }

/** Coût de la consommation de chaque machine (ressources valorisées seulement), de la plus chère à la moins chère. */
export function machineCosts(rows: CostEntityRow[]): MachineCost[] {
  const by = new Map<string, MachineCost>()
  for (const r of rows) {
    if (r.cost === null) continue
    const cur = by.get(r.entity) ?? { entity: r.entity, name: r.entity_name, total: 0, byResource: [] }
    cur.total += r.cost
    cur.byResource.push({ resource: r.resource, cost: r.cost })
    by.set(r.entity, cur)
  }
  const out = [...by.values()].filter((m) => m.total > 0.005)
  for (const m of out) m.byResource.sort((a, b) => b.cost - a.cost)
  return out.sort((a, b) => b.total - a.total)
}

/** « contrat_dynamique » -> « Contrat dynamique » : le code d'un scénario, lisible quand le fichier d'usine ne le traduit pas. */
export function humanizeScenario(code: string): string {
  const text = code.replace(/[_-]+/g, ' ').trim()
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : code
}

/** Nombre d'heures sans tarif sur la période (coût inconnu) : à signaler plutôt que de les compter pour zéro. */
export function uncostedHours(rows: CostBillRow[]): number {
  return rows.reduce((a, r) => a + r.uncosted_hours, 0)
}
