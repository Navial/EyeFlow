import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import type { TreeNodeDto } from '../api/types'
import { getLang, setCurrentLang, type Lang } from '../i18n'
import { fmtMoney, fmtNumber, fmtQty, fmtUnitPrice } from './format'
import { ICONS, entityIcon, groupLabel, resourceIcon } from './icons'
import { readFileSync } from 'node:fs'
import { addDays, daysBetween, fmtBucket, fmtDayLong, fmtHourRange, localDate, startOfLocalDay, zonedParts, zonedToEpoch } from './time'
import { buildItems, buildResourceItems, checkState, filterItems, setVisible, zonesFirst } from './tree'

const TZ = 'Europe/Brussels'

/** Les tests de format s'exécutent dans une langue précise (la langue courante est globale : on la remet ensuite). */
function inLang(lang: Lang): void {
  let before: Lang
  beforeEach(() => { before = getLang(); setCurrentLang(lang) })
  afterEach(() => setCurrentLang(before))
}

describe('temps', () => {
  inLang('fr')
  it("convertit une heure locale en instant, y compris autour du changement d'heure", () => {
    expect(new Date(zonedToEpoch({ y: 2026, m: 10, d: 23, h: 10 }, TZ)).toISOString()).toBe('2026-10-23T08:00:00.000Z')
    expect(new Date(zonedToEpoch({ y: 2026, m: 12, d: 1, h: 10 }, TZ)).toISOString()).toBe('2026-12-01T09:00:00.000Z')
    // dimanche 25 octobre 2026 : 25 heures, minuit local = 22:00 UTC la veille
    expect(new Date(startOfLocalDay('2026-10-25', TZ)).toISOString()).toBe('2026-10-24T22:00:00.000Z')
    expect(new Date(startOfLocalDay('2026-10-26', TZ)).toISOString()).toBe('2026-10-25T23:00:00.000Z')
    expect((startOfLocalDay('2026-10-26', TZ) - startOfLocalDay('2026-10-25', TZ)) / 3600000).toBe(25)
  })
  it('relit les composants locaux', () => {
    const t = Date.parse('2026-10-25T01:30:00Z') // 02:30 heure d'hiver
    expect(zonedParts(t, TZ)).toMatchObject({ d: 25, h: 2, min: 30 })
    expect(localDate(Date.parse('2026-10-24T22:30:00Z'), TZ)).toBe('2026-10-25')
  })
  it('calcule sur les dates', () => {
    expect(addDays('2026-10-31', 1)).toBe('2026-11-01')
    expect(addDays('2026-03-01', -1)).toBe('2026-02-28')
    expect(daysBetween('2026-10-01', '2026-10-31')).toBe(30)
  })
  it('étiquette les points selon la granularité', () => {
    expect(fmtBucket('2026-10-19', 'day', TZ)).toMatch(/lun\.? 19 oct/)
    expect(fmtBucket('2026-10-25T02:00:00+01:00', 'hour', TZ)).toMatch(/02 h/)
  })
})

describe('temps selon la langue', () => {
  const at = Date.parse('2026-10-25T01:30:00Z')
  it('anglais : 24 h, mois en lettres, « week of »', () => {
    setCurrentLang('en')
    expect(fmtBucket('2026-10-19', 'day', TZ)).toBe('Mon 19 Oct')
    expect(fmtBucket('2026-10-25T02:00:00+01:00', 'hour', TZ)).toBe('Sun 25 Oct 02:00')
    expect(fmtBucket('2026-10-19', 'week', TZ)).toBe('week of 19 Oct')
    expect(fmtHourRange(at, TZ)).toBe('Sun 25 Oct, 02:00 – 03:00')
    expect(fmtDayLong('2026-10-25')).toBe('Sunday, 25 October 2026')
  })
  it('italien', () => {
    setCurrentLang('it')
    expect(fmtBucket('2026-10-19', 'day', TZ)).toMatch(/^lun 19 ott/)
    expect(fmtBucket('2026-10-25T02:00:00+01:00', 'hour', TZ)).toMatch(/02:00$/)
    expect(fmtDayLong('2026-10-25')).toBe('domenica 25 ottobre 2026')
  })
  it('français : heures « 02 h »', () => {
    setCurrentLang('fr')
    expect(fmtHourRange(at, TZ)).toMatch(/02 h – 03 h$/)
    expect(fmtDayLong('2026-10-25')).toBe('dimanche 25 octobre 2026')
  })
  afterEach(() => setCurrentLang('en'))
})

describe('formats', () => {
  describe('français (fr-BE)', () => {
    inLang('fr')
    it('adapte les décimales à la grandeur', () => {
      expect(fmtNumber(1234.56)).toMatch(/^1\s235$/) // arrondi à l'entier, espace fine comme séparateur de milliers
      expect(fmtNumber(12.34)).toBe('12,3')
      expect(fmtNumber(0.5)).toBe('0,5')
      expect(fmtQty(null, 'kWh')).toBe('—')
      expect(fmtQty(3, 'm3')).toContain('m³')
    })
  })
  describe('anglais (en-GB)', () => {
    inLang('en')
    it('virgule pour les milliers, point pour les décimales', () => {
      expect(fmtNumber(1234.56)).toBe('1,235')
      expect(fmtNumber(12.34)).toBe('12.3')
      expect(fmtNumber(0.5)).toBe('0.5')
      expect(fmtQty(1500, 'kWh')).toMatch(/^1,500\skWh$/)
    })
  })
  describe('italien (it-IT)', () => {
    inLang('it')
    it('virgule décimale, point pour les milliers (dès 1 000, quel que soit le moteur JavaScript)', () => {
      expect(fmtNumber(12.34)).toBe('12,3')
      expect(fmtNumber(1234.56)).toBe('1.235')
      expect(fmtNumber(12345.6)).toBe('12.346')
    })
  })
})

const tree: TreeNodeDto = {
  type: 'site', code: 's', name: 'Usine', children: [
    { type: 'zone', code: 'z1', name: 'Production', children: [
      { type: 'entity', code: 'formeuse', name: 'Formeuse' },
      { type: 'entity', code: 'premousseur', name: 'Prémousseur' },
    ] },
    { type: 'zone', code: 'z2', name: 'Vide', children: [] },
    { type: 'entity', code: 'seule', name: 'Machine seule' },
  ],
}

describe("arbre de filtre", () => {
  const root = zonesFirst(buildItems(tree))
  const zone = root.children.find((c) => c.label === 'Production')!
  it('ignore les zones vides et liste toutes les entités', () => {
    expect(root.children.map((c) => c.label)).toEqual(['Production', 'Machine seule'])
    expect(root.entities).toEqual(['formeuse', 'premousseur', 'seule'])
  })
  it('cocher une zone coche ses machines ; décocher une machine rend la zone « mixte »', () => {
    let hidden = setVisible(new Set(), zone, false)
    expect(checkState(zone, hidden)).toBe('unchecked')
    expect(checkState(root, hidden)).toBe('mixed')
    hidden = setVisible(hidden, zone, true)
    expect(hidden.size).toBe(0)
    hidden = setVisible(hidden, zone.children[0], false)
    expect(checkState(zone, hidden)).toBe('mixed')
    expect(checkState(zone.children[1], hidden)).toBe('checked')
  })
  it('recherche sans tenir compte des accents ni de la casse', () => {
    const f = filterItems(root, 'premou')!
    expect(f.entities).toEqual(['premousseur'])
    expect(filterItems(root, 'zzz')).toBeNull()
  })
})

const RESOURCES = [
  { code: 'elec', name: 'Électricité', unit: 'kWh', category: 'energy', color: '#f5a623', icon: 'zap', valuation: 'tariff' },
  { code: 'mazout', name: 'Mazout', unit: 'L', category: 'energy', color: '#6d4c41', icon: 'fuel' },
  { code: 'eau', name: 'Eau', unit: 'm3', category: 'water', color: '#3498db' },
  { code: 'air', name: 'Air comprimé', unit: 'm3', category: 'utility', color: '#27ae60' },
  { code: 'pse', name: 'Polystyrène', unit: 'kg', category: 'material', color: '#90a4ae' },
  { code: 'gaz', name: 'Gaz', unit: 'kWh', category: 'autre', color: '#111111' },
]

describe('groupes de ressources', () => {
  inLang('fr')
  // Les libellés de groupe dépendent de la langue : on construit l'arbre une fois la langue posée.
  let root: ReturnType<typeof buildResourceItems>
  beforeEach(() => { root = buildResourceItems(RESOURCES) })
  it('un groupe par catégorie, dans un ordre stable, les catégories inconnues à la fin', () => {
    expect(root.children.map((g) => g.label)).toEqual(['Énergie', 'Fluides industriels', 'Eau', 'Matières', 'Autre'])
    expect(root.entities).toHaveLength(6)
  })
  it('cocher un groupe coche toutes ses ressources ; en décocher une rend le groupe « mixte »', () => {
    const energie = root.children[0]
    let hidden = setVisible(new Set(), energie, false)
    expect([...hidden].sort()).toEqual(['elec', 'mazout'])
    expect(checkState(energie, hidden)).toBe('unchecked')
    expect(checkState(root, hidden)).toBe('mixed')
    hidden = setVisible(hidden, energie.children[0], true)
    expect(checkState(energie, hidden)).toBe('mixed')
    expect(setVisible(hidden, energie, true).size).toBe(0)
  })
  it('la recherche garde le groupe parent', () => {
    const f = filterItems(root, 'mazo')!
    expect(f.children.map((g) => g.label)).toEqual(['Énergie'])
    expect(f.entities).toEqual(['mazout'])
  })
  it('libellés de groupe', () => {
    expect(groupLabel('water')).toBe('Eau')
    expect(groupLabel('froid')).toBe('Froid')
  })
})

describe('pictogrammes', () => {
  it('choisit le pictogramme demandé, sinon celui de la catégorie, sinon l\'icône générique', () => {
    expect(resourceIcon({ icon: 'fuel', category: 'energy' })).toBe(ICONS.fuel)
    expect(resourceIcon({ category: 'water' })).toBe(ICONS.droplet)
    expect(resourceIcon({ icon: 'inconnu', category: 'energy' })).toBe(ICONS.zap)
    expect(entityIcon('entity', 'flame')).toBe(ICONS.flame)
    expect(entityIcon('entity')).toBe(ICONS.cog)
    expect(entityIcon('entity', null)).toBe(ICONS.cog)
    expect(entityIcon('group')).toBe(ICONS.layers)
  })
  it("tous les pictogrammes du fichier de l'usine démo existent dans le catalogue", () => {
    const yaml = readFileSync(new URL('../../../config/usine_demo.yaml', import.meta.url), 'utf8')
    const names = [...yaml.matchAll(/\bicon: ([a-z0-9-]+)/g)].map((m) => m[1])
    expect(names.length).toBeGreaterThanOrEqual(30)
    expect(names.filter((n) => !ICONS[n])).toEqual([])
  })
})

describe('euros', () => {
  inLang('fr')
  it('centimes sous 100, entier au-delà, moins pour un revenu', () => {
    expect(fmtMoney(24.0884)).toMatch(/^24,09\s€$/)
    expect(fmtMoney(347.2)).toMatch(/^347\s€$/)
    expect(fmtMoney(-0.6)).toMatch(/^-0,60\s€$/)
    expect(fmtMoney(null)).toBe('—')
    expect(fmtMoney(-0.0001)).toMatch(/^0,00\s€$/)
  })
  it("prix à l'unité", () => {
    expect(fmtUnitPrice(0.28, 'EUR', 'kWh')).toMatch(/^0,28\s€\/kWh$/)
    expect(fmtUnitPrice(0.0654, 'EUR', 'kWh')).toMatch(/^0,0654\s€\/kWh$/)
    expect(fmtUnitPrice(null, 'EUR', 'kWh')).toBe('—')
  })
  it('anglais : le symbole passe devant', () => {
    setCurrentLang('en')
    expect(fmtMoney(24.0884)).toBe('€24.09')
    expect(fmtMoney(347.2)).toBe('€347')
    expect(fmtUnitPrice(0.28, 'EUR', 'kWh')).toBe('€0.28/kWh')
  })
})

describe("ordre d'affichage choisi", () => {
  inLang('fr')
  it("les groupes suivent le rang donné par le serveur, les ressources l'ordre reçu", () => {
    const rows = [
      { ...RESOURCES[4], group_position: 0 }, { ...RESOURCES[2], group_position: 1 },
      { ...RESOURCES[1], group_position: 2 }, { ...RESOURCES[0], group_position: 2 },
    ]
    const root = buildResourceItems(rows)
    expect(root.children.map((g) => g.label)).toEqual(['Matières', 'Eau', 'Énergie'])
    expect(root.children[2].children.map((r) => r.id)).toEqual(['mazout', 'elec'])      // pas d'ordre alphabétique
  })
  it("les machines gardent l'ordre du serveur, les zones passent avant", () => {
    const root = zonesFirst(buildItems({
      type: 'site', code: 's', name: 'U', children: [
        { type: 'entity', code: 'b', name: 'B' }, { type: 'entity', code: 'a', name: 'A' },
        { type: 'zone', code: 'z2', name: 'Z2', children: [{ type: 'entity', code: 'y', name: 'Y' }] },
        { type: 'zone', code: 'z1', name: 'Z1', children: [{ type: 'entity', code: 'x', name: 'X' }] },
      ],
    }))
    expect(root.children.map((c) => c.id)).toEqual(['zone:z2', 'zone:z1', 'b', 'a'])
  })
})
