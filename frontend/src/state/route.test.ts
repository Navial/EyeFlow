import { describe, expect, it } from 'vitest'
import { legacyRedirect, parseRoute, routeHref } from './route'

describe('routage par ancre', () => {
  it('les écrans existants ne changent pas', () => {
    expect(parseRoute('#/usine').name).toBe('usine')
    expect(parseRoute('#/consommations').name).toBe('consommations')
    expect(parseRoute('#/consommations?resource=elec').params.get('resource')).toBe('elec')
    // ancienne adresse de l'écran « Couches » : mêmes paramètres
    expect(legacyRedirect('#/couches')).toBe('#/consommations')
    expect(legacyRedirect('#/couches?entity=chaudiere')).toBe('#/consommations?entity=chaudiere')
    expect(parseRoute('#/couches?resource=elec').name).toBe('consommations')
    expect(parseRoute('#/couches?resource=elec').params.get('resource')).toBe('elec')
  })
  it('#/couts est reconnu', () => {
    expect(parseRoute('#/couts').name).toBe('couts')
  })
  it('#/docs est reconnu, avec ses paramètres', () => {
    const r = parseRoute('#/docs?page=3&lang=fr')
    expect(r.name).toBe('docs')
    expect(r.params.get('page')).toBe('3')
    expect(r.params.get('lang')).toBe('fr')
  })
  it('#/admin est reconnu', () => {
    expect(parseRoute('#/admin').name).toBe('admin')
    expect(parseRoute('#admin').name).toBe('admin')
  })
  it('#/flux est reconnu, avec la fiche, l’étape et l’assistant demandés', () => {
    expect(parseRoute('#/flux').name).toBe('flux')
    const r = parseRoute('#/flux?flow=chaudiere%3Ebrulerie%3Amazout&step=valeur')
    expect(r.name).toBe('flux')
    expect(r.params.get('flow')).toBe('chaudiere>brulerie:mazout')
    expect(r.params.get('step')).toBe('valeur')
    expect(parseRoute('#/flux?new=1').params.get('new')).toBe('1')
  })
  it('#/alerts est reconnu, avec son onglet et ses statuts', () => {
    expect(parseRoute('#/alerts').name).toBe('alerts')
    const r = parseRoute('#/alerts?tab=rules&status=open')
    expect(r.name).toBe('alerts')
    expect(r.params.get('tab')).toBe('rules')
    expect(r.params.get('status')).toBe('open')
    expect(routeHref('alerts', { tab: 'hours' })).toBe('#/alerts?tab=hours')
    expect(routeHref('alerts')).toBe('#/alerts')
  })
  it('#/settings est reconnu, avec sa rubrique', () => {
    expect(parseRoute('#/settings').name).toBe('settings')
    const r = parseRoute('#/settings?section=hours')
    expect(r.name).toBe('settings')
    expect(r.params.get('section')).toBe('hours')
    expect(routeHref('settings', { section: 'danger' })).toBe('#/settings?section=danger')
  })
  it('l’ancienne adresse #/alerts?tab=hours mène aux horaires des paramètres de l’usine ; les autres ancres d’alertes ne bougent pas', () => {
    expect(legacyRedirect('#/alerts?tab=hours')).toBe('#/settings?section=hours')
    expect(legacyRedirect('#/alerts?status=open&tab=hours')).toBe('#/settings?section=hours')
    expect(legacyRedirect('#/alerts?tab=rules')).toBeNull()
    expect(legacyRedirect('#/alerts')).toBeNull()
    expect(legacyRedirect('#/flux?tab=hours')).toBeNull()
    const r = parseRoute('#/alerts?tab=hours')
    expect(r.name).toBe('settings')
    expect(r.params.get('section')).toBe('hours')
  })
  it('routeHref écrit l’ancre et relit ce que parseRoute attend', () => {
    expect(routeHref('usine')).toBe('#/usine')
    expect(routeHref('flux', {})).toBe('#/flux')
    const href = routeHref('flux', { flow: 'a>b:elec', step: 'controle' })
    expect(href).toBe('#/flux?flow=a%3Eb%3Aelec&step=controle')
    expect(parseRoute(href).params.get('flow')).toBe('a>b:elec')
  })
  it('ancre absente ou inconnue : écran Usine', () => {
    expect(parseRoute('').name).toBe('usine')
    expect(parseRoute('#').name).toBe('usine')
    expect(parseRoute('#/nimportequoi').name).toBe('usine')
  })
})
