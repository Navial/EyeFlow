import { describe, expect, it } from 'vitest'
import { parseRoute } from './route'

describe('routage par ancre', () => {
  it('les écrans existants ne changent pas', () => {
    expect(parseRoute('#/usine').name).toBe('usine')
    expect(parseRoute('#/couches').name).toBe('couches')
    expect(parseRoute('#/couches?resource=elec').params.get('resource')).toBe('elec')
  })
  it('#/admin est reconnu', () => {
    expect(parseRoute('#/admin').name).toBe('admin')
    expect(parseRoute('#admin').name).toBe('admin')
  })
  it('ancre absente ou inconnue : écran Usine', () => {
    expect(parseRoute('').name).toBe('usine')
    expect(parseRoute('#').name).toBe('usine')
    expect(parseRoute('#/nimportequoi').name).toBe('usine')
  })
})
