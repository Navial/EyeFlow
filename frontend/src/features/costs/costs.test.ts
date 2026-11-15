import { describe, expect, it } from 'vitest'
import type { CostBillRow, CostEntityRow } from '../../api/types'
import { costGranularity, machineCosts, stackByResource, totalsByResource, uncostedHours } from './model'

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
