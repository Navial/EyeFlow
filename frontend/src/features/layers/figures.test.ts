import { describe, expect, it } from 'vitest'
import type { SiteSchedule } from '../../api/alertTypes'
import type { SeriesFlow } from '../../api/types'
import { HOUR, startOfLocalDay, toApiTime } from '../../lib/time'
import { buildAxis } from './buckets'
import type { EntityInfo } from './buildLayers'
import { closedBuckets, closedHours, commonHours, consumers, gapFigures, onlyHours, openClosedAxis, supplyOf } from './figures'
import { computeGap } from './unattributed'

const tz = 'Europe/Brussels'
const week = (open: [string, string][]) => ({ '1': open, '2': open, '3': open, '4': open, '5': open, '6': [], '7': [] })
const schedule = (closures: SiteSchedule['closures'] = [], open: [string, string][] = [['06:00', '22:00']]): SiteSchedule =>
  ({ timezone: tz, weekly: week(open), closures, declared: true })
/** 4 décembre 2026 : un vendredi ; le 5 un samedi. */
const axis = buildAxis({ from: '2026-12-04', to: '2026-12-06' }, 'day', tz)
const at = (date: string, hour: number) => toApiTime(startOfLocalDay(date, tz) + hour * HOUR)

const flow = (from: string, to: string, values: [string, number, number | null][], usage: SeriesFlow['usage'] = 'consumption', is_loss = false): SeriesFlow => ({
  flow_code: `${from}>${to}`, flow_name: null, from_entity: from, to_entity: to, resource: 'elec', unit: 'kWh', color: '#000', is_loss, usage,
  points: values.map(([date, hour, v]) => ({ t: at(date, hour), v, hours: 1 })),
})
const info = new Map<string, EntityInfo>(['reseau', 'solaire', 'tableau', 'm1', 'm2', 'fuites', 'fournisseur', 'citerne', 'chaudiere'].map((c) => [c, { name: c }]))
const options = (closed: Set<number>) => ({ hiddenEntities: new Set<string>(), showLosses: true, info, axis, closed })

describe('usine fermée', () => {
  it('nuit en semaine et week-end entier', () => {
    const closed = closedHours(schedule(), axis, tz)
    expect(closed.has(Date.parse(at('2026-12-04', 5)))).toBe(true)
    expect(closed.has(Date.parse(at('2026-12-04', 6)))).toBe(false)
    expect(closed.has(Date.parse(at('2026-12-04', 22)))).toBe(true)
    expect(closed.size).toBe(8 + 24)
    expect(closedBuckets(axis, closed)).toEqual([false, true])
    expect(openClosedAxis(axis, closed).expected).toEqual([16, 32])
  })
  it('une heure en partie ouverte compte comme ouverte', () => {
    expect(closedHours(schedule([], [['06:30', '22:00']]), axis, tz).has(Date.parse(at('2026-12-04', 6)))).toBe(false)
  })
  it('fermeture et ouverture exceptionnelles : la période la plus courte l’emporte', () => {
    const closed = closedHours(schedule([
      { from: '2026-12-01', to: '2026-12-31', label: 'travaux', kind: 'closed' },
      { from: '2026-12-05', to: '2026-12-05', label: 'rattrapage', kind: 'open' },
    ]), axis, tz)
    expect(closedBuckets(axis, closed)).toEqual([true, false])
  })
})

describe('qui consomme', () => {
  const closed = closedHours(schedule(), axis, tz)
  const flows = [
    flow('tableau', 'm1', [['2026-12-04', 8, 10], ['2026-12-05', 8, 5]]),
    flow('tableau', 'm2', [['2026-12-04', 8, 40]]),
    flow('tableau', 'chaudiere', []),
  ]
  it('du plus gros au plus petit, avec la part usine fermée et les équipements sans valeur à part', () => {
    const r = consumers(flows, options(closed))
    expect(r.rows.map((x) => [x.entity, x.total, x.closed])).toEqual([['m2', 40, 0], ['m1', 15, 5]])
    expect(r.silent).toEqual(['chaudiere'])
  })
})

describe('d’où vient la ressource', () => {
  const external = new Set(['reseau', 'fournisseur', 'fuites'])
  const h = (v: number): [string, number, number][] => [['2026-12-04', 8, v]]
  it('réseau et solaire ; le surplus renvoyé au réseau n’est pas un apport', () => {
    const s = supplyOf([
      flow('reseau', 'tableau', h(100), 'transit'), flow('solaire', 'tableau', h(0), 'transit'),
      flow('solaire', 'reseau', h(30), 'transit'), flow('tableau', 'm1', h(90)),
    ], external, options(new Set()))
    expect([s.kind, s.total, s.sources.map((x) => x.entity)]).toEqual(['entered', 100, ['reseau', 'solaire']])
  })
  it('un stock : ce qui en sort, pas la livraison', () => {
    const s = supplyOf([flow('fournisseur', 'citerne', h(7000), 'storage'), flow('citerne', 'chaudiere', h(50))], external, options(new Set()))
    expect([s.kind, s.total, s.sources.map((x) => x.entity)]).toEqual(['stock', 50, ['citerne']])
  })
  it('produite sur place, pertes vers l’extérieur comprises', () => {
    const s = supplyOf([flow('chaudiere', 'm1', h(8)), flow('chaudiere', 'fuites', h(2), 'consumption', true)], external, options(new Set()))
    expect([s.kind, s.total]).toEqual(['produced', 10])
  })
  it('les filtres ne changent pas l’apport', () => {
    const filtered = { ...options(new Set()), hiddenEntities: new Set(['reseau']), showLosses: false }
    const s = supplyOf([flow('reseau', 'tableau', h(100), 'transit'), flow('tableau', 'm1', h(90))], external, filtered)
    expect(s.total).toBe(100)
  })
  it('une origine sans valeur est signalée, pas mise à 0', () => {
    expect(supplyOf([flow('reseau', 'tableau', [], 'transit')], external, options(new Set())).sources[0].silent).toBe(true)
  })
})

describe('non mesuré et mêmes heures pour tous', () => {
  const at8 = Date.parse(at('2026-12-04', 8)), at9 = Date.parse(at('2026-12-04', 9))
  const pts = (...v: [number, number | null][]): [string, number, number | null][] => v.map(([h, x]) => ['2026-12-04', h, x])
  const grid = flow('reseau', 'tableau', pts([8, 100]), 'transit')
  const m1 = flow('tableau', 'm1', pts([8, 40], [9, 70]))
  const gap = computeGap([grid, m1], { entity: 'tableau', resource: 'elec' }, axis)!
  const hours = commonHours([gap])!

  it('les heures communes sont celles où l’arrivée est mesurée', () => {
    expect([...hours]).toEqual([at8])
    expect(consumers(onlyHours([grid, m1], hours), options(new Set())).rows[0]).toMatchObject({ total: 40, hours: 1 })
    expect(commonHours([])).toBeNull()
  })
  it('en quantités : entrée moins sorties', () => {
    expect(gapFigures([gap], hours, axis, new Set([at8]))).toMatchObject({ total: 60, closed: 60 })
  })
  it('en euros : au prix de ce qui sort du relais à cette heure', () => {
    const costs = [flow('reseau', 'tableau', pts([8, 10]), 'transit'), flow('tableau', 'm1', pts([8, 20], [9, 35]))]
    expect(gapFigures([gap], hours, axis, new Set(), { quantities: [grid, m1], costs }).total).toBe(30)
  })
  it('sans aucun prix : pas de montant, plutôt que 0 €', () => {
    const costs = [flow('tableau', 'm1', pts([8, null]))]
    expect(gapFigures([gap], hours, axis, new Set(), { quantities: [grid, m1], costs }).total).toBeNull()
    expect(hours.has(at9)).toBe(false)
  })
})
