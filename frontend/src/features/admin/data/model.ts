/**
 * Logique PURE de la section « Données » de l'Administration (NOTES_N.md §7.4, §7.8.3) : bornes de la période, corps des requêtes,
 * état d'une ligne, validation du motif et de la quantité, regroupement des flux, codes d'erreur. Sans React ni réseau ; testée dans model.test.ts.
 */
import type { ApiError } from '../../../api/client'
import type { CorrectionBody, CorrectionRow, DataHour, DataHoursResponse } from '../../../api/data'
import { DATA_KEY } from '../../../api/data'
import type { FlowOverview, TreeNodeDto } from '../../../api/types'
import type { TKey } from '../../../i18n/core'
import { HOUR, addDays, daysBetween, localDate, parseDate, toApiTime, zonedParts, zonedToEpoch } from '../../../lib/time'
import { parseQuantity } from '../../edit/codes'
import { pathLabel } from '../../flows/model'
import { isAffectedKey } from '../../sources/model'

// ----------------------------------------------------------------------------- période
/** Durée maximale d'une période (jours locaux, bornes comprises) : la limite du serveur (`range_too_long`). */
export const MAX_DAYS = 31
export const DEFAULT_DAYS = 7

/** Période affichée : dates locales de l'usine, `to` INCLUSE (le jour d'aujourd'hui compris). */
export interface Period { from: string; to: string }

/** Les `n` derniers jours, aujourd'hui compris (7 par défaut), dans le fuseau de l'usine. */
export function defaultPeriod(now: number, tz: string, days = DEFAULT_DAYS): Period {
  const today = localDate(now, tz)
  return { from: addDays(today, -(Math.min(Math.max(days, 1), MAX_DAYS) - 1)), to: today }
}

const DATE_RE = /^\d{4}-\d{2}-\d{2}$/
const isDate = (s: string): boolean => {
  if (!DATE_RE.test(s)) return false
  const { y, m, d } = parseDate(s)
  const t = new Date(Date.UTC(y, m - 1, d))
  return t.getUTCFullYear() === y && t.getUTCMonth() === m - 1 && t.getUTCDate() === d
}

export type PeriodError = 'invalid' | 'order' | 'tooLong'

/** Nombre de jours de la période, bornes comprises (0 si les dates sont illisibles ou à l'envers). */
export function periodDays(p: Period): number {
  return isDate(p.from) && isDate(p.to) && p.from <= p.to ? daysBetween(p.from, p.to) + 1 : 0
}

/** Null si la période est acceptée par le serveur, sinon la raison. */
export function periodError(p: Period): PeriodError | null {
  if (!isDate(p.from) || !isDate(p.to)) return 'invalid'
  if (p.from > p.to) return 'order'
  return periodDays(p) > MAX_DAYS ? 'tooLong' : null
}

/**
 * Paramètres `from` / `to` de `GET /data/hours` : deux dates locales (minuit local), `to` EXCLU = lendemain du dernier jour affiché.
 * Une date seule est lue par le serveur comme minuit dans le fuseau de l'usine : pas de décalage à calculer ici.
 */
export function periodParams(p: Period): { from: string; to: string } {
  return { from: p.from, to: addDays(p.to, 1) }
}

/** Période ramenée dans la limite : si elle est trop longue, on garde les derniers jours (le plus récent compte). */
export function clampPeriod(p: Period): Period {
  return periodError(p) === 'tooLong' ? { from: addDays(p.to, -(MAX_DAYS - 1)), to: p.to } : p
}

// ----------------------------------------------------------------------------- heures
const OFFSET_RE = /(Z|[+-]\d{2}:?\d{2})$/i

/**
 * Heure envoyée au serveur, TOUJOURS avec un décalage explicite : l'heure répétée du passage à l'heure d'hiver (02:00 deux fois) n'a de sens
 * qu'avec son décalage (`+02:00` puis `+01:00`). `t` vient de la réponse du serveur (déjà décalée) : on la garde telle quelle ; sans décalage
 * (cas qui ne devrait pas arriver), on la convertit en instant UTC depuis l'heure murale du fuseau.
 */
export function hourParam(t: string, tz: string): string {
  if (OFFSET_RE.test(t.trim())) return t.trim()
  const m = /^(\d{4}-\d{2}-\d{2})[T ](\d{2}):(\d{2})/.exec(t.trim())
  if (!m) return t
  return toApiTime(zonedToEpoch({ ...parseDate(m[1]), h: Number(m[2]), min: Number(m[3]) }, tz))
}

/** Instant (ms) du début de l'heure, NaN si illisible. */
export const hourEpoch = (t: string): number => Date.parse(t)

/** Une heure est « terminée » quand sa fin est passée : seule une heure terminée se corrige (`future_hour` sinon). */
export const isCompleted = (t: string, now: number): boolean => hourEpoch(t) + HOUR <= now

/** Heures à montrer : celles qui sont terminées (les heures à venir ne sont ni des trous ni corrigeables). */
export const completedHours = (hours: readonly DataHour[], now: number): DataHour[] => hours.filter((h) => isCompleted(h.t, now))

// ----------------------------------------------------------------------------- état et provenance d'une ligne
/** `future` : heure pas terminée ; `gap` : aucune valeur ; `corrected` : valeur écrite par une correction ; `suspect` : qualité 2 ; sinon `ok`. */
export type RowState = 'future' | 'gap' | 'corrected' | 'suspect' | 'ok'

export function rowState(h: DataHour, now: number): RowState {
  if (!isCompleted(h.t, now)) return 'future'
  if (h.correction) return 'corrected'
  if (h.quantity === null || h.quantity === undefined) return 'gap'
  return h.quality === 2 ? 'suspect' : 'ok'
}

/** Provenance : manuelle (relevé ou correction), estimée (qualité 1 ou source d'estimation), mesurée ; null = pas de valeur. */
export type Provenance = 'measured' | 'estimated' | 'manual'
export function provenanceOf(h: DataHour): Provenance | null {
  if (h.quantity === null || h.quantity === undefined) return null
  if (h.origin === 'manual' || h.source?.kind === 'manual' || h.correction) return 'manual'
  if (h.quality === 1 || h.source?.kind === 'estimate') return 'estimated'
  return 'measured'
}

/** Une ligne se corrige si le flux le permet, si l'heure est terminée et si la personne a le droit. */
export function canCorrectRow(flow: Pick<DataHoursResponse['flow'], 'correctable'>, h: DataHour, now: number, allowed: boolean): boolean {
  return allowed && flow.correctable && isCompleted(h.t, now)
}

/** Lignes à vérifier : trous, valeurs suspectes ou corrigées. */
export const needsAttention = (h: DataHour, now: number): boolean => ['gap', 'suspect', 'corrected'].includes(rowState(h, now))

export interface HoursSummary { total: number; gaps: number; suspects: number; corrected: number }
export function summarize(hours: readonly DataHour[], now: number): HoursSummary {
  const s: HoursSummary = { total: 0, gaps: 0, suspects: 0, corrected: 0 }
  for (const h of hours) {
    const st = rowState(h, now)
    if (st === 'future') continue
    s.total++
    if (st === 'gap') s.gaps++
    else if (st === 'suspect') s.suspects++
    else if (st === 'corrected') s.corrected++
  }
  return s
}

// ----------------------------------------------------------------------------- saisie : quantité et motif
export const REASON_MIN = 5
export const REASON_MAX = 500
/** Au-delà de ce multiple du maximum du flux, la valeur saisie déclenche un avertissement (non bloquant). */
export const MAX_WARN_FACTOR = 1.5

export type QuantityCheck = { ok: true; value: number } | { ok: false; error: 'empty' | 'nan' | 'negative' }

/** Quantité saisie (virgule ou point décimal) : un nombre fini, zéro ou plus. */
export function validateQuantity(text: string): QuantityCheck {
  if (text.trim() === '') return { ok: false, error: 'empty' }
  const n = parseQuantity(text)
  if (!Number.isFinite(n)) return { ok: false, error: 'nan' }
  if (n < 0) return { ok: false, error: 'negative' }
  return { ok: true, value: n }
}

/** Longueur du motif tel que le serveur le compte : espaces de bord retirés, caractères (pas octets). */
export const reasonLength = (text: string): number => Array.from(text.trim()).length

export type ReasonCheck = { ok: true; value: string } | { ok: false; error: 'short' | 'long' }
export function validateReason(text: string): ReasonCheck {
  const n = reasonLength(text)
  if (n < REASON_MIN) return { ok: false, error: 'short' }
  return n > REASON_MAX ? { ok: false, error: 'long' } : { ok: true, value: text.trim() }
}

/** Avertissement (jamais un blocage) : la valeur dépasse largement le maximum déclaré du flux. Sans maximum connu : jamais. */
export function exceedsMax(value: number, max: number | null | undefined): boolean {
  return typeof max === 'number' && Number.isFinite(max) && max > 0 && value > max * MAX_WARN_FACTOR
}

/** Corps de `POST /data/corrections` ; null tant que la quantité ou le motif ne sont pas valides. */
export function buildCorrectionBody(flow: string, t: string, quantityText: string, reasonText: string, tz: string): CorrectionBody | null {
  const q = validateQuantity(quantityText)
  const r = validateReason(reasonText)
  if (!q.ok || !r.ok) return null
  return { flow, t: hourParam(t, tz), quantity: q.value, reason: r.value }
}

// ----------------------------------------------------------------------------- codes d'erreur du serveur (§7.8.3)
const ERROR_KEYS: Record<string, TKey> = {
  computed_flow: 'dataview.err.computed_flow',
  future_hour: 'dataview.err.future_hour',
  hour_not_aligned: 'dataview.err.hour_not_aligned',
  invalid_quantity: 'dataview.err.invalid_quantity',
  reason_required: 'dataview.err.reason_required',
  range_too_long: 'dataview.err.range_too_long',
  not_active: 'dataview.err.not_active',
  compressed_range: 'dataview.err.compressed_range',
  invalid_time: 'dataview.err.invalid_time',
  invalid_range: 'dataview.err.invalid_range',
  invalid_status: 'dataview.err.invalid_status',
  unknown_correction: 'dataview.err.unknown_correction',
  unknown_flow: 'dataview.err.unknown_flow',
  validation_error: 'dataview.err.validation_error',
}
/** Codes que cette vue sait expliquer. */
export const DATA_ERROR_CODES: readonly string[] = Object.keys(ERROR_KEYS)

/** Clé du message traduit d'un code d'erreur du contrat ; null = code inconnu (on retombe sur le message générique du statut HTTP). */
export const dataErrorKey = (error: Pick<ApiError, 'code'> | null | undefined): TKey | null => (error && ERROR_KEYS[error.code]) || null

// ----------------------------------------------------------------------------- statut d'une correction
export const STATUS_FILTERS = ['', 'active', 'reverted', 'superseded'] as const
/** Seule une correction `active` se rétablit (`not_active` 409 sinon). */
export const canRestore = (c: Pick<CorrectionRow, 'status'>, allowed: boolean): boolean => allowed && c.status === 'active'

// ----------------------------------------------------------------------------- sélecteur de flux
export interface FlowGroup { zone: string; flows: FlowOverview[] }

/** Zone (nom) de chaque équipement de l'arbre : la zone la plus proche qui le contient. */
export function zoneByEntity(tree: TreeNodeDto | null | undefined): Map<string, string> {
  const out = new Map<string, string>()
  const walk = (n: TreeNodeDto, zone: string) => {
    if (n.type === 'entity') { out.set(n.code, zone); return }
    const here = n.type === 'zone' ? n.name : zone
    for (const c of n.children ?? []) walk(c, here)
  }
  if (tree) walk(tree, '')
  return out
}

const fold = (s: string): string => s.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase()

/** Libellé court d'un flux : « Compresseur → Réseau d'air · Air comprimé ». */
export const flowLabel = (f: FlowOverview, resourceName: (code: string) => string): string => `${pathLabel(f)} · ${resourceName(f.resource)}`

/**
 * Flux regroupés par zone de l'équipement d'origine (ordre de l'arbre, zone inconnue en dernier : `zone` vide), filtrés par le texte (tous les
 * mots, sans accents ni casse) sur le chemin, la ressource et le code. Dans une zone : ordre du serveur.
 */
export function groupFlows(flows: readonly FlowOverview[], zones: ReadonlyMap<string, string>, query: string, resourceName: (code: string) => string): FlowGroup[] {
  const words = fold(query.trim()).split(/\s+/).filter(Boolean)
  const order: string[] = []
  const by = new Map<string, FlowOverview[]>()
  for (const f of flows) {
    if (words.length) {
      const hay = fold(`${flowLabel(f, resourceName)} ${f.code}`)
      if (!words.every((w) => hay.includes(w))) continue
    }
    const zone = zones.get(f.from) ?? ''
    if (!by.has(zone)) { by.set(zone, []); order.push(zone) }
    by.get(zone)!.push(f)
  }
  // Les zones connues dans l'ordre de première apparition dans l'arbre ; la zone vide (inconnue) à la fin.
  const rank = new Map<string, number>()
  for (const z of zones.values()) if (!rank.has(z)) rank.set(z, rank.size)
  order.sort((a, b) => (a === '' ? 1 : b === '' ? -1 : (rank.get(a) ?? 0) - (rank.get(b) ?? 0)))
  return order.map((zone) => ({ zone, flows: by.get(zone)! }))
}

// ----------------------------------------------------------------------------- invalidation des requêtes
/** Têtes de clés de requête qui lisent des mesures et que corriger ou rétablir une valeur rend périmées (en plus de la vue Données). */
const EXTRA_HEADS = new Set(['storage-state', 'storage-gauges', 'consistency', 'costs', 'bill', 'quality', 'data-quality'])
export function isDataAffectedKey(queryKey: readonly unknown[]): boolean {
  const head = queryKey[0]
  return head === DATA_KEY || isAffectedKey(queryKey) || (typeof head === 'string' && EXTRA_HEADS.has(head))
}

// ----------------------------------------------------------------------------- graphique
export interface ChartModel {
  times: string[]
  values: (number | null)[]
  /** Valeurs des heures corrigées (null ailleurs) : points mis en évidence. */
  corrected: (number | null)[]
  /** Valeurs des heures suspectes (null ailleurs). */
  suspect: (number | null)[]
}

/** Courbe de la période, du plus ancien au plus récent ; un trou reste un trou (jamais zéro). */
export function chartModel(hours: readonly DataHour[], now: number): ChartModel {
  const done = completedHours(hours, now)
  const pick = (state: RowState) => done.map((h) => (rowState(h, now) === state ? h.quantity : null))
  return { times: done.map((h) => h.t), values: done.map((h) => h.quantity ?? null), corrected: pick('corrected'), suspect: pick('suspect') }
}

// ----------------------------------------------------------------------------- affichage des heures
/** Décalage écrit à la fin d'une heure (`+01:00` -> « UTC+01:00 ») ; vide si absent. */
export function offsetLabel(t: string): string {
  const m = /(Z|[+-]\d{2}:?\d{2})$/i.exec(t.trim())
  if (!m) return ''
  if (m[1].toUpperCase() === 'Z') return 'UTC'
  const o = m[1].includes(':') ? m[1] : `${m[1].slice(0, 3)}:${m[1].slice(3)}`
  return `UTC${o}`
}

/**
 * Heure répétée du passage à l'heure d'hiver (02:00 deux fois, la nuit du dernier dimanche d'octobre) : l'heure murale se retrouve une heure
 * avant ou après. On écrit alors le décalage pour distinguer les deux lignes.
 */
export function isRepeatedHour(t: string, tz: string): boolean {
  const e = hourEpoch(t)
  if (Number.isNaN(e)) return false
  const wall = (x: number) => { const p = zonedParts(x, tz); return `${p.d}/${p.h}` }
  const h = wall(e)
  return wall(e + HOUR) === h || wall(e - HOUR) === h
}
