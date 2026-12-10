import { useId, useMemo, useState } from 'react'
import { ApiError } from '../../api/client'
import type { StockInfo } from '../../api/types'
import { Dialog } from '../../components/Dialog'
import { ErrorText } from '../../components/ErrorText'
import { Notice } from '../../components/Form'
import { useT } from '../../i18n'
import { currencySymbol, fmtMoney, fmtNumber, prettyUnit, usesDecimalComma } from '../../lib/format'
import { useAddDelivery, useAddGauge } from './hooks'
import { instantError, localInputValue, parseLevel, parsePrice, parseQuantity, priceInputText, STOCK_ERROR_KEYS, totalPrice } from './model'

/** Erreur du serveur à la saisie d'un stock : message traduit quand le code est connu, sinon le message générique de la requête. */
function SubmitError({ error }: { error: unknown }) {
  const t = useT()
  const key = error instanceof ApiError ? STOCK_ERROR_KEYS[error.code] : undefined
  return <Notice tone="error">{key ? t(key) : <ErrorText error={error} />}</Notice>
}

/** Instant « maintenant » du formulaire, en heure de l'usine, arrondi à la minute (figé à l'ouverture : le contrôle « pas dans le futur » reste stable). */
function useNowLocal(timezone: string): string {
  return useMemo(() => localInputValue(Date.now(), timezone), [timezone])
}

function StockSelect({ id, stocks, value, onChange }: { id: string; stocks: readonly StockInfo[]; value: string; onChange: (key: string) => void }) {
  const t = useT()
  return (
    <div className="form-field">
      <label htmlFor={id}>{t('stock.form.stock')}</label>
      <select id={id} value={value} onChange={(e) => onChange(e.target.value)}>
        {stocks.map((s) => <option key={`${s.entity}|${s.resource}`} value={`${s.entity}|${s.resource}`}>{s.entity_name}</option>)}
      </select>
    </div>
  )
}

const keyOf = (s: StockInfo) => `${s.entity}|${s.resource}`

/**
 * « Saisir une livraison » : instant, quantité reçue et, si on le connaît, prix par unité (vide = la livraison attend son prix dans la section Pleins et livraisons de l'écran Prix).
 * Sert un stock livré sans capteur (la livraison est son seul moyen de monter) ou une livraison que le capteur n'a pas vue.
 */
export function DeliveryDialog({ stocks, initial, currency, timezone, onClose }: {
  stocks: readonly StockInfo[]; initial?: string; currency: string; timezone: string; onClose: () => void
}) {
  const t = useT()
  const ids = { stock: useId(), when: useId(), quantity: useId(), price: useId() }
  const nowLocal = useNowLocal(timezone)
  const [stockKey, setStockKey] = useState(initial ?? keyOf(stocks[0]))
  const [when, setWhen] = useState(nowLocal)
  const [quantity, setQuantity] = useState('')
  const [price, setPrice] = useState('')
  const [touched, setTouched] = useState(false)
  const add = useAddDelivery()
  const stock = stocks.find((s) => keyOf(s) === stockKey) ?? stocks[0]
  const qty = parseQuantity(quantity)
  const unitPrice = price.trim() === '' ? null : parsePrice(price)
  const whenError = instantError(when, nowLocal)
  const valid = qty !== null && whenError === null && (price.trim() === '' || unitPrice !== null)
  const unit = prettyUnit(stock.unit)

  function submit(e: React.FormEvent) {
    e.preventDefault()
    if (!valid || qty === null) { setTouched(true); return }
    add.mutate({ entity: stock.entity, resource: stock.resource, t: when, quantity: qty, unitPrice }, { onSuccess: onClose })
  }

  return (
    <Dialog title={t('stock.delivery.title')} onClose={onClose}>
      <form className="dialog-body stock-form" onSubmit={submit} noValidate>
        <p className="muted">{t('stock.delivery.intro')}</p>
        {stocks.length > 1 ? <StockSelect id={ids.stock} stocks={stocks} value={stockKey} onChange={setStockKey} /> : <p><strong>{stock.entity_name}</strong></p>}
        <div className="form-field">
          <label htmlFor={ids.when}>{t('stock.form.when')}</label>
          <input id={ids.when} type="datetime-local" value={when} max={nowLocal} onChange={(e) => setWhen(e.target.value)}
            aria-invalid={touched && whenError !== null} />
          {touched && whenError && <div className="field-error">{t(whenError === 'future' ? 'stock.err.future_instant' : 'stock.form.whenRequired')}</div>}
        </div>
        <div className="form-field">
          <label htmlFor={ids.quantity}>{t('stock.delivery.quantity', { unit })}</label>
          <span className="refill-input">
            <input id={ids.quantity} inputMode="decimal" autoComplete="off" value={quantity} data-autofocus aria-invalid={touched && qty === null}
              onChange={(e) => setQuantity(e.target.value)} />
            <span className="refill-unit">{unit}</span>
          </span>
          {touched && qty === null && <div className="field-error">{t('stock.delivery.quantityInvalid')}</div>}
        </div>
        <div className="form-field">
          <label htmlFor={ids.price}>{t('stock.delivery.price', { unit })}</label>
          <span className="refill-input">
            <input id={ids.price} inputMode="decimal" autoComplete="off" value={price} placeholder={priceInputText(null, usesDecimalComma())}
              aria-invalid={touched && price.trim() !== '' && unitPrice === null} onChange={(e) => setPrice(e.target.value)} />
            <span className="refill-unit">{currencySymbol(currency)}/{unit}</span>
          </span>
          <div className="field-hint">{unitPrice !== null && qty !== null ? t('refill.price.total', { total: fmtMoney(totalPrice(qty, unitPrice), currency) }) : t('stock.delivery.priceHint')}</div>
          {touched && price.trim() !== '' && unitPrice === null && <div className="field-error">{t('refill.price.invalid')}</div>}
        </div>
        {add.error && <SubmitError error={add.error} />}
        <div className="refill-actions">
          <button type="submit" className="btn btn-solid" disabled={add.isPending}>{t('stock.delivery.save')}</button>
          <button type="button" className="btn" disabled={add.isPending} onClick={onClose}>{t('common.cancel')}</button>
        </div>
      </form>
    </Dialog>
  )
}

/** « Saisir un relevé de jauge » : le niveau lu sur la jauge du stock (stock sans capteur). Il recale le niveau déduit. */
export function GaugeDialog({ stocks, initial, timezone, onClose }: {
  stocks: readonly StockInfo[]; initial?: string; timezone: string; onClose: () => void
}) {
  const t = useT()
  const ids = { stock: useId(), when: useId(), level: useId() }
  const nowLocal = useNowLocal(timezone)
  const [stockKey, setStockKey] = useState(initial ?? keyOf(stocks[0]))
  const [when, setWhen] = useState(nowLocal)
  const [level, setLevel] = useState('')
  const [touched, setTouched] = useState(false)
  const add = useAddGauge()
  const stock = stocks.find((s) => keyOf(s) === stockKey) ?? stocks[0]
  const value = parseLevel(level)
  const whenError = instantError(when, nowLocal)
  const tooHigh = value !== null && stock.capacity !== null && value > stock.capacity * 1.05
  const valid = value !== null && !tooHigh && whenError === null
  const unit = prettyUnit(stock.unit)

  function submit(e: React.FormEvent) {
    e.preventDefault()
    if (!valid || value === null) { setTouched(true); return }
    add.mutate({ entity: stock.entity, resource: stock.resource, t: when, level: value }, { onSuccess: onClose })
  }

  return (
    <Dialog title={t('stock.gauge.title')} onClose={onClose}>
      <form className="dialog-body stock-form" onSubmit={submit} noValidate>
        <p className="muted">{t('stock.gauge.intro')}</p>
        {stocks.length > 1 ? <StockSelect id={ids.stock} stocks={stocks} value={stockKey} onChange={setStockKey} /> : <p><strong>{stock.entity_name}</strong></p>}
        <div className="form-field">
          <label htmlFor={ids.when}>{t('stock.form.when')}</label>
          <input id={ids.when} type="datetime-local" value={when} max={nowLocal} onChange={(e) => setWhen(e.target.value)}
            aria-invalid={touched && whenError !== null} />
          {touched && whenError && <div className="field-error">{t(whenError === 'future' ? 'stock.err.future_instant' : 'stock.form.whenRequired')}</div>}
        </div>
        <div className="form-field">
          <label htmlFor={ids.level}>{t('stock.gauge.level', { unit })}</label>
          <span className="refill-input">
            <input id={ids.level} inputMode="decimal" autoComplete="off" value={level} data-autofocus aria-invalid={touched && !valid}
              onChange={(e) => setLevel(e.target.value)} />
            <span className="refill-unit">{unit}</span>
          </span>
          {stock.capacity !== null && <div className="field-hint">{t('stock.gauge.capacity', { capacity: fmtNumber(stock.capacity), unit })}</div>}
          {touched && value === null && <div className="field-error">{t('stock.gauge.levelInvalid')}</div>}
          {touched && tooHigh && <div className="field-error">{t('stock.err.level_above_capacity')}</div>}
        </div>
        {add.error && <SubmitError error={add.error} />}
        <div className="refill-actions">
          <button type="submit" className="btn btn-solid" disabled={add.isPending}>{t('stock.gauge.save')}</button>
          <button type="button" className="btn" disabled={add.isPending} onClick={onClose}>{t('common.cancel')}</button>
        </div>
      </form>
    </Dialog>
  )
}
