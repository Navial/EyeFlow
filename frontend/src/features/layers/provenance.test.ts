import { describe, expect, it } from 'vitest'
import type { EntityFlowRow } from '../../api/types'
import { NBSP } from '../../lib/format'
import { buildSankey, type EntityInfo, type ResourceInfo } from './buildSankey'
import { buildSankeyOption, sankeyLayout } from './sankeyOption'

const info = new Map<string, EntityInfo>([['reseau', { name: 'Grid' }], ['chaudiere', { name: 'Boiler' }], ['formeuse', { name: 'Moulder' }], ['pertes', { name: 'Losses' }]])
const resources = new Map<string, ResourceInfo>([
  ['elec', { code: 'elec', name: 'Electricity', unit: 'kWh', color: '#F5A623', category: 'energy', valuation: 'tariff' }],
  ['vapeur', { code: 'vapeur', name: 'Steam', unit: 'kg', color: '#999999', category: 'energy' }],
])
let n = 0
const row = (from: string, to: string, resource: string, total: number, extra: Partial<EntityFlowRow> = {}): EntityFlowRow => ({
  flow_code: `f${++n}`, direction: to === 'chaudiere' ? 'in' : 'out', from_entity: from, from_name: info.get(from)!.name, to_entity: to, to_name: info.get(to)!.name,
  resource, unit: resources.get(resource)!.unit, is_loss: false, total, hours: 24, usage: 'consumption', max_quantity: null, cost: null, unit_price_avg: null, uncosted_hours: null, ...extra,
})
const opts = (rows: EntityFlowRow[], money = false) => ({
  rows, center: { entity: 'chaudiere', name: 'Boiler' }, hiddenEntities: new Set<string>(), showLosses: true, info, resources, money: money ? { symbol: '€' } : undefined,
})

describe('Sankey par machine : provenance', () => {
  it('sans champ de provenance : parts nulles partout (rien ne change)', () => {
    const m = buildSankey(opts([row('reseau', 'chaudiere', 'elec', 100), row('chaudiere', 'formeuse', 'vapeur', 80)]))
    expect(m.links.every((l) => l.estimatedShare === 0)).toBe(true)
    expect(m.groups.every((g) => g.resource.shareIn === 0 && g.resource.shareOut === 0)).toBe(true)
  })
  it('chaque flux porte sa part ; celle de la ressource est pondérée par la quantité, par sens', () => {
    const m = buildSankey(opts([
      row('reseau', 'chaudiere', 'elec', 60, { estimated_share: 1 }),
      row('reseau', 'chaudiere', 'elec', 40, { estimated_share: 0 }),
      row('chaudiere', 'formeuse', 'elec', 90, { estimated_share: 0.5 }),
    ]))
    const elec = m.groups.find((g) => g.resource.code === 'elec')!
    expect(elec.rows.map((r) => r.estimatedShare).sort()).toEqual([0, 0.5, 1])
    expect(elec.resource.shareIn).toBeCloseTo(0.6)
    expect(elec.resource.shareOut).toBeCloseTo(0.5)
  })
  it('la part d\'un flux caché par un filtre compte quand même dans le bilan de la machine (avant filtres)', () => {
    const rows = [row('reseau', 'chaudiere', 'elec', 50, { estimated_share: 1 }), row('chaudiere', 'formeuse', 'elec', 50, { estimated_share: 0 })]
    const m = buildSankey({ ...opts(rows), hiddenEntities: new Set(['reseau']) })
    expect(m.groups[0].resource.shareIn).toBe(1)
  })
  it('mode prix : la part du flux suit son montant', () => {
    const m = buildSankey(opts([row('reseau', 'chaudiere', 'elec', 100, { cost: 25, unit_price_avg: 0.25, uncosted_hours: 0, estimated_share: 0.4 })], true))
    expect(m.links[0].total).toBe(25)
    expect(m.links[0].estimatedShare).toBeCloseTo(0.4)
  })
})

describe('Sankey : étiquette de ruban', () => {
  const labelOf = (rows: EntityFlowRow[]): string[] => {
    const m = buildSankey(opts(rows))
    const layout = { ...sankeyLayout(1000, m), height: 600 }
    const option = buildSankeyOption({ model: m, theme: 'light', layout, tint: (c) => c, dpr: 1 }) as { series: { edgeLabel: { formatter: (p: { dataIndex: number }) => string } }[] }
    return m.links.map((_, i) => option.series[0].edgeLabel.formatter({ dataIndex: i }))
  }
  it('« ≈ » devant la quantité d\'un ruban estimé, rien devant un ruban mesuré', () => {
    const est = labelOf([row('reseau', 'chaudiere', 'elec', 100, { estimated_share: 1 })])
    expect(est).toEqual([`≈${NBSP}100${NBSP}kWh`])
    const mixed = labelOf([row('reseau', 'chaudiere', 'elec', 100, { estimated_share: 0.3 })])
    expect(mixed[0].startsWith('≈')).toBe(true)
    expect(labelOf([row('reseau', 'chaudiere', 'elec', 100)])).toEqual([`100${NBSP}kWh`])
  })
})
