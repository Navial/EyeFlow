import { describe, expect, it } from 'vitest'
import type { Refill, StockLevelRow } from '../../api/types'
import type { Axis } from '../layers/buckets'
import { alignLevels, gapRuns, refillMarks, splitEstimated } from './stockLevel'

const row = (t: string, level: number | null): StockLevelRow => ({ t, resource: 'mazout', level, level_min: level, level_max: level, net_change: null, capacity: 10000, estimated: false })
const refill = (over: Partial<Refill>): Refill => ({
  id: 1, kind: 'refill', entity: 'citerne', entity_name: 'Citerne', resource: 'mazout', unit: 'L', t: '2026-12-09T10:00:00+01:00', quantity: 5000, hours: 1,
  level_before: 1000, level_after: 6000, status: 'pending', unit_price: null, total_price: null, priced_at: null, priced_by: null, simulated: false, ...over,
})
const hours = [row('2026-12-09T09:00:00+01:00', 1000), row('2026-12-09T10:00:00+01:00', 6000), row('2026-12-09T11:00:00+01:00', null)]

describe('refillMarks : les pleins posés sur la courbe du niveau', () => {
  it('au pas horaire : le plein est posé sur l\'heure qui le contient, au niveau de cette heure', () => {
    expect(refillMarks(hours, [refill({})], 'citerne', 'mazout', 'hour')).toEqual([{ index: 1, level: 6000, quantity: 5000, kind: 'refill' }])
  })
  it('un fuseau écrit autrement désigne la même heure', () => {
    expect(refillMarks(hours, [refill({ t: '2026-12-09T09:00:00Z' })], 'citerne', 'mazout', 'hour')).toHaveLength(1)
  })
  it('au pas du jour : les pleins du même jour sont additionnés en un seul repère', () => {
    const days = [row('2026-12-08', 2000), row('2026-12-09', 7000)]
    const marks = refillMarks(days, [refill({ t: '2026-12-09T04:00:00+01:00', quantity: 1000 }), refill({ id: 2, kind: 'delivery', t: '2026-12-09T15:00:00+01:00', quantity: 500 })], 'citerne', 'mazout', 'day')
    expect(marks).toEqual([{ index: 1, level: 7000, quantity: 1500, kind: 'refill' }])
  })
  it('rien n\'est dessiné pour un plein écarté, un autre stock, une autre ressource, une heure hors période ou sans niveau', () => {
    const others = [refill({ status: 'dismissed' }), refill({ entity: 'silo' }), refill({ resource: 'sel' }), refill({ t: '2026-12-08T10:00:00+01:00' }), refill({ t: '2026-12-09T11:00:00+01:00' })]
    expect(refillMarks(hours, others, 'citerne', 'mazout', 'hour')).toEqual([])
  })
})

describe('alignLevels et gapRuns : la période choisie reste entière, les trous restent des trous', () => {
  const axis: Axis = {
    times: ['2026-12-09T08:00:00.000Z', '2026-12-09T09:00:00.000Z', '2026-12-09T10:00:00.000Z', '2026-12-09T11:00:00.000Z'],
    expected: [1, 1, 1, 1],
    slot: new Map([0, 1, 2, 3].map((i) => [Date.parse('2026-12-09T08:00:00.000Z') + i * 3_600_000, i])),
  }
  it('un historique plus court que la période laisse les premières cases sans niveau (jamais 0)', () => {
    const aligned = alignLevels(axis, [row('2026-12-09T10:00:00+00:00', 500), row('2026-12-09T11:00:00+00:00', 450)], 'hour')
    expect(aligned.map((r) => r.level)).toEqual([null, null, 500, 450])
    expect(aligned.map((r) => r.t)).toEqual([axis.times[0], axis.times[1], '2026-12-09T10:00:00+00:00', '2026-12-09T11:00:00+00:00'])
  })
  it('au pas du jour, la ligne se range par sa date', () => {
    const days: Axis = { times: ['2026-12-07', '2026-12-08', '2026-12-09'], expected: [24, 24, 24], slot: new Map() }
    expect(alignLevels(days, [row('2026-12-09', 400)], 'day').map((r) => r.level)).toEqual([null, null, 400])
  })
  it('les plages sans relevé : au début, au milieu, à la fin, ou toute la période', () => {
    expect(gapRuns([null, null, 5, null, 6, null])).toEqual([[0, 1], [3, 3], [5, 5]])
    expect(gapRuns([1, 2])).toEqual([])
    expect(gapRuns([null, null])).toEqual([[0, 1]])
  })
})

describe('splitEstimated : plein pour le relevé, pointillés pour l\'estimé', () => {
  const r = (level: number | null, estimated: boolean): StockLevelRow => ({ ...row('2026-12-09T09:00:00+01:00', level), estimated })
  it('les heures estimées passent en pointillés, rattachées aux points relevés voisins', () => {
    const rows = [r(10, false), r(9, false), r(8, true), r(7, true), r(9, false), r(null, false)]
    expect(splitEstimated(rows)).toEqual({
      measured: [10, 9, null, null, 9, null],
      estimated: [null, 9, 8, 7, 9, null],
    })
  })
  it('sans heure estimée, il n\'y a pas de pointillés', () => {
    expect(splitEstimated([r(1, false), r(null, false), r(2, false)]).estimated).toEqual([null, null, null])
  })
})
