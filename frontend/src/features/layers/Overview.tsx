/** Vue d'ensemble d'une ressource : combien, qui, quand. */
import { useMemo } from 'react'
import { useSiteSchedule } from '../../api/alerts'
import { useSeries, useZoneMembership } from '../../api/queries'
import type { Resource, SiteInfo } from '../../api/types'
import { useT, type TKey } from '../../i18n'
import { currencySymbol, fmtMoney, fmtPercent, fmtQty } from '../../lib/format'
import { useFilters } from '../../state/filters'
import { useTheme } from '../../state/theme'
import { buildAxis, measuredCoverage, priceCoverage, rebucket, type Granularity } from './buckets'
import { assignSlots, buildLayers, shownFlows, type EntityInfo } from './buildLayers'
import { LayersChart } from './LayersChart'
import { closedBuckets, closedHours, consumers, openClosedAxis, supplyOf, type Supply } from './figures'
import { KpiCards, Ranking, Sources, type Kpi, type RankRow } from './OverviewParts'
import { CATEGORICAL, OTHERS_COLOR } from './palette'
import { PeriodNote } from './PeriodNote'
import { computeGap, findRelays, mergeGaps, type Gap } from './unattributed'

/** Au-delà, le détail jour / heure n'est plus proposé : le pas devient la semaine ou le mois. */
const DETAIL_MAX_DAYS = 100

const TIME_TITLE: Record<Granularity, TKey> = { hour: 'cons.time.hour', day: 'cons.time.day', week: 'cons.time.week', month: 'cons.time.month' }
const SUPPLY_TITLE: Record<Supply['kind'], TKey> = { entered: 'cons.kpi.entered', stock: 'cons.kpi.stock', produced: 'cons.kpi.produced' }

export function autoGranularity(days: number): Granularity {
  if (days <= 3) return 'hour'
  if (days <= 100) return 'day'
  if (days <= 400) return 'week'
  return 'month'
}

interface Props {
  site: SiteInfo
  resource: Resource | undefined
  period: { from: string; to: string; days: number } | null
  info: ReadonlyMap<string, EntityInfo>
  money: boolean
  /** Choix jour / heure (null : pas automatique), tenu par l'écran pour que l'export CSV le suive. */
  detail: 'day' | 'hour' | null
  onDetail: (detail: 'day' | 'hour') => void
}

/** Pas affiché : automatique, sauf le choix jour / heure tant que la période le permet. */
export function pickGranularity(days: number, detail: 'day' | 'hour' | null): Granularity {
  return (days <= DETAIL_MAX_DAYS ? detail : null) ?? autoGranularity(days)
}

export function Overview({ site, resource, period, info, money, detail, onDetail }: Props) {
  const t = useT()
  const { hiddenEntities, showLosses, setHiddenEntities, setShowLosses } = useFilters()
  const { resolved } = useTheme()
  const tz = site.timezone
  const canDetail = (period?.days ?? 7) <= DETAIL_MAX_DAYS
  const granularity = pickGranularity(period?.days ?? 7, detail)

  // Les séries sont toujours demandées heure par heure : c'est ce qui permet de dire quelles barres sont complètes (`buckets.ts`).
  const hourly = { resource: resource?.code ?? '', from: period?.from ?? '', to: period?.to, granularity: 'hour' }
  const ready = period !== null && resource !== undefined
  const quantityQ = useSeries({ ...hourly, value: 'quantity', enabled: ready })
  const costQ = useSeries({ ...hourly, value: 'cost', enabled: ready && money })
  const seriesQ = money ? costQ : quantityQ
  const { external, failed: zonesFailed } = useZoneMembership()
  const scheduleQ = useSiteSchedule()
  // Pendant un changement de ressource ou de période, les séries affichées sont encore les anciennes : on n'en tire ni bandeau ni chiffres.
  const stale = quantityQ.isPlaceholderData || (money && costQ.isPlaceholderData)
  const failure = quantityQ.error ?? (money ? costQ.error : null)
  const loaded = seriesQ.data !== undefined && quantityQ.data !== undefined && !stale
  const quantities = quantityQ.data?.series ?? []
  const values = seriesQ.data?.series ?? []

  const axis = useMemo(() => buildAxis(period ?? { from: '', to: '' }, granularity, tz), [period, granularity, tz])
  const schedule = scheduleQ.data?.declared ? scheduleQ.data : null
  const closed = useMemo(() => (schedule ? closedHours(schedule, axis, tz) : new Set<number>()), [schedule, axis, tz])
  const coverage = useMemo(() => measuredCoverage(quantityQ.data?.series ?? [], axis), [quantityQ.data, axis])
  // En euros : seuls les flux affichés comptent, rapportés à leurs propres heures mesurées.
  const price = useMemo(() => {
    if (!money || !costQ.data) return null
    const shown = shownFlows(costQ.data.series, { mode: 'consumption', hiddenEntities, showLosses, info })
    const codes = new Set(shown.map((f) => f.flow_code))
    return { ...priceCoverage(shown, axis), measured: measuredCoverage((quantityQ.data?.series ?? []).filter((f) => codes.has(f.flow_code)), axis) }
  }, [money, costQ.data, quantityQ.data, axis, hiddenEntities, showLosses, info])

  // Écart des relais : par barre (graphique) et en deux parts, ouverte et fermée (chiffres).
  const gap = useMemo(() => {
    const flows = quantityQ.data?.series ?? []
    if (external === null || stale) return null
    const relays = findRelays(flows, external).filter((r) => !hiddenEntities.has(r.entity))
    const on = (a: typeof axis) => mergeGaps(relays.map((r) => computeGap(flows, r, a)).filter((g): g is Gap => g !== null), a.times.length)
    const bars = on(axis)
    return bars ? { bars, closed: on(openClosedAxis(axis, closed))?.values[1] ?? 0 } : null
  }, [quantityQ.data, external, stale, hiddenEntities, axis, closed])
  const unattributed = gap?.bars ?? null

  // Teintes par rang, tirées des quantités : passer en euros ne repeint pas les équipements.
  const slots = useMemo(
    () => (quantityQ.data && !quantityQ.isPlaceholderData ? assignSlots(quantityQ.data.series, info) : undefined),
    [quantityQ.data, quantityQ.isPlaceholderData, info],
  )
  const symbol = currencySymbol(site.currency)
  const model = useMemo(
    () => buildLayers(rebucket(seriesQ.data?.series ?? [], axis), {
      mode: 'consumption', hiddenEntities, showLosses, info, palette: CATEGORICAL[resolved], othersColor: OTHERS_COLOR[resolved],
      money, unit: money ? symbol : undefined, times: axis.times, unattributed, slots,
    }),
    [seriesQ.data, axis, hiddenEntities, showLosses, info, resolved, money, symbol, unattributed, slots, t],
  )
  const fill = useMemo(() => {
    if (!loaded) return undefined
    const measured = coverage.perBucket
    const shut = closedBuckets(axis, closed)
    return price
      ? { present: price.some.perBucket, covered: price.full.perBucket, expected: axis.expected, measured, closed: shut }
      : { present: measured, covered: measured, expected: axis.expected, measured, closed: shut }
  }, [loaded, price, coverage, axis, closed])

  const options = { hiddenEntities, showLosses, info, axis, closed, money }
  const ranking = consumers(loaded ? values : [], options)
  // En euros, les quantités disent qui est réellement sans mesure, et qui est mesuré mais sans prix.
  const metered = money ? consumers(loaded ? quantities : [], { ...options, money: false }) : ranking
  const priced = new Set(ranking.rows.map((r) => r.entity))
  const unpriced = metered.rows.map((r) => r.entity).filter((e) => !priced.has(e))
  const supply = loaded && external ? supplyOf(values, external, options) : null
  if (money && supply && external) {
    const measured = new Set(supplyOf(quantities, external, { ...options, money: false }).sources.filter((s) => !s.silent).map((s) => s.entity))
    for (const s of supply.sources) s.unpriced = s.silent && measured.has(s.entity)
  }

  const nameOf = (code: string) => info.get(code)?.name ?? code
  const names = (codes: string[]) => codes.map(nameOf).join(', ')
  const fmt = (v: number) => (money ? fmtMoney(v, site.currency) : fmtQty(v, resource?.unit ?? ''))
  const colorOf = (entity: string) => {
    const slot = slots?.get(entity)
    return slot === undefined || slot === null ? OTHERS_COLOR[resolved] : CATEGORICAL[resolved][slot % CATEGORICAL[resolved].length]
  }

  // Un écart n'a pas de tarif : il ne figure qu'en quantités.
  const gapTotal = !money && unattributed ? unattributed.total : 0
  const gapClosed = !money && gap ? Math.min(gap.closed, gapTotal) : 0
  const measuredTotal = ranking.rows.reduce((a, r) => a + r.total, 0)
  const consumed = measuredTotal + gapTotal
  const consumedClosed = ranking.rows.reduce((a, r) => a + r.closed, 0) + gapClosed
  // Parts de l'apport : en quantités seulement (en euros le solaire entre à 0 €, une sortie peut dépasser l'apport).
  const ofSupply = (v: number) => (supply && supply.total > 0 ? t('cons.kpi.ofSupply', { pct: fmtPercent(v / supply.total) }) : undefined)

  const rows: RankRow[] = ranking.rows.map((r) => ({ ...r, key: r.entity, name: nameOf(r.entity), color: colorOf(r.entity) }))
  if (gapTotal > 0 && unattributed) {
    rows.push({ key: 'unattributed', name: t('layers.unattributed'), entity: unattributed.entities[0], total: gapTotal, closed: gapClosed, estimated: 0, color: OTHERS_COLOR[resolved], hatched: true })
    rows.sort((a, b) => b.total - a.total)
  }

  const kpis: Kpi[] = []
  if (supply && supply.sources.some((s) => !s.silent || s.unpriced)) {
    // Une origine sans aucun prix manquerait au montant : pas de total plutôt qu'un total faux.
    kpis.push({ key: 'supply', label: t(SUPPLY_TITLE[supply.kind]), value: supply.sources.some((s) => s.unpriced) ? '—' : fmt(supply.total) })
  }
  kpis.push({ key: 'measured', label: t('cons.kpi.measured'), value: ranking.rows.length > 0 ? fmt(measuredTotal) : '—', note: ranking.rows.length > 0 && !money && unattributed ? ofSupply(measuredTotal) : undefined })
  if (!money && unattributed) {
    kpis.push({ key: 'gap', label: t('layers.unattributed'), value: fmt(gapTotal), note: ofSupply(gapTotal), hatched: true })
  }
  if (schedule) {
    kpis.push({
      key: 'closed', label: t('cons.kpi.closed'), value: ranking.rows.length > 0 ? fmt(consumedClosed) : '—',
      note: ranking.rows.length > 0 && consumed > 0 ? t('cons.kpi.closedNote', { pct: fmtPercent(consumedClosed / consumed) }) : undefined,
    })
  }

  const mayHaveRelay = quantities.some((f) => f.usage === 'transit')
  const gapNotes = [
    zonesFailed && mayHaveRelay && <p key="unavailable">{t('layers.gap.unavailable')}</p>,
    ...(unattributed
      ? [
          money && unattributed.total > 0 && <p key="money">{t('layers.gap.money', { q: fmtQty(unattributed.total, resource?.unit ?? '') })}</p>,
          unattributed.silentFrom.length > 0 && <p key="silent">{t('layers.gap.silent', { names: names(unattributed.silentFrom) })}</p>,
          unattributed.skippedHours > 0 && <p key="skipped">{t('layers.gap.skipped', { n: unattributed.skippedHours })}</p>,
          !money && unattributed.negativeBars > 0 && <p key="negative">{t('layers.gap.negative', { n: unattributed.negativeBars })}</p>,
        ]
      : []),
  ]

  // Rien à montrer : dire pourquoi, et comment en sortir quand c'est un filtre. Le vide se juge sur les MESURES : un zéro mesuré
  // ou une consommation sans prix ne sont pas une absence de valeur.
  const everyUser = shownFlows(quantities, { mode: 'consumption', hiddenEntities: new Set(), showLosses: true, info })
  const users = everyUser.filter((f) => showLosses || !f.is_loss)
  const visible = users.filter((f) => !hiddenEntities.has(f.to_entity))
  const hasValue = visible.some((f) => f.points.some((p) => p.v !== null)) || (unattributed?.total ?? 0) > 0
  const empty = !failure && (period === null || (loaded && !hasValue))
  const allHidden = users.length > 0 && visible.length === 0
  const onlyLosses = users.length === 0 && everyUser.length > 0
  const emptyKey: TKey = allHidden ? 'cons.empty.hidden' : onlyLosses ? 'cons.empty.losses'
    : everyUser.length === 0 && quantities.length > 0 ? 'cons.empty.noConsumer' : 'cons.empty.noData'

  return (
    <>
      {loaded && <PeriodNote coverage={coverage} price={price} timezone={tz}>{gapNotes}</PeriodNote>}
      {failure && <p className="period-note" role="alert">{(failure as Error).message}</p>}
      {empty && (
        <div className="chart-card cons-empty">
          <p>{t(emptyKey)}</p>
          {allHidden && <button type="button" className="btn" onClick={() => setHiddenEntities(new Set())}>{t('cons.empty.showAll')}</button>}
          {onlyLosses && <button type="button" className="btn" onClick={() => setShowLosses(true)}>{t('cons.empty.showLosses')}</button>}
        </div>
      )}

      {loaded && !empty && (
        <>
          <KpiCards items={kpis} />
          <div className={`cons-split${stale ? ' is-stale' : ''}`}>
            <Ranking rows={rows} silent={metered.silent.map(nameOf)} unpriced={unpriced.map(nameOf)} fmt={fmt} showClosed={schedule !== null} />
            {supply && supply.sources.length > 0 && (
              <Sources title={t('cons.from', { name: resource?.name ?? '' })} sources={supply.sources} total={supply.total} nameOf={nameOf} fmt={fmt} />
            )}
          </div>
        </>
      )}

      {!empty && !failure && (
        <section className={`chart-card${stale ? ' is-stale' : ''}`} aria-busy={seriesQ.isFetching}>
          <div className="card-head">
            <h2>{t(TIME_TITLE[granularity])}</h2>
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
          <LayersChart model={model} granularity={granularity} timezone={tz} style={granularity === 'hour' ? 'area' : 'bar'} mode="consumption" theme={resolved} fill={fill} />
          <p className="muted gap-help">
            {schedule && `${t('cons.legend.closed')} `}
            {model.layers.some((l) => l.unattributed) && unattributed && t('layers.gap.help', { names: names(unattributed.entities) })}
            {money && ` ${t('layers.moneyNote')}`}
          </p>
        </section>
      )}
    </>
  )
}
