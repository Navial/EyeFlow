import { useMemo, useState } from 'react'
import { ApiError } from '../../api/client'
import type { PriceLine, PriceOrigin, PriceScopeFlow, PriceVersion, PricedResource, PricingResource, SiteInfo } from '../../api/types'
import { useAuth } from '../../auth/AuthContext'
import { canEditPrices } from '../../auth/model'
import { Notice } from '../../components/Form'
import { useLang, useT, type TKey } from '../../i18n'
import { fmtExact, fmtUnitPrice, prettyUnit } from '../../lib/format'
import { REFILLS_SECTION, refillsHref, useRoute } from '../../state/route'
import { useTheme } from '../../state/theme'
import { RefillList } from '../refills/RefillList'
import { useDeleteVersion, usePriceCurve, usePricingOverview, usePricingResource } from './hooks'
import { PriceChart } from './PriceChart'
import { SeriesPanel } from './SeriesManager'
import { VersionDialog, flowLabel, type DialogMode } from './VersionDialog'
import { RHYTHM_KEY, WARNING_KEY, curveIsEmpty, headlineLine, isLastKnown, lineKey, priceRange, pricingErrorKey, resourceState, scopeKind, sortLines } from './model'

const ORIGIN_KEY: Record<PriceOrigin, TKey> = { file: 'prices.origin.file', app: 'prices.origin.app', delivery: 'prices.origin.delivery' }

function useDateFmt(timezone: string) {
  const { locale } = useLang()
  return useMemo(() => {
    const f = new Intl.DateTimeFormat(locale, { dateStyle: 'medium', timeZone: timezone })
    const ft = new Intl.DateTimeFormat(locale, { dateStyle: 'medium', timeStyle: 'short', timeZone: timezone })
    return { day: (iso: string) => f.format(new Date(iso)), moment: (iso: string) => ft.format(new Date(iso)) }
  }, [locale, timezone])
}

/**
 * Écran Prix : à quel prix l'usine achète. Liste des ressources et détail de la ressource choisie ; en dessous, la section « Pleins et livraisons »
 * (pleins détectés et livraisons saisies, à chiffrer), affichée seulement si l'usine a des stocks livrés.
 */
export function PricesView({ site }: { site: SiteInfo }) {
  const t = useT()
  const [route] = useRoute()
  const overview = usePricingOverview(true)
  const selected = route.params.get('resource')
  const resources = overview.data?.resources ?? []
  const current = resources.find((r) => r.code === selected) ?? null
  const priced = resources.filter((r) => r.priced).length
  // La section Pleins et livraisons est sous la liste et le détail : on n'y défile qu'une fois les deux affichés (sinon ils la repoussent ensuite).
  const detail = usePricingResource(current?.code ?? null)
  const laidOut = !overview.isPending && (current === null || detail.data?.resource.code === current.code || detail.isError)

  if (overview.isError) return <div className="prices"><Notice tone="error">{t(pricingErrorKey(overview.error))}</Notice></div>

  return (
    <div className={`prices${current ? ' has-detail' : ''}`}>
      <header className="prices-head">
        <h1>{t('prices.title')}</h1>
        <p className="muted">{t('prices.intro')}</p>
        {resources.length > 0 && <p className="prices-count" role="status">{t('prices.count', { n: priced, total: resources.length })}</p>}
      </header>
      <div className="prices-grid">
        <nav className="prices-list" aria-label={t('prices.list')}>
          {overview.isPending && <p className="muted">{t('app.loading.title')}</p>}
          <ul>
            {resources.map((r) => <li key={r.code}><ResourceRow resource={r} selected={r.code === selected} currency={overview.data?.meta.currency ?? 'EUR'} /></li>)}
          </ul>
        </nav>
        <section className="prices-detail" aria-live="polite">
          {current ? <ResourceDetail code={current.code} timezone={site.timezone} /> : (
            <div className="prices-empty"><h2>{t('prices.pick.title')}</h2><p className="muted">{t('prices.pick.text')}</p></div>
          )}
        </section>
      </div>
      <RefillList timezone={site.timezone} reveal={laidOut && route.params.get('section') === REFILLS_SECTION} />
    </div>
  )
}

function ResourceRow({ resource: r, selected, currency }: { resource: PricedResource; selected: boolean; currency: string }) {
  const t = useT()
  const head = headlineLine(r.lines)
  const range = priceRange(r.lines)
  const state = resourceState(r.lines)
  const extra = r.lines.filter((l) => l !== head && !l.derived).length
  return (
    <a className={`pr-row${selected ? ' is-on' : ''}`} href={`#/prix?resource=${encodeURIComponent(r.code)}`} aria-current={selected ? 'page' : undefined}>
      <span className="pr-dot" style={{ background: r.color }} aria-hidden="true" />
      <span className="pr-row-main">
        <strong>{r.name}</strong>
        <span className="muted">
          {range ? <>{fmtUnitPrice(range.min, currency, r.unit)} – {fmtUnitPrice(range.max, currency, r.unit)} · {t('prices.row.count', { n: range.count })}</>
            : head?.now ? <>{fmtUnitPrice(head.now.unit_price, currency, r.unit)} · {t(RHYTHM_KEY[head.rhythm])}{extra > 0 ? ` · ${t('prices.row.more', { n: extra })}` : ''}</>
            : head ? t('prices.row.noPriceNow') : t('prices.row.none')}
        </span>
      </span>
      {state === 'unpriced' && <span className="pr-badge">{t('prices.state.unpriced')}</span>}
      {state === 'attention' && <span className="pr-badge is-warn">{t('prices.state.attention')}</span>}
    </a>
  )
}

function ResourceDetail({ code, timezone }: { code: string; timezone: string }) {
  const t = useT()
  const q = usePricingResource(code)
  const canEdit = canEditPrices(useAuth().state)
  const [dialog, setDialog] = useState<DialogMode | null>(null)
  const data = q.data
  if (q.isError) return <Notice tone="error">{t(pricingErrorKey(q.error))}</Notice>
  if (!data || data.resource.code !== code) return <p className="muted">{t('app.loading.title')}</p>
  const lines = sortLines(data.lines)
  const res = data.resource

  return (
    <div className="pr-detail">
      <a className="pr-back" href="#/prix">← {t('prices.back')}</a>
      <div className="pr-title">
        <span className="pr-dot is-big" style={{ background: res.color }} aria-hidden="true" />
        <div>
          <h2>{res.name}</h2>
          <p className="muted">{t('prices.unit', { unit: prettyUnit(res.unit) })}</p>
        </div>
        {canEdit && <button type="button" className="btn btn-solid pr-add" onClick={() => setDialog({ type: 'new', line: null })}>{t('prices.add')}</button>}
      </div>

      {lines.length === 0 && (
        <div className="pr-card pr-unpriced">
          <h3>{t('prices.unpriced.title')}</h3>
          <p>{t('prices.unpriced.text', { name: res.name })}</p>
          {canEdit ? <button type="button" className="btn btn-solid" onClick={() => setDialog({ type: 'new', line: null })}>{t('prices.unpriced.cta')}</button>
            : <p className="muted">{t('prices.unpriced.readonly')}</p>}
          {data.deliverable.length > 0 && <p className="muted">{t('prices.unpriced.delivery')} <a href={refillsHref(res.code)}>{t('prices.rhythm.delivery.open')}</a></p>}
        </div>
      )}

      {lines.map((l) => (
        <LineCard key={lineKey(l)} line={l} data={data} timezone={timezone} canEdit={canEdit} onDialog={setDialog} />
      ))}

      <SeriesPanel data={data} canEdit={canEdit} timezone={timezone} />
      {dialog && <VersionDialog data={data} mode={dialog} onClose={() => setDialog(null)} />}
    </div>
  )
}

function scopeTitle(line: PriceLine, data: PricingResource, t: ReturnType<typeof useT>): string {
  const kind = scopeKind(line)
  if (kind === 'site') return t('prices.scope.site')
  if (kind === 'entity') return t('prices.scope.entityOf', { name: line.entity_name ?? line.entity ?? '' })
  const f: PriceScopeFlow | undefined = data.scope.flows.find((x) => x.code === line.flow)
  return t('prices.scope.flowOf', { name: f ? flowLabel(f) : line.flow ?? '' })
}

function LineCard({ line, data, timezone, canEdit, onDialog }: {
  line: PriceLine; data: PricingResource; timezone: string; canEdit: boolean; onDialog: (m: DialogMode) => void
}) {
  const t = useT()
  const { resolved } = useTheme()
  const fmt = useDateFmt(timezone)
  const [open, setOpen] = useState<'history' | 'curve' | null>(null)
  const res = data.resource
  const currency = data.meta.currency
  const price = (v: number | null | undefined) => fmtUnitPrice(v, currency, res.unit)
  const scope = { resource: res.code, entity: line.entity, flow: line.flow, isRevenue: line.is_revenue }
  const curve = usePriceCurve(open === 'curve' ? scope : null, '', '')
  const current = line.versions.find((v) => v.current) ?? null
  const isDelivery = line.rhythm === 'delivery'
  const next = line.next

  return (
    <article className={`pr-card pr-line${line.derived ? ' is-derived' : ''}`}>
      <div className="pr-card-head">
        <h3>
          {scopeTitle(line, data, t)}
          {line.is_revenue && <span className="pr-badge is-revenue">{t('prices.scope.revenueTag')}</span>}
        </h3>
        <div className="pr-badges">
          <span className="pr-badge">{t(RHYTHM_KEY[line.rhythm])}</span>
          {line.origin && !(line.origin === 'delivery' && isDelivery) && <span className="pr-badge">{t(ORIGIN_KEY[line.origin])}</span>}
          {line.status === 'estimated' && <span className="pr-badge is-warn">{t('prices.status.estimated')}</span>}
        </div>
      </div>

      {line.derived ? (
        <p className="muted">{t('prices.line.derived')}</p>
      ) : (
        <div className="pr-now">
          {line.now ? (
            <>
              <span className="pr-price">{price(line.now.unit_price)}</span>
              <span className="muted">
                {isLastKnown(line.now.price_at, data.meta.now) ? t('prices.line.lastKnown', { when: fmt.moment(line.now.price_at) })
                  : line.now.period_name && line.rhythm === 'schedule' ? t('prices.line.nowPeriod', { name: line.now.period_name }) : t('prices.line.now')}
                {line.range && ` · ${t('prices.line.range', { min: price(line.range.min), max: price(line.range.max) })}`}
              </span>
            </>
          ) : <span className="pr-price is-none">{t('prices.line.noPrice')}</span>}
        </div>
      )}

      {next && (
        <p className="pr-next">
          {next.reason === 'ends' ? t('prices.next.ends', { when: fmt.moment(next.at) })
            : next.reason === 'next_period' ? t('prices.next.period', { when: fmt.moment(next.at), price: price(next.unit_price) })
            : next.unit_price === null ? t('prices.next.versionOnly', { when: fmt.day(next.at) })
            : t('prices.next.version', { when: fmt.day(next.at), price: price(next.unit_price) })}
        </p>
      )}
      {!line.derived && line.warnings.filter((w) => w !== 'ends' && w !== 'estimated').map((w) => <p key={w} className="pr-warn">{t(WARNING_KEY[w])}</p>)}
      {current?.series && <p className="muted">{t('prices.line.fromSeries', { series: current.series.name, mult: fmtExact(current.multiplier ?? 1), adder: fmtExact(current.adder ?? 0) })}</p>}
      {current?.label && <p className="muted pr-label">« {current.label} »</p>}
      {isDelivery && !line.derived && (
        <p className="muted">{t('prices.line.deliveryText')} <a href={refillsHref(res.code)}>{t('prices.rhythm.delivery.open')}</a></p>
      )}

      {!line.derived && (
        <div className="pr-actions">
          {canEdit && !isDelivery && (
            <button type="button" className="btn btn-small" onClick={() => onDialog({ type: 'new', line, from: current ?? undefined })}>{t('prices.line.change')}</button>
          )}
          <button type="button" className="btn btn-small" aria-pressed={open === 'history'} onClick={() => setOpen(open === 'history' ? null : 'history')}>
            {t('prices.line.history', { n: line.versions_total })}
          </button>
          <button type="button" className="btn btn-small" aria-pressed={open === 'curve'} onClick={() => setOpen(open === 'curve' ? null : 'curve')}>{t('prices.line.curve')}</button>
        </div>
      )}

      {open === 'curve' && (
        <div className="pr-curve">
          {curve.isError ? <Notice tone="error">{t(pricingErrorKey(curve.error))}</Notice>
            : curve.data && curveIsEmpty(curve.data.rows) ? <p className="muted pr-nocurve">{t('prices.chart.empty')}</p>
            : curve.data ? <PriceChart rows={curve.data.rows} currency={currency} unit={res.unit} color={res.color} timezone={timezone} theme={resolved} />
            : <p className="muted">{t('app.loading.title')}</p>}
          <p className="muted pr-foot">{t('prices.chart.note')}</p>
        </div>
      )}
      {open === 'history' && <History line={line} data={data} fmt={fmt} canEdit={canEdit} onDialog={onDialog} />}
    </article>
  )
}

function versionPrice(v: PriceVersion, price: (n: number | null) => string, t: ReturnType<typeof useT>): string {
  if (v.rhythm === 'market') return t('prices.hist.market', { series: v.series?.name ?? '?', mult: fmtExact(v.multiplier ?? 1), adder: fmtExact(v.adder ?? 0) })
  if (v.periods.length > 1) {
    const ps = v.periods.map((p) => p.unit_price)
    return t('prices.hist.schedule', { min: price(Math.min(...ps)), max: price(Math.max(...ps)), n: new Set(v.periods.map((p) => p.name)).size })
  }
  return price(v.unit_price)
}

function History({ line, data, fmt, canEdit, onDialog }: {
  line: PriceLine; data: PricingResource; fmt: ReturnType<typeof useDateFmt>; canEdit: boolean; onDialog: (m: DialogMode) => void
}) {
  const t = useT()
  const del = useDeleteVersion()
  const [confirm, setConfirm] = useState<number | null>(null)
  const price = (n: number | null) => fmtUnitPrice(n, data.meta.currency, data.resource.unit)
  const hidden = line.versions_total - line.versions.length
  return (
    <div className="pr-history">
      <table>
        <thead><tr><th>{t('prices.hist.from')}</th><th>{t('prices.hist.price')}</th><th>{t('prices.hist.source')}</th><th /></tr></thead>
        <tbody>
          {line.versions.map((v) => (
            <tr key={v.id} className={v.current ? 'is-current' : v.future ? 'is-future' : ''}>
              <td>
                <div>{fmt.day(v.valid_from)}</div>
                <div className="muted">{v.valid_to ? t('prices.hist.until', { when: fmt.day(v.valid_to) }) : v.current ? t('prices.hist.current') : ''}{v.future ? t('prices.hist.future') : ''}</div>
              </td>
              <td>
                <div>{versionPrice(v, price, t)}</div>
                <div className="muted">{t(RHYTHM_KEY[v.rhythm])}{v.status === 'estimated' ? ` · ${t('prices.status.estimated')}` : ''}{v.label ? ` · ${v.label}` : ''}</div>
              </td>
              <td className="muted">
                {t(ORIGIN_KEY[v.origin])}
                {v.created_by && <div>{v.created_by}</div>}
              </td>
              <td className="pr-cell-actions">
                {canEdit && v.editable && (confirm === v.id
                  ? <>
                      <button type="button" className="link-btn is-danger" disabled={del.isPending} onClick={() => del.mutate(v.id, { onSuccess: () => setConfirm(null) })}>{t('prices.confirmDelete')}</button>
                      <button type="button" className="link-btn" onClick={() => setConfirm(null)}>{t('common.cancel')}</button>
                    </>
                  : <>
                      <button type="button" className="link-btn" onClick={() => onDialog({ type: 'edit', line, version: v })}>{t('prices.edit')}</button>
                      <button type="button" className="link-btn" onClick={() => setConfirm(v.id)}>{t('prices.delete')}</button>
                    </>)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {hidden > 0 && <p className="muted">{t('prices.hist.hidden', { n: hidden })}</p>}
      {line.versions.some((v) => !v.editable && v.origin === 'file') && <p className="muted">{t('prices.hist.fileNote')}</p>}
      {del.error && <Notice tone="error">{t(pricingErrorKey(del.error))}{del.error instanceof ApiError && del.error.detail && <small className="err-detail">{del.error.detail}</small>}</Notice>}
    </div>
  )
}
