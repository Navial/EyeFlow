import { Pencil, Plus, Trash2 } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { useAuth } from '../../auth/AuthContext'
import { canEditPrices } from '../../auth/model'
import { ErrorText } from '../../components/ErrorText'
import { Collapsible } from '../../components/Collapsible'
import { Icon } from '../../components/Icon'
import { useT } from '../../i18n'
import type { TKey } from '../../i18n/core'
import type { Refill, RefillStatus } from '../../api/types'
import { fmtMoney, fmtQty, fmtUnitPrice } from '../../lib/format'
import { fmtInstant } from '../admin/model'
import { useDeleteDelivery, useRefills, useStocks } from './hooks'
import { PriceForm } from './PriceForm'
import { DeliveryDialog } from './StockForms'
import { filterRefills, lastKnownPrice, pendingRefills, refillKey, refillStocks, sortRefills, type RefillFilter } from './model'

const STATUS_KEYS: Record<RefillStatus, TKey> = {
  pending: 'refill.status.pending',
  priced: 'refill.status.priced',
  dismissed: 'refill.status.dismissed',
}

/**
 * Tous les pleins détectés (tout stock livré : citerne, silo...) ET les livraisons saisies à la main (stock sans capteur de niveau, ou livraison que le capteur
 * n'a pas vue), avec leur prix : ceux à chiffrer en tête, avec le formulaire ; les autres restent corrigeables. « Saisir une livraison » ouvre le formulaire de saisie.
 * Affiché sur l'écran Prix, section « Pleins et livraisons » (ancre `#/prix?section=pleins`, où mène le rappel de l'écran Facture), et repliable.
 * Rien ne s'affiche s'il n'y a ni remplissage ni stock où saisir une livraison. `reveal` : la section est demandée par l'adresse,
 * elle s'ouvre et défile jusqu'à l'écran une fois chargée.
 */
export function RefillList({ timezone, reveal = false }: { timezone: string; reveal?: boolean }) {
  const t = useT()
  const editable = canEditPrices(useAuth().state)
  const q = useRefills(true)
  const [open, setOpen] = useState<string | null>(null)
  const [entering, setEntering] = useState(false)
  const stocks = useStocks(editable).data?.rows.filter((s) => s.delivered) ?? []
  const [filter, setFilter] = useState<RefillFilter>({ stock: null, status: null })
  const all = q.data ? sortRefills(q.data.rows) : []
  const rows = filterRefills(all, filter)
  const pending = q.data ? pendingRefills(q.data.rows).length : 0
  const currency = q.data?.meta.currency ?? 'EUR'
  const canEnter = editable && stocks.length > 0
  const anchor = useRef<HTMLDivElement>(null)
  const shown = !q.isLoading && !(q.data && all.length === 0 && !canEnter)
  // Défile une seule fois par demande (la liste est relue chaque minute : on ne ramène pas la personne en arrière).
  const scrolled = useRef(false)
  useEffect(() => {
    if (!reveal) { scrolled.current = false; return }
    if (!shown || scrolled.current || !anchor.current) return
    scrolled.current = true
    const calm = typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches
    anchor.current.scrollIntoView({ behavior: calm ? 'auto' : 'smooth', block: 'start' })
  }, [reveal, shown])
  if (!shown) return null

  // Synthèse sur une ligne quand la rubrique est repliée : ce qui attend un prix, sinon le nombre de pleins et leur montant.
  const priced = all.filter((r) => r.status === 'priced')
  const summary = pending > 0
    ? t('refill.list.pending', { n: pending })
    : priced.length > 0 ? t('refill.sum.done', { n: priced.length, amount: fmtMoney(priced.reduce((a, r) => a + (r.total_price ?? 0), 0), currency) }) : undefined

  const pill = pending > 0 ? <span className="badge status-pending">{t('refill.list.pending', { n: pending })}</span> : null
  return (
    <div id="prix-pleins" ref={anchor} className="refill-section">
      <Collapsible id="prices-refills" className="table-card" summary={pill ?? summary} actions={pill} title={t('refill.list.title')} reveal={reveal}>
        <p className="muted">{t('refill.list.subtitle')}</p>
        {q.isError && <p className="form-error" role="alert"><ErrorText error={q.error} /></p>}
        {canEnter && (
          <div className="refill-toolbar">
            <button type="button" className="btn" onClick={() => setEntering(true)}><Icon icon={Plus} size={14} />{t('stock.delivery.button')}</button>
          </div>
        )}
        {entering && <DeliveryDialog stocks={stocks} currency={currency} timezone={timezone} onClose={() => setEntering(false)} />}
        {all.length > 0 && (
          <div className="refill-filters" role="group" aria-label={t('refill.filter.label')}>
            <label>{t('refill.col.stock')}
              <select value={filter.stock ?? ''} onChange={(e) => setFilter((f) => ({ ...f, stock: e.target.value || null }))}>
                <option value="">{t('refill.filter.all')}</option>
                {refillStocks(all).map((s) => <option key={s.entity} value={s.entity}>{s.name}</option>)}
              </select>
            </label>
            <label>{t('refill.col.status')}
              <select value={filter.status ?? ''} onChange={(e) => setFilter((f) => ({ ...f, status: (e.target.value || null) as RefillStatus | null }))}>
                <option value="">{t('refill.filter.all')}</option>
                {(Object.keys(STATUS_KEYS) as RefillStatus[]).map((k) => <option key={k} value={k}>{t(STATUS_KEYS[k])}</option>)}
              </select>
            </label>
          </div>
        )}
        {all.length === 0 && !q.isError && <p className="muted">{t('refill.list.empty')}</p>}
        {all.length > 0 && rows.length === 0 && <p className="muted">{t('refill.filter.none')}</p>}
        {rows.length > 0 && (
          <div className="refill-scroll">
            <table className="users-table refill-table">
              <thead>
                <tr>
                  <th scope="col">{t('refill.col.when')}</th>
                  <th scope="col">{t('refill.col.stock')}</th>
                  <th scope="col" className="num">{t('refill.col.quantity')}</th>
                  <th scope="col" className="num">{t('refill.col.price')}</th>
                  <th scope="col" className="num">{t('refill.col.total')}</th>
                  <th scope="col">{t('refill.col.status')}</th>
                  <th scope="col"><span className="sr-only">{t('admin.col.actions')}</span></th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <RefillRow key={refillKey(r)} r={r} currency={currency} timezone={timezone} editable={editable} open={open === refillKey(r)}
                    lastPrice={lastKnownPrice(all, r.resource)} onOpen={() => setOpen(refillKey(r))} onClose={() => setOpen(null)} />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Collapsible>
    </div>
  )
}

function RefillRow({ r, currency, timezone, editable, open, lastPrice, onOpen, onClose }: {
  r: Refill; currency: string; timezone: string; editable: boolean; open: boolean; lastPrice: number | null; onOpen: () => void; onClose: () => void
}) {
  const t = useT()
  const remove = useDeleteDelivery()
  const [confirming, setConfirming] = useState(false)
  return (
    <>
      <tr className={`user-row-tr refill-row is-${r.status}`}>
        <td data-label={t('refill.col.when')} className="cell-name"><strong>{fmtInstant(r.t, timezone)}</strong></td>
        <td data-label={t('refill.col.stock')}>
          {r.entity_name}
          {r.kind === 'delivery' && !r.simulated && <span className="tag" title={r.entered_by ? t('refill.kind.enteredBy', { name: r.entered_by }) : undefined}>{t('refill.kind.delivery')}</span>}
          {r.kind === 'delivery' && r.simulated && <span className="tag" title={t('refill.simulated.hint')}>{t('refill.kind.delivery')}</span>}
        </td>
        <td data-label={t('refill.col.quantity')} className="num">{fmtQty(r.quantity, r.unit)}</td>
        <td data-label={t('refill.col.price')} className="num">
          {r.unit_price === null ? <span className="muted">—</span> : fmtUnitPrice(r.unit_price, currency, r.unit)}
          {r.simulated && r.status === 'priced' && <span className="tag" title={t('refill.simulated.hint')}>{t('refill.simulated')}</span>}
        </td>
        <td data-label={t('refill.col.total')} className="num">{r.total_price === null ? <span className="muted">—</span> : fmtMoney(r.total_price, currency)}</td>
        <td data-label={t('refill.col.status')}><span className={`badge refill-badge is-${r.status}`}>{t(STATUS_KEYS[r.status])}</span></td>
        <td className="cell-actions">
          {editable && !open && (
            <div className="row-actions">
              <button type="button" className={`btn btn-sm${r.status === 'pending' ? ' btn-solid' : ''}`} onClick={onOpen}>
                {r.status === 'pending' ? t('refill.action.price') : <><Icon icon={Pencil} size={14} />{t('refill.action.edit')}</>}
              </button>
              {r.kind === 'delivery' && (confirming ? (
                <>
                  <button type="button" className="btn btn-sm btn-danger" disabled={remove.isPending} onClick={() => remove.mutate({ entity: r.entity, id: r.id })}>{t('refill.delete.confirm')}</button>
                  <button type="button" className="link-btn" disabled={remove.isPending} onClick={() => setConfirming(false)}>{t('common.cancel')}</button>
                </>
              ) : (
                <button type="button" className="btn btn-sm" onClick={() => setConfirming(true)} title={t('refill.delete.hint')}><Icon icon={Trash2} size={14} />{t('refill.delete')}</button>
              ))}
            </div>
          )}
          {remove.error && <p className="form-error" role="alert"><ErrorText error={remove.error} /></p>}
        </td>
      </tr>
      {open && (
        <tr className="refill-edit-tr">
          <td colSpan={7}>
            <PriceForm refill={r} currency={currency} lastPrice={lastPrice} onDone={onClose} onCancel={onClose} compact />
          </td>
        </tr>
      )}
    </>
  )
}
