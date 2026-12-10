/**
 * Logique PURE de la page « Flux » (NOTES_H.md §11.2) : filtres, tri, résumé d'un flux, corps des requêtes de modification et de création,
 * étapes de la fiche, contrôle des sources. Sans React ni réseau ; testée dans flows.test.ts.
 */
import type { FlowPatchBody } from '../../api/flows'
import type { FlowItem, FlowOverview, FlowSource, FlowUsage, SourceEvent } from '../../api/types'
import { translate } from '../../i18n/core'
import { fmtNumber, fmtPercent, prettyUnit } from '../../lib/format'
import { parseQuantity } from '../edit/codes'
import { effectiveTolerance, parseTolerance } from '../sources/model'

// ----------------------------------------------------------------------------- libellés d'un flux
/** « De → Vers » : noms résolus par le serveur, à défaut les codes des équipements. */
export const fromName = (f: Pick<FlowOverview, 'from' | 'from_name'>): string => f.from_name || f.from
export const toName = (f: Pick<FlowOverview, 'to' | 'to_name'>): string => f.to_name || f.to
export const pathLabel = (f: Pick<FlowOverview, 'from' | 'from_name' | 'to' | 'to_name'>): string => `${fromName(f)} → ${toName(f)}`

/**
 * Ce que la destination fait du flux, en une ligne : « Consommation · max 40 kWh / heure », « Transit », « Stockage · capacité 8 000 kg »,
 * « Perte ». Un plafond n'est écrit que s'il existe (jamais « max 0 »).
 */
export function usageSummary(f: Pick<FlowOverview, 'loss' | 'usage' | 'max' | 'unit'> & { low_pct?: number | null }): string {
  if (f.loss) return translate('edit.lossCheck')
  const label = translate(f.usage === 'transit' ? 'edit.usage.transit' : f.usage === 'storage' ? 'edit.usage.storage' : 'edit.usage.consumption')
  if (f.usage === 'transit') return label
  const capacity = f.max === null || !(f.max > 0) ? label : `${label} · ${translate(f.usage === 'storage' ? 'edit.maxIs.storage' : 'edit.maxIs.consumption', { value: `${fmtNumber(f.max)} ${prettyUnit(f.unit)}` })}`
  // Seuil de stock bas : seulement pour un stock qui en a un (jamais « seuil 0 % » : un seuil absent n'est pas écrit).
  return f.usage === 'storage' && isLowPct(f.low_pct) ? `${capacity} · ${translate('flows.lowPct.summary', { value: fmtPercent(f.low_pct / 100) })}` : capacity
}

/** Seuil de stock bas valide : un pourcentage de la capacité, de 0 (exclu) à 100. */
export const isLowPct = (v: number | null | undefined): v is number => typeof v === 'number' && Number.isFinite(v) && v > 0 && v <= 100

export const alertCount = (f: Pick<FlowOverview, 'open_events'>): number => (f.open_events?.fallback ?? 0) + (f.open_events?.drift ?? 0)
export const isAlerting = (f: Pick<FlowOverview, 'open_events'>): boolean => alertCount(f) > 0

/**
 * « Sans source » : un flux mesuré directement, sans aucune source déclarée. Un flux non mesurable (`computed` : perte, livraison) n'en a jamais (le fichier d'usine
 * l'interdit) : il ne doit pas encombrer ce filtre, qui sert à repérer ce qu'il reste à configurer.
 */
export const isWithoutSource = (f: Pick<FlowOverview, 'mode' | 'sources_count'>): boolean => f.mode !== 'computed' && f.sources_count === 0

// ----------------------------------------------------------------------------- origine de la valeur
/**
 * - `computed` : non mesurable, valeur de démo écrite par le simulateur (aucune source possible ; pas de calcul de bilan dans l'application) ;
 * - `none` : aucune source, les valeurs sont enregistrées directement (ou il n'y en a aucune : `empty`) ;
 * - `waiting` : des sources existent mais aucune ne fournit de valeur pour l'instant ;
 * - `value` : une source de référence fournit la valeur (la pastille dit laquelle).
 */
export type OriginState = 'computed' | 'none' | 'waiting' | 'value'
export function originState(f: Pick<FlowOverview, 'mode' | 'sources_count' | 'reference_kind'>): OriginState {
  if (f.mode === 'computed') return 'computed'
  if (f.sources_count === 0) return 'none'
  return f.reference_kind ? 'value' : 'waiting'
}

/** Phrase sur le capteur qui ne parle pas : « Capteur jamais reçu », « Capteur muet depuis 3 h », « Capteur muet » (durée inconnue) ; null = rien à dire. */
export function sensorIssueText(issue: FlowOverview['sensor_issue']): string | null {
  if (!issue) return null
  if (issue.state === 'never') return translate('flows.origin.sensor.never')
  return issue.hours ? translate('flows.origin.sensor.silentFor', { d: hoursLabel(issue.hours) }) : translate('flows.origin.sensor.silent')
}
/** Même phrase commençant par une minuscule, pour la suivre dans une pastille : « Aucune valeur · capteur jamais reçu ». */
export const sensorIssueInline = (issue: FlowOverview['sensor_issue']): string | null => {
  const text = sensorIssueText(issue)
  return text ? text.charAt(0).toLowerCase() + text.slice(1) : null
}

/** « 5 h », « 2 j 4 h », « 3 j » (mêmes textes que la durée des alertes). */
export function hoursLabel(hours: number): string {
  if (hours < 24) return translate('alerts.dur.h', { h: hours })
  const d = Math.floor(hours / 24), h = hours % 24
  return h === 0 ? translate('alerts.dur.d', { d }) : translate('alerts.dur.dh', { d, h })
}

type OriginFields = Pick<FlowOverview, 'mode' | 'sources_count' | 'reference_kind' | 'has_data'> & Partial<Pick<FlowOverview, 'sensor_issue'>>

/** « Sans valeur » : des sources mais aucune valeur (`waiting`), ou ni source ni mesure. */
export const hasNoValue = (f: OriginFields): boolean => {
  const state = originState(f)
  return state === 'waiting' || (state === 'none' && !f.has_data)
}
/** Un capteur en service qui ne parle pas (jamais reçu ou muet). */
export const hasSensorIssue = (f: Pick<FlowOverview, 'sensor_issue'>): boolean => !!f.sensor_issue
/** La valeur vient d'une estimation. */
export const isEstimated = (f: OriginFields): boolean => originState(f) === 'value' && f.reference_kind === 'estimate'

/**
 * Rang de tri de l'origine : ce qui est à traiter d'abord. Sans valeur, capteur muet, capteur jamais reçu (une autre source donne la valeur),
 * puis estimation, relevé manuel, capteur en ordre, calculée, flux sans source (valeurs enregistrées directement).
 */
export function originRank(f: OriginFields): number {
  if (hasNoValue(f)) return originState(f) === 'waiting' ? 0 : 1
  if (f.sensor_issue && originState(f) !== 'computed' && originState(f) !== 'none') return f.sensor_issue.state === 'silent' ? 2 : 3
  switch (originState(f)) {
    case 'value': return f.reference_kind === 'estimate' ? 4 : f.reference_kind === 'manual' ? 5 : 6
    case 'computed': return 7
    default: return 8
  }
}

// ----------------------------------------------------------------------------- filtres
export interface FlowFilters {
  /** Code de ressource ; '' = toutes. */
  resource: string
  text: string
  noSource: boolean
  alerting: boolean
  /** Sans valeur / capteur à vérifier / valeur estimée : les pastilles de la ligne de résumé. */
  noValue: boolean
  sensorIssue: boolean
  estimated: boolean
}
export const NO_FILTERS: FlowFilters = { resource: '', text: '', noSource: false, alerting: false, noValue: false, sensorIssue: false, estimated: false }
export const hasFilters = (f: FlowFilters): boolean =>
  f.resource !== '' || f.text.trim() !== '' || f.noSource || f.alerting || f.noValue || f.sensorIssue || f.estimated

/** Minuscules sans accents : « electricite » trouve « Électricité ». */
export function fold(s: string): string {
  return s.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase()
}

/**
 * Flux qui passent les filtres. Le texte cherche (tous les mots) dans la ressource, les équipements, le code et la description.
 * `resourceName` : nom affiché d'une ressource (traduit), à défaut son code.
 */
export function filterFlows(rows: readonly FlowOverview[], filters: FlowFilters, resourceName: (code: string) => string = (c) => c): FlowOverview[] {
  const words = fold(filters.text.trim()).split(/\s+/).filter(Boolean)
  return rows.filter((f) => {
    if (filters.resource && f.resource !== filters.resource) return false
    if (filters.noSource && !isWithoutSource(f)) return false
    if (filters.alerting && !isAlerting(f)) return false
    if (filters.noValue && !hasNoValue(f)) return false
    if (filters.sensorIssue && !hasSensorIssue(f)) return false
    if (filters.estimated && !isEstimated(f)) return false
    if (words.length === 0) return true
    const hay = fold([resourceName(f.resource), fromName(f), toName(f), f.code, f.description ?? ''].join(' '))
    return words.every((w) => hay.includes(w))
  })
}

export interface FlowCounts { total: number; noSource: number; alerting: number; noValue: number; sensorIssue: number; estimated: number }
/** Effectifs de la ligne de résumé (sur l'ensemble des flux, avant filtre). */
export function flowCounts(rows: readonly FlowOverview[]): FlowCounts {
  return {
    total: rows.length, noSource: rows.filter(isWithoutSource).length, alerting: rows.filter(isAlerting).length,
    noValue: rows.filter(hasNoValue).length, sensorIssue: rows.filter(hasSensorIssue).length, estimated: rows.filter(isEstimated).length,
  }
}

// ----------------------------------------------------------------------------- tri
export type SortKey = 'path' | 'usage' | 'origin' | 'alerts'
export type SortDir = 'asc' | 'desc'
export interface Sort { key: SortKey; dir: SortDir }
export const DEFAULT_SORT: Sort = { key: 'path', dir: 'asc' }

/** Clic sur un en-tête : même colonne = on inverse ; autre colonne = ordre croissant (décroissant pour les alertes : les plus nombreuses d'abord). */
export function nextSort(current: Sort, key: SortKey): Sort {
  if (current.key === key) return { key, dir: current.dir === 'asc' ? 'desc' : 'asc' }
  return { key, dir: key === 'alerts' ? 'desc' : 'asc' }
}

const USAGE_RANK: Record<FlowUsage, number> = { consumption: 0, transit: 1, storage: 2 }
const usageRank = (f: Pick<FlowOverview, 'loss' | 'usage'>): number => (f.loss ? 3 : USAGE_RANK[f.usage] ?? 0)

/** Copie triée. Égalités départagées par ressource, trajet puis code : l'ordre est stable d'un affichage à l'autre. */
export function sortFlows(rows: readonly FlowOverview[], sort: Sort, resourceName: (code: string) => string = (c) => c, locale?: string): FlowOverview[] {
  const cmp = (a: string, b: string) => a.localeCompare(b, locale, { sensitivity: 'base', numeric: true })
  const byPath = (a: FlowOverview, b: FlowOverview) => cmp(fromName(a), fromName(b)) || cmp(toName(a), toName(b))
  const byResource = (a: FlowOverview, b: FlowOverview) => cmp(resourceName(a.resource), resourceName(b.resource))
  const primary = (a: FlowOverview, b: FlowOverview): number => {
    switch (sort.key) {
      case 'path': return byPath(a, b)
      case 'usage': return usageRank(a) - usageRank(b) || (a.max ?? Infinity) - (b.max ?? Infinity)
      case 'origin': return originRank(a) - originRank(b)
      case 'alerts': return alertCount(a) - alertCount(b)
    }
  }
  const sign = sort.dir === 'asc' ? 1 : -1
  // Les flux restent groupés par ressource (ordre alphabétique) ; la colonne choisie ordonne les flux à l'intérieur de chaque groupe.
  return [...rows].sort((a, b) => byResource(a, b) || sign * primary(a, b) || byPath(a, b) || a.code.localeCompare(b.code))
}

// ----------------------------------------------------------------------------- étapes de la fiche
export type Step = 'trajet' | 'valeur' | 'controle'
export const STEPS: readonly Step[] = ['trajet', 'valeur', 'controle']
/** Étape demandée par l'adresse (`step=valeur`) ; inconnue ou absente : « Trajet », la première. */
export function parseStep(value: string | null | undefined): Step {
  return (STEPS as readonly string[]).includes(value ?? '') ? (value as Step) : 'trajet'
}

// ----------------------------------------------------------------------------- étape « Trajet » : modification
export interface TrajetDraft { loss: boolean; usage: FlowUsage; /** Texte saisi. */ max: string; /** Seuil de stock bas saisi (% de la capacité) ; vide = seuil par défaut de la règle. */ lowPct: string; description: string }

export type DraftSource = Pick<FlowOverview, 'loss' | 'usage' | 'max' | 'description'> & { low_pct?: number | null; descriptions?: FlowOverview['descriptions'] }

/**
 * Texte du champ « Description » (un seul champ, valable pour toutes les langues) : la traduction française d'une description traduite
 * du fichier, sinon la description. L'enregistrer (si on la modifie) remplace les traductions par ce texte.
 */
export const descriptionText = (f: Pick<DraftSource, 'description' | 'descriptions'>): string => f.descriptions?.fr || f.description || ''

export function draftFrom(f: DraftSource): TrajetDraft {
  return { loss: f.loss, usage: f.usage, max: f.max === null ? '' : String(f.max), lowPct: f.low_pct === null || f.low_pct === undefined ? '' : String(f.low_pct), description: descriptionText(f) }
}

/** Le seuil de stock bas n'existe que pour une entrée de stockage (ni perte ni consommation ni transit). */
export const hasLowPct = (d: Pick<TrajetDraft, 'loss' | 'usage'>): boolean => !d.loss && d.usage === 'storage'

/** Seuil saisi : vide = pas de seuil propre (null) ; sinon un pourcentage de 0 (exclu) à 100 ; undefined = saisie invalide. */
export function parseLowPct(text: string): number | null | undefined {
  if (text.trim() === '') return null
  const n = parseQuantity(text)
  return isLowPct(n) ? n : undefined
}

/** Problèmes du seuil de stock bas (formulaire d'un flux existant) : une saisie qui n'est pas un pourcentage valide. Sans objet hors stockage. */
export function lowPctProblems(d: TrajetDraft): 'low_invalid'[] {
  return hasLowPct(d) && parseLowPct(d.lowPct) === undefined ? ['low_invalid'] : []
}

/** Le plafond saisi doit être un nombre supérieur à 0 (vide permis : pas de plafond). Sans objet pour une perte ou un transit. */
export function trajetProblems(d: TrajetDraft): 'max_invalid'[] {
  if (d.loss || d.usage === 'transit' || d.max.trim() === '') return []
  return parseQuantity(d.max) > 0 ? [] : ['max_invalid']
}

/**
 * Corps de `PATCH /flows/{code}` : SEULEMENT ce qui change ({} = rien à enregistrer). Une perte n'a ni usage ni plafond : en passant en perte,
 * un usage particulier ou un plafond existant est remis à zéro ; un transit n'a pas de plafond non plus. Une description vidée part en `null`.
 */
export function buildPatch(f: DraftSource, d: TrajetDraft): FlowPatchBody {
  const patch: FlowPatchBody = {}
  if (d.loss !== f.loss) patch.loss = d.loss
  if (d.loss) {
    if (!f.loss) {
      if (f.usage !== 'consumption') patch.usage = 'consumption'
      if (f.max !== null) patch.max = null
    }
  } else {
    if (d.usage !== f.usage) patch.usage = d.usage
    const max = d.usage === 'transit' || d.max.trim() === '' ? null : parseQuantity(d.max)
    if (max !== f.max && (max === null || max > 0)) patch.max = max
  }
  // Seuil de stock bas : envoyé seulement quand le flux sera un stock et que la valeur change (vide = retour au seuil par défaut de la règle).
  if (hasLowPct(d)) {
    const low = parseLowPct(d.lowPct)
    const before = isLowPct(f.low_pct) ? f.low_pct : null
    if (low !== undefined && low !== before) patch.low_pct = low
  }
  const description = d.description.trim()
  if (description !== descriptionText(f).trim()) patch.description = description === '' ? null : description      // inchangée : ses traductions restent
  return patch
}

export const isDirty = (f: Parameters<typeof buildPatch>[0], d: TrajetDraft): boolean => Object.keys(buildPatch(f, d)).length > 0

// ----------------------------------------------------------------------------- assistant : création
export interface NewFlowDraft extends TrajetDraft { resource: string; from: string; to: string }
export type NewFlowProblem = 'ends' | 'same' | 'max_invalid' | 'exists'

/** Code d'un flux : <origine>><destination>:<ressource> (même règle que le fichier d'usine). */
export const flowCode = (from: string, to: string, resource: string): string => `${from}>${to}:${resource}`

/** Un flux de même trajet et de même ressource existe-t-il déjà (même désactivé : il est dans le fichier d'usine) ? */
export function findExisting(flows: readonly Pick<FlowItem, 'code'>[], d: Pick<NewFlowDraft, 'from' | 'to' | 'resource'>): string | null {
  const code = flowCode(d.from, d.to, d.resource)
  return flows.some((f) => f.code === code) ? code : null
}

export function newFlowProblems(d: NewFlowDraft, flows: readonly Pick<FlowItem, 'code'>[]): NewFlowProblem[] {
  const out: NewFlowProblem[] = []
  if (!d.from || !d.to || !d.resource) out.push('ends')
  else if (d.from === d.to) out.push('same')
  else if (findExisting(flows, d)) out.push('exists')
  out.push(...trajetProblems(d))
  return out
}

/** Corps de `POST /flows` : usage et plafond n'existent que pour une entrée qui n'est pas une perte ; un transit n'a pas de plafond. */
export function buildCreateBody(d: NewFlowDraft): Record<string, unknown> {
  const max = d.loss || d.usage === 'transit' ? NaN : parseQuantity(d.max)
  const description = d.description.trim()
  return {
    from_entity: d.from, to_entity: d.to, resource: d.resource, loss: d.loss,
    ...(!d.loss && d.usage !== 'consumption' ? { usage: d.usage } : {}),
    ...(max > 0 ? { max } : {}),
    ...(description ? { description } : {}),
  }
}

// ----------------------------------------------------------------------------- étape « Contrôle »
/**
 * Source qui sert d'étalon pour la comparaison : la première, par priorité, des sources actives de type capteur ou relevé manuel qui ont des valeurs
 * sur la période (même règle que le serveur, NOTES_H.md §11.1). Les autres sources actives sont comparées à elle. null = rien à comparer.
 */
export function comparisonSource(sources: readonly FlowSource[]): FlowSource | null {
  return [...sources]
    .filter((s) => s.status === 'active' && (s.kind === 'sensor' || s.kind === 'manual') && s.stats.hours > 0)
    .sort((a, b) => a.priority - b.priority || a.code.localeCompare(b.code))[0] ?? null
}

export interface ControlRow { source: FlowSource; role: 'etalon' | 'compared'; tolerance: ReturnType<typeof effectiveTolerance> }

/** Sources actives et leur rôle dans le contrôle : l'étalon (sans tolérance propre) ou une source comparée (avec son écart toléré). */
export function controlRows(sources: readonly FlowSource[]): ControlRow[] {
  const etalon = comparisonSource(sources)
  return [...sources]
    .filter((s) => s.status === 'active')
    .sort((a, b) => a.priority - b.priority || a.code.localeCompare(b.code))
    .map((s) => ({ source: s, role: etalon && s.code === etalon.code ? 'etalon' as const : 'compared' as const, tolerance: effectiveTolerance(s) }))
}

/** Le contrôle n'a de sens que s'il y a un étalon ET au moins une autre source active. */
export const canCompare = (rows: readonly ControlRow[]): boolean => rows.some((r) => r.role === 'etalon') && rows.some((r) => r.role === 'compared')

/** Écart toléré saisi pour une source : corps `drift_tolerance_pct` (null = défaut), undefined = saisie invalide. */
export const toleranceValue = parseTolerance

export interface FlowEvent {
  id: number
  kind: 'fallback' | 'drift'
  open: boolean
  sourceName: string
  /** Fallback : la source qui remplace ; dérive : la source de comparaison. */
  otherName: string | null
  gapPct: number | null
  tolerancePct: number | null
  startedAt: string
  endedAt: string | null
}

/** Événements du flux (bascules et dérives), ceux en cours d'abord, puis les plus récents. */
export function flowEvents(events: readonly SourceEvent[], sources: readonly Pick<FlowSource, 'code' | 'name'>[]): FlowEvent[] {
  const nameOf = (code: string | null, fallback: string | null = null): string | null => (code ? (sources.find((s) => s.code === code)?.name || fallback || code) : null)
  return events
    .map((e): FlowEvent => ({
      id: e.id, kind: e.kind, open: e.ended_at === null, sourceName: nameOf(e.source_code, e.source_name) ?? e.source_code,
      otherName: e.kind === 'drift' ? nameOf(e.against ?? null) : nameOf(e.fallback_to),
      gapPct: e.gap_pct ?? null, tolerancePct: e.tolerance_pct ?? null, startedAt: e.started_at, endedAt: e.ended_at,
    }))
    .sort((a, b) => Number(b.open) - Number(a.open) || Date.parse(b.startedAt) - Date.parse(a.startedAt) || b.id - a.id)
}

export interface FlowGroup { resource: string; rows: FlowOverview[] }
/** Regroupe des flux triés par ressource (`sortFlows` les met déjà côte à côte) : un groupe par ressource, dans l'ordre reçu. */
export function groupByResource(rows: readonly FlowOverview[]): FlowGroup[] {
  const groups: FlowGroup[] = []
  for (const f of rows) {
    const last = groups[groups.length - 1]
    if (last && last.resource === f.resource) last.rows.push(f)
    else groups.push({ resource: f.resource, rows: [f] })
  }
  return groups
}
