/**
 * Liste des machines proposées dans la vue « par machine » : groupées par zone, dans l'ordre de l'arbre de l'usine.
 * Tous les équipements sont proposés (il n'y a plus de type : un fournisseur ou une sortie se regarde comme le reste).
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

export const allOptions = (groups: EntityGroup[]): EntityOption[] => groups.flatMap((g) => g.entities)

/** Équipement proposé au départ : le premier de l'usine. */
export function defaultEntity(groups: EntityGroup[]): string | null {
  return allOptions(groups)[0]?.code ?? null
}

/** Entité à afficher : la demande (lien `#/couches?entity=`), sinon le dernier choix mémorisé, sinon le défaut ; toujours une entité qui existe. */
export function resolveEntity(requested: string | null | undefined, stored: string | null, groups: EntityGroup[]): string | null {
  const known = new Set(allOptions(groups).map((e) => e.code))
  if (requested && known.has(requested)) return requested
  if (stored && known.has(stored)) return stored
  return defaultEntity(groups)
}
