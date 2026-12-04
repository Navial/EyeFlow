import { useAlertsSummary } from '../../api/alerts'
import { useT } from '../../i18n'
import { badgeOf, badgeText } from './model'

/**
 * Pastille de la navigation « Alertes » : nombre d'alertes ouvertes non acquittées (`GET /alerts/summary`, relu toutes les 60 s).
 * Rouge s'il y a une alerte critique, orange sinon ; invisible à 0 (et si le serveur ne répond pas : une pastille fausse vaut moins que pas de pastille).
 */
export function AlertsBadge({ enabled = true }: { enabled?: boolean }) {
  const t = useT()
  const q = useAlertsSummary(enabled)
  const badge = badgeOf(q.data)
  if (!badge) return null
  const label = `${t('alerts.badge.label', { n: badge.count })}${badge.tone === 'critical' ? ` · ${t('alerts.badge.critical')}` : ''}`
  return <span className={`count-badge al-badge is-${badge.tone}`} role="img" aria-label={label} title={label}>{badgeText(badge.count)}</span>
}
