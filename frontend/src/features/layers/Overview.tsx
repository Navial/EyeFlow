/** Vue d'ensemble d'une ressource : combien, qui, quand. */
import { useMemo } from 'react'
import { useSiteSchedule } from '../../api/alerts'
import { useSeries, useZoneMembership } from '../../api/queries'
import type { Resource, SiteInfo } from '../../api/types'
import { useT, type TKey } from '../../i18n'
import { currencySymbol, fmtMoney, fmtNumber, fmtPercent, fmtQty, prettyUnit } from '../../lib/format'
import { fmtShare, hasEstimate } from '../../lib/provenance'
import { useFilters } from '../../state/filters'
import { useTheme } from '../../state/theme'
import { buildAxis, currentHour, measuredCoverage, priceCoverage, rebucket, type Granularity } from './buckets'
import { assignSlots, buildLayers, shownFlows, type EntityInfo } from './buildLayers'
import { LayersChart } from './LayersChart'
import { closedBuckets, closedHours, commonHours, consumers, gapFigures, onlyHours, supplyOf, type Supply } from './figures'
import { KpiCards, Ranking, Sources, type Kpi, type RankRow } from './OverviewParts'
import { CATEGORICAL, OTHERS_COLOR } from './palette'
import { PeriodNote } from './PeriodNote'
import { computeGap, findRelays, isUsable, mergeGaps, type Gap } from './unattributed'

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

  const until = currentHour()
  const axis = useMemo(() => buildAxis(period ?? { from: '', to: '' }, granularity, tz, until), [period, granularity, tz, until])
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

  // « Non mesuré » des relais.
  const relays = useMemo(
    () => (external === null || stale ? [] : findRelays(quantityQ.data?.series ?? [], external).filter((r) => !hiddenEntities.has(r.entity))),
    [quantityQ.data, external, stale, hiddenEntities],
  )
  const gaps = useMemo(
    () => relays.map((r) => computeGap(quantityQ.data?.series ?? [], r, axis)).filter((g): g is Gap => g !== null && isUsable(g)),
    [relays, quantityQ.data, axis],
  )
  // Relais dont l'arrivée n'est pas assez mesurée : leur écart n'est pas calculable, ce qui doit se voir.
  const blind = relays.filter((r) => !gaps.some((g) => g.entity === r.entity && g.resource === r.resource)).map((r) => r.entity)
  const unattributed = useMemo(() => mergeGaps(gaps, axis.times.length), [gaps, axis])
  // Avec un relais, chiffres et classement portent sur les mêmes heures pour tous.
  const hours = useMemo(() => commonHours(gaps), [gaps])
  const unmetered = useMemo(
    () => (hours ? gapFigures(gaps, hours, axis, closed, money ? { quantities: quantityQ.data?.series ?? [], costs: costQ.data?.series ?? [] } : undefined) : null),
    [gaps, hours, axis, closed, money, quantityQ.data, costQ.data],
  )

  // Teintes par rang, tirées des quantités : passer en euros ne repeint pas les équipements.
  const slots = useMemo(
    () => (quantityQ.data && !quantityQ.isPlaceholderData ? assignSlots(quantityQ.data.series, info) : undefined),
    [quantityQ.data, quantityQ.isPlaceholderData, info],
  )
  const symbol = currencySymbol(site.currency)
  const model = useMemo(
    () => buildLayers(rebucket(seriesQ.data?.series ?? [], axis), {
      mode: 'consumption', hiddenEntities, showLosses, info, palette: CATEGORICAL[resolved], othersColor: OTHERS_COLOR[resolved],
      money, unit: money ? symbol : undefined, times: axis.times, slots,
      unattributed: unmetered ? { values: unmetered.perBucket, total: unmetered.total ?? 0 } : null,
    }),
    [seriesQ.data, axis, hiddenEntities, showLosses, info, resolved, money, symbol, unmetered, slots, t],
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
  const compared = hours ? onlyHours(values, hours) : values
  const comparedQuantities = hours ? onlyHours(quantities, hours) : quantities
  const ranking = consumers(loaded ? compared : [], options)
  // En euros, les quantités disent qui est réellement sans mesure, et qui est mesuré mais sans prix.
  const metered = money ? consumers(loaded ? comparedQuantities : [], { ...options, money: false }) : ranking
  // « Sans aucune valeur » se juge sur TOUTE la période ; un équipement mesuré seulement hors des heures comparées est dit à part.
  const whole = hours ? consumers(loaded ? quantities : [], { ...options, money: false }) : metered
  const within = new Set(metered.rows.map((r) => r.entity))
  const onlyOutside = whole.rows.map((r) => r.entity).filter((e) => !within.has(e))
  // Ce que les équipements ont consommé hors des heures comparées : dit sous le classement.
  const sumOf = (rows: { total: number }[]) => rows.reduce((a, r) => a + r.total, 0)
  const outside = loaded && hours ? sumOf(consumers(values, options).rows) - sumOf(ranking.rows) : 0
  const priced = new Set(ranking.rows.map((r) => r.entity))
  const unpriced = metered.rows.map((r) => r.entity).filter((e) => !priced.has(e))
  const supply = loaded && external ? supplyOf(compared, external, options) : null
  // En euros, une seule origine doit alimenter pour que les « parts de l'apport » aient un sens : le solaire entre à 0 € alors que
  // consommateurs et non mesuré sont chiffrés au tarif du réseau.
  let oneSource = true
  if (money && supply && external) {
    const byQuantity = supplyOf(comparedQuantities, external, { ...options, money: false }).sources
    const measured = new Set(byQuantity.filter((s) => !s.silent).map((s) => s.entity))
    for (const s of supply.sources) s.unpriced = s.silent && measured.has(s.entity)
    oneSource = byQuantity.filter((s) => s.total > 0).length <= 1
  }
  // Apport limité aux heures comparées : dit sur les cartes quand cela écarte des heures mesurées.
  const restricted = hours && hours.size < coverage.hours ? t('cons.kpi.hours', { n: hours.size }) : undefined

  const nameOf = (code: string) => info.get(code)?.name ?? code
  const names = (codes: string[]) => codes.map(nameOf).join(', ')
  const fmt = (v: number) => (money ? fmtMoney(v, site.currency) : fmtQty(v, resource?.unit ?? ''))
  const colorOf = (entity: string) => {
    const slot = slots?.get(entity)
    return slot === undefined || slot === null ? OTHERS_COLOR[resolved] : CATEGORICAL[resolved][slot % CATEGORICAL[resolved].length]
  }

  const gapTotal = unmetered?.total ?? 0
  const gapClosed = unmetered?.closed ?? 0
  const measuredTotal = sumOf(ranking.rows)
  const consumed = measuredTotal + gapTotal
  const consumedClosed = ranking.rows.reduce((a, r) => a + r.closed, 0) + gapClosed
  // Parts de l'apport : en euros aussi (mêmes heures pour tous), tant qu'une seule origine alimente.
  const ofSupply = (v: number) => (supply && supply.total > 0 && oneSource && !supply.sources.some((s) => s.unpriced) ? t('cons.kpi.ofSupply', { pct: fmtPercent(v / supply.total) }) : undefined)

  const expected = hours?.size ?? axis.slot.size
  // Heures mesurées de chaque équipement ; en euros, les prix se rapportent à ces heures-là, pas à toute la période.
  const measuredHours = new Map(metered.rows.map((r) => [r.entity, r.hours]))
  const rows: RankRow[] = ranking.rows.map((r) => {
    const measured = measuredHours.get(r.entity) ?? r.hours
    const note = [
      money && r.hours < measured ? t('fiche.priceHours', { n: r.hours, total: measured }) : '',
      measured < expected ? t('fiche.measuredHours', { n: measured, total: expected }) : '',
    ].filter(Boolean).join(' · ')
    return { ...r, key: r.entity, name: nameOf(r.entity), color: colorOf(r.entity), note: note || undefined }
  })
  // La ligne « Non mesuré » est toujours là pour une ressource qui passe par un relais, même à zéro.
  if (unmetered && unattributed) {
    rows.push({
      key: 'unattributed', name: t('layers.unattributed'), sub: t('cons.noMeter'), entity: unattributed.entities[0],
      total: unmetered.total ?? 0, closed: gapClosed, estimated: money ? 1 : 0, color: OTHERS_COLOR[resolved], hatched: true, missing: unmetered.total === null,
    })
    rows.sort((a, b) => b.total - a.total)
  } else if (blind.length > 0) {
    rows.push({ key: 'unattributed', name: t('layers.unattributed'), sub: t('cons.noMeter'), entity: blind[0], total: 0, closed: 0, estimated: 0, color: OTHERS_COLOR[resolved], hatched: true, missing: true })
  }

  const kpis: Kpi[] = []
  if (supply && supply.sources.some((s) => !s.silent || s.unpriced)) {
    // Une origine sans aucun prix manquerait au montant : pas de total plutôt qu'un total faux.
    kpis.push({ key: 'supply', label: t(SUPPLY_TITLE[supply.kind]), value: supply.sources.some((s) => s.unpriced) ? '—' : fmt(supply.total), note: restricted })
  }
  kpis.push({ key: 'measured', label: t('cons.kpi.measured'), value: ranking.rows.length > 0 ? fmt(measuredTotal) : '—', note: ranking.rows.length > 0 && unmetered ? ofSupply(measuredTotal) : undefined })
  if (unmetered) {
    const known = unmetered.total !== null
    kpis.push({ key: 'gap', label: t('layers.unattributed'), value: known ? `${money ? '≈ ' : ''}${fmt(gapTotal)}` : '—', note: known ? ofSupply(gapTotal) : undefined, hatched: true })
  }
  if (!unmetered && blind.length > 0) kpis.push({ key: 'gap', label: t('layers.unattributed'), value: '—', note: t('cons.blind', { names: names(blind) }), hatched: true })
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
          unattributed.silentFrom.length > 0 && <p key="silent">{t('layers.gap.silent', { names: names(unattributed.silentFrom) })}</p>,
          unattributed.skippedHours > 0 && <p key="skipped">{t('layers.gap.skipped', { n: unattributed.skippedHours })}</p>,
          unattributed.negativeBars > 0 && <p key="negative">{t('layers.gap.negative', { n: unattributed.negativeBars })}</p>,
        ]
      : []),
  ]

  // La conclusion à tirer : une part sans compteur, et les compteurs déclarés qui n'envoient rien.
  const conclusion = unmetered?.total && consumed > 0
    ? [t(money ? 'cons.conclusion.cost' : 'cons.conclusion.quantity', { pct: fmtPercent(gapTotal / consumed) }),
       whole.silent.length > 0 ? t('cons.conclusion.silent', { names: names(whole.silent) }) : ''].filter(Boolean).join(' ')
    : undefined
  const notes = [
    hours ? t('cons.compared', { n: hours.size }) : '',
    blind.length > 0 ? t('cons.blind', { names: names(blind) }) : '',
    onlyOutside.length > 0 ? t('cons.onlyOutside', { names: names(onlyOutside) }) : '',
    outside > 0.001 ? t('cons.outside', { q: fmt(outside) }) : '',
    money && unmetered?.total ? t('cons.gapPrice') : '',
    ...rows.filter((r) => !r.hatched && hasEstimate(r.estimated)).map((r) => t('cons.estimated', { name: r.name, pct: fmtShare(r.estimated) })),
  ].filter(Boolean).join(' ')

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
            <Ranking rows={rows} silent={whole.silent.map(nameOf)} unpriced={unpriced.map(nameOf)} fmt={fmt} showClosed={schedule !== null}
              column={money ? t('fiche.col.cost') : prettyUnit(resource?.unit ?? '')} bare={(v) => (money ? fmtMoney(v, site.currency) : fmtNumber(v))}
              conclusion={conclusion} notes={notes} />
            {supply && supply.sources.length > 0 && (
              <Sources note={restricted} title={t('cons.from', { name: resource?.name ?? '' })} sources={supply.sources} total={supply.total} nameOf={nameOf} fmt={fmt} />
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
