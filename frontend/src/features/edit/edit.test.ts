import { describe, expect, it } from 'vitest'
import { codeFromName, displayName, nameFields, namePayload, parseAttrValue, uniqueCode } from './codes'

describe('noms traduits', () => {
  it('un texte simple remplit le champ anglais ; un dictionnaire, chaque langue', () => {
    expect(nameFields('Boiler')).toEqual({ en: 'Boiler', fr: '', it: '' })
    expect(nameFields({ en: 'Steam', fr: 'Vapeur' })).toEqual({ en: 'Steam', fr: 'Vapeur', it: '' })
    expect(nameFields(null)).toEqual({ en: '', fr: '', it: '' })
  })
  it('seules les langues remplies sont écrites ; aucune = null', () => {
    expect(namePayload({ en: ' Shredder ', fr: '', it: 'Trituratore' })).toEqual({ en: 'Shredder', it: 'Trituratore' })
    expect(namePayload({ en: ' ', fr: '', it: '' })).toBeNull()
  })
  it('nom affiché : la langue demandée, sinon l’anglais, sinon une autre, sinon le code', () => {
    expect(displayName({ en: 'Steam', fr: 'Vapeur' }, 'fr')).toBe('Vapeur')
    expect(displayName({ en: 'Steam', fr: 'Vapeur' }, 'it')).toBe('Steam')
    expect(displayName({ it: 'Vapore' }, 'fr')).toBe('Vapore')
    expect(displayName('Mazout', 'it')).toBe('Mazout')
    expect(displayName({}, 'en', 'vapeur')).toBe('vapeur')
  })
})

describe('codes de configuration', () => {
  it('tire un code sans accents du nom', () => {
    expect(codeFromName('Broyeur de rebuts')).toBe('broyeur_de_rebuts')
    expect(codeFromName('  Électricité « verte » ')).toBe('electricite_verte')
    expect(codeFromName('Cœur n°2')).toBe('coeur_n_2')
    expect(codeFromName('2e compresseur')).toBe('x_2e_compresseur')
    expect(codeFromName('—')).toBe('')
  })

  it('évite les codes déjà pris', () => {
    const taken = new Set(['silo', 'silo_2'])
    expect(uniqueCode('silo', taken)).toBe('silo_3')
    expect(uniqueCode('cuve', taken)).toBe('cuve')
  })

  it('lit les nombres à la française', () => {
    expect(parseAttrValue('8 000')).toBe(8000)
    expect(parseAttrValue('1,5')).toBe(1.5)
    expect(parseAttrValue('-3')).toBe(-3)
    expect(parseAttrValue(' mazout ')).toBe('mazout')
    expect(parseAttrValue('1,5 kW')).toBe('1,5 kW')
    expect(parseAttrValue('true')).toBe(true)
  })
})
