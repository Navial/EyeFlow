import { Undo2 } from 'lucide-react'
import { useMemo, useState } from 'react'
import { useCorrectionMutations, useCorrections, type CorrectionRow, type CorrectionStatus } from '../../../api/data'
import type { FlowOverview } from '../../../api/types'
import { Notice } from '../../../components/Form'
import { Icon } from '../../../components/Icon'
import { useT, type TKey } from '../../../i18n'
import { fmtQty } from '../../../lib/format'
import { useRemembered } from '../../../state/remember'
import { fmtInstant } from '../model'
import { ConfirmDialog } from '../../sources/ConfirmDialog'
import { STATUS_FILTERS, canRestore, flowLabel, isDataAffectedKey } from './model'
import { DataError, hourText } from './parts'

const STATUS_KEY: Record<CorrectionStatus | '', TKey> = {
  '': 'dataview.status.all', active: 'dataview.status.active', reverted: 'dataview.status.reverted', superseded: 'dataview.status.superseded',
}

/** Historique des corrections de l'usine (le plus récent d'abord) et rétablissement (permission `data.correct`). */
export function CorrectionsPanel({ flows, resourceName, timezone, canCorrect }: {
  flows: readonly FlowOverview[]
  resourceName: (code: string) => string
  timezone: string
  canCorrect: boolean
}) {
  const t = useT()
  const [status, setStatus] = useRemembered<CorrectionStatus | ''>('donnees.status', '')
  const [target, setTarget] = useState<CorrectionRow | null>(null)
  const [flash, setFlash] = useState(false)
  const q = useCorrections(status)
  const { restore } = useCorrectionMutations(isDataAffectedKey)
  const byCode = useMemo(() => new Map(flows.map((f) => [f.code, f])), [flows])
  const rows = q.data?.corrections ?? []

  /** Nom du flux : son trajet (De → Vers · ressource) si on le connaît, sinon son nom, sinon son code. */
  const flowName = (c: CorrectionRow): string => {
    const f = byCode.get(c.flow.code)
    return f ? flowLabel(f, resourceName) : c.flow.name || c.flow.code
  }
  const before = (c: CorrectionRow): string => (c.original_quantity === null ? t('dataview.corr.noValue') : fmtQty(c.original_quantity, c.flow.unit))

  const confirm = () => {
    if (!target) return
    restore.mutate(target.id, { onSuccess: () => { setTarget(null); setFlash(true) }, onError: () => undefined })
  }

  return (
    <div className="dv-panel">
      <div className="form-field dv-status">
        <label htmlFor="dv-status">{t('dataview.corr.filter')}</label>
        <select id="dv-status" value={status} onChange={(e) => setStatus(e.target.value as CorrectionStatus | '')}>
          {STATUS_FILTERS.map((s) => <option key={s || 'all'} value={s}>{t(STATUS_KEY[s])}</option>)}
        </select>
      </div>
      {flash && <Notice tone="success" onDismiss={() => setFlash(false)} dismissLabel={t('common.dismiss')}>{t('dataview.flash.restored')}</Notice>}
      {q.isPending && <p className="muted dv-empty" role="status">{t('dataview.loading')}</p>}
      {q.isError && <DataError error={q.error} />}
      {q.data && rows.length === 0 && <p className="muted dv-empty">{t('dataview.corr.empty')}</p>}
      {rows.length > 0 && (
        <div className="table-card">
          <div className="table-scroll">
            <table className="dv-table">
              <thead>
                <tr>
                  <th scope="col">{t('dataview.col.time')}</th>
                  <th scope="col">{t('dataview.corr.col.flow')}</th>
                  <th scope="col">{t('dataview.corr.col.change')}</th>
                  <th scope="col">{t('dataview.corr.col.reason')}</th>
                  <th scope="col">{t('dataview.corr.col.author')}</th>
                  <th scope="col">{t('dataview.corr.col.date')}</th>
                  <th scope="col">{t('dataview.col.state')}</th>
                  {canCorrect && <th scope="col"><span className="sr-only">{t('dataview.col.actions')}</span></th>}
                </tr>
              </thead>
              <tbody>
                {rows.map((c) => (
                  <tr key={c.id} className={`dv-row is-${c.status}`}>
                    <td>{hourText(c.t, timezone)}</td>
                    <td className="dv-flow">{flowName(c)}</td>
                    <td className="dv-change"><span>{before(c)}</span> → <strong>{fmtQty(c.new_quantity, c.flow.unit)}</strong></td>
                    <td className="dv-reason">{c.reason}</td>
                    <td>{c.created_by?.name ?? <span className="muted">{t('dataview.unknown')}</span>}</td>
                    <td>{fmtInstant(c.created_at, timezone)}</td>
                    <td>
                      <span className={`badge dv-badge is-${c.status}`}>{t(STATUS_KEY[c.status])}</span>
                      {c.status === 'reverted' && c.reverted_at && (
                        <small className="muted dv-by">{t('dataview.corr.revertedBy', { name: c.reverted_by?.name ?? t('dataview.unknown'), when: fmtInstant(c.reverted_at, timezone) })}</small>
                      )}
                    </td>
                    {canCorrect && (
                      <td className="dv-act">
                        {canRestore(c, canCorrect) && (
                          <button type="button" className="btn" onClick={() => { restore.reset(); setFlash(false); setTarget(c) }}
                            aria-label={t('dataview.action.restoreAt', { when: hourText(c.t, timezone) })}>
                            <Icon icon={Undo2} size={15} />{t('dataview.action.restore')}
                          </button>
                        )}
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
      {target && (
        <ConfirmDialog title={t('dataview.restore.title')} confirmLabel={t('dataview.restore.confirm')} pending={restore.isPending}
          error={null} onConfirm={confirm} onClose={() => { setTarget(null); restore.reset() }}>
          <p>{t('dataview.restore.text', { when: hourText(target.t, timezone), flow: flowName(target), before: before(target), after: fmtQty(target.new_quantity, target.flow.unit) })}</p>
          <p className="muted">{t('dataview.restore.keep')}</p>
          {restore.error != null && <DataError error={restore.error} />}
        </ConfirmDialog>
      )}
    </div>
  )
}
