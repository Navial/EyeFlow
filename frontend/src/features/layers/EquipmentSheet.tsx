/** Fiche d'un équipement : ses indicateurs, ses Input et Output ressource par ressource, puis une ressource dans le temps. */
import { useMemo } from 'react'
import { useSiteSchedule } from '../../api/alerts'
import { apiUrl } from '../../api/client'
import { useEntityDetail, useEntityFlows, useEntitySeries, useZoneMembership } from '../../api/queries'
import type { EntityFlowRow, Resource, SiteInfo } from '../../api/types'
import { ErrorText } from '../../components/ErrorText'
import { FlowLink } from '../../components/FlowLink'
import { Prov, ShareNote } from '../../components/Provenance'
import { useT, type TKey } from '../../i18n'
import { currencySymbol, fmtMoney, fmtNumber, fmtPercent, fmtQty, prettyUnit } from '../../lib/format'
import { hasEstimate, isMixed } from '../../lib/provenance'
import { useFilters } from '../../state/filters'
import { useRemembered } from '../../state/remember'
import { routeHref } from '../../state/route'
import { useTheme } from '../../state/theme'
import { buildAxis, currentHour, measuredCoverage, rebucket, type Granularity } from './buckets'
import type { EntityInfo, LayerModel } from './buildLayers'
import { buildMachineDaily } from './buildMachineDaily'
import { closedBuckets, closedHours } from './figures'
import { StockLevelCard } from '../refills/StockLevelChart'
import { LayersChart } from './LayersChart'
import { pickGranularity } from './Overview'
import { KpiCards, type Kpi } from './OverviewParts'
import { CATEGORICAL, OTHERS_COLOR } from './palette'
import { PeriodNote } from './PeriodNote'
import { conversionRatio, sideOf, type Group, type Line } from './sheet'
import { computeGap, findRelays, type Gap } from './unattributed'

const TIME_TITLE: Record<Granularity, TKey> = { hour: 'cons.time.hour', day: 'cons.time.day', week: 'cons.time.week', month: 'cons.time.month' }

interface Props {
  site: SiteInfo
  entity: string
  period: { from: string; to: string; days: number } | null
  info: ReadonlyMap<string, EntityInfo>
  resources: Resource[]
  /** La personne a le droit de voir les montants. */
  costsAllowed: boolean
  detail: 'day' | 'hour' | null
  onDetail: (detail: 'day' | 'hour') => void
}

interface SideProps {
  groups: Group[]
  /** Montants par flux ; null : la personne n'a pas le droit de les voir. */
  costs: Map<string, EntityFlowRow> | null
  /** Les montants ne sont pas encore là (« … ») ou n'ont pas pu être chargés (« — ») : ne pas conclure qu'il n'y a pas de prix. */
  pending: string | null
  periodHours: number
  currency: string
  resources: Map<string, Resource>
  nameOf: (entity: string) => string
  /** Nom de l'équipement de la fiche. */
  self: string
}

function Neighbour({ line, nameOf, path }: { line: Line; nameOf: (entity: string) => string; path: string }) {
  const t = useT()
  return (
    <span className="side-name">
      <a href={routeHref('consommations', { entity: line.neighbour })}>{nameOf(line.neighbour)}</a>
      {line.isLoss && <small className="loss-tag">{t('io.loss')}</small>}
      <FlowLink flow={line.flow} path={path} />
    </span>
  )
}

/** Quantité d'un flux ; sous la valeur, seulement ce qui la limite (estimée, mesurée en partie). */
function Quantity({ line, unit, periodHours }: { line: Line; unit: string; periodHours: number }) {
  const t = useT()
  if (line.total === null) return <span className="side-qty muted">{t('cons.noValue')}</span>
  return (
    <span className="side-qty">
      <b><Prov share={line.estimated}>{fmtQty(line.total, unit)}</Prov></b>
      {isMixed(line.estimated) && <ShareNote share={line.estimated} block />}
      {line.hours < periodHours && <small className="is-warn">{t('fiche.measuredHours', { n: line.hours, total: periodHours })}</small>}
    </span>
  )
}

function Cost({ line, resource, costs, pending, currency }: { line: Line; resource: Resource | undefined } & Pick<SideProps, 'costs' | 'pending' | 'currency'>) {
  const t = useT()
  if (costs === null) return null
  const text = (value: string) => <span className="side-cost muted">{value}</span>
  if (line.total === null) return text('')
  if (resource?.valuation !== 'tariff') return text(t('fiche.noTariff'))
  if (pending !== null) return text(pending)
  const row = costs.get(line.flow)
  if (!row || row.cost === null) return text(t('cons.noPrice'))
  const missing = row.uncosted_hours ?? 0
  return (
    <span className="side-cost">
      {fmtMoney(row.cost, currency)}
      {row.cost < 0 && <small>{t('fiche.revenue')}</small>}
      {missing > 0 && <small className="is-warn">{t('fiche.priceHours', { n: row.hours - missing, total: row.hours })}</small>}
    </span>
  )
}

/** Input : une ligne par ressource et par origine, en colonnes alignées. */
function Inputs({ groups, costs, pending, periodHours, currency, resources, nameOf, self }: SideProps) {
  const t = useT()
  const row = `in-row${costs === null ? ' no-cost' : ''}`
  return (
    <section className="chart-card side-card">
      <div className="card-head"><h2>{t('fiche.in.title')}</h2></div>
      {groups.length === 0 ? <p className="muted">{t('fiche.noFlow')}</p> : (
        <>
          <div className={`${row} in-columns`} aria-hidden="true">
            <span>{t('fiche.col.from')}</span><span className="side-qty">{t('fiche.col.quantity')}</span>
            {costs !== null && <span className="side-cost">{t('fiche.col.cost')}</span>}
          </div>
          <ul>
            {groups.flatMap((g) => [
              ...g.lines.map((l) => (
                <li key={l.flow} className={row}>
                  <span><b>{resources.get(g.resource)?.name ?? g.resource}</b><br /><Neighbour line={l} nameOf={nameOf} path={`${nameOf(l.neighbour)} → ${self}`} /></span>
                  <Quantity line={l} unit={g.unit} periodHours={periodHours} />
                  <Cost line={l} resource={resources.get(g.resource)} costs={costs} pending={pending} currency={currency} />
                </li>
              )),
              ...(g.lines.length > 1
                ? [(
                    <li key={`total:${g.resource}`} className={`${row} in-total`}>
                      <b>{t('fiche.total', { name: resources.get(g.resource)?.name ?? g.resource })}</b>
                      <span className="side-qty"><b>{g.total === null ? '—' : <Prov share={g.estimated}>{fmtQty(g.total, g.unit)}</Prov>}</b></span>
                    </li>
                  )]
                : []),
            ])}
          </ul>
        </>
      )}
    </section>
  )
}

/** Output : par ressource, son total puis les destinations en barres, comparées seulement entre elles. */
function Outputs({ groups, costs, pending, periodHours, currency, resources, nameOf, self, noLoss }: SideProps & {
  /** Aucune perte déclarée dans la configuration : jugé sur tous les flux, pas sur les lignes affichées (filtres). */
  noLoss: boolean
}) {
  const t = useT()
  const priced = costs !== null && groups.some((g) => resources.get(g.resource)?.valuation === 'tariff')
  return (
    <section className="chart-card side-card">
      <div className="card-head"><h2>{t('fiche.out.title')}</h2></div>
      {groups.length === 0 && <p className="muted">{t('fiche.noFlow')}</p>}
      {groups.map((g) => {
        const r = resources.get(g.resource)
        const max = Math.max(0, ...g.lines.map((l) => l.total ?? 0))
        return (
          <div key={g.resource} className="side-group">
            <div className="side-total">
              <b>{r?.name ?? g.resource}</b>
              <b>{g.total === null ? '—' : <Prov share={g.estimated}>{fmtQty(g.total, g.unit)}</Prov>}</b>
            </div>
            <ul>
              {g.lines.map((l) => (
                <li key={l.flow} className={`out-row${priced ? ' has-cost' : ''}`}>
                  <Neighbour line={l} nameOf={nameOf} path={`${self} → ${nameOf(l.neighbour)}`} />
                  <span className="side-track" aria-hidden="true">
                    <i style={{ width: `${max > 0 && l.total !== null ? Math.max(0, l.total / max) * 100 : 0}%`, background: r?.color }} />
                  </span>
                  <Quantity line={l} unit={g.unit} periodHours={periodHours} />
                  <span className="side-share muted">{l.total !== null && g.total !== null && g.total > 0 ? fmtPercent(l.total / g.total) : ''}</span>
                  {priced && <Cost line={l} resource={r} costs={costs} pending={pending} currency={currency} />}
                </li>
              ))}
            </ul>
          </div>
        )
      })}
      {groups.length > 0 && <p className="muted gap-help">{t('fiche.bars')}{noLoss && ` ${t('fiche.noLoss')}`}</p>}
    </section>
  )
}

export function EquipmentSheet({ site, entity, period, info, resources, costsAllowed, detail, onDetail }: Props) {
  const t = useT()
  const { resolved } = useTheme()
  const { hiddenEntities, showLosses } = useFilters()
  const tz = site.timezone
  const [picked, setPicked] = useRemembered<string | null>(`fiche.resource.${entity}`, null)
  const canDetail = (period?.days ?? 7) <= 100
  const granularity = pickGranularity(period?.days ?? 7, detail)

  const seriesQ = useEntitySeries({ entity, from: period?.from ?? '', to: period?.to, granularity: 'hour', enabled: period !== null })
  const costQ = useEntityFlows(costsAllowed && period !== null ? entity : null, period?.from ?? '', period?.to)
  const detailQ = useEntityDetail(entity)
  const scheduleQ = useSiteSchedule()
  const { external, failed: zonesFailed } = useZoneMembership()
  // Séries encore celles de la sélection précédente (autre équipement ou autre période) : on n'en affiche aucun chiffre.
  const loaded = seriesQ.data !== undefined && !seriesQ.isPlaceholderData
  const flows = useMemo(() => (loaded ? seriesQ.data!.series : []), [loaded, seriesQ.data])

  const until = currentHour()
  const axis = useMemo(() => buildAxis(period ?? { from: '', to: '' }, granularity, tz, until), [period, granularity, tz, until])
  const schedule = scheduleQ.data?.declared ? scheduleQ.data : null
  const closed = useMemo(() => (schedule ? closedHours(schedule, axis, tz) : new Set<number>()), [schedule, axis, tz])
  const coverage = useMemo(() => measuredCoverage(flows, axis), [flows, axis])

  const byCode = useMemo(() => new Map(resources.map((r) => [r.code, r])), [resources])
  const order = useMemo(() => resources.map((r) => r.code), [resources])
  const options = { axis, closed, hiddenEntities, showLosses }
  const inputs = sideOf(flows, entity, 'in', order, options)
  const outputs = sideOf(flows, entity, 'out', order, options)
  const costs = useMemo(() => {
    if (!costsAllowed) return null
    return new Map((costQ.data?.rows ?? []).map((r) => [r.flow_code, r]))
  }, [costsAllowed, costQ.data])
  const costReady = costQ.data !== undefined && !costQ.isPlaceholderData && costQ.data.entity.code === entity
  const pending = costReady ? null : costQ.isError ? '—' : '…'

  const nameOf = (code: string) => info.get(code)?.name ?? code
  const resourceName = (code: string) => byCode.get(code)?.name ?? code
  const unitOf = (code: string) => byCode.get(code)?.unit ?? ''
  const touching = (side: 'in' | 'out', losses: boolean) => [...new Set(flows.filter((f) => (side === 'in' ? f.to_entity : f.from_entity) === entity && f.is_loss === losses).map((f) => resourceName(f.resource)))]
  const list = (names: string[]) => (names.length > 0 ? names.join(', ') : '—')

  // ----------------------------------------------------------------------- indicateurs
  const kpis: Kpi[] = []
  for (const c of detailQ.data?.conversions ?? []) {
    const ratio = conversionRatio(flows, entity, c.input_resource, c.output_resource, axis)
    if (!ratio) continue
    const per = `${prettyUnit(unitOf(c.output_resource))} / ${prettyUnit(unitOf(c.input_resource))}`
    const parts = [
      ratio.value === null
        ? t('fiche.ratio.missing')
        : t('fiche.ratio.detail', { out: fmtQty(ratio.output, unitOf(c.output_resource)), in: fmtQty(ratio.input, unitOf(c.input_resource)), n: ratio.hours }),
      c.nominal_ratio !== null ? t('fiche.ratio.nominal', { value: `${fmtNumber(c.nominal_ratio)} ${per}` }) : '',
    ]
    kpis.push({
      key: `ratio:${c.input_resource}:${c.output_resource}`,
      label: t('fiche.ratio.title', { output: resourceName(c.output_resource), input: resourceName(c.input_resource) }),
      value: ratio.value === null ? '—' : <Prov share={ratio.estimated}>{`${fmtNumber(ratio.value)} ${per}`}</Prov>,
      note: parts.filter(Boolean).join(' · '),
    })
  }
  // Usine fermée : la première ressource d'énergie (ordre de la configuration) que l'équipement consomme.
  const energy = inputs.find((g) => byCode.get(g.resource)?.category === 'energy' && g.total !== null && g.total > 0
    && flows.some((f) => f.to_entity === entity && f.resource === g.resource && f.usage === 'consumption'))
  if (schedule && energy && energy.total !== null) {
    kpis.push({
      key: 'closed',
      label: t('fiche.closed.title', { name: resourceName(energy.resource) }),
      value: `${fmtPercent(energy.closed / energy.total)} · ${fmtQty(energy.closed, energy.unit)}`,
      note: t('fiche.closed.note', { total: fmtQty(energy.total, energy.unit) }),
    })
  }
  const priceable = inputs.filter((g) => byCode.get(g.resource)?.valuation === 'tariff')
  if (costs !== null && priceable.length > 0) {
    const rows = priceable.flatMap((g) => g.lines.map((l) => ({ g, row: costs.get(l.flow) })))
    const known = rows.filter((x) => x.row && x.row.cost !== null)
    const partial = [...new Set(rows.filter((x) => x.row && (x.row.cost === null || (x.row.uncosted_hours ?? 0) > 0)).map((x) => resourceName(x.g.resource)))]
    kpis.push({
      key: 'cost',
      label: t('fiche.cost.title'),
      value: pending ?? (known.length > 0 ? fmtMoney(known.reduce((a, x) => a + x.row!.cost!, 0), site.currency) : '—'),
      note: pending !== null ? undefined
        : partial.length > 0 ? t(known.length > 0 ? 'fiche.cost.partial' : 'fiche.cost.none', { names: partial.join(', ') })
          : known.length > 0 ? t('fiche.cost.complete') : undefined,
    })
  }

  // ----------------------------------------------------------------------- relais et stock
  const gaps = external ? findRelays(flows, external).filter((r) => r.entity === entity).map((r) => computeGap(flows, r, axis)).filter((g): g is Gap => g !== null) : []
  const isStock = flows.some((f) => f.to_entity === entity && f.usage === 'storage')
  const mayBeRelay = flows.some((f) => f.usage === 'transit' && f.to_entity === entity)

  // ----------------------------------------------------------------------- une ressource dans le temps
  const present = [...new Set([...inputs, ...outputs].map((g) => g.resource))].sort((a, b) => order.indexOf(a) - order.indexOf(b))
  const current = picked !== null && present.includes(picked) ? picked : present[0] ?? null
  const own = useMemo(() => flows.filter((f) => f.resource === current), [flows, current])
  const sides = { in: inputs.some((g) => g.resource === current), out: outputs.some((g) => g.resource === current) }
  const both = sides.in && sides.out
  const model: LayerModel = useMemo(() => {
    const m = buildMachineDaily(rebucket(own, axis), {
      center: entity, hiddenEntities, showLosses, info, palette: CATEGORICAL[resolved], othersColor: OTHERS_COLOR[resolved], times: axis.times,
    })
    // D'un seul côté, on dessine vers le haut ; des deux côtés, Output au-dessus de zéro et Input en dessous.
    return both ? m : { ...m, layers: m.layers.map((l) => ({ ...l, values: l.values.map((v) => (v === 0 ? 0 : Math.abs(v))) })) }
  }, [own, axis, entity, hiddenEntities, showLosses, info, resolved, both, t])
  const fill = useMemo(() => {
    if (!loaded) return undefined
    // La couverture porte sur les flux dessinés : un voisin décoché ou des pertes masquées ne comptent pas.
    const drawn = own.filter((f) => (showLosses || !f.is_loss) && !hiddenEntities.has(f.to_entity === entity ? f.from_entity : f.to_entity))
    const measured = measuredCoverage(drawn, axis).perBucket
    return { present: measured, covered: measured, expected: axis.expected, measured, closed: closedBuckets(axis, closed) }
  }, [loaded, own, axis, closed, showLosses, hiddenEntities, entity])

  const csv = period ? apiUrl(`/entities/${entity}/flows`, { from: period.from, to: period.to, format: 'csv' }) : null

  return (
    <>
      <div className="sheet-head">
        <div>
          <h2>{nameOf(entity)}</h2>
          {loaded && (
            <p className="muted">
              {t('fiche.flows', { in: list(touching('in', false)), out: list(touching('out', false)) })}
              {touching('out', true).length > 0 && ` · ${t('fiche.losses', { names: touching('out', true).join(', ') })}`}
            </p>
          )}
        </div>
        <div className="sheet-actions">
          <a className="btn" href={routeHref('usine', { entity })}>{t('fiche.plan')}</a>
          {csv && <a className="btn" href={csv} download>{t('layers.exportCsv')}</a>}
        </div>
      </div>

      {seriesQ.isError && <div className="period-note" role="alert"><ErrorText error={seriesQ.error} /></div>}
      {costQ.isError && costsAllowed && <div className="period-note" role="alert"><ErrorText error={costQ.error} /></div>}
      {detailQ.isError && <div className="period-note" role="alert"><ErrorText error={detailQ.error} /></div>}
      {!loaded && !seriesQ.isError && period !== null && <p className="muted">{t('app.loading.title')}</p>}
      {period === null && <p className="chart-card cons-empty">{t('fiche.empty')}</p>}

      {loaded && (
        <>
          <PeriodNote coverage={coverage} timezone={tz}>
            {zonesFailed && mayBeRelay && <p>{t('layers.gap.unavailable')}</p>}
            {gaps.map((g) => (g.skippedHours > 0 ? <p key={`s${g.resource}`}>{t('layers.gap.skipped', { n: g.skippedHours })}</p> : null))}
            {gaps.map((g) => (g.silentFrom.length > 0 ? <p key={`q${g.resource}`}>{t('layers.gap.silent', { names: g.silentFrom.map(nameOf).join(', ') })}</p> : null))}
          </PeriodNote>
          {coverage.hours === 0 && <p className="chart-card cons-empty">{t('fiche.empty')}</p>}

          {kpis.length > 0 && <KpiCards items={kpis} />}

          {gaps.map((g) => {
            const q = (v: number) => fmtQty(v, unitOf(g.resource))
            const diff = g.input - g.output
            return (
              <section key={g.resource} className="chart-card relay-card">
                <div className="card-head"><h2>{t('fiche.relay.title', { resource: resourceName(g.resource) })}</h2></div>
                {diff >= -0.001
                  ? <p className="relay-line">{t('fiche.relay.line', { input: q(g.input), output: q(g.output), gap: q(Math.max(0, diff)), pct: g.input > 0 ? fmtPercent(Math.max(0, diff) / g.input) : '—' })}</p>
                  : <p className="relay-line">{t('layers.gap.entityNegative', { resource: resourceName(g.resource), input: q(g.input), output: q(g.output) })}</p>}
                <p className="muted">{t('layers.gap.help', { names: nameOf(entity) })}</p>
              </section>
            )
          })}
          {isStock && <p className="muted">{t('fiche.stock')}</p>}
          {isStock && period !== null && (
            <StockLevelCard entity={entity} period={period} timezone={tz} theme={resolved} unit={(r) => byCode.get(r)?.unit ?? ''} />
          )}

          <div className="sheet-sides">
            <Inputs groups={inputs} costs={costs} pending={pending} periodHours={axis.slot.size} currency={site.currency} resources={byCode} nameOf={nameOf} self={nameOf(entity)} />
            <Outputs groups={outputs} costs={costs} pending={pending} periodHours={axis.slot.size} currency={site.currency} resources={byCode} nameOf={nameOf} self={nameOf(entity)} noLoss={!flows.some((f) => f.from_entity === entity && f.is_loss)} />
          </div>

          {current !== null && (
            <section className="chart-card">
              <div className="card-head">
                <h2>{t(TIME_TITLE[granularity])} · {prettyUnit(unitOf(current))}</h2>
                <div className="sheet-actions">
                  <div className="seg" role="group" aria-label={t('layers.daily.resource')}>
                    {present.map((code) => (
                      <button key={code} className={current === code ? 'is-on' : ''} aria-pressed={current === code} onClick={() => setPicked(code)}>{resourceName(code)}</button>
                    ))}
                  </div>
                  {canDetail && (
                    <div className="seg" role="group" aria-label={t('layers.detail.label')}>
                      {(['day', 'hour'] as const).map((d) => (
                        <button key={d} className={granularity === d ? 'is-on' : ''} aria-pressed={granularity === d} onClick={() => onDetail(d)}>
                          {t(d === 'day' ? 'layers.detail.day' : 'layers.detail.hour')}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              </div>
              <LayersChart model={model} granularity={granularity} timezone={tz} style={granularity === 'hour' ? 'area' : 'bar'} mode={both ? 'balance' : 'consumption'} theme={resolved} fill={fill} />
            </section>
          )}
        </>
      )}
      {[...inputs, ...outputs].some((g) => g.lines.some((l) => hasEstimate(l.estimated))) && (
        <p className="muted gap-help"><span className="prov-approx" aria-hidden="true">≈</span> {t('prov.legend.approx')}</p>
      )}
      {costs !== null && <p className="muted gap-help">{t('fiche.costNote', { symbol: currencySymbol(site.currency) })}</p>}
    </>
  )
}
