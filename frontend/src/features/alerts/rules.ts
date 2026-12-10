/**
 * Logique PURE du réglage des règles (NOTES_M.md §5.4) : brouillon éditable d'une règle, validation d'après `param_schema`, corps de
 * `PUT /alerts/rules/{rule}`. Testée dans rules.test.ts.
 */
import type { AlertRuleBody, AlertRuleInfo, AlertSeverity, RuleParamSchema } from '../../api/alertTypes'
import { translate, type TKey } from '../../i18n/core'
import { fmtNumber, prettyUnit } from '../../lib/format'
import { parseQuantity } from '../edit/codes'
import { humanizeCode } from './model'

export interface RuleDraft {
  enabled: boolean
  severity: AlertSeverity
  /** Texte saisi de chaque réglage (virgule ou point décimal acceptés). */
  params: Record<string, string>
}

/** Libellé de chaque réglage connu (clés en toutes lettres) ; un réglage ajouté par le serveur s'affiche sous son code lisible. */
export const PARAM_KEYS: Record<string, { label: TKey; hint?: TKey }> = {
  hours: { label: 'alerts.param.hours' },
  critical_hours: { label: 'alerts.param.critical_hours' },
  ratio: { label: 'alerts.param.ratio', hint: 'alerts.param.ratio.hint' },
  min_hours: { label: 'alerts.param.min_hours', hint: 'alerts.param.min_hours.hint' },
  k: { label: 'alerts.param.k', hint: 'alerts.param.k.hint' },
  min_excess_pct: { label: 'alerts.param.min_excess_pct', hint: 'alerts.param.min_excess_pct.hint' },
  clear_hours: { label: 'alerts.param.clear_hours', hint: 'alerts.param.clear_hours.hint' },
  low_pct: { label: 'alerts.param.low_pct' },
  threshold_pct: { label: 'alerts.param.low_pct' },
}
export const paramLabel = (key: string): string => (PARAM_KEYS[key] ? translate(PARAM_KEYS[key].label) : humanizeCode(key))
export const paramHint = (key: string): string | null => {
  const hint = PARAM_KEYS[key]?.hint
  return hint ? translate(hint) : null
}

const text = (n: number | undefined): string => (typeof n === 'number' && Number.isFinite(n) ? String(n) : '')

/** Brouillon de départ : les valeurs actuelles de la règle, à défaut ses valeurs par défaut. */
export function draftFromRule(r: Pick<AlertRuleInfo, 'enabled' | 'severity' | 'params' | 'defaults' | 'param_schema'>): RuleDraft {
  const params: Record<string, string> = {}
  for (const p of r.param_schema) params[p.key] = text(r.params?.[p.key] ?? r.defaults?.[p.key])
  return { enabled: r.enabled, severity: r.severity, params }
}

/** « Valeurs par défaut » : les réglages reviennent aux valeurs par défaut (l'activation et la gravité ne changent pas) ; à enregistrer ensuite. */
export function resetParams(r: Pick<AlertRuleInfo, 'defaults' | 'param_schema'>, d: RuleDraft): RuleDraft {
  const params: Record<string, string> = { ...d.params }
  for (const p of r.param_schema) params[p.key] = text(r.defaults?.[p.key])
  return { ...d, params }
}

export type ParamProblem = 'required' | 'number' | 'integer' | 'min' | 'max'

/** Problème de la valeur saisie pour un réglage, selon son schéma (`int` : entier ; `min` / `max` inclus) ; null = valide. */
export function paramProblem(schema: RuleParamSchema, value: string): ParamProblem | null {
  if (value.trim() === '') return 'required'
  const n = parseQuantity(value)
  if (!Number.isFinite(n)) return 'number'
  if (schema.type === 'int' && !Number.isInteger(n)) return 'integer'
  if (typeof schema.min === 'number' && n < schema.min) return 'min'
  if (typeof schema.max === 'number' && n > schema.max) return 'max'
  return null
}

/** Problèmes par réglage (seuls les réglages en erreur sont présents). */
export function ruleProblems(r: Pick<AlertRuleInfo, 'param_schema'>, d: RuleDraft): Record<string, ParamProblem> {
  const out: Record<string, ParamProblem> = {}
  for (const p of r.param_schema) {
    const problem = paramProblem(p, d.params[p.key] ?? '')
    if (problem) out[p.key] = problem
  }
  return out
}

/** Corps de `PUT` : activation, gravité et TOUS les réglages (ceux que l'interface ne connaît pas gardent leur valeur actuelle). À appeler sur un brouillon valide. */
export function buildRuleBody(r: Pick<AlertRuleInfo, 'params' | 'param_schema'>, d: RuleDraft): AlertRuleBody {
  const params: Record<string, number> = { ...(r.params ?? {}) }
  for (const p of r.param_schema) {
    const n = parseQuantity(d.params[p.key] ?? '')
    if (Number.isFinite(n)) params[p.key] = n
  }
  return { enabled: d.enabled, severity: d.severity, params }
}

export function isRuleDirty(r: Pick<AlertRuleInfo, 'enabled' | 'severity' | 'params' | 'defaults' | 'param_schema'>, d: RuleDraft): boolean {
  const base = draftFromRule(r)
  if (base.enabled !== d.enabled || base.severity !== d.severity) return true
  return r.param_schema.some((p) => {
    const a = parseQuantity(base.params[p.key] ?? ''), b = parseQuantity(d.params[p.key] ?? '')
    return Number.isFinite(a) && Number.isFinite(b) ? a !== b : (base.params[p.key] ?? '') !== (d.params[p.key] ?? '')
  })
}

/** Les réglages sont-ils tous à leur valeur par défaut ? (le bouton « valeurs par défaut » n'a alors rien à faire). */
export function isAtDefaults(r: Pick<AlertRuleInfo, 'defaults' | 'param_schema'>, d: RuleDraft): boolean {
  return r.param_schema.every((p) => parseQuantity(d.params[p.key] ?? '') === r.defaults?.[p.key])
}

/** Règles dans l'ordre d'affichage : celles du lot 1 d'abord (ordre du contrat), les règles inconnues ensuite par code. */
export function sortRules<T extends Pick<AlertRuleInfo, 'rule'>>(rules: readonly T[], order: readonly string[]): T[] {
  const rank = (c: string) => { const i = order.indexOf(c); return i < 0 ? order.length : i }
  return [...rules].sort((a, b) => rank(a.rule) - rank(b.rule) || a.rule.localeCompare(b.rule))
}

/** Valeur d'un réglage avec son unité ; « — » si le serveur n'en donne pas (jamais 0 à la place). */
export function valueText(v: number | undefined, unit: string | null | undefined): string {
  if (typeof v !== 'number' || !Number.isFinite(v)) return '—'
  return unit ? `${fmtNumber(v)} ${prettyUnit(unit)}` : fmtNumber(v)
}

/** Résumé d'une règle pour sa ligne repliée : son premier réglage, le principal (« Part du niveau habituel 0,35 x ») ; une règle sans réglage donne null. */
export function ruleSummary(r: Pick<AlertRuleInfo, 'params' | 'defaults' | 'param_schema'>): string | null {
  const p = r.param_schema[0]
  return p ? `${paramLabel(p.key)} ${valueText(r.params?.[p.key] ?? r.defaults?.[p.key], p.unit)}` : null
}
