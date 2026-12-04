/** Petits éléments communs de l'écran « Alertes » : gravité, statut. Le sens n'est jamais porté par la couleur seule : icône + mot. */
import { BellRing, CheckCheck, CircleAlert, CircleCheck, Info, TriangleAlert, type LucideIcon } from 'lucide-react'
import type { AlertSeverity, AlertStatus } from '../../api/alertTypes'
import { Icon } from '../../components/Icon'
import { useT } from '../../i18n'
import { SEVERITY_KEY, STATUS_KEY } from './model'

const SEVERITY_ICON: Record<AlertSeverity, LucideIcon> = { critical: CircleAlert, warning: TriangleAlert, info: Info }
const STATUS_ICON: Record<AlertStatus, LucideIcon> = { open: BellRing, acknowledged: CheckCheck, resolved: CircleCheck }

export function SeverityBadge({ severity }: { severity: AlertSeverity }) {
  const t = useT()
  return <span className={`al-sev is-${severity}`}><Icon icon={SEVERITY_ICON[severity] ?? Info} size={14} />{t(SEVERITY_KEY[severity] ?? SEVERITY_KEY.info)}</span>
}

export function StatusBadge({ status }: { status: AlertStatus }) {
  const t = useT()
  return <span className={`al-status is-${status}`}><Icon icon={STATUS_ICON[status] ?? BellRing} size={13} />{t(STATUS_KEY[status] ?? STATUS_KEY.open)}</span>
}
