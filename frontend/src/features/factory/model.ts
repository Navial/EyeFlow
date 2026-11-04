/**
 * Modèle du diagramme : structure (zones, machines), agrégation des flux quand une zone est repliée,
 * pastilles de quantités par nœud. Fonctions pures, testées sans navigateur.
 */
import type { GraphEdge, GraphNode, GraphZone } from '../../api/types'
import { translate } from '../../i18n/core'

export const NODE_W = 178
export const CHIP_ROW_H = 20
/** Vue schématique : tuile compacte (gros pictogramme, nom, pictos des ressources qui passent). */
export const SCHEMA_W = 132
export const SCHEMA_H = 128

export interface GroupInfo {
  id: string
  label: string
  parent: string | null
  zone: string
  children: string[]
  /** Entités directement dans ce groupe. */
  entities: string[]
  /** Toutes les entités sous ce groupe. */
  all: string[]
}

export interface Structure {
  groups: Map<string, GroupInfo>
  roots: string[]
  rootEntities: string[]
  entityGroup: Map<string, string | null>
  nodes: Map<string, GraphNode>
}

export const entityNodeId = (code: string) => `e:${code}`
export const groupNodeId = (id: string) => `g:${id}`

const shortName = (name: string) => name.replace(/\s*\(.*\)\s*$/, '')

/**
 * Une zone qui contient à la fois des sources et des sorties (ici « Extérieur ») est scindée en deux groupes,
 * « Input » et « Output » : sinon sa boîte s'étirerait d'un bout à l'autre du schéma. Les libellés sont écrits dans la
 * langue courante : la structure doit être recalculée quand elle change (la clé `structureKey` de FactoryView en tient compte).
 */
export function buildStructure(nodes: GraphNode[], zones: GraphZone[]): Structure {
  const zoneCodes = new Set(zones.map((z) => z.code))
  const direct = new Map<string, GraphNode[]>()
  const rootEntities: string[] = []
  for (const n of nodes) {
    if (n.zone && zoneCodes.has(n.zone)) {
      const list = direct.get(n.zone) ?? []
      list.push(n)
      direct.set(n.zone, list)
    } else rootEntities.push(n.code)
  }
  const hasChildZone = new Set(zones.filter((z) => z.parent_code).map((z) => z.parent_code as string))

  const groups = new Map<string, GroupInfo>()
  const add = (id: string, label: string, parent: string | null, zone: string, ents: GraphNode[]) =>
    groups.set(id, { id, label, parent, zone, children: [], entities: ents.map((e) => e.code), all: [] })

  for (const z of zones) {
    const ents = direct.get(z.code) ?? []
    const sources = ents.filter((e) => e.kind === 'source')
    const sinks = ents.filter((e) => e.kind === 'sink')
    if (!hasChildZone.has(z.code) && sources.length > 0 && sinks.length > 0) {
      add(`${z.code}#in`, translate('zone.split.in', { zone: shortName(z.name) }), z.parent_code, z.code, sources)
      add(`${z.code}#out`, translate('zone.split.out', { zone: shortName(z.name) }), z.parent_code, z.code, ents.filter((e) => e.kind !== 'source'))
    } else add(z.code, z.name, z.parent_code, z.code, ents)
  }

  for (const g of groups.values()) {
    if (g.parent && groups.has(g.parent)) groups.get(g.parent)!.children.push(g.id)
  }
  const compute = (g: GroupInfo): string[] => {
    g.all = [...g.entities, ...g.children.flatMap((c) => compute(groups.get(c)!))]
    return g.all
  }
  for (const g of groups.values()) if (!g.parent || !groups.has(g.parent)) compute(g)

  // Les zones vides disparaissent du schéma.
  for (const g of [...groups.values()]) {
    if (g.all.length === 0) groups.delete(g.id)
  }
  for (const g of groups.values()) g.children = g.children.filter((c) => groups.has(c))
  const roots = [...groups.values()].filter((g) => !g.parent || !groups.has(g.parent)).map((g) => g.id)

  const entityGroup = new Map<string, string | null>()
  for (const g of groups.values()) for (const e of g.entities) entityGroup.set(e, g.id)
  for (const e of rootEntities) entityGroup.set(e, null)
  return { groups, roots, rootEntities, entityGroup, nodes: new Map(nodes.map((n) => [n.code, n])) }
}

/** Groupes qui contiennent l'entité, du plus haut au plus bas. */
export function chainOf(s: Structure, entity: string): string[] {
  const chain: string[] = []
  let g = s.entityGroup.get(entity) ?? null
  while (g) {
    chain.unshift(g)
    const parent: string | null = s.groups.get(g)?.parent ?? null
    g = parent && s.groups.has(parent) ? parent : null
  }
  return chain
}

/** Nœud qui représente l'entité : elle-même, ou le groupe replié le plus haut qui la contient. */
export function nodeIdFor(s: Structure, entity: string, collapsed: ReadonlySet<string>): string {
  for (const g of chainOf(s, entity)) if (collapsed.has(g)) return groupNodeId(g)
  return entityNodeId(entity)
}

export interface DisplayEdge {
  id: string
  source: string
  target: string
  resource: string
  color: string
  unit: string
  quantity: number | null
  isLoss: boolean
  /** Nombre de flux réunis (plusieurs quand une zone est repliée). */
  count: number
  codes: string[]
  mode: string
  /** Valeur en euros de l'heure (somme des flux réunis) ; null = pas de prix ; valued = ressource valorisée en euros. */
  cost: number | null
  valued: boolean
  /** Plus-value par rapport à un achat au réseau (flux sortant d'une source) ; null = sans objet. */
  gain: number | null
}

/** Réunit les flux qui relient les mêmes deux nœuds pour la même ressource ; supprime ceux internes à un groupe replié. */
export function aggregateEdges(
  edges: GraphEdge[], s: Structure, collapsed: ReadonlySet<string>, accept: (e: GraphEdge) => boolean = () => true,
  valuedResources: ReadonlySet<string> = new Set(),
): DisplayEdge[] {
  const out = new Map<string, DisplayEdge>()
  for (const e of edges) {
    if (!accept(e)) continue
    const source = nodeIdFor(s, e.from_entity, collapsed)
    const target = nodeIdFor(s, e.to_entity, collapsed)
    if (source === target) continue
    const key = `${source}>${target}:${e.resource}:${e.is_loss ? 'p' : 'u'}`
    const cur = out.get(key)
    if (cur) {
      cur.count++
      cur.codes.push(e.code)
      if (e.quantity !== null) cur.quantity = (cur.quantity ?? 0) + e.quantity
      if (e.cost !== undefined && e.cost !== null) cur.cost = (cur.cost ?? 0) + e.cost
      if (e.gain !== undefined && e.gain !== null) cur.gain = (cur.gain ?? 0) + e.gain
      if (cur.mode !== e.mode) cur.mode = 'mixed'
    } else {
      out.set(key, {
        id: key, source, target, resource: e.resource, color: e.color, unit: e.unit, quantity: e.quantity,
        isLoss: e.is_loss, count: 1, codes: [e.code], mode: e.mode,
        cost: e.cost ?? null, valued: valuedResources.has(e.resource), gain: e.gain ?? null,
      })
    }
  }
  return [...out.values()]
}

export interface Chip {
  key: string
  resource: string
  color: string
  unit: string
  dir: 'in' | 'out'
  quantity: number | null
  isLoss: boolean
  cost: number | null
  valued: boolean
  gain: number | null
}

/** Pastilles « ressource + quantité » de chaque nœud : ce qui entre, puis ce qui sort. */
export function chipsByNode(edges: DisplayEdge[]): Map<string, Chip[]> {
  const acc = new Map<string, Map<string, Chip>>()
  const push = (node: string, dir: 'in' | 'out', e: DisplayEdge) => {
    const m = acc.get(node) ?? new Map<string, Chip>()
    acc.set(node, m)
    const key = `${dir}:${e.resource}:${e.isLoss}`
    const c = m.get(key)
    if (c) {
      if (e.quantity !== null) c.quantity = (c.quantity ?? 0) + e.quantity
      if (e.cost !== null) c.cost = (c.cost ?? 0) + e.cost
      if (e.gain !== null) c.gain = (c.gain ?? 0) + e.gain
    } else {
      m.set(key, { key, resource: e.resource, color: e.color, unit: e.unit, dir, quantity: e.quantity, isLoss: e.isLoss, cost: e.cost, valued: e.valued, gain: e.gain })
    }
  }
  for (const e of edges) {
    push(e.source, 'out', e)
    push(e.target, 'in', e)
  }
  const result = new Map<string, Chip[]>()
  for (const [node, m] of acc) {
    result.set(node, [...m.values()].sort((a, b) => (a.dir === b.dir ? a.resource.localeCompare(b.resource) : a.dir === 'in' ? -1 : 1)))
  }
  return result
}

/** En dessous d'un demi-centime, un montant est considéré comme nul. */
export const MONEY_EPS = 0.005

/**
 * Argent gagné par un nœud à cette heure (affiché en vert) :
 *   gain    = plus-value d'une source par rapport à un achat au réseau (solaire : achat évité + revenu de l'injection) ;
 *   revenue = ce que le nœud paie à l'usine (réseau : rachat du surplus injecté), c'est-à-dire ses entrées au coût négatif.
 * Null quand il n'y a rien à montrer.
 */
export function nodeMoney(chips: Chip[], kind: string): { gain: number | null; revenue: number | null } {
  const out = chips.filter((c) => c.dir === 'out' && c.gain !== null)
  const gain = kind === 'source' && out.length ? out.reduce((s, c) => s + (c.gain ?? 0), 0) : null
  const paid = chips.filter((c) => c.dir === 'in' && c.valued && c.cost !== null && c.cost < 0)
  const revenue = paid.length ? -paid.reduce((s, c) => s + (c.cost ?? 0), 0) : null
  return { gain: gain !== null && gain > MONEY_EPS ? gain : null, revenue: revenue !== null && revenue > MONEY_EPS ? revenue : null }
}

/** Hauteur d'un nœud : titre (sur 1 ou 2 lignes), type, pastilles par rangées de deux, jauge éventuelle. */
export function nodeHeight(chipCount: number, hasGauge: boolean, label = ''): number {
  const nameExtra = label.length > 19 ? 15 : 0
  return 58 + nameExtra + Math.max(1, Math.ceil(chipCount / 2)) * CHIP_ROW_H + (hasGauge ? 16 : 0)
}

/** Épaisseur du trait : relative au plus gros flux de la MÊME ressource (les unités ne se comparent pas entre elles). */
export function widthScale(edges: DisplayEdge[], schematic = false): (e: DisplayEdge) => number {
  const max = new Map<string, number>()
  for (const e of edges) max.set(e.resource, Math.max(max.get(e.resource) ?? 0, e.quantity ?? 0))
  return (e) => {
    const q = e.quantity ?? 0
    const m = max.get(e.resource) ?? 0
    if (schematic) return q > 0 && m > 0 ? 2.5 + 6.5 * Math.sqrt(q / m) : 1.6
    return q > 0 && m > 0 ? 2.5 + 9.5 * Math.sqrt(q / m) : 1.6
  }
}

// ----------------------------------------------------------------------------- bandeau « argent »
type PricedEdge = Pick<GraphEdge, 'resource' | 'from_entity' | 'to_entity' | 'quantity' | 'cost' | 'unit_price' | 'price_period'>

/**
 * Facture de l'heure d'une ressource : somme des coûts des flux qui sortent d'une source (achats moins injection).
 * Un flux de quantité nulle coûte 0 même sans tarif (pas de livraison de mazout cette heure-là : 0 €, pas « — »).
 * Null s'il n'y a aucun flux chiffrable (ressource sans tarif ce jour-là).
 */
export function hourBill(edges: readonly PricedEdge[], kindOf: (entity: string) => string | undefined): number | null {
  const costs = edges
    .filter((e) => kindOf(e.from_entity) === 'source')
    .map((e) => e.cost ?? (e.quantity === 0 ? 0 : null))
    .filter((c): c is number => c !== null)
  return costs.length ? costs.reduce((a, c) => a + c, 0) : null
}

/**
 * Prix à afficher pour une ressource : le plus gros achat de l'heure (flux d'une source vers autre chose qu'une source). Sans achat
 * cette heure-là (la citerne de mazout n'est livrée que de temps en temps), le prix de ce que le stock fournit : son prix moyen.
 */
export function stripPrice(edges: readonly PricedEdge[], kindOf: (entity: string) => string | undefined): { price: number | null; period: string | null } {
  const biggest = (from: string, notTo?: string) => edges
    .filter((e) => kindOf(e.from_entity) === from && (notTo === undefined || kindOf(e.to_entity) !== notTo) && (e.unit_price ?? 0) > 0)
    .sort((a, b) => (b.quantity ?? 0) - (a.quantity ?? 0))[0]
  const edge = biggest('source', 'source') ?? biggest('storage')
  return { price: edge?.unit_price ?? null, period: edge?.price_period ?? null }
}
