/**
 * Logique PURE de l'écran « Alertes » (NOTES_M.md §5.6) : onglets, filtres, tri, durée, chiffres du détail, pastille de la navigation.
 * Sans React ni réseau ; testée dans alerts.test.ts. Les horaires et les règles ont leur propre fichier (schedule.ts, rules.ts).
 */
import type { AlertRow, AlertRuleCode, AlertSeverity, AlertStatus, AlertsSummary } from '../../api/alertTypes'
import type { AlertsQuery } from '../../api/alerts'
import type { TreeNodeDto } from '../../api/types'
import { translate, type TKey } from '../../i18n/core'
import { routeHref } from '../../state/route'
import { fold } from '../flows/model'
import { messageOf, toNumber } from './messages'

// ----------------------------------------------------------------------------- onglets
export type AlertTab = 'alerts' | 'rules'
export const TABS: readonly AlertTab[] = ['alerts', 'rules']
/** Onglet demandé par l'adresse (`?tab=rules`) ; absent ou inconnu : « Alertes ». (`?tab=hours` est redirigé vers les paramètres de l'usine avant d'arriver ici : `legacyRedirect`.) */
export function parseTab(value: string | null | undefined): AlertTab {
  return (TABS as readonly string[]).includes(value ?? '') ? (value as AlertTab) : 'alerts'
}

// ----------------------------------------------------------------------------- libellés (clés écrites en toutes lettres)
export const SEVERITIES: readonly AlertSeverity[] = ['critical', 'warning', 'info']
export const STATUSES: readonly AlertStatus[] = ['open', 'acknowledged', 'resolved']

export const SEVERITY_KEY: Record<AlertSeverity, TKey> = {
  critical: 'alerts.severity.critical', warning: 'alerts.severity.warning', info: 'alerts.severity.info',
}
export const STATUS_KEY: Record<AlertStatus, TKey> = {
  open: 'alerts.status.open', acknowledged: 'alerts.status.acknowledged', resolved: 'alerts.status.resolved',
}
export const RULE_KEYS: Record<AlertRuleCode, { title: TKey; desc: TKey }> = {
  no_data: { title: 'alerts.rule.no_data', desc: 'alerts.rule.no_data.desc' },
  off_hours_consumption: { title: 'alerts.rule.off_hours_consumption', desc: 'alerts.rule.off_hours_consumption.desc' },
  abnormal_high: { title: 'alerts.rule.abnormal_high', desc: 'alerts.rule.abnormal_high.desc' },
  max_exceeded: { title: 'alerts.rule.max_exceeded', desc: 'alerts.rule.max_exceeded.desc' },
  stock_low: { title: 'alerts.rule.stock_low', desc: 'alerts.rule.stock_low.desc' },
  source_fallback: { title: 'alerts.rule.source_fallback', desc: 'alerts.rule.source_fallback.desc' },
  source_drift: { title: 'alerts.rule.source_drift', desc: 'alerts.rule.source_drift.desc' },
}
/** Les règles du lot 1, dans l'ordre d'affichage. */
export const RULE_ORDER = Object.keys(RULE_KEYS) as AlertRuleCode[]

/** « off_hours_consumption » -> « off hours consumption » : repli pour une règle ou un réglage que le serveur ajoute et que l'interface ne connaît pas encore. */
export const humanizeCode = (code: string): string => code.replace(/[_.]+/g, ' ').trim()

export const isKnownRule = (code: string): code is AlertRuleCode => code in RULE_KEYS
export const ruleTitle = (code: string): string => (isKnownRule(code) ? translate(RULE_KEYS[code].title) : humanizeCode(code))
export const ruleDescription = (code: string): string | null => (isKnownRule(code) ? translate(RULE_KEYS[code].desc) : null)

export const severityRank = (s: AlertSeverity): number => Math.max(0, SEVERITIES.indexOf(s))
const statusRank = (s: AlertStatus): number => STATUSES.indexOf(s)

// ----------------------------------------------------------------------------- filtres
export interface AlertFilters {
  statuses: AlertStatus[]
  severity: AlertSeverity | ''
  rule: string
  text: string
}
/** Par défaut : ce qui demande de l'attention (ouvertes et acquittées) ; les résolues se cochent. */
export const DEFAULT_STATUSES: readonly AlertStatus[] = ['open', 'acknowledged']
export const DEFAULT_FILTERS: AlertFilters = { statuses: [...DEFAULT_STATUSES], severity: '', rule: '', text: '' }
/** Nombre d'alertes demandées par page, et par clic sur « Afficher plus ». */
export const PAGE_SIZE = 100

/** Statuts demandés par l'adresse (`?status=open,acknowledged`) : les valeurs inconnues sont ignorées, rien d'exploitable = ouvertes + acquittées. */
export function parseStatuses(value: string | null | undefined): AlertStatus[] {
  const wanted = (value ?? '').split(',').map((s) => s.trim()).filter((s): s is AlertStatus => (STATUSES as readonly string[]).includes(s))
  const list = STATUSES.filter((s) => wanted.includes(s))
  return list.length > 0 ? list : [...DEFAULT_STATUSES]
}

export function hasActiveFilters(f: AlertFilters): boolean {
  return f.severity !== '' || f.rule !== '' || f.text.trim() !== '' || f.statuses.join() !== DEFAULT_STATUSES.join()
}

/** Coche / décoche un statut ; la liste reste dans l'ordre ouvert, acquitté, résolu et n'est jamais vide (un filtre sans statut ne montre rien : on garde le dernier). */
export function toggleStatus(current: readonly AlertStatus[], status: AlertStatus): AlertStatus[] {
  const next = current.includes(status) ? current.filter((s) => s !== status) : [...current, status]
  const ordered = STATUSES.filter((s) => next.includes(s))
  return ordered.length > 0 ? ordered : [...current]
}

/** Ce qu'on demande au serveur pour ces filtres (le texte se filtre dans le navigateur). */
export const toQuery = (f: AlertFilters, limit: number = PAGE_SIZE): AlertsQuery => ({ statuses: f.statuses, severity: f.severity, rule: f.rule, limit })

/** Textes sur lesquels la recherche porte : tout ce que la personne lit sur la ligne (message, règle, équipement, flux, ressource, commentaire). */
export interface AlertLabels { message: string; rule: string; entity: string; flow: string; resource: string }

/**
 * Alertes qui passent les filtres. Statut, gravité et règle sont aussi appliqués ici (le serveur l'a déjà fait : cela garde l'écran juste pendant
 * qu'une nouvelle requête charge) ; le texte cherche tous les mots, sans tenir compte des accents ni de la casse.
 */
export function filterAlerts(rows: readonly AlertRow[], f: AlertFilters, labelsOf: (row: AlertRow) => AlertLabels): AlertRow[] {
  const words = fold(f.text.trim()).split(/\s+/).filter(Boolean)
  return rows.filter((r) => {
    if (!f.statuses.includes(r.status)) return false
    if (f.severity && r.severity !== f.severity) return false
    if (f.rule && r.rule !== f.rule) return false
    if (words.length === 0) return true
    const l = labelsOf(r)
    const hay = fold([l.message, l.rule, l.entity, l.flow, l.resource, r.ack?.comment ?? '', r.ack?.user ?? ''].join(' '))
    return words.every((w) => hay.includes(w))
  })
}

/** Ce qui attend une réaction d'abord (ouvertes, puis acquittées, puis résolues), les plus graves puis les plus récentes en tête. Copie triée, stable. */
export function sortAlerts(rows: readonly AlertRow[]): AlertRow[] {
  return [...rows].sort((a, b) =>
    statusRank(a.status) - statusRank(b.status) || severityRank(a.severity) - severityRank(b.severity) ||
    (Date.parse(b.started_at) || 0) - (Date.parse(a.started_at) || 0) || b.id - a.id)
}

// ----------------------------------------------------------------------------- durée
const HOUR = 3_600_000

/**
 * Durée d'une alerte en ms : jusqu'à `ended_at` si elle est résolue, sinon jusqu'à la fin de la dernière heure évaluée (`last_seen_at` + 1 h, plafonnée à maintenant),
 * pas jusqu'à l'horloge : sur une base dont les données s'arrêtent à une date passée (démo), la durée reste celle des données. null si la date de début est illisible.
 */
export function alertDurationMs(row: Pick<AlertRow, 'started_at' | 'ended_at'> & { last_seen_at?: string | null }, now: number): number | null {
  const start = Date.parse(row.started_at)
  if (Number.isNaN(start)) return null
  const seen = row.last_seen_at ? Date.parse(row.last_seen_at) + HOUR : NaN
  const end = row.ended_at ? Date.parse(row.ended_at) : Number.isNaN(seen) ? now : Math.min(now, seen)
  if (Number.isNaN(end)) return null
  return Math.max(0, end - start)
}

/** « moins de 1 h », « 5 h », « 2 j 4 h », « 3 j ». */
export function durationLabel(ms: number): string {
  const hours = Math.floor(ms / HOUR)
  if (hours < 1) return translate('alerts.dur.lt1h')
  if (hours < 24) return translate('alerts.dur.h', { h: hours })
  const d = Math.floor(hours / 24), h = hours % 24
  return h === 0 ? translate('alerts.dur.d', { d }) : translate('alerts.dur.dh', { d, h })
}

// ----------------------------------------------------------------------------- chiffres du détail
export type FactKind = 'value' | 'expected' | 'max' | 'level' | 'threshold' | 'hours'
export interface Fact { kind: FactKind; amount: number; unit: string }
export const FACT_KEY: Record<FactKind, TKey> = {
  value: 'alerts.fact.value', expected: 'alerts.fact.expected', max: 'alerts.fact.max', level: 'alerts.fact.level', threshold: 'alerts.fact.threshold', hours: 'alerts.fact.hours',
}
const FACT_ORDER: readonly FactKind[] = ['value', 'expected', 'max', 'level', 'threshold', 'hours']

/**
 * Chiffres de l'évaluation (mesuré, habituel, maximum, niveau, seuil, heures), lus dans les paramètres du message puis dans `detail`.
 * Un chiffre absent ou non numérique n'existe pas dans le résultat (jamais de 0 inventé).
 */
export function alertFacts(row: Pick<AlertRow, 'message' | 'title' | 'detail'>): Fact[] {
  const params = messageOf(row)?.params ?? {}
  const detail = row.detail ?? {}
  const unitRaw = params.unit ?? detail.unit
  const unit = typeof unitRaw === 'string' ? unitRaw.trim() : ''
  const out: Fact[] = []
  for (const kind of FACT_ORDER) {
    const amount = toNumber(params[kind] ?? detail[kind])
    if (amount !== null) out.push({ kind, amount, unit: kind === 'hours' ? '' : unit })
  }
  return out
}

export interface CompareBars { measured: Fact; reference: Fact }
/** Deux barres à comparer : mesuré contre habituel (ou maximum), ou niveau contre seuil. Aucune comparaison possible = null. Les valeurs négatives ne sont pas tracées. */
export function compareBars(facts: readonly Fact[]): CompareBars | null {
  const get = (k: FactKind) => facts.find((f) => f.kind === k && f.amount >= 0)
  const measured = get('value')
  const reference = get('expected') ?? get('max')
  if (measured && reference) return { measured, reference }
  const level = get('level'), threshold = get('threshold')
  return level && threshold ? { measured: level, reference: threshold } : null
}

/** Largeurs (0..100 %) des deux barres, sur la même échelle (la plus grande = 100). */
export function barWidths(c: CompareBars): { measured: number; reference: number } {
  const top = Math.max(c.measured.amount, c.reference.amount)
  if (!(top > 0)) return { measured: 0, reference: 0 }
  return { measured: Math.round((c.measured.amount / top) * 100), reference: Math.round((c.reference.amount / top) * 100) }
}

// ----------------------------------------------------------------------------- pastille de la navigation
export interface BadgeState { count: number; tone: 'critical' | 'warning' }
/**
 * Pastille « Alertes » : le nombre d'alertes ouvertes NON acquittées ; rouge si l'une d'elles est critique, orange sinon ; aucune pastille à 0 (ou sans réponse).
 * Le serveur compte `by_severity` sur ce qui est ouvert : une critique déjà acquittée ne doit pas rougir la pastille d'alertes moins graves,
 * donc le rouge n'est demandé que s'il reste du non acquitté.
 */
export function badgeOf(summary: Pick<AlertsSummary, 'unacknowledged' | 'by_severity'> | null | undefined): BadgeState | null {
  const count = summary?.unacknowledged ?? 0
  if (!(count > 0)) return null
  return { count, tone: (summary?.by_severity?.critical ?? 0) > 0 ? 'critical' : 'warning' }
}
/** « 7 », jusqu'à « 99+ » : la pastille ne s'allonge pas. */
export const badgeText = (count: number): string => (count > 99 ? '99+' : String(count))

// ----------------------------------------------------------------------------- noms des équipements
/** Code d'équipement -> nom (dans la langue de l'arbre déjà traduit), pour afficher un nom plutôt qu'un code. */
export function entityNames(tree: TreeNodeDto | undefined): Map<string, string> {
  const out = new Map<string, string>()
  const walk = (n: TreeNodeDto) => {
    if (n.type === 'entity') out.set(n.code, n.name)
    n.children?.forEach(walk)
  }
  if (tree) walk(tree)
  return out
}

// ----------------------------------------------------------------------------- lien vers le flux
/**
 * Adresse de la fiche du flux où l'on peut agir : l'étape « Valeur » pour une absence de donnée ou une bascule de source, « Contrôle » pour une dérive,
 * « Trajet » (la première) pour un maximum dépassé ou un stock bas (c'est là que se règlent le maximum et le seuil). null = alerte sans flux.
 */
export function flowLink(row: Pick<AlertRow, 'flow' | 'rule'>): string | null {
  if (!row.flow) return null
  const step = row.rule === 'source_drift' ? 'controle' : row.rule === 'no_data' || row.rule === 'source_fallback' ? 'valeur' : null
  return routeHref('flux', step ? { flow: row.flow, step } : { flow: row.flow })
}
