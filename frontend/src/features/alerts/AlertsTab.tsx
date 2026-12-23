import { ChevronDown, ChevronRight, Search, Undo2 } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { useAlerts, useUnackAlert } from '../../api/alerts'
import type { AlertRow } from '../../api/alertTypes'
import { useResources, useTree } from '../../api/queries'
import { useFlowsOverview } from '../../api/flows'
import { useAuth } from '../../auth/AuthContext'
import { canAckAlerts } from '../../auth/model'
import { ErrorText } from '../../components/ErrorText'
import { Icon } from '../../components/Icon'
import { fmtNumber } from '../../lib/format'
import { translate, useLang, useT } from '../../i18n'
import { readView, useRemembered } from '../../state/remember'
import { replaceHash, routeHref } from '../../state/route'
import { fmtInstant } from '../admin/model'
import { pathLabel } from '../flows/model'
import { ServerError } from '../sources/ConfirmDialog'
import { AckDialog } from './AckDialog'
import { alertAction } from './actions'
import { alertText, withUnit } from './messages'
import {
  DEFAULT_FILTERS, FACT_KEY, PAGE_SIZE, RULE_ORDER, SEVERITIES, SEVERITY_KEY, STATUSES, STATUS_KEY, alertDurationMs, alertFacts, barWidths, compareBars,
  durationLabel, entityNames, filterAlerts, flowLink, hasActiveFilters, ruleDescription, ruleTitle, sortAlerts, toQuery, toggleStatus,
  type AlertFilters, type AlertLabels, type Fact,
} from './model'
import { SeverityBadge, StatusBadge } from './parts'

/** Instant courant, rafraîchi chaque minute (la durée d'une alerte ouverte avance sans recharger). */
function useMinute(): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), 60_000)
    return () => window.clearInterval(id)
  }, [])
  return now
}

interface Names { entity: (code: string) => string; flow: (code: string) => string; resource: (code: string) => string }

/**
 * Onglet « Alertes » : filtres (statut, gravité, règle, texte), liste triée (ce qui attend une réaction en premier), détail dépliable, acquittement.
 * `initialStatuses` vient de l'adresse (`?status=open`) ; le reste de l'état est local.
 */
export function AlertsTab({ initialStatuses, timezone }: { initialStatuses?: AlertFilters['statuses']; timezone: string }) {
  const t = useT()
  const { lang } = useLang()
  const canAck = canAckAlerts(useAuth().state)
  const [filters, setFilters] = useRemembered<AlertFilters>('alertes.filters', DEFAULT_FILTERS, initialStatuses ? { ...readView('alertes.filters', DEFAULT_FILTERS), statuses: initialStatuses } : null)
  const [limit, setLimit] = useRemembered('alertes.limit', PAGE_SIZE)
  const now = useMinute()
  const q = useAlerts(toQuery(filters, limit))
  const treeQ = useTree()
  const flowsQ = useFlowsOverview()
  const resQ = useResources()
  const set = (patch: Partial<AlertFilters>) => { setFilters((f) => ({ ...f, ...patch })); setLimit(PAGE_SIZE) }

  const names: Names = useMemo(() => {
    const entities = entityNames(treeQ.data)
    const flows = new Map((flowsQ.data ?? []).map((f) => [f.code, pathLabel(f)] as const))
    const resources = new Map((resQ.data ?? []).map((r) => [r.code, r.name] as const))
    return { entity: (c) => entities.get(c) ?? c, flow: (c) => flows.get(c) ?? c, resource: (c) => resources.get(c) ?? c }
  }, [treeQ.data, flowsQ.data, resQ.data])

  const labelsOf = useMemo(() => (r: AlertRow): AlertLabels => ({
    message: alertText(r), rule: ruleTitle(r.rule), entity: r.entity ? names.entity(r.entity) : '', flow: r.flow ? names.flow(r.flow) : '', resource: r.resource ? names.resource(r.resource) : '',
  }), [names, lang]) // `lang` : le texte des messages suit la langue

  const rows = q.data?.rows
  const shown = useMemo(() => (rows ? sortAlerts(filterAlerts(rows, filters, labelsOf)) : []), [rows, filters, labelsOf])
  const total = q.data?.total ?? 0
  const canMore = !!rows && rows.length >= limit && total > rows.length

  // Les règles proposées au filtre : celles du lot 1 plus toute règle présente dans les résultats.
  const ruleChoices = useMemo(() => {
    const extra = [...new Set((rows ?? []).map((r) => r.rule))].filter((c) => !RULE_ORDER.includes(c as never)).sort()
    return [...RULE_ORDER as string[], ...extra]
  }, [rows])

  return (
    <div className="al-tab">
      <section className="fx-card" aria-label={t('alerts.filter.label')}>
        <div className="al-filters">
          <fieldset className="al-statuses">
            <legend>{t('alerts.filter.status')}</legend>
            {STATUSES.map((s) => (
              <label key={s} className="check">
                <input type="checkbox" checked={filters.statuses.includes(s)} onChange={() => { set({ statuses: toggleStatus(filters.statuses, s) }); replaceHash('alerts') }} />
                {t(STATUS_KEY[s])}
              </label>
            ))}
          </fieldset>
          <label className="fx-select">
            <span className="sr-only">{t('alerts.filter.severity')}</span>
            <select value={filters.severity} onChange={(e) => set({ severity: e.target.value as AlertFilters['severity'] })} aria-label={t('alerts.filter.severity')}>
              <option value="">{t('alerts.filter.allSeverities')}</option>
              {SEVERITIES.map((s) => <option key={s} value={s}>{t(SEVERITY_KEY[s])}</option>)}
            </select>
          </label>
          <label className="fx-select">
            <span className="sr-only">{t('alerts.filter.rule')}</span>
            <select value={filters.rule} onChange={(e) => set({ rule: e.target.value })} aria-label={t('alerts.filter.rule')}>
              <option value="">{t('alerts.filter.allRules')}</option>
              {ruleChoices.map((c) => <option key={c} value={c}>{ruleTitle(c)}</option>)}
            </select>
          </label>
          <label className="search-box">
            <Icon icon={Search} size={16} />
            <input type="search" value={filters.text} onChange={(e) => setFilters((f) => ({ ...f, text: e.target.value }))} placeholder={t('alerts.filter.search')}
              aria-label={t('alerts.filter.searchLabel')} />
          </label>
          {hasActiveFilters(filters) && <button type="button" className="link-btn" onClick={() => { setFilters(DEFAULT_FILTERS); setLimit(PAGE_SIZE) }}>{t('alerts.filter.clear')}</button>}
        </div>
        {!canAck && <p className="muted fx-note">{t('alerts.ack.denied')}</p>}
      </section>

      {q.isError && !rows && (
        <div className="fx-card" role="alert">
          <p className="form-error"><ErrorText error={q.error} /></p>
          <button type="button" className="btn" onClick={() => { void q.refetch() }}>{t('auth.retry')}</button>
        </div>
      )}
      {q.isLoading && <p className="muted">{t('alerts.loading')}</p>}

      {rows && (
        <section className="fx-card" aria-label={t('alerts.list.label')}>
          <p className="muted fx-count" role="status" aria-live="polite">{t('alerts.shown', { n: shown.length, total })}</p>
          {rows.length === 0 ? (
            <div className="fx-empty">
              <h3>{t('alerts.empty.title')}</h3>
              <p>{t(hasActiveFilters(filters) ? 'alerts.empty.filtered' : 'alerts.empty.text')}</p>
              {hasActiveFilters(filters) && <button type="button" className="btn" onClick={() => { setFilters(DEFAULT_FILTERS); setLimit(PAGE_SIZE) }}>{t('alerts.filter.clear')}</button>}
            </div>
          ) : shown.length === 0 ? (
            <div className="fx-empty">
              <h3>{t('alerts.noMatch.title')}</h3>
              <p>{t('alerts.noMatch.text', { total: rows.length })}</p>
              <button type="button" className="btn" onClick={() => setFilters((f) => ({ ...f, text: '' }))}>{t('alerts.filter.clear')}</button>
            </div>
          ) : (
            <ul className="al-list">
              {shown.map((r) => <li key={r.id}><AlertItem alert={r} names={names} timezone={timezone} now={now} canAck={canAck} /></li>)}
            </ul>
          )}
          {canMore && <button type="button" className="btn al-more" onClick={() => setLimit((l) => l + PAGE_SIZE)}>{t('alerts.more')}</button>}
        </section>
      )}
    </div>
  )
}

/** Une alerte : gravité, texte, équipement / flux, début et durée ; boutons Acquitter et Détails ; le détail se déplie. */
export function AlertItem({ alert, names, timezone, now, canAck, initiallyOpen = false }: {
  alert: AlertRow; names: Names; timezone: string; now: number; canAck: boolean; initiallyOpen?: boolean
}) {
  const t = useT()
  const [open, setOpen] = useState(initiallyOpen)
  const [acking, setAcking] = useState(false)
  const unack = useUnackAlert()
  const detailId = `al-detail-${alert.id}`
  const href = flowLink(alert)
  const duration = alertDurationMs(alert, now)
  const resolved = alert.status === 'resolved'
  const action = alertAction(alert)
  return (
    <article className={`al-item is-${alert.severity}${resolved ? ' is-resolved' : ''}`} aria-label={alertText(alert)}>
      <div className="al-row">
        <div className="al-main">
          <p className="al-badges"><SeverityBadge severity={alert.severity} /><StatusBadge status={alert.status} /></p>
          <p className="al-msg">{alertText(alert)}</p>
          {action && (
            <p className="al-todo">
              <span>{t(action.sentence)}</span>
              {action.href && action.label && <a className="btn btn-sm" href={action.href}>{t(action.label)}</a>}
            </p>
          )}
          <p className="al-meta">
            {alert.entity && <a className="al-where" href={routeHref('consommations', { entity: alert.entity })}>{names.entity(alert.entity)}</a>}
            {alert.flow && href && <a className="al-flow" href={href}>{names.flow(alert.flow)}</a>}
            {!alert.flow && alert.resource && <span>{names.resource(alert.resource)}</span>}
            <span>{t('alerts.item.since', { when: fmtInstant(alert.started_at, timezone) })}</span>
            {duration !== null && <span>{t(resolved ? 'alerts.item.lasted' : 'alerts.item.ongoing', { d: durationLabel(duration) })}</span>}
          </p>
        </div>
        <div className="al-side">
          {canAck && alert.status === 'open' && <button type="button" className="btn btn-solid btn-sm" onClick={() => setAcking(true)}>{t('alerts.ack')}</button>}
          {canAck && alert.status === 'acknowledged' && (
            <button type="button" className="btn btn-sm" disabled={unack.isPending} onClick={() => unack.mutate(alert.id)}>
              <Icon icon={Undo2} size={14} />{unack.isPending ? t('alerts.unack.pending') : t('alerts.unack.button')}
            </button>
          )}
          <button type="button" className="btn btn-quiet btn-sm" aria-expanded={open} aria-controls={detailId} onClick={() => setOpen((o) => !o)}>
            <Icon icon={open ? ChevronDown : ChevronRight} size={14} />{t(open ? 'alerts.item.hideDetails' : 'alerts.item.details')}
          </button>
        </div>
      </div>
      {unack.error && <ServerError error={unack.error} />}
      {open && <AlertDetail id={detailId} alert={alert} timezone={timezone} names={names} />}
      {acking && <AckDialog alert={alert} onClose={() => setAcking(false)} />}
    </article>
  )
}

/** Détail : chiffres de l'évaluation (mesuré / habituel...), barres de comparaison, dates, règle, acquittement. */
export function AlertDetail({ id, alert, timezone, names }: { id?: string; alert: AlertRow; timezone: string; names: Names }) {
  const t = useT()
  const facts = alertFacts(alert)
  const bars = compareBars(facts)
  const widths = bars ? barWidths(bars) : null
  const description = ruleDescription(alert.rule)
  const href = flowLink(alert)
  return (
    <div className="al-detail" id={id}>
      <div className="al-detail-grid">
        <section aria-label={t('alerts.detail.measures')}>
          <h4>{t('alerts.detail.measures')}</h4>
          {facts.length === 0 ? <p className="muted">{t('alerts.detail.noValues')}</p> : (
            <dl className="fx-kv al-facts">
              {facts.map((f) => <div key={f.kind}><dt>{t(FACT_KEY[f.kind])}</dt><dd>{factText(f)}</dd></div>)}
            </dl>
          )}
          {bars && widths && (
            <div className="al-bars" role="img" aria-label={t('alerts.compare.label')}>
              <div className="al-bar"><span className="al-bar-name">{t(FACT_KEY[bars.measured.kind])}</span><span className="al-bar-track"><span className="al-bar-fill is-measured" style={{ width: `${widths.measured}%` }} /></span></div>
              <div className="al-bar"><span className="al-bar-name">{t(FACT_KEY[bars.reference.kind])}</span><span className="al-bar-track"><span className="al-bar-fill is-reference" style={{ width: `${widths.reference}%` }} /></span></div>
            </div>
          )}
        </section>
        <section aria-label={t('alerts.detail.when')}>
          <h4>{t('alerts.detail.when')}</h4>
          <dl className="fx-kv">
            <div><dt>{t('alerts.detail.firstSeen')}</dt><dd>{fmtInstant(alert.started_at, timezone)}</dd></div>
            {alert.last_seen_at && <div><dt>{t('alerts.detail.lastSeen')}</dt><dd>{fmtInstant(alert.last_seen_at, timezone)}</dd></div>}
            {alert.ended_at && <div><dt>{t('alerts.detail.ended')}</dt><dd>{fmtInstant(alert.ended_at, timezone)}</dd></div>}
            {alert.resource && <div><dt>{t('alerts.detail.resource')}</dt><dd>{names.resource(alert.resource)}</dd></div>}
          </dl>
        </section>
      </div>
      <p className="al-rule"><b>{t('alerts.detail.rule')}</b> {ruleTitle(alert.rule)}{description ? <span className="muted"> — {description}</span> : null}</p>
      {alert.ack && (
        <p className="al-ack-info">
          <b>{t('alerts.detail.ack')}</b>{' '}
          {t(alert.ack.user ? 'alerts.ack.by' : 'alerts.ack.on', { name: alert.ack.user ?? '', when: fmtInstant(alert.ack.at, timezone) })}
          {alert.ack.comment ? <> — <q>{alert.ack.comment}</q></> : null}
        </p>
      )}
      {href && !alertAction(alert) && <p><a className="btn btn-sm" href={href}>{t('alerts.detail.openFlow')}</a></p>}
    </div>
  )
}

const factText = (f: Fact): string => (f.kind === 'hours' ? translate('alerts.dur.h', { h: fmtNumber(f.amount) }) : withUnit(f.amount, f.unit || null))
