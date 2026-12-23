import { PenLine } from 'lucide-react'
import { useMemo, useState } from 'react'
import { FlowLink } from '../../../components/FlowLink'
import { useCorrectionMutations, useDataHours, type DataFlowInfo, type DataHour } from '../../../api/data'
import type { FlowOverview } from '../../../api/types'
import { Notice } from '../../../components/Form'
import { Icon } from '../../../components/Icon'
import { useT, type TKey } from '../../../i18n'
import { APPROX } from '../../../lib/provenance'
import { fmtNumber, fmtQty, prettyUnit } from '../../../lib/format'
import { useRemembered } from '../../../state/remember'
import { replaceHash } from '../../../state/route'
import { useTheme } from '../../../state/theme'
import { pathLabel } from '../../flows/model'
import { fmtInstant } from '../model'
import { CorrectDialog } from './CorrectDialog'
import { DataChart } from './DataChart'
import { FlowPicker } from './FlowPicker'
import {
  canCorrectRow, chartModel, clampPeriod, completedHours, defaultPeriod, isDataAffectedKey, needsAttention, periodError, periodParams, provenanceOf,
  rowState, summarize, MAX_DAYS, type Period, type PeriodError, type RowState,
} from './model'
import { DataError, hourText, useMinute } from './parts'

const PAGE = 200
const STATE_KEY: Record<Exclude<RowState, 'future'>, TKey> = {
  ok: 'dataview.state.ok', gap: 'dataview.state.gap', suspect: 'dataview.state.suspect', corrected: 'dataview.state.corrected',
}
const PROV_KEY = { measured: 'dataview.prov.measured', estimated: 'dataview.prov.estimated', manual: 'dataview.prov.manual' } as const
const PERIOD_ERROR_KEY: Record<PeriodError, TKey> = { invalid: 'dataview.period.err.invalid', order: 'dataview.period.err.order', tooLong: 'dataview.period.err.tooLong' }

/** Texte de l'info-bulle d'une heure corrigée : valeur d'origine, motif, auteur, date. */
function CorrectedBadge({ h, unit, timezone }: { h: DataHour; unit: string; timezone: string }) {
  const t = useT()
  const c = h.correction!
  const lines = [
    c.original_quantity === null ? t('dataview.tip.originalGap') : t('dataview.tip.original', { value: fmtQty(c.original_quantity, unit) }),
    t('dataview.tip.reason', { reason: c.reason }),
    c.by ? t('dataview.tip.by', { name: c.by, when: fmtInstant(c.at, timezone) }) : t('dataview.tip.byUnknown', { when: fmtInstant(c.at, timezone) }),
  ]
  const text = lines.join('\n')
  return <span className="badge dv-badge is-corrected" tabIndex={0} title={text} aria-label={`${t('dataview.state.corrected')}. ${lines.join('. ')}`}>{t('dataview.state.corrected')}</span>
}

function StateCell({ h, state, unit, timezone }: { h: DataHour; state: Exclude<RowState, 'future'>; unit: string; timezone: string }) {
  const t = useT()
  if (state === 'corrected') return <CorrectedBadge h={h} unit={unit} timezone={timezone} />
  if (state === 'ok') return <span className="muted">{t(STATE_KEY.ok)}</span>
  return <span className={`badge dv-badge is-${state}`}>{t(STATE_KEY[state])}</span>
}

/** Valeurs horaires d'un flux : sélecteur, période, courbe, tableau et action « Corriger ». */
export function ValuesPanel({ flows, zones, resourceName, timezone, canCorrect, initialFlow = null }: {
  flows: readonly FlowOverview[]
  zones: ReadonlyMap<string, string>
  resourceName: (code: string) => string
  timezone: string
  canCorrect: boolean
  /** Flux choisi au départ (aucun par défaut). */
  initialFlow?: string | null
}) {
  const t = useT()
  const { resolved } = useTheme()
  const now = useMinute()
  const [flowCode, setFlowCode] = useRemembered<string | null>('donnees.flow', null, initialFlow)
  // null = les derniers jours, qui avancent avec la date ; une période choisie est gardée.
  const [chosen, setPeriod] = useRemembered<Period | null>('donnees.period', null)
  const period = chosen ?? defaultPeriod(now, timezone)
  const [onlyAttention, setOnlyAttention] = useRemembered('donnees.attention', false)
  const [limit, setLimit] = useState(PAGE)
  const [editing, setEditing] = useState<DataHour | null>(null)
  const [flash, setFlash] = useState<TKey | null>(null)
  const { correct } = useCorrectionMutations(isDataAffectedKey)

  const perr = periodError(period)
  const params = periodParams(period)
  const q = useDataHours(flowCode, params.from, params.to, perr === null)
  const flow: DataFlowInfo | undefined = q.data?.flow
  const overview = flows.find((f) => f.code === flowCode)

  const hours = useMemo(() => completedHours(q.data?.hours ?? [], now), [q.data, now])
  const summary = useMemo(() => summarize(q.data?.hours ?? [], now), [q.data, now])
  const chart = useMemo(() => chartModel(q.data?.hours ?? [], now), [q.data, now])
  // Du plus récent au plus ancien : on corrige d'abord ce qui vient de se passer.
  const shown = useMemo(() => {
    const list = [...hours].reverse()
    return onlyAttention ? list.filter((h) => needsAttention(h, now)) : list
  }, [hours, onlyAttention, now])

  const setDate = (key: keyof Period, value: string) => { setPeriod({ ...period, [key]: value }); setLimit(PAGE) }
  const last = (days: number) => { setPeriod(defaultPeriod(now, timezone, days)); setLimit(PAGE) }
  const submit = (body: Parameters<typeof correct.mutate>[0]) =>
    correct.mutate(body, { onSuccess: () => { setEditing(null); setFlash('dataview.flash.corrected') } })

  return (
    <div className="dv-panel">
      <div className="dv-controls">
        <FlowPicker flows={flows} zones={zones} resourceName={resourceName} value={flowCode} onChange={(c) => { setFlowCode(c); setLimit(PAGE); setFlash(null); replaceHash('admin', { section: 'data', ...(c ? { flow: c } : {}) }) }} />
        <fieldset className="dv-period">
          <legend>{t('dataview.period.label')}</legend>
          <div className="dv-period-row">
            <div className="form-field">
              <label htmlFor="dv-from">{t('dataview.period.from')}</label>
              <input id="dv-from" type="date" value={period.from} max={period.to || undefined} onChange={(e) => setDate('from', e.target.value)} aria-invalid={perr ? true : undefined} />
            </div>
            <div className="form-field">
              <label htmlFor="dv-to">{t('dataview.period.to')}</label>
              <input id="dv-to" type="date" value={period.to} min={period.from || undefined} onChange={(e) => setDate('to', e.target.value)} aria-invalid={perr ? true : undefined} />
            </div>
            <div className="dv-presets">
              <button type="button" className="btn" onClick={() => last(7)}>{t('dataview.period.last7')}</button>
              <button type="button" className="btn" onClick={() => last(MAX_DAYS)}>{t('dataview.period.last31')}</button>
            </div>
          </div>
          <div className="field-hint">{t('dataview.period.hint', { max: MAX_DAYS, tz: timezone })}</div>
          {perr && (
            <div className="field-error" role="alert">
              {t(PERIOD_ERROR_KEY[perr])}{perr === 'tooLong' && <> <button type="button" className="btn dv-link" onClick={() => setPeriod(clampPeriod(period))}>{t('dataview.period.fix')}</button></>}
            </div>
          )}
        </fieldset>
      </div>

      {flash && <Notice tone="success" onDismiss={() => setFlash(null)} dismissLabel={t('common.dismiss')}>{t(flash)}</Notice>}

      {!flowCode && <p className="muted dv-empty">{t('dataview.pick')}</p>}
      {flowCode && perr === null && q.isPending && <p className="muted dv-empty" role="status">{t('dataview.loading')}</p>}
      {flowCode && q.isError && <DataError error={q.error} />}

      {flow && q.data && (
        <>
          {flow.computed ? <Notice tone="info">{t('dataview.computed.text')}</Notice>
            : !canCorrect ? <Notice tone="info">{t('dataview.readonly')}</Notice> : null}
          {hours.length === 0 ? <p className="muted dv-empty">{t('dataview.empty')}</p> : (
            <>
              <p className="dv-summary" role="status">
                {t('dataview.summary', { total: summary.total, gaps: summary.gaps, suspects: summary.suspects, corrected: summary.corrected })}
                {overview && <FlowLink flow={overview.code} path={pathLabel(overview)} />}
              </p>
              <div className="chart-card dv-chart"><DataChart model={chart} unit={flow.unit} timezone={timezone} theme={resolved} /></div>
              <label className="dv-check">
                <input type="checkbox" checked={onlyAttention} onChange={(e) => { setOnlyAttention(e.target.checked); setLimit(PAGE) }} />
                {t('dataview.onlyAttention', { n: summary.gaps + summary.suspects + summary.corrected })}
              </label>
              {shown.length === 0 ? <p className="muted dv-empty">{t('dataview.noneToCheck')}</p> : (
                <div className="table-card">
                  <div className="table-scroll">
                    <table className="dv-table">
                      <thead>
                        <tr>
                          <th scope="col">{t('dataview.col.time')}</th>
                          <th scope="col" className="num">{t('dataview.col.value')}</th>
                          <th scope="col">{t('dataview.col.unit')}</th>
                          <th scope="col">{t('dataview.col.provenance')}</th>
                          <th scope="col">{t('dataview.col.state')}</th>
                          {canCorrect && flow.correctable && <th scope="col"><span className="sr-only">{t('dataview.col.actions')}</span></th>}
                        </tr>
                      </thead>
                      <tbody>
                        {shown.slice(0, limit).map((h) => {
                          const state = rowState(h, now) as Exclude<RowState, 'future'>
                          const prov = provenanceOf(h)
                          return (
                            <tr key={h.t} className={`dv-row is-${state}`}>
                              <td>{hourText(h.t, timezone)}</td>
                              <td className="num">{h.quantity === null ? '—' : <>{prov === 'estimated' && <span className="prov-approx">{APPROX} </span>}{fmtNumber(h.quantity)}</>}</td>
                              <td>{prettyUnit(flow.unit)}</td>
                              <td>{prov ? <>{t(PROV_KEY[prov])}{h.source && <span className="muted dv-src"> · {h.source.code}</span>}</> : <span className="muted">—</span>}</td>
                              <td><StateCell h={h} state={state} unit={flow.unit} timezone={timezone} /></td>
                              {canCorrect && flow.correctable && (
                                <td className="dv-act">
                                  {canCorrectRow(flow, h, now, canCorrect) && (
                                    <button type="button" className="btn" onClick={() => { setFlash(null); correct.reset(); setEditing(h) }}
                                      aria-label={t('dataview.action.correctAt', { when: hourText(h.t, timezone) })}>
                                      <Icon icon={PenLine} size={15} />{t('dataview.action.correct')}
                                    </button>
                                  )}
                                </td>
                              )}
                            </tr>
                          )
                        })}
                      </tbody>
                    </table>
                  </div>
                  {shown.length > limit && (
                    <div className="dv-more"><button type="button" className="btn" onClick={() => setLimit((l) => l + PAGE)}>{t('dataview.more', { n: Math.min(PAGE, shown.length - limit) })}</button></div>
                  )}
                </div>
              )}
            </>
          )}
        </>
      )}

      {editing && flow && (
        <CorrectDialog flow={flow} hour={editing} timezone={timezone} max={overview?.max ?? null} pending={correct.isPending} error={correct.error}
          onSubmit={submit} onClose={() => { setEditing(null); correct.reset() }} />
      )}
    </div>
  )
}
