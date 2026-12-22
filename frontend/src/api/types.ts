/**
 * Formats de réponse de l'API (voir /docs). Seuls les champs utilisés par l'interface sont décrits.
 *
 * Noms traduits : partout où l'API renvoie un `name`, elle renvoie aussi `names` ({en, fr, it} fournis par le fichier d'usine, ou null).
 * Les requêtes (api/queries.ts) passent par `useLocalizer()` : dans les écrans, `name` est déjà celui de la langue courante.
 */
import type { NameMap } from '../i18n/core'

export type { NameMap }

/** Frontière de l'usine : 'in' = extérieur d'où l'on reçoit, 'out' = extérieur où l'on envoie ; absent = zone intérieure. */
export type ZoneBoundary = 'in' | 'out'
/** Comment l'équipement de destination utilise un flux (son Input) : consommé, en transit, ou stocké. */
export type FlowUsage = 'consumption' | 'transit' | 'storage'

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
  /** Rang du groupe (catégorie) dans l'ordre d'affichage choisi (voir PUT /order). */
  group_position?: number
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
    /** La dernière heure terminée de l'horloge a au moins une mesure réelle : les données arrivent. */
    fresh?: boolean
    /** Au moins une mesure simulée en base (démo) : l'écran le dit (absent d'une ancienne API). */
    simulated?: boolean
  } | null
  /** État de la simulation en continu (absent d'une ancienne API). */
  live?: LiveInfo
  /** Édition depuis l'interface : possible quand l'API connaît le fichier d'usine (il faut aussi la permission config.edit). */
  editing?: { enabled: boolean }
}

/** Bloc `live` de GET /site : la base reçoit une heure de plus à chaque heure pleine tant que le serveur tourne. */
export interface LiveInfo {
  /** Le simulateur est actif sur ce serveur (faux par défaut : il faut --simulate ou FLOWMON_SIMULATION=on). */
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
  icon?: string | null
  children?: TreeNodeDto[]
}

export interface GraphZone { code: string; name: string; names?: NameMap; parent_code: string | null; boundary?: ZoneBoundary | null }

/**
 * `measured` : niveau relevé par un capteur de niveau (citerne, silo...). `estimated` : niveau DÉDUIT (stock livré sans capteur : dernier relevé de
 * jauge + livraisons - sorties), affiché avec « ≈ ». Ni l'un ni l'autre = niveau calculé (entrées - sorties). `source` : sensor | deduced | computed ;
 * `since` : instant du relevé de jauge dont part la déduction. Stock sans capteur et sans relevé de jauge : `level` null.
 */
export interface StorageLevel {
  resource: string
  level: number | null
  capacity: number | null
  measured?: boolean
  estimated?: boolean
  source?: 'sensor' | 'deduced' | 'computed'
  since?: string | null
  /** D'où part le niveau estimé : dernier niveau du capteur ou relevé de jauge. */
  base?: 'sensor' | 'gauge' | null
}

export interface GraphNode {
  code: string
  name: string
  names?: NameMap
  zone: string | null
  display?: { icon?: string } | null
  /** Documentation de l'équipement (mini-Markdown). */
  description?: string | null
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
  /** Part (0..1) de la quantité de la période / de l'heure qui vient d'une ESTIMATION (qualité 1) ; absent = 0. Voir NOTES_H.md. */
  estimated_share?: number
  /** Provenance de la valeur de référence : un seul type, « mixed » si plusieurs sur la période, null = flux sans source déclarée. */
  source_kind?: SourceKind | 'mixed' | null
  /** La valeur (ou au moins une heure de la journée) a été générée par la simulation (démo) ; absent = faux. */
  simulated?: boolean
}

export interface GraphResponse {
  /** Heure affichée (ISO) ; null tant que le projet n'a reçu aucune mesure. En mode journée : minuit de la journée affichée. */
  at: string | null
  /** `hour` : les valeurs d'une heure ; `day` : le cumul des heures mesurées de la journée. */
  span?: 'hour' | 'day'
  /** Mode journée : fin (exclue) des heures cumulées ; avant minuit tant que la journée est en cours. */
  to?: string
  /** Mode journée : nombre d'heures mesurées dans la journée. */
  hours?: number
  timezone: string
  currency: string
  level: string
  resources: Resource[]
  zones: GraphZone[]
  nodes: GraphNode[]
  edges: GraphEdge[]
}

export interface SeriesPoint { t: string; v: number | null; hours: number }
/** Point d'une source : `estimated` = heures estimées de la case (pour un compteur : moyenne d'un silence entre deux lectures). */
export interface SourcePoint extends SeriesPoint { estimated?: number }
/** Point de référence : `source` = la source utilisée par l'application ; null = valeur enregistrée directement ou corrigée. */
export interface ReferencePoint extends SourcePoint { source?: string | null }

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
  /** Comment la destination utilise ce flux. */
  usage: FlowUsage
  points: SeriesPoint[]
  /** Part (0..1) de la quantité estimée sur la période demandée ; absent = 0. */
  estimated_share?: number
}

export interface SeriesResponse {
  meta: { from: string; to: string; granularity: string; agg: string; value?: 'quantity' | 'cost'; currency?: string }
  series: SeriesFlow[]
}

export interface BalanceLine { resource: string; unit: string; color: string; total: number; hours: number }

export interface BalanceResponse {
  entity: { code: string; name: string; names?: NameMap }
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
  usage: FlowUsage
  /** Consommation max par heure ou capacité de stock, dans l'unité de la ressource. */
  max_quantity: number | null
  total: number
  /** Nombre d'heures mesurées dans la période. */
  hours: number
  /** Valeur en euros au tarif du scénario (seulement les ressources valorisées) ; négative = revenu ; null = sans tarif. */
  cost: number | null
  unit_price_avg: number | null
  uncosted_hours: number | null
  /** Part (0..1) de `total` estimée ; absent = 0. */
  estimated_share?: number
}

/** GET /entities/{code} (champs utilisés). `nominal_ratio` : unités de sortie par unité d'entrée, déclaré dans la configuration. */
export interface EntityDetail {
  code: string
  conversions: { input_resource: string; output_resource: string; nominal_ratio: number | null; note?: string | null }[]
}

export interface EntityFlowsResponse {
  entity: { code: string; name: string; names?: NameMap }
  period: { from: string; to: string }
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

export interface ZoneItem { code: string; name: ConfigName; parent?: string | null; boundary?: ZoneBoundary | null; description?: string | null }

export interface EntityItem {
  code: string
  name: ConfigName
  zone?: string | null
  description?: string | null
  display?: { icon?: string | null } | null
}

export interface FlowItem { code: string; from: string; to: string; resource: string; loss: boolean; usage: FlowUsage; max: number | null; low_pct?: number | null }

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
/* ------------------------------------------------------------------ écran Facture (GET /costs/bill) */

export interface CostBillRow { t: string | null; resource: string; quantity: number | null; cost: number | null; uncosted_hours: number; /** Part (0..1) du MONTANT (valeur absolue) calculée sur des quantités estimées ; absent = 0. */ estimated_share?: number }
export interface CostBillResponse {
  /** `estimated_share` : part (0..1) du montant total de la facture calculée sur des quantités estimées. */
  meta: { from: string; to: string; currency: string; net_total: number; estimated_share?: number }
  rows: CostBillRow[]
}

// ----------------------------------------------------------------------------- stocks livrés : pleins à chiffrer, cohérence niveau / débit
export type RefillStatus = 'pending' | 'priced' | 'dismissed'

/** `refill` : remplissage détecté par le capteur de niveau ; `delivery` : livraison saisie à la main (les deux séries d'identifiants sont distinctes). */
export type RefillKind = 'refill' | 'delivery'

/** Un remplissage détecté (le niveau a monté) ou une livraison saisie ; `unit_price` en devise du site par unité de la ressource. */
export interface Refill {
  id: number
  kind: RefillKind
  /** Nom de la personne qui a saisi la livraison (null pour un plein détecté ou simulé). */
  entered_by?: string | null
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
  priced_by: number | string | null
  /** Plein produit par le simulateur (prix d'historique fictif compris). */
  simulated: boolean
}

export interface RefillsResponse { meta: { currency: string; pending: number }; rows: Refill[] }

export type ConsistencyStatus = 'ok' | 'warning' | 'alert' | 'unknown'

/** Un relevé de jauge et ce que la déduction annonçait juste avant : `difference` = déduit - lu (positif = le stock est plus bas que prévu). */
export interface GaugeCheck { t: string; level: number; deduced: number | null; difference: number | null; flow_out: number; delivered: number; difference_pct: number | null }

export interface ConsistencyResponse {
  meta: { from: string; to: string; entity: string; resource?: string; unit?: string; mode?: StockMode }
  available: boolean
  /** `sensor` : niveau relevé contre sortie mesurée ; `gauge` : niveau déduit contre relevés de jauge. */
  mode?: 'sensor' | 'gauge'
  gauges?: GaugeCheck[]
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

/** Comment le niveau d'un stock est connu : `sensor` = capteur de niveau, `deduced` = déduit (livré sans capteur), null = stock rempli par un équipement. */
export type StockMode = 'sensor' | 'deduced' | null

/** Un stock de l'usine (liste des formulaires de saisie) : GET /storage/stocks. */
export type SensorLevelState = 'never' | 'silent' | 'ok'

export interface StockInfo {
  entity: string
  entity_name: string
  entity_names?: NameMap
  resource: string
  unit: string
  capacity: number | null
  mode: StockMode
  /** Une livraison peut y être saisie (entrée depuis l'extérieur de l'usine). */
  delivered: boolean
  sensor: { code: string; model: string | null } | null
  /** État du capteur de niveau (stock à capteur) : jamais reçu, muet depuis plus de 3 h, ou en service. */
  sensor_state: SensorLevelState | null
}

/** GET /storage/{code}/state : comment le niveau est connu, dernier relevé de jauge, dernière livraison. */
export interface StockState {
  entity: string
  resource: string
  unit: string | null
  capacity: number | null
  mode: StockMode
  delivered: boolean
  sensor: { code: string; model: string | null; protocol: string; status: string } | null
  last_gauge: { t: string; level: number } | null
  last_delivery: { t: string; quantity: number; kind: RefillKind } | null
  sensor_state: SensorLevelState | null
}

/** Un relevé de jauge saisi (ou simulé). */
export interface GaugeRow {
  id: number
  entity: string
  entity_name: string
  resource: string
  unit: string
  t: string
  level: number
  simulated: boolean
  entered_by: string | null
}

/** Un projet = une usine. Le projet par défaut est celui d'avant les projets (le fichier d'usine du serveur). */
export interface Project { code: string; name: string; is_default: boolean }

export interface ProjectCreateBody {
  name: string
  /** Projet dont on reprend des éléments ; absent = projet vide. */
  copy_from?: string
  copy_resources?: boolean
  copy_machines?: boolean
  /** Fuseau IANA et devise (3 lettres) de la nouvelle usine ; absents : ceux du projet source, sinon du projet par défaut (décidé par le serveur). */
  timezone?: string
  currency?: string
}

/** Documentation : une page a une langue source et au plus une version par langue (en / fr / it). */
export type DocLang = 'en' | 'fr' | 'it'

export interface DocRow {
  id: number
  title: string
  /** Langue de la version dont `title` est tiré (la langue demandée si elle existe, sinon une autre). */
  lang: DocLang
  source_lang: DocLang
  /** Liste : langues disponibles. Recherche : absent. */
  langs?: DocLang[]
  /** Liste : place dans l'arborescence (page parente ; null = racine). Recherche : absents. */
  parent_id?: number | null
  position?: number
  /** Nom stable d'une page livrée avec l'application (sinon null). */
  slug?: string | null
  /** Code de l'équipement dont la page est la fiche (sinon null). */
  entity_code?: string | null
  updated_at: string
  /** Recherche seulement : extrait en texte brut et positions [début, fin[ des mots trouvés. */
  snippet?: { text: string; marks: [number, number][] }
}

/** Fiche (description) d'un équipement : `page` nul tant que personne n'a écrit de description. `lang` = version montrée (langue source si `fallback`). */
export interface EquipmentDoc {
  code: string
  page: null | { id: number; title: string; body: string; lang: DocLang; rev: number; origin: 'manual' | 'auto'; source_lang: DocLang; fallback: boolean }
}

export interface DocImage {
  id: number
  name: string
  url: string
}

export interface DocVersionInfo {
  lang: DocLang
  title: string
  origin: 'manual' | 'auto'
  rev: number
  /** Traduction écrite avant la dernière modification de la version source. */
  stale: boolean
  updated_at: string
  updated_by: string | null
}

export interface DocPage {
  id: number
  source_lang: DocLang
  source_rev: number
  parent_id: number | null
  slug: string | null
  /** Code de l'équipement dont la page est la fiche (sinon null). */
  entity_code: string | null
  /** Pages au-dessus de celle-ci (racine d'abord) et sous-pages dans l'ordre, titres dans la langue demandée si elle existe. */
  breadcrumb: { id: number; title: string }[]
  children: { id: number; title: string }[]
  created_at: string
  updated_at: string
  versions: DocVersionInfo[]
  /** Version affichée : la langue demandée, sinon la langue source (`fallback` vrai). */
  shown: DocVersionInfo & { body: string; fallback: boolean }
}

// ----------------------------------------------------------------------------- prix (/pricing/*)
export type PriceRhythm = 'fixed' | 'schedule' | 'market' | 'period' | 'delivery'
/** Rythmes qu'on peut créer dans l'application (« delivery » est dérivé des pleins détectés). */
export type WritableRhythm = Exclude<PriceRhythm, 'delivery'>
export type PriceOrigin = 'file' | 'app' | 'delivery'
export type PriceStatus = 'estimated' | 'confirmed'
export type PriceWarning = 'no_current_version' | 'no_price_now' | 'series_stale' | 'estimated' | 'ends'

/** Plage d'une grille horaire : jours ISO 1 (lundi) à 7, heures [début, fin[. */
export interface PricePeriod { name: string; days: number[]; hours: [number, number]; unit_price: number }

export interface PriceVersion {
  id: number
  code: string
  rhythm: PriceRhythm
  origin: PriceOrigin
  status: PriceStatus
  label: string | null
  description: string | null
  valid_from: string
  valid_to: string | null
  editable: boolean
  current: boolean
  future: boolean
  periods: PricePeriod[]
  unit_price: number | null
  series: { code: string; name: string } | null
  multiplier: number | null
  adder: number | null
  created_by: string | null
  updated_at: string | null
}

export interface PriceLine {
  resource: string
  entity: string | null
  flow: string | null
  is_revenue: boolean
  derived: boolean
  rhythm: PriceRhythm
  now: { unit_price: number; period_name: string | null; price_at: string } | null
  range: { min: number; max: number } | null
  current_version: number | null
  origin: PriceOrigin | null
  status: PriceStatus | null
  next: { at: string; reason: 'new_version' | 'ends' | 'next_period'; unit_price: number | null } | null
  warnings: PriceWarning[]
  versions_total: number
  versions: PriceVersion[]
  entity_name?: string | null
  entity_names: Record<string, string> | null
  flow_names: Record<string, string> | null
}

export interface DeliverableStock { entity: string; entity_name: string; pending: number }

export interface PricedResource {
  code: string
  name: string
  unit: string
  category: string
  color: string
  icon: string
  valuation: string | null
  names?: Record<string, string>
  lines: PriceLine[]
  priced: boolean
  deliverable: DeliverableStock[]
}

export interface PricingOverview { meta: { currency: string; now: string }; resources: PricedResource[] }

export interface PriceScopeEntity { code: string; name: string }
export interface PriceScopeFlow { code: string; from_entity: string; from_name: string; to_entity: string; to_name: string }

export interface PriceSeries {
  code: string
  name: string
  resource: string
  description: string | null
  origin: 'file' | 'app'
  points: number
  first_at: string | null
  last_at: string | null
  used_by: number
  last_price: number | null
  last_origin: string | null
  stale: boolean
}

export interface PricingResource {
  meta: { currency: string; now: string }
  resource: Omit<PricedResource, 'lines' | 'priced' | 'deliverable'>
  lines: PriceLine[]
  scope: { entities: PriceScopeEntity[]; flows: PriceScopeFlow[] }
  deliverable: DeliverableStock[]
  series: PriceSeries[]
}

export interface PriceCurveRow { day: string; avg: number | null; min: number | null; max: number | null; priced_hours: number; hours: number }
export interface PriceCurveResponse { meta: { from: string; to: string; currency: string }; rows: PriceCurveRow[] }
export interface SeriesValueRow { day: string; avg: number; min: number; max: number; hours: number; manual: boolean }
export interface SeriesValuesResponse { meta: { from: string; to: string; currency: string }; rows: SeriesValueRow[] }

/** Corps d'une version de prix (création ; la modification n'envoie pas resource / entity / flow / is_revenue). */
export interface PriceVersionBody {
  rhythm: WritableRhythm
  valid_from: string
  valid_to?: string | null
  status: PriceStatus
  label?: string | null
  description?: string | null
  unit_price?: number
  periods?: PricePeriod[]
  series?: string
  multiplier?: number
  adder?: number
}
export interface PriceVersionCreate extends PriceVersionBody { resource: string; entity?: string | null; flow?: string | null; is_revenue: boolean }

/* ------------------------------------------------------------------ sources de valeur d'un flux (capteurs, estimations, relevés manuels) : NOTES_H.md */
export type SourceKind = 'sensor' | 'estimate' | 'manual'
/** Nature des lectures d'un capteur : `index` = compteur cumulé (défaut), `rate` = débit ou puissance instantanés. */
export type SensorNature = 'index' | 'rate'
export type SourceMethod = 'fixed_rate' | 'flow_ratio' | 'nominal_power' | 'hourly_profile' | 'stock_balance'
export type SourceStatus = 'planned' | 'active' | 'faulty' | 'retired'
/** État CALCULÉ : ok = fournit des valeurs ; silent = actif mais sans valeur récente ; never = actif mais n'a encore jamais fourni de valeur ;
 * les autres = son statut. Qu'une autre source la remplace ou non : `FlowSource.relayed`. */
export type SourceState = 'ok' | 'silent' | 'never' | 'planned' | 'faulty' | 'retired'

export interface SourceStats {
  /** Heures avec une valeur de cette source dans la période. */
  hours: number
  total: number
  /** Heures où cette source EST la valeur de référence. */
  reference_hours: number
  /** Écart moyen à la référence sur les heures communes : (source - référence) / référence ; null si rien à comparer ou si c'est la référence elle-même. */
  gap_pct: number | null
  last_ts: string | null
}

export interface FlowSource {
  code: string
  kind: SourceKind
  name: string | null
  names?: NameMap
  method: SourceMethod | null
  /** Paramètres de la méthode (voir NOTES_H.md §4) ; pour un capteur : null. */
  params: Record<string, unknown>
  priority: number
  status: SourceStatus
  state: SourceState
  /** Une autre source la remplace (bascule en cours à la fin de la période) ; absent d'une ancienne API = inconnu. */
  relayed?: boolean
  valid_from: string | null
  valid_to: string | null
  stale_after_hours: number
  /** Écart toléré (%) avant une alerte de dérive : null = défaut (15 %), 0 = contrôle désactivé, sinon 1..100. */
  drift_tolerance_pct?: number | null
  origin: 'file' | 'app'
  /** Matériel (kind = sensor). `protocol` et `connection` font partie du contrat mais ne sont ni affichés ni saisis (NOTES_O §5.5). */
  sensor: {
    code: string; model: string | null; protocol: string; status: string; connection: Record<string, unknown>
    /** Ce que le capteur envoie : un index cumulé de compteur ou une valeur instantanée (débit, puissance). Absent = index. */
    nature?: SensorNature
    /** Multiplicateur appliqué aux lectures (> 0). Absent = 1. */
    factor?: number
    /** Valeur à laquelle un compteur d'index repart de zéro ; null = aucune. */
    rollover?: number | null
    /** Écart maximal (minutes) entre deux lectures ; au-delà, l'heure reste sans valeur. Absent = 15. */
    max_gap_minutes?: number
  } | null
  stats: SourceStats
}

export interface SourceEvent {
  id: number
  flow_code: string
  flow_name: string | null
  source_code: string
  source_name: string | null
  kind: 'fallback' | 'drift'
  started_at: string
  /** null = en cours. */
  ended_at: string | null
  hours: number
  fallback_to: string | null
  /** Dérive : code de la source de comparaison (null pour une bascule). */
  against?: string | null
  /** Dérive : écart signé en % (source de l'événement - source de comparaison) ; null pour une bascule. */
  gap_pct?: number | null
  /** Dérive : tolérance appliquée (%) ; null pour une bascule. */
  tolerance_pct?: number | null
}

export interface FlowSourcesResponse {
  flow: { code: string; name: string | null; names?: NameMap; resource: string; unit: string; from_entity: string; to_entity: string }
  period: { from: string; to: string }
  /** Source de la dernière heure de la période (null = aucune valeur). */
  current_reference: string | null
  /** Parts (0..1) de la quantité de référence par type de source sur la période. */
  reference_shares: { sensor: number; estimate: number; manual: number }
  sources: FlowSource[]
  events: SourceEvent[]
}

export interface SourceSeries { code: string; points: SourcePoint[] }
export interface FlowSourcesSeriesResponse {
  flow: { code: string; unit: string }
  period: { from: string; to: string }
  granularity: 'hour' | 'day'
  reference: ReferencePoint[]
  sources: SourceSeries[]
}

export interface SourceReading { id: number; ts: string; index_value: number }

/** Corps de POST /flows/{code}/sources et de PUT /sources/{code} (champs absents = inchangés pour PUT). */
export interface SourceInput {
  code?: string
  kind: SourceKind
  name?: string | null
  /** Traductions du nom ; l'interface envoie `null` (un seul nom, en texte simple). */
  names?: NameMap | null
  method?: SourceMethod | null
  params?: Record<string, unknown>
  priority?: number
  status?: SourceStatus
  valid_from?: string | null
  valid_to?: string | null
  stale_after_hours?: number
  /** Écart toléré (%) : absent = inchangé (PUT) / défaut ; null = défaut (15 %) ; 0 = contrôle désactivé ; sinon 1..100. */
  drift_tolerance_pct?: number | null
  /** `protocol` : exigé par l'API à la création seulement (le formulaire envoie la valeur neutre « other »), absent = inchangé à la modification. */
  sensor?: {
    code?: string; model?: string | null; protocol?: string; status?: string; connection?: Record<string, unknown>
    nature?: SensorNature; factor?: number; rollover?: number | null; max_gap_minutes?: number
  } | null
}

export interface CoverageResponse {
  period: { from: string; to: string }
  /** Parts (0..1) de la quantité de référence : mesurée (capteur / manuel direct) et estimée. Flux sans source déclarée : comptés « mesurés » sauf qualité 1. */
  measured_share: number
  estimated_share: number
  by_resource: { resource: string; name: string; measured_share: number; estimated_share: number }[]
}

/* ------------------------------------------------------------------ page « Flux » (GET /flows/overview, PATCH /flows/{code}) : NOTES_H.md §11.2 */
export interface FlowOverview {
  code: string
  resource: string
  from: string
  to: string
  from_name: string | null
  to_name: string | null
  /** Traductions des noms (même principe que `names` ailleurs : `names[lang] ?? name`). */
  from_names?: NameMap | null
  to_names?: NameMap | null
  loss: boolean
  usage: FlowUsage
  max: number | null
  /** Seuil de stock bas (% de la capacité) d'une entrée de stockage ; null / absent = seuil par défaut de la règle « stock bas ». */
  low_pct?: number | null
  description: string | null
  descriptions?: NameMap | null
  mode: 'measured' | 'computed'
  unit: string
  /** Sources non retirées / sources actives. */
  sources_count: number
  active_sources_count: number
  /** Type de la source de référence de la dernière heure ; null = flux sans source (ou sans valeur). */
  reference_kind: SourceKind | null
  reference_source: string | null
  /** Nom de la source de référence (traductions dans `reference_names`) ; null = flux sans source ou sans valeur. */
  reference_name?: string | null
  reference_names?: NameMap | null
  /** Premier capteur en service qui ne parle pas : jamais reçu, ou muet depuis `hours` heures (null = durée inconnue). null / absent = rien à signaler. */
  sensor_issue?: { state: 'never' | 'silent'; hours: number | null } | null
  /** La valeur de référence vient d'un capteur au protocole « simulated » (démo) : badge « Simulé » (absent d'une ancienne API = faux). */
  simulated?: boolean
  /** Part (0..1) de la quantité des 7 derniers jours de qualité estimée ; absent de données = 0. */
  estimated_share: number
  /** Événements en cours. */
  open_events: { fallback: number; drift: number }
  /** Au moins une mesure en base pour ce flux. */
  has_data: boolean
}

/** GET /storage/{code}/level : niveau d'un stock dans le temps (une ligne par période ; `level` = niveau en fin de période). */
export interface StockLevelRow {
  t: string
  resource: string
  level: number | null
  level_min: number | null
  level_max: number | null
  net_change: number | null
  capacity: number | null
  estimated: boolean
  /** Niveau estimé : instant de la dernière lecture (ou du relevé de jauge) d'où il part. */
  since?: string | null
}
export interface StockLevelResponse { meta: { mode: string; estimated: boolean; resource: string; note: string }; rows: StockLevelRow[] }
