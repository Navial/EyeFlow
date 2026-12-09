import { describe, expect, it } from 'vitest'
import { hasNoMeasurements, showNoDataBanner } from './noData'

const withRows = { measurements: { first: '2026-01-01T00:00:00+01:00', last: '2026-01-02T00:00:00+01:00', end_exclusive: null, rows: 48, current_hour: null } }
const empty = { measurements: { first: null, last: null, end_exclusive: null, rows: 0, current_hour: null } }

describe('hasNoMeasurements', () => {
  it('bloc absent ou null : aucune mesure', () => {
    expect(hasNoMeasurements({ measurements: null })).toBe(true)
  })
  it('zéro ligne, sans dernière date : aucune mesure', () => {
    expect(hasNoMeasurements(empty)).toBe(true)
  })
  it('des lignes et une dernière date : des mesures', () => {
    expect(hasNoMeasurements(withRows)).toBe(false)
  })
  it('usine pas encore chargée : pas de bandeau', () => {
    expect(hasNoMeasurements(undefined)).toBe(false)
  })
})

describe('showNoDataBanner', () => {
  it('seulement sur les écrans de données', () => {
    for (const s of ['usine', 'consommations', 'flux', 'alerts', 'facture', 'prix']) expect(showNoDataBanner(empty, s)).toBe(true)
    for (const s of ['docs', 'settings', 'admin']) expect(showNoDataBanner(empty, s)).toBe(false)
  })
  it('jamais quand il y a des mesures', () => {
    expect(showNoDataBanner(withRows, 'usine')).toBe(false)
  })
})
