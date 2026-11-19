import { Trash2, TriangleAlert } from 'lucide-react'
import { useId, useMemo, useState } from 'react'
import { useAddReading, useDeleteReading, useSourceReadings } from '../../api/sources'
import type { SourceReading } from '../../api/types'
import { ErrorText } from '../../components/ErrorText'
import { Icon } from '../../components/Icon'
import { useT, type TKey } from '../../i18n'
import { fmtNumber, prettyUnit } from '../../lib/format'
import { fmtInstant } from '../admin/model'
import { ConfirmDialog, ServerError } from './ConfirmDialog'
import { fromLocalInput, parseNonNegative, readingBody, readingDrops, readingProblems, resetReadingIds, sortReadings, toLocalInput, type ReadingProblem } from './model'

const PROBLEM_KEY: Record<ReadingProblem, TKey> = {
  when_invalid: 'sources.readings.problem.when', when_future: 'sources.readings.problem.future', index_invalid: 'sources.readings.problem.index',
}

/**
 * Relevés d'index d'une source manuelle : date et heure, index cumulé du compteur (dans l'unité de la ressource). La consommation entre deux
 * relevés est répartie sur les heures de l'intervalle ; un index plus bas que le précédent est une remise à zéro du compteur (intervalle ignoré).
 */
export function ReadingsPanel({ code, unit, timezone, editable }: { code: string; unit: string; timezone: string; editable: boolean }) {
  const t = useT()
  const uid = useId()
  const q = useSourceReadings(code)
  const add = useAddReading(code)
  const del = useDeleteReading(code)
  const [when, setWhen] = useState(() => toLocalInput(Date.now(), timezone))
  const [index, setIndex] = useState('')
  const [attempted, setAttempted] = useState(false)
  const [toDelete, setToDelete] = useState<SourceReading | null>(null)
  const u = prettyUnit(unit)

  const rows = useMemo(() => sortReadings(q.data ?? []), [q.data])
  const resets = useMemo(() => resetReadingIds(rows), [rows])
  const problems = readingProblems({ when, index }, Date.now(), timezone)
  const shown = attempted ? problems : {}
  // Avertissement en direct (sans bloquer) : l'index tapé casse la suite croissante des relevés.
  const at = fromLocalInput(when, timezone)
  const value = parseNonNegative(index)
  const drops = at !== null && value !== null && readingDrops(rows, at, value)

  function submit(e: React.FormEvent) {
    e.preventDefault()
    setAttempted(true)
    const body = readingBody({ when, index }, timezone)
    if (!body || problems.when || problems.index) return
    add.mutate(body, { onSuccess: () => { setIndex(''); setAttempted(false) } })
  }

  return (
    <div className="src-readings">
      <h4>{t('sources.readings.title')}</h4>
      <p className="muted src-readings-hint">{t('sources.readings.hint')}</p>
      {q.isLoading && <p className="muted">{t('sources.loading')}</p>}
      {q.isError && <p className="form-error" role="alert"><ErrorText error={q.error} /></p>}
      {q.data && rows.length === 0 && <p className="muted">{t('sources.readings.empty')}</p>}
      {rows.length > 0 && (
        <div className="src-readings-scroll">
          <table className="src-readings-table">
            <thead>
              <tr>
                <th scope="col">{t('sources.readings.when')}</th>
                <th scope="col" className="num">{t('sources.readings.index', { unit: u })}</th>
                {editable && <th scope="col"><span className="sr-only">{t('admin.col.actions')}</span></th>}
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id} className={resets.has(r.id) ? 'is-reset' : undefined}>
                  <td>{fmtInstant(r.ts, timezone)}</td>
                  <td className="num">
                    {fmtNumber(r.index_value)}
                    {resets.has(r.id) && <span className="src-tag-reset" title={t('sources.readings.resetHint')}><Icon icon={TriangleAlert} size={12} />{t('sources.readings.reset')}</span>}
                  </td>
                  {editable && (
                    <td className="cell-actions">
                      <button type="button" className="icon-btn src-icon-btn" onClick={() => { del.reset(); setToDelete(r) }}
                        aria-label={t('sources.readings.delete', { when: fmtInstant(r.ts, timezone) })} title={t('sources.readings.delete', { when: fmtInstant(r.ts, timezone) })}>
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
            <label htmlFor={`${uid}-when`}>{t('sources.readings.when')}</label>
            <input id={`${uid}-when`} type="datetime-local" value={when} onChange={(e) => setWhen(e.target.value)}
              aria-invalid={shown.when ? true : undefined} aria-describedby={shown.when ? `${uid}-when-err` : undefined} />
            <div className="field-hint">{t('sources.readings.whenHint', { tz: timezone })}</div>
            {shown.when && <div className="field-error" id={`${uid}-when-err`}>{t(PROBLEM_KEY[shown.when])}</div>}
          </div>
          <div className="src-field">
            <label htmlFor={`${uid}-index`}>{t('sources.readings.index', { unit: u })}</label>
            <input id={`${uid}-index`} inputMode="decimal" autoComplete="off" value={index} onChange={(e) => setIndex(e.target.value)}
              aria-invalid={shown.index ? true : undefined} aria-describedby={shown.index ? `${uid}-index-err` : undefined} />
            {shown.index && <div className="field-error" id={`${uid}-index-err`}>{t(PROBLEM_KEY[shown.index])}</div>}
          </div>
          {drops && (
            <p className="src-drop" role="status"><Icon icon={TriangleAlert} size={16} />{t('sources.readings.dropWarning')}</p>
          )}
          <ServerError error={add.error} />
          <div className="src-reading-actions">
            <button type="submit" className="btn btn-solid btn-sm" disabled={add.isPending}>{t('sources.readings.add')}</button>
          </div>
        </form>
      )}

      {toDelete && (
        <ConfirmDialog title={t('sources.readings.deleteTitle')} confirmLabel={t('sources.readings.deleteConfirm')} pending={del.isPending} error={del.error}
          onClose={() => setToDelete(null)} onConfirm={() => del.mutate(toDelete.id, { onSuccess: () => setToDelete(null) })}>
          <p>{t('sources.readings.deleteBody', { when: fmtInstant(toDelete.ts, timezone), index: fmtNumber(toDelete.index_value), unit: u })}</p>
        </ConfirmDialog>
      )}
    </div>
  )
}
