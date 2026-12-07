import { describe, expect, it } from 'vitest'
import type { SeriesFlow } from '../../api/types'
import { HOUR, startOfLocalDay, toApiTime } from '../../lib/time'
import { buildAxis } from './buckets'
import { conversionRatio, sideOf } from './sheet'

const tz = 'Europe/Brussels'
const axis = buildAxis({ from: '2026-12-04', to: '2026-12-05' }, 'day', tz)
const at = (hour: number) => toApiTime(startOfLocalDay('2026-12-04', tz) + hour * HOUR)
/** `values[h]` : valeur de l'heure h ; `undefined` = pas de mesure. */
const flow = (from: string, to: string, resource: string, values: (number | undefined)[], is_loss = false, estimated_share?: number): SeriesFlow => ({
  flow_code: `${from}>${to}:${resource}`, flow_name: null, from_entity: from, to_entity: to, resource, unit: 'x', color: '#000', is_loss, usage: 'consumption', estimated_share,
  points: values.flatMap((v, h) => (v === undefined ? [] : [{ t: at(h), v, hours: 1 }])),
})
const options = { axis, closed: new Set([Date.parse(at(0))]), hiddenEntities: new Set<string>(), showLosses: true }

describe('Input et Output d’un équipement', () => {
  const flows = [
    flow('citerne', 'chaudiere', 'mazout', [2, 2]), flow('tableau', 'chaudiere', 'elec', [5]),
    flow('chaudiere', 'm1', 'vapeur', [10, 10]), flow('chaudiere', 'm2', 'vapeur', [30]), flow('chaudiere', 'm3', 'vapeur', []),
    flow('chaudiere', 'pertes', 'chaleur', [1], true),
  ]
  it('groupés par ressource dans l’ordre de la configuration, le plus gros flux d’abord', () => {
    const out = sideOf(flows, 'chaudiere', 'out', ['elec', 'vapeur', 'chaleur'], options)
    expect(out.map((g) => g.resource)).toEqual(['vapeur', 'chaleur'])
    expect(out[0]).toMatchObject({ total: 50, closed: 40 })
    expect(out[0].lines.map((l) => [l.neighbour, l.total])).toEqual([['m2', 30], ['m1', 20], ['m3', null]])
    expect(sideOf(flows, 'chaudiere', 'in', ['elec', 'mazout'], options).map((g) => g.resource)).toEqual(['elec', 'mazout'])
  })
  it('un flux sans valeur reste visible, sans 0 ; une ressource sans aucune valeur n’a pas de total', () => {
    const [g] = sideOf([flow('chaudiere', 'm3', 'vapeur', [])], 'chaudiere', 'out', [], options)
    expect(g.total).toBeNull()
    expect(g.lines[0].total).toBeNull()
  })
  it('chaque flux dit combien d’heures sont mesurées', () => {
    const out = sideOf(flows, 'chaudiere', 'out', ['vapeur', 'chaleur'], options)
    expect(out[0].lines.map((l) => l.hours)).toEqual([1, 2, 0])
  })
  it('les filtres retirent le voisin masqué et les pertes', () => {
    const out = sideOf(flows, 'chaudiere', 'out', [], { ...options, hiddenEntities: new Set(['m2']), showLosses: false })
    expect(out.map((g) => g.resource)).toEqual(['vapeur'])
    expect(out[0].total).toBe(20)
  })
})

describe('rendement d’une conversion déclarée', () => {
  it('sortie utile sur Input, sur les seules heures où tout est mesuré', () => {
    const flows = [flow('citerne', 'chaudiere', 'mazout', [1, 1, 1]), flow('chaudiere', 'm1', 'vapeur', [8, 8]), flow('chaudiere', 'm2', 'vapeur', [2, 2, 99])]
    expect(conversionRatio(flows, 'chaudiere', 'mazout', 'vapeur', axis)).toMatchObject({ input: 2, output: 20, value: 10, hours: 2 })
  })
  it('les pertes ne sont pas une sortie utile', () => {
    const flows = [flow('a', 'c', 'in', [10]), flow('c', 'b', 'out', [8]), flow('c', 'egout', 'out', [2], true)]
    expect(conversionRatio(flows, 'c', 'in', 'out', axis)!.value).toBe(0.8)
  })
  it('un flux jamais mesuré : pas de rendement plutôt qu’un rendement faux', () => {
    const flows = [flow('citerne', 'chaudiere', 'mazout', [1]), flow('chaudiere', 'm1', 'vapeur', [8]), flow('chaudiere', 'm2', 'vapeur', [])]
    expect(conversionRatio(flows, 'chaudiere', 'mazout', 'vapeur', axis)).toMatchObject({ value: null, hours: 0 })
  })
  it('sans Input consommé : pas de division par zéro ; sans les deux côtés : pas de conversion', () => {
    expect(conversionRatio([flow('a', 'c', 'in', [0]), flow('c', 'b', 'out', [0])], 'c', 'in', 'out', axis)!.value).toBeNull()
    expect(conversionRatio([flow('a', 'c', 'in', [1])], 'c', 'in', 'out', axis)).toBeNull()
  })
  it('la part estimée suit les quantités', () => {
    const flows = [flow('a', 'c', 'in', [10], false, 1), flow('c', 'b', 'out', [10])]
    expect(conversionRatio(flows, 'c', 'in', 'out', axis)!.estimated).toBe(0.5)
  })
})
