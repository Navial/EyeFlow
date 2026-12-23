import { ChevronDown, ChevronRight, RefreshCw, Search } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import type { AuditRow } from '../../api/auditTypes'
import { AuthErrorText } from '../../auth/AuthErrorText'
import { Notice } from '../../components/Form'
import { Icon } from '../../components/Icon'
import { getLocale, useLang, useT, type TKey } from '../../i18n'
import { useRemembered } from '../../state/remember'
import { useAuditFacets, useAuditPages } from './hooks'
import {
  AUDIT_CATEGORIES, AUDIT_PERIODS, DEFAULT_AUDIT_FILTERS, authorText, changeLines, customRangeInvalid, describeAction, extraLines, fmtAuditTime, hasActiveFilters,
  hasDetail, mergePages, personText, projectText, toAuditQuery, type AuditFilters, type AuditPeriod,
} from './auditModel'

const PERIOD_KEYS: Record<AuditPeriod, TKey> = {
  '24h': 'audit.period.24h', '7d': 'audit.period.7d', '30d': 'audit.period.30d', '90d': 'audit.period.90d', all: 'audit.period.all', custom: 'audit.period.custom',
}
const CATEGORY_KEYS: Record<(typeof AUDIT_CATEGORIES)[number], TKey> = {
  auth: 'audit.category.auth', account: 'audit.category.account', config: 'audit.category.config', data: 'audit.category.data',
}

/** Valeur qui ne suit la saisie qu'après une courte pause (la recherche texte ne lance pas une requête par lettre). */
function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value)
  useEffect(() => {
    const id = window.setTimeout(() => setV(value), ms)
    return () => window.clearTimeout(id)
  }, [value, ms])
  return v
}

/**
 * Section « Journal » : qui a fait quoi, quand, sur quelle usine. Lecture seule. Les lignes viennent du plus récent au plus ancien,
 * « Charger plus » demande la page suivante par curseur. Heures dans le fuseau de l'usine affichée (`timezone`).
 */
export function AuditSection({ timezone }: { timezone: string }) {
  const t = useT()
  useLang()
  const [filters, setFilters] = useRemembered<AuditFilters>('journal.filters', DEFAULT_AUDIT_FILTERS)
  const [text, setText] = useState(filters.q)
  const [stamp, setStamp] = useState(() => Date.now())
  const typed = useDebounced(text, 350)
  useEffect(() => { setFilters((f) => (f.q === typed ? f : { ...f, q: typed })) }, [typed, setFilters])

  // `now` ne change qu'à l'action de la personne : la clé de cache reste stable entre deux affichages.
  const query = useMemo(() => toAuditQuery(filters, stamp, timezone), [filters, stamp, timezone])
  const invalidRange = customRangeInvalid(filters)
  const pages = useAuditPages(query, !invalidRange)
  const facets = useAuditFacets(true)
  const rows = useMemo(() => mergePages(pages.data?.pages ?? []), [pages.data])
  const projectNames = useMemo(() => new Map((facets.data?.projects ?? []).map((p) => [p.code, p.name ?? p.code])), [facets.data])

  const set = (patch: Partial<AuditFilters>) => { setFilters((f) => ({ ...f, ...patch })); setStamp(Date.now()) }
  const reset = () => { setText(''); setFilters(DEFAULT_AUDIT_FILTERS); setStamp(Date.now()) }
  const refresh = () => { setStamp(Date.now()); void pages.refetch(); void facets.refetch() }

  return (
    <section className="admin-card" aria-labelledby="audit-title">
      <div className="admin-card-head">
        <h3 id="audit-title">{t('audit.title')}</h3>
        <div className="audit-tools">
          {hasActiveFilters(filters) && <button type="button" className="btn btn-sm" onClick={reset}>{t('audit.filters.reset')}</button>}
          <button type="button" className="btn btn-sm" onClick={refresh} disabled={pages.isFetching}>
            <Icon icon={RefreshCw} size={15} />{t('audit.refresh')}
          </button>
        </div>
      </div>
      <p className="muted">{t('audit.intro')}</p>

      <div className="audit-filters" role="search" aria-label={t('audit.filters.label')}>
        <label className="ffield">
          <span className="ffield-label">{t('audit.filters.period')}</span>
          <select value={filters.period} onChange={(e) => set({ period: e.target.value as AuditPeriod })}>
            {AUDIT_PERIODS.map((p) => <option key={p} value={p}>{t(PERIOD_KEYS[p])}</option>)}
          </select>
        </label>
        {filters.period === 'custom' && (
          <>
            <label className="ffield">
              <span className="ffield-label">{t('audit.filters.from')}</span>
              <input type="date" value={filters.fromDate} max={filters.toDate || undefined} onChange={(e) => set({ fromDate: e.target.value })} />
            </label>
            <label className="ffield">
              <span className="ffield-label">{t('audit.filters.to')}</span>
              <input type="date" value={filters.toDate} min={filters.fromDate || undefined} onChange={(e) => set({ toDate: e.target.value })} />
            </label>
          </>
        )}
        <label className="ffield">
          <span className="ffield-label">{t('audit.filters.category')}</span>
          <select value={filters.category} onChange={(e) => set({ category: e.target.value as AuditFilters['category'] })}>
            <option value="">{t('audit.filters.anyCategory')}</option>
            {AUDIT_CATEGORIES.map((c) => <option key={c} value={c}>{t(CATEGORY_KEYS[c])}</option>)}
          </select>
        </label>
        <label className="ffield">
          <span className="ffield-label">{t('audit.filters.person')}</span>
          <select value={filters.actor} onChange={(e) => set({ actor: e.target.value })}>
            <option value="">{t('audit.filters.anyPerson')}</option>
            {(facets.data?.actors ?? []).map((a) => <option key={a.id} value={String(a.id)}>{personText(a) ?? `#${a.id}`}</option>)}
          </select>
        </label>
        <label className="ffield">
          <span className="ffield-label">{t('audit.filters.project')}</span>
          <select value={filters.project} onChange={(e) => set({ project: e.target.value })}>
            <option value="">{t('audit.filters.anyProject')}</option>
            <option value="none">{t('audit.filters.commonProject')}</option>
            {(facets.data?.projects ?? []).map((p) => <option key={p.code} value={p.code}>{p.name ?? p.code}</option>)}
          </select>
        </label>
        <label className="search-box audit-search">
          <Icon icon={Search} size={15} />
          <input type="search" value={text} maxLength={100} onChange={(e) => setText(e.target.value)} placeholder={t('audit.filters.search')} aria-label={t('audit.filters.search')} />
        </label>
      </div>

      {invalidRange && <Notice tone="info">{t('audit.filters.rangeInvalid')}</Notice>}
      {facets.isError && <p className="muted">{t('audit.facetsError')}</p>}

      {pages.isError && rows.length === 0 && (
        <Notice tone="error">
          <AuthErrorText error={pages.error} context="admin" />{' '}
          <button type="button" className="link-btn" onClick={() => { void pages.refetch() }}>{t('auth.retry')}</button>
        </Notice>
      )}
      {pages.isLoading && !invalidRange && <p className="muted" role="status">{t('audit.loading')}</p>}
      {pages.data && rows.length === 0 && <p className="muted audit-empty">{hasActiveFilters(filters) ? t('audit.emptyFiltered') : t('audit.empty')}</p>}

      {rows.length > 0 && (
        <>
          <table className="audit-table">
            <thead>
              <tr>
                <th scope="col">{t('audit.col.time')}</th>
                <th scope="col">{t('audit.col.person')}</th>
                <th scope="col">{t('audit.col.action')}</th>
                <th scope="col">{t('audit.col.project')}</th>
                <th scope="col"><span className="sr-only">{t('audit.col.detail')}</span></th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => <AuditRowView key={r.id} row={r} timezone={timezone} projectNames={projectNames} />)}
            </tbody>
          </table>
          <div className="audit-foot">
            <span className="muted" role="status">{t('audit.shown', { n: rows.length })}</span>
            {pages.hasNextPage && (
              <button type="button" className="btn" onClick={() => { void pages.fetchNextPage() }} disabled={pages.isFetchingNextPage}>
                {pages.isFetchingNextPage ? t('audit.loading') : t('audit.more')}
              </button>
            )}
            {pages.isError && <span className="field-error"><AuthErrorText error={pages.error} context="admin" /></span>}
          </div>
        </>
      )}
    </section>
  )
}

function AuditRowView({ row, timezone, projectNames }: { row: AuditRow; timezone: string; projectNames: ReadonlyMap<string, string> }) {
  const t = useT()
  const [open, setOpen] = useState(false)
  const detailId = `audit-detail-${row.id}`
  const project = projectText(row, projectNames)
  const expandable = hasDetail(row)
  const author = authorText(row, t)
  return (
    <>
      <tr className={`audit-row${open ? ' is-open' : ''}${row.actor === null ? ' no-actor' : ''}`}>
        <td data-label={t('audit.col.time')} className="cell-date">{fmtAuditTime(row.ts, timezone, getLocale())}</td>
        <td data-label={t('audit.col.person')} className="cell-person">{author}</td>
        <td data-label={t('audit.col.action')} className="cell-action">{describeAction(row, t, timezone)}</td>
        <td data-label={t('audit.col.project')} className="cell-project">{project ?? <span className="muted">{t('audit.project.common')}</span>}</td>
        <td className="cell-toggle">
          {expandable && (
            <button type="button" className="btn btn-sm" aria-expanded={open} aria-controls={detailId} onClick={() => setOpen((o) => !o)}>
              <Icon icon={open ? ChevronDown : ChevronRight} size={15} />{open ? t('audit.detail.hide') : t('audit.detail.show')}
            </button>
          )}
        </td>
      </tr>
      {open && (
        <tr className="audit-detail-row">
          <td colSpan={5} id={detailId}><AuditDetail row={row} timezone={timezone} /></td>
        </tr>
      )}
    </>
  )
}

export function AuditDetail({ row, timezone }: { row: AuditRow; timezone: string }) {
  const t = useT()
  const changes = changeLines(row, t)
  const extras = extraLines(row, t, timezone)
  return (
    <div className="audit-detail">
      {changes.length > 0 && (
        <ul className="audit-changes" aria-label={t('audit.detail.changes')}>
          {changes.map((line, i) => <li key={i}>{line}</li>)}
        </ul>
      )}
      {extras.length > 0 && <ul className="audit-extras">{extras.map((line, i) => <li key={i}>{line}</li>)}</ul>}
      <p className="muted audit-meta">
        <span>{t('audit.detail.source', { source: row.source === 'cli' ? t('audit.source.cli') : t('audit.source.api') })}</span>
        {row.ip && <span>{t('audit.detail.ip', { ip: row.ip })}</span>}
        <span>{t('audit.detail.code', { code: row.action })}</span>
      </p>
    </div>
  )
}
