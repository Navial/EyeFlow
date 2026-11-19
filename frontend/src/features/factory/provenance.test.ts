import { afterEach, describe, expect, it } from 'vitest'
import type { GraphEdge } from '../../api/types'
import { setCurrentLang } from '../../i18n'
import { NBSP } from '../../lib/format'
import { aggregateEdges, buildStructure, chipsByNode, hourBillShare } from './model'
import { chipValue } from './nodes'

afterEach(() => setCurrentLang('en'))

const nodes = [
  { code: 'tableau', name: 'Tableau', zone: null, storage: null },
  { code: 'a', name: 'A', zone: 'prod', storage: null },
  { code: 'b', name: 'B', zone: 'prod', storage: null },
  { code: 'c', name: 'C', zone: null, storage: null },
]
const zones = [{ code: 'prod', name: 'Production', parent_code: null }]
const s = buildStructure(nodes, zones)
const none = new Set<string>()

const edge = (code: string, from: string, to: string, quantity: number | null, extra: Partial<GraphEdge> = {}): GraphEdge => ({
  code, name: null, from_entity: from, to_entity: to, resource: 'elec', unit: 'kWh', color: '#F5A623', is_loss: false, mode: 'measured', quantity, quality: 0, cost: null, ...extra,
})

describe('provenance dans les flux du diagramme', () => {
  it('sans champ de provenance (ancien serveur) : rien ne change, part nulle et pas de source', () => {
    const [e] = aggregateEdges([edge('f1', 'tableau', 'a', 10)], s, none)
    expect(e.estimatedShare).toBe(0)
    expect(e.sourceKind).toBeNull()
  })
  it('un flux porte sa part estimée et son type de source', () => {
    const agg = aggregateEdges([
      edge('f1', 'tableau', 'a', 10, { estimated_share: 1, source_kind: 'estimate' }),
      edge('f2', 'tableau', 'c', 10, { estimated_share: 0.25, source_kind: 'mixed' }),
      edge('f3', 'a', 'c', 10, { estimated_share: 0, source_kind: 'sensor' }),
    ], s, none)
    expect(agg.map((e) => [e.codes[0], e.estimatedShare, e.sourceKind])).toEqual([['f1', 1, 'estimate'], ['f2', 0.25, 'mixed'], ['f3', 0, 'sensor']])
  })
  it('zone repliée : la part des flux réunis est pondérée par la quantité', () => {
    // vers « production » : 30 kWh estimés (a) + 70 kWh mesurés (b) = 30 %
    const agg = aggregateEdges([
      edge('f1', 'tableau', 'a', 30, { estimated_share: 1, source_kind: 'estimate' }),
      edge('f2', 'tableau', 'b', 70, { estimated_share: 0, source_kind: 'sensor' }),
    ], s, new Set(['prod']))
    expect(agg).toHaveLength(1)
    expect(agg[0].count).toBe(2)
    expect(agg[0].estimatedShare).toBeCloseTo(0.3)
    expect(agg[0].sourceKind).toBe('mixed')
  })
  it('flux réunis du même type : ce type ; un flux sans source côtoie un capteur comme une mesure', () => {
    const same = aggregateEdges([
      edge('f1', 'tableau', 'a', 5, { estimated_share: 1, source_kind: 'estimate' }),
      edge('f2', 'tableau', 'b', 5, { estimated_share: 1, source_kind: 'estimate' }),
    ], s, new Set(['prod']))[0]
    expect(same.sourceKind).toBe('estimate')
    expect(same.estimatedShare).toBe(1)
    const withNone = aggregateEdges([
      edge('f1', 'tableau', 'a', 5, { source_kind: 'sensor' }),
      edge('f2', 'tableau', 'b', 5),
    ], s, new Set(['prod']))[0]
    expect(withNone.sourceKind).toBe('sensor')
    expect(withNone.estimatedShare).toBe(0)
    const allNone = aggregateEdges([edge('f1', 'tableau', 'a', 5), edge('f2', 'tableau', 'b', 5)], s, new Set(['prod']))[0]
    expect(allNone.sourceKind).toBeNull()
  })
  it('un flux à quantité nulle ou inconnue ne pèse pas dans la part d\'une zone repliée', () => {
    const agg = aggregateEdges([
      edge('f1', 'tableau', 'a', 0, { estimated_share: 1 }),
      edge('f2', 'tableau', 'b', 40, { estimated_share: 0 }),
    ], s, new Set(['prod']))[0]
    expect(agg.estimatedShare).toBe(0)
    const unknown = aggregateEdges([
      edge('f1', 'tableau', 'a', null, { estimated_share: 1 }),
      edge('f2', 'tableau', 'b', 40, { estimated_share: 0.5 }),
    ], s, new Set(['prod']))[0]
    expect(unknown.estimatedShare).toBeCloseTo(0.5)
  })
  it('le filtre est appliqué avant la part : un flux masqué ne compte pas', () => {
    const agg = aggregateEdges([
      edge('f1', 'tableau', 'a', 30, { estimated_share: 1 }),
      edge('f2', 'tableau', 'b', 70, { estimated_share: 0 }),
    ], s, new Set(['prod']), (e) => e.to_entity !== 'a')[0]
    expect(agg.count).toBe(1)
    expect(agg.estimatedShare).toBe(0)
  })
})

describe('pastilles des nœuds', () => {
  const agg = aggregateEdges([
    edge('f1', 'tableau', 'a', 30, { estimated_share: 1, cost: 6 }),
    edge('f2', 'tableau', 'b', 70, { estimated_share: 0, cost: 14 }),
    edge('f3', 'tableau', 'c', 10, { estimated_share: 0 }),
  ], s, none, () => true, new Set(['elec']))
  const chips = chipsByNode(agg)

  it('une pastille réunit plusieurs flux : part pondérée par la quantité', () => {
    const out = chips.get('e:tableau')!.find((c) => c.dir === 'out')!
    expect(out.quantity).toBe(110)
    expect(out.estimatedShare).toBeCloseTo(30 / 110)
    expect(chips.get('e:a')!.find((c) => c.dir === 'in')!.estimatedShare).toBe(1)
    expect(chips.get('e:b')!.find((c) => c.dir === 'in')!.estimatedShare).toBe(0)
  })
  it('« ≈ » devant la valeur d\'une pastille estimée (quantité, quantité détaillée, euros) ; rien devant une pastille mesurée', () => {
    setCurrentLang('en')
    const est = chips.get('e:a')!.find((c) => c.dir === 'in')!
    const measured = chips.get('e:b')!.find((c) => c.dir === 'in')!
    expect(chipValue(est, { lod: 1, euro: false, currency: 'EUR' })).toBe(`≈${NBSP}30`)
    expect(chipValue(est, { lod: 2, euro: false, currency: 'EUR' })).toBe(`≈${NBSP}30${NBSP}kWh`)
    expect(chipValue(est, { lod: 2, euro: true, currency: 'EUR' }).startsWith('≈')).toBe(true)
    expect(chipValue(measured, { lod: 1, euro: false, currency: 'EUR' })).toBe('70')
    expect(chipValue(measured, { lod: 2, euro: false, currency: 'EUR' })).toBe(`70${NBSP}kWh`)
    expect(chipValue(measured, { lod: 2, euro: true, currency: 'EUR' }).startsWith('≈')).toBe(false)
  })
  it('une pastille sans valeur (—) n\'est jamais estimée', () => {
    const none2 = chipsByNode(aggregateEdges([edge('f1', 'tableau', 'a', null, { estimated_share: 1 })], s, none))
    expect(chipValue(none2.get('e:a')![0], { lod: 1, euro: false, currency: 'EUR' })).toBe('—')
  })
})

describe('bandeau « argent » : part estimée de l\'heure', () => {
  const roles = { isIn: (c: string) => c === 'reseau' }
  const e = (from: string, to: string, quantity: number, cost: number | null, estimated_share?: number) =>
    ({ resource: 'elec', from_entity: from, to_entity: to, quantity, cost, unit_price: null, price_period: null, estimated_share })

  it('pondérée par le coût des flux qui touchent le réseau ; les autres flux ne comptent pas', () => {
    const edges = [e('reseau', 'tableau', 50, 14, 1), e('reseau', 'tableau', 50, 6, 0), e('tableau', 'a', 99, 99, 1)]
    expect(hourBillShare(edges, roles)).toBeCloseTo(14 / 20)
  })
  it('un revenu (injection) pèse comme une dépense', () => {
    expect(hourBillShare([e('reseau', 'tableau', 50, 10, 0), e('solaire', 'reseau', 10, -10, 1)], roles)).toBeCloseTo(0.5)
  })
  it('sans champ de provenance, sans coût ou sans flux : 0', () => {
    expect(hourBillShare([e('reseau', 'tableau', 50, 14)], roles)).toBe(0)
    expect(hourBillShare([e('reseau', 'tableau', 50, null, 1)], roles)).toBe(0)
    expect(hourBillShare([], roles)).toBe(0)
  })
})
