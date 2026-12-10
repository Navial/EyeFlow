import { ArrowDown, ArrowUp, ArrowUpDown, Plus, Search } from 'lucide-react'
import { useMemo, useState } from 'react'
import { useFlowsOverview } from '../../api/flows'
import { useResources } from '../../api/queries'
import type { FlowOverview } from '../../api/types'
import { ErrorText } from '../../components/ErrorText'
import { Icon } from '../../components/Icon'
import { useLang, useT, type TKey } from '../../i18n'
import { routeHref } from '../../state/route'
import { useCanEdit } from '../edit/useCanEdit'
import {
  DEFAULT_SORT, NO_FILTERS, filterFlows, flowCounts, groupByResource, hasFilters, nextSort, pathLabel, sortFlows, usageSummary, type FlowFilters, type Sort, type SortKey,
} from './model'
import { AlertPills, OriginBadge, ResourceLabel } from './parts'

const CHIPS: { key: 'noValue' | 'sensorIssue' | 'estimated' | 'alerting' | 'noSource'; label: TKey }[] = [
  { key: 'noValue', label: 'flows.chip.noValue' },
  { key: 'sensorIssue', label: 'flows.chip.sensor' },
  { key: 'estimated', label: 'flows.chip.estimated' },
  { key: 'alerting', label: 'flows.chip.alerting' },
  { key: 'noSource', label: 'flows.chip.noSource' },
]

const COLUMNS: { key: SortKey; label: TKey }[] = [
  { key: 'path', label: 'flows.col.path' },
  { key: 'usage', label: 'flows.col.usage' },
  { key: 'origin', label: 'flows.col.origin' },
  { key: 'alerts', label: 'flows.col.alerts' },
]

/** Tableau de tous les flux actifs : filtres (ressource, texte, sans source, en alerte), tri par colonne, ouverture de la fiche au clic ou au clavier. */
export function FlowList() {
  const t = useT()
  const { lang } = useLang()
  const canEdit = useCanEdit()
  const flowsQ = useFlowsOverview()
  const resQ = useResources()
  const [filters, setFilters] = useState<FlowFilters>(NO_FILTERS)
  const [sort, setSort] = useState<Sort>(DEFAULT_SORT)

  const resources = useMemo(() => new Map((resQ.data ?? []).map((r) => [r.code, r] as const)), [resQ.data])
  const rows = flowsQ.data
  const counts = useMemo(() => flowCounts(rows ?? []), [rows])
  const shown = useMemo(
    () => (rows ? sortFlows(filterFlows(rows, filters, (c) => resources.get(c)?.name ?? c), sort, (c) => resources.get(c)?.name ?? c, lang) : []),
    [rows, filters, sort, resources, lang],
  )
  // Seules les ressources qui ont au moins un flux sont proposées dans le filtre.
  const resourceChoices = useMemo(() => {
    const used = new Set((rows ?? []).map((f) => f.resource))
    return [...used].map((code) => ({ code, name: resources.get(code)?.name ?? code })).sort((a, b) => a.name.localeCompare(b.name, lang))
  }, [rows, resources, lang])
  const groups = useMemo(() => groupByResource(shown), [shown])
  const set = (patch: Partial<FlowFilters>) => setFilters((f) => ({ ...f, ...patch }))

  const newButton = canEdit ? <a className="btn btn-solid" href={routeHref('flux', { new: '1' })}><Icon icon={Plus} size={16} />{t('flows.new')}</a> : null

  return (
    <div className="fx" aria-labelledby="fx-title">
      <header className="fx-head">
        <div>
          <h2 id="fx-title">{t('flows.title')}</h2>
          <p className="muted">{t('flows.subtitle')}</p>
        </div>
        {newButton}
      </header>

      {flowsQ.isError && (
        <div className="fx-card" role="alert">
          <p className="form-error"><ErrorText error={flowsQ.error} /></p>
          <button type="button" className="btn" onClick={() => { void flowsQ.refetch() }}>{t('auth.retry')}</button>
        </div>
      )}
      {flowsQ.isLoading && <p className="muted">{t('flows.loading')}</p>}

      {rows && rows.length === 0 && (
        <div className="fx-card fx-empty">
          <h3>{t('flows.empty.title')}</h3>
          <p>{t('flows.empty.text')}</p>
          {canEdit ? newButton : <p className="muted">{t('flows.empty.readonly')}</p>}
        </div>
      )}

      {rows && rows.length > 0 && (
        <section className="fx-card" aria-label={t('flows.filter.label')}>
          <div className="fx-filters">
            <label className="search-box">
              <Icon icon={Search} size={16} />
              <input type="search" value={filters.text} onChange={(e) => set({ text: e.target.value })} placeholder={t('flows.filter.search')}
                aria-label={t('flows.filter.searchLabel')} />
            </label>
            <label className="fx-select">
              <span className="sr-only">{t('flows.filter.resource')}</span>
              <select value={filters.resource} onChange={(e) => set({ resource: e.target.value })} aria-label={t('flows.filter.resource')}>
                <option value="">{t('flows.filter.allResources')}</option>
                {resourceChoices.map((r) => <option key={r.code} value={r.code}>{r.name}</option>)}
              </select>
            </label>
            {hasFilters(filters) && <button type="button" className="link-btn" onClick={() => setFilters(NO_FILTERS)}>{t('flows.filter.clear')}</button>}
          </div>

          <div className="fx-summary" role="group" aria-label={t('flows.chip.label')}>
            {CHIPS.filter((c) => counts[c.key] > 0 || filters[c.key]).map((c) => (
              <button key={c.key} type="button" className="fx-chip" aria-pressed={filters[c.key]} onClick={() => set({ [c.key]: !filters[c.key] })}>{t(c.label, { n: counts[c.key] })}</button>
            ))}
          </div>

          <p className="muted fx-count" role="status" aria-live="polite">{t('flows.shown', { n: shown.length, total: rows.length })}</p>

          {shown.length === 0 ? (
            <div className="fx-empty">
              <h3>{t('flows.noMatch.title')}</h3>
              <p>{t('flows.noMatch.text', { total: rows.length })}</p>
              <button type="button" className="btn" onClick={() => setFilters(NO_FILTERS)}>{t('flows.filter.clear')}</button>
            </div>
          ) : (
            <div className="fx-scroll">
              <table className="fx-table">
                <thead>
                  <tr>
                    {COLUMNS.map((c) => {
                      const active = sort.key === c.key
                      return (
                        <th key={c.key} scope="col" aria-sort={active ? (sort.dir === 'asc' ? 'ascending' : 'descending') : 'none'}>
                          <button type="button" className="fx-sort" onClick={() => setSort(nextSort(sort, c.key))} title={t('flows.sort.by', { col: t(c.label) })}>
                            {t(c.label)}
                            <Icon icon={active ? (sort.dir === 'asc' ? ArrowUp : ArrowDown) : ArrowUpDown} size={13} />
                          </button>
                        </th>
                      )
                    })}
                  </tr>
                </thead>
                {groups.map((g) => (
                  <tbody key={g.resource}>
                    <tr className="fx-group">
                      <th scope="colgroup" colSpan={COLUMNS.length}><ResourceLabel resource={resources.get(g.resource)} code={g.resource} /><span className="fx-count">({g.rows.length})</span></th>
                    </tr>
                    {g.rows.map((f) => <FlowRow key={f.code} flow={f} />)}
                  </tbody>
                ))}
              </table>
            </div>
          )}
        </section>
      )}
    </div>
  )
}

function FlowRow({ flow: f }: { flow: FlowOverview }) {
  const href = routeHref('flux', { flow: f.code })
  // Toute la ligne est cliquable à la souris ; au clavier, c'est le lien du trajet (un seul arrêt de tabulation par ligne).
  const open = (e: React.MouseEvent) => {
    if ((e.target as HTMLElement).closest('a, button, input, select')) return
    window.location.hash = href.slice(1)
  }
  return (
    <tr className="fx-row" onClick={open}>
      <td><a className="fx-open" href={href}>{pathLabel(f)}</a></td>
      <td className="fx-usage">{usageSummary(f)}</td>
      <td><OriginBadge flow={f} detail /></td>
      <td><AlertPills flow={f} /></td>
    </tr>
  )
}
