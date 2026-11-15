import { Pencil } from 'lucide-react'
import { useState } from 'react'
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
import { useRefills } from './hooks'
import { PriceForm } from './PriceForm'
import { lastKnownPrice, pendingRefills, sortRefills } from './model'

const STATUS_KEYS: Record<RefillStatus, TKey> = {
  pending: 'refill.status.pending',
  priced: 'refill.status.priced',
  dismissed: 'refill.status.dismissed',
}

/**
 * Tous les pleins de citerne détectés et leur prix : ceux à chiffrer en tête, avec le formulaire ; les autres restent corrigeables.
 * Affiché sur l'écran Coûts (où se trouvent les gestionnaires, qui n'ont pas accès à l'Administration des comptes), sous l'avertissement
 * des heures sans tarif, et repliable. Rien ne s'affiche s'il n'y a jamais eu de plein.
 */
export function RefillList({ timezone }: { timezone: string }) {
  const t = useT()
  const editable = canEditPrices(useAuth().state)
  const q = useRefills(true)
  const [open, setOpen] = useState<number | null>(null)
  const rows = q.data ? sortRefills(q.data.rows) : []
  const pending = q.data ? pendingRefills(q.data.rows).length : 0
  const currency = q.data?.meta.currency ?? 'EUR'
  if (q.isLoading || (q.data && rows.length === 0)) return null

  // Synthèse sur une ligne quand la rubrique est repliée : ce qui attend un prix, sinon le nombre de pleins et leur montant.
  const priced = rows.filter((r) => r.status === 'priced')
  const summary = pending > 0
    ? t('refill.list.pending', { n: pending })
    : priced.length > 0 ? t('refill.sum.done', { n: priced.length, amount: fmtMoney(priced.reduce((a, r) => a + (r.total_price ?? 0), 0), currency) }) : undefined

  const pill = pending > 0 ? <span className="badge status-pending">{t('refill.list.pending', { n: pending })}</span> : null
  return (
    <Collapsible id="costs-refills" className="table-card" summary={pill ?? summary} actions={pill} title={t('refill.list.title')}>
      <p className="muted">{t('refill.list.subtitle')}</p>
      {q.isError && <p className="form-error" role="alert"><ErrorText error={q.error} /></p>}
      {rows.length > 0 && (
        <div className="refill-scroll">
          <table className="users-table refill-table">
            <thead>
              <tr>
                <th scope="col">{t('refill.col.when')}</th>
                <th scope="col">{t('refill.col.tank')}</th>
                <th scope="col" className="num">{t('refill.col.quantity')}</th>
                <th scope="col" className="num">{t('refill.col.price')}</th>
                <th scope="col" className="num">{t('refill.col.total')}</th>
                <th scope="col">{t('refill.col.status')}</th>
                <th scope="col"><span className="sr-only">{t('admin.col.actions')}</span></th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <RefillRow key={r.id} r={r} currency={currency} timezone={timezone} editable={editable} open={open === r.id}
                  lastPrice={lastKnownPrice(rows, r.resource)} onOpen={() => setOpen(r.id)} onClose={() => setOpen(null)} />
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Collapsible>
  )
}

function RefillRow({ r, currency, timezone, editable, open, lastPrice, onOpen, onClose }: {
  r: Refill; currency: string; timezone: string; editable: boolean; open: boolean; lastPrice: number | null; onOpen: () => void; onClose: () => void
}) {
  const t = useT()
  return (
    <>
      <tr className={`user-row-tr refill-row is-${r.status}`}>
        <td data-label={t('refill.col.when')} className="cell-name"><strong>{fmtInstant(r.t, timezone)}</strong></td>
        <td data-label={t('refill.col.tank')}>{r.entity_name}</td>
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
            </div>
          )}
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
