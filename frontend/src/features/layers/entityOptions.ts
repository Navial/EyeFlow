/**
 * Liste des machines proposées dans la vue « par machine » : groupées par zone, dans l'ordre de l'arbre de l'usine.
 * On ne propose que les machines, stocks et répartiteurs (les sources et sorties pures ne sont que des voisins).
 */
import type { EntityKind, TreeNodeDto } from '../../api/types'
import { isSelectableKind } from './buildSankey'

export interface EntityOption { code: string; name: string; kind: EntityKind }
export interface EntityGroup {
  /** Code de la zone (le chemin si imbriquée) ; clé stable. */
  key: string
  /** Nom de la zone, avec ses zones parentes si elle est imbriquée (« Production › Moulage »). */
  label: string
  entities: EntityOption[]
}

/** Zones qui contiennent au moins une entité sélectionnable ; les zones vides disparaissent. Les zones imbriquées sont aplaties. */
export function selectableGroups(tree: TreeNodeDto): EntityGroup[] {
  const out: EntityGroup[] = []
  const walk = (node: TreeNodeDto, trail: string[]) => {
    const here = node.type === 'zone' ? [...trail, node.name] : trail
    const mine = (node.children ?? []).filter((c) => c.type === 'entity' && isSelectableKind(c.kind))
      .map((c): EntityOption => ({ code: c.code, name: c.name, kind: c.kind! }))
    if (mine.length > 0) out.push({ key: `${node.type}:${node.code}`, label: here.join(' › ') || node.name, entities: mine })
    for (const c of node.children ?? []) if (c.type !== 'entity') walk(c, here)
  }
  walk(tree, [])
  return out
}

export const allOptions = (groups: EntityGroup[]): EntityOption[] => groups.flatMap((g) => g.entities)

/** Machine proposée au départ : la première « machine » de l'usine, sinon la première entité sélectionnable. */
export function defaultEntity(groups: EntityGroup[]): string | null {
  const all = allOptions(groups)
  return (all.find((e) => e.kind === 'machine') ?? all[0])?.code ?? null
}

/** Entité à afficher : la demande (lien `#/couches?entity=`), sinon le dernier choix mémorisé, sinon le défaut ; toujours une entité qui existe. */
export function resolveEntity(requested: string | null | undefined, stored: string | null, groups: EntityGroup[]): string | null {
  const known = new Set(allOptions(groups).map((e) => e.code))
  if (requested && known.has(requested)) return requested
  if (stored && known.has(stored)) return stored
  return defaultEntity(groups)
}
