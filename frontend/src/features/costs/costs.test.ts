import { describe, expect, it } from 'vitest'
import type { CostBillRow, CostCompareResponse, CostEntityRow } from '../../api/types'
import { compareModel, costGranularity, humanizeScenario, machineCosts, stackByResource, totalsByResource, uncostedHours } from './model'

const bill: CostBillRow[] = [
  { t: '2026-10-26', resource: 'elec', quantity: 100, cost: 30, uncosted_hours: 0 },
  { t: '2026-10-26', resource: 'mazout', quantity: 50, cost: 70, uncosted_hours: 0 },
  { t: '2026-10-27', resource: 'elec', quantity: 90, cost: -5, uncosted_hours: 2 },
  { t: '2026-10-27', resource: 'mazout', quantity: 10, cost: 20, uncosted_hours: 0 },
  { t: '2026-10-27', resource: 'vapeur', quantity: 4, cost: null, uncosted_hours: 24 },
]
const looks = new Map([['elec', { name: 'Electricity', color: '#f90' }], ['mazout', { name: 'Fuel oil', color: '#a50' }]])

describe('costGranularity', () => {
  it('suit la durée de la période', () => {
    expect(costGranularity(7)).toBe('day')
    expect(costGranularity(100)).toBe('day')
    expect(costGranularity(200)).toBe('week')
    expect(costGranularity(900)).toBe('month')
  })
})

describe('stackByResource', () => {
  const m = stackByResource(bill, looks)
  it('une série par ressource valorisée, la plus chère d\'abord, revenu négatif conservé', () => {
    expect(m.times).toEqual(['2026-10-26', '2026-10-27'])
    expect(m.series.map((s) => s.code)).toEqual(['mazout', 'elec'])
    expect(m.series[1].values).toEqual([30, -5])
    expect(m.series[0].name).toBe('Fuel oil')
  })
  it('le total net est la somme des séries ; sans tarif = pas de série', () => {
    expect(m.net).toBe(115)
    expect(m.series.some((s) => s.code === 'vapeur')).toBe(false)
  })
  it('une ressource inconnue garde son code et une couleur neutre', () => {
    const s = stackByResource([{ t: 'a', resource: 'zzz', quantity: 1, cost: 1, uncosted_hours: 0 }], new Map()).series[0]
    expect(s.name).toBe('zzz')
    expect(s.color).toMatch(/^#/)
  })
  it('sans ligne : rien', () => {
    expect(stackByResource([], looks)).toEqual({ times: [], series: [], net: 0 })
  })
})

describe('totalsByResource', () => {
  const t = totalsByResource(bill)
  it('additionne les périodes et trie par coût', () => {
    expect(t.map((r) => r.resource)).toEqual(['mazout', 'elec', 'vapeur'])
    expect(t[0]).toMatchObject({ quantity: 60, cost: 90 })
    expect(t[1]).toMatchObject({ quantity: 190, cost: 25, uncostedHours: 2 })
  })
  it('la part se calcule sur les achats ; une ressource sans coût n\'a pas de part', () => {
    expect(t[0].share).toBeCloseTo(90 / 115)
    expect(t[2].cost).toBeNull()
    expect(t[2].share).toBeNull()
  })
  it('compte les heures sans tarif', () => {
    expect(uncostedHours(bill)).toBe(26)
  })
})

describe('compareModel', () => {
  const resp: CostCompareResponse = {
    meta: {
      from: 'a', to: 'b', currency: 'EUR', reference: 'actual',
      summary: [{ scenario: 'actual', net_total: 200, difference_vs_first: 0 }, { scenario: 'dyn', net_total: 180, difference_vs_first: -20 }],
    },
    rows: [
      { t: 'd1', scenario: 'actual', resource: 'elec', quantity: 1, cost: 100, uncosted_hours: 0 },
      { t: 'd2', scenario: 'actual', resource: 'elec', quantity: 1, cost: 100, uncosted_hours: 0 },
      { t: 'd1', scenario: 'dyn', resource: 'elec', quantity: 1, cost: 70, uncosted_hours: 0 },
      { t: 'd2', scenario: 'dyn', resource: 'elec', quantity: 1, cost: 110, uncosted_hours: 0 },
    ],
  }
  const m = compareModel(resp)
  it('écart et pourcentage par rapport à la référence', () => {
    expect(m.contracts[0]).toMatchObject({ scenario: 'actual', isReference: true, diff: 0 })
    expect(m.contracts[1].diff).toBe(-20)
    expect(m.contracts[1].diffRatio).toBeCloseTo(-0.1)
  })
  it('courbes cumulées', () => {
    expect(m.cumulative.find((c) => c.scenario === 'actual')!.values).toEqual([100, 200])
    expect(m.cumulative.find((c) => c.scenario === 'dyn')!.values).toEqual([70, 180])
  })
  it('écart cumulé avec la référence', () => {
    expect(m.gap).toEqual([{ scenario: 'dyn', values: [-30, -20] }])
  })
  it('le meilleur contrat est le moins cher que la référence', () => {
    expect(m.best?.scenario).toBe('dyn')
  })
  it('pas de meilleur contrat s\'il est plus cher, ni sans donnée', () => {
    const worse = compareModel({ ...resp, meta: { ...resp.meta, summary: [resp.meta.summary[0], { scenario: 'x', net_total: 250, difference_vs_first: 50 }] } })
    expect(worse.best).toBeNull()
    expect(compareModel(undefined).contracts).toEqual([])
  })
})

describe('machineCosts', () => {
  const rows: CostEntityRow[] = [
    { entity: 'a', entity_name: 'A', resource: 'elec', quantity: 1, cost: 10 },
    { entity: 'a', entity_name: 'A', resource: 'mazout', quantity: 1, cost: 30 },
    { entity: 'b', entity_name: 'B', resource: 'elec', quantity: 1, cost: 50 },
    { entity: 'c', entity_name: 'C', resource: 'eau', quantity: 1, cost: null },
  ]
  const m = machineCosts(rows)
  it('trie par coût, détail par ressource trié, ignore ce qui n\'a pas de tarif', () => {
    expect(m.map((x) => x.entity)).toEqual(['b', 'a'])
    expect(m[1].total).toBe(40)
    expect(m[1].byResource.map((r) => r.resource)).toEqual(['mazout', 'elec'])
  })
})

describe('humanizeScenario', () => {
  it('rend un code lisible', () => {
    expect(humanizeScenario('contrat_dynamique')).toBe('Contrat dynamique')
    expect(humanizeScenario('')).toBe('')
  })
})
