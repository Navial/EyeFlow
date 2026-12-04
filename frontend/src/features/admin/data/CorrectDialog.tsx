import { TriangleAlert } from 'lucide-react'
import { useId, useState } from 'react'
import type { DataFlowInfo, DataHour } from '../../../api/data'
import { Dialog } from '../../../components/Dialog'
import { Notice } from '../../../components/Form'
import { Icon } from '../../../components/Icon'
import { useT, type TKey } from '../../../i18n'
import { fmtQty } from '../../../lib/format'
import { REASON_MAX, REASON_MIN, buildCorrectionBody, exceedsMax, reasonLength, validateQuantity, validateReason } from './model'
import { DataError, hourText } from './parts'

const QTY_ERROR: Record<'empty' | 'nan' | 'negative', TKey> = {
  empty: 'dataview.field.quantity.empty', nan: 'dataview.field.quantity.nan', negative: 'dataview.field.quantity.negative',
}
const REASON_ERROR: Record<'short' | 'long', TKey> = { short: 'dataview.field.reason.short', long: 'dataview.field.reason.long' }

/**
 * Correction d'UNE heure. Valeur actuelle, nouvelle valeur, motif obligatoire (5 à 500 caractères). La valeur d'origine est conservée par le
 * serveur : on le dit. Dépasser largement le maximum déclaré du flux n'empêche rien : c'est un avertissement.
 */
export function CorrectDialog({ flow, hour, timezone, max, pending, error, onSubmit, onClose }: {
  flow: DataFlowInfo
  hour: DataHour
  timezone: string
  /** Maximum déclaré du flux par heure (dans l'unité du flux) ; null = inconnu. */
  max: number | null
  pending: boolean
  error: unknown
  onSubmit: (body: NonNullable<ReturnType<typeof buildCorrectionBody>>) => void
  onClose: () => void
}) {
  const t = useT()
  const id = useId()
  const [quantity, setQuantity] = useState('')
  const [reason, setReason] = useState('')
  const [tried, setTried] = useState(false)
  const q = validateQuantity(quantity)
  const r = validateReason(reason)
  const showQ = !q.ok && (tried || quantity.trim() !== '')
  const showR = !r.ok && (tried || reason.trim() !== '')
  const warn = q.ok && exceedsMax(q.value, max)
  const name = flow.name || flow.code

  const submit = () => {
    setTried(true)
    const body = buildCorrectionBody(flow.code, hour.t, quantity, reason, timezone)
    if (body) onSubmit(body)
  }

  return (
    <Dialog title={t('dataview.dialog.title')} onClose={onClose} dismissOnBackdrop={false}>
      <form className="dialog-body dv-form" onSubmit={(e) => { e.preventDefault(); submit() }} noValidate>
        <p className="muted dv-dialog-sub">{t('dataview.dialog.hour', { flow: name, when: hourText(hour.t, timezone) })}</p>
        <dl className="dv-current">
          <dt>{t('dataview.dialog.current')}</dt>
          <dd>{hour.quantity === null ? t('dataview.dialog.currentGap') : fmtQty(hour.quantity, flow.unit)}</dd>
        </dl>
        {hour.correction && <Notice tone="info">{t('dataview.dialog.already')}</Notice>}
        <div className="form-field">
          <label htmlFor={`${id}-q`}>{t('dataview.dialog.newValue', { unit: flow.unit })}</label>
          <input id={`${id}-q`} inputMode="decimal" value={quantity} onChange={(e) => setQuantity(e.target.value)} autoComplete="off"
            aria-invalid={showQ ? true : undefined} aria-describedby={`${id}-qh`} data-autofocus />
          <div className="field-hint" id={`${id}-qh`}>{t('dataview.dialog.valueHint')}</div>
          {showQ && !q.ok && <div className="field-error">{t(QTY_ERROR[q.error])}</div>}
        </div>
        {warn && max !== null && (
          <div className="dv-warn" role="status">
            <Icon icon={TriangleAlert} size={16} className="dv-warn-ico" />
            <span>{t('dataview.dialog.maxWarn', { max: fmtQty(max, flow.unit) })}</span>
          </div>
        )}
        <div className="form-field">
          <label htmlFor={`${id}-r`}>{t('dataview.dialog.reason')}</label>
          <textarea id={`${id}-r`} rows={3} value={reason} onChange={(e) => setReason(e.target.value)} aria-invalid={showR ? true : undefined}
            aria-describedby={`${id}-rh`} />
          <div className="field-hint" id={`${id}-rh`}>
            {t('dataview.dialog.reasonHint', { min: REASON_MIN, max: REASON_MAX })} <span className="dv-count">{t('dataview.dialog.count', { n: reasonLength(reason), max: REASON_MAX })}</span>
          </div>
          {showR && !r.ok && <div className="field-error">{t(REASON_ERROR[r.error])}</div>}
        </div>
        <Notice tone="info">{t('dataview.dialog.keep')}</Notice>
        {error != null && <DataError error={error} />}
        <div className="dialog-actions">
          <button type="button" className="btn" onClick={onClose} disabled={pending}>{t('common.cancel')}</button>
          <button type="submit" className="btn btn-solid" disabled={pending}>{pending ? t('dataview.dialog.saving') : t('dataview.dialog.save')}</button>
        </div>
      </form>
    </Dialog>
  )
}
