/**
 * Liste des équipements proposés dans la fiche : groupés par zone, dans l'ordre de l'arbre de l'usine.
 * Tous les équipements sont proposés (il n'y a pas de type : un fournisseur ou une sortie se regarde comme le reste).
 */
import type { TreeNodeDto } from '../../api/types'

export interface EntityOption { code: string; name: string }
export interface EntityGroup {
  /** Code de la zone (le chemin si imbriquée) ; clé stable. */
  key: string
  /** Nom de la zone, avec ses zones parentes si elle est imbriquée (« Production › Moulage »). */
  label: string
  entities: EntityOption[]
}

/** Zones qui contiennent au moins une entité ; les zones vides disparaissent. Les zones imbriquées sont aplaties. */
export function selectableGroups(tree: TreeNodeDto): EntityGroup[] {
  const out: EntityGroup[] = []
  const walk = (node: TreeNodeDto, trail: string[]) => {
    const here = node.type === 'zone' ? [...trail, node.name] : trail
    const mine = (node.children ?? []).filter((c) => c.type === 'entity')
      .map((c): EntityOption => ({ code: c.code, name: c.name }))
    if (mine.length > 0) out.push({ key: `${node.type}:${node.code}`, label: here.join(' › ') || node.name, entities: mine })
    for (const c of node.children ?? []) if (c.type !== 'entity') walk(c, here)
  }
  walk(tree, [])
  return out
}
