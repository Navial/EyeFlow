import { describe, expect, it } from 'vitest'
import type { EntityFlowRow, TreeNodeDto } from '../../api/types'
import { CENTER_ID, FULL_SCALE, MIN_VALUE, UNPRICED_SCALE, buildSankey, estimateScale, estimateThickness, type BuildSankeyOptions, type EntityInfo, type ResourceInfo } from './buildSankey'
import { defaultEntity, resolveEntity, selectableGroups } from './entityOptions'

const info = new Map<string, EntityInfo>([
  ['reseau', { name: 'Grid' }],
  ['solaire', { name: 'Solar' }],
  ['tableau', { name: 'Board' }],
  ['mazout', { name: 'Oil tank' }],
  ['eau', { name: 'Water unit' }],
  ['chaudiere', { name: 'Boiler' }],
  ['formeuse', { name: 'Moulder' }],
  ['premousseur', { name: 'Pre-expander' }],
  ['silo', { name: 'Silo' }],
  ['pertes', { name: 'Heat losses' }],
])

const res = (code: string, unit: string, category: string, extra: Partial<ResourceInfo> = {}): [string, ResourceInfo] =>
  [code, { code, name: code.toUpperCase(), unit, color: '#123456', category, ...extra }]
const resources = new Map<string, ResourceInfo>([
  res('elec', 'kWh', 'energy', { valuation: 'tariff' }), res('mazout', 'L', 'energy'), res('chaleur', 'kWh', 'energy'), res('vapeur', 'kg', 'energy'),
  res('eau', 'm3', 'water'), res('pse', 'kg', 'material'),
])

let n = 0
const row = (from: string, to: string, resource: string, total: number, extra: Partial<EntityFlowRow> = {}): EntityFlowRow => ({
  flow_code: `f${++n}:${from}>${to}:${resource}`, direction: to === 'chaudiere' ? 'in' : 'out', from_entity: from, from_name: info.get(from)?.name ?? from,
  to_entity: to, to_name: info.get(to)?.name ?? to, resource, unit: resources.get(resource)?.unit ?? '', is_loss: false, total, hours: 24,
  usage: 'consumption', max_quantity: null, cost: null, unit_price_avg: null, uncosted_hours: null, ...extra,
})

/** Chaudière : mazout 200 L + élec 40 + 10 kWh (deux origines) + eau 5 m3 -> vapeur 70 + 30 kg ; perte de chaleur 60 kWh. */
const boiler: EntityFlowRow[] = [
  row('mazout', 'chaudiere', 'mazout', 200),
  row('reseau', 'chaudiere', 'elec', 40, { cost: 10, unit_price_avg: 0.25, uncosted_hours: 0 }),
  row('solaire', 'chaudiere', 'elec', 10, { cost: 0, unit_price_avg: 0, uncosted_hours: 0 }),
  row('eau', 'chaudiere', 'eau', 5),
  row('chaudiere', 'formeuse', 'vapeur', 70),
  row('chaudiere', 'premousseur', 'vapeur', 30),
  row('chaudiere', 'pertes', 'chaleur', 60, { is_loss: true }),
]

const base = (over: Partial<BuildSankeyOptions> = {}): BuildSankeyOptions => ({
  rows: boiler, center: { entity: 'chaudiere', name: 'Boiler' }, hiddenEntities: new Set(), showLosses: true, info, resources, ...over,
})
const link = (m: ReturnType<typeof buildSankey>, from: string, to: string) => m.links.find((l) => l.fromName === info.get(from)?.name && l.toName === info.get(to)?.name)!

describe('Sankey par machine : échelle par ressource', () => {
  it('le plus grand des totaux Input / Output d’une ressource vaut la pleine épaisseur', () => {
    const m = buildSankey(base())
    // vapeur : seulement des Output (70 + 30) -> 100 % de l'échelle réparti 70 / 30 ; mazout : un seul Input -> pleine épaisseur
    expect(link(m, 'chaudiere', 'formeuse').value).toBeCloseTo(70)
    expect(link(m, 'chaudiere', 'premousseur').value).toBeCloseTo(30)
    expect(link(m, 'mazout', 'chaudiere').value).toBe(FULL_SCALE)
    expect(link(m, 'eau', 'chaudiere').value).toBe(FULL_SCALE)
    expect(link(m, 'chaudiere', 'pertes').value).toBe(FULL_SCALE)
  })
  it('chaque ressource a sa propre échelle : 200 L et 5 m³ ont la même épaisseur', () => {
    const m = buildSankey(base())
    expect(link(m, 'mazout', 'chaudiere').value).toBe(link(m, 'eau', 'chaudiere').value)
    expect(m.resources.find((r) => r.code === 'mazout')!.scale).toBe(200)
    expect(m.resources.find((r) => r.code === 'elec')!.scale).toBe(50)
  })
  it('l’échelle est le plus grand côté, Input ou Output', () => {
    const rows = [row('reseau', 'chaudiere', 'elec', 20), row('chaudiere', 'formeuse', 'elec', 80)]
    const m = buildSankey(base({ rows }))
    expect(m.resources[0].scale).toBe(80)
    expect(link(m, 'reseau', 'chaudiere').value).toBeCloseTo(25)
    expect(link(m, 'chaudiere', 'formeuse').value).toBe(FULL_SCALE)
  })
  it('un flux minuscule garde une épaisseur minimale visible, mais sa quantité et sa part restent exactes', () => {
    const rows = [row('reseau', 'chaudiere', 'elec', 9999), row('solaire', 'chaudiere', 'elec', 1)]
    const m = buildSankey(base({ rows }))
    const tiny = link(m, 'solaire', 'chaudiere')
    expect(tiny.value).toBe(MIN_VALUE)
    expect(tiny.total).toBe(1)
    expect(tiny.share).toBeCloseTo(1 / 10000)
  })
})

describe('Sankey par machine : colonnes, nœuds, pertes', () => {
  it('origines à gauche, machine au centre, destinations à droite, pertes en bas', () => {
    const m = buildSankey(base())
    expect(m.nodes.map((x) => `${x.side}:${x.name}`)).toEqual([
      'in:Oil tank', 'in:Grid', 'in:Solar', 'in:Water unit', 'center:Boiler', 'out:Moulder', 'out:Pre-expander', 'out:Heat losses',
    ])
    const ids = new Set(m.nodes.map((x) => x.id))
    expect(m.links.every((l) => ids.has(l.source) && ids.has(l.target))).toBe(true)
    expect(m.links.filter((l) => l.direction === 'in').every((l) => l.target === CENTER_ID)).toBe(true)
    expect(m.links.filter((l) => l.direction === 'out').every((l) => l.source === CENTER_ID)).toBe(true)
  })
  it('un voisin des deux côtés a un nœud par côté (pas de cycle)', () => {
    const rows = [row('eau', 'chaudiere', 'eau', 5), row('chaudiere', 'eau', 'eau', 2)]
    const m = buildSankey(base({ rows }))
    expect(m.nodes.filter((x) => x.entity === 'eau').map((x) => x.id).sort()).toEqual(['in:eau', 'out:eau'])
  })
  it('les pertes ont leur drapeau, leur nœud de destination est « perte seule », la légende le sait', () => {
    const m = buildSankey(base())
    expect(m.links.filter((l) => l.isLoss).map((l) => l.entityName)).toEqual(['Heat losses'])
    expect(m.nodes.find((x) => x.name === 'Heat losses')!.lossOnly).toBe(true)
    expect(m.nodes.find((x) => x.name === 'Moulder')!.lossOnly).toBe(false)
    expect(m.hasLoss).toBe(true)
  })
  it('un puits qui reçoit une perte ET un produit utile n’est pas « perte seule »', () => {
    const rows = [row('chaudiere', 'pertes', 'chaleur', 5, { is_loss: true }), row('chaudiere', 'pertes', 'vapeur', 5)]
    expect(buildSankey(base({ rows })).nodes.find((x) => x.name === 'Heat losses')!.lossOnly).toBe(false)
  })
  it('pertes décochées : les liens de pertes et leur nœud disparaissent, les pourcentages restent ceux de la machine entière', () => {
    const rows = [row('chaudiere', 'formeuse', 'vapeur', 60), row('chaudiere', 'pertes', 'vapeur', 40, { is_loss: true })]
    const all = buildSankey(base({ rows }))
    const less = buildSankey(base({ rows, showLosses: false }))
    expect(less.links.map((l) => l.isLoss)).toEqual([false])
    expect(less.nodes.some((x) => x.name === 'Heat losses')).toBe(false)
    expect(less.hasLoss).toBe(false)
    // l'épaisseur relative et la part ne bougent pas quand on masque les pertes
    expect(link(less, 'chaudiere', 'formeuse').value).toBe(link(all, 'chaudiere', 'formeuse').value)
    expect(link(less, 'chaudiere', 'formeuse').share).toBeCloseTo(0.6)
  })
  it('une entité masquée disparaît (lien et nœud), pas la machine elle-même', () => {
    const m = buildSankey(base({ hiddenEntities: new Set(['reseau', 'chaudiere']) }))
    expect(m.nodes.some((x) => x.entity === 'reseau')).toBe(false)
    expect(m.links.some((l) => l.entity === 'reseau')).toBe(false)
    expect(m.nodes.find((x) => x.id === CENTER_ID)!.name).toBe('Boiler')
    expect(m.groups.flatMap((g) => g.rows).some((r) => r.entity === 'reseau')).toBe(false) // le tableau suit le diagramme
  })
})

describe('Sankey par machine : parts, euros, sélection', () => {
  it('la part est celle du total Input (ou Output) de la ressource', () => {
    const m = buildSankey(base())
    expect(link(m, 'reseau', 'chaudiere').share).toBeCloseTo(0.8)
    expect(link(m, 'solaire', 'chaudiere').share).toBeCloseTo(0.2)
    expect(link(m, 'chaudiere', 'formeuse').share).toBeCloseTo(0.7)
    expect(link(m, 'chaudiere', 'pertes').share).toBe(1)
  })
  it('les euros ne passent que pour les ressources valorisées ; 0 € reste 0 €, pas « sans tarif »', () => {
    const m = buildSankey(base())
    expect(link(m, 'reseau', 'chaudiere')).toMatchObject({ cost: 10, unitPriceAvg: 0.25 })
    expect(link(m, 'solaire', 'chaudiere').cost).toBe(0)
    expect(link(m, 'mazout', 'chaudiere').cost).toBeNull()
    expect(m.hasEuro).toBe(true)
    expect(m.groups.find((g) => g.resource.code === 'elec')!.resource.valued).toBe(true)
    expect(m.groups.find((g) => g.resource.code === 'mazout')!.resource.valued).toBe(false)
    expect(buildSankey(base({ rows: boiler.filter((r) => r.resource !== 'elec') })).hasEuro).toBe(false)
  })
  it('tout équipement connu de l\'arbre est sélectionnable, sauf le centre lui-même', () => {
    const m = buildSankey(base())
    const sel = (name: string) => m.nodes.find((x) => x.name === name)!.selectable
    expect(sel('Moulder')).toBe(true)
    expect(sel('Water unit')).toBe(true)
    expect(sel('Grid')).toBe(true)
    expect(sel('Heat losses')).toBe(true)
    const board = buildSankey(base({ rows: [row('tableau', 'chaudiere', 'elec', 3), row('chaudiere', 'silo', 'pse', 3)] }))
    expect(board.nodes.find((x) => x.name === 'Board')!.selectable).toBe(true) // répartiteur
    expect(board.nodes.find((x) => x.name === 'Silo')!.selectable).toBe(true) // stock
  })
  it('un voisin inconnu de l’arbre (entité désactivée) s’affiche mais n’est pas cliquable', () => {
    const m = buildSankey(base({ rows: [row('fantome', 'chaudiere', 'elec', 3, { from_name: 'Ghost' })] }))
    expect(m.nodes.find((x) => x.entity === 'fantome')).toMatchObject({ name: 'Ghost', selectable: false })
  })
  it('ressource inconnue du catalogue : repli lisible, jamais d’erreur', () => {
    const m = buildSankey(base({ rows: [row('reseau', 'chaudiere', 'plasma', 3, { unit: 'u' })] }))
    expect(m.resources[0]).toMatchObject({ code: 'plasma', name: 'plasma', unit: 'u' })
  })
})

describe('Sankey par machine : ordre et cas vides', () => {
  it('les ressources qui entrent passent avant celles qui sortent seulement, par famille', () => {
    const m = buildSankey(base())
    expect(m.groups.map((g) => g.resource.code)).toEqual(['elec', 'mazout', 'eau', 'chaleur', 'vapeur'])
    // dans un groupe : Input d'abord, puis Output utiles, puis pertes
    const rows = [row('chaudiere', 'pertes', 'elec', 1, { is_loss: true }), row('chaudiere', 'formeuse', 'elec', 5), row('reseau', 'chaudiere', 'elec', 6)]
    expect(buildSankey(base({ rows })).groups[0].rows.map((r) => `${r.direction}${r.isLoss ? '-loss' : ''}`)).toEqual(['in', 'out', 'out-loss'])
  })
  it('aucune mesure : état « pas de donnée », sans nœud', () => {
    const m = buildSankey(base({ rows: [] }))
    expect(m.empty).toBe('noData')
    expect(m.links).toEqual([])
    expect(m.groups).toEqual([])
  })
  it('usine à l’arrêt (tous les totaux à 0) : état « à l’arrêt », mais le tableau garde les lignes à 0', () => {
    const m = buildSankey(base({ rows: boiler.map((r) => ({ ...r, total: 0 })) }))
    expect(m.empty).toBe('stopped')
    expect(m.links).toEqual([])
    expect(m.groups.flatMap((g) => g.rows)).toHaveLength(boiler.length)
  })
  it('un flux à 0 n’est pas dessiné (épaisseur nulle) mais reste dans le tableau', () => {
    const m = buildSankey(base({ rows: [...boiler, row('chaudiere', 'silo', 'vapeur', 0)] }))
    expect(m.empty).toBeNull()
    expect(m.links.some((l) => l.entity === 'silo')).toBe(false)
    expect(m.groups.flatMap((g) => g.rows).some((r) => r.entity === 'silo')).toBe(true)
  })
  it('tout masqué par les filtres : état « filtré » (et pas « sans donnée »)', () => {
    const m = buildSankey(base({ hiddenEntities: new Set(['mazout', 'reseau', 'solaire', 'eau', 'formeuse', 'premousseur']), showLosses: false }))
    expect(m.empty).toBe('filtered')
    expect(m.nodes.map((x) => x.id)).toEqual([CENTER_ID])
  })
})

describe('Sankey par machine : épaisseur estimée', () => {
  it('la même échelle pour toutes les colonnes ; la colonne la plus chargée la fixe', () => {
    const m = buildSankey(base())
    const { ky, centerPx } = estimateScale(m, 400, 10)
    // entrées : 4 nœuds (3 espaces) pour 100 + 80 + 20 + 100 = 300 ; centre : max(300, 200) = 300 ; sorties : 3 nœuds pour 200
    expect(ky).toBeCloseTo((400 - 30) / 300)
    expect(centerPx).toBeCloseTo(300 * ky)
    const px = estimateThickness(m, 400, 10)
    expect(px.get(link(m, 'mazout', 'chaudiere').id)).toBeCloseTo(100 * ky)
  })
  it('sans lien : 0, pas de NaN', () => {
    expect(estimateScale({ links: [] }, 300, 10)).toEqual({ ky: 0, centerPx: 0 })
  })
})

const tree: TreeNodeDto = {
  type: 'site', code: 'usine', name: 'Plant', children: [
    { type: 'zone', code: 'energie', name: 'Energy', children: [
      { type: 'entity', code: 'reseau', name: 'Grid' },
      { type: 'entity', code: 'tableau', name: 'Board' },
    ] },
    { type: 'zone', code: 'exterieur', name: 'Outside', children: [{ type: 'entity', code: 'pertes', name: 'Heat losses' }] },
    { type: 'zone', code: 'production', name: 'Production', children: [
      { type: 'entity', code: 'formeuse', name: 'Moulder' },
      { type: 'zone', code: 'stock', name: 'Stock', children: [{ type: 'entity', code: 'silo', name: 'Silo' }] },
    ] },
  ],
}

describe('liste des machines', () => {
  it('groupée par zone, zones vides retirées, zones imbriquées aplaties', () => {
    const groups = selectableGroups(tree)
    expect(groups.map((g) => [g.label, g.entities.map((e) => e.code)])).toEqual([
      ['Energy', ['reseau', 'tableau']], ['Outside', ['pertes']], ['Production', ['formeuse']], ['Production › Stock', ['silo']],
    ])
  })
  it('défaut = premier équipement de l\'usine ; une demande inconnue est ignorée', () => {
    const groups = selectableGroups(tree)
    expect(defaultEntity(groups)).toBe('reseau')
    expect(defaultEntity([])).toBeNull()
    expect(resolveEntity('silo', 'tableau', groups)).toBe('silo')
    expect(resolveEntity('reseau', 'tableau', groups)).toBe('reseau')
    expect(resolveEntity('inconnue', 'tableau', groups)).toBe('tableau')
    expect(resolveEntity(null, 'disparue', groups)).toBe('reseau')
    expect(resolveEntity(undefined, null, [])).toBeNull()
  })
})

describe('Sankey en euros', () => {
  const base = (o: Partial<BuildSankeyOptions> = {}): BuildSankeyOptions => ({
    rows: boiler, center: { entity: 'chaudiere', name: 'Boiler' }, hiddenEntities: new Set(), showLosses: true, info, resources,
    money: { symbol: '€' }, ...o,
  })
  it("les ressources valorisées sont en euros ; celles sans prix restent dessinées, en quantités, et marquées « sans prix »", () => {
    const m = buildSankey(base())
    const elec = m.groups.find((g) => g.resource.code === 'elec')!
    expect(elec.resource.priced).toBe(true)
    expect(elec.rows.map((r) => r.total).sort()).toEqual([0, 10])
    expect(elec.resource.unit).toBe('€')
    expect(m.hasEuro).toBe(false)
    expect(m.groups.map((g) => g.resource.code).sort()).toEqual(['chaleur', 'eau', 'elec', 'mazout', 'vapeur'])   // rien n'est caché
    const mazout = m.groups.find((g) => g.resource.code === 'mazout')!
    expect(mazout.resource.priced).toBe(false)
    expect(mazout.resource.unit).toBe('L')                                                                         // quantité réelle, pas des euros
    expect(mazout.rows[0]).toMatchObject({ total: 200, unit: 'L', priced: false, cost: null })
    expect(m.unpriced.map((r) => r.code).sort()).toEqual(['chaleur', 'eau', 'mazout', 'vapeur'])
  })
  it("le ruban d'une ressource sans prix a une largeur indicative sur sa propre échelle, jamais plus grosse que UNPRICED_SCALE", () => {
    const m = buildSankey(base())
    const l = m.links.find((x) => x.resource === 'mazout')!
    expect(l.priced).toBe(false)
    expect(l.value).toBe(UNPRICED_SCALE)
    const priced = m.links.find((x) => x.resource === 'elec' && x.total === 10)!
    expect(priced.priced).toBe(true)
    expect(priced.value).toBe(FULL_SCALE)                                                                          // l'échelle en euros ignore les ressources sans prix
  })
  it("hors mode prix, tout est « priced » et aucune ressource n'est signalée sans prix", () => {
    const m = buildSankey({ ...base(), money: undefined })
    expect(m.unpriced).toEqual([])
    expect(m.links.every((l) => l.priced)).toBe(true)
  })
  it("un revenu (montant négatif) compte en valeur absolue", () => {
    const rows = [row('reseau', 'chaudiere', 'elec', 40, { cost: -4 }), row('solaire', 'chaudiere', 'elec', 10, { cost: 1 })]
    const m = buildSankey(base({ rows }))
    expect(m.groups[0].rows.map((r) => r.total).sort()).toEqual([1, 4])
  })
  it("sans aucune ressource valorisée : tout est dessiné sans prix (plus de « noTariff »), « noData » seulement sans flux", () => {
    const m = buildSankey(base({ rows: boiler.filter((r) => r.resource !== 'elec') }))
    expect(m.empty).toBeNull()
    expect(m.groups.every((g) => !g.resource.priced) && m.links.length > 0).toBe(true)
    expect(buildSankey(base({ rows: [] })).empty).toBe('noData')
  })
  it("une seule échelle pour toutes les ressources valorisées", () => {
    const rows = [
      row('reseau', 'chaudiere', 'elec', 40, { cost: 10 }),
      row('chaudiere', 'formeuse', 'elec', 40, { cost: 20 }),
    ]
    const m = buildSankey(base({ rows }))
    expect(m.groups[0].resource.scale).toBe(20)
    expect(m.links.find((l) => l.total === 20)!.value).toBe(FULL_SCALE)
  })
})
