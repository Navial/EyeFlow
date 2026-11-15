import type { Direction } from '../features/factory/layout'

/**
 * Ce que le navigateur mémorise des filtres et de l'affichage du diagramme. On garde ce qui est MASQUÉ (et non ce qui est visible) :
 * une machine ajoutée plus tard à la configuration apparaît donc cochée par défaut.
 *
 * `schematic` et `direction` valent `null` tant que la personne n'a rien choisi : l'affichage suit alors l'appareil
 * (téléphone : vue schématique et verticale ; ordinateur : vue détaillée et horizontale). Un choix explicite est conservé.
 */
export interface Stored {
  hiddenEntities: string[]
  hiddenResources: string[]
  showLosses: boolean
  animate: boolean
  /** Vue schématique (vignettes à gros pictogramme, sans valeurs) ; null = selon l'appareil. */
  schematic: boolean | null
  /** Sens des flux dans le diagramme ; null = selon l'appareil. */
  direction: Direction | null
  /** Montrer en euros les ressources valorisées (électricité) au lieu des quantités. */
  euro: boolean
  /** Écran Couches : empilement par ressource (défaut) ou diagramme de Sankey d'une machine. */
  layersView: LayersViewMode
  /** Dernière machine choisie dans la vue « par machine » ; null = la première machine de l'usine. */
  layersEntity: string | null
}

export type LayersViewMode = 'resource' | 'machine'

export const KEY = 'flowmon.filters.v2'
/** Ancienne clé : `schematic` y valait false par défaut, donc impossible de savoir si c'était un choix. */
export const LEGACY_KEY = 'flowmon.filters.v1'

export const DEFAULTS: Stored = {
  hiddenEntities: [], hiddenResources: [], showLosses: true, animate: true, schematic: null, direction: null, euro: false,
  layersView: 'resource', layersEntity: null,
}

const strings = (v: unknown): string[] => (Array.isArray(v) ? v.filter((x): x is string => typeof x === 'string') : [])
const bool = (v: unknown, fallback: boolean): boolean => (typeof v === 'boolean' ? v : fallback)

function sanitize(o: Record<string, unknown>): Stored {
  return {
    hiddenEntities: strings(o.hiddenEntities),
    hiddenResources: strings(o.hiddenResources),
    showLosses: bool(o.showLosses, DEFAULTS.showLosses),
    animate: bool(o.animate, DEFAULTS.animate),
    schematic: typeof o.schematic === 'boolean' ? o.schematic : null,
    direction: o.direction === 'RIGHT' || o.direction === 'DOWN' ? o.direction : null,
    euro: bool(o.euro, DEFAULTS.euro),
    layersView: o.layersView === 'machine' ? 'machine' : 'resource',
    layersEntity: typeof o.layersEntity === 'string' && o.layersEntity !== '' ? o.layersEntity : null,
  }
}

function parseObject(json: string | null): Record<string, unknown> | null {
  if (!json) return null
  try {
    const v: unknown = JSON.parse(json)
    return v && typeof v === 'object' && !Array.isArray(v) ? (v as Record<string, unknown>) : null
  } catch {
    return null
  }
}

/**
 * Relit les réglages mémorisés. Sans réglage récent on reprend l'ancien format, en gardant `schematic` seulement s'il valait
 * vrai (un « faux » ancien n'était que la valeur par défaut) ; le sens du diagramme n'était pas mémorisé.
 */
export function parseStored(current: string | null, legacy: string | null): Stored {
  const now = parseObject(current)
  if (now) return sanitize(now)
  const old = parseObject(legacy)
  if (old) return sanitize({ ...old, schematic: old.schematic === true ? true : null, direction: null, layersView: undefined, layersEntity: undefined })
  return DEFAULTS
}

/** Vue schématique effective : le choix de la personne, sinon schématique en mode téléphone. */
export const resolveSchematic = (stored: boolean | null, compact: boolean): boolean => stored ?? compact

/** Sens effectif : le choix de la personne, sinon vertical (haut vers bas) sur un téléphone tenu droit, horizontal sinon. */
export const resolveDirection = (stored: Direction | null, upright: boolean): Direction => stored ?? (upright ? 'DOWN' : 'RIGHT')

/** Ce dont le stockage a besoin (localStorage ou, dans les tests, un dictionnaire). */
export type KeyValue = Pick<Storage, 'getItem' | 'setItem'>

/**
 * Filtres mémorisés pour le projet `scope` (null = projet par défaut). Les préférences d'affichage (sens, animation, euros...) sont
 * communes à tous les projets ; les éléments masqués (machines, ressources) sont propres à chaque projet : leurs codes n'ont rien à voir.
 */
export function loadScoped(kv: KeyValue, scope: string | null): Stored {
  const base = parseStored(kv.getItem(KEY), kv.getItem(LEGACY_KEY))
  if (!scope) return base
  const own = parseStored(kv.getItem(`${KEY}:${scope}`), null)
  return { ...base, hiddenEntities: own.hiddenEntities, hiddenResources: own.hiddenResources }
}

export function saveScoped(kv: KeyValue, scope: string | null, stored: Stored): void {
  if (!scope) {
    kv.setItem(KEY, JSON.stringify(stored))
    return
  }
  // Autre projet : les préférences vont dans la clé commune (en gardant les éléments masqués du projet par défaut), les éléments masqués dans la clé du projet.
  const common = parseStored(kv.getItem(KEY), kv.getItem(LEGACY_KEY))
  kv.setItem(KEY, JSON.stringify({ ...stored, hiddenEntities: common.hiddenEntities, hiddenResources: common.hiddenResources }))
  kv.setItem(`${KEY}:${scope}`, JSON.stringify({ hiddenEntities: stored.hiddenEntities, hiddenResources: stored.hiddenResources }))
}
