import { describe, expect, it } from 'vitest'
import { ApiError } from '../../api/client'
import type { PriceLine } from '../../api/types'
import { parseRoute } from '../../state/route'
import {
  NO_BAND, curveIsEmpty, curvePoints, daysRange, emptyForm, emptyGrid, formBody, formProblems, gridToPeriods, headlineLine, isLastKnown, paint,
  parseAmount, parsePriceInput, priceRange, parseSeriesText, periodsToGrid, presetGrid, pricingErrorKey, removeBand, resourceState, sortLines, uncoveredHours,
} from './model'

const line = (over: Partial<PriceLine>): PriceLine => ({
  resource: 'elec', entity: null, flow: null, is_revenue: false, derived: false, rhythm: 'fixed', now: null, range: null, current_version: null,
  origin: 'file', status: 'confirmed', next: null, warnings: [], versions_total: 1, versions: [], entity_names: null, flow_names: null, ...over,
})

describe('saisie d\'un nombre', () => {
  it('accepte virgule, point et espaces ; refuse le reste', () => {
    expect(parseAmount('0,95')).toBe(0.95)
    expect(parseAmount(' 1 234.5 ')).toBe(1234.5)
    expect(parseAmount('')).toBeNull()
    expect(parseAmount('abc')).toBeNull()
    expect(parseAmount('1,2,3')).toBeNull()
  })
  it('un prix peut valoir zéro mais pas être négatif ni absurde', () => {
    expect(parsePriceInput('0')).toBe(0)
    expect(parsePriceInput('-1')).toBeNull()
    expect(parsePriceInput('100001')).toBeNull()
  })
})

describe('grille horaire', () => {
  it('une grille vide a 168 heures sans plage', () => {
    expect(uncoveredHours(emptyGrid())).toBe(168)
  })
  it('peindre remplit un rectangle jours x heures', () => {
    const g = paint(emptyGrid(), [0, 1], 8, 10, 0)
    expect(uncoveredHours(g)).toBe(168 - 4)
    expect(g[0][8]).toBe(0)
    expect(g[2][8]).toBe(NO_BAND)
  })
  it('les exemples de départ couvrent toute la semaine', () => {
    for (const p of ['single', 'dayNight', 'weekend'] as const) expect(uncoveredHours(presetGrid(p).grid)).toBe(0)
  })
  it('grille -> plages : une plage par suite d\'heures, jours identiques regroupés', () => {
    const { grid } = presetGrid('dayNight')
    const periods = gridToPeriods(grid, [{ name: 'Jour', price: '0,2' }, { name: 'Nuit', price: '0,1' }])
    const day = periods.filter((p) => p.name === 'Jour')
    expect(day).toEqual([{ name: 'Jour', days: [1, 2, 3, 4, 5, 6, 7], hours: [7, 22], unit_price: 0.2 }])
    // la nuit traverse minuit : deux suites (0-7 et 22-24)
    expect(periods.filter((p) => p.name === 'Nuit').map((p) => p.hours)).toEqual([[0, 7], [22, 24]])
  })
  it('aller-retour : plages -> grille -> plages donne la même semaine', () => {
    const { grid } = presetGrid('weekend')
    const bands = [{ name: 'Semaine', price: '0,3' }, { name: 'Week-end', price: '0,1' }]
    const back = periodsToGrid(gridToPeriods(grid, bands), (v) => String(v))
    expect(back.grid).toEqual(grid)
    expect(back.bands.map((b) => b.name)).toEqual(['Semaine', 'Week-end'])
  })
  it('supprimer une plage vide ses heures et décale les suivantes', () => {
    const g = removeBand(presetGrid('dayNight').grid, 0)
    expect(g[0][12]).toBe(NO_BAND)
    expect(g[0][2]).toBe(0)
  })
})

describe('formulaire d\'une version', () => {
  it('prix fixe : le prix est obligatoire', () => {
    const f = emptyForm('fixed', '2026-11-15')
    expect(formProblems(f)).toEqual(['price_invalid'])
    expect(formBody({ ...f, price: '0,9' })).toMatchObject({ rhythm: 'fixed', unit_price: 0.9, valid_from: '2026-11-15', valid_to: null, status: 'confirmed' })
  })
  it('période limitée : fin obligatoire et après le début', () => {
    const f = { ...emptyForm('period', '2026-11-15'), price: '1' }
    expect(formProblems(f)).toEqual(['to_required'])
    expect(formProblems({ ...f, validTo: '2026-11-15' })).toEqual(['to_before'])
    expect(formProblems({ ...f, validTo: '2026-12-01' })).toEqual([])
    expect(formBody({ ...f, validTo: '2026-12-01' }).valid_to).toBe('2026-12-01')
  })
  it('grille horaire : noms, prix et couverture des 168 heures', () => {
    const f = emptyForm('schedule', '2026-11-15')
    expect(formProblems(f)).toContain('grid_incomplete')
    const ok = { ...f, ...{ grid: presetGrid('dayNight').grid, bands: [{ name: 'Jour', price: '0,2' }, { name: 'Nuit', price: '0,1' }] } }
    expect(formProblems(ok)).toEqual([])
    expect(formProblems({ ...ok, bands: [{ name: '', price: '0,2' }, { name: 'Nuit', price: '' }] })).toEqual(['band_name', 'band_price'])
    expect(formBody(ok).periods?.length).toBe(3)
  })
  it('marché : série obligatoire, coefficient positif, supplément numérique', () => {
    const f = emptyForm('market', '2026-11-15')
    expect(formProblems(f)).toEqual(['series_required'])
    expect(formProblems({ ...f, series: 's', multiplier: '-1', adder: 'x' })).toEqual(['multiplier_invalid', 'adder_invalid'])
    expect(formBody({ ...f, series: 's', multiplier: '1,2', adder: '0,01' })).toMatchObject({ series: 's', multiplier: 1.2, adder: 0.01 })
  })
  it('une date de début absente est refusée', () => {
    expect(formProblems({ ...emptyForm('fixed', ''), price: '1' })).toEqual(['from_required'])
  })
})

describe('valeurs collées d\'une série', () => {
  it('jour par jour : point-virgule, tabulation ou espace ; virgule décimale', () => {
    const r = parseSeriesText('2026-11-03;0,082\n2026-11-04\t0.09\n\n2026-11-05 0,1', 'day')
    expect(r.errors).toEqual([])
    expect(r.values).toEqual([{ t: '2026-11-03', price: 0.082 }, { t: '2026-11-04', price: 0.09 }, { t: '2026-11-05', price: 0.1 }])
  })
  it('heure par heure : date + heure', () => {
    const r = parseSeriesText('2026-11-03 14:00;0,08\n2026-11-03T15:00;0,07', 'hour')
    expect(r.values.map((v) => v.t)).toEqual(['2026-11-03T14:00', '2026-11-03T15:00'])
  })
  it('signale les lignes illisibles (numérotées à partir de 1) sans tout refuser', () => {
    const r = parseSeriesText('2026-11-03;0,08\nn\'importe quoi\n2026-11-05;-3\n2026-11-06;1', 'day')
    expect(r.errors).toEqual([2, 3])
    expect(r.values.length).toBe(2)
    expect(parseSeriesText('2026-11-03 14:00;1', 'day').errors).toEqual([1])
  })
  it('période de jours', () => {
    expect(daysRange('2026-11-29', '2026-12-02')).toEqual(['2026-11-29', '2026-11-30', '2026-12-01', '2026-12-02'])
    expect(daysRange('2026-12-02', '2026-11-29')).toEqual([])
    expect(daysRange('2026-01-01', '2030-01-01', 10).length).toBe(10)
  })
})

describe('lecture des lignes de prix', () => {
  it('une ressource sans ligne est « sans prix » ; un avertissement la met « à vérifier »', () => {
    expect(resourceState([])).toBe('unpriced')
    expect(resourceState([line({})])).toBe('priced')
    expect(resourceState([line({ warnings: ['series_stale'] })])).toBe('attention')
    expect(resourceState([line({ warnings: ['estimated'] })])).toBe('priced')
  })
  it('les lignes s\'affichent usine, équipement, flux ; coûts avant revenus', () => {
    const lines = [line({ flow: 'a>b:elec' }), line({ is_revenue: true }), line({ entity: 'x' }), line({})]
    expect(sortLines(lines).map((l) => [l.is_revenue, l.entity, l.flow])).toEqual([[false, null, null], [false, 'x', null], [false, null, 'a>b:elec'], [true, null, null]])
    expect(headlineLine(lines)?.entity).toBeNull()
  })
  it('sans prix pour toute l\'usine, la liste montre du moins cher au plus cher (eau de pluie gratuite, eau de ville payante)', () => {
    const at = (entity: string | null, unit_price: number, more: Partial<PriceLine> = {}) => line({ entity, now: { unit_price, period_name: null, price_at: '' }, ...more })
    expect(priceRange([at('pluie', 0), at('ville', 4.8), at('ville', 9, { is_revenue: true })])).toEqual({ min: 0, max: 4.8, count: 2 })
    expect(priceRange([at(null, 0.2), at('solaire', 0)])).toBeNull()
    expect(priceRange([at('ville', 4.8)])).toBeNull()
    expect(priceRange([at('a', 2), at('b', 2), line({ entity: 'c', now: null })])).toBeNull()
  })
  it('le prix « maintenant » d\'une série de marché ancienne est signalé comme dernière valeur connue', () => {
    expect(isLastKnown('2026-11-15T02:00:00+01:00', '2026-11-15T02:00:00+01:00')).toBe(false)
    expect(isLastKnown('2026-11-13T23:00:00+01:00', '2026-11-15T02:00:00+01:00')).toBe(true)
  })
})

describe('courbe', () => {
  it('un jour sans heure chiffrée est un trou, jamais zéro', () => {
    const pts = curvePoints([{ day: 'a', avg: 0.2, min: 0.1, max: 0.3, priced_hours: 24 }, { day: 'b', avg: null, min: null, max: null, priced_hours: 0 }])
    expect(pts[0].avg).toBe(0.2)
    expect(pts[1].avg).toBeNull()
    expect(curveIsEmpty([{ priced_hours: 0 }, { priced_hours: 0 }])).toBe(true)
    expect(curveIsEmpty([{ priced_hours: 0 }, { priced_hours: 3 }])).toBe(false)
  })
})

describe('erreurs de l\'API', () => {
  const err = (status: number, code: string) => new ApiError('x', status, '', code)
  it('un code métier connu donne son message', () => {
    expect(pricingErrorKey(err(422, 'periods_incomplete'))).toBe('prices.error.periods_incomplete')
    expect(pricingErrorKey(err(409, 'series_in_use'))).toBe('prices.error.series_in_use')
  })
  it('sinon on retombe sur le statut HTTP', () => {
    expect(pricingErrorKey(err(403, 'forbidden'))).toBe('error.forbidden')
    expect(pricingErrorKey(err(0, ''))).toBe('error.network')
    expect(pricingErrorKey(new Error('boum'))).toBe('error.generic')
  })
})

describe('route', () => {
  it('#/prix ouvre l\'écran Prix avec la ressource choisie', () => {
    const r = parseRoute('#/prix?resource=elec')
    expect(r.name).toBe('prix')
    expect(r.params.get('resource')).toBe('elec')
  })
})
