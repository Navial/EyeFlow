import { describe, expect, it } from 'vitest'
import type { DocPage } from '../../api/types'
import type { DocRow } from '../../api/types'
import type { TreeNodeDto } from '../../api/types'
import {
  ancestorIds, buildTree, descendantsOf, docsHref, equipmentChoices, equipmentExcerpt, equipmentHref, equipmentOfHref, filterChoices, headingsOf, langTabs, parentOptions, pickLang, pieces,
} from './model'

const version = (lang: 'en' | 'fr' | 'it', over: Partial<DocPage['versions'][number]> = {}) =>
  ({ lang, title: 't', origin: 'manual' as const, rev: 1, stale: false, updated_at: '2026-11-13T10:00:00+01:00', updated_by: null, ...over })

describe('onglets de langue', () => {
  it('toujours en, fr, it ; la source et les états sont marqués', () => {
    const tabs = langTabs({ source_lang: 'fr', versions: [version('fr'), version('it', { origin: 'auto', stale: true })] })
    expect(tabs.map((t) => t.lang)).toEqual(['en', 'fr', 'it'])
    expect(tabs[0]).toMatchObject({ exists: false, source: false, origin: null, stale: false })
    expect(tabs[1]).toMatchObject({ exists: true, source: true, origin: 'manual', stale: false })
    expect(tabs[2]).toMatchObject({ exists: true, source: false, origin: 'auto', stale: true })
  })
})

describe('adresses', () => {
  it('langue demandée, sinon celle de l’interface', () => {
    expect(pickLang('it', 'fr')).toBe('it')
    expect(pickLang('xx', 'fr')).toBe('fr')
    expect(pickLang(null, 'en')).toBe('en')
  })
  it('adresse d’une page', () => {
    expect(docsHref()).toBe('#/docs')
    expect(docsHref(7, 'fr')).toBe('#/docs?page=7&lang=fr')
    expect(docsHref(7, 'it', true)).toBe('#/docs?page=7&lang=it&edit=1')
    expect(docsHref(null, 'fr', true)).toBe('#/docs')
  })
})

describe('extrait de recherche', () => {
  it('découpe autour des mots trouvés', () => {
    expect(pieces('Vérifier l’électricité du tableau', [[11, 22]])).toEqual([
      { text: 'Vérifier l’', mark: false }, { text: 'électricité', mark: true }, { text: ' du tableau', mark: false }])
  })
  it('sans marque : un seul morceau ; marques hors texte ou qui se chevauchent : sans effet', () => {
    expect(pieces('abc', [])).toEqual([{ text: 'abc', mark: false }])
    expect(pieces('abcdef', [[1, 3], [2, 5], [40, 50]])).toEqual([
      { text: 'a', mark: false }, { text: 'bc', mark: true }, { text: 'de', mark: true }, { text: 'f', mark: false }])
  })
})

const row = (id: number, title: string, parent: number | null = null): DocRow =>
  ({ id, title, lang: 'fr', source_lang: 'fr', parent_id: parent, position: 0, updated_at: '2026-11-14T10:00:00+01:00' })
// Guide (1) > Usine (2), Coûts (3) > Prix (5) ; Technique (4)
const rows = [row(1, 'Guide'), row(4, 'Technique'), row(2, 'Usine', 1), row(3, 'Coûts', 1), row(5, 'Prix', 3)]

describe('arborescence', () => {
  it('construit l’arbre dans l’ordre reçu ; un parent inconnu donne une racine', () => {
    const tree = buildTree([...rows, row(9, 'Orpheline', 404)])
    expect(tree.map((n) => n.row.title)).toEqual(['Guide', 'Technique', 'Orpheline'])
    expect(tree[0].children.map((n) => n.row.title)).toEqual(['Usine', 'Coûts'])
    expect(tree[0].children[1].children.map((n) => n.row.title)).toEqual(['Prix'])
  })
  it('parents d’une page, de la racine au parent', () => {
    expect(ancestorIds(rows, 5)).toEqual([1, 3])
    expect(ancestorIds(rows, 1)).toEqual([])
    expect(ancestorIds(rows, 99)).toEqual([])
  })
  it('sous-pages à tous les niveaux', () => {
    expect(descendantsOf(rows, 1).sort()).toEqual([2, 3, 5])
    expect(descendantsOf(rows, 4)).toEqual([])
  })
  it('choix du parent : arbre à plat indenté, sans la page déplacée ni ses sous-pages', () => {
    expect(parentOptions(rows).map((o) => `${o.depth}:${o.title}`)).toEqual(['0:Guide', '1:Usine', '1:Coûts', '2:Prix', '0:Technique'])
    expect(parentOptions(rows, 3).map((o) => o.title)).toEqual(['Guide', 'Usine', 'Technique'])
  })
})

describe('sommaire', () => {
  it('titres ## et ### seulement, sans le code ni la mise en forme', () => {
    const md = '# Titre\n\n## **Présentation**\n\ntexte\n\n```\n## pas un titre\n```\n\n### Voir [Coûts](#/docs?page=3)\n\n#### trop profond\n\n## Fin ##\n'
    expect(headingsOf(md)).toEqual([
      { level: 2, text: 'Présentation', index: 0 },
      { level: 3, text: 'Voir Coûts', index: 1 },
      { level: 2, text: 'Fin', index: 2 },
    ])
  })
})

describe('liens vers un équipement', () => {
  it("l'adresse ouvre l'écran Usine sur l'équipement, et se relit", () => {
    expect(equipmentHref('chaudiere')).toBe('#/usine?entity=chaudiere')
    expect(equipmentOfHref(equipmentHref('chaudiere'))).toBe('chaudiere')
    expect(equipmentOfHref(equipmentHref('a b&c'))).toBe('a b&c')
    expect(equipmentOfHref('#/docs?page=3')).toBeNull()
    expect(equipmentOfHref('#/usine')).toBeNull()
  })

  const tree: TreeNodeDto = {
    type: 'site', code: 'usine', name: 'Usine', children: [
      { type: 'entity', code: 'reseau', name: 'Réseau électrique' },
      { type: 'zone', code: 'utilites', name: 'Utilités', children: [
        { type: 'entity', code: 'chaudiere', name: 'Chaudière' },
        { type: 'zone', code: 'eau', name: 'Eau', children: [{ type: 'entity', code: 'osmoseur', name: 'Osmoseur' }] },
      ] },
    ],
  }

  it("les équipements de l'arbre, avec leur zone la plus proche", () => {
    expect(equipmentChoices(tree)).toEqual([
      { code: 'reseau', name: 'Réseau électrique', zone: '' },
      { code: 'chaudiere', name: 'Chaudière', zone: 'Utilités' },
      { code: 'osmoseur', name: 'Osmoseur', zone: 'Eau' },
    ])
    expect(equipmentChoices(undefined)).toEqual([])
  })

  it('la recherche ignore accents et majuscules, et cherche aussi dans le code et la zone', () => {
    const all = equipmentChoices(tree)
    expect(filterChoices(all, 'chaudiere').map((c) => c.code)).toEqual(['chaudiere'])
    expect(filterChoices(all, 'RESEAU elec').map((c) => c.code)).toEqual(['reseau'])
    expect(filterChoices(all, 'utilites').map((c) => c.code)).toEqual(['chaudiere'])
    expect(filterChoices(all, '').length).toBe(3)
    expect(filterChoices(all, 'zzz')).toEqual([])
    expect(filterChoices(all, '', 2).length).toBe(2)
  })
})

describe('extrait de fiche pour le panneau', () => {
  it('un texte court est repris entier', () => {
    expect(equipmentExcerpt('Puissance : 400 kW')).toEqual({ text: 'Puissance : 400 kW', more: false })
  })
  it('les images, tableaux et blocs de code sont écartés et signalés', () => {
    const r = equipmentExcerpt('Début.\n\n![photo](/x.png)\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\nFin.')
    expect(r.text).toBe('Début.\n\nFin.')
    expect(r.more).toBe(true)
  })
  it('un texte long est coupé à la fin d’un paragraphe', () => {
    const r = equipmentExcerpt(['a'.repeat(300), 'b'.repeat(300), 'c'.repeat(300)].join('\n\n'), 650)
    expect(r.text).toBe(['a'.repeat(300), 'b'.repeat(300)].join('\n\n'))
    expect(r.more).toBe(true)
  })
})
