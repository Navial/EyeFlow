import { describe, expect, it } from 'vitest'
import type { Refill } from '../../api/types'
import { setLang } from '../../i18n/core'
import { currencySymbol, usesDecimalComma } from '../../lib/format'
import { lastKnownPrice, loadSnoozed, nextPrompt, parsePrice, pendingRefills, priceInputText, saveSnoozed, sortRefills, totalPrice } from './model'

const refill = (over: Partial<Refill>): Refill => ({
  id: 1, entity: 'citerne_mazout', entity_name: 'Heating oil tank', resource: 'mazout', unit: 'L', t: '2026-10-16T08:00:00+02:00',
  quantity: 5000, hours: 1, level_before: 2000, level_after: 7000, status: 'pending', unit_price: null, total_price: null,
  priced_at: null, priced_by: null, simulated: true, ...over,
})

describe('parsePrice : le prix tapé à la main', () => {
  it('accepte la virgule ou le point décimal, les espaces et les entiers', () => {
    expect(parsePrice('0,95')).toBe(0.95)
    expect(parsePrice('0.95')).toBe(0.95)
    expect(parsePrice(' 1 234,5 ')).toBe(1234.5)
    expect(parsePrice('1 000')).toBe(1000)
    expect(parsePrice('2')).toBe(2)
  })
  it('refuse le vide, le zéro, le négatif, le texte, les doubles séparateurs et l’absurde', () => {
    for (const bad of ['', '  ', '0', '0,00', '0.0', '-1', '-0,5', 'abc', '0,9,5', '1.2.3', '0,', ',5', '1e3', '12 €', '100001', 'NaN', 'Infinity']) {
      expect(parsePrice(bad), JSON.stringify(bad)).toBeNull()
    }
  })
})

describe('montants', () => {
  it('le total est arrondi au centime', () => {
    expect(totalPrice(4111.67, 0.97)).toBe(3988.32)
    expect(totalPrice(5000, 0.9)).toBe(4500)
    expect(totalPrice(1, 0.004)).toBe(0)
  })
  it('un prix remis dans un champ suit la langue de saisie', () => {
    expect(priceInputText(0.9123456, false)).toBe('0.9123')
    expect(priceInputText(0.95, true)).toBe('0,95')
    expect(priceInputText(1, true)).toBe('1')
    expect(priceInputText(null, true)).toBe('')
    expect(priceInputText(undefined, false)).toBe('')
  })
  it('symbole de la devise et virgule décimale selon la langue', () => {
    setLang('fr')
    expect(usesDecimalComma()).toBe(true)
    expect(currencySymbol('EUR')).toBe('€')
    setLang('en')
    expect(usesDecimalComma()).toBe(false)
    setLang('en')
  })
})

describe('file d’attente des pleins à chiffrer', () => {
  const rows = [
    refill({ id: 3, t: '2026-10-29T08:00:00+01:00' }),
    refill({ id: 1, t: '2026-10-12T08:00:00+02:00', status: 'priced', unit_price: 0.9, total_price: 4500 }),
    refill({ id: 2, t: '2026-10-20T08:00:00+02:00' }),
    refill({ id: 4, t: '2026-10-21T08:00:00+02:00', status: 'dismissed' }),
  ]
  it('les pleins à chiffrer, du plus ancien au plus récent', () => {
    expect(pendingRefills(rows).map((r) => r.id)).toEqual([2, 3])
  })
  it('la liste met les pleins à chiffrer en tête, puis le reste du plus récent au plus ancien', () => {
    expect(sortRefills(rows).map((r) => r.id)).toEqual([2, 3, 4, 1])
  })
  it('le dernier prix connu est celui du plein chiffré le plus récent de la ressource', () => {
    expect(lastKnownPrice(rows, 'mazout')).toBe(0.9)
    expect(lastKnownPrice(rows, 'elec')).toBeNull()
    expect(lastKnownPrice([...rows, refill({ id: 9, t: '2026-10-30T08:00:00+01:00', status: 'priced', unit_price: 1.1 })], 'mazout')).toBe(1.1)
    expect(lastKnownPrice([], 'mazout')).toBeNull()
  })
  it('la fenêtre propose le plus ancien non reporté et compte les autres', () => {
    expect(nextPrompt(rows, new Set())).toMatchObject({ refill: { id: 2 }, others: 1 })
    expect(nextPrompt(rows, new Set([2]))).toMatchObject({ refill: { id: 3 }, others: 0 })
    expect(nextPrompt(rows, new Set([2, 3]))).toBeNull()
    expect(nextPrompt([], new Set())).toBeNull()
  })
})

describe('« plus tard » mémorisé pour la session', () => {
  const memory = () => {
    const data = new Map<string, string>()
    return { getItem: (k: string) => data.get(k) ?? null, setItem: (k: string, v: string) => void data.set(k, v) }
  }
  it('se retrouve au chargement suivant', () => {
    const store = memory()
    saveSnoozed(new Set([4, 7]), store)
    expect([...loadSnoozed(store)].sort()).toEqual([4, 7])
  })
  it('un contenu abîmé ou un stockage absent ne casse rien', () => {
    expect(loadSnoozed({ getItem: () => 'pas du json' }).size).toBe(0)
    expect(loadSnoozed({ getItem: () => '{"a":1}' }).size).toBe(0)
    expect(loadSnoozed({ getItem: () => '[1,"x",2.5,3]' })).toEqual(new Set([1, 3]))
    expect(loadSnoozed(null).size).toBe(0)
    expect(() => saveSnoozed(new Set([1]), { setItem: () => { throw new Error('quota') } })).not.toThrow()
    expect(() => saveSnoozed(new Set([1]), null)).not.toThrow()
  })
})
