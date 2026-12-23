import { describe, expect, it } from 'vitest'
import type { SeriesFlow } from '../../api/types'
import { HOUR, startOfLocalDay, toApiTime } from '../../lib/time'
import { closedBuckets } from './figures'
import { MAX_PERIOD_DAYS, buildAxis, isDrawableRange, measuredCoverage, priceCoverage, rebucket } from './buckets'
import { buildLayers, shownFlows, type EntityInfo } from './buildLayers'
import { computeGap, externalEntities, findRelays, isUsable, mergeGaps } from './unattributed'

const tz = 'Europe/Brussels'
const day = (date: string, hour: number) => toApiTime(startOfLocalDay(date, tz) + hour * HOUR)

/** Flux horaire : `values[h]` est la valeur de l'heure h du 4 décembre ; `undefined` = pas de mesure. */
const flow = (from: string, to: string, values: (number | null | undefined)[], usage: SeriesFlow['usage'] = 'consumption', resource = 'elec', is_loss = false): SeriesFlow => ({
  flow_code: `${from}>${to}:${resource}`, flow_name: null, from_entity: from, to_entity: to, resource, unit: 'kWh', color: '#f5a623', is_loss, usage,
  points: values.flatMap((v, h) => (v === undefined ? [] : [{ t: day('2026-12-04', h), v, hours: 1 }])),
})

describe('axe de la période', () => {
  it('toutes les barres de la période, même sans mesure', () => {
    const axis = buildAxis({ from: '2026-12-01', to: '2026-12-08' }, 'day', tz)
    expect(axis.times).toEqual(['2026-12-01', '2026-12-02', '2026-12-03', '2026-12-04', '2026-12-05', '2026-12-06', '2026-12-07'])
    expect(axis.expected).toEqual([24, 24, 24, 24, 24, 24, 24])
  })
  it('un jour de changement d’heure compte 25 ou 23 heures', () => {
    expect(buildAxis({ from: '2026-10-25', to: '2026-10-26' }, 'day', tz).expected).toEqual([25])
    expect(buildAxis({ from: '2026-03-29', to: '2026-03-30' }, 'day', tz).expected).toEqual([23])
  })
  it('semaines (du lundi) et mois, limités à la période', () => {
    const week = buildAxis({ from: '2026-12-04', to: '2026-12-09' }, 'week', tz)
    expect(week.times).toEqual(['2026-11-30', '2026-12-07'])
    expect(week.expected).toEqual([72, 48])
    expect(buildAxis({ from: '2026-11-30', to: '2026-12-02' }, 'month', tz).times).toEqual(['2026-11-01', '2026-12-01'])
  })
  it('période de 24 h donnée en instants', () => {
    const axis = buildAxis({ from: '2026-12-04T05:00:00Z', to: '2026-12-05T05:00:00Z' }, 'hour', tz)
    expect(axis.times).toHaveLength(24)
    expect(axis.times[0]).toBe('2026-12-04T05:00:00Z')
  })
  it('regroupe les heures ; une barre sans mesure n’a pas de point', () => {
    const axis = buildAxis({ from: '2026-12-03', to: '2026-12-05' }, 'day', tz)
    const [r] = rebucket([flow('a', 'm', [1, 2, undefined, 4])], axis)
    expect(r.points).toEqual([{ t: '2026-12-04', v: 7, hours: 3 }])
  })
  it('couverture des mesures : une heure compte une fois, quel que soit le nombre de flux', () => {
    const axis = buildAxis({ from: '2026-12-03', to: '2026-12-05' }, 'day', tz)
    const c = measuredCoverage([flow('a', 'm', [1, 2]), flow('a', 'n', [undefined, 3, 0])], axis)
    expect(c).toMatchObject({ hours: 3, total: 48, perBucket: [0, 3] })
    expect(c.first).toBe(Date.parse(day('2026-12-04', 0)))
    expect(c.end).toBe(Date.parse(day('2026-12-04', 3)))
  })
  it('couverture des prix : complète si tous les flux ont un prix, partielle si au moins un', () => {
    const axis = buildAxis({ from: '2026-12-04', to: '2026-12-05' }, 'day', tz)
    const c = priceCoverage([flow('a', 'm', [1, null, 3, null]), flow('a', 'n', [1, 2, null])], axis)
    expect([c.full.hours, c.some.hours]).toEqual([1, 3])
  })
  it('un flux jamais tarifé ne fait pas disparaître les montants des autres', () => {
    const axis = buildAxis({ from: '2026-12-04', to: '2026-12-05' }, 'day', tz)
    const c = priceCoverage([flow('a', 'm', [1, 2]), flow('a', 'n', [null, null])], axis)
    expect(c.full.perBucket).toEqual([0])
    expect(c.some.perBucket).toEqual([2])
  })
  it('un flux à 0 € à côté d’un flux sans prix ne donne aucun montant à montrer ; tout à 0 € reste un prix connu', () => {
    const axis = buildAxis({ from: '2026-12-04', to: '2026-12-05' }, 'day', tz)
    const c = priceCoverage([flow('solaire', 'm', [0, 0]), flow('a', 'm', [null, 5])], axis)
    expect([c.full.hours, c.some.hours]).toEqual([1, 1])
    expect(priceCoverage([flow('a', 'm', [0, 0])], axis).some.hours).toBe(2)
  })
  it('une période démesurée ou à l’envers n’est pas dessinée (année en cours de saisie)', () => {
    expect(isDrawableRange('2026-12-01', '2026-12-07')).toBe(true)
    expect(isDrawableRange('0002-12-01', '2026-12-07')).toBe(false)
    expect(isDrawableRange('2026-12-07', '2026-12-01')).toBe(false)
    expect(isDrawableRange('2024-01-01', '2024-01-01')).toBe(true)
    expect(isDrawableRange('2020-01-01', '2026-12-07')).toBe(false)
    expect(buildAxis({ from: '0202-12-01', to: '2026-12-07' }, 'month', tz).times).toEqual([])
  })
  it('sans période (projet sans aucune mesure) : un axe vide, pas une erreur', () => {
    expect(buildAxis({ from: '', to: '' }, 'day', tz)).toMatchObject({ times: [], expected: [] })
    expect(MAX_PERIOD_DAYS).toBeGreaterThanOrEqual(366)
  })
})

describe('relais', () => {
  const external = new Set(['reseau', 'egout'])
  const flows = [
    flow('solaire', 'tableau', [], 'transit'), flow('reseau', 'tableau', [], 'transit'), flow('solaire', 'reseau', [], 'transit'),
    flow('tableau', 'm1', []), flow('tableau', 'm2', []),
    // boucle d'eau : ni l'un ni l'autre n'a d'entrée à répartir
    flow('radiateur', 'formeuse', [], 'transit', 'eau'), flow('formeuse', 'radiateur', [], 'transit', 'eau'),
    // un stock n'est pas un relais
    flow('fournisseur', 'citerne', [], 'storage', 'mazout'), flow('citerne', 'm1', [], 'consumption', 'mazout'),
  ]
  it('seul le tableau électrique est un relais', () => {
    expect(findRelays(flows, external)).toEqual([{ entity: 'tableau', resource: 'elec' }])
  })
  it('un tableau qui injecte son surplus sur le réseau reste un relais', () => {
    const injection = [flow('reseau', 'tableau', [], 'transit'), flow('tableau', 'reseau', [], 'transit'), flow('tableau', 'm1', [])]
    expect(findRelays(injection, external)).toEqual([{ entity: 'tableau', resource: 'elec' }])
  })
  it('seuls les flux affichés comptent pour le prix', () => {
    const info = new Map<string, EntityInfo>(['tableau', 'm1', 'm2'].map((c) => [c, { name: c }]))
    const o = { mode: 'consumption' as const, hiddenEntities: new Set(['m2']), showLosses: true, info }
    const all = [flow('reseau', 'tableau', [], 'transit'), flow('tableau', 'm1', []), flow('tableau', 'm2', [])]
    expect(shownFlows(all, o).map((f) => f.to_entity)).toEqual(['m1'])
  })
  it('un équipement qui consomme aussi la ressource n’est pas un relais', () => {
    expect(findRelays([flow('a', 'x', [], 'transit'), flow('b', 'x', []), flow('x', 'c', [])], external)).toEqual([])
  })
  it('l’extérieur se déduit de la zone ou d’une zone parente', () => {
    const zones = [{ code: 'ext', parent_code: null, boundary: 'in' as const }, { code: 'sous', parent_code: 'ext' }, { code: 'usine', parent_code: null }]
    const entities = [{ code: 'reseau', zone_code: 'sous' }, { code: 'tableau', zone_code: 'usine' }, { code: 'libre', zone_code: null }]
    expect([...externalEntities(zones, entities)]).toEqual(['reseau'])
  })
})

describe('non attribué', () => {
  const axis = buildAxis({ from: '2026-12-04', to: '2026-12-05' }, 'day', tz)
  const relay = { entity: 'tableau', resource: 'elec' }
  const grid = (values: (number | undefined)[]) => flow('reseau', 'tableau', values, 'transit')

  it('entrée moins sorties mesurées, pertes déclarées comprises dans les sorties', () => {
    const gap = computeGap([grid([100, 100]), flow('tableau', 'm1', [40, 50]), flow('tableau', 'pertes', [10, 10], 'consumption', 'elec', true)], relay, axis)!
    expect(gap).toMatchObject({ input: 200, output: 110, perBucket: [90], skippedHours: 0 })
  })
  it('une sortie sans mesure reste dans l’écart', () => {
    expect(computeGap([grid([100, 100]), flow('tableau', 'm1', [40, undefined]), flow('tableau', 'm2', [])], relay, axis)!.perBucket).toEqual([160])
  })
  it('une heure sans une des entrées n’est pas calculée', () => {
    const solar = flow('solaire', 'tableau', [5, undefined], 'transit')
    expect(computeGap([grid([100, 100]), solar, flow('tableau', 'm1', [40, 50])], relay, axis)).toMatchObject({ input: 105, output: 40, skippedHours: 1 })
  })
  it('une entrée jamais mesurée n’est pas comptée, mais signalée', () => {
    const gap = computeGap([grid([100]), flow('solaire', 'tableau', [], 'transit'), flow('tableau', 'm1', [40])], relay, axis)!
    expect(gap.silentFrom).toEqual(['solaire'])
    expect(gap.input).toBe(100)
  })
  it('arrivée principale muette et sorties au-dessus du reste : écart inutilisable ; sinon c’est un minimum valable', () => {
    const solar = flow('solaire', 'tableau', [5], 'transit')
    expect(isUsable(computeGap([grid([]), solar, flow('tableau', 'm1', [40])], relay, axis)!)).toBe(false)
    expect(isUsable(computeGap([grid([100]), flow('solaire', 'tableau', [], 'transit'), flow('tableau', 'm1', [40])], relay, axis)!)).toBe(true)
  })
  it('sans aucune entrée mesurée il n’y a pas d’écart', () => {
    expect(computeGap([grid([]), flow('tableau', 'm1', [40])], relay, axis)).toBeNull()
  })
  it('des sorties supérieures à l’entrée : jamais de valeur négative, et c’est signalé', () => {
    const merged = mergeGaps([computeGap([grid([10]), flow('tableau', 'm1', [12])], relay, axis)!], axis.times.length)!
    expect(merged).toMatchObject({ values: [0], total: 0, negativeBars: 1 })
  })

  const info = new Map<string, EntityInfo>(['reseau', 'tableau', 'm1'].map((c) => [c, { name: c }]))
  const opts = { hiddenEntities: new Set<string>(), showLosses: true, info, palette: ['#1', '#2'], othersColor: '#999', times: axis.times, unattributed: { values: [60], total: 60 } }
  const bucketed = rebucket([grid([100]), flow('tableau', 'm1', [40])], axis)

  it('devient une couche du dessus de la pile, comptée dans le total Input', () => {
    const m = buildLayers(bucketed, { ...opts, mode: 'consumption' })
    expect(m.layers.map((l) => l.key)).toEqual(['m1|cons', 'unattributed'])
    expect(m.totals.cons).toBe(100)
    expect(m.layers[1]).toMatchObject({ unattributed: true, values: [60] })
  })
  it('en bilan : sous l’axe ; absente en production ; présente en euros (montant estimé)', () => {
    expect(buildLayers(bucketed, { ...opts, mode: 'balance' }).layers.find((l) => l.unattributed)!.values).toEqual([-60])
    expect(buildLayers(bucketed, { ...opts, mode: 'production' }).layers.some((l) => l.unattributed)).toBe(false)
    expect(buildLayers(bucketed, { ...opts, mode: 'consumption', money: true }).layers.some((l) => l.unattributed)).toBe(true)
  })
})

describe('buildAxis : une heure à venir n’est pas une heure sans valeur', () => {
  const until = Date.parse('2026-12-23T01:00:00+01:00')
  const period = { from: '2026-12-22', to: '2026-12-24' }
  it('au pas horaire, l’axe s’arrête à la dernière heure terminée', () => {
    const axis = buildAxis(period, 'hour', tz, until)
    expect(axis.times).toHaveLength(25)
    expect(axis.slot.size).toBe(25)
  })
  it('au pas du jour, le jour en cours reste incomplet (24 h attendues) et n’est pas dit fermé', () => {
    const axis = buildAxis(period, 'day', tz, until)
    expect(axis.times).toEqual(['2026-12-22', '2026-12-23'])
    expect(axis.expected).toEqual([24, 24])
    expect(axis.slot.size).toBe(25)
    expect(closedBuckets(axis, new Set(axis.slot.keys()))).toEqual([true, false])
  })
  it('un jour entièrement à venir n’est pas dessiné', () => {
    expect(buildAxis({ from: '2026-12-24', to: '2026-12-26' }, 'day', tz, until).times).toEqual([])
  })
})
