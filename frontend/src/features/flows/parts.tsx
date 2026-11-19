/** Petits éléments communs de la page « Flux » : ressource avec son pictogramme, origine de la valeur, alertes. */
import { ArrowLeftRight, CircleHelp, Replace, TriangleAlert } from 'lucide-react'
import type { FlowOverview, Resource } from '../../api/types'
import { Icon } from '../../components/Icon'
import { ProvenanceBadge } from '../../components/Provenance'
import { useT } from '../../i18n'
import { resourceIcon } from '../../lib/icons'
import { useIconColor } from '../../state/theme'
import { originState } from './model'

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

/** D'où vient la valeur du flux : pastille (mesurée, estimée, relevé manuel, calculée) ou mention « Aucune source » / « Pas de valeur ». */
export function OriginBadge({ flow }: { flow: Pick<FlowOverview, 'mode' | 'sources_count' | 'reference_kind' | 'estimated_share' | 'has_data' | 'simulated'> }) {
  const t = useT()
  switch (originState(flow)) {
    case 'computed': return <ProvenanceBadge mode="computed" />
    case 'none':
      return (
        <span className="fx-origin-none" title={t(flow.has_data ? 'flows.origin.none.hint' : 'flows.origin.noneEmpty.hint')}>
          <Icon icon={CircleHelp} size={14} />{t(flow.has_data ? 'flows.origin.none' : 'flows.origin.noneEmpty')}
        </span>
      )
    case 'waiting':
      return <span className="fx-origin-wait" title={t('flows.origin.waiting.hint')}><Icon icon={TriangleAlert} size={14} />{t('flows.origin.waiting')}</span>
    default:
      return (
        <span className="fx-origin">
          <ProvenanceBadge mode={flow.mode} sourceKind={flow.reference_kind} share={flow.estimated_share} />
          {flow.simulated && <span className="fx-sim" title={t('flows.origin.simulated.hint')}>{t('flows.origin.simulated')}</span>}
        </span>
      )
  }
}

/** Alertes en cours : une pastille « bascule » et/ou « dérive » avec le nombre ; « Aucune » (en grisé) sinon. L'icône et le mot portent le sens, pas la couleur. */
export function AlertPills({ flow }: { flow: Pick<FlowOverview, 'open_events'> }) {
  const t = useT()
  const { fallback, drift } = flow.open_events ?? { fallback: 0, drift: 0 }
  if (fallback + drift === 0) return <span className="muted">{t('flows.alert.none')}</span>
  return (
    <span className="fx-pills">
      {fallback > 0 && <span className="fx-pill" title={t('flows.alert.fallback.hint')}><Icon icon={Replace} size={13} />{t('flows.alert.fallback', { n: fallback })}</span>}
      {drift > 0 && <span className="fx-pill" title={t('flows.alert.drift.hint')}><Icon icon={ArrowLeftRight} size={13} />{t('flows.alert.drift', { n: drift })}</span>}
    </span>
  )
}
