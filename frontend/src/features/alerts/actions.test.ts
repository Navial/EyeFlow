import { describe, expect, it } from 'vitest'
import type { AlertRow } from '../../api/alertTypes'
import { alertAction } from './actions'

const alert = (over: Partial<AlertRow>): AlertRow => ({
  id: 1, rule: 'no_data', severity: 'warning', status: 'open', flow: null, entity: null, resource: null,
  message: null, started_at: '2026-12-09T10:00:00+01:00', last_seen_at: null, ended_at: null, detail: null, ack: null, ...over,
})

describe('alertAction : quoi faire, et où regarder', () => {
  it('aucune valeur reçue : vérifier le capteur, bouton vers l\'étape « Valeur » du flux', () => {
    const a = alertAction(alert({ rule: 'no_data', flow: 'a>b:elec' }))
    expect(a?.sentence).toBe('alerts.act.no_data')
    expect(a?.href).toBe('#/flux?flow=a%3Eb%3Aelec&step=valeur')
    expect(a?.label).toBe('alerts.detail.openFlow')
  })
  it('consommation hors ouverture ou anormale : bouton vers les consommations de l\'équipement', () => {
    expect(alertAction(alert({ rule: 'off_hours_consumption', entity: 'four', resource: 'elec' }))?.href).toBe('#/consommations?entity=four&resource=elec')
    expect(alertAction(alert({ rule: 'abnormal_high', entity: 'four' }))?.href).toBe('#/consommations?entity=four')
  })
  it('stock bas : bouton vers le stock sur le plan de l\'usine', () => {
    const a = alertAction(alert({ rule: 'stock_low', entity: 'silo' }))
    expect(a).toMatchObject({ sentence: 'alerts.act.stock_low', label: 'alerts.act.openStock', href: '#/usine?entity=silo' })
  })
  it('maximum dépassé, bascule de source, dérive : bouton vers le flux', () => {
    for (const rule of ['max_exceeded', 'source_fallback', 'source_drift']) expect(alertAction(alert({ rule, flow: 'a>b:elec' }))?.href).toContain('#/flux?flow=')
  })
  it('sans flux ou sans équipement, la phrase reste mais il n\'y a pas de bouton', () => {
    expect(alertAction(alert({ rule: 'no_data' }))).toMatchObject({ sentence: 'alerts.act.no_data', label: null, href: null })
    expect(alertAction(alert({ rule: 'stock_low' }))).toMatchObject({ label: null, href: null })
  })
  it('une alerte résolue ou d\'une règle inconnue n\'a pas d\'action', () => {
    expect(alertAction(alert({ status: 'resolved', flow: 'a>b:elec' }))).toBeNull()
    expect(alertAction(alert({ rule: 'inconnue', flow: 'a>b:elec' }))).toBeNull()
  })
  it('la variante du message l\'emporte sur la règle (aucune source ne répond)', () => {
    const a = alertAction(alert({ rule: 'source_fallback', flow: 'a>b:elec', message: { key: 'alerts.msg.source_none', params: {} } }))
    expect(a?.sentence).toBe('alerts.act.source_none')
  })
})
