import { Copy, Plus, Trash2 } from 'lucide-react'
import { useId, useMemo, useState, type FormEvent } from 'react'
import { useSaveSiteSchedule, useSiteSchedule } from '../../api/alerts'
import type { ClosureKind, SiteSchedule } from '../../api/alertTypes'
import { useSite } from '../../api/queries'
import { useAuth } from '../../auth/AuthContext'
import { canEditConfig } from '../../auth/model'
import { Notice } from '../../components/Form'
import { ErrorText } from '../../components/ErrorText'
import { Icon } from '../../components/Icon'
import { getLocale } from '../../i18n/core'
import { useT, type TKey } from '../../i18n'
import { localDate } from '../../lib/time'
import { ServerError } from '../sources/ConfirmDialog'
import {
  LABEL_MAX, WEEKDAYS, buildSchedulePayload, closureOverlaps, closureProblems, copyDay, daySummary, draftFromSchedule, hasAnyInterval, intervalProblems,
  isScheduleDirty, isScheduleValid, newClosure, newInterval, normalizeTime, type ClosureDraft, type IntervalDraft, type IntervalProblemCode, type ScheduleDraft, type Weekday,
} from './schedule'

const INTERVAL_PROBLEM: Record<IntervalProblemCode, TKey> = {
  time: 'alerts.hours.problem.time', order: 'alerts.hours.problem.order', overlap: 'alerts.hours.problem.overlap',
}
const KIND_KEY: Record<ClosureKind, TKey> = { closed: 'alerts.hours.kind.closed', open: 'alerts.hours.kind.open' }

/** Nom complet d'un jour ISO (1 = lundi) dans la langue courante, sans dictionnaire : le 1er janvier 2024 est un lundi. */
export function weekdayName(day: number): string {
  return new Intl.DateTimeFormat(getLocale(), { weekday: 'long', timeZone: 'UTC' }).format(new Date(Date.UTC(2024, 0, day)))
}

/**
 * Horaires de l'usine (carte « Horaires d'ouverture » de #/settings ; ils étaient dans l'écran Alertes) : tableau hebdomadaire (un ou plusieurs intervalles par jour), fermetures et ouvertures exceptionnelles.
 * Enregistrement EXPLICITE (jamais à la frappe) ; lecture seule sans la permission `config.edit`.
 */
export function HoursTab() {
  const t = useT()
  const q = useSiteSchedule()
  const siteTz = useSite().data?.timezone
  const canEdit = canEditConfig(useAuth().state)
  const tz = q.data?.timezone || siteTz || 'UTC'
  return (
    <div className="al-tab">
      <p className="al-tz" role="note">{t('alerts.hours.tz', { tz })}</p>
      {q.isError && !q.data && (
        <div className="fx-card" role="alert">
          <p className="form-error"><ErrorText error={q.error} /></p>
          <button type="button" className="btn" onClick={() => { void q.refetch() }}>{t('auth.retry')}</button>
        </div>
      )}
      {q.isLoading && <p className="muted">{t('alerts.hours.loading')}</p>}
      {q.data && <HoursEditor schedule={q.data} canEdit={canEdit} timezone={tz} />}
    </div>
  )
}

function HoursEditor({ schedule, canEdit, timezone }: { schedule: SiteSchedule; canEdit: boolean; timezone: string }) {
  const t = useT()
  const save = useSaveSiteSchedule()
  const [draft, setDraft] = useState<ScheduleDraft>(() => draftFromSchedule(schedule))
  const [attempted, setAttempted] = useState(false)
  // Le serveur a changé les horaires (après un enregistrement, ou par quelqu'un d'autre) : le brouillon repart de ce qu'il a. Fait pendant l'affichage
  // (et non par une clé) pour que le « Horaires enregistrés » de la sauvegarde qui vient d'aboutir reste visible.
  const signature = JSON.stringify(buildSchedulePayload(draftFromSchedule(schedule)))
  const [seen, setSeen] = useState(signature)
  if (signature !== seen) { setSeen(signature); setDraft(draftFromSchedule(schedule)); setAttempted(false) }
  const valid = isScheduleValid(draft)
  const dirty = isScheduleDirty(schedule, draft)
  const problems = useMemo(() => ({ intervals: intervalProblems(draft.weekly), closures: closureProblems(draft.closures), overlaps: closureOverlaps(draft.closures) }), [draft])
  const submit = (e: FormEvent) => {
    e.preventDefault()
    setAttempted(true)
    if (!valid || !dirty) return
    save.mutate(buildSchedulePayload(draft))
  }
  const today = localDate(Date.now(), timezone)

  if (!canEdit) return <HoursReadOnly schedule={schedule} draft={draft} />

  const setDay = (day: Weekday, intervals: IntervalDraft[]) => setDraft((d) => ({ ...d, weekly: { ...d.weekly, [day]: intervals } }))
  const setClosures = (closures: ClosureDraft[]) => setDraft((d) => ({ ...d, closures }))

  return (
    <form className="al-hours" onSubmit={submit} noValidate>
      {!schedule.declared && (
        <Notice tone="info"><b>{t('alerts.hours.undeclared.title')}</b> {t('alerts.hours.undeclared.text')}</Notice>
      )}
      <section className="fx-card" aria-labelledby="al-weekly-title">
        <h3 id="al-weekly-title">{t('alerts.hours.weekly')}</h3>
        <div className="al-week">
          {WEEKDAYS.map((day) => (
            <DayRow key={day} day={day} intervals={draft.weekly[day]} onChange={(i) => setDay(day, i)}
              problems={problems.intervals.filter((p) => p.day === day)} showProblems={attempted}
              onCopy={day <= 5 ? () => setDraft((d) => copyDay(d, day)) : undefined} />
          ))}
        </div>
        {!hasAnyInterval(draft) && dirty && <p className="fx-warn" role="status">{t('alerts.hours.allEmpty')}</p>}
      </section>

      <section className="fx-card" aria-labelledby="al-closures-title">
        <h3 id="al-closures-title">{t('alerts.hours.closures')}</h3>
        <p className="muted fx-note">{t('alerts.hours.closures.hint')}</p>
        {draft.closures.length === 0 && <p className="fx-inline-empty">{t('alerts.hours.closures.none')}</p>}
        <ul className="al-closures">
          {draft.closures.map((c, i) => (
            <li key={i}>
              <ClosureRow index={i} closure={c} onChange={(next) => setClosures(draft.closures.map((x, k) => (k === i ? next : x)))}
                onRemove={() => setClosures(draft.closures.filter((_, k) => k !== i))}
                problems={problems.closures.filter((p) => p.index === i)} overlaps={problems.overlaps.includes(i)} />
            </li>
          ))}
        </ul>
        <button type="button" className="btn btn-sm al-add" onClick={() => setClosures([...draft.closures, newClosure(today)])}>
          <Icon icon={Plus} size={14} />{t('alerts.hours.addClosure')}
        </button>
      </section>

      {attempted && !valid && <p className="form-error" role="alert">{t('alerts.hours.problem.summary')}</p>}
      <ServerError error={save.error} />
      <div className="fx-actions">
        <button type="submit" className="btn btn-solid" disabled={save.isPending || !dirty}>{save.isPending ? t('edit.saving') : t('edit.save')}</button>
        {dirty && <button type="button" className="btn btn-quiet" disabled={save.isPending} onClick={() => { setDraft(draftFromSchedule(schedule)); setAttempted(false); save.reset() }}>{t('alerts.hours.discard')}</button>}
        {!dirty && save.isSuccess && <span className="fx-saved" role="status">{t('alerts.hours.saved')}</span>}
        {!dirty && !save.isSuccess && <span className="muted">{t('alerts.rule.unchanged')}</span>}
      </div>
    </form>
  )
}

function DayRow({ day, intervals, onChange, problems, showProblems, onCopy }: {
  day: Weekday
  intervals: IntervalDraft[]
  onChange: (i: IntervalDraft[]) => void
  problems: { index: number; code: IntervalProblemCode }[]
  showProblems: boolean
  onCopy?: () => void
}) {
  const t = useT()
  const id = useId()
  const name = weekdayName(day)
  const patch = (i: number, p: Partial<IntervalDraft>) => onChange(intervals.map((it, k) => (k === i ? { ...it, ...p } : it)))
  return (
    <div className="al-day" role="group" aria-labelledby={`${id}-name`}>
      <div className="al-day-name" id={`${id}-name`}>{name}</div>
      <div className="al-day-body">
        {intervals.length === 0 && <span className="muted al-closed">{t('alerts.hours.closed')}</span>}
        {intervals.map((it, i) => {
          const errs = showProblems ? problems.filter((p) => p.index === i) : []
          const bad = errs.length > 0
          return (
            <div key={i} className="al-interval">
              <div className="al-interval-row">
                <label htmlFor={`${id}-${i}-s`} className="sr-only">{t('alerts.hours.from')} ({name} {i + 1})</label>
                <input id={`${id}-${i}-s`} type="text" inputMode="numeric" placeholder="06:00" value={it.start} aria-invalid={bad ? true : undefined}
                  onChange={(e) => patch(i, { start: e.target.value })} onBlur={() => patch(i, { start: tidy(it.start) })} />
                <span aria-hidden="true">–</span>
                <label htmlFor={`${id}-${i}-e`} className="sr-only">{t('alerts.hours.to')} ({name} {i + 1})</label>
                <input id={`${id}-${i}-e`} type="text" inputMode="numeric" placeholder="22:00" value={it.end} aria-invalid={bad ? true : undefined}
                  onChange={(e) => patch(i, { end: e.target.value })} onBlur={() => patch(i, { end: tidy(it.end) })} />
                <button type="button" className="icon-btn" onClick={() => onChange(intervals.filter((_, k) => k !== i))}
                  aria-label={t('alerts.hours.removeInterval', { n: i + 1, day: name })} title={t('alerts.hours.removeInterval', { n: i + 1, day: name })}>
                  <Icon icon={Trash2} size={16} />
                </button>
              </div>
              {errs.map((p) => <div key={p.code} className="field-error" role="alert">{t(INTERVAL_PROBLEM[p.code])}</div>)}
            </div>
          )
        })}
      </div>
      <div className="al-day-actions">
        <button type="button" className="btn btn-sm" onClick={() => onChange([...intervals, newInterval()])}><Icon icon={Plus} size={14} />{t('alerts.hours.addInterval')}</button>
        {onCopy && intervals.length > 0 && (
          <button type="button" className="btn btn-sm btn-quiet" onClick={onCopy} title={t('alerts.hours.copy.hint', { day: name })}><Icon icon={Copy} size={14} />{t('alerts.hours.copy')}</button>
        )}
      </div>
    </div>
  )
}

/** À la sortie d'un champ, « 6 » devient « 06:00 » ; un texte illisible est laissé tel quel (la validation le signale). */
function tidy(text: string): string {
  return text.trim() === '' ? text : normalizeTime(text)
}

function ClosureRow({ index, closure, onChange, onRemove, problems, overlaps }: {
  index: number
  closure: ClosureDraft
  onChange: (c: ClosureDraft) => void
  onRemove: () => void
  problems: { code: 'date' | 'range' | 'label'; field?: 'from' | 'to' }[]
  overlaps: boolean
}) {
  const t = useT()
  const id = useId()
  const has = (f: 'from' | 'to') => problems.some((p) => p.field === f)
  return (
    <div className="al-closure">
      <div className="al-closure-fields">
        <label className="ffield">
          <span className="ffield-label">{t('alerts.hours.kind')}</span>
          <select value={closure.kind} onChange={(e) => onChange({ ...closure, kind: e.target.value as ClosureKind })}>
            {(['closed', 'open'] as const).map((k) => <option key={k} value={k}>{t(KIND_KEY[k])}</option>)}
          </select>
        </label>
        <label className="ffield">
          <span className="ffield-label">{t('alerts.hours.fromDate')}</span>
          <input type="date" value={closure.from} aria-invalid={has('from') ? true : undefined} onChange={(e) => onChange({ ...closure, from: e.target.value })} />
        </label>
        <label className="ffield">
          <span className="ffield-label">{t('alerts.hours.toDate')}</span>
          <input type="date" value={closure.to} aria-invalid={has('to') ? true : undefined} onChange={(e) => onChange({ ...closure, to: e.target.value })} />
        </label>
        <label className="ffield al-closure-label">
          <span className="ffield-label">{t('alerts.hours.label')}</span>
          <input type="text" value={closure.label} maxLength={LABEL_MAX} placeholder={t('alerts.hours.labelHint')} onChange={(e) => onChange({ ...closure, label: e.target.value })} aria-describedby={`${id}-p`} />
        </label>
        <button type="button" className="icon-btn al-closure-x" onClick={onRemove}
          aria-label={t('alerts.hours.removeClosure', { n: index + 1 })} title={t('alerts.hours.removeClosure', { n: index + 1 })}>
          <Icon icon={Trash2} size={16} />
        </button>
      </div>
      <div id={`${id}-p`}>
        {problems.some((p) => p.code === 'date') && <div className="field-error" role="alert">{t('alerts.hours.problem.date')}</div>}
        {problems.some((p) => p.code === 'range') && <div className="field-error" role="alert">{t('alerts.hours.problem.range')}</div>}
        {overlaps && <div className="field-hint al-overlap" role="status">{t('alerts.hours.problem.overlapClosure')}</div>}
      </div>
    </div>
  )
}

/** Lecture seule (sans `config.edit`) : les horaires et les fermetures en texte. */
function HoursReadOnly({ schedule, draft }: { schedule: SiteSchedule; draft: ScheduleDraft }) {
  const t = useT()
  return (
    <div className="al-hours">
      <p className="muted fx-note">{t('alerts.hours.readonly')}</p>
      {!schedule.declared && <Notice tone="info"><b>{t('alerts.hours.undeclared.title')}</b> {t('alerts.hours.undeclared.text')}</Notice>}
      <section className="fx-card" aria-labelledby="al-weekly-title">
        <h3 id="al-weekly-title">{t('alerts.hours.weekly')}</h3>
        <dl className="al-week-ro">
          {WEEKDAYS.map((day) => (
            <div key={day}><dt>{weekdayName(day)}</dt><dd>{daySummary(draft.weekly[day]) || <span className="muted">{t('alerts.hours.closed')}</span>}</dd></div>
          ))}
        </dl>
      </section>
      <section className="fx-card" aria-labelledby="al-closures-title">
        <h3 id="al-closures-title">{t('alerts.hours.closures')}</h3>
        {draft.closures.length === 0 ? <p className="muted">{t('alerts.hours.closures.none')}</p> : (
          <ul className="al-closures-ro">
            {draft.closures.map((c, i) => (
              <li key={i}><b>{t(KIND_KEY[c.kind])}</b> · {c.from === c.to ? c.from : `${c.from} → ${c.to}`}{c.label ? ` · ${c.label}` : ''}</li>
            ))}
          </ul>
        )}
      </section>
    </div>
  )
}
