/**
 * Modèle du diagramme : structure (zones, machines), agrégation des flux quand une zone est repliée,
 * pastilles de quantités par nœud. Fonctions pures, testées sans navigateur.
 */
import type { GraphEdge, GraphNode, GraphResponse, GraphZone, SourceKind, ZoneBoundary } from '../../api/types'
import { mergeSourceKinds, normShare, weightedShare } from '../../lib/provenance'

export const NODE_W = 178
export const CHIP_ROW_H = 20
/** Vue schématique : côté du symbole, et épaisseur unique des conduites. */
export const SCHEMA_SIZE = 46
export const SCHEMA_LINE = 2.6
const SCHEMA_CHAR_W = 6.6
export const SCHEMA_LINE_H = 14

/** Nom d'un symbole, coupé en lignes de 16 caractères environ : la même coupe sert au placement et au dessin. */
export function schemaLabel(name: string): { lines: string[]; width: number; height: number } {
  const lines: string[] = []
  for (const word of name.split(' ')) {
    const last = lines[lines.length - 1]
    if (last !== undefined && last.length + 1 + word.length <= 16) lines[lines.length - 1] = `${last} ${word}`
    else lines.push(word)
  }
  return { lines, width: Math.max(...lines.map((l) => l.length)) * SCHEMA_CHAR_W, height: lines.length * SCHEMA_LINE_H + 2 }
}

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

/**
 * Structure du schéma : une zone = un groupe (les zones frontière « Extérieur : Input / Output » sont des zones comme les autres),
 * les zones vides disparaissent. Les libellés sont ceux de la configuration, dans la langue courante.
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

  const groups = new Map<string, GroupInfo>()
  const add = (id: string, label: string, parent: string | null, zone: string, ents: GraphNode[]) =>
    groups.set(id, { id, label, parent, zone, children: [], entities: ents.map((e) => e.code), all: [] })

  for (const z of zones) add(z.code, z.name, z.parent_code, z.code, direct.get(z.code) ?? [])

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
  /** Part (0..1) de la quantité qui est ESTIMÉE (flux réunis : moyenne pondérée par la quantité) ; 0 = mesurée. */
  estimatedShare: number
  /** Type de la source de référence (« mixed » si les flux réunis diffèrent) ; null = flux sans source déclarée. */
  sourceKind: SourceKind | 'mixed' | null
  /** Valeur générée par la simulation (démo), pour au moins un des flux réunis. */
  simulated: boolean
}

/** Réunit les flux qui relient les mêmes deux nœuds pour la même ressource ; supprime ceux internes à un groupe replié. */
export function aggregateEdges(
  edges: GraphEdge[], s: Structure, collapsed: ReadonlySet<string>, accept: (e: GraphEdge) => boolean = () => true,
  valuedResources: ReadonlySet<string> = new Set(),
): DisplayEdge[] {
  const out = new Map<string, DisplayEdge>()
  const members = new Map<string, GraphEdge[]>()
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
      members.get(key)!.push(e)
      if (e.quantity !== null) cur.quantity = (cur.quantity ?? 0) + e.quantity
      if (e.cost !== undefined && e.cost !== null) cur.cost = (cur.cost ?? 0) + e.cost
      if (e.gain !== undefined && e.gain !== null) cur.gain = (cur.gain ?? 0) + e.gain
      if (cur.mode !== e.mode) cur.mode = 'mixed'
      if (e.simulated) cur.simulated = true
    } else {
      members.set(key, [e])
      out.set(key, {
        id: key, source, target, resource: e.resource, color: e.color, unit: e.unit, quantity: e.quantity,
        isLoss: e.is_loss, count: 1, codes: [e.code], mode: e.mode,
        cost: e.cost ?? null, valued: valuedResources.has(e.resource), gain: e.gain ?? null,
        estimatedShare: normShare(e.estimated_share), sourceKind: e.source_kind ?? null, simulated: e.simulated === true,
      })
    }
  }
  // Provenance des flux réunis (zone repliée) : part estimée pondérée par la quantité, type de source commun ou « mixed ».
  for (const [key, list] of members) {
    if (list.length < 2) continue
    const d = out.get(key)!
    d.estimatedShare = weightedShare(list.map((e) => ({ weight: e.quantity, share: e.estimated_share })))
    d.sourceKind = mergeSourceKinds(list.map((e) => e.source_kind))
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
  /** Part (0..1) de la quantité estimée (pondérée par la quantité des flux réunis dans la pastille). */
  estimatedShare: number
}

/** Pastilles « ressource + quantité » de chaque nœud : ce qui entre, puis ce qui sort. */
export function chipsByNode(edges: DisplayEdge[]): Map<string, Chip[]> {
  const acc = new Map<string, Map<string, Chip>>()
  const shares = new Map<Chip, { weight: number | null; share: number }[]>()
  const push = (node: string, dir: 'in' | 'out', e: DisplayEdge) => {
    const m = acc.get(node) ?? new Map<string, Chip>()
    acc.set(node, m)
    const key = `${dir}:${e.resource}:${e.isLoss}`
    const c = m.get(key)
    if (c) {
      if (e.quantity !== null) c.quantity = (c.quantity ?? 0) + e.quantity
      if (e.cost !== null) c.cost = (c.cost ?? 0) + e.cost
      if (e.gain !== null) c.gain = (c.gain ?? 0) + e.gain
      shares.get(c)!.push({ weight: e.quantity, share: e.estimatedShare })
    } else {
      const chip: Chip = { key, resource: e.resource, color: e.color, unit: e.unit, dir, quantity: e.quantity, isLoss: e.isLoss, cost: e.cost, valued: e.valued, gain: e.gain, estimatedShare: e.estimatedShare }
      m.set(key, chip)
      shares.set(chip, [{ weight: e.quantity, share: e.estimatedShare }])
    }
  }
  for (const e of edges) {
    push(e.source, 'out', e)
    push(e.target, 'in', e)
  }
  const result = new Map<string, Chip[]>()
  for (const [node, m] of acc) {
    for (const c of m.values()) {
      const list = shares.get(c)!
      if (list.length > 1) c.estimatedShare = weightedShare(list)
    }
    result.set(node, [...m.values()].sort((a, b) => (a.dir === b.dir ? a.resource.localeCompare(b.resource) : a.dir === 'in' ? -1 : 1)))
  }
  return result
}

/** En dessous d'un demi-centime, un montant est considéré comme nul. */
export const MONEY_EPS = 0.005

/** Rôles DÉDUITS de la configuration (rien n'est déclaré sur l'équipement) : voir `nodeRoles`. */
export interface NodeRoles {
  /** Zone frontière de l'équipement (la sienne ou celle d'une zone parente) : 'in' = extérieur d'où l'on reçoit, 'out' = où l'on envoie. */
  boundary: (entity: string) => ZoneBoundary | null
  /** Équipement dans la zone frontière « in » : le réseau, un fournisseur. */
  isIn: (entity: string) => boolean
  /** Origine d'énergie ou de matière : dans la zone « in » ou qui ne reçoit rien (panneaux solaires). */
  isOrigin: (entity: string) => boolean
  /** Équipement qui stocke (au moins un Input en stockage). */
  isStock: (entity: string) => boolean
}

export function nodeRoles(graph: Pick<GraphResponse, 'nodes' | 'zones' | 'edges'>): NodeRoles {
  const zones = new Map(graph.zones.map((z) => [z.code, z]))
  const zoneBoundary = (code: string | null): ZoneBoundary | null => {
    for (let z = code ? zones.get(code) : undefined, i = 0; z && i < 20; z = z.parent_code ? zones.get(z.parent_code) : undefined, i++) {
      if (z.boundary) return z.boundary
    }
    return null
  }
  const boundary = new Map(graph.nodes.map((n) => [n.code, zoneBoundary(n.zone)]))
  const hasInput = new Set(graph.edges.map((e) => e.to_entity))
  const stock = new Set(graph.nodes.filter((n) => (n.storage?.length ?? 0) > 0).map((n) => n.code))
  const isIn = (e: string) => boundary.get(e) === 'in'
  return { boundary: (e) => boundary.get(e) ?? null, isIn, isOrigin: (e) => isIn(e) || !hasInput.has(e), isStock: (e) => stock.has(e) }
}

/**
 * Argent gagné par un nœud à cette heure (affiché en vert) :
 *   gain    = plus-value d'une source par rapport à un achat au réseau (solaire : achat évité + revenu de l'injection) ;
 *   revenue = ce que le nœud paie à l'usine (réseau : rachat du surplus injecté), c'est-à-dire ses entrées au coût négatif.
 * Null quand il n'y a rien à montrer.
 */
export function nodeMoney(chips: Chip[], origin: boolean): { gain: number | null; revenue: number | null } {
  const out = chips.filter((c) => c.dir === 'out' && c.gain !== null)
  const gain = origin && out.length ? out.reduce((s, c) => s + (c.gain ?? 0), 0) : null
  const paid = chips.filter((c) => c.dir === 'in' && c.valued && c.cost !== null && c.cost < 0)
  const revenue = paid.length ? -paid.reduce((s, c) => s + (c.cost ?? 0), 0) : null
  return { gain: gain !== null && gain > MONEY_EPS ? gain : null, revenue: revenue !== null && revenue > MONEY_EPS ? revenue : null }
}

/** Hauteur d'un nœud : titre (sur 1 ou 2 lignes), type, pastilles par rangées de deux, jauge éventuelle. */
export function nodeHeight(chipCount: number, hasGauge: boolean, label = '', nameLimit = 19): number {
  const nameExtra = label.length > nameLimit ? 15 : 0
  return 58 + nameExtra + Math.max(1, Math.ceil(chipCount / 2)) * CHIP_ROW_H + (hasGauge ? 16 : 0)
}

/** Épaisseur du trait : relative au plus gros flux de la MÊME ressource (les unités ne se comparent pas entre elles). */
export function widthScale(edges: DisplayEdge[]): (e: DisplayEdge) => number {
  const max = new Map<string, number>()
  for (const e of edges) max.set(e.resource, Math.max(max.get(e.resource) ?? 0, e.quantity ?? 0))
  return (e) => {
    const q = e.quantity ?? 0
    const m = max.get(e.resource) ?? 0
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
export function hourBill(edges: readonly PricedEdge[], roles: Pick<NodeRoles, 'isIn'>): number | null {
  const costs = edges
    .filter((e) => roles.isIn(e.from_entity) || roles.isIn(e.to_entity))
    .map((e) => e.cost ?? (e.quantity === 0 ? 0 : null))
    .filter((c): c is number => c !== null)
  return costs.length ? costs.reduce((a, c) => a + c, 0) : null
}

/**
 * Part (0..1) de la facture de l'heure calculée sur des quantités estimées : même flux que `hourBill`, pondérés par la valeur absolue de leur coût
 * (un revenu pèse comme une dépense). 0 si rien n'est chiffrable ou si rien n'est estimé.
 */
export function hourBillShare(edges: readonly (PricedEdge & Pick<GraphEdge, 'estimated_share'>)[], roles: Pick<NodeRoles, 'isIn'>): number {
  return weightedShare(
    edges
      .filter((e) => roles.isIn(e.from_entity) || roles.isIn(e.to_entity))
      .filter((e) => e.cost !== null && e.cost !== undefined)
      .map((e) => ({ weight: e.cost, share: e.estimated_share })),
  )
}

/**
 * Prix à afficher pour une ressource : le plus gros achat de l'heure (flux d'une source vers autre chose qu'une source). Sans achat
 * cette heure-là (la citerne de mazout n'est livrée que de temps en temps), le prix de ce que le stock fournit : son prix moyen.
 */
export function stripPrice(edges: readonly PricedEdge[], roles: Pick<NodeRoles, 'isIn' | 'isStock'>): { price: number | null; period: string | null } {
  const biggest = (from: (e: string) => boolean, notTo?: (e: string) => boolean) => edges
    .filter((e) => from(e.from_entity) && (notTo === undefined || !notTo(e.to_entity)) && (e.unit_price ?? 0) > 0)
    .sort((a, b) => (b.quantity ?? 0) - (a.quantity ?? 0))[0]
  const edge = biggest(roles.isIn, roles.isIn) ?? biggest(roles.isStock)
  return { price: edge?.unit_price ?? null, period: edge?.price_period ?? null }
}
