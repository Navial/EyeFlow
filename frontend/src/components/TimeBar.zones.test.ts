/**
 * Barre de temps dans un fuseau éloigné (Pacific/Auckland) et décalé de 30 / 45 minutes (Asia/Kolkata, Asia/Kathmandu) : les mesures commencent à l'heure UTC
 * pleine, donc à xx:30 / xx:45 locales. Le sélecteur d'heure propose les VRAIES heures de mesure du jour local (et pas 24 heures rondes qui n'existent pas),
 * et la date affichée est celle du fuseau de l'usine, pas celle du navigateur. Rendu côté serveur, sans navigateur.
 */
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import type { SiteInfo } from '../api/types'
import { setCurrentLang } from '../i18n/core'
import { FiltersProvider } from '../state/filters'
import { TimeBar } from './TimeBar'

const site = (timezone: string, first: string, last: string): SiteInfo => ({
  code: 'demo', name: 'Démo', timezone, currency: 'EUR', counts: { entities: 1, flows: 1, zones: 1, resources: 1 },
  measurements: { first, last, end_exclusive: last, rows: 10, current_hour: last },
} as SiteInfo)

const render = (s: SiteInfo) => renderToStaticMarkup(createElement(FiltersProvider, null, createElement(TimeBar, { site: s })))
const options = (html: string): string[] => [...html.matchAll(/<option[^>]*>([^<]*)<\/option>/g)].map((m) => m[1])

beforeEach(() => setCurrentLang('en'))
afterEach(() => setCurrentLang('en'))

describe('TimeBar : fuseaux décalés', () => {
  it('Kolkata : 24 heures de mesure, de 00:30 à 23:30, et l’heure affichée garde ses 30 minutes', () => {
    const html = render(site('Asia/Kolkata', '2026-11-01T00:30:00+05:30', '2026-11-18T17:30:00+05:30'))
    const hours = options(html)
    expect(hours).toHaveLength(24)
    expect(hours[0]).toBe('00:30')
    expect(hours[23]).toBe('23:30')
    expect(hours).not.toContain('00:00')
    expect(html).toContain('value="2026-11-18"')
    expect(hours).toContain('17:30')                                                  // l’heure choisie garde ses 30 minutes dans le sélecteur ; plus de libellé en doublon
  })
  it('Kathmandu : 45 minutes', () => {
    const html = render(site('Asia/Kathmandu', '2026-11-01T00:45:00+05:45', '2026-11-18T17:45:00+05:45'))
    const hours = options(html)
    expect(hours[0]).toBe('00:45')
    expect(hours[23]).toBe('23:45')
    expect(hours).toContain('17:45')
  })
  it('Auckland : jour du fuseau de l’usine (UTC+13), heures rondes ; le 27/09/2026 n’a que 23 heures', () => {
    const html = render(site('Pacific/Auckland', '2026-09-01T00:00:00+12:00', '2026-11-19T06:00:00+13:00'))
    expect(html).toContain('value="2026-11-19"')                                     // 2026-11-18T17:00Z est déjà le 19 à Auckland
    expect(options(html)).toHaveLength(24)
    expect(options(html)[0]).toBe('00:00')
    const spring = render(site('Pacific/Auckland', '2026-09-01T00:00:00+12:00', '2026-09-27T10:00:00+13:00'))
    expect(options(spring)).toHaveLength(23)
  })
  it('Bruxelles inchangé : 24 heures rondes, « 17 h » en français', () => {
    setCurrentLang('fr')
    const html = render(site('Europe/Brussels', '2026-11-01T00:00:00+01:00', '2026-11-18T17:00:00+01:00'))
    expect(options(html)).toHaveLength(24)
    expect(options(html)[0]).toBe('00 h')
    expect(options(html)[17]).toBe('17 h')
  })
})
