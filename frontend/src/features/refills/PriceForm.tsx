import { useId, useState } from 'react'
import { ErrorText } from '../../components/ErrorText'
import { useT } from '../../i18n'
import { currencySymbol, fmtMoney, fmtUnitPrice, prettyUnit, usesDecimalComma } from '../../lib/format'
import type { Refill } from '../../api/types'
import { useDismissRefill, usePriceRefill } from './hooks'
import { parsePrice, priceInputText, totalPrice } from './model'

/**
 * Saisie du prix PAR UNITÉ (€/L) d'un plein. Sert à la fenêtre orange de la vue Usine et à la liste des remplissages (écran Prix).
 * `lastPrice` : dernier prix connu, affiché en indication. `onDone` est appelé quand le serveur a enregistré le prix.
 */
export function PriceForm({ refill, currency, lastPrice, onDone, onCancel, allowDismiss = true, compact = false, cancelLabel = 'cancel' }: {
  refill: Refill
  currency: string
  lastPrice?: number | null
  onDone?: () => void
  onCancel?: () => void
  allowDismiss?: boolean
  compact?: boolean
  /** « Plus tard » (la fenêtre orange le repousse) ou « Annuler » (la liste referme le formulaire). */
  cancelLabel?: 'later' | 'cancel'
}) {
  const t = useT()
  const id = useId()
  const price = usePriceRefill()
  const dismiss = useDismissRefill()
  const [text, setText] = useState(() => priceInputText(refill.unit_price, usesDecimalComma()))
  const [touched, setTouched] = useState(false)
  const value = parsePrice(text)
  const busy = price.isPending || dismiss.isPending
  const error = price.error ?? dismiss.error
  const unit = prettyUnit(refill.unit)

  function submit(e: React.FormEvent) {
    e.preventDefault()
    if (value === null) { setTouched(true); return }
    price.mutate({ id: refill.id, unitPrice: value, kind: refill.kind, entity: refill.entity }, { onSuccess: () => onDone?.() })
  }

  return (
    <form className={`refill-form${compact ? ' is-compact' : ''}`} onSubmit={submit} noValidate>
      <div className="refill-field">
        <label htmlFor={id}>{t('refill.price.label', { unit })}</label>
        <span className="refill-input">
          <input id={id} inputMode="decimal" autoComplete="off" value={text} placeholder={priceInputText(lastPrice, usesDecimalComma())}
            aria-invalid={touched && value === null} aria-describedby={`${id}-hint`}
            onChange={(e) => { setText(e.target.value); setTouched(false) }} />
          <span className="refill-unit">{currencySymbol(currency)}/{unit}</span>
        </span>
      </div>
      <p className="refill-hint muted" id={`${id}-hint`}>
        {value !== null
          ? t('refill.price.total', { total: fmtMoney(totalPrice(refill.quantity, value), currency) })
          : lastPrice != null ? t('refill.price.last', { price: fmtUnitPrice(lastPrice, currency, refill.unit) }) : ' '}
      </p>
      {touched && value === null && <p className="form-error" role="alert">{t('refill.price.invalid')}</p>}
      {error && <p className="form-error" role="alert"><ErrorText error={error} /></p>}
      <div className="refill-actions">
        <button type="submit" className="btn btn-solid" disabled={busy}>{t('refill.save')}</button>
        {onCancel && <button type="button" className="btn" disabled={busy} onClick={onCancel}>{t(cancelLabel === 'later' ? 'refill.later' : 'common.cancel')}</button>}
        {allowDismiss && refill.kind === 'refill' && refill.status !== 'dismissed' && (
          <button type="button" className="link-btn" disabled={busy} title={t('refill.dismiss.hint')}
            onClick={() => dismiss.mutate(refill.id, { onSuccess: () => onDone?.() })}>{t('refill.dismiss')}</button>
        )}
      </div>
    </form>
  )
}
