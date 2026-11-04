/**
 * Formats de réponse de l'API (voir /docs). Seuls les champs utilisés par l'interface sont décrits.
 *
 * Noms traduits : partout où l'API renvoie un `name`, elle renvoie aussi `names` ({en, fr, it} fournis par le fichier d'usine, ou null).
 * Les requêtes (api/queries.ts) passent par `useLocalizer()` : dans les écrans, `name` est déjà celui de la langue courante.
 */
import type { NameMap } from '../i18n/core'

export type { NameMap }

export type EntityKind = 'source' | 'machine' | 'distribution' | 'storage' | 'sink'

export interface Resource {
  code: string
  name: string
  names?: NameMap
  unit: string
  category: string
  color: string
  description?: string | null
  /** Pictogramme choisi dans la configuration (sinon déduit de la catégorie). */
  icon?: string | null
  /** 'tariff' = valeur en euros affichée au tarif en vigueur ; absent = pas d'euros. */
  valuation?: string | null
}

export interface SiteInfo {
  code: string
  name: string
  names?: NameMap
  timezone: string
  currency: string
  counts: { entities: number; flows: number; zones: number; resources: number }
  measurements: {
    first: string | null
    last: string | null
    end_exclusive: string | null
    rows: number
    current_hour: string | null
  } | null
  /** État de la simulation en continu (absent d'une ancienne API). */
  live?: LiveInfo
  /** Édition depuis l'interface : possible quand l'API connaît le fichier d'usine (il faut aussi la permission config.edit). */
  editing?: { enabled: boolean }
}

/** Bloc `live` de GET /site : la base reçoit une heure de plus à chaque heure pleine tant que le serveur tourne. */
export interface LiveInfo {
  /** Le simulateur est actif sur ce serveur (faux avec --no-live ou FLOWMON_LIVE=off). */
  enabled: boolean
  /** 'simulated' aujourd'hui ; plus tard 'sensor' (vrais capteurs). */
  mode: 'simulated' | 'sensor'
  /** Début de la dernière heure en base, ISO en heure locale de l'usine ; null si aucune mesure simulée. */
  last_generated_hour: string | null
  /** Prochaine échéance (heure pleine + marge) où une nouvelle heure sera écrite, ISO local ; null si le simulateur est coupé. */
  next_hour_at: string | null
  /** Heures terminées mais pas encore en base (0 = à jour) ; null si aucune mesure simulée. */
  lag_hours: number | null
}

export interface TreeNodeDto {
  type: 'site' | 'zone' | 'entity'
  code: string
  name: string
  names?: NameMap
  kind?: EntityKind
  entity_type?: string
  icon?: string | null
  children?: TreeNodeDto[]
}

export interface GraphZone { code: string; name: string; names?: NameMap; parent_code: string | null }

/** `measured` : niveau relevé par un capteur de niveau (citerne) ; faux = niveau calculé (entrées - sorties). */
export interface StorageLevel { resource: string; level: number | null; capacity: number | null; measured?: boolean }

export interface GraphNode {
  code: string
  name: string
  names?: NameMap
  kind: EntityKind
  type: string
  zone: string | null
  attributes: Record<string, unknown>
  display?: { icon?: string } | null
  storage: StorageLevel[] | null
}

export interface GraphEdge {
  code: string
  name: string | null
  names?: NameMap
  /** Description du flux dans le fichier d'usine (traduite par `descriptions`). */
  description?: string | null
  descriptions?: NameMap
  from_entity: string
  to_entity: string
  resource: string
  unit: string
  color: string
  is_loss: boolean
  mode: 'measured' | 'computed' | string
  quantity: number | null
  quality: number
  /** Valeur en euros de l'heure (seulement pour les ressources valorisées) ; négative = revenu (injection). */
  cost?: number | null
  unit_price?: number | null
  /** Plage tarifaire de l'heure : HP, HC, spot... */
  price_period?: string | null
  /**
   * Plus-value de l'heure d'un flux qui sort d'une source, par rapport à un achat au réseau : revenu de l'injection,
   * ou achat évité (autoconsommation solaire). Null hors des sources et des ressources valorisées.
   */
  gain?: number | null
}

export interface GraphResponse {
  at: string
  timezone: string
  currency: string
  level: string
  resources: Resource[]
  zones: GraphZone[]
  nodes: GraphNode[]
  edges: GraphEdge[]
}

export interface SeriesPoint { t: string; v: number | null; hours: number }

export interface SeriesFlow {
  flow_code: string
  flow_name: string | null
  flow_names?: NameMap
  from_entity: string
  to_entity: string
  resource: string
  unit: string
  color: string
  is_loss: boolean
  points: SeriesPoint[]
}

export interface SeriesResponse {
  meta: { from: string; to: string; granularity: string; agg: string }
  series: SeriesFlow[]
}

export interface BalanceLine { resource: string; unit: string; color: string; total: number; hours: number }

export interface BalanceResponse {
  entity: { code: string; name: string; names?: NameMap; kind: EntityKind }
  period: { from: string; to: string }
  hours: number
  inputs: BalanceLine[]
  outputs: BalanceLine[]
  losses: BalanceLine[]
  by_resource: { resource: string; unit: string; in: number; out_useful: number; loss: number; absorbed: number | null }[]
}

export interface BillResponse {
  meta: { from: string; to: string; currency: string; net_total: number }
  rows: { resource: string; quantity: number | null; cost: number | null; uncosted_hours: number }[]
}

/** Une ligne de GET /entities/{code}/flows : un flux qui touche la machine, totalisé sur la période. */
export interface EntityFlowRow {
  flow_code: string
  /** "in" : le flux arrive dans la machine ; "out" : il en sort (pertes comprises). */
  direction: 'in' | 'out'
  from_entity: string
  from_name: string
  from_names?: NameMap
  to_entity: string
  to_name: string
  to_names?: NameMap
  resource: string
  unit: string
  is_loss: boolean
  total: number
  /** Nombre d'heures mesurées dans la période. */
  hours: number
  /** Valeur en euros au tarif du scénario (seulement les ressources valorisées) ; négative = revenu ; null = sans tarif. */
  cost: number | null
  unit_price_avg: number | null
  uncosted_hours: number | null
}

export interface EntityFlowsResponse {
  entity: { code: string; name: string; names?: NameMap; kind: EntityKind }
  period: { from: string; to: string }
  scenario: string
  hours: number
  rows: EntityFlowRow[]
}

/* ------------------------------------------------------------------ édition de la configuration (fichier d'usine) */

/** Nom tel qu'écrit dans le fichier d'usine : un texte, ou ses traductions {en, fr, it}. */
export type ConfigName = string | Partial<Record<'en' | 'fr' | 'it', string>>

export interface ResourceItem {
  code: string
  name: ConfigName
  unit: string
  category: string
  color: string
  icon?: string | null
  valuation?: string | null
  description?: string | null
}

export interface ZoneItem { code: string; name: ConfigName; parent?: string | null; description?: string | null }

export interface EntityItem {
  code: string
  name: ConfigName
  kind: EntityKind
  type?: string | null
  zone?: string | null
  description?: string | null
  display?: { icon?: string | null } | null
  attributes?: Record<string, string | number | boolean> | null
}

export interface FlowItem { code: string; from: string; to: string; resource: string; loss: boolean }

export interface EditableModel {
  enabled: boolean
  file: string | null
  resources: ResourceItem[]
  zones: ZoneItem[]
  entities: EntityItem[]
  flows: FlowItem[]
}

export interface SaveResult {
  code: string
  file: string
  warnings: string[]
  deactivated: { entities: string[]; flows: string[] }
}
/* ------------------------------------------------------------------ écran Coûts (GET /costs/bill, /costs/compare, /costs/by-entity) */

export interface CostBillRow { t: string | null; resource: string; quantity: number | null; cost: number | null; uncosted_hours: number }
export interface CostBillResponse {
  meta: { from: string; to: string; scenario: string; currency: string; net_total: number }
  rows: CostBillRow[]
}

export interface CostCompareRow { t: string | null; scenario: string; resource: string; quantity: number | null; cost: number | null; uncosted_hours: number }
export interface CostCompareResponse {
  meta: {
    from: string; to: string; currency: string; reference: string | null
    summary: { scenario: string; net_total: number; difference_vs_first: number }[]
  }
  rows: CostCompareRow[]
}

export interface CostEntityRow { entity: string; entity_name: string; entity_names?: NameMap; resource: string; quantity: number | null; cost: number | null }
export interface CostEntityResponse { meta: { from: string; to: string; scenario: string; currency: string }; rows: CostEntityRow[] }


// ----------------------------------------------------------------------------- citerne : pleins à chiffrer, cohérence niveau / débit
export type RefillStatus = 'pending' | 'priced' | 'dismissed'

/** Un remplissage détecté (le niveau a monté) ; `unit_price` en devise du site par unité de la ressource. */
export interface Refill {
  id: number
  entity: string
  entity_name: string
  entity_names?: NameMap
  resource: string
  unit: string
  /** Début de l'heure où le niveau a monté (heure locale de l'usine, ISO). */
  t: string
  quantity: number
  hours: number
  level_before: number | null
  level_after: number | null
  status: RefillStatus
  unit_price: number | null
  total_price: number | null
  priced_at: string | null
  priced_by: number | null
  /** Plein produit par le simulateur (prix d'historique fictif compris). */
  simulated: boolean
}

export interface RefillsResponse { meta: { currency: string; pending: number }; rows: Refill[] }

export type ConsistencyStatus = 'ok' | 'warning' | 'alert' | 'unknown'

export interface ConsistencyResponse {
  meta: { from: string; to: string; entity: string; resource?: string; unit?: string }
  available: boolean
  hours?: number
  /** Baisse du niveau relevé et sortie mesurée par le débitmètre, sur les heures sans remplissage. */
  level_drop?: number
  flow_out?: number
  difference?: number
  difference_pct?: number | null
  status?: ConsistencyStatus
  tolerance_pct?: number
  alert_pct?: number
  days?: { date: string; level_drop: number; flow_out: number; difference: number }[]
}
