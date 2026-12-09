import { ChevronDown } from 'lucide-react'
import { Icon } from '../../components/Icon'
import { useT } from '../../i18n'
import { coverageText, fmtShare } from '../../lib/provenance'
import { coverageView } from './model'
import { useCoverage } from './useCoverage'

interface Period { from: string; to: string }

/** Barre de couverture : la part mesurée est pleine, la part estimée est rayée (le texte à côté porte le sens, jamais la couleur seule). */
function Bar({ measured }: { measured: number }) {
  return <span className="prov-bar" aria-hidden="true"><i style={{ width: `${Math.round(measured * 1000) / 10}%` }} /></span>
}

/**
 * Bandeau « taux de couverture mesurée » (« 82 % mesuré · 18 % estimé ») en haut de l'écran Facture, avec le détail par ressource en dépliant.
 * Rien ne s'affiche tant que la route /coverage manque, échoue, ou que tout est mesuré.
 */
export function CoverageBand({ period, resourceName }: { period: Period | null; resourceName?: (code: string, fallback: string) => string }) {
  const t = useT()
  const view = coverageView(useCoverage(period).data)
  if (!view) return null
  const head = (
    <>
      <span className="prov-cover-k">{t('prov.coverage.label')}</span>
      <Bar measured={view.measured} />
      <b className="prov-cover-v">{coverageText({ measured_share: view.measured, estimated_share: view.estimated })}</b>
    </>
  )
  if (view.resources.length === 0) {
    return <div className="prov-cover" role="group" aria-label={t('prov.coverage.label')} title={t('prov.coverage.hint')}>{head}</div>
  }
  return (
    <details className="prov-cover" title={t('prov.coverage.hint')}>
      <summary>
        {head}
        <Icon icon={ChevronDown} size={16} className="prov-chev" />
      </summary>
      <p className="prov-cover-sub muted">{t('prov.coverage.details')}</p>
      <ul className="prov-res">
        {view.resources.map((r) => (
          <li key={r.resource}>
            <span>{resourceName ? resourceName(r.resource, r.name) : r.name}</span>
            <b>{coverageText({ measured_share: r.measured, estimated_share: r.estimated })}</b>
          </li>
        ))}
      </ul>
    </details>
  )
}

/** Version compacte pour la bande de la vue Usine : « 82 % mesuré · 18 % estimé » (téléphone : « 18 % estimé »). */
export function CoverageChip({ period, live }: { period: Period | null; live?: boolean }) {
  const t = useT()
  const view = coverageView(useCoverage(period, { live }).data)
  if (!view) return null
  const text = coverageText({ measured_share: view.measured, estimated_share: view.estimated })
  return (
    <span className="cost-res prov-cover-mini" title={`${t('prov.coverage.label')} : ${text}`}>
      <span className="cost-stat">
        <span className="cost-k cost-long">{t('prov.coverage.label')}</span>
        <b className="cost-long">{text}</b>
        <b className="cost-short">{t('prov.estimatedPct', { pct: fmtShare(view.estimated) })}</b>
      </span>
    </span>
  )
}
