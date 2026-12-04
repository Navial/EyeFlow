/**
 * Barre de temps : « En direct » (point vert) seulement quand la simulation tourne et est à jour ; sinon la barre dit « Dernières données »
 * (NOTES_O §11.3 : on n'affiche pas de temps réel qui n'existe pas). Rendu côté serveur, sans navigateur.
 */
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import type { LiveInfo, SiteInfo } from '../api/types'
import { setCurrentLang } from '../i18n/core'
import { FiltersProvider } from '../state/filters'
import { TimeBar } from './TimeBar'

const site = (live?: Partial<LiveInfo>): SiteInfo => ({
  code: 'demo', name: 'Démo', timezone: 'Europe/Brussels', currency: 'EUR', counts: { entities: 1, flows: 1, zones: 1, resources: 1 },
  measurements: { first: '2026-11-01T00:00:00+01:00', last: '2026-11-18T12:00:00+01:00', end_exclusive: '2026-11-18T13:00:00+01:00', rows: 10, current_hour: '2026-11-18T12:00:00+01:00' },
  ...(live ? { live: { enabled: false, mode: 'simulated', last_generated_hour: null, next_hour_at: null, lag_hours: null, ...live } } : {}),
} as SiteInfo)

const render = (s: SiteInfo) => renderToStaticMarkup(createElement(FiltersProvider, null, createElement(TimeBar, { site: s })))

beforeEach(() => setCurrentLang('fr'))
afterEach(() => setCurrentLang('en'))

describe('TimeBar : bouton « direct »', () => {
  it('simulation allumée et à jour : « En direct », point vert', () => {
    const h = render(site({ enabled: true, lag_hours: 0 }))
    expect(h).toContain('En direct')
    expect(h).toContain('is-live')
  })
  it('simulation éteinte : « Dernières données », pas de point vert, jamais « direct »', () => {
    for (const s of [site({ enabled: false, lag_hours: 0 }), site(), site({ enabled: false, lag_hours: 500 })]) {
      const h = render(s)
      expect(h).toContain('Dernières données')
      expect(h).not.toContain('is-live')
      expect(h).not.toMatch(/direct/i)
    }
  })
  it('simulation allumée mais en retard (rattrapage ou panne) ou sans heure simulée : pas de « direct »', () => {
    for (const lag of [5, null]) {
      const h = render(site({ enabled: true, lag_hours: lag }))
      expect(h).toContain('Dernières données')
      expect(h).not.toContain('is-live')
    }
  })
})
