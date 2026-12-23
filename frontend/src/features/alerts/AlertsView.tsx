import { useEffect, useRef } from 'react'
import { useT, type TKey } from '../../i18n'
import { routeHref } from '../../state/route'
import { AlertsTab } from './AlertsTab'
import { RulesTab } from './RulesTab'
import { TABS, parseStatuses, parseTab, type AlertTab } from './model'

const TAB_LABEL: Record<AlertTab, TKey> = { alerts: 'alerts.tab.alerts', rules: 'alerts.tab.rules' }

/**
 * Écran « Alertes » (#/alerts) : deux onglets, `?tab=alerts|rules` (« Alertes » par défaut) ; `?status=open,acknowledged,resolved` choisit les statuts
 * affichés au départ (la pastille de la navigation mène à `?status=open`). Les onglets sont de vrais liens : retour arrière du navigateur et lien partageable.
 */
export function AlertsView({ params, timezone }: { params: URLSearchParams; timezone: string }) {
  const t = useT()
  const tab = parseTab(params.get('tab'))
  const statusParam = params.get('status')
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => { heading.current?.focus() }, [])
  return (
    <div className="fx al" aria-labelledby="al-title">
      <header className="fx-head">
        <div>
          <h2 id="al-title" tabIndex={-1} ref={heading}>{t('alerts.title')}</h2>
          <p className="muted">{t('alerts.subtitle')}</p>
        </div>
      </header>
      <nav aria-label={t('alerts.tab.label')}>
        <ul className="al-tabs">
          {TABS.map((id) => (
            <li key={id}>
              <a href={routeHref('alerts', id === 'alerts' ? {} : { tab: id })} aria-current={id === tab ? 'page' : undefined}>{t(TAB_LABEL[id])}</a>
            </li>
          ))}
        </ul>
      </nav>
      {tab === 'alerts' && <AlertsTab key={statusParam ?? ''} initialStatuses={statusParam ? parseStatuses(statusParam) : undefined} timezone={timezone} />}
      {tab === 'rules' && <RulesTab />}
    </div>
  )
}
