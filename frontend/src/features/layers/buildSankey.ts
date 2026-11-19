/**
 * Modèle du diagramme de Sankey d'UNE entité (vue « Couches » par machine), construit à partir de GET /entities/{code}/flows.
 *
 * Lecture : à gauche les entités d'ORIGINE (Input), au centre la machine, à droite les entités de DESTINATION (Output, pertes
 * comprises). Un voisin présent des deux côtés (ex. un circuit d'eau qui va et revient) a un nœud par côté.
 *
 * Épaisseur : les unités (kWh, kg, L, m³) ne se comparent pas, donc CHAQUE RESSOURCE a sa propre échelle : le plus grand des deux
 * totaux (Input, Output) de la ressource pour cette machine vaut `FULL_SCALE`. L'échelle et les parts se calculent sur TOUS les flux de
 * la machine (avant les filtres) : cocher/décocher une entité ou les pertes ne change ni l'épaisseur relative ni les pourcentages.
 *
 * Mode prix : les ressources SANS prix sont dessinées quand même (jamais masquées : on ne veut pas qu'on les croie absentes ni gratuites). Leur ruban a
 * une largeur INDICATIVE (leurs quantités, sur leur propre échelle) et aucune valeur en euros ; il est signalé comme tel partout (`priced: false`).
 *
 * Pur (pas de React, pas d'ECharts) : étendre à plusieurs niveaux plus tard = construire d'autres colonnes à partir des mêmes lignes.
 */
import type { EntityFlowRow } from '../../api/types'
import { GROUP_ORDER } from '../../lib/icons'
import { normShare, weightedShare } from '../../lib/provenance'
import type { EntityInfo } from './buildLayers'

export type { EntityInfo }

/** Valeur d'un lien à pleine échelle (la ressource n'a que ce lien, ou tous ses liens d'un côté totalisent l'échelle). */
export const FULL_SCALE = 100
/** Largeur (en % de FULL_SCALE) du plus gros ruban d'une ressource sans prix : indicative, ces rubans ne se comparent à aucun montant. */
export const UNPRICED_SCALE = 30
/** Plancher d'épaisseur (en % de l'échelle) : un flux de 0,3 % reste visible. Seule l'épaisseur dessinée est relevée, jamais la valeur affichée. */
export const MIN_VALUE = 2
/** Identifiant du nœud central. */
export const CENTER_ID = 'center'

export type Side = 'in' | 'out'
export type EmptyReason = 'noData' | 'stopped' | 'filtered'

export interface ResourceInfo {
  code: string
  name: string
  unit: string
  color: string
  category: string
  icon?: string | null
  valuation?: string | null
}

export interface SankeyResource extends ResourceInfo {
  /** Euros affichables (ressource valorisée par tarif). */
  valued: boolean
  /** Mode prix : false = aucun prix renseigné, la ressource est dessinée en quantités (rubans indicatifs). Toujours true hors mode prix. */
  priced: boolean
  /** Totaux de la ressource pour cette machine, tous flux confondus (avant filtres). */
  totalIn: number
  totalOut: number
  /** Total qui vaut la pleine épaisseur : max(totalIn, totalOut). */
  scale: number
  /** Part (0..1) de `totalIn` / `totalOut` qui est estimée (pondérée par la quantité des flux, avant filtres) ; 0 = mesurée. */
  shareIn: number
  shareOut: number
}

/** Un flux de la machine, avec ce qu'il faut pour l'afficher (tableau, infobulle, lien). */
export interface SankeyRow {
  id: string
  direction: Side
  resource: string
  isLoss: boolean
  /** Le voisin : l'origine d'un Input, la destination d'un Output. */
  entity: string
  entityName: string
  selectable: boolean
  fromName: string
  toName: string
  unit: string
  total: number
  hours: number
  /** Part du total Input (ou Output) de la ressource pour cette machine ; null si ce total est nul. */
  share: number | null
  /** Mode prix : false = flux d'une ressource sans prix (`total` et `unit` restent des quantités, pas des euros). */
  priced: boolean
  cost: number | null
  unitPriceAvg: number | null
  uncostedHours: number
  /** Part (0..1) du total estimée (0 = mesuré ; 1 = entièrement estimé ; entre les deux = « mixte »). */
  estimatedShare: number
}

export interface SankeyLink extends SankeyRow {
  source: string
  target: string
  /** Épaisseur dessinée : total / échelle de la ressource, sur FULL_SCALE, avec un plancher MIN_VALUE. */
  value: number
}

export interface SankeyNode {
  id: string
  entity: string
  name: string
  side: Side | 'center'
  selectable: boolean
  /** Nœud de droite qui ne reçoit que des pertes. */
  lossOnly: boolean
}

export interface SankeyGroup { resource: SankeyResource; rows: SankeyRow[] }

export interface SankeyModel {
  center: { entity: string; name: string }
  nodes: SankeyNode[]
  /** Les liens DESSINÉS (total > 0, filtres appliqués). */
  links: SankeyLink[]
  /** Ressources ayant au moins un lien dessiné (légende), dans l'ordre d'affichage. */
  resources: SankeyResource[]
  /** Tous les flux visibles après filtres, par ressource (tableau). Peuvent contenir des flux à 0. */
  groups: SankeyGroup[]
  hasLoss: boolean
  hasEuro: boolean
  /** Mode prix : ressources dessinées sans prix (pour le message explicite). */
  unpriced: SankeyResource[]
  /** Pourquoi il n'y a rien à dessiner ; null = il y a un diagramme. */
  empty: EmptyReason | null
}

export interface BuildSankeyOptions {
  rows: EntityFlowRow[]
  center: { entity: string; name: string }
  hiddenEntities: ReadonlySet<string>
  showLosses: boolean
  /** Nom de chaque entité (arbre de l'usine) : sert à savoir si un voisin est sélectionnable. */
  info: ReadonlyMap<string, EntityInfo>
  resources: ReadonlyMap<string, ResourceInfo>
  /**
   * Montants en euros à la place des quantités : la valeur d'un flux d'une ressource valorisée est son montant (sans signe : un revenu compte comme
   * un montant) et, les euros se comparant d'une ressource à l'autre, elles partagent toutes la même échelle. Une ressource sans prix reste dessinée,
   * en quantités, avec `priced: false`.
   */
  money?: { symbol: string }
}

const FALLBACK_COLOR = '#8a95a1'

const categoryRank = (category: string): number => {
  const i = GROUP_ORDER.indexOf(category)
  return i === -1 ? GROUP_ORDER.length : i
}

function resourceInfo(code: string, unit: string, known: ReadonlyMap<string, ResourceInfo>): ResourceInfo {
  return known.get(code) ?? { code, name: code, unit, color: FALLBACK_COLOR, category: '' }
}

export const nodeId = (side: Side, entity: string): string => `${side}:${entity}`

export function buildSankey(o: BuildSankeyOptions): SankeyModel {
  const center = { entity: o.center.entity, name: o.center.name }
  const money = o.money
  const isPriced = (r: EntityFlowRow): boolean => !money || (o.resources.get(r.resource)?.valuation === 'tariff' && r.cost !== null && r.cost !== undefined)
  // Une ressource est « sans prix » si AUCUN de ses flux n'a de prix (valorisée ou non) : elle est alors entièrement en quantités.
  const pricedResources = new Set(o.rows.filter(isPriced).map((r) => r.resource))
  const rows: EntityFlowRow[] = money
    ? o.rows.map((r) => (pricedResources.has(r.resource) ? (isPriced(r) ? { ...r, total: Math.abs(r.cost!), unit: money.symbol } : null) : r))
        .filter((r): r is EntityFlowRow => r !== null)
    : o.rows

  // Totaux et échelle de chaque ressource : sur tous les flux, avant filtres.
  const totals = new Map<string, { in: number; out: number; unit: string; est: Record<Side, { weight: number; share: number | undefined }[]> }>()
  for (const r of rows) {
    const t = totals.get(r.resource) ?? { in: 0, out: 0, unit: r.unit, est: { in: [], out: [] } }
    t[r.direction] += r.total
    t.est[r.direction].push({ weight: r.total, share: r.estimated_share })
    totals.set(r.resource, t)
  }
  const resources = new Map<string, SankeyResource>()
  for (const [code, t] of totals) {
    const info = resourceInfo(code, t.unit, o.resources)
    resources.set(code, { ...info, unit: t.unit, valued: info.valuation === 'tariff', priced: !money || pricedResources.has(code), totalIn: t.in, totalOut: t.out, scale: Math.max(t.in, t.out), shareIn: weightedShare(t.est.in), shareOut: weightedShare(t.est.out) })
  }

  if (money) {
    const common = Math.max(0, ...[...resources.values()].filter((r) => r.priced).map((r) => r.scale))
    for (const r of resources.values()) if (r.priced) r.scale = common
  }

  const visible: SankeyRow[] = []
  for (const r of rows) {
    const entity = r.direction === 'in' ? r.from_entity : r.to_entity
    if (o.hiddenEntities.has(entity)) continue
    if (r.is_loss && !o.showLosses) continue
    const res = resources.get(r.resource)!
    const side = r.direction === 'in' ? res.totalIn : res.totalOut
    const known = o.info.get(entity)
    visible.push({
      id: r.flow_code, direction: r.direction, resource: r.resource, isLoss: r.is_loss, entity,
      entityName: (r.direction === 'in' ? r.from_name : r.to_name) || known?.name || entity,
      selectable: known !== undefined && entity !== center.entity,
      fromName: r.from_name, toName: r.to_name, unit: r.unit, total: r.total, hours: r.hours,
      share: side > 0 ? r.total / side : null,
      priced: res.priced, cost: res.priced ? r.cost ?? null : null, unitPriceAvg: r.unit_price_avg ?? null, uncostedHours: r.uncosted_hours ?? 0, estimatedShare: normShare(r.estimated_share),
    })
  }

  const rank = (code: string) => categoryRank(resources.get(code)?.category ?? '')
  // Ordre des ressources : celles qui ENTRENT dans la machine d'abord (les sorties seules ensuite), puis par famille (énergie, fluides, eau, matières), puis code.
  const entering = (code: string) => (resources.get(code)!.totalIn > 0 ? 0 : 1)
  const byResource = (a: string, b: string) => entering(a) - entering(b) || rank(a) - rank(b) || a.localeCompare(b)
  const dirOrder = (r: SankeyRow) => (r.direction === 'in' ? 0 : r.isLoss ? 2 : 1)

  const groups: SankeyGroup[] = [...new Set(visible.map((r) => r.resource))].sort(byResource).map((code) => ({
    resource: resources.get(code)!,
    rows: visible.filter((r) => r.resource === code)
      .sort((a, b) => dirOrder(a) - dirOrder(b) || b.total - a.total || a.entityName.localeCompare(b.entityName)),
  }))

  // Liens dessinés : seulement les flux non nuls (une épaisseur nulle ne se dessine pas).
  const links: SankeyLink[] = []
  for (const g of groups) {
    for (const r of g.rows) {
      if (!(r.total > 0) || !(g.resource.scale > 0)) continue
      const value = Math.max(MIN_VALUE, (r.total / g.resource.scale) * (g.resource.priced ? FULL_SCALE : UNPRICED_SCALE))
      links.push({
        ...r, value,
        source: r.direction === 'in' ? nodeId('in', r.entity) : CENTER_ID,
        target: r.direction === 'in' ? CENTER_ID : nodeId('out', r.entity),
      })
    }
  }

  const nodes = buildNodes(center, links, rank)
  const drawn = new Set(links.map((l) => l.resource))
  const empty: EmptyReason | null = o.rows.length === 0 ? 'noData' : visible.length === 0 ? 'filtered' : links.length === 0 ? 'stopped' : null
  return {
    center, nodes, links,
    resources: groups.map((g) => g.resource).filter((r) => drawn.has(r.code)),
    groups,
    hasLoss: links.some((l) => l.isLoss),
    hasEuro: !money && visible.some((r) => r.cost !== null),
    unpriced: groups.map((g) => g.resource).filter((r) => !r.priced),
    empty,
  }
}

/** Colonnes : voisins d'origine, centre, voisins de destination (pertes en bas). Chaque colonne est triée par famille de ressource puis taille. */
function buildNodes(center: SankeyModel['center'], links: SankeyLink[], rank: (resource: string) => number): SankeyNode[] {
  const make = (side: Side): SankeyNode[] => {
    const byEntity = new Map<string, SankeyLink[]>()
    for (const l of links) if (l.direction === side) byEntity.set(l.entity, [...(byEntity.get(l.entity) ?? []), l])
    const list = [...byEntity.entries()].map(([entity, ls]) => ({
      node: {
        id: nodeId(side, entity), entity, name: ls[0].entityName, side, selectable: ls[0].selectable,
        lossOnly: side === 'out' && ls.every((l) => l.isLoss),
      } as SankeyNode,
      rank: Math.min(...ls.map((l) => rank(l.resource))),
      size: Math.max(...ls.map((l) => l.value)),
    }))
    list.sort((a, b) => Number(a.node.lossOnly) - Number(b.node.lossOnly) || a.rank - b.rank || b.size - a.size || a.node.name.localeCompare(b.node.name))
    return list.map((x) => x.node)
  }
  return [
    ...make('in'),
    { id: CENTER_ID, entity: center.entity, name: center.name, side: 'center', selectable: false, lossOnly: false },
    ...make('out'),
  ]
}

/**
 * Échelle approximative (px par unité de valeur) qu'ECharts appliquera : la MÊME pour toutes les colonnes, la plus contrainte étant celle
 * qui a le plus de nœuds (les espaces entre nœuds mangent de la hauteur) ou la plus grande somme. Renvoie aussi la hauteur du nœud central.
 */
export function estimateScale(model: Pick<SankeyModel, 'links'>, innerHeight: number, nodeGap: number): { ky: number; centerPx: number } {
  const sum = (ls: SankeyLink[]) => ls.reduce((a, l) => a + l.value, 0)
  const ins = model.links.filter((l) => l.direction === 'in'), outs = model.links.filter((l) => l.direction === 'out')
  const count = (ls: SankeyLink[], key: 'source' | 'target') => new Set(ls.map((l) => l[key])).size
  const centerValue = Math.max(sum(ins), sum(outs))
  const columns = [
    { value: sum(ins), nodes: count(ins, 'source') },
    { value: centerValue, nodes: 1 },
    { value: sum(outs), nodes: count(outs, 'target') },
  ].filter((c) => c.value > 0)
  const ky = Math.min(...columns.map((c) => Math.max(0, innerHeight - (c.nodes - 1) * nodeGap) / c.value))
  const k = Number.isFinite(ky) ? ky : 0
  return { ky: k, centerPx: centerValue * k }
}

/** Épaisseur approximative (px) de chaque lien une fois dessiné : sert à ne pas écrire une quantité sur un lien trop fin. */
export function estimateThickness(model: Pick<SankeyModel, 'links'>, innerHeight: number, nodeGap: number): Map<string, number> {
  const { ky } = estimateScale(model, innerHeight, nodeGap)
  return new Map(model.links.map((l) => [l.id, l.value * ky]))
}
