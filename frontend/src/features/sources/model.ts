/**
 * Logique PURE de la gestion des sources de valeur d'un flux (NOTES_H.md) : formulaires par type et par méthode, validation, corps `SourceInput`,
 * ordre de priorité, libellés d'état, relevés d'index, comparaison des séries. Sans React ni réseau ; testée dans model.test.ts.
 */
import type {
  ConfigName, FlowSource, FlowSourcesResponse, FlowSourcesSeriesResponse, GraphResponse, SourceEvent, SensorNature, SourceInput, SourceKind, SourceMethod, SourcePoint, SourceReading,
  SourceState, SourceStatus,
} from '../../api/types'
import type { SourceDay } from '../../api/sourcesTypes'
import { hasPermission, type AuthState } from '../../auth/model'
import { getLocale, type TKey } from '../../i18n/core'
import { addDays, localDate, parseDate, toApiTime, zonedParts, zonedToEpoch } from '../../lib/time'
import { codeFromName, nameTakenBy, singleName, uniqueCode } from '../edit/codes'

// ----------------------------------------------------------------------------- constantes
/**
 * Le protocole d'un capteur n'est ni affiché ni saisi (aucun code ne le lit : NOTES_O §5.5). Le contrat de création l'exige pourtant (`sensor.protocol`
 * obligatoire, valeur parmi celles de la table) : un capteur créé dans l'interface reçoit la valeur neutre « other ». À la modification on ne l'envoie pas (l'API garde l'ancienne).
 */
export const NEUTRAL_PROTOCOL = 'other'
/** État du matériel proposé à la saisie (`simulated` n'est conservé que pour un capteur qui l'a déjà : voir `hardwareStatusChoices`). */
/** « Prévu » n'est plus proposé (un capteur existe ou n'existe pas) ; un ancien statut `planned` reste affiché tel quel. */
export const HARDWARE_STATUSES = ['installed', 'faulty', 'removed'] as const
export const METHODS: readonly SourceMethod[] = ['fixed_rate', 'flow_ratio', 'nominal_power', 'hourly_profile', 'stock_balance']
export const KINDS: readonly SourceKind[] = ['sensor', 'estimate', 'manual']
/** Jours ISO : 1 = lundi ... 7 = dimanche. */
export const ISO_DAYS = [1, 2, 3, 4, 5, 6, 7] as const
export const DEFAULT_STALE_HOURS = 3
export const MAX_STALE_HOURS = 720
/** Bilan de stock : fenêtre la plus longue acceptée par le serveur (une semaine), et celle proposée à l'ajout. */
export const MAX_BALANCE_WINDOW = 168
export const DEFAULT_BALANCE_WINDOW = 6
/** Écart toléré par défaut entre deux sources (en %), appliqué par le serveur quand la source n'a pas de valeur propre (NOTES_H.md §11.1). */
export const DEFAULT_DRIFT_TOLERANCE = 15
/** Réglages de lecture d'un capteur par défaut (contrat NOTES_O §15.2). */
export const DEFAULT_SENSOR_NATURE: SensorNature = 'index'
export const DEFAULT_SENSOR_FACTOR = 1
export const DEFAULT_MAX_GAP_MINUTES = 15
/** Période des chiffres affichés : les 7 derniers jours (comme le bilan du panneau de détail). */
export const PERIOD_DAYS = 7
const EPS = 1e-9

// ----------------------------------------------------------------------------- nombres saisis
/** Nombre saisi à la main (virgule ou point décimal, espaces ignorés) ; null si vide ou illisible (jamais 0 par défaut). */
export function parseNumber(text: string): number | null {
  const s = text.replace(/[\s  ]/g, '').replace(',', '.')
  if (!/^-?(\d+(\.\d*)?|\.\d+)$/.test(s)) return null
  const n = Number(s)
  return Number.isFinite(n) ? n : null
}

/** Nombre positif ou nul (quantité, ratio, seuil...) ; null sinon. */
export function parseNonNegative(text: string): number | null {
  const n = parseNumber(text)
  return n !== null && n >= 0 ? n : null
}

export function parseIntegerIn(text: string, min: number, max: number): number | null {
  const n = parseNumber(text)
  return n !== null && Number.isInteger(n) && n >= min && n <= max ? n : null
}

/** Nombre écrit pour un champ de saisie (sans zéros inutiles). */
export function numberText(v: unknown): string {
  return typeof v === 'number' && Number.isFinite(v) ? String(Math.round(v * 1e6) / 1e6) : ''
}

// ----------------------------------------------------------------------------- 24 poids (profil horaire)
export type WeightsError = 'count' | 'invalid' | 'negative'
export type WeightsParse = { ok: true; values: number[] } | { ok: false; error: WeightsError; count: number; bad?: string }

/**
 * Texte collé -> 24 nombres. Séparateurs acceptés : espaces, tabulations, retours à la ligne, point-virgule, virgule suivie d'un espace
 * ou liste « 0,0,1,3 » sans espace ; crochets ignorés (liste JSON). Une virgule collée à un chiffre dans une liste espacée (« 0,5 1 2 ») est décimale.
 */
export function parseWeights(text: string, expected = 24): WeightsParse {
  const s = text.replace(/[[\]]/g, ' ').replace(/,(?=\s)/g, ' ').trim()
  if (s === '') return { ok: false, error: 'count', count: 0 }
  let tokens = s.split(/[\s;]+/).filter(Boolean)
  if (tokens.length === 1 && tokens[0].includes(',')) tokens = tokens[0].split(',').filter((x) => x !== '')
  const values: number[] = []
  for (const tok of tokens) {
    const n = parseNumber(tok)
    if (n === null) return { ok: false, error: 'invalid', count: tokens.length, bad: tok }
    values.push(n)
  }
  if (values.length !== expected) return { ok: false, error: 'count', count: values.length }
  if (values.some((v) => v < 0)) return { ok: false, error: 'negative', count: values.length }
  return { ok: true, values }
}

/** Cases du tableau de 24 heures -> poids. Une case vide compte pour 0 ; `bad` = indices des cases illisibles ou négatives. */
export function cellWeights(cells: readonly string[]): { values: number[]; bad: number[] } {
  const values: number[] = []
  const bad: number[] = []
  cells.forEach((c, i) => {
    if (c.trim() === '') { values.push(0); return }
    const n = parseNonNegative(c)
    if (n === null) { bad.push(i); values.push(0) } else values.push(n)
  })
  return { values, bad }
}

export const emptyCells = (): string[] => Array.from({ length: 24 }, () => '')
export const weightsToCells = (values: readonly number[]): string[] => values.map((v) => numberText(v))

// ----------------------------------------------------------------------------- formulaire
export interface ScheduleRow { days: number[]; from: string; to: string }

export interface SourceForm {
  kind: SourceKind
  /** Nom : UN champ, valable pour toutes les langues (prérempli en français, à défaut en anglais) ; enregistré comme texte simple. */
  name: string
  priority: string
  /** Statut d'une estimation ou d'une source manuelle (pour un capteur, il se déduit de l'état du matériel). */
  status: 'active' | 'planned'
  validFrom: string
  validTo: string
  staleAfterHours: string
  /** Écart toléré en % : vide = valeur par défaut (15 %) ; 0 = pas de contrôle ; sinon 1 à 100. */
  driftTolerance: string
  // capteur
  model: string
  hardwareStatus: string
  /** Ce que le capteur envoie : index cumulé (défaut) ou valeur instantanée. */
  nature: SensorNature
  /** Multiplicateur des lectures (> 0). */
  factor: string
  /** Valeur de rebouclage d'un compteur d'index ; vide = aucune. Sans objet pour une valeur instantanée. */
  rollover: string
  /** Écart maximal entre deux lectures, en minutes (entier >= 1). */
  maxGapMinutes: string
  // estimation
  method: SourceMethod
  quantityPerHour: string
  schedule: ScheduleRow[]
  ratioFlow: string
  ratio: string
  offsetPerHour: string
  powerPerHour: string
  runningFlow: string
  runningThreshold: string
  /** Charge en POURCENT (0 à 100) : le contrat attend 0..1, la conversion se fait à la construction du corps. */
  loadPercent: string
  idlePerHour: string
  totalMode: 'daily' | 'anchor'
  totalPerDay: string
  anchor: string
  /** Bilan de stock : le stock dont le niveau est mesuré, la fenêtre (heures), les autres flux du stock supposés nuls, la variation négligée. */
  stock: string
  windowHours: string
  ignoredFlows: string[]
  minChange: string
  // profil horaire (estimation « profil » ET source manuelle répartie selon un profil)
  weekday: string[]
  weekend: string[]
  // manuel
  distribute: 'flat' | 'profile'
  /** Mode de saisie d'une source manuelle : index cumulé d'un compteur (défaut) ou quantité estimée par jour (`params.entry: day`). Ne se change pas après la création. */
  entry: 'index' | 'day'
}

export function emptyForm(kind: SourceKind, priority: number): SourceForm {
  return {
    kind, name: '', priority: String(priority), status: 'active', validFrom: '', validTo: '', staleAfterHours: String(DEFAULT_STALE_HOURS), driftTolerance: '',
    model: '', hardwareStatus: 'installed', nature: DEFAULT_SENSOR_NATURE, factor: String(DEFAULT_SENSOR_FACTOR), rollover: '', maxGapMinutes: String(DEFAULT_MAX_GAP_MINUTES),
    method: 'fixed_rate', quantityPerHour: '', schedule: [], ratioFlow: '', ratio: '', offsetPerHour: '',
    powerPerHour: '', runningFlow: '', runningThreshold: '0', loadPercent: '100', idlePerHour: '0',
    totalMode: 'daily', totalPerDay: '', anchor: '', stock: '', windowHours: String(DEFAULT_BALANCE_WINDOW), ignoredFlows: [], minChange: '', weekday: emptyCells(), weekend: emptyCells(), distribute: 'flat', entry: 'index',
  }
}

/** Plage horaire ajoutée par défaut : du lundi au vendredi, de 6 h à 18 h. */
export const newScheduleRow = (): ScheduleRow => ({ days: [1, 2, 3, 4, 5], from: '6', to: '18' })

const isRecord = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v)
const asString = (v: unknown): string => (typeof v === 'string' ? v : '')
const asCells = (v: unknown): string[] => (Array.isArray(v) && v.length === 24 && v.every((x) => typeof x === 'number') ? weightsToCells(v as number[]) : emptyCells())

/** Formulaire prérempli depuis une source existante. Des paramètres inattendus donnent des champs vides, jamais une erreur. */
export function formFromSource(s: FlowSource): SourceForm {
  const f = emptyForm(s.kind, s.priority)
  f.name = singleName(s.names ?? s.name)
  f.status = s.status === 'planned' ? 'planned' : 'active'
  f.validFrom = (s.valid_from ?? '').slice(0, 10)
  f.validTo = (s.valid_to ?? '').slice(0, 10)
  f.staleAfterHours = String(s.stale_after_hours ?? DEFAULT_STALE_HOURS)
  f.driftTolerance = numberText(s.drift_tolerance_pct)
  const p: Record<string, unknown> = isRecord(s.params) ? s.params : {}
  if (s.kind === 'sensor' && s.sensor) {
    f.model = s.sensor.model ?? ''
    f.hardwareStatus = s.sensor.status
    f.nature = s.sensor.nature === 'rate' ? 'rate' : DEFAULT_SENSOR_NATURE
    f.factor = numberText(s.sensor.factor ?? DEFAULT_SENSOR_FACTOR)
    f.rollover = numberText(s.sensor.rollover)
    f.maxGapMinutes = numberText(s.sensor.max_gap_minutes ?? DEFAULT_MAX_GAP_MINUTES)
  }
  if (s.kind === 'estimate' && s.method) {
    f.method = s.method
    f.quantityPerHour = numberText(p.quantity_per_hour)
    f.schedule = Array.isArray(p.schedule)
      ? p.schedule.filter(isRecord).map((r) => ({
        days: Array.isArray(r.days) ? r.days.filter((d): d is number => typeof d === 'number') : [], from: numberText(r.from), to: numberText(r.to),
      }))
      : []
    f.ratioFlow = asString(p.flow)
    f.ratio = numberText(p.ratio)
    f.offsetPerHour = typeof p.offset_per_hour === 'number' && p.offset_per_hour !== 0 ? numberText(p.offset_per_hour) : ''
    f.powerPerHour = numberText(p.power_per_hour)
    f.runningFlow = asString(p.running_flow)
    f.runningThreshold = typeof p.running_threshold === 'number' ? numberText(p.running_threshold) : '0'
    f.loadPercent = typeof p.load === 'number' ? numberText(Math.round(p.load * 1e4) / 100) : '100'
    f.idlePerHour = typeof p.idle_per_hour === 'number' ? numberText(p.idle_per_hour) : '0'
    f.stock = asString(p.stock)
    if (typeof p.window_hours === 'number') f.windowHours = numberText(p.window_hours)
    f.ignoredFlows = Array.isArray(p.ignore) ? p.ignore.filter((c): c is string => typeof c === 'string') : []
    f.minChange = numberText(p.min_change)
    f.weekday = asCells(p.weekday)
    f.weekend = asCells(p.weekend)
    if (typeof p.anchor === 'string' && p.anchor) { f.totalMode = 'anchor'; f.anchor = p.anchor } else f.totalPerDay = numberText(p.total_per_day)
  }
  if (s.kind === 'manual') {
    f.entry = p.entry === 'day' ? 'day' : 'index'
    f.distribute = p.distribute === 'profile' ? 'profile' : 'flat'
    f.weekday = asCells(p.weekday)
    f.weekend = asCells(p.weekend)
  }
  return f
}

// ----------------------------------------------------------------------------- validation
export type FieldKey =
  | 'name' | 'priority' | 'validFrom' | 'validTo' | 'stale' | 'tolerance'
  | 'quantity' | 'schedule' | 'ratioFlow' | 'ratio' | 'offset' | 'power' | 'runningFlow' | 'threshold' | 'load' | 'idle'
  | 'weekday' | 'weekend' | 'total' | 'anchor' | 'factor' | 'rollover' | 'stock' | 'window' | 'minChange'

export type ProblemCode =
  | 'name_required' | 'priority_invalid' | 'date_invalid' | 'dates_order' | 'stale_invalid' | 'tolerance_invalid'
  | 'quantity_invalid' | 'schedule_days' | 'schedule_hours' | 'flow_required' | 'flow_same' | 'flow_unknown' | 'ratio_invalid' | 'offset_invalid'
  | 'power_invalid' | 'threshold_invalid' | 'load_invalid' | 'idle_invalid' | 'weights_invalid' | 'weights_zero' | 'total_invalid' | 'anchor_required'
  | 'factor_invalid' | 'rollover_invalid' | 'name_taken' | 'stock_required' | 'window_invalid' | 'min_change_invalid'

export interface Problem { field: FieldKey; code: ProblemCode; /** Rang de la plage horaire fautive (champ `schedule`). */ index?: number }

export interface FormContext {
  /** Code du flux qui porte la source (une estimation ne peut pas s'appuyer sur lui-même). */
  flow: string
  /** Codes des flux proposés dans les listes ; vide = liste pas encore chargée (on ne vérifie pas l'existence). */
  flowCodes: ReadonlySet<string>
  /** Sources manuelles du même flux (ancrage d'un profil horaire). */
  anchors: ReadonlySet<string>
  /** Autres sources non retirées du MÊME flux : leur nom ne peut pas être repris (le serveur refuse aussi : 409 `name_taken`). */
  siblings?: readonly SiblingName[]
  /** Code de la source modifiée (null à la création) : un nom qu'elle porte déjà n'est pas un doublon. */
  own?: string | null
}

/** Nom d'une source du flux, pour la règle d'unicité (texte simple ou traductions). */
export interface SiblingName { code: string; name: ConfigName }

/** Sources du flux dont le nom compte pour l'unicité : non retirées (la source modifiée comprise, voir `nameTakenBy`). */
export const siblingNames = (sources: readonly Pick<FlowSource, 'code' | 'name' | 'names' | 'status'>[]): SiblingName[] =>
  sources.filter((s) => s.status !== 'retired').map((s) => ({ code: s.code, name: s.names ?? s.name ?? '' }))

/** Source du même flux qui porte déjà ce nom (sans casse ni espaces en début / fin, toutes langues) ; null si le nom est libre. */
export const nameClash = (f: Pick<SourceForm, 'name'>, ctx: Pick<FormContext, 'siblings' | 'own'>): SiblingName | null =>
  nameTakenBy(f.name, ctx.siblings ?? [], ctx.own ?? null)

const isDate = (s: string): boolean => {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(s)) return false
  const { y, m, d } = parseDate(s)
  const t = new Date(Date.UTC(y, m - 1, d))
  return t.getUTCFullYear() === y && t.getUTCMonth() === m - 1 && t.getUTCDate() === d
}

function scheduleProblems(rows: readonly ScheduleRow[]): Problem[] {
  const out: Problem[] = []
  rows.forEach((r, index) => {
    if (r.days.length === 0) out.push({ field: 'schedule', code: 'schedule_days', index })
    const a = parseIntegerIn(r.from, 0, 24), b = parseIntegerIn(r.to, 0, 24)
    if (a === null || b === null || a >= b) out.push({ field: 'schedule', code: 'schedule_hours', index })
  })
  return out
}

function profileProblems(f: SourceForm): Problem[] {
  const out: Problem[] = []
  const wd = cellWeights(f.weekday), we = cellWeights(f.weekend)
  if (wd.bad.length) out.push({ field: 'weekday', code: 'weights_invalid' })
  if (we.bad.length) out.push({ field: 'weekend', code: 'weights_invalid' })
  if (!wd.bad.length && !we.bad.length) {
    const sum = (v: number[]) => v.reduce((a, b) => a + b, 0)
    // Un type de jour entièrement à 0 est permis (usine fermée le week-end) ; les deux à 0 ne produiraient jamais rien.
    if (sum(wd.values) <= EPS && sum(we.values) <= EPS) out.push({ field: 'weekday', code: 'weights_zero' })
  }
  return out
}

/**
 * Écart toléré saisi : null = champ vide (valeur par défaut du serveur), 0 = contrôle désactivé, sinon un nombre de 1 à 100 ;
 * undefined = illisible ou hors bornes (un écart de 0,5 % n'a pas de sens : le bruit des mesures le dépasse).
 */
export function parseTolerance(text: string): number | null | undefined {
  if (text.trim() === '') return null
  const n = parseNumber(text)
  if (n === null) return undefined
  return n === 0 || (n >= 1 && n <= 100) ? n : undefined
}

/** Facteur d'un capteur : nombre strictement positif ; null sinon (un champ vide n'est pas 1 : le serveur refuse l'absence de valeur lisible). */
export function parseFactor(text: string): number | null {
  const n = parseNumber(text)
  return n !== null && n > 0 ? n : null
}

/** Valeur de rebouclage : vide = aucune (null) ; sinon un nombre strictement positif ; undefined = illisible. */
export function parseRollover(text: string): number | null | undefined {
  if (text.trim() === '') return null
  const n = parseNumber(text)
  return n !== null && n > 0 ? n : undefined
}

/** Mêmes règles que le serveur : facteur > 0, rebouclage > 0 (index seulement). L'écart maximal entre deux lectures n'est plus saisi à l'écran : la valeur
 * reçue du serveur (ou le défaut) est renvoyée telle quelle (réglage du fichier d'usine et de l'API). */
function sensorProblems(f: SourceForm): Problem[] {
  const out: Problem[] = []
  if (parseFactor(f.factor) === null) out.push({ field: 'factor', code: 'factor_invalid' })
  if (f.nature === 'index' && parseRollover(f.rollover) === undefined) out.push({ field: 'rollover', code: 'rollover_invalid' })
  return out
}

/** Problèmes d'un formulaire, au bon champ. Liste vide = on peut envoyer. */
export function validateForm(f: SourceForm, ctx: FormContext): Problem[] {
  const out: Problem[] = []
  if (!f.name.trim()) out.push({ field: 'name', code: 'name_required' })
  else if (nameClash(f, ctx)) out.push({ field: 'name', code: 'name_taken' })
  if (parseIntegerIn(f.priority, 1, 9999) === null) out.push({ field: 'priority', code: 'priority_invalid' })
  const from = f.validFrom.trim(), to = f.validTo.trim()
  if (from && !isDate(from)) out.push({ field: 'validFrom', code: 'date_invalid' })
  if (to && !isDate(to)) out.push({ field: 'validTo', code: 'date_invalid' })
  if (from && to && isDate(from) && isDate(to) && to <= from) out.push({ field: 'validTo', code: 'dates_order' })
  if (f.kind !== 'estimate' && parseIntegerIn(f.staleAfterHours, 0, MAX_STALE_HOURS) === null) out.push({ field: 'stale', code: 'stale_invalid' })
  if (parseTolerance(f.driftTolerance) === undefined) out.push({ field: 'tolerance', code: 'tolerance_invalid' })

  if (f.kind === 'sensor') out.push(...sensorProblems(f))
  if (f.kind === 'manual') {
    if (f.distribute === 'profile') out.push(...profileProblems(f))
  } else if (f.kind === 'estimate') {
    const flowProblem = (field: 'ratioFlow' | 'runningFlow', code: string): Problem | null => {
      if (!code) return { field, code: 'flow_required' }
      if (code === ctx.flow) return { field, code: 'flow_same' }
      if (ctx.flowCodes.size > 0 && !ctx.flowCodes.has(code)) return { field, code: 'flow_unknown' }
      return null
    }
    if (f.method === 'fixed_rate') {
      if (parseNonNegative(f.quantityPerHour) === null) out.push({ field: 'quantity', code: 'quantity_invalid' })
      out.push(...scheduleProblems(f.schedule))
    } else if (f.method === 'flow_ratio') {
      const p = flowProblem('ratioFlow', f.ratioFlow)
      if (p) out.push(p)
      if (parseNonNegative(f.ratio) === null) out.push({ field: 'ratio', code: 'ratio_invalid' })
      if (f.offsetPerHour.trim() !== '' && parseNumber(f.offsetPerHour) === null) out.push({ field: 'offset', code: 'offset_invalid' })
    } else if (f.method === 'nominal_power') {
      if (parseNonNegative(f.powerPerHour) === null) out.push({ field: 'power', code: 'power_invalid' })
      const p = flowProblem('runningFlow', f.runningFlow)
      if (p) out.push(p)
      if (f.runningThreshold.trim() !== '' && parseNonNegative(f.runningThreshold) === null) out.push({ field: 'threshold', code: 'threshold_invalid' })
      const load = f.loadPercent.trim() === '' ? 100 : parseNumber(f.loadPercent)
      if (load === null || load < 0 || load > 100) out.push({ field: 'load', code: 'load_invalid' })
      if (f.idlePerHour.trim() !== '' && parseNonNegative(f.idlePerHour) === null) out.push({ field: 'idle', code: 'idle_invalid' })
    } else if (f.method === 'stock_balance') {
      if (!f.stock) out.push({ field: 'stock', code: 'stock_required' })
      if (parseIntegerIn(f.windowHours, 1, MAX_BALANCE_WINDOW) === null) out.push({ field: 'window', code: 'window_invalid' })
      if (f.minChange.trim() !== '' && parseNonNegative(f.minChange) === null) out.push({ field: 'minChange', code: 'min_change_invalid' })
    } else {
      out.push(...profileProblems(f))
      if (f.totalMode === 'daily') {
        if (parseNonNegative(f.totalPerDay) === null) out.push({ field: 'total', code: 'total_invalid' })
      } else if (!f.anchor || !ctx.anchors.has(f.anchor)) out.push({ field: 'anchor', code: 'anchor_required' })
    }
  }
  return out
}

/** Premier problème d'un champ (ou null) : ce que le formulaire affiche sous le champ. */
export const problemFor = (problems: readonly Problem[], field: FieldKey, index?: number): Problem | null =>
  problems.find((p) => p.field === field && (index === undefined || p.index === index)) ?? null

// ----------------------------------------------------------------------------- corps de la requête
/** État du matériel d'un capteur -> statut de la source (même règle que le chargement du fichier d'usine : NOTES_H.md §5). */
export function statusFromHardware(hw: string): SourceStatus {
  if (hw === 'planned') return 'planned'
  if (hw === 'faulty') return 'faulty'
  if (hw === 'removed') return 'retired'
  return 'active' // installed, simulated
}

/** États du matériel proposés : les quatre habituels, plus `simulated` si le capteur l'a déjà (on ne le perd pas à la modification). */
export function hardwareStatusChoices(current: string): string[] {
  return current && !(HARDWARE_STATUSES as readonly string[]).includes(current) ? [...HARDWARE_STATUSES, current] : [...HARDWARE_STATUSES]
}

/** Code d'une nouvelle source : préfixe du type + nom, unique parmi les codes déjà pris (cpt_ / est_ / rel_ comme dans les exemples du contrat). */
export function newSourceCode(kind: SourceKind, name: string, taken: ReadonlySet<string>): string {
  const prefix = kind === 'sensor' ? 'cpt' : kind === 'estimate' ? 'est' : 'rel'
  const base = codeFromName(name).replace(/^x_/, '')
  return uniqueCode(base ? `${prefix}_${base}`.slice(0, 48) : prefix, taken)
}

function profileParams(f: SourceForm): { weekday: number[]; weekend: number[] } {
  return { weekday: cellWeights(f.weekday).values, weekend: cellWeights(f.weekend).values }
}

function estimateParams(f: SourceForm): Record<string, unknown> {
  if (f.method === 'fixed_rate') {
    const params: Record<string, unknown> = { quantity_per_hour: parseNonNegative(f.quantityPerHour) }
    if (f.schedule.length > 0) {
      params.schedule = f.schedule.map((r) => ({ days: [...r.days].sort((a, b) => a - b), from: parseIntegerIn(r.from, 0, 24), to: parseIntegerIn(r.to, 0, 24) }))
    }
    return params
  }
  if (f.method === 'flow_ratio') {
    const params: Record<string, unknown> = { flow: f.ratioFlow, ratio: parseNonNegative(f.ratio) }
    if (f.offsetPerHour.trim() !== '') params.offset_per_hour = parseNumber(f.offsetPerHour)
    return params
  }
  if (f.method === 'nominal_power') {
    const params: Record<string, unknown> = { power_per_hour: parseNonNegative(f.powerPerHour), running_flow: f.runningFlow }
    if (f.runningThreshold.trim() !== '') params.running_threshold = parseNonNegative(f.runningThreshold)
    if (f.loadPercent.trim() !== '') params.load = Math.round((parseNumber(f.loadPercent) ?? 100) * 1e4) / 1e6
    if (f.idlePerHour.trim() !== '') params.idle_per_hour = parseNonNegative(f.idlePerHour)
    return params
  }
  if (f.method === 'stock_balance') {
    const params: Record<string, unknown> = { stock: f.stock, window_hours: parseIntegerIn(f.windowHours, 1, MAX_BALANCE_WINDOW) }
    if (f.ignoredFlows.length > 0) params.ignore = [...f.ignoredFlows]
    if (f.minChange.trim() !== '') params.min_change = parseNonNegative(f.minChange)
    return params
  }
  return { ...profileParams(f), ...(f.totalMode === 'anchor' ? { anchor: f.anchor } : { total_per_day: parseNonNegative(f.totalPerDay) }) }
}

/**
 * Corps de POST / PUT. À n'appeler que si `validateForm` ne renvoie rien. `code` : seulement à la création.
 * Les dates vides sont envoyées en `null` (une modification peut ainsi les effacer) ; le délai de bascule n'existe que pour un capteur ou une source manuelle.
 */
export function buildInput(f: SourceForm, code?: string): SourceInput {
  const body: SourceInput = {
    ...(code ? { code } : {}),
    kind: f.kind,
    // Un seul nom, en texte simple : `names: null` retire d'éventuelles traductions héritées (comme pour les éléments de l'usine).
    name: f.name.trim() || null,
    names: null,
    priority: parseIntegerIn(f.priority, 1, 9999) ?? 1,
    status: f.kind === 'sensor' ? statusFromHardware(f.hardwareStatus) : f.status,
    valid_from: f.validFrom.trim() || null,
    valid_to: f.validTo.trim() || null,
  }
  if (f.kind !== 'estimate') body.stale_after_hours = parseIntegerIn(f.staleAfterHours, 0, MAX_STALE_HOURS) ?? DEFAULT_STALE_HOURS
  // Toujours envoyé : un champ vidé remet la valeur par défaut (null) au lieu de laisser l'ancienne tolérance.
  body.drift_tolerance_pct = parseTolerance(f.driftTolerance) ?? null
  if (f.kind === 'sensor') {
    body.sensor = {
      ...(code ? { protocol: NEUTRAL_PROTOCOL } : {}), model: f.model.trim() || null, status: f.hardwareStatus,
      nature: f.nature, factor: parseFactor(f.factor) ?? DEFAULT_SENSOR_FACTOR,
      // Le rebouclage n'a de sens que pour un index : une valeur instantanée l'efface (null).
      rollover: f.nature === 'index' ? (parseRollover(f.rollover) ?? null) : null,
      max_gap_minutes: parseIntegerIn(f.maxGapMinutes, 1, Number.MAX_SAFE_INTEGER) ?? DEFAULT_MAX_GAP_MINUTES,
    }
  } else if (f.kind === 'estimate') {
    body.method = f.method
    body.params = estimateParams(f)
  } else {
    // `entry` n'est envoyé que pour la saisie par jour : l'absence veut dire « index », comme avant.
    body.params = { ...(f.entry === 'day' ? { entry: 'day' } : {}), ...(f.distribute === 'profile' ? { distribute: 'profile', ...profileParams(f) } : { distribute: 'flat' }) }
  }
  return body
}

// ----------------------------------------------------------------------------- liste et ordre de priorité
/** Les sources à afficher : par priorité (puis code), les sources retirées à la fin. */
export function sortSources<T extends Pick<FlowSource, 'code' | 'priority' | 'status'>>(list: readonly T[]): T[] {
  const retired = (s: T) => (s.status === 'retired' ? 1 : 0)
  return [...list].sort((a, b) => retired(a) - retired(b) || a.priority - b.priority || a.code.localeCompare(b.code))
}

const movable = (s: Pick<FlowSource, 'status'>) => s.status === 'active' || s.status === 'planned'

/** Codes réordonnables (actives et prévues), dans l'ordre affiché : c'est ce que PUT .../order attend, dans le nouvel ordre. */
export function movableCodes(list: readonly Pick<FlowSource, 'code' | 'priority' | 'status'>[]): string[] {
  return sortSources(list).filter(movable).map((s) => s.code)
}

/** Nouvel ordre après avoir monté (-1) ou descendu (+1) une source ; null si impossible (bord de la liste, source non déplaçable). */
export function moveCode(codes: readonly string[], code: string, dir: -1 | 1): string[] | null {
  const i = codes.indexOf(code)
  const j = i + dir
  if (i < 0 || j < 0 || j >= codes.length) return null
  const out = [...codes]
  ;[out[i], out[j]] = [out[j], out[i]]
  return out
}

/** Priorité proposée pour une nouvelle source : après toutes les autres (sources retirées exclues). */
export function nextPriority(list: readonly Pick<FlowSource, 'priority' | 'status'>[]): number {
  return list.filter((s) => s.status !== 'retired').reduce((m, s) => Math.max(m, s.priority), 0) + 1
}

/** Retirer cette source laisse-t-il le flux sans aucune source en service ou prévue ? */
export function isLastActive(list: readonly Pick<FlowSource, 'code' | 'status'>[], code: string): boolean {
  return !list.some((s) => s.code !== code && movable(s))
}

// ----------------------------------------------------------------------------- états
export type StateTone = 'good' | 'warn' | 'bad' | 'idle'

/** Ton d'un état (la couleur n'est jamais seule : le libellé et l'icône l'accompagnent). */
export const STATE_TONE: Record<SourceState, StateTone> = { ok: 'good', silent: 'warn', never: 'warn', planned: 'idle', faulty: 'bad', retired: 'idle' }

const STATE_HINT: Record<SourceState, TKey> = {
  ok: 'sources.state.ok.hint', silent: 'sources.state.silent.hint', never: 'sources.state.never.hint', planned: 'sources.state.planned.hint',
  faulty: 'sources.state.faulty.hint', retired: 'sources.state.retired.hint',
}

/**
 * Explication de l'état d'une source. « Silencieux » ou « Jamais reçu » ne disent « une autre source a pris le relais » que si c'est vrai (`relayed`) :
 * sans relais (ou ancienne API sans le champ), le texte dit qu'aucune autre source ne la remplace.
 */
export function stateHintKey(s: Pick<FlowSource, 'state' | 'relayed' | 'kind' | 'method'>): TKey {
  // « Jamais reçu » ne vaut que pour un capteur : une estimation ou des relevés manuels sans valeur disent pourquoi (le flux dont elle dépend n'a pas de valeur, aucun relevé saisi).
  if (s.state === 'never' && s.kind === 'estimate' && s.method === 'stock_balance') return 'sources.state.never.balance.hint'
  if (s.state === 'never' && s.kind === 'estimate') return s.method === 'flow_ratio' || s.method === 'nominal_power' ? 'sources.state.never.estimateDep.hint' : 'sources.state.never.estimate.hint'
  if (s.state === 'never' && s.kind === 'manual') return 'sources.state.never.manual.hint'
  if (s.state === 'silent' && !s.relayed) return 'sources.state.silent.noRelay.hint'
  if (s.state === 'never' && !s.relayed) return 'sources.state.never.noRelay.hint'
  return STATE_HINT[s.state]
}

/** Libellé de l'état : « Jamais reçu » pour un capteur, « Aucune valeur » pour une estimation ou des relevés manuels qui n'en ont encore fourni aucune. */
export const stateLabelKey = (s: Pick<FlowSource, 'state' | 'kind'>): TKey =>
  s.state === 'never' && s.kind !== 'sensor' ? 'sources.state.never.value' : STATE_LABEL[s.state]
const STATE_LABEL: Record<SourceState, TKey> = {
  ok: 'sources.state.ok', silent: 'sources.state.silent', never: 'sources.state.never', planned: 'sources.state.planned', faulty: 'sources.state.faulty',
  retired: 'sources.state.retired',
}

/** Part (0..1) des heures de référence de la période qui reviennent à cette source ; null si la période n'a aucune référence. */
export function referenceShare(list: readonly Pick<FlowSource, 'code' | 'stats'>[], code: string): number | null {
  const total = list.reduce((a, s) => a + (s.stats?.reference_hours ?? 0), 0)
  const mine = list.find((s) => s.code === code)?.stats?.reference_hours ?? 0
  return total > 0 ? mine / total : null
}

/** Répartition de la valeur de référence : les types qui comptent, dans l'ordre capteur, estimation, manuel. */
export function shareParts(shares: FlowSourcesResponse['reference_shares']): { kind: SourceKind; share: number }[] {
  return KINDS.map((kind) => ({ kind, share: shares?.[kind] ?? 0 })).filter((p) => p.share > 0.0005)
}

/**
 * Écart moyen à la référence, avec signe explicite : « +3,2 % », « −1,5 % », « 0 % ». `gap_pct` est déjà en POURCENT (convention de l'API : `*_pct`).
 * null = rien à comparer (c'est la référence elle-même, ou aucune heure commune).
 */
export function fmtGap(gapPct: number | null | undefined): string | null {
  if (gapPct === null || gapPct === undefined || !Number.isFinite(gapPct)) return null
  const rounded = Math.round(gapPct * 10) / 10
  if (rounded === 0) return '0 %'
  const body = new Intl.NumberFormat(getLocale(), { maximumFractionDigits: 1, useGrouping: 'always' }).format(Math.abs(rounded))
  return `${rounded > 0 ? '+' : '−'}${body} %`
}

// ----------------------------------------------------------------------------- événements
export interface FallbackAlert {
  id: number
  sourceCode: string
  sourceName: string
  sourceKind: SourceKind | null
  since: string
  toCode: string | null
  toName: string | null
}

/** Bascules automatiques EN COURS (événement `fallback` sans fin) : « le capteur X ne fournit plus de valeur depuis... ». */
export function openFallbacks(events: readonly SourceEvent[], sources: readonly Pick<FlowSource, 'code' | 'name' | 'kind'>[]): FallbackAlert[] {
  const byCode = new Map(sources.map((s) => [s.code, s]))
  return events
    .filter((e) => e.kind === 'fallback' && e.ended_at === null)
    .sort((a, b) => Date.parse(a.started_at) - Date.parse(b.started_at) || a.id - b.id)
    .map((e) => {
      const src = byCode.get(e.source_code)
      const to = e.fallback_to ? byCode.get(e.fallback_to) : undefined
      return {
        id: e.id, sourceCode: e.source_code, sourceName: src?.name || e.source_name || e.source_code, sourceKind: src?.kind ?? null, since: e.started_at,
        toCode: e.fallback_to, toName: e.fallback_to ? (to?.name || e.fallback_to) : null,
      }
    })
}

export interface DriftAlert {
  id: number
  sourceCode: string
  sourceName: string
  againstCode: string | null
  againstName: string
  /** Écart signé en % (source - comparaison) ; null si le serveur ne l'a pas donné. */
  gapPct: number | null
  tolerancePct: number | null
  since: string
}

/** Dérives EN COURS (événement `drift` sans fin) : « écart de 22 % entre A et B depuis le... ». Le libellé reste neutre : on ne dit pas laquelle des deux sources se trompe. */
export function openDrifts(events: readonly SourceEvent[], sources: readonly Pick<FlowSource, 'code' | 'name'>[]): DriftAlert[] {
  const byCode = new Map(sources.map((s) => [s.code, s]))
  const nameOf = (code: string | null, fallback: string | null): string => (code ? (byCode.get(code)?.name || fallback || code) : (fallback ?? ''))
  return events
    .filter((e) => e.kind === 'drift' && e.ended_at === null)
    .sort((a, b) => Date.parse(a.started_at) - Date.parse(b.started_at) || a.id - b.id)
    .map((e) => ({
      id: e.id, sourceCode: e.source_code, sourceName: nameOf(e.source_code, e.source_name), againstCode: e.against ?? null, againstName: nameOf(e.against ?? null, null),
      gapPct: e.gap_pct ?? null, tolerancePct: e.tolerance_pct ?? null, since: e.started_at,
    }))
}

/** Écart sans signe pour une phrase neutre (« 22,4 % ») ; null si absent. */
export function fmtGapAbs(gapPct: number | null | undefined): string | null {
  if (gapPct === null || gapPct === undefined || !Number.isFinite(gapPct)) return null
  return `${new Intl.NumberFormat(getLocale(), { maximumFractionDigits: 1, useGrouping: 'always' }).format(Math.abs(Math.round(gapPct * 10) / 10))} %`
}

/** Tolérance effective d'une source : la sienne, sinon la valeur par défaut ; `off` quand le contrôle est désactivé (0). */
export function effectiveTolerance(s: Pick<FlowSource, 'drift_tolerance_pct'>): { pct: number; custom: boolean; off: boolean } {
  const v = s.drift_tolerance_pct
  if (v === null || v === undefined) return { pct: DEFAULT_DRIFT_TOLERANCE, custom: false, off: false }
  return { pct: v, custom: true, off: v === 0 }
}

// ----------------------------------------------------------------------------- période et choix de flux
/** Les `days` derniers jours locaux, aujourd'hui compris (`to` exclu : demain). */
export function defaultPeriod(now: number, timezone: string, days = PERIOD_DAYS): { from: string; to: string } {
  const today = localDate(now, timezone)
  return { from: addDays(today, -(days - 1)), to: addDays(today, 1) }
}

export interface FlowChoice { code: string; label: string; unit: string }

/** Flux proposés pour « l'autre flux » d'une estimation : « Ressource : Origine → Destination », sans le flux courant. */
export function flowChoices(graph: Pick<GraphResponse, 'edges' | 'nodes' | 'resources'> | null | undefined, exclude: string): FlowChoice[] {
  if (!graph) return []
  const nodes = new Map(graph.nodes.map((n) => [n.code, n.name]))
  const resources = new Map(graph.resources.map((r) => [r.code, r]))
  return graph.edges
    .filter((e) => e.code !== exclude)
    .map((e) => {
      const r = resources.get(e.resource)
      return { code: e.code, unit: r?.unit ?? '', label: `${r?.name ?? e.resource} : ${nodes.get(e.from_entity) ?? e.from_entity} → ${nodes.get(e.to_entity) ?? e.to_entity}` }
    })
    .sort((a, b) => a.label.localeCompare(b.label))
}

export interface StockChoice { code: string; name: string; /** Les autres flux de ce stock (même ressource) : ceux que le bilan lit, ou que l'on déclare nuls. */ others: FlowChoice[] }

/** Stocks dont le bilan peut donner ce flux : l'un de ses deux bouts, s'il stocke la ressource du flux. */
export function stockChoices(graph: Pick<GraphResponse, 'edges' | 'nodes' | 'resources'> | null | undefined, flow: string): StockChoice[] {
  const own = graph?.edges.find((e) => e.code === flow)
  if (!graph || !own) return []
  const labels = new Map(flowChoices(graph, flow).map((c) => [c.code, c]))
  return graph.nodes
    .filter((n) => (n.code === own.from_entity || n.code === own.to_entity) && (n.storage ?? []).some((s) => s.resource === own.resource))
    .map((n) => ({
      code: n.code, name: n.name,
      others: graph.edges.filter((e) => e.code !== flow && e.resource === own.resource && (e.from_entity === n.code || e.to_entity === n.code))
        .flatMap((e) => labels.get(e.code) ?? []).sort((a, b) => a.label.localeCompare(b.label)),
    }))
}

// ----------------------------------------------------------------------------- relevés d'index
/** Du plus récent au plus ancien. */
export function sortReadings(list: readonly SourceReading[]): SourceReading[] {
  return [...list].sort((a, b) => Date.parse(b.ts) - Date.parse(a.ts) || b.id - a.id)
}

/** Identifiants des relevés dont l'index est PLUS BAS que celui du relevé précédent (remise à zéro du compteur : l'intervalle est ignoré). */
export function resetReadingIds(list: readonly SourceReading[]): Set<number> {
  const asc = [...list].sort((a, b) => Date.parse(a.ts) - Date.parse(b.ts) || a.id - b.id)
  const out = new Set<number>()
  for (let i = 1; i < asc.length; i++) if (asc[i].index_value < asc[i - 1].index_value) out.add(asc[i].id)
  return out
}

/** Le relevé à ajouter casserait-il la suite croissante des index (plus bas que le précédent, ou plus haut que le suivant) ? */
export function readingDrops(list: readonly SourceReading[], ts: number, index: number): boolean {
  const before = list.filter((r) => Date.parse(r.ts) < ts).sort((a, b) => Date.parse(b.ts) - Date.parse(a.ts))[0]
  const after = list.filter((r) => Date.parse(r.ts) > ts).sort((a, b) => Date.parse(a.ts) - Date.parse(b.ts))[0]
  return (before !== undefined && index < before.index_value) || (after !== undefined && index > after.index_value)
}

/** « AAAA-MM-JJTHH:mm » (champ datetime-local) pour un instant, en heure LOCALE de l'usine. */
export function toLocalInput(epoch: number, timezone: string): string {
  const p = zonedParts(epoch, timezone)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${p.y}-${pad(p.m)}-${pad(p.d)}T${pad(p.h)}:${pad(p.min)}`
}

/** Champ datetime-local (heure de l'usine) -> instant en ms ; null si illisible. */
export function fromLocalInput(text: string, timezone: string): number | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/.exec(text.trim())
  if (!m) return null
  const [y, mo, d, h, min] = m.slice(1).map(Number)
  if (mo < 1 || mo > 12 || d < 1 || d > 31 || h > 23 || min > 59) return null
  const epoch = zonedToEpoch({ y, m: mo, d, h, min }, timezone)
  const back = zonedParts(epoch, timezone)
  return back.d === d && back.m === mo ? epoch : null
}

export type ReadingProblem = 'when_invalid' | 'when_future' | 'index_invalid'
export interface ReadingForm { when: string; index: string }

export function readingProblems(f: ReadingForm, now: number, timezone: string): Partial<Record<'when' | 'index', ReadingProblem>> {
  const out: Partial<Record<'when' | 'index', ReadingProblem>> = {}
  const at = fromLocalInput(f.when, timezone)
  if (at === null) out.when = 'when_invalid'
  else if (at > now + 60_000) out.when = 'when_future'
  if (parseNonNegative(f.index) === null) out.index = 'index_invalid'
  return out
}

/** Corps de POST /sources/{code}/readings ; null si le formulaire est invalide. */
export function readingBody(f: ReadingForm, timezone: string): { ts: string; index_value: number } | null {
  const at = fromLocalInput(f.when, timezone)
  const index = parseNonNegative(f.index)
  return at === null || index === null ? null : { ts: toApiTime(at), index_value: index }
}

// ----------------------------------------------------------------------------- valeur estimée du jour (NOTES_O.md §13.1)
/** Source manuelle dont la saisie est une quantité par jour (et non des relevés d'index). */
export const isDayEntry = (s: Pick<FlowSource, 'kind' | 'params'>): boolean => s.kind === 'manual' && s.params?.entry === 'day'

/** Saisir une valeur du jour : permission `data.correct` (admin, gestionnaire) ; sans authentification le serveur ouvre tout. */
export function canEditDays(state: AuthState): boolean {
  return state.kind === 'off' || (state.kind === 'ready' && hasPermission(state.user, 'data.correct'))
}

/** Du jour le plus récent au plus ancien. */
export function sortDays(list: readonly SourceDay[]): SourceDay[] {
  return [...list].sort((a, b) => (a.day < b.day ? 1 : a.day > b.day ? -1 : 0))
}

export type DayProblem = 'day_invalid' | 'day_future' | 'quantity_invalid'
export interface DayForm { day: string; quantity: string }

const isoDay = (text: string): boolean => {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(text)) return false
  const { y, m, d } = parseDate(text)
  const t = new Date(Date.UTC(y, m - 1, d))
  return t.getUTCFullYear() === y && t.getUTCMonth() === m - 1 && t.getUTCDate() === d
}

/** Problèmes du formulaire : jour illisible, jour futur (jour local de l'USINE, jamais celui du navigateur), quantité absente ou négative. */
export function dayProblems(f: DayForm, now: number, timezone: string): Partial<Record<'day' | 'quantity', DayProblem>> {
  const out: Partial<Record<'day' | 'quantity', DayProblem>> = {}
  if (!isoDay(f.day)) out.day = 'day_invalid'
  else if (f.day > localDate(now, timezone)) out.day = 'day_future'
  if (parseNonNegative(f.quantity) === null) out.quantity = 'quantity_invalid'
  return out
}

/** Corps de PUT /sources/{code}/days/{day} ; null si le formulaire est invalide. */
export function dayBody(f: DayForm): { quantity: number } | null {
  const quantity = parseNonNegative(f.quantity)
  return quantity === null || !isoDay(f.day) ? null : { quantity }
}

// ----------------------------------------------------------------------------- comparaison des séries
export interface ComparisonSeries {
  code: string
  name: string
  values: (number | null)[]
  /** Heures de la case qui ont une valeur (pas du jour : une journée incomplète se voit). */
  hours: number[]
  /** L'application utilise cette source à cet instant : trait épais. */
  used: boolean[]
  /** Capteur silencieux : moyenne entre deux lectures, en pointillés. */
  gap: boolean[]
}
export interface Comparison { times: string[]; series: ComparisonSeries[] }

/**
 * Une courbe par source sur un même axe : l'union des instants, dans l'ordre. Un instant sans valeur est un TROU (null), jamais zéro.
 * La source UTILISÉE par l'application est marquée instant par instant (`used`) : pas de courbe de référence en double. Une valeur enregistrée directement
 * ou corrigée à la main (référence sans source) a sa propre courbe. Une source sans aucune valeur n'est pas dessinée.
 */
export function buildComparison(data: FlowSourcesSeriesResponse, nameOf: (code: string) => string, directName: string, isSensor: (code: string) => boolean = () => false): Comparison {
  const stamp = (t: string) => Date.parse(t)
  // Un même instant peut arriver écrit de deux façons (+01:00 ou Z) : on le garde une seule fois.
  const byInstant = new Map<number, string>()
  for (const p of [...data.reference, ...data.sources.flatMap((s) => s.points)]) if (!byInstant.has(stamp(p.t))) byInstant.set(stamp(p.t), p.t)
  const entries = [...byInstant.entries()].sort((a, b) => a[0] - b[0])
  const reference = new Map(data.reference.map((p) => [stamp(p.t), p]))
  const line = (code: string, name: string, points: SourcePoint[], direct: boolean): ComparisonSeries => {
    const at = new Map(points.map((p) => [stamp(p.t), p]))
    const row = entries.map(([k]) => at.get(k))
    const sensor = !direct && isSensor(code)
    return {
      code, name, values: row.map((p) => p?.v ?? null), hours: row.map((p) => p?.hours ?? 0),
      used: entries.map(([k], i) => row[i]?.v != null && (direct || reference.get(k)?.source === code)),
      gap: row.map((p) => sensor && (p?.estimated ?? 0) > 0),
    }
  }
  const series = data.sources.map((s) => line(s.code, nameOf(s.code), s.points, false))
  const own = data.reference.filter((p) => !p.source)
  if (own.length > 0) series.push(line('', directName, own, true))
  return { times: entries.map(([, t]) => t), series: series.filter((s) => s.values.some((v) => v !== null)) }
}

/** Les quatre tracés d'une source : fin ou épais (utilisée), plein ou pointillé (silence). Le trait fin s'arrête là où le trait épais prend la suite (sinon il remplirait ses pointillés) ; chaque tracé reprend le point voisin pour que les traits se touchent. */
export function comparisonStrokes(s: ComparisonSeries): { bold: boolean; dashed: boolean; values: (number | null)[] }[] {
  const keep = (test: (i: number) => boolean) => s.values.map((v, i) => (v !== null && test(i) ? v : null))
  const near = (i: number, test: (i: number) => boolean) => test(i) || (i > 0 && test(i - 1)) || (i < s.values.length - 1 && test(i + 1))
  const usedGap = (i: number) => s.used[i] && s.gap[i]
  return [
    { bold: false, dashed: false, values: keep((i) => !s.gap[i] && near(i, (j) => s.values[j] !== null && !s.used[j])) },
    { bold: false, dashed: true, values: keep((i) => near(i, (j) => s.gap[j] && !s.used[j])) },
    { bold: true, dashed: false, values: keep((i) => s.used[i] && !s.gap[i]) },
    { bold: true, dashed: true, values: keep((i) => s.used[i] && near(i, usedGap)) },
  ].filter((x) => x.values.some((v) => v !== null))
}

/** Un point seul entre deux trous : aucune ligne ne le montrerait, il lui faut un symbole. */
export const isLonePoint = (values: (number | null)[], i: number): boolean =>
  values[i] !== null && (values[i - 1] ?? null) === null && (values[i + 1] ?? null) === null

// ----------------------------------------------------------------------------- invalidations
/** Première clé des requêtes que change une écriture de sources ou de relevés : valeurs de référence, graphe, séries, coûts, couverture, qualité. */
const AFFECTED_HEADS = new Set([
  'sources', 'flows', 'graph', 'series', 'entity-series', 'entity-flows', 'balance', 'bill', 'costs', 'coverage', 'quality', 'data-quality', 'consistency',
])

export function isAffectedKey(queryKey: readonly unknown[]): boolean {
  return typeof queryKey[0] === 'string' && AFFECTED_HEADS.has(queryKey[0])
}

/** Pour les noms de séries : nom affiché d'une source, à défaut son code. */
export const sourceLabel = (s: Pick<FlowSource, 'code' | 'name'>): string => s.name || s.code

/** Un jour de la semaine (1 à 7) écrit dans la liste, trié et sans doublon. */
export function toggleDay(days: readonly number[], day: number): number[] {
  return days.includes(day) ? days.filter((d) => d !== day) : [...days, day].sort((a, b) => a - b)
}
