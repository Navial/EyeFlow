import { Search } from 'lucide-react'
import { useId, useMemo, useState } from 'react'
import type { FlowOverview } from '../../../api/types'
import { Icon } from '../../../components/Icon'
import { useT } from '../../../i18n'
import { flowLabel, groupFlows } from './model'

/**
 * Choix du flux : recherche par texte (chemin, ressource, code) et liste groupée par zone de l'équipement d'origine. Un flux calculé est signalé
 * dans son libellé (ses valeurs ne se corrigent pas). Liste native : clavier et lecteurs d'écran sans travail de plus.
 */
export function FlowPicker({ flows, zones, resourceName, value, onChange }: {
  flows: readonly FlowOverview[]
  zones: ReadonlyMap<string, string>
  resourceName: (code: string) => string
  value: string | null
  onChange: (code: string | null) => void
}) {
  const t = useT()
  const id = useId()
  const [query, setQuery] = useState('')
  const groups = useMemo(() => groupFlows(flows, zones, query, resourceName), [flows, zones, query, resourceName])
  const count = groups.reduce((n, g) => n + g.flows.length, 0)
  // Le flux choisi reste dans la liste même si le texte de recherche ne le trouve plus (sinon la liste le perdrait de vue).
  const selected = value ? flows.find((f) => f.code === value) : undefined
  const keep = selected && !groups.some((g) => g.flows.some((f) => f.code === selected.code))
  return (
    <div className="dv-picker">
      <div className="form-field">
        <label htmlFor={`${id}-q`}>{t('dataview.flow.search')}</label>
        <div className="dv-search">
          <Icon icon={Search} size={16} />
          <input id={`${id}-q`} type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder={t('dataview.flow.searchHint')} autoComplete="off" />
        </div>
      </div>
      <div className="form-field">
        <label htmlFor={`${id}-s`}>{t('dataview.flow.label')}</label>
        <select id={`${id}-s`} value={value ?? ''} onChange={(e) => onChange(e.target.value || null)}>
          <option value="">{t('dataview.flow.choose')}</option>
          {keep && selected && <option value={selected.code}>{flowLabel(selected, resourceName)}</option>}
          {groups.map((g) => (
            <optgroup key={g.zone || '-'} label={g.zone || t('dataview.zone.rest')}>
              {g.flows.map((f) => (
                <option key={f.code} value={f.code}>{flowLabel(f, resourceName)}{f.mode === 'computed' ? ` · ${t('dataview.flow.computedTag')}` : ''}</option>
              ))}
            </optgroup>
          ))}
        </select>
        {query.trim() !== '' && <div className="field-hint" role="status">{count === 0 ? t('dataview.flow.none') : t('dataview.flow.found', { n: count })}</div>}
      </div>
    </div>
  )
}
