/**
 * Logique PURE du journal d'audit (testée dans auditModel.test.ts) : filtres -> paramètres de l'API, phrase d'une action, lignes de détail.
 * Le serveur n'envoie jamais de phrase : on la construit depuis `action`, `target` et `details` avec les clés `audit.action.<code>`.
 */
import type { AuditActor, AuditQuery, AuditRow } from '../../api/auditTypes'
import { roleLabel } from '../../auth/labels'
import { getLocale, type Params, type TFunction, type TKey } from '../../i18n/core'
import { addDays, localDate, startOfLocalDay, toApiTime } from '../../lib/time'
import { fmtInstant } from './model'

// ----------------------------------------------------------------------------- filtres
export type AuditPeriod = '24h' | '7d' | '30d' | '90d' | 'all' | 'custom'
export const AUDIT_PERIODS: readonly AuditPeriod[] = ['24h', '7d', '30d', '90d', 'all', 'custom']
export const AUDIT_CATEGORIES = ['auth', 'account', 'config', 'data'] as const
export const PAGE_SIZE = 50

export interface AuditFilters {
  period: AuditPeriod
  /** Jours LOCAUX de l'usine ('AAAA-MM-JJ'), pour la période libre : `fromDate` inclus, `toDate` inclus aussi (l'API reçoit le lendemain, borne exclue). */
  fromDate: string
  toDate: string
  category: '' | (typeof AUDIT_CATEGORIES)[number]
  /** Identifiant du compte auteur, en texte ('' = tout le monde). */
  actor: string
  /** Code de l'usine, `none` = actions communes (comptes), '' = toutes. */
  project: string
  q: string
}

/** Période par défaut : 7 jours. */
export const DEFAULT_AUDIT_FILTERS: AuditFilters = { period: '7d', fromDate: '', toDate: '', category: '', actor: '', project: '', q: '' }

const PERIOD_DAYS: Partial<Record<AuditPeriod, number>> = { '7d': 7, '30d': 30, '90d': 90 }

/** Vrai quand un filtre autre que la période par défaut est actif (pour proposer « Réinitialiser »). */
export function hasActiveFilters(f: AuditFilters): boolean {
  return f.period !== DEFAULT_AUDIT_FILTERS.period || f.category !== '' || f.actor !== '' || f.project !== '' || f.q.trim() !== ''
}

/**
 * Paramètres de GET /admin/audit. `now` (ms) fixe le début des périodes relatives : à l'appelant de le garder stable
 * pour que la clé de cache ne change pas à chaque affichage. `7d` = les 7 derniers jours locaux, aujourd'hui compris (début de journée à l'heure de l'usine) ;
 * `24h` = les 24 dernières heures. Les paramètres vides ne sont pas envoyés.
 */
export function toAuditQuery(f: AuditFilters, now: number, timezone: string): AuditQuery {
  const q: AuditQuery = {}
  if (f.period === '24h') q.from = toApiTime(now - 24 * 3600_000)
  else if (PERIOD_DAYS[f.period]) q.from = toApiTime(startOfLocalDay(addDays(localDate(now, timezone), -(PERIOD_DAYS[f.period]! - 1)), timezone))
  else if (f.period === 'custom') {
    if (isDay(f.fromDate)) q.from = toApiTime(startOfLocalDay(f.fromDate, timezone))
    if (isDay(f.toDate)) q.to = toApiTime(startOfLocalDay(addDays(f.toDate, 1), timezone))
  }
  if (f.category) q.category = f.category
  const actor = Number(f.actor)
  if (f.actor !== '' && Number.isInteger(actor) && actor > 0) q.actor = actor
  if (f.project) q.project = f.project
  if (f.q.trim()) q.q = f.q.trim().slice(0, 100)
  return q
}

const isDay = (v: string): boolean => /^\d{4}-\d{2}-\d{2}$/.test(v)

/** Période libre incohérente : début après la fin (l'API renverrait simplement une liste vide : on le dit). */
export const customRangeInvalid = (f: AuditFilters): boolean => f.period === 'custom' && isDay(f.fromDate) && isDay(f.toDate) && f.fromDate > f.toDate

// ----------------------------------------------------------------------------- codes d'action -> clés de traduction
/**
 * Une clé par code du catalogue `ACTIONS` de `backend/flowmon/audit.py` (le test le relit). Écrit par catégorie, sans les codes entre guillemets,
 * pour que le test « clés inconnues » ne confonde pas un code d'action avec une clé de traduction.
 */
const ACTION_KEYS: Record<string, Record<string, TKey>> = {
  auth: {
    login: 'audit.action.auth.login',
    login_failed: 'audit.action.auth.login_failed',
    login_blocked: 'audit.action.auth.login_blocked',
    password_change: 'audit.action.auth.password_change',
  },
  account: {
    register: 'audit.action.account.register',
    approve: 'audit.action.account.approve',
    reject: 'audit.action.account.reject',
    create: 'audit.action.account.create',
    edit: 'audit.action.account.edit',
    role_change: 'audit.action.account.role_change',
    disable: 'audit.action.account.disable',
    enable: 'audit.action.account.enable',
    reset_password: 'audit.action.account.reset_password',
    delete: 'audit.action.account.delete',
    session_revoke: 'audit.action.account.session_revoke',
    alert_settings: 'audit.action.account.alert_settings',
  },
  config: {
    resource_add: 'audit.action.config.resource_add',
    resource_edit: 'audit.action.config.resource_edit',
    zone_add: 'audit.action.config.zone_add',
    zone_edit: 'audit.action.config.zone_edit',
    entity_add: 'audit.action.config.entity_add',
    entity_edit: 'audit.action.config.entity_edit',
    flow_add: 'audit.action.config.flow_add',
    flow_edit: 'audit.action.config.flow_edit',
    resource_delete: 'audit.action.config.resource_delete',
    zone_delete: 'audit.action.config.zone_delete',
    entity_delete: 'audit.action.config.entity_delete',
    flow_delete: 'audit.action.config.flow_delete',
    order: 'audit.action.config.order',
    site_edit: 'audit.action.config.site_edit',
    schedule_edit: 'audit.action.config.schedule_edit',
    alert_rule_edit: 'audit.action.config.alert_rule_edit',
    alert_recipient_add: 'audit.action.config.alert_recipient_add',
    alert_recipient_edit: 'audit.action.config.alert_recipient_edit',
    alert_recipient_remove: 'audit.action.config.alert_recipient_remove',
    source_add: 'audit.action.config.source_add',
    source_edit: 'audit.action.config.source_edit',
    source_delete: 'audit.action.config.source_delete',
    source_reorder: 'audit.action.config.source_reorder',
    reading_add: 'audit.action.config.reading_add',
    reading_delete: 'audit.action.config.reading_delete',
    source_day_set: 'audit.action.config.source_day_set',
    source_day_delete: 'audit.action.config.source_day_delete',
    sensor_add: 'audit.action.config.sensor_add',
    sensor_edit: 'audit.action.config.sensor_edit',
    sensor_delete: 'audit.action.config.sensor_delete',
    ingest_token_create: 'audit.action.config.ingest_token_create',
    ingest_token_revoke: 'audit.action.config.ingest_token_revoke',
    price_version_add: 'audit.action.config.price_version_add',
    price_version_edit: 'audit.action.config.price_version_edit',
    price_version_delete: 'audit.action.config.price_version_delete',
    price_series_add: 'audit.action.config.price_series_add',
    price_series_edit: 'audit.action.config.price_series_edit',
    price_series_delete: 'audit.action.config.price_series_delete',
    price_values_edit: 'audit.action.config.price_values_edit',
    delivery_add: 'audit.action.config.delivery_add',
    delivery_price: 'audit.action.config.delivery_price',
    delivery_delete: 'audit.action.config.delivery_delete',
    gauge_add: 'audit.action.config.gauge_add',
    gauge_delete: 'audit.action.config.gauge_delete',
    refill_price: 'audit.action.config.refill_price',
    refill_dismiss: 'audit.action.config.refill_dismiss',
    project_create: 'audit.action.config.project_create',
    project_delete: 'audit.action.config.project_delete',
    timezone_change: 'audit.action.config.timezone_change',
  },
  data: {
    correct: 'audit.action.data.correct',
    restore: 'audit.action.data.restore',
    purge_simulated: 'audit.action.data.purge_simulated',
  },
}

/** Nombre de codes connus (le test compare avec le catalogue du serveur). */
export const KNOWN_ACTION_CODES: string[] = Object.entries(ACTION_KEYS).flatMap(([category, names]) => Object.keys(names).map((n) => `${category}.${n}`))

/** Clé de la phrase d'un code d'action ; undefined pour un code inconnu (version plus récente du serveur). */
export function actionKey(code: string): TKey | undefined {
  const dot = code.indexOf('.')
  if (dot < 0) return undefined
  const table = Object.prototype.hasOwnProperty.call(ACTION_KEYS, code.slice(0, dot)) ? ACTION_KEYS[code.slice(0, dot)] : undefined
  const name = code.slice(dot + 1)
  return table && Object.prototype.hasOwnProperty.call(table, name) ? table[name] : undefined
}

/** Repli lisible d'un code inconnu : `config.price_version_edit` -> « config · price version edit ». */
export function humanizeAction(code: string): string {
  const [category, ...rest] = code.split('.')
  const words = (rest.length ? rest.join(' ') : category).replace(/[_-]+/g, ' ').trim()
  return rest.length ? `${category} · ${words}` : words
}

// ----------------------------------------------------------------------------- personnes et cibles
/** Nom de la cible d'une action : libellé, sinon code ; null quand il n'y a pas de cible. */
export function targetName(row: Pick<AuditRow, 'target'>): string | null {
  const t = row.target
  return t ? (t.label?.trim() || t.code?.trim() || null) : null
}

/** « Nom (e-mail) », ou l'un des deux ; null s'il n'y a ni l'un ni l'autre. */
export function personText(actor: AuditActor | null | undefined): string | null {
  if (!actor) return null
  const name = actor.name?.trim()
  const email = actor.email?.trim()
  if (name && email && name.toLowerCase() !== email.toLowerCase()) return `${name} (${email})`
  return name || email || null
}

const LOGIN_ACTIONS = new Set(['auth.login_failed', 'auth.login_blocked'])

/** Texte de la colonne « Personne » : l'auteur, ou pourquoi il n'y en a pas (connexion refusée, ligne de commande, serveur sans authentification). */
export function authorText(row: Pick<AuditRow, 'actor' | 'source' | 'action'>, t: TFunction): string {
  const who = personText(row.actor)
  if (who) return who
  if (row.source === 'cli') return t('audit.person.cli')
  if (LOGIN_ACTIONS.has(row.action)) return t('audit.person.anonymous')
  return t('audit.person.none')
}

// ----------------------------------------------------------------------------- valeurs et champs
/** Intitulés des champs modifiés ; un champ inconnu garde son nom lisible (`valid_from` -> « valid from »). */
const FIELD_KEYS: Record<string, TKey> = {
  name: 'audit.field.name', display_name: 'audit.field.display_name', email: 'audit.field.email', role: 'audit.field.role', status: 'audit.field.status',
  description: 'audit.field.description', unit: 'audit.field.unit', category: 'audit.field.category', color: 'audit.field.color', icon: 'audit.field.icon',
  valuation: 'audit.field.valuation', parent: 'audit.field.parent', boundary: 'audit.field.boundary', zone: 'audit.field.zone',
  from: 'audit.field.from', to: 'audit.field.to', resource: 'audit.field.resource', usage: 'audit.field.usage', max: 'audit.field.max',
  low_pct: 'audit.field.low_pct', loss: 'audit.field.loss', rhythm: 'audit.field.rhythm', label: 'audit.field.label',
  valid_from: 'audit.field.valid_from', valid_to: 'audit.field.valid_to', series_code: 'audit.field.series_code',
  series_multiplier: 'audit.field.series_multiplier', series_adder: 'audit.field.series_adder', periods: 'audit.field.periods',
  weekly: 'audit.field.weekly', closures: 'audit.field.closures', enabled: 'audit.field.enabled', severity: 'audit.field.severity',
  quantity: 'audit.field.quantity', kind: 'audit.field.kind', method: 'audit.field.method', params: 'audit.field.params',
  priority: 'audit.field.priority', stale_after_hours: 'audit.field.stale_after_hours', alert_email: 'audit.field.alert_email',
  alert_min_severity: 'audit.field.alert_min_severity', min_severity: 'audit.field.alert_min_severity', language: 'audit.field.language', timezone: 'audit.field.timezone',
}

const humanizeField = (key: string): string => key.replace(/[_-]+/g, ' ').trim()

/** Intitulé d'un champ de `details.changes`. `flow <code>: <champ>` (équipement dont un flux a changé) : le code, puis l'intitulé du champ. */
export function fieldLabel(key: string, t: TFunction): string {
  const flow = /^flow (.+): (\w+)$/.exec(key)          // le code d'un flux contient lui-même « : » (`a>b:elec`)
  if (flow) return `${t('audit.field.flowPrefix', { code: flow[1] })} · ${fieldLabel(flow[2], t)}`
  return Object.prototype.hasOwnProperty.call(FIELD_KEYS, key) ? t(FIELD_KEYS[key]) : humanizeField(key)
}

const STATUS_KEYS: Record<string, TKey> = { pending: 'admin.status.pending', active: 'admin.status.active', disabled: 'admin.status.disabled' }
const SEVERITY_KEYS: Record<string, TKey> = { info: 'alerts.severity.info', warning: 'alerts.severity.warning', critical: 'alerts.severity.critical' }
const MAX_VALUE_CHARS = 140

/** Valeur d'un changement, lisible : vide -> « — », booléen -> oui / non, rôle et statut traduits, objet -> JSON court. */
export function fmtValue(field: string, value: unknown, t: TFunction): string {
  if (value === null || value === undefined || value === '') return '—'
  if (typeof value === 'boolean') return t(value ? 'audit.value.yes' : 'audit.value.no')
  if (typeof value === 'string') {
    if (field === 'role') return roleLabel(t, value)
    if (field === 'status' && STATUS_KEYS[value]) return t(STATUS_KEYS[value])
    if ((field === 'severity' || field === 'alert_min_severity' || field === 'min_severity') && SEVERITY_KEYS[value]) return t(SEVERITY_KEYS[value])
    return clip(value)
  }
  if (typeof value === 'number') return Number.isInteger(value) || !Number.isFinite(value) ? String(value) : new Intl.NumberFormat(getLocale(), { maximumFractionDigits: 3 }).format(value)
  try {
    return clip(JSON.stringify(value))
  } catch {
    return clip(String(value))
  }
}

const clip = (s: string): string => (s.length > MAX_VALUE_CHARS ? `${s.slice(0, MAX_VALUE_CHARS)}…` : s)

/** Une ligne `Champ : ancien → nouveau` par entrée de `details.changes` (ordre du serveur). Les entrées mal formées sont ignorées. */
export function changeLines(row: Pick<AuditRow, 'details'>, t: TFunction): string[] {
  const changes = row.details?.changes
  if (!changes || typeof changes !== 'object') return []
  const out: string[] = []
  for (const [field, pair] of Object.entries(changes)) {
    if (!Array.isArray(pair) || pair.length !== 2) continue
    out.push(t('audit.change', { field: fieldLabel(field, t), from: fmtValue(field, pair[0], t), to: fmtValue(field, pair[1], t) }))
  }
  return out
}

/** Lignes de détail hors changements : motif d'une correction, heure corrigée, flux ajoutés ou retirés d'un équipement. */
export function extraLines(row: Pick<AuditRow, 'details' | 'action'>, t: TFunction, timezone: string): string[] {
  const d = row.details ?? {}
  const out: string[] = []
  // Connexion refusée : le motif (pending / disabled) est déjà dans la phrase ; pour une correction c'est le texte saisi par la personne.
  if (typeof d.reason === 'string' && d.reason.trim() && row.action !== 'auth.login_blocked') out.push(t('audit.detail.reason', { reason: d.reason.trim() }))
  if (typeof d.hour === 'string' && d.hour) out.push(t('audit.detail.hour', { hour: fmtInstant(d.hour, timezone) }))
  for (const [key, label] of [['flows_added', 'audit.detail.flowsAdded'], ['flows_removed', 'audit.detail.flowsRemoved']] as const) {
    const list = d[key]
    if (Array.isArray(list) && list.length > 0) out.push(t(label, { list: list.map((x) => String(x)).join(', ') }))
  }
  return out
}

// ----------------------------------------------------------------------------- phrase
const REASON_KEYS: Record<string, TKey> = { pending: 'audit.reason.pending', disabled: 'audit.reason.disabled' }

/** Paramètres de la phrase : tous présents (« — » à défaut), pour qu'aucun marqueur `{...}` ne reste affiché. */
export function phraseParams(row: AuditRow, t: TFunction, timezone: string): Params {
  const d = row.details ?? {}
  const reason = typeof d.reason === 'string' ? d.reason : ''
  const role = typeof d.role === 'string' && d.role ? roleLabel(t, d.role) : '—'
  const count = typeof d.count === 'number' ? d.count : 0
  return {
    target: targetName(row) ?? '',
    role,
    scope: d.scope === 'all' ? t('audit.scope.every', { n: count }) : t('audit.scope.single'),
    reason: REASON_KEYS[reason] ? t(REASON_KEYS[reason]) : reason || '—',
    hour: typeof d.hour === 'string' && d.hour ? fmtInstant(d.hour, timezone) : '',
    n: count,
  }
}

/** Retire ce qui reste d'un marqueur sans valeur : `( )`, `:` ou `·` en fin de phrase, espaces doubles. */
export function tidyPhrase(s: string): string {
  return s.replace(/\(\s*\)/g, '').replace(/\s+/g, ' ').replace(/\s*[:·,-]\s*$/, '').trim()
}

/** Phrase d'une action (« Ajout de la ressource Vapeur ») ; code inconnu : « Autre action : config · foo bar », jamais une erreur. */
export function describeAction(row: AuditRow, t: TFunction, timezone: string): string {
  const key = actionKey(row.action)
  if (!key) return tidyPhrase(t('audit.action.unknown', { action: humanizeAction(row.action), target: targetName(row) ?? '' }))
  return tidyPhrase(t(key, phraseParams(row, t, timezone)))
}

/** Faut-il un bloc de détail dépliable pour cette ligne ? (il y a toujours l'IP et la source quand elles existent). */
export function hasDetail(row: AuditRow): boolean {
  return Object.keys(row.details?.changes ?? {}).length > 0 || row.ip !== null || row.source === 'cli' ||
    ['reason', 'hour', 'flows_added', 'flows_removed'].some((k) => k in (row.details ?? {}))
}

/** Usine d'une ligne : son nom (liste des facettes), sinon son code ; null = action commune à toutes les usines. */
export function projectText(row: Pick<AuditRow, 'project'>, names: ReadonlyMap<string, string>): string | null {
  return row.project === null ? null : names.get(row.project) || row.project
}

/** Les lignes d'une page de plus, sans doublon (une relecture pendant la pagination ne doit pas afficher deux fois la même ligne). */
export function mergePages(pages: readonly { rows: AuditRow[] }[]): AuditRow[] {
  const seen = new Set<number>()
  const out: AuditRow[] = []
  for (const p of pages) for (const r of p.rows) if (!seen.has(r.id)) { seen.add(r.id); out.push(r) }
  return out
}

/** Instant d'une ligne du journal, à la seconde près (deux actions rapprochées restent distinguables), dans le fuseau de l'usine et la langue courante. */
export function fmtAuditTime(iso: string | null | undefined, timeZone: string, locale: string): string {
  if (!iso) return '—'
  const ms = Date.parse(iso)
  if (Number.isNaN(ms)) return '—'
  return new Intl.DateTimeFormat(locale, { timeZone, day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23' }).format(new Date(ms))
}
