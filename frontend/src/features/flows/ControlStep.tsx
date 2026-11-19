import { CheckCircle2, TriangleAlert } from 'lucide-react'
import { useMemo, useState, type FormEvent } from 'react'
import { useFlowSources, useUpdateSource } from '../../api/sources'
import { useSite } from '../../api/queries'
import type { FlowOverview, FlowSource } from '../../api/types'
import { ErrorText } from '../../components/ErrorText'
import { Icon } from '../../components/Icon'
import { useT } from '../../i18n'
import { routeHref } from '../../state/route'
import { fmtInstant } from '../admin/model'
import { useCanEdit } from '../edit/useCanEdit'
import { ServerError } from '../sources/ConfirmDialog'
import { KIND_KEY } from '../sources/SourceDialog'
import { DEFAULT_DRIFT_TOLERANCE, defaultPeriod, fmtGapAbs, numberText, sourceLabel } from '../sources/model'
import { canCompare, controlRows, flowEvents, toleranceValue, type ControlRow, type FlowEvent } from './model'

/**
 * Étape « Contrôle » : l'écart toléré de chaque source (au-delà, une alerte de dérive s'ouvre) et les bascules / dérives en cours et récentes.
 * Les sources se comparent à la première source de type capteur ou relevé manuel qui a des valeurs : c'est l'étalon, il n'a pas d'écart propre.
 */
export function ControlStep({ flow }: { flow: FlowOverview }) {
  const t = useT()
  const timezone = useSite().data?.timezone ?? ''
  const period = defaultPeriod(Date.now(), timezone || 'UTC')
  const q = useFlowSources(flow.code, period, timezone !== '')
  const data = q.data
  const rows = useMemo(() => (data ? controlRows(data.sources) : []), [data])
  const events = useMemo(() => (data ? flowEvents(data.events, data.sources) : []), [data])

  if (q.isError && !data) return <p className="form-error" role="alert"><ErrorText error={q.error} /></p>
  if (!data) return <p className="muted">{t('flows.loading')}</p>

  return (
    <div className="fx-control">
      <p className="muted fx-lead">{t('flows.control.intro')}</p>

      <section aria-labelledby="fx-tol-title">
        <h3 id="fx-tol-title">{t('flows.control.tolerances')}</h3>
        {!canCompare(rows) ? (
          <div className="fx-empty fx-inline-empty">
            <p><b>{t('flows.control.notEnough.title')}</b></p>
            <p>{t('flows.control.notEnough.text')}</p>
            <a className="btn" href={routeHref('flux', { flow: flow.code, step: 'valeur' })}>{t('flows.control.goValue')}</a>
          </div>
        ) : (
          <ul className="fx-tols">
            {rows.map((r) => <li key={r.source.code}>{r.role === 'etalon' ? <Etalon source={r.source} /> : <ToleranceRow row={r} />}</li>)}
          </ul>
        )}
      </section>

      <section aria-labelledby="fx-ev-title">
        <h3 id="fx-ev-title">{t('flows.events.title')}</h3>
        {events.length === 0 ? <p className="muted">{t('flows.events.none')}</p> : (
          <ul className="fx-events">{events.map((e) => <li key={e.id}><EventLine event={e} timezone={timezone} /></li>)}</ul>
        )}
      </section>
    </div>
  )
}

function Etalon({ source }: { source: FlowSource }) {
  const t = useT()
  return (
    <div className="fx-tol is-etalon">
      <div className="fx-tol-name"><b>{sourceLabel(source)}</b><span className="muted">{t(KIND_KEY[source.kind])}</span></div>
      <p className="muted">{t('flows.control.etalon')}</p>
    </div>
  )
}

/** Une source comparée : son écart toléré (vide = valeur par défaut, 0 = pas de contrôle), enregistré ligne par ligne. */
function ToleranceRow({ row }: { row: ControlRow }) {
  const t = useT()
  const editable = useCanEdit()
  const update = useUpdateSource()
  const s = row.source
  const original = numberText(s.drift_tolerance_pct)
  const [text, setText] = useState(original)
  const [attempted, setAttempted] = useState(false)
  const value = toleranceValue(text)
  const invalid = value === undefined
  const dirty = invalid ? text.trim() !== original : value !== (s.drift_tolerance_pct ?? null)
  const inputId = `fx-tol-${s.code}`

  const submit = (e: FormEvent) => {
    e.preventDefault()
    setAttempted(true)
    if (invalid || !dirty) return
    update.mutate({ code: s.code, body: { kind: s.kind, drift_tolerance_pct: value } })
  }
  const current = row.tolerance.off ? t('flows.control.off') : row.tolerance.custom ? t('flows.control.custom', { n: row.tolerance.pct }) : t('flows.control.default', { n: row.tolerance.pct })

  return (
    <form className="fx-tol" onSubmit={submit} noValidate>
      <div className="fx-tol-name"><b>{sourceLabel(s)}</b><span className="muted">{t(KIND_KEY[s.kind])}</span></div>
      {editable ? (
        <>
          <div className="fx-tol-field">
            <label htmlFor={inputId}>{t('sources.form.tolerance')}</label>
            <span className="fx-tol-input">
              <input id={inputId} inputMode="decimal" autoComplete="off" value={text} placeholder={String(DEFAULT_DRIFT_TOLERANCE)}
                aria-invalid={attempted && invalid ? true : undefined} aria-describedby={`${inputId}-hint`}
                onChange={(e) => { setText(e.target.value); update.reset() }} />
              <span className="muted">%</span>
            </span>
            <button type="submit" className="btn btn-sm" disabled={update.isPending || !dirty} aria-label={t('flows.control.saveNamed', { name: sourceLabel(s) })}>
              {update.isPending ? t('edit.saving') : t('edit.save')}
            </button>
          </div>
          <p className="field-hint" id={`${inputId}-hint`}>{t('flows.control.hint', { n: DEFAULT_DRIFT_TOLERANCE })}</p>
          {attempted && invalid && <p className="field-error">{t('sources.problem.tolerance')}</p>}
          {update.isSuccess && !dirty && <p className="fx-saved" role="status"><Icon icon={CheckCircle2} size={14} />{t('flows.control.saved')}</p>}
          <ServerError error={update.error} />
        </>
      ) : (
        <p className="muted">{current}</p>
      )}
    </form>
  )
}

function EventLine({ event: e, timezone }: { event: FlowEvent; timezone: string }) {
  const t = useT()
  const since = fmtInstant(e.startedAt, timezone)
  const until = fmtInstant(e.endedAt, timezone)
  const gap = fmtGapAbs(e.gapPct)
  let text: string
  if (e.kind === 'drift') {
    text = e.open
      ? (gap ? t('flows.event.drift.open', { gap, name: e.sourceName, other: e.otherName ?? '', since }) : t('flows.event.drift.openNoGap', { name: e.sourceName, other: e.otherName ?? '', since }))
      : t('flows.event.drift.closed', { name: e.sourceName, other: e.otherName ?? '', since, until })
  } else {
    text = e.open
      ? (e.otherName ? t('flows.event.fallback.open', { name: e.sourceName, other: e.otherName, since }) : t('flows.event.fallback.openNone', { name: e.sourceName, since }))
      : t('flows.event.fallback.closed', { name: e.sourceName, since, until })
  }
  return (
    <div className={`fx-event${e.open ? ' is-open' : ''}`}>
      <span className={`fx-event-state${e.open ? ' is-open' : ''}`}>
        {e.open && <Icon icon={TriangleAlert} size={13} />}{t(e.open ? 'flows.events.open' : 'flows.events.closed')}
      </span>
      <p>{text}</p>
      {e.kind === 'drift' && e.tolerancePct !== null && <small className="muted">{t('sources.alert.driftTol', { tol: `${e.tolerancePct} %` })}</small>}
    </div>
  )
}
