import { ChevronDown, ChevronRight, RotateCcw } from 'lucide-react'
import { useId, useMemo, useState, type FormEvent } from 'react'
import { useAlertRules, useMyAlertNotifications, useSaveAlertRule, useSaveMyAlertNotifications } from '../../api/alerts'
import type { AlertNotifications, AlertRuleInfo, AlertSeverity, RuleParamSchema } from '../../api/alertTypes'
import { useAuth } from '../../auth/AuthContext'
import { canEditConfig, userOf } from '../../auth/model'
import { ErrorText } from '../../components/ErrorText'
import { Icon } from '../../components/Icon'
import { RichText, useT, type TKey } from '../../i18n'
import { fmtNumber, prettyUnit } from '../../lib/format'
import { routeHref } from '../../state/route'
import { ServerError } from '../sources/ConfirmDialog'
import { RULE_ORDER, SEVERITIES, SEVERITY_KEY, ruleDescription, ruleTitle } from './model'
import { SeverityBadge } from './parts'
import {
  buildRuleBody, draftFromRule, isAtDefaults, isRuleDirty, paramHint, paramLabel, resetParams, ruleProblems, ruleSummary, sortRules, valueText, type ParamProblem, type RuleDraft,
} from './rules'

const PROBLEM_KEY: Record<ParamProblem, TKey> = {
  required: 'alerts.problem.required', number: 'alerts.problem.number', integer: 'alerts.problem.integer', min: 'alerts.problem.min', max: 'alerts.problem.max',
}

/** Onglet « Règles » : une ligne par règle, qui se déplie pour la lire ou la modifier (modification avec `config.edit`), puis « Mes notifications ». */
export function RulesTab() {
  const t = useT()
  const canEdit = canEditConfig(useAuth().state)
  const q = useAlertRules()
  const rules = useMemo(() => sortRules(q.data ?? [], RULE_ORDER), [q.data])
  return (
    <div className="al-tab">
      <p className="muted fx-lead">{t('alerts.rules.intro')}</p>
      {!canEdit && <p className="muted fx-note">{t('alerts.rules.readonly')}</p>}
      {q.isError && !q.data && (
        <div className="fx-card" role="alert">
          <p className="form-error"><ErrorText error={q.error} /></p>
          <button type="button" className="btn" onClick={() => { void q.refetch() }}>{t('auth.retry')}</button>
        </div>
      )}
      {q.isLoading && <p className="muted">{t('alerts.rules.loading')}</p>}
      {q.data && rules.length === 0 && (
        <div className="fx-card fx-empty"><h3>{t('alerts.rules.empty.title')}</h3><p>{t('alerts.rules.empty.text')}</p></div>
      )}
      <ul className="al-rules">
        {rules.map((r) => <li key={r.rule}><RuleCard rule={r} canEdit={canEdit} /></li>)}
      </ul>
      <NotificationsCard />
    </div>
  )
}

function RuleCard({ rule, canEdit }: { rule: AlertRuleInfo; canEdit: boolean }) {
  const t = useT()
  const save = useSaveAlertRule()
  const [draft, setDraft] = useState<RuleDraft>(() => draftFromRule(rule))
  const [attempted, setAttempted] = useState(false)
  const [open, setOpen] = useState(false)
  // Le serveur a changé la règle (après un enregistrement, ou par quelqu'un d'autre) : le brouillon repart des valeurs enregistrées.
  // Fait pendant l'affichage (et non par une clé) pour que le « Enregistré » de la sauvegarde qui vient d'aboutir reste visible.
  const signature = JSON.stringify([rule.enabled, rule.severity, rule.params])
  const [seen, setSeen] = useState(signature)
  if (signature !== seen) { setSeen(signature); setDraft(draftFromRule(rule)); setAttempted(false) }
  const id = useId()
  const problems = ruleProblems(rule, draft)
  const dirty = isRuleDirty(rule, draft)
  const description = ruleDescription(rule.rule)
  const submit = (e: FormEvent) => {
    e.preventDefault()
    setAttempted(true)
    if (Object.keys(problems).length > 0 || !dirty) return
    save.mutate({ rule: rule.rule, body: buildRuleBody(rule, draft) })
  }

  const enabled = canEdit ? draft.enabled : rule.enabled
  const summary = ruleSummary(rule)
  return (
    <form className={`fx-card al-rule${enabled ? '' : ' is-off'}`} onSubmit={submit} noValidate aria-labelledby={`${id}-title`}>
      <h3 id={`${id}-title`} className="al-rule-title">
        <button type="button" className="al-rule-toggle" aria-expanded={open} aria-controls={`${id}-body`} onClick={() => setOpen((o) => !o)}>
          <Icon icon={open ? ChevronDown : ChevronRight} size={16} />
          <span className="al-rule-name">{ruleTitle(rule.rule)}</span>
          {!enabled ? <span className="tag tag-warn">{t('alerts.rule.disabledTag')}</span> : <SeverityBadge severity={rule.severity} />}
          {summary && <span className="muted al-rule-sum">{summary}</span>}
          {dirty && <span className="tag">{t('alerts.rule.dirtyTag')}</span>}
        </button>
      </h3>
      <div id={`${id}-body`} className="al-rule-body" hidden={!open}>
      {description && <p className="muted al-rule-desc">{description}</p>}
      {rule.rule === 'off_hours_consumption' && (
        <p className="muted al-rule-desc">
          <RichText k="alerts.rule.off_hours_consumption.where" values={{ link: <a href={routeHref('settings', { section: 'hours' })}>{t('alerts.rule.hoursLink')}</a> }} />
        </p>
      )}

      {canEdit ? (
        <>
          <div className="fx-fields">
            <div className="ffield">
              <span className="ffield-label">{t('alerts.rule.enabled')}</span>
              <label className="check"><input type="checkbox" checked={draft.enabled} onChange={(e) => setDraft((d) => ({ ...d, enabled: e.target.checked }))} />{t('alerts.rule.enabledLabel')}</label>
            </div>
            <label className="ffield">
              <span className="ffield-label">{t('alerts.rule.severity')}</span>
              <select value={draft.severity} onChange={(e) => setDraft((d) => ({ ...d, severity: e.target.value as AlertSeverity }))}>
                {SEVERITIES.map((s) => <option key={s} value={s}>{t(SEVERITY_KEY[s])}</option>)}
              </select>
            </label>
            {rule.param_schema.map((p) => (
              <ParamField key={p.key} schema={p} value={draft.params[p.key] ?? ''} defaultValue={rule.defaults?.[p.key]}
                problem={attempted ? problems[p.key] : undefined} onChange={(v) => setDraft((d) => ({ ...d, params: { ...d.params, [p.key]: v } }))} />
            ))}
          </div>
          {rule.param_schema.length === 0 && <p className="muted">{t('alerts.rule.noParams')}</p>}
          <ServerError error={save.error} />
          <div className="fx-actions">
            <button type="submit" className="btn btn-solid" disabled={save.isPending || !dirty}>{save.isPending ? t('edit.saving') : t('edit.save')}</button>
            {rule.param_schema.length > 0 && (
              <button type="button" className="btn" disabled={save.isPending || isAtDefaults(rule, draft)} onClick={() => setDraft((d) => resetParams(rule, d))}>
                <Icon icon={RotateCcw} size={14} />{t('alerts.rule.reset')}
              </button>
            )}
            {dirty && <button type="button" className="btn btn-quiet" disabled={save.isPending} onClick={() => { setDraft(draftFromRule(rule)); setAttempted(false); save.reset() }}>{t('alerts.rule.discard')}</button>}
            {!dirty && save.isSuccess && <span className="fx-saved" role="status">{t('alerts.rule.saved')}</span>}
            {!dirty && !save.isSuccess && <span className="muted">{t('alerts.rule.unchanged')}</span>}
          </div>
        </>
      ) : (
        <dl className="fx-kv">
          <div><dt>{t('alerts.rule.enabled')}</dt><dd>{t(rule.enabled ? 'alerts.rule.on' : 'alerts.rule.off')}</dd></div>
          <div><dt>{t('alerts.rule.severity')}</dt><dd>{t(SEVERITY_KEY[rule.severity] ?? SEVERITY_KEY.info)}</dd></div>
          {rule.param_schema.map((p) => (
            <div key={p.key}><dt>{paramLabel(p.key)}</dt><dd>{valueText(rule.params?.[p.key] ?? rule.defaults?.[p.key], p.unit)}</dd></div>
          ))}
        </dl>
      )}
      </div>
    </form>
  )
}

function ParamField({ schema, value, defaultValue, problem, onChange }: {
  schema: RuleParamSchema; value: string; defaultValue: number | undefined; problem: ParamProblem | undefined; onChange: (v: string) => void
}) {
  const t = useT()
  const id = useId()
  const hint = paramHint(schema.key)
  const hasMin = typeof schema.min === 'number', hasMax = typeof schema.max === 'number'
  return (
    <div className="ffield al-param">
      <label className="ffield-label" htmlFor={id}>{paramLabel(schema.key)}</label>
      <span className="al-param-input">
        <input id={id} type="text" inputMode="decimal" value={value} aria-invalid={problem ? true : undefined} aria-describedby={`${id}-hint`}
          onChange={(e) => onChange(e.target.value)} />
        {schema.unit && <span className="muted">{prettyUnit(schema.unit)}</span>}
      </span>
      <span className="ffield-hint" id={`${id}-hint`}>
        {hint && <>{hint} </>}
        {typeof defaultValue === 'number' && <>{t('alerts.rule.default', { value: valueText(defaultValue, schema.unit) })} </>}
        {hasMin && hasMax ? t('alerts.rule.range', { min: fmtNumber(schema.min as number), max: fmtNumber(schema.max as number) })
          : hasMin ? t('alerts.problem.min', { min: fmtNumber(schema.min as number) }) : hasMax ? t('alerts.problem.max', { max: fmtNumber(schema.max as number) }) : null}
      </span>
      {problem && <span className="field-error" role="alert">{t(PROBLEM_KEY[problem], { min: fmtNumber(schema.min ?? 0), max: fmtNumber(schema.max ?? 0) })}</span>}
    </div>
  )
}

// ----------------------------------------------------------------------------- mes notifications
/**
 * « Mes notifications » : recevoir les alertes par e-mail et la gravité minimale. Réglage personnel : pas de droit particulier.
 * Sans comptes (serveur lancé sans authentification) il n'y a personne à qui écrire : une explication remplace le formulaire.
 */
export function NotificationsCard() {
  const t = useT()
  const { state } = useAuth()
  const user = userOf(state)
  const q = useMyAlertNotifications(state.kind === 'ready')
  return (
    <section className="fx-card al-notif" aria-labelledby="al-notif-title">
      <h3 id="al-notif-title">{t('alerts.notif.title')}</h3>
      <p className="muted fx-note">{t('alerts.notif.intro')}</p>
      {state.kind !== 'ready' ? (
        <p className="fx-inline-empty">{t('alerts.notif.noAuth')}</p>
      ) : q.isError && !q.data ? (
        <div role="alert"><p className="form-error"><ErrorText error={q.error} /></p><button type="button" className="btn" onClick={() => { void q.refetch() }}>{t('auth.retry')}</button></div>
      ) : !q.data ? (
        <p className="muted">{t('alerts.notif.loading')}</p>
      ) : (
        <NotificationsForm saved={q.data} email={user?.email ?? ''} />
      )}
    </section>
  )
}

function NotificationsForm({ saved, email }: { saved: AlertNotifications; email: string }) {
  const t = useT()
  const save = useSaveMyAlertNotifications()
  const [draft, setDraft] = useState<AlertNotifications>(saved)
  const signature = `${saved.alert_email}:${saved.alert_min_severity}`
  const [seen, setSeen] = useState(signature)
  if (signature !== seen) { setSeen(signature); setDraft(saved) }          // le serveur a changé : le brouillon repart de ce qu'il a
  const dirty = draft.alert_email !== saved.alert_email || draft.alert_min_severity !== saved.alert_min_severity
  return (
    <form className="fx-form al-notif-form" onSubmit={(e) => { e.preventDefault(); if (dirty) save.mutate(draft) }}>
      <div className="fx-fields">
        <div className="ffield">
          <span className="ffield-label">{t('alerts.notif.email')}</span>
          <label className="check"><input type="checkbox" checked={draft.alert_email} onChange={(e) => setDraft((d) => ({ ...d, alert_email: e.target.checked }))} />{t('alerts.notif.emailLabel')}</label>
          {email && <span className="ffield-hint">{t('alerts.notif.to', { email })}</span>}
        </div>
        <label className="ffield">
          <span className="ffield-label">{t('alerts.notif.min')}</span>
          <select value={draft.alert_min_severity} disabled={!draft.alert_email} onChange={(e) => setDraft((d) => ({ ...d, alert_min_severity: e.target.value as AlertSeverity }))}>
            {[...SEVERITIES].reverse().map((s) => <option key={s} value={s}>{t(SEVERITY_KEY[s])}</option>)}
          </select>
          <span className="ffield-hint">{t('alerts.notif.minHint')}</span>
        </label>
      </div>
      <ServerError error={save.error} />
      <div className="fx-actions">
        <button type="submit" className="btn btn-solid" disabled={save.isPending || !dirty}>{save.isPending ? t('edit.saving') : t('edit.save')}</button>
        {!dirty && save.isSuccess && <span className="fx-saved" role="status">{t('alerts.rule.saved')}</span>}
      </div>
    </form>
  )
}
