/** Petits éléments communs de la page « Flux » : ressource avec son pictogramme, origine de la valeur, alertes. */
import { ArrowLeftRight, CircleHelp, Replace, TriangleAlert } from 'lucide-react'
import type { FlowOverview, Resource } from '../../api/types'
import { Icon } from '../../components/Icon'
import { ProvenanceBadge } from '../../components/Provenance'
import { useLang, useT } from '../../i18n'
import { pickName } from '../../i18n/core'
import { resourceIcon } from '../../lib/icons'
import { useIconColor } from '../../state/theme'
import { originState, sensorIssueInline, sensorIssueText } from './model'

/** Pictogramme teinté de la ressource suivi de son nom (le nom est toujours écrit). */
export function ResourceLabel({ resource, code }: { resource: Resource | undefined; code: string }) {
  const tint = useIconColor()
  return (
    <span className="fx-resource">
      {resource && <span className="fx-resource-ico" style={{ color: tint(resource.color) }}><Icon icon={resourceIcon(resource)} size={16} stroke={2.1} /></span>}
      <span>{resource?.name ?? code}</span>
    </span>
  )
}

/**
 * D'où vient la valeur du flux : pastille (mesurée, estimée, relevé manuel, calculée) ou mention « Aucune source » / « Aucune valeur ».
 * Avec `detail` (liste des flux), tout tient sur une ligne : le nom de la source qui donne la valeur après la pastille, puis une icône d'avertissement si un capteur
 * en service ne parle pas (« Capteur jamais reçu » / « Capteur muet depuis 3 h » au survol) ; sans valeur, la raison est dans la pastille : « Aucune valeur · capteur jamais reçu ».
 */
export function OriginBadge({ flow, detail = false }: {
  flow: Pick<FlowOverview, 'mode' | 'sources_count' | 'reference_kind' | 'estimated_share' | 'has_data' | 'simulated'> & Partial<Pick<FlowOverview, 'reference_name' | 'reference_names' | 'sensor_issue'>>
  detail?: boolean
}) {
  const t = useT()
  const { lang } = useLang()
  const state = originState(flow)
  const issue = detail && (state === 'waiting' || state === 'value') ? flow.sensor_issue : null
  let badge: React.ReactNode
  switch (state) {
    case 'computed': badge = <ProvenanceBadge mode="computed" />; break
    case 'none':
      badge = (
        <span className="fx-origin-none" title={t(flow.has_data ? 'flows.origin.none.hint' : 'flows.origin.noneEmpty.hint')}>
          <Icon icon={CircleHelp} size={14} />{t(flow.has_data ? 'flows.origin.none' : 'flows.origin.noneEmpty')}
        </span>
      )
      break
    case 'waiting': {
      const why = sensorIssueInline(issue)
      badge = <span className="fx-origin-wait" title={t('flows.origin.waiting.hint')}><Icon icon={TriangleAlert} size={14} />{t('flows.origin.waiting')}{why ? ` · ${why}` : ''}</span>
      break
    }
    default:
      badge = (
        <span className="fx-origin">
          <ProvenanceBadge mode={flow.mode} sourceKind={flow.reference_kind} share={flow.estimated_share} />
          {flow.simulated && <span className="fx-sim" title={t('flows.origin.simulated.hint')}>{t('flows.origin.simulated')}</span>}
        </span>
      )
  }
  if (!detail || state !== 'value') return badge
  const source = flow.reference_name ? pickName(flow.reference_name, flow.reference_names ?? {}, lang) : null
  const warning = sensorIssueText(issue)
  if (!source && !warning) return badge
  return (
    <span className="fx-origin-line">
      {badge}
      {source && <span className="fx-origin-src" title={source}>{source}</span>}
      {warning && <span className="fx-origin-warn" role="img" title={warning} aria-label={warning}><Icon icon={TriangleAlert} size={14} /></span>}
    </span>
  )
}

/** Alertes en cours : une pastille « bascule » et/ou « dérive » avec le nombre ; « Aucune » (en grisé) sinon. L'icône et le mot portent le sens, pas la couleur. */
export function AlertPills({ flow }: { flow: Pick<FlowOverview, 'open_events'> }) {
  const t = useT()
  const { fallback, drift } = flow.open_events ?? { fallback: 0, drift: 0 }
  if (fallback + drift === 0) return <span className="sr-only">{t('flows.alert.none')}</span>      // cellule vide à l'écran, lue « Aucune » par un lecteur d'écran
  return (
    <span className="fx-pills">
      {fallback > 0 && <span className="fx-pill" title={t('flows.alert.fallback.hint')}><Icon icon={Replace} size={13} />{t('flows.alert.fallback', { n: fallback })}</span>}
      {drift > 0 && <span className="fx-pill" title={t('flows.alert.drift.hint')}><Icon icon={ArrowLeftRight} size={13} />{t('flows.alert.drift', { n: drift })}</span>}
    </span>
  )
}
