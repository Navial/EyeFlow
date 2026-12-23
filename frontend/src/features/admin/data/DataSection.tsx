import { useCallback, useMemo } from 'react'
import { useResources, useTree } from '../../../api/queries'
import { useFlowsOverview } from '../../../api/flows'
import { useAuth } from '../../../auth/AuthContext'
import { canCorrectData } from '../../../auth/model'
import { useRemembered } from '../../../state/remember'
import { ErrorText } from '../../../components/ErrorText'
import { Notice } from '../../../components/Form'
import { useT, type TKey } from '../../../i18n'
import { CorrectionsPanel } from './CorrectionsPanel'
import { ValuesPanel } from './ValuesPanel'
import { zoneByEntity } from './model'
import './data.css'

type Tab = 'values' | 'corrections'
const TABS: readonly { id: Tab; label: TKey }[] = [
  { id: 'values', label: 'dataview.tab.values' },
  { id: 'corrections', label: 'dataview.tab.corrections' },
]

/**
 * Section « Données » de l'Administration (NOTES_N.md §7.4, §7.5) : valeurs horaires brutes d'un flux avec leur provenance, correction
 * d'une heure avec motif, historique des corrections et rétablissement. Lecture : `data.read` ; corriger / rétablir : `data.correct`.
 * `timezone` : fuseau de l'usine (toutes les heures y sont écrites).
 */
export function DataSection({ timezone, initialFlow = null }: { timezone: string; initialFlow?: string | null }) {
  const t = useT()
  const { state } = useAuth()
  const canCorrect = canCorrectData(state)
  const tz = timezone || 'UTC'
  const [tab, setTab] = useRemembered<Tab>('donnees.tab', 'values', initialFlow ? 'values' : null)
  const flowsQ = useFlowsOverview()
  const treeQ = useTree()
  const resQ = useResources()
  const flows = useMemo(() => flowsQ.data ?? [], [flowsQ.data])
  const zones = useMemo(() => zoneByEntity(treeQ.data), [treeQ.data])
  const resNames = useMemo(() => new Map((resQ.data ?? []).map((r) => [r.code, r.name])), [resQ.data])
  const resourceName = useCallback((code: string) => resNames.get(code) ?? code, [resNames])

  return (
    <section className="dv" aria-labelledby="dv-title">
      <header className="dv-head">
        <h2 id="dv-title">{t('dataview.title')}</h2>
        <p className="muted">{t('dataview.intro')}</p>
      </header>
      <div className="dv-tabs" role="tablist" aria-label={t('dataview.tabs')}>
        {TABS.map((x) => (
          <button key={x.id} type="button" role="tab" id={`dv-tab-${x.id}`} aria-selected={tab === x.id} aria-controls={`dv-pane-${x.id}`}
            className={`dv-tab${tab === x.id ? ' is-on' : ''}`} onClick={() => setTab(x.id)}>{t(x.label)}</button>
        ))}
      </div>
      {flowsQ.isError && <Notice tone="error"><ErrorText error={flowsQ.error} /></Notice>}
      <div role="tabpanel" id={`dv-pane-${tab}`} aria-labelledby={`dv-tab-${tab}`}>
        {tab === 'values'
          ? <ValuesPanel key={initialFlow ?? ''} initialFlow={initialFlow} flows={flows} zones={zones} resourceName={resourceName} timezone={tz} canCorrect={canCorrect} />
          : <CorrectionsPanel flows={flows} resourceName={resourceName} timezone={tz} canCorrect={canCorrect} />}
      </div>
    </section>
  )
}
