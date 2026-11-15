import { describe, expect, it } from 'vitest'
import { normalizeOrder } from './sectionOrder'

const D = ['refills', 'bill', 'resources', 'machines']

describe('ordre des rubriques', () => {
  it("garde l'ordre mémorisé", () => {
    expect(normalizeOrder(['machines', 'bill', 'refills', 'resources'], D)).toEqual(['machines', 'bill', 'refills', 'resources'])
  })
  it('ignore une rubrique disparue ou en double, et complète avec les nouvelles', () => {
    expect(normalizeOrder(['bill', 'ancienne', 'bill', 'machines'], D)).toEqual(['bill', 'machines', 'refills', 'resources'])
  })
  it("retombe sur l'ordre par défaut si rien d'exploitable", () => {
    expect(normalizeOrder(null, D)).toEqual(D)
    expect(normalizeOrder('n’importe quoi', D)).toEqual(D)
  })
})
