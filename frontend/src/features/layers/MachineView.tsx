import { Info, TriangleAlert } from 'lucide-react'
import { Fragment, useEffect, useId, useMemo, useRef, useState } from 'react'
import { apiUrl } from '../../api/client'
import { useEntityFlows, useEntitySeries, useZoneMembership } from '../../api/queries'
import type { Resource, SeriesFlow, SiteInfo } from '../../api/types'
import { ErrorText } from '../../components/ErrorText'
import { Icon } from '../../components/Icon'
import { Prov, ShareNote } from '../../components/Provenance'
import { useT } from '../../i18n'
import { currencySymbol, fmtMoney, fmtPercent, fmtQty, prettyUnit } from '../../lib/format'
import { resourceIcon } from '../../lib/icons'
import { fmtEstQty, hasEstimate, isMixed } from '../../lib/provenance'
import { useFilters } from '../../state/filters'
import { useIconColor, useTheme } from '../../state/theme'
import { NodeIcon } from '../factory/nodes'
import { buildAxis, measuredCoverage, priceCoverage, rebucket, type Granularity } from './buckets'
import { buildMachineDaily, resourcesOf } from './buildMachineDaily'
import { buildSankey, type EntityInfo, type ResourceInfo, type SankeyModel, type SankeyRow } from './buildSankey'
import { LayersChart } from './LayersChart'
import { MachineSankey } from './MachineSankey'
import { CATEGORICAL, OTHERS_COLOR } from './palette'
import { PeriodNote } from './PeriodNote'
import { computeGap, findRelays, type Gap } from './unattributed'

interface Props {
  site: SiteInfo
  entity: string | null
  period: { from: string; to: string } | null
  info: ReadonlyMap<string, EntityInfo>
  resources: Resource[]
  /** Prix (euros) à la place des quantités. */
  money: boolean
  /** Pas de la vue « Jour par jour » : 'day' (ou 'hour' pour une période de 24 h). */
  granularity: Granularity
  /** Recentre le diagramme sur une autre entité (clic sur un nœud voisin ou sur son nom dans le tableau). */
  onSelect: (entity: string) => void
}

/** « L'épaisseur n'est pas comparable entre ressources » + une bulle d'explication (survol, focus ou clic : le toucher n'a pas de survol). */
function ScaleNote() {
  const t = useT()
  const id = useId()
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const onDown = (e: PointerEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false) }
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false) }
    document.addEventListener('pointerdown', onDown)
    document.addEventListener('keydown', onKey)
    return () => { document.removeEventListener('pointerdown', onDown); document.removeEventListener('keydown', onKey) }
  }, [open])
  return (
    <div className="sk-scale" ref={box} onMouseLeave={() => setOpen(false)}>
      <span className="muted">{t('sankey.scaleNote')}</span>
      <button type="button" className="sk-info" aria-label={t('sankey.scaleHelp.open')} aria-expanded={open} aria-controls={id}
        onClick={() => setOpen((o) => !o)} onMouseEnter={() => setOpen(true)}>
        <Icon icon={Info} size={15} />
      </button>
      {open && <div id={id} role="note" className="sk-scale-pop">{t('sankey.scaleHelp')}</div>}
    </div>
  )
}

function Neighbour({ row, onSelect }: { row: SankeyRow; onSelect: (entity: string) => void }) {
  const t = useT()
  return row.selectable
    ? <button type="button" className="link-btn" title={t('sankey.recentre', { name: row.entityName })} onClick={() => onSelect(row.entity)}>{row.entityName}</button>
    : <>{row.entityName}</>
}

function Legend({ model }: { model: SankeyModel }) {
  const t = useT()
  const tint = useIconColor()
  return (
    <ul className="sk-legend" aria-label={t('sankey.legend.label')}>
      {model.resources.map((r) => (
        <li key={r.code}>
          <span className={`sk-sw${r.priced ? '' : ' is-unpriced'}`} style={r.priced ? { background: tint(r.color) } : undefined} />
          <span className="sk-leg-ico" style={{ color: tint(r.color) }}><Icon icon={resourceIcon(r)} size={14} stroke={2.1} /></span>
          {r.name} {r.priced ? <span className="muted">({prettyUnit(r.unit)})</span> : <span className="sk-noprice-tag">{t('sankey.noPrice.tag')}</span>}
        </li>
      ))}
      {model.hasLoss && <li><span className="sk-sw is-loss" />{t('sankey.legend.loss')}</li>}
      {model.groups.some((g) => g.rows.some((r) => hasEstimate(r.estimatedShare))) && <li><span className="prov-approx" aria-hidden="true">≈</span> {t('prov.legend.approx')}</li>}
    </ul>
  )
}

/** Tableau « Totaux » : les mêmes flux que le diagramme (et ceux de total nul), en colonnes Input / Output, par ressource. */
function FlowTable({ model, currency, csv, onSelect }: { model: SankeyModel; currency: string; csv: string; onSelect: (entity: string) => void }) {
  const t = useT()
  const tint = useIconColor()
  const cols = model.hasEuro ? 5 : 4
  return (
    <section className="table-card">
      <div className="table-head">
        <h2>{t('layers.totals')}</h2>
        <a className="btn" href={csv} download>{t('layers.exportCsv')}</a>
      </div>
      <div className="table-scroll">
        <table className="sk-table">
          <caption className="sr-only">{t('sankey.table.caption', { name: model.center.name })}</caption>
          <thead>
            <tr>
              <th scope="col">{t('io.input')}</th><th scope="col">{t('io.output')}</th>
              <th scope="col" className="num">{t('layers.col.total')}</th><th scope="col" className="num">{t('layers.col.share')}</th>
              {model.hasEuro && <th scope="col" className="num">{t('sankey.col.value')}</th>}
            </tr>
          </thead>
          {model.groups.map(({ resource: r, rows }) => (
            <tbody key={r.code}>
              <tr className="sk-group">
                <th scope="colgroup" colSpan={cols}>
                  <span className="sw" style={{ background: tint(r.color) }} />
                  {r.name} <span className="muted">({prettyUnit(r.unit)})</span>
                  {!r.priced && <span className="sk-noprice-tag">{t('sankey.noPrice.tag')}</span>}
                  <span className="sk-group-totals">
                    {r.totalIn > 0 && <span>{t('io.input')} <b>{fmtEstQty(r.totalIn, r.unit, r.shareIn)}</b></span>}
                    {r.totalOut > 0 && <span>{t('io.output')} <b>{fmtEstQty(r.totalOut, r.unit, r.shareOut)}</b></span>}
                  </span>
                </th>
              </tr>
              {rows.map((row) => (
                <tr key={row.id}>
                  <td>{row.direction === 'in' && <Neighbour row={row} onSelect={onSelect} />}</td>
                  <td>
                    {row.direction === 'out' && <Neighbour row={row} onSelect={onSelect} />}
                    {row.isLoss && <span className="sk-loss-tag">{t('io.loss')}</span>}
                  </td>
                  <td className="num"><Prov share={row.estimatedShare}>{fmtQty(row.total, row.unit)}</Prov>{isMixed(row.estimatedShare) && <ShareNote share={row.estimatedShare} block />}</td>
                  <td className="num">{row.share === null ? '—' : fmtPercent(row.share)}</td>
                  {model.hasEuro && <td className="num">{r.valued ? <Prov share={row.estimatedShare}>{fmtMoney(row.cost, currency)}</Prov> : ''}</td>}
                </tr>
              ))}
            </tbody>
          ))}
        </table>
      </div>
    </section>
  )
}

type Sub = 'flow' | 'daily'

/** Flux affichés pour un équipement : voisin non masqué, et pertes seulement si elles sont cochées. */
function visibleAround(flows: SeriesFlow[], entity: string, hidden: ReadonlySet<string>, showLosses: boolean): SeriesFlow[] {
  return flows.filter((f) => (showLosses || !f.is_loss) && !hidden.has(f.from_entity === entity ? f.to_entity : f.from_entity))
}

/** Vue « Jour par jour » : l'évolution d'une ressource à travers la machine (Output au-dessus de l'axe, Input en dessous). */
function DailyView({ site, entity, period, info, resources, money, granularity }: Omit<Props, 'onSelect'> & { entity: string; period: { from: string; to: string } | null }) {
  const t = useT()
  const { resolved } = useTheme()
  const { hiddenEntities, showLosses } = useFilters()
  // Heure par heure, regroupé ici sur l'axe complet de la période (`buckets.ts`).
  const hourly = { entity, from: period?.from ?? '', to: period?.to, granularity: 'hour' }
  const q = useEntitySeries({ ...hourly, value: money ? 'cost' : 'quantity' })
  // Mode prix : les quantités disent quelles ressources l'équipement manipule, même celles sans prix (qu'on ne cache pas).
  const qtyQ = useEntitySeries({ ...hourly, value: 'quantity', enabled: money })
  const axis = useMemo(() => buildAxis(period ?? { from: '', to: '' }, granularity, site.timezone), [period, granularity, site.timezone])
  const [picked, setPicked] = useState<string | null>(null)
  const symbol = currencySymbol(site.currency)

  const present = useMemo(() => {
    const codes = new Set(resourcesOf((money ? qtyQ.data : q.data)?.series ?? []))
    return resources.filter((r) => codes.has(r.code))
  }, [q.data, qtyQ.data, resources, money])
  const pricedCodes = useMemo(() => new Set(resourcesOf(q.data?.series ?? [])), [q.data])
  const current = present.find((r) => r.code === picked) ?? present[0] ?? null
  const noPrice = money && current !== null && !pricedCodes.has(current.code) && !q.isPending && !qtyQ.isPending
  const own = useMemo(() => (q.data?.series ?? []).filter((f) => f.resource === current?.code), [q.data, current])
  const stale = q.isPlaceholderData || (money && qtyQ.isPlaceholderData)
  const fill = useMemo(() => {
    if (!q.data || stale) return undefined
    const quantities = money ? (qtyQ.data?.series ?? []).filter((f) => f.resource === current?.code) : own
    const measured = measuredCoverage(visibleAround(quantities, entity, hiddenEntities, showLosses), axis).perBucket
    if (!money) return { present: measured, covered: measured, expected: axis.expected, measured }
    const price = priceCoverage(visibleAround(own, entity, hiddenEntities, showLosses), axis)
    return { present: price.some.perBucket, covered: price.full.perBucket, expected: axis.expected, measured }
  }, [q.data, stale, qtyQ.data, own, current, axis, money, entity, hiddenEntities, showLosses])
  const model = useMemo(
    () => buildMachineDaily(rebucket(own, axis), {
      center: entity, hiddenEntities, showLosses, info, palette: CATEGORICAL[resolved], othersColor: OTHERS_COLOR[resolved],
      money, unit: money ? symbol : undefined, times: axis.times,
    }),
    [own, axis, entity, hiddenEntities, showLosses, info, resolved, money, symbol, t],
  )
  const csv = period ? apiUrl(`/entities/${entity}/series`, { from: period.from, to: period.to, granularity, format: 'csv', ...(money ? { value: 'cost' } : {}) }) : '#'
  const shown = (v: number) => (money ? fmtMoney(v, site.currency) : fmtQty(v, current?.unit ?? ''))
  const side = (s: 'prod' | 'cons') => model.totals[s]

  return (
    <>
      {present.length > 1 && (
        <div className="seg daily-tabs" role="group" aria-label={t('layers.daily.resource')}>
          {present.map((r) => (
            <button key={r.code} className={current?.code === r.code ? 'is-on' : ''} aria-pressed={current?.code === r.code} onClick={() => setPicked(r.code)}>
              {r.name}{money && !pricedCodes.has(r.code) && <span className="sk-noprice-tag">{t('sankey.noPrice.tag')}</span>}
            </button>
          ))}
        </div>
      )}
      <section className={`chart-card${stale ? ' is-stale' : ''}`} aria-busy={q.isFetching}>
        {q.isError && <div className="overlay-msg is-error"><ErrorText error={q.error} /></div>}
        {!q.isError && !q.isPending && !noPrice && model.layers.length === 0 && <div className="overlay-msg">{t('layers.empty')}</div>}
        {noPrice && (
          <div className="sk-noprice-note is-block" role="note">
            <Icon icon={TriangleAlert} size={18} />
            <p><b>{t('sankey.noPrice.title', { names: current!.name })}</b> {t('layers.noPrice.body')}</p>
          </div>
        )}
        {!noPrice && <LayersChart model={model} granularity={granularity} timezone={site.timezone} style={granularity === 'hour' ? 'area' : 'bar'} mode="balance" theme={resolved} fill={fill} />}
      </section>
      {!noPrice && model.layers.length > 0 && (
        <section className="table-card">
          <div className="table-head">
            <h2>{t('layers.totals')}</h2>
            <a className="btn" href={csv} download>{t('layers.exportCsv')}</a>
          </div>
          <table>
            <thead>
              <tr><th>{t('layers.col.layer')}</th><th>{t('layers.col.direction')}</th><th className="num">{t('layers.col.total')}</th><th className="num">{t('layers.col.share')}</th></tr>
            </thead>
            <tbody>
              {model.layers.map((l) => (
                <tr key={l.key}>
                  <td><span className="sw" style={{ background: l.color }} />{l.name}</td>
                  <td>{t(l.side === 'prod' ? 'io.output' : 'io.input')}</td>
                  <td className="num">{shown(l.total)}</td>
                  <td className="num">{side(l.side) > 0 ? fmtPercent(l.total / side(l.side)) : '—'}</td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr><td colSpan={2}>{t('layers.total.output')}</td><td className="num">{shown(model.totals.prod)}</td><td /></tr>
              <tr><td colSpan={2}>{t('layers.total.input')}</td><td className="num">{shown(model.totals.cons)}</td><td /></tr>
            </tfoot>
          </table>
        </section>
      )}
    </>
  )
}

export function MachineView({ site, entity, period, info, resources, money, granularity, onSelect }: Props) {
  const t = useT()
  const { resolved } = useTheme()
  const { hiddenEntities, showLosses } = useFilters()
  const [sub, setSub] = useState<Sub>('flow')
  const flowsQ = useEntityFlows(sub === 'flow' ? entity : null, period?.from ?? '', period?.to)
  const data = flowsQ.data

  // Ce que la période contient (mesures, prix) et, pour un relais, ce qui entre sans ressortir par une mesure.
  const hourly = { entity, from: period?.from ?? '', to: period?.to, granularity: 'hour' }
  const quantityQ = useEntitySeries({ ...hourly, value: 'quantity', enabled: period !== null })
  const costQ = useEntitySeries({ ...hourly, value: 'cost', enabled: money && period !== null })
  const { external, failed: zonesFailed } = useZoneMembership()
  const axis = useMemo(() => buildAxis(period ?? { from: '', to: '' }, 'day', site.timezone), [period, site.timezone])
  // Séries encore celles de l'ancienne sélection : ni bandeau ni écart tant que les nouvelles ne sont pas là.
  const oldData = quantityQ.isPlaceholderData
  const coverage = useMemo(() => (quantityQ.data && !oldData ? measuredCoverage(quantityQ.data.series, axis) : null), [quantityQ.data, oldData, axis])
  // Les prix se rapportent aux heures des seuls flux qui peuvent en avoir un (ressources à tarif) : rien à dire s'il n'y en a pas.
  const price = useMemo(() => {
    if (!money || !costQ.data || !quantityQ.data || costQ.isPlaceholderData || oldData || entity === null) return null
    const shown = visibleAround(costQ.data.series, entity, hiddenEntities, showLosses)
    if (shown.length === 0) return null
    const codes = new Set(shown.map((f) => f.flow_code))
    return { ...priceCoverage(shown, axis), measured: measuredCoverage(quantityQ.data.series.filter((f) => codes.has(f.flow_code)), axis) }
  }, [money, costQ.data, costQ.isPlaceholderData, quantityQ.data, oldData, entity, hiddenEntities, showLosses, axis])
  const gaps = useMemo(() => {
    const flows = quantityQ.data?.series ?? []
    if (external === null || oldData) return []
    return findRelays(flows, external)
      .filter((r) => r.entity === entity)
      .map((r) => computeGap(flows, r, axis))
      .filter((g): g is Gap => g !== null)
  }, [quantityQ.data, oldData, external, entity, axis])

  const resMap = useMemo(
    () => new Map<string, ResourceInfo>(resources.map((r) => [r.code, { code: r.code, name: r.name, unit: r.unit, color: r.color, category: r.category, icon: r.icon, valuation: r.valuation }])),
    [resources],
  )
  const model = useMemo(
    () => (data
      ? buildSankey({ rows: data.rows, center: { entity: data.entity.code, name: data.entity.name }, hiddenEntities, showLosses, info, resources: resMap, money: money ? { symbol: currencySymbol(site.currency) } : undefined })
      : null),
    [data, hiddenEntities, showLosses, info, resMap, money, site.currency],
  )

  if (entity === null) return <section className="chart-card"><div className="sk-empty">{t('sankey.noEquipment')}</div></section>

  const csv = period ? apiUrl(`/entities/${entity}/flows`, { from: period.from, to: period.to, format: 'csv' }) : '#'
  const stale = flowsQ.isPlaceholderData
  const emptyKey = model?.empty === 'noData' ? 'sankey.empty.noData' : model?.empty === 'stopped' ? 'sankey.empty.stopped' : 'sankey.empty.filtered'

  const mayHaveRelay = (quantityQ.data?.series ?? []).some((f) => f.usage === 'transit' && f.to_entity === entity)
  const periodNote = (
    <PeriodNote coverage={coverage} price={price} timezone={site.timezone}>
      {zonesFailed && mayHaveRelay && <p>{t('layers.gap.unavailable')}</p>}
      {gaps.map((g) => {
        const r = resMap.get(g.resource)
        const qty = (v: number) => fmtQty(v, r?.unit ?? '')
        const name = r?.name ?? g.resource
        const diff = g.input - g.output
        return (
          <Fragment key={g.resource}>
            {diff > 0.001 && <p><b>{t('layers.gap.entity', { resource: name, gap: qty(diff), input: qty(g.input), output: qty(g.output) })}</b></p>}
            {diff < -0.001 && <p><b>{t('layers.gap.entityNegative', { resource: name, input: qty(g.input), output: qty(g.output) })}</b></p>}
            {g.silentFrom.length > 0 && <p>{t('layers.gap.silent', { names: g.silentFrom.map((c) => info.get(c)?.name ?? c).join(', ') })}</p>}
            {g.skippedHours > 0 && <p>{t('layers.gap.skipped', { n: g.skippedHours })}</p>}
          </Fragment>
        )
      })}
    </PeriodNote>
  )

  const switcher = (
    <div className="seg" role="group" aria-label={t('layers.sub.label')}>
      <button className={sub === 'flow' ? 'is-on' : ''} aria-pressed={sub === 'flow'} onClick={() => setSub('flow')}>{t('layers.sub.flow')}</button>
      <button className={sub === 'daily' ? 'is-on' : ''} aria-pressed={sub === 'daily'} onClick={() => setSub('daily')}>{t('layers.sub.daily')}</button>
    </div>
  )
  if (sub === 'daily') {
    return (
      <>
        {switcher}
        {periodNote}
        <p className="muted layers-help">{t(granularity === 'hour' ? 'layers.daily.helpHour' : 'layers.daily.help')}{money && ` ${t('layers.moneyNote')}`}</p>
        <DailyView site={site} entity={entity} period={period} info={info} resources={resources} money={money} granularity={granularity} />
      </>
    )
  }

  return (
    <>
      {switcher}
      {periodNote}
      <p className="muted layers-help">{t('layers.help.equipment')}</p>
      <section className={`chart-card sk-card${stale ? ' is-stale' : ''}`} aria-busy={flowsQ.isFetching}>
        {model && model.empty === null && (money ? <div className="sk-scale"><span className="muted">{t('sankey.moneyNote')}</span></div> : <ScaleNote />)}
        {model && model.empty === null && model.unpriced.length > 0 && (
          <div className="sk-noprice-note" role="note">
            <Icon icon={TriangleAlert} size={16} />
            <p><b>{t('sankey.noPrice.title', { names: model.unpriced.map((r) => r.name).join(', ') })}</b> {t('sankey.noPrice.body')}</p>
          </div>
        )}
        {flowsQ.isError && <div className="sk-empty is-error"><ErrorText error={flowsQ.error} /></div>}
        {!flowsQ.isError && !model && <div className="sk-empty">{t('app.loading.title')}</div>}
        {model && model.empty !== null && <div className="sk-empty">{t(emptyKey)}</div>}
        {model && model.empty === null && (
          <>
            <div className="sk-cols" aria-hidden="true">
              <span className="sk-col-title">{t('io.input')}</span>
              <span className="sk-col-center"><NodeIcon kind="entity" size={15} /> {model.center.name}</span>
              <span className="sk-col-title">{t('io.output')}</span>
            </div>
            <MachineSankey model={model} theme={resolved} currency={site.currency} onSelect={onSelect} />
            <Legend model={model} />
          </>
        )}
      </section>
      {model && model.groups.length > 0 && <FlowTable model={model} currency={site.currency} csv={csv} onSelect={onSelect} />}
    </>
  )
}
