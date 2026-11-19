import { Plus, Trash2 } from 'lucide-react'
import { useId } from 'react'
import { Icon } from '../../components/Icon'
import { useT, type TKey } from '../../i18n'
import { ISO_DAYS, newScheduleRow, toggleDay, type Problem, type ScheduleRow } from './model'

const DAY_KEY: Record<(typeof ISO_DAYS)[number], TKey> = {
  1: 'sources.day.mon', 2: 'sources.day.tue', 3: 'sources.day.wed', 4: 'sources.day.thu', 5: 'sources.day.fri', 6: 'sources.day.sat', 7: 'sources.day.sun',
}

/** Plages horaires d'un débit fixe : jours cochés + « de » / « à » (heures locales, 0 à 24). Sans plage, la quantité vaut à toutes les heures. */
export function ScheduleEditor({ rows, onChange, problems, message }: {
  rows: readonly ScheduleRow[]
  onChange: (rows: ScheduleRow[]) => void
  problems: readonly Problem[]
  /** Texte d'un problème de plage (déjà traduit) selon son code. */
  message: (p: Problem) => string
}) {
  const t = useT()
  const id = useId()
  const patch = (i: number, p: Partial<ScheduleRow>) => onChange(rows.map((r, k) => (k === i ? { ...r, ...p } : r)))
  return (
    <fieldset className="src-schedule">
      <legend>{t('sources.schedule.title')}</legend>
      <p className="field-hint">{t('sources.schedule.hint')}</p>
      {rows.map((r, i) => {
        const errs = problems.filter((p) => p.field === 'schedule' && p.index === i)
        return (
          <div key={i} className="src-range" role="group" aria-label={t('sources.schedule.rangeN', { n: i + 1 })}>
            <div className="src-days">
              {ISO_DAYS.map((d) => (
                <label key={d} className={`src-day${r.days.includes(d) ? ' is-on' : ''}`}>
                  <input type="checkbox" checked={r.days.includes(d)} onChange={() => patch(i, { days: toggleDay(r.days, d) })} />
                  <span>{t(DAY_KEY[d])}</span>
                </label>
              ))}
            </div>
            <div className="src-hours-pair">
              <label htmlFor={`${id}-${i}-from`}>{t('sources.schedule.from')}</label>
              <input id={`${id}-${i}-from`} inputMode="numeric" value={r.from} onChange={(e) => patch(i, { from: e.target.value })}
                aria-invalid={errs.some((p) => p.code === 'schedule_hours') ? true : undefined} />
              <label htmlFor={`${id}-${i}-to`}>{t('sources.schedule.to')}</label>
              <input id={`${id}-${i}-to`} inputMode="numeric" value={r.to} onChange={(e) => patch(i, { to: e.target.value })}
                aria-invalid={errs.some((p) => p.code === 'schedule_hours') ? true : undefined} />
              <span className="muted">{t('sources.schedule.unit')}</span>
              <button type="button" className="icon-btn src-range-x" onClick={() => onChange(rows.filter((_, k) => k !== i))}
                aria-label={t('sources.schedule.remove', { n: i + 1 })} title={t('sources.schedule.remove', { n: i + 1 })}>
                <Icon icon={Trash2} size={16} />
              </button>
            </div>
            {errs.map((p) => <div key={p.code} className="field-error">{message(p)}</div>)}
          </div>
        )
      })}
      <button type="button" className="btn btn-sm src-add-range" onClick={() => onChange([...rows, newScheduleRow()])}>
        <Icon icon={Plus} size={14} />{t('sources.schedule.add')}
      </button>
    </fieldset>
  )
}
