/** Arborescences des menus de filtre (usine > zone > machine ; groupe > ressource), cases à cocher à trois états. */
import type { Resource, TreeNodeDto } from '../api/types'
import { translate } from '../i18n/core'
import { GROUP_ORDER, groupLabel } from './icons'

export interface TreeItem {
  id: string
  label: string
  kind: 'site' | 'zone' | 'entity'
  entityKind?: string
  /** Nom de pictogramme demandé par la configuration, et couleur (ressources). */
  icon?: string | null
  color?: string
  /** Catégorie d'une ressource (choix du pictogramme par défaut). */
  category?: string
  children: TreeItem[]
  /** Codes de toutes les entités sous cet élément (lui-même si c'est une entité). */
  entities: string[]
}

export type CheckState = 'checked' | 'unchecked' | 'mixed'

export function buildItems(node: TreeNodeDto): TreeItem {
  if (node.type === 'entity') {
    return { id: node.code, label: node.name, kind: 'entity', icon: node.icon, children: [], entities: [node.code] }
  }
  const children = (node.children ?? []).map(buildItems).filter((c) => c.entities.length > 0)
  const entities = children.flatMap((c) => c.entities)
  return { id: `${node.type}:${node.code}`, label: node.name, kind: node.type, children, entities }
}

/** Groupes de ressources (= catégories de la configuration) : cocher un groupe coche toutes ses ressources. */
export function buildResourceItems(resources: Resource[]): TreeItem {
  const byGroup = new Map<string, Resource[]>()
  for (const r of resources) byGroup.set(r.category, [...(byGroup.get(r.category) ?? []), r])
  // Ordre choisi par les utilisateurs (rang du groupe donné par le serveur) ; à défaut, l'ordre par défaut, les catégories inconnues à la fin.
  const rank = (c: string, list: Resource[]) => list[0]?.group_position ?? (GROUP_ORDER.includes(c) ? GROUP_ORDER.indexOf(c) : GROUP_ORDER.length)
  const groups = [...byGroup.entries()].sort(([a, la], [b, lb]) => rank(a, la) - rank(b, lb) || a.localeCompare(b)).map(([category, list]): TreeItem => ({
    id: `group:${category}`, label: groupLabel(category), kind: 'zone', category,
    children: list.map((r): TreeItem => ({
      id: r.code, label: r.name, kind: 'entity', icon: r.icon, color: r.color, category: r.category, children: [], entities: [r.code],
    })),
    entities: list.map((r) => r.code),
  }))
  return { id: 'site:resources', label: translate('filter.resources.all'), kind: 'site', children: groups, entities: resources.map((r) => r.code) }
}

/** Les zones d'abord, puis les entités ; à l'intérieur de chaque groupe, l'ordre du serveur (celui choisi par glisser-déposer). */
export function zonesFirst(item: TreeItem): TreeItem {
  const children = item.children.map(zonesFirst)
  return { ...item, children: [...children.filter((c) => c.kind === 'zone'), ...children.filter((c) => c.kind !== 'zone')] }
}

export function checkState(item: TreeItem, hidden: ReadonlySet<string>): CheckState {
  let shown = 0
  for (const code of item.entities) if (!hidden.has(code)) shown++
  if (shown === item.entities.length) return 'checked'
  return shown === 0 ? 'unchecked' : 'mixed'
}

/** Coche ou décoche tout ce qui est sous l'élément ; renvoie un nouvel ensemble d'entités masquées. */
export function setVisible(hidden: ReadonlySet<string>, item: TreeItem, visible: boolean): Set<string> {
  const next = new Set(hidden)
  for (const code of item.entities) {
    if (visible) next.delete(code)
    else next.add(code)
  }
  return next
}

const fold = (s: string) => s.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase()

/** Garde les entités dont le nom contient la recherche, avec leurs zones parentes. */
export function filterItems(item: TreeItem, query: string): TreeItem | null {
  const q = fold(query.trim())
  if (!q) return item
  if (item.kind === 'entity') return fold(item.label).includes(q) ? item : null
  const children = item.children.map((c) => filterItems(c, query)).filter((c): c is TreeItem => c !== null)
  if (children.length === 0 && !fold(item.label).includes(q)) return null
  return { ...item, children: children.length ? children : item.children, entities: children.length ? children.flatMap((c) => c.entities) : item.entities }
}
