import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
import { ICONS, PICTOGRAMS, resourceIcon } from './icons'
import { EQUIPMENT_SYMBOLS, RESOURCE_SYMBOLS, SYMBOL_ICONS, schemaSymbol } from './symbols'

const inside = { boundary: null, stock: null }

describe('symboles techniques', () => {
  it("portent un nom accepté par le fichier d'usine et n'écrasent aucun pictogramme", () => {
    const names = [...EQUIPMENT_SYMBOLS, ...RESOURCE_SYMBOLS].flatMap((g) => Object.keys(g.symbols))
    expect(new Set(names).size).toBe(names.length)
    expect(names.every((n) => /^tech-[a-z0-9-]+$/.test(n))).toBe(true)
    expect(Object.keys(PICTOGRAMS).filter((n) => n in SYMBOL_ICONS)).toEqual([])
    expect(resourceIcon({ icon: 'tech-steam', category: 'energy' })).toBe(ICONS['tech-steam'])
  })
  it('un symbole choisi passe toujours, même hors de l\'usine ou sur un stock', () => {
    expect(schemaSymbol('tech-pump', inside)).toBe('tech-pump')
    expect(schemaSymbol('tech-vacuum', { boundary: null, stock: 'other' })).toBe('tech-vacuum')
    expect(schemaSymbol('tech-transformer', { boundary: 'in' })).toBe('tech-transformer')
  })
  it('un pictogramme déjà choisi devient son équivalent technique', () => {
    expect(schemaSymbol('flame', inside)).toBe('tech-boiler')
    expect(schemaSymbol('barrel', { boundary: null, stock: 'other' })).toBe('tech-tank-horizontal')
    expect(schemaSymbol('cylinder', { boundary: null, stock: 'other' })).toBe('tech-tank')
    expect(schemaSymbol('cylinder', { boundary: null, stock: 'material' })).toBe('tech-silo')
  })
  it('sans équivalent : rôle déduit des flux, sinon le pictogramme tel quel', () => {
    expect(schemaSymbol('building-2', { boundary: 'in' })).toBe('tech-arrival')
    expect(schemaSymbol('package-check', { boundary: 'out' })).toBe('tech-departure')
    expect(schemaSymbol(null, { boundary: null, stock: 'other' })).toBe('tech-tank')
    expect(schemaSymbol(null, inside)).toBe('tech-equipment')
    expect(schemaSymbol('snowflake', inside)).toBeNull()
  })
  it("les fichiers d'usine du dépôt n'utilisent que des noms du catalogue", () => {
    for (const file of ['usine_demo.yaml', 'projects/usine_fixolite.yaml', 'projects/usine_pilote.yaml']) {
      const yaml = readFileSync(new URL(`../../../config/${file}`, import.meta.url), 'utf8')
      expect([...yaml.matchAll(/\bicon: ([a-z0-9-]+)/g)].map((m) => m[1]).filter((n) => !(n in ICONS)), file).toEqual([])
    }
  })
})
