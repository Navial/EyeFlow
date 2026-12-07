import { describe, expect, it } from 'vitest'
import { codeFromName, displayName, nameFields, nameKey, namePayload, nameTakenBy, nameVariants, parseQuantity, singleName, uniqueCode } from './codes'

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

describe('un seul champ « Nom »', () => {
  it('prérempli avec le texte simple, sinon le français, sinon l’anglais, sinon une autre langue', () => {
    expect(singleName('Mazout')).toBe('Mazout')
    expect(singleName({ en: 'Boiler', fr: 'Chaudière', it: 'Caldaia' })).toBe('Chaudière')
    expect(singleName({ en: 'Boiler', it: 'Caldaia' })).toBe('Boiler')
    expect(singleName({ it: 'Caldaia' })).toBe('Caldaia')
    expect(singleName(null)).toBe('')
  })
  it('comparaison sans casse ni espaces en début / fin, sur toutes les langues', () => {
    expect(nameKey('  Chaudière ')).toBe('chaudière')
    expect([...nameVariants({ en: 'Boiler', fr: 'Chaudière', it: ' ' })]).toEqual(['boiler', 'chaudière'])
    expect(nameVariants(null).size).toBe(0)
  })
  const zones = [
    { code: 'atelier', name: { en: 'Workshop', fr: 'Atelier', it: 'Officina' } },
    { code: 'stock', name: 'Stockage' },
    { code: 'vieux', name: { en: 'Old', fr: 'stockage' } },          // doublon hérité du fichier
  ]
  it('un nom porté par un autre élément est refusé, quelle que soit la casse, les espaces ou la langue', () => {
    expect(nameTakenBy(' workshop ', zones, null)?.code).toBe('atelier')
    expect(nameTakenBy('OFFICINA', zones, 'stock')?.code).toBe('atelier')
    expect(nameTakenBy('Atelier', zones, null)?.code).toBe('atelier')
    expect(nameTakenBy('Atelier 2', zones, null)).toBeNull()
    expect(nameTakenBy('   ', zones, null)).toBeNull()
  })
  it('l’élément modifié peut garder l’un de ses noms, même hérité en double ; en prendre un nouveau déjà pris est refusé', () => {
    expect(nameTakenBy('Atelier', zones, 'atelier')).toBeNull()
    expect(nameTakenBy('workshop', zones, 'atelier')).toBeNull()
    expect(nameTakenBy('Stockage', zones, 'vieux')).toBeNull()
    expect(nameTakenBy('Old', zones, 'stock')?.code).toBe('vieux')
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
    expect(parseQuantity('8 000')).toBe(8000)
    expect(parseQuantity('1,5')).toBe(1.5)
    expect(parseQuantity('-3')).toBe(-3)
    expect(parseQuantity(' mazout ')).toBeNaN()
    expect(parseQuantity('1,5 kW')).toBeNaN()
    expect(parseQuantity('')).toBeNaN()
  })
})
