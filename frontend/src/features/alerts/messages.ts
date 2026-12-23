/**
 * Registre des messages d'alerte. Le serveur n'envoie jamais de texte : `message: { key: 'alerts.msg.<variante>', params: {...} }`, et c'est ici
 * (et dans les dictionnaires en/fr/it) que le texte est écrit.
 *
 * Règle de robustesse : un paramètre absent, nul, vide ou non numérique n'est JAMAIS écrit (ni « undefined », ni un 0 inventé). Chaque variante
 * a donc plusieurs FORMES, de la plus précise à la plus courte ; on prend la première dont tous les `{marqueurs}` ont une valeur. La dernière forme
 * n'a aucun marqueur. Une clé inconnue retombe sur la variante de la règle, puis sur un texte générique : jamais la clé brute à l'écran.
 */
import type { AlertMessage, AlertRow } from '../../api/alertTypes'
import { getLang, interpolate, templateIn, type TKey } from '../../i18n/core'
import { NBSP, fmtNumber, fmtPercent, prettyUnit } from '../../lib/format'

export type MessageVariant =
  | 'no_data' | 'off_hours_consumption' | 'abnormal_high' | 'max_exceeded' | 'stock_low' | 'source_fallback' | 'source_none' | 'source_drift'

/** Formes de chaque variante, de la plus précise à la plus courte (la dernière est sans marqueur). Clés écrites en toutes lettres. */
export const MESSAGE_FORMS: Record<MessageVariant, readonly TKey[]> = {
  no_data: ['alerts.msg.no_data', 'alerts.msg.no_data.short'],
  off_hours_consumption: ['alerts.msg.off_hours_consumption', 'alerts.msg.off_hours_consumption.value', 'alerts.msg.off_hours_consumption.short'],
  abnormal_high: ['alerts.msg.abnormal_high', 'alerts.msg.abnormal_high.value', 'alerts.msg.abnormal_high.short'],
  max_exceeded: ['alerts.msg.max_exceeded', 'alerts.msg.max_exceeded.value', 'alerts.msg.max_exceeded.short'],
  stock_low: ['alerts.msg.stock_low', 'alerts.msg.stock_low.level', 'alerts.msg.stock_low.short'],
  source_fallback: ['alerts.msg.source_fallback', 'alerts.msg.source_fallback.short'],
  source_none: ['alerts.msg.source_none'],
  source_drift: ['alerts.msg.source_drift', 'alerts.msg.source_drift.gap', 'alerts.msg.source_drift.short'],
}

/** Textes de repli quand ni la clé ni la règle ne sont connues (avec ou sans le code de la règle). */
export const UNKNOWN_FORMS: readonly TKey[] = ['alerts.msg.unknown', 'alerts.msg.unknown.short']

export const MESSAGE_VARIANTS = Object.keys(MESSAGE_FORMS) as MessageVariant[]

const PREFIX = 'alerts.msg.'
/** Autres noms que le serveur pourrait donner à une variante (l'exemple du contrat écrit `alerts.msg.off_hours`). */
const ALIASES: Record<string, MessageVariant> = {
  off_hours: 'off_hours_consumption',
  abnormal: 'abnormal_high',
  max: 'max_exceeded',
  stock: 'stock_low',
  fallback: 'source_fallback',
  drift: 'source_drift',
  'source_fallback.none': 'source_none',
  source_fallback_none: 'source_none',
  no_source: 'source_none',
}

/**
 * Variante d'une clé `alerts.msg.xxx[.suffixe]` : la clé exacte, un alias, puis la clé raccourcie d'un suffixe à la fois
 * (`alerts.msg.no_data.critical` -> `no_data`). null = inconnue.
 */
export function variantOf(key: string | null | undefined): MessageVariant | null {
  if (!key || !key.startsWith(PREFIX)) return null
  let rest = key.slice(PREFIX.length)
  while (rest) {
    if (rest in MESSAGE_FORMS) return rest as MessageVariant
    if (rest in ALIASES) return ALIASES[rest]
    const cut = rest.lastIndexOf('.')
    if (cut < 0) break
    rest = rest.slice(0, cut)
  }
  return null
}

// ----------------------------------------------------------------------------- paramètres
/** Nombre lisible dans une valeur d'API : un nombre fini, ou un texte numérique ; sinon null (absent, vide, NaN : jamais 0). */
export function toNumber(v: unknown): number | null {
  if (typeof v === 'number') return Number.isFinite(v) ? v : null
  if (typeof v === 'string' && v.trim() !== '') {
    const n = Number(v.trim().replace(',', '.'))
    return Number.isFinite(n) ? n : null
  }
  return null
}

const toText = (v: unknown): string | null => (typeof v === 'string' && v.trim() !== '' ? v.trim() : null)

/** Valeur et unité collées par une espace insécable ; sans unité, le nombre seul. */
export function withUnit(n: number, unit: string | null): string {
  return unit ? `${fmtNumber(n)}${NBSP}${prettyUnit(unit)}` : fmtNumber(n)
}

const QUANTITIES = ['value', 'expected', 'max', 'level', 'threshold'] as const
const first = (p: Record<string, unknown>, ...keys: string[]): unknown => keys.map((k) => p[k]).find((v) => v !== undefined && v !== null && v !== '')

/**
 * Paramètres du serveur -> textes prêts à écrire. Seuls les paramètres exploitables sont renvoyés (les autres n'existent pas : la forme du
 * message qui en a besoin est alors ignorée). Pourcentages : `gap_pct` -> `gap`, `tolerance_pct` -> `tolerance`.
 */
export function messageParams(params: Record<string, unknown> | null | undefined): Record<string, string> {
  const p = params ?? {}
  const out: Record<string, string> = {}
  const unit = toText(p.unit)
  const hours = toNumber(p.hours)
  if (hours !== null) out.hours = fmtNumber(hours)
  for (const k of QUANTITIES) {
    const n = toNumber(p[k])
    if (n !== null) out[k] = withUnit(n, unit)
  }
  const gap = toNumber(first(p, 'gap_pct', 'gap'))
  if (gap !== null) out.gap = fmtPercent(Math.abs(gap) / 100)
  const tolerance = toNumber(first(p, 'tolerance_pct', 'tolerance'))
  if (tolerance !== null) out.tolerance = fmtPercent(Math.abs(tolerance) / 100)
  const lang = getLang()
  const named = (key: string): unknown => (p[key] as Partial<Record<string, string>> | null | undefined)?.[lang]
  const texts: [string, unknown][] = [
    ['flow', p.flow], ['entity', p.entity], ['source', named('source_names') ?? first(p, 'source', 'source_name')],
    ['other', named('other_names') ?? first(p, 'other', 'fallback_to', 'against')], ['rule', p.rule],
  ]
  for (const [k, v] of texts) { const s = toText(v); if (s !== null) out[k] = s }
  return out
}

const placeholders = (s: string): string[] => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1])

/** Première forme dont tous les marqueurs ont une valeur ; la dernière forme (sans marqueur) en dernier recours. */
export function pickForm(forms: readonly TKey[], values: Record<string, string>): string {
  const lang = getLang()
  for (const key of forms) {
    const tpl = templateIn(lang, key)
    if (tpl !== undefined && placeholders(tpl).every((n) => n in values)) return interpolate(tpl, values)
  }
  // Ne devrait jamais arriver (dernière forme sans marqueur) ; on ne montre quand même ni clé ni marqueur.
  return interpolate(templateIn(lang, forms[forms.length - 1]) ?? '', values).replace(/\{\w+\}/g, '').trim()
}

/** Le message d'une ligne : `message`, à défaut `title` quand il a la même forme (le contrat l'écrit des deux façons). */
export function messageOf(row: Pick<AlertRow, 'message' | 'title'>): AlertMessage | null {
  const m = row.message ?? (typeof row.title === 'object' ? row.title : null)
  return m && typeof m.key === 'string' ? m : null
}

/**
 * Texte d'une alerte dans la langue courante : variante de la clé du message, sinon celle de la règle, sinon texte générique.
 * Les paramètres du message complètent ceux de `detail` (le serveur y met les chiffres de l'évaluation).
 */
export function alertText(row: Pick<AlertRow, 'message' | 'title' | 'rule' | 'detail'>): string {
  const message = messageOf(row)
  const values = messageParams({ ...(row.detail ?? {}), ...(message?.params ?? {}) })
  const variant = variantOf(message?.key) ?? variantOf(`${PREFIX}${row.rule}`)
  if (variant) return pickForm(MESSAGE_FORMS[variant], values)
  const rule = toText(row.rule)
  return pickForm(UNKNOWN_FORMS, rule ? { ...values, rule } : values)
}
