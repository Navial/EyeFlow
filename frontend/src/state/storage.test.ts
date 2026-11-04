import { describe, expect, it } from 'vitest'
import { DEFAULTS, parseStored, resolveDirection, resolveSchematic } from './storage'

describe('réglages mémorisés', () => {
  it('première visite : rien de choisi, l’affichage suit l’appareil', () => {
    const s = parseStored(null, null)
    expect(s).toEqual(DEFAULTS)
    expect(s.schematic).toBeNull()
    expect(s.direction).toBeNull()
  })

  it('relit un réglage récent et ignore ce qui est invalide', () => {
    const s = parseStored(JSON.stringify({
      hiddenEntities: ['chaudiere', 3], hiddenResources: 'vapeur', showLosses: false, animate: 'oui', schematic: false, direction: 'LEFT', euro: true,
    }), null)
    expect(s.hiddenEntities).toEqual(['chaudiere'])
    expect(s.hiddenResources).toEqual([])
    expect(s.showLosses).toBe(false)
    expect(s.animate).toBe(true) // valeur par défaut : « oui » n'est pas un booléen
    expect(s.schematic).toBe(false) // choix explicite conservé
    expect(s.direction).toBeNull() // sens inconnu : on retombe sur l'appareil
    expect(s.euro).toBe(true)
  })

  it('un contenu corrompu redonne les valeurs par défaut', () => {
    expect(parseStored('{pas du json', null)).toEqual(DEFAULTS)
    expect(parseStored('[1,2]', null)).toEqual(DEFAULTS)
    expect(parseStored('42', '"x"')).toEqual(DEFAULTS)
  })

  it('reprend l’ancien format sans figer le « faux » par défaut de la vue schématique', () => {
    const old = JSON.stringify({ hiddenEntities: ['silo_pse'], hiddenResources: ['air'], showLosses: false, animate: false, schematic: false, euro: true })
    const s = parseStored(null, old)
    expect(s.schematic).toBeNull() // ancien faux = valeur par défaut, pas un choix
    expect(s.hiddenEntities).toEqual(['silo_pse'])
    expect(s.hiddenResources).toEqual(['air'])
    expect(s.showLosses).toBe(false)
    expect(s.animate).toBe(false)
    expect(s.euro).toBe(true)
    // un ancien « vrai » était forcément un choix
    expect(parseStored(null, JSON.stringify({ schematic: true })).schematic).toBe(true)
  })

  it('le réglage récent l’emporte sur l’ancien', () => {
    const s = parseStored(JSON.stringify({ schematic: false }), JSON.stringify({ schematic: true, hiddenResources: ['air'] }))
    expect(s.schematic).toBe(false)
    expect(s.hiddenResources).toEqual([])
  })
})

describe('affichage selon l’appareil', () => {
  it('téléphone : schématique et vertical tant que rien n’est choisi', () => {
    expect(resolveSchematic(null, true)).toBe(true)
    expect(resolveDirection(null, true)).toBe('DOWN')
  })
  it('ordinateur : détaillé et horizontal tant que rien n’est choisi', () => {
    expect(resolveSchematic(null, false)).toBe(false)
    expect(resolveDirection(null, false)).toBe('RIGHT')
  })
  it('un choix explicite l’emporte sur l’appareil', () => {
    expect(resolveSchematic(false, true)).toBe(false)
    expect(resolveSchematic(true, false)).toBe(true)
    expect(resolveDirection('RIGHT', true)).toBe('RIGHT')
    expect(resolveDirection('DOWN', false)).toBe('DOWN')
  })
})

describe('vue Couches mémorisée', () => {
  it('par défaut : vue par ressource, aucune machine choisie', () => {
    expect(DEFAULTS.layersView).toBe('resource')
    expect(DEFAULTS.layersEntity).toBeNull()
    expect(parseStored(null, null).layersView).toBe('resource')
  })
  it('relit la vue par machine et la machine choisie ; une valeur invalide revient au défaut', () => {
    const s = parseStored(JSON.stringify({ layersView: 'machine', layersEntity: 'chaudiere' }), null)
    expect(s.layersView).toBe('machine')
    expect(s.layersEntity).toBe('chaudiere')
    const bad = parseStored(JSON.stringify({ layersView: 'sankey', layersEntity: 42 }), null)
    expect(bad.layersView).toBe('resource')
    expect(bad.layersEntity).toBeNull()
    expect(parseStored(JSON.stringify({ layersEntity: '' }), null).layersEntity).toBeNull()
  })
  it('un réglage mémorisé AVANT cette fonction (sans ces champs) reste lisible, le reste est conservé', () => {
    const before = JSON.stringify({ hiddenEntities: ['silo_pse'], hiddenResources: ['air'], showLosses: false, animate: false, schematic: true, direction: 'DOWN', euro: true })
    const s = parseStored(before, null)
    expect(s.layersView).toBe('resource')
    expect(s.layersEntity).toBeNull()
    expect(s).toMatchObject({ hiddenEntities: ['silo_pse'], hiddenResources: ['air'], showLosses: false, animate: false, schematic: true, direction: 'DOWN', euro: true })
  })
  it('la migration depuis l’ancienne clé ne fabrique pas de choix de vue', () => {
    const s = parseStored(null, JSON.stringify({ hiddenEntities: ['x'], layersView: 'machine', layersEntity: 'y' }))
    expect(s.layersView).toBe('resource')
    expect(s.layersEntity).toBeNull()
    expect(s.hiddenEntities).toEqual(['x'])
  })
})
