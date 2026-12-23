import { Archive, ChevronDown, ChevronUp, CircleCheck, CircleDashed, CircleX, Clock, Gauge, Calculator, PenLine, Pencil, Plus, Star, Trash2, TriangleAlert, type LucideIcon } from 'lucide-react'
import { useMemo, useState } from 'react'
import { useSite } from '../../api/queries'
import { useFlowSources, useFlowSourcesSeries, useReorderSources, useRetireSource } from '../../api/sources'
import type { FlowSource, FlowSourcesResponse, SourceKind, SourceState } from '../../api/types'
import { useAuth } from '../../auth/AuthContext'
import { canEditConfig } from '../../auth/model'
import { Collapsible } from '../../components/Collapsible'
import { ErrorText } from '../../components/ErrorText'
import { Icon } from '../../components/Icon'
import { useT, type TKey } from '../../i18n'
import { getLocale } from '../../i18n/core'
import { fmtPercent, prettyUnit } from '../../lib/format'
import { useTheme } from '../../state/theme'
import { fmtInstant } from '../admin/model'
import { CATEGORICAL } from '../layers/palette'
import { ConfirmDialog, ServerError } from './ConfirmDialog'
import { DaysPanel } from './DaysPanel'
import { ReadingsPanel } from './ReadingsPanel'
import { KIND_KEY, METHOD_KEY, SourceDialog } from './SourceDialog'
import { SourceStarter } from './SourceStarter'
import { SourcesChart } from './SourcesChart'
import {
  PERIOD_DAYS, STATE_TONE, buildComparison, canEditDays, defaultPeriod, fmtGap, fmtGapAbs, isDayEntry, isLastActive, movableCodes, moveCode, openDrifts, openFallbacks,
  referenceShare, shareParts, sortSources, sourceLabel, stateHintKey, stateLabelKey,
} from './model'
import './sources.css'

const KIND_ICON: Record<SourceKind, LucideIcon> = { sensor: Gauge, estimate: Calculator, manual: PenLine }
const STATE_ICON: Record<SourceState, LucideIcon> = { ok: CircleCheck, silent: TriangleAlert, never: CircleDashed, planned: Clock, faulty: CircleX, retired: Archive }
const SHARE_KEY: Record<SourceKind, TKey> = { sensor: 'sources.shares.sensor', estimate: 'sources.shares.estimate', manual: 'sources.shares.manual' }
const ALERT_KIND_KEY: Record<SourceKind, TKey> = { sensor: 'sources.alert.kind.sensor', estimate: 'sources.alert.kind.estimate', manual: 'sources.alert.kind.manual' }

type DialogState = { source: FlowSource | null; kind?: SourceKind } | null

/**
 * Section « Sources » du détail d'un flux : d'où vient la valeur affichée (capteurs, estimations, relevés manuels), dans quel ordre de priorité,
 * et ce qui se passe quand un capteur se tait. Visible par tous ; ajouter, modifier, ordonner, retirer : permission `config.edit`.
 * Un flux sans source n'affiche qu'une phrase (ses valeurs sont enregistrées directement, comme avant).
 */
export function SourcesSection({ flow, embedded = false }: { flow: string; /** Dans la page « Flux » : pas de rubrique repliable, et un flux sans source propose directement les trois types (ajout guidé). */ embedded?: boolean }) {
  const t = useT()
  const site = useSite().data
  const timezone = site?.timezone ?? ''
  const editable = canEditConfig(useAuth().state)
  const period = defaultPeriod(Date.now(), timezone || 'UTC')
  const q = useFlowSources(flow, period, timezone !== '')
  const reorder = useReorderSources(flow)
  const retire = useRetireSource()
  const [dialog, setDialog] = useState<DialogState>(null)
  const [retiring, setRetiring] = useState<FlowSource | null>(null)
  const [readingsOf, setReadingsOf] = useState<string | null>(null)

  const data = q.data
  const sources = useMemo(() => (data ? sortSources(data.sources) : []), [data])
  const alerts = useMemo(() => (data ? openFallbacks(data.events, sources) : []), [data, sources])
  const drifts = useMemo(() => (data ? openDrifts(data.events, sources) : []), [data, sources])
  const movable = useMemo(() => movableCodes(sources), [sources])
  // Une source retirée n'est plus montrée (ni fiche, ni courbe) ; ses valeurs restent en base.
  const live = useMemo(() => sources.filter((s) => s.status !== 'retired'), [sources])
  const { resolved } = useTheme()
  // Une couleur par source, la même sur sa fiche et sur sa courbe.
  const colors = useMemo(() => new Map(live.map((s, i) => [s.code, CATEGORICAL[resolved][i % CATEGORICAL[resolved].length]])), [live, resolved])

  if (!data && !q.isError) return null
  const unit = data?.flow.unit ?? ''
  const openAdd = () => { setDialog({ source: null }) }

  const move = (code: string, dir: -1 | 1) => {
    const next = moveCode(movable, code, dir)
    if (next) reorder.mutate(next)
  }

  const addButton = editable ? (
    <button type="button" className="btn btn-sm" onClick={openAdd}><Icon icon={Plus} size={14} />{t('sources.add')}</button>
  ) : null

  const summary = data ? (
    <>
      {sources.length > 0 ? t('sources.count', { n: live.length }) : t('sources.summaryNone')}
      {alerts.length > 0 && <span className="src-sum-warn"><Icon icon={TriangleAlert} size={14} />{t('sources.alert.short')}</span>}
      {drifts.length > 0 && <span className="src-sum-warn"><Icon icon={TriangleAlert} size={14} />{t('sources.alert.driftShort')}</span>}
    </>
  ) : undefined

  const body = (
    <>
      {q.isError && !data && <p className="form-error" role="alert"><ErrorText error={q.error} /></p>}

      {data && sources.length === 0 && (embedded && editable ? (
        <div className="src-empty">
          <p>{t('sources.starter.intro')}</p>
          <SourceStarter onPick={(kind) => setDialog({ source: null, kind })} />
        </div>
      ) : (
        <div className="src-empty">
          <p className="muted">{t('sources.none')}</p>
          {addButton}
        </div>
      ))}

      {data && sources.length > 0 && (
        <>
          {drifts.map((a) => (
            <div key={a.id} className="src-alert" role="status">
              <Icon icon={TriangleAlert} size={18} className="src-alert-ico" />
              <p>
                {a.gapPct !== null
                  ? t('sources.alert.drift', { gap: fmtGapAbs(a.gapPct) ?? '', a: a.sourceName, b: a.againstName, since: fmtInstant(a.since, timezone) })
                  : t('sources.alert.driftNoGap', { a: a.sourceName, b: a.againstName, since: fmtInstant(a.since, timezone) })}
                {a.tolerancePct !== null && <> {t('sources.alert.driftTol', { tol: `${a.tolerancePct} %` })}</>}
              </p>
            </div>
          ))}
          {alerts.map((a) => (
            <div key={a.id} className="src-alert" role="status">
              <Icon icon={TriangleAlert} size={18} className="src-alert-ico" />
              <p>
                {a.toName
                  ? t('sources.alert.fallback', { kind: a.sourceKind ? t(ALERT_KIND_KEY[a.sourceKind]) : t('sources.alert.kind.source'), name: a.sourceName, since: fmtInstant(a.since, timezone), to: a.toName })
                  : t('sources.alert.fallbackNone', { kind: a.sourceKind ? t(ALERT_KIND_KEY[a.sourceKind]) : t('sources.alert.kind.source'), name: a.sourceName, since: fmtInstant(a.since, timezone) })}
              </p>
            </div>
          ))}

          {live.length === 0 && <p className="src-allgone">{t('sources.allRetired')}</p>}
          <Shares data={data} />
          <ServerError error={reorder.error} />
          <ComparisonBlock flow={flow} unit={unit} timezone={timezone} sources={live} colors={colors} />

          <ol className="src-list">
            {live.map((s) => (
              <SourceItem key={s.code} source={s} color={colors.get(s.code)} unit={unit} timezone={timezone} editable={editable} isRef={data.current_reference === s.code}
                share={referenceShare(sources, s.code)} busy={reorder.isPending}
                canUp={moveCode(movable, s.code, -1) !== null} canDown={moveCode(movable, s.code, 1) !== null}
                onMove={(dir) => move(s.code, dir)} onEdit={() => setDialog({ source: s })} onRetire={() => { retire.reset(); setRetiring(s) }}
                readingsOpen={readingsOf === s.code} onToggleReadings={() => setReadingsOf(readingsOf === s.code ? null : s.code)} />
            ))}
          </ol>
          <p className="muted src-period">{t('sources.periodHint', { n: PERIOD_DAYS })}</p>
        </>
      )}

      {dialog && <SourceDialog flow={flow} unit={unit} sources={sources} source={dialog.source} initialKind={dialog.kind} onClose={() => setDialog(null)} />}
      {retiring && (
        <ConfirmDialog title={t('sources.retire.title')} confirmLabel={t('sources.retire.confirm')} pending={retire.isPending} error={retire.error}
          onClose={() => setRetiring(null)} onConfirm={() => retire.mutate(retiring.code, { onSuccess: () => setRetiring(null) })}>
          <p>{t('sources.retire.body', { name: sourceLabel(retiring) })}</p>
          {isLastActive(sources, retiring.code) && <p className="src-warnline"><Icon icon={TriangleAlert} size={16} />{t('sources.retire.last')}</p>}
        </ConfirmDialog>
      )}
    </>
  )

  if (embedded) {
    return (
      <section className="fx-srcpage" aria-labelledby={`${flow}-src-title`}>
        <div className="fx-srcpage-head">
          <h3 id={`${flow}-src-title`}>{t('sources.title')}</h3>
          {sources.length > 0 && addButton}
        </div>
        {body}
      </section>
    )
  }
  return (
    <Collapsible id="flow-sources" as="h3" className="panel-sec src-fold" title={t('sources.title')} summary={summary} actions={sources.length > 0 ? addButton : null}>
      {body}
    </Collapsible>
  )
}

// ----------------------------------------------------------------------------- répartition de la valeur de référence
function Shares({ data }: { data: FlowSourcesResponse }) {
  const t = useT()
  const parts = shareParts(data.reference_shares)
  return (
    <div className="src-shares">
      <div className="src-shares-title">{t('sources.shares.title')}</div>
      {parts.length === 0 ? (
        <p className="muted">{t('sources.shares.none')}</p>
      ) : (
        <>
          <div className="src-bar" aria-hidden="true">
            {parts.map((p) => <span key={p.kind} className={`src-bar-seg is-${p.kind}`} style={{ flexGrow: p.share }} />)}
          </div>
          <p className="src-shares-text">{parts.map((p) => t(SHARE_KEY[p.kind], { pct: fmtPercent(p.share) })).join(' · ')}</p>
        </>
      )}
    </div>
  )
}

// ----------------------------------------------------------------------------- une source
/** Réglages de lecture d'un capteur, tels que le serveur les renvoie (une valeur absente n'est pas inventée : la ligne manque). L'écart maximal entre deux
 * lectures n'est pas affiché (réglage du fichier d'usine et de l'API seulement). */
function SensorSettings({ sensor }: { sensor: NonNullable<FlowSource['sensor']> }) {
  const t = useT()
  const rate = sensor.nature === 'rate'
  const fmt = (n: number) => new Intl.NumberFormat(getLocale(), { maximumFractionDigits: 6 }).format(n)
  return (
    <dl className="src-stats src-sensor">
      {sensor.nature && (<><dt>{t('sources.sensor.nature')}</dt><dd>{t(rate ? 'sources.sensor.nature.rate' : 'sources.sensor.nature.index')}</dd></>)}
      {typeof sensor.factor === 'number' && (<><dt>{t('sources.sensor.factor')}</dt><dd>{fmt(sensor.factor)}</dd></>)}
      {!rate && typeof sensor.rollover === 'number' && (<><dt>{t('sources.sensor.rollover')}</dt><dd>{fmt(sensor.rollover)}</dd></>)}
    </dl>
  )
}

function SourceItem({ source: s, color, unit, timezone, editable, isRef, share, busy, canUp, canDown, onMove, onEdit, onRetire, readingsOpen, onToggleReadings }: {
  source: FlowSource
  color: string | undefined
  unit: string
  timezone: string
  editable: boolean
  isRef: boolean
  share: number | null
  busy: boolean
  canUp: boolean
  canDown: boolean
  onMove: (dir: -1 | 1) => void
  onEdit: () => void
  onRetire: () => void
  readingsOpen: boolean
  onToggleReadings: () => void
}) {
  const t = useT()
  const canDays = canEditDays(useAuth().state)
  const dayEntry = isDayEntry(s)
  const name = sourceLabel(s)
  const retired = s.status === 'retired' || s.state === 'retired'
  const gap = fmtGap(s.stats.gap_pct)
  const sub = s.kind === 'estimate' && s.method ? t(METHOD_KEY[s.method])
    : s.kind === 'sensor' && s.sensor ? (s.sensor.model ?? '')
    : ''
  return (
    <li className={`src-item is-${s.state}${isRef ? ' is-ref' : ''}`} style={{ borderLeftColor: color }}>
      <div className="src-head">
        <span className={`src-kind is-${s.kind}`}><Icon icon={KIND_ICON[s.kind]} size={13} />{t(KIND_KEY[s.kind])}</span>
        <span className="src-swatch" style={{ background: color }} aria-hidden="true" />
        <strong className="src-name">{name}</strong>
      </div>
      {sub && <div className="src-sub muted">{sub}</div>}
      {s.kind === 'sensor' && s.sensor && !retired && <SensorSettings sensor={s.sensor} />}
      <div className="src-badges">
        <span className={`src-state is-${STATE_TONE[s.state]}`} title={t(stateHintKey(s))}><Icon icon={STATE_ICON[s.state]} size={13} />{t(stateLabelKey(s))}</span>
        {isRef && <span className="src-refbadge"><Icon icon={Star} size={13} />{t('sources.reference')}</span>}
        {!retired && <span className="src-prio">{t('sources.priorityN', { n: s.priority })}</span>}
      </div>
      <dl className="src-stats">
        <dt>{t('sources.stat.last')}</dt>
        <dd>{s.stats.last_ts ? fmtInstant(s.stats.last_ts, timezone) : t('sources.stat.none')}</dd>
        {!retired && gap !== null && (<><dt>{t('sources.stat.gap')}</dt><dd className="src-gap">{gap}</dd></>)}
        {!retired && share !== null && (<><dt>{t('sources.stat.refShare')}</dt><dd>{t('sources.stat.refShareValue', { pct: fmtPercent(share) })}</dd></>)}
      </dl>
      {!retired && (
        <div className="src-actions">
          {editable && (
            <span className="src-move">
              <button type="button" className="icon-btn src-icon-btn" disabled={!canUp || busy} onClick={() => onMove(-1)}
                aria-label={t('sources.action.up', { name })} title={t('sources.action.up', { name })}><Icon icon={ChevronUp} size={18} /></button>
              <button type="button" className="icon-btn src-icon-btn" disabled={!canDown || busy} onClick={() => onMove(1)}
                aria-label={t('sources.action.down', { name })} title={t('sources.action.down', { name })}><Icon icon={ChevronDown} size={18} /></button>
            </span>
          )}
          {editable && <button type="button" className="btn btn-sm" onClick={onEdit} aria-label={t('sources.action.editNamed', { name })}><Icon icon={Pencil} size={14} />{t('sources.action.edit')}</button>}
          {s.kind === 'manual' && (
            <button type="button" className="btn btn-sm" aria-expanded={readingsOpen} onClick={onToggleReadings}>
              <Icon icon={PenLine} size={14} />{dayEntry ? t(canDays ? 'sources.day.open' : 'sources.day.view') : t(editable ? 'sources.action.readingsEdit' : 'sources.action.readingsView')}
            </button>
          )}
          {editable && <button type="button" className="btn btn-sm src-retire" onClick={onRetire} aria-label={t('sources.action.retireNamed', { name })}><Icon icon={Trash2} size={14} />{t('sources.action.retire')}</button>}
        </div>
      )}
      {readingsOpen && !retired && s.kind === 'manual' && (dayEntry
        ? <DaysPanel code={s.code} unit={unit} timezone={timezone} editable={canDays} />
        : <ReadingsPanel code={s.code} unit={unit} timezone={timezone} editable={editable} />)}
    </li>
  )
}

// ----------------------------------------------------------------------------- graphique des sources
/** Vue « par jour » : un mois, pour comparer une moyenne et un compteur sans leurs écarts d'une heure à l'autre. */
const CHART_DAYS = 30

function ComparisonBlock({ flow, unit, timezone, sources, colors }: { flow: string; unit: string; timezone: string; sources: readonly FlowSource[]; colors: ReadonlyMap<string, string> }) {
  const t = useT()
  const { resolved } = useTheme()
  const [granularity, setGranularity] = useState<'hour' | 'day'>('hour')
  const days = granularity === 'hour' ? PERIOD_DAYS : CHART_DAYS
  const q = useFlowSourcesSeries(flow, defaultPeriod(Date.now(), timezone, days), granularity)
  const comparison = useMemo(() => {
    if (!q.data) return null
    const names = new Map(sources.map((s) => [s.code, sourceLabel(s)]))
    const sensors = new Set(sources.filter((s) => s.kind === 'sensor').map((s) => s.code))
    return buildComparison({ ...q.data, sources: q.data.sources.filter((s) => names.has(s.code)) }, (code) => names.get(code) ?? code, t('sources.chart.direct'), (code) => sensors.has(code))
  }, [q.data, sources, t])
  const ok = comparison !== null && comparison.series.length > 0
  const gaps = ok && comparison.series.some((s) => s.gap.some(Boolean))
  return (
    <Collapsible id="flow-sources-chart" as="h3" className="src-subfold" title={t('sources.chart.title')}>
      <div className="src-chart">
        <div className="seg" role="group" aria-label={t('sources.chart.step')}>
          {(['hour', 'day'] as const).map((g) => (
            <button key={g} type="button" className={granularity === g ? 'is-on' : ''} aria-pressed={granularity === g} onClick={() => setGranularity(g)}>
              {g === 'hour' ? t('sources.chart.hour') : t('sources.chart.day')}
            </button>
          ))}
        </div>
        {q.isError && <p className="form-error" role="alert"><ErrorText error={q.error} /></p>}
        {q.isLoading && <p className="muted">{t('sources.loading')}</p>}
        {comparison && !ok && <p className="muted">{t('sources.chart.empty')}</p>}
        {comparison && ok && <SourcesChart comparison={comparison} colors={colors} unit={prettyUnit(unit)} timezone={timezone} theme={resolved} granularity={granularity} />}
        {ok && <p className="muted">{t('sources.chart.help', { n: days })}{gaps ? ` ${t('sources.chart.gapHelp')}` : ''}</p>}
      </div>
    </Collapsible>
  )
}
