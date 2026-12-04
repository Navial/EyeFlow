import { Pencil, Trash2 } from 'lucide-react'
import { useId, useMemo, useState } from 'react'
import { useDeleteDay, usePutDay, useSourceDays } from '../../api/sources'
import type { SourceDay } from '../../api/sourcesTypes'
import { ErrorText } from '../../components/ErrorText'
import { Icon } from '../../components/Icon'
import { useT, type TKey } from '../../i18n'
import { fmtExact, prettyUnit } from '../../lib/format'
import { fmtDayLong, localDate } from '../../lib/time'
import { ConfirmDialog, ServerError } from './ConfirmDialog'
import { dayBody, dayProblems, sortDays, type DayProblem } from './model'

const PROBLEM_KEY: Record<DayProblem, TKey> = {
  day_invalid: 'sources.day.problem.day', day_future: 'sources.day.problem.future', quantity_invalid: 'sources.day.problem.quantity',
}

/**
 * Valeur estimée du jour d'une source manuelle `entry: day` : un jour local de l'usine, la quantité de ce jour dans l'unité de la ressource.
 * Le serveur la répartit sur les heures du jour (changement d'heure compris) ; la valeur apparaît partout comme estimée (≈). Un jour sans saisie
 * n'a pas de valeur (jamais 0). Saisir, modifier ou supprimer : permission `data.correct`.
 */
export function DaysPanel({ code, unit, timezone, editable }: { code: string; unit: string; timezone: string; editable: boolean }) {
  const t = useT()
  const uid = useId()
  const q = useSourceDays(code)
  const put = usePutDay(code)
  const del = useDeleteDay(code)
  const [day, setDay] = useState('')
  const [quantity, setQuantity] = useState('')
  const [attempted, setAttempted] = useState(false)
  const [toDelete, setToDelete] = useState<SourceDay | null>(null)
  const u = prettyUnit(unit)
  const today = localDate(Date.now(), timezone)

  const rows = useMemo(() => sortDays(q.data ?? []), [q.data])
  const problems = dayProblems({ day, quantity }, Date.now(), timezone)
  const shown = attempted ? problems : {}
  // Un jour déjà saisi : l'enregistrement le remplace (dit avant, pas après).
  const replaces = rows.some((r) => r.day === day)

  function submit(e: React.FormEvent) {
    e.preventDefault()
    setAttempted(true)
    const body = dayBody({ day, quantity })
    if (!body || problems.day || problems.quantity) return
    put.mutate({ day, quantity: body.quantity }, { onSuccess: () => { setDay(''); setQuantity(''); setAttempted(false) } })
  }

  return (
    <div className="src-readings">
      <h4>{t('sources.day.title')}</h4>
      <p className="muted src-readings-hint">{t('sources.day.hint')}</p>
      {q.isLoading && <p className="muted">{t('sources.loading')}</p>}
      {q.isError && <p className="form-error" role="alert"><ErrorText error={q.error} /></p>}
      {q.data && rows.length === 0 && <p className="muted">{t('sources.day.empty')}</p>}
      {rows.length > 0 && (
        <div className="src-readings-scroll">
          <table className="src-readings-table">
            <thead>
              <tr>
                <th scope="col">{t('sources.day.day')}</th>
                <th scope="col" className="num">{t('sources.day.quantity', { unit: u })}</th>
                {editable && <th scope="col"><span className="sr-only">{t('admin.col.actions')}</span></th>}
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.day}>
                  <td>{fmtDayLong(r.day)}</td>
                  <td className="num">{fmtExact(r.quantity)}</td>
                  {editable && (
                    <td className="cell-actions">
                      <button type="button" className="icon-btn src-icon-btn" onClick={() => { setDay(r.day); setQuantity(String(r.quantity)); setAttempted(false); put.reset() }}
                        aria-label={t('sources.day.edit', { day: fmtDayLong(r.day) })} title={t('sources.day.edit', { day: fmtDayLong(r.day) })}>
                        <Icon icon={Pencil} size={16} />
                      </button>
                      <button type="button" className="icon-btn src-icon-btn" onClick={() => { del.reset(); setToDelete(r) }}
                        aria-label={t('sources.day.delete', { day: fmtDayLong(r.day) })} title={t('sources.day.delete', { day: fmtDayLong(r.day) })}>
                        <Icon icon={Trash2} size={16} />
                      </button>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {editable && (
        <form className="src-reading-form" onSubmit={submit} noValidate>
          <div className="src-field">
            <label htmlFor={`${uid}-day`}>{t('sources.day.day')}</label>
            <input id={`${uid}-day`} type="date" max={today} value={day} onChange={(e) => setDay(e.target.value)}
              aria-invalid={shown.day ? true : undefined} aria-describedby={shown.day ? `${uid}-day-err` : undefined} />
            <div className="field-hint">{t('sources.day.dayHint', { tz: timezone })}</div>
            {shown.day && <div className="field-error" id={`${uid}-day-err`}>{t(PROBLEM_KEY[shown.day])}</div>}
          </div>
          <div className="src-field">
            <label htmlFor={`${uid}-qty`}>{t('sources.day.quantity', { unit: u })}</label>
            <input id={`${uid}-qty`} inputMode="decimal" autoComplete="off" value={quantity} onChange={(e) => setQuantity(e.target.value)}
              aria-invalid={shown.quantity ? true : undefined} aria-describedby={shown.quantity ? `${uid}-qty-err` : undefined} />
            {shown.quantity && <div className="field-error" id={`${uid}-qty-err`}>{t(PROBLEM_KEY[shown.quantity])}</div>}
          </div>
          {replaces && <p className="src-drop" role="status">{t('sources.day.replaces')}</p>}
          <ServerError error={put.error} />
          <div className="src-reading-actions">
            <button type="submit" className="btn btn-solid btn-sm" disabled={put.isPending}>{t(replaces ? 'sources.day.replace' : 'sources.day.add')}</button>
          </div>
        </form>
      )}

      {toDelete && (
        <ConfirmDialog title={t('sources.day.deleteTitle')} confirmLabel={t('sources.day.deleteConfirm')} pending={del.isPending} error={del.error}
          onClose={() => setToDelete(null)} onConfirm={() => del.mutate(toDelete.day, { onSuccess: () => setToDelete(null) })}>
          <p>{t('sources.day.deleteBody', { day: fmtDayLong(toDelete.day), quantity: fmtExact(toDelete.quantity), unit: u })}</p>
        </ConfirmDialog>
      )}
    </div>
  )
}
