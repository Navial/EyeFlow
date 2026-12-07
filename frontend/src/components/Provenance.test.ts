import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, describe, expect, it } from 'vitest'
import { setCurrentLang } from '../i18n'
import { NBSP } from '../lib/format'
import { Approx, Prov, ProvenanceBadge, ShareNote } from './Provenance'

afterEach(() => setCurrentLang('en'))
const html = (node: Parameters<typeof renderToStaticMarkup>[0]) => renderToStaticMarkup(node)

describe('Approx', () => {
  it('rien pour une valeur mesurée ou sans part', () => {
    expect(html(createElement(Approx, { share: 0 }))).toBe('')
    expect(html(createElement(Approx, { share: undefined }))).toBe('')
    expect(html(createElement(Approx, { share: null }))).toBe('')
  })
  it('« ≈ » avec son libellé accessible (le sens ne dépend pas de la couleur)', () => {
    setCurrentLang('fr')
    const out = html(createElement(Approx, { share: 1 }))
    expect(out).toContain('≈')
    expect(out).toContain('role="img"')
    expect(out).toContain('aria-label="Valeur estimée"')
    expect(out).toContain(NBSP)
  })
})

describe('Prov', () => {
  it('valeur mesurée : le contenu tel quel, sans balise ajoutée', () => {
    expect(html(createElement(Prov, { share: 0 }, '120 kWh'))).toBe('120 kWh')
    expect(html(createElement(Prov, { share: undefined }, '120 kWh'))).toBe('120 kWh')
  })
  it('estimée : « ≈ » devant, infobulle « Estimated value »', () => {
    setCurrentLang('en')
    const out = html(createElement(Prov, { share: 1 }, '120 kWh'))
    expect(out).toContain('prov-v is-est')
    expect(out).toContain('title="Estimated value"')
    expect(out).toContain('120 kWh')
    expect(out.indexOf('≈')).toBeLessThan(out.indexOf('120 kWh'))
  })
  it('mixte : « ≈ » devant et l\'infobulle donne la part', () => {
    setCurrentLang('en')
    const out = html(createElement(Prov, { share: 0.18 }, '120 kWh'))
    expect(out).toContain('prov-v is-mixed')
    expect(out).toContain('title="18% estimated"')
    expect(out).toContain('≈')
  })
})

describe('ShareNote', () => {
  it('« dont 18 % estimé » pour une part mixte, rien pour une valeur mesurée', () => {
    setCurrentLang('it')
    expect(html(createElement(ShareNote, { share: 0.18, block: true }))).toContain('di cui 18% stimato')
    expect(html(createElement(ShareNote, { share: 0.18, block: true }))).toContain('is-block')
    expect(html(createElement(ShareNote, { share: 0 }))).toBe('')
    expect(html(createElement(ShareNote, { share: undefined }))).toBe('')
  })
})

describe('ProvenanceBadge', () => {
  it('Mesurée / Estimée / Mixte / Relevé manuel / Calculée selon la source puis le mode, « ≈ » seulement si estimée', () => {
    setCurrentLang('fr')
    const sensor = html(createElement(ProvenanceBadge, { sourceKind: 'sensor', mode: 'measured' }))
    expect(sensor).toContain('Mesurée par un capteur')
    expect(sensor).not.toContain('≈')
    const est = html(createElement(ProvenanceBadge, { sourceKind: 'estimate', share: 1 }))
    expect(est).toContain('Estimée')
    expect(est).toContain('≈')
    expect(est).toContain('is-estimated')
    const mixed = html(createElement(ProvenanceBadge, { sourceKind: 'mixed', share: 0.2 }))
    expect(mixed).toContain('Mixte')
    expect(mixed).toContain('≈')
    expect(html(createElement(ProvenanceBadge, { sourceKind: 'manual' }))).toContain('Relevé manuel')
    expect(html(createElement(ProvenanceBadge, { mode: 'computed', simulated: true }))).toContain('Valeur de démo (non mesurée)')
  })
  it('flux sans capteur : « Sans capteur », « démo » seulement si la valeur est réellement simulée (non-régression T2)', () => {
    setCurrentLang('fr')
    const real = html(createElement(ProvenanceBadge, { mode: 'computed' }))
    expect(real).toContain('Sans capteur')
    expect(real).not.toContain('démo')
    expect(html(createElement(ProvenanceBadge, { mode: 'computed', simulated: false }))).toContain('Sans capteur')
    // une mesure simulée d'un flux à capteur garde son libellé habituel : seul un flux sans capteur devient « Valeur de démo »
    expect(html(createElement(ProvenanceBadge, { sourceKind: 'sensor', mode: 'measured', simulated: true }))).toContain('Mesurée par un capteur')
    setCurrentLang('en')
    expect(html(createElement(ProvenanceBadge, { mode: 'computed' }))).toContain('No sensor')
    setCurrentLang('it')
    expect(html(createElement(ProvenanceBadge, { mode: 'computed' }))).toContain('Senza sensore')
  })
  it('en italien aussi', () => {
    setCurrentLang('it')
    expect(html(createElement(ProvenanceBadge, { sourceKind: 'estimate', share: 1 }))).toContain('Stimata')
    expect(html(createElement(ProvenanceBadge, { sourceKind: 'manual' }))).toContain('Lettura manuale')
  })
})
