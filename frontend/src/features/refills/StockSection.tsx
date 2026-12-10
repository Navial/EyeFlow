import { Plus, Trash2 } from 'lucide-react'
import { useState } from 'react'
import type { StorageLevel } from '../../api/types'
import { useAuth } from '../../auth/AuthContext'
import { canEditPrices, canSeeCosts } from '../../auth/model'
import { ErrorText } from '../../components/ErrorText'
import { Icon } from '../../components/Icon'
import { useT } from '../../i18n'
import { fmtNumber, fmtQty, prettyUnit } from '../../lib/format'
import { fmtInstant } from '../admin/model'
import { ConsistencySection } from './Consistency'
import { refillsHref } from '../../state/route'
import { useDeleteGauge, useGauges, useRefills, useStocks, useStockState } from './hooks'
import { pendingCount } from './model'
import { DeliveryDialog, GaugeDialog } from './StockForms'

/**
 * Niveau d'un stock dans le panneau de détail, selon la façon dont il est connu :
 * capteur de niveau (valeur relevée), déduit (« ≈ » : dernier relevé de jauge + livraisons - sorties mesurées) ou calculé (stock rempli par un équipement).
 * Un stock livré sans capteur ni relevé de jauge n'a PAS de niveau : on le dit et on propose de saisir un relevé.
 * « Saisir une livraison » et « Saisir un relevé de jauge » sont réservés à `finance.edit`.
 */
export function StockSection({ entity, storage, unit, timezone, currency }: {
  entity: string; storage: StorageLevel; unit: string; timezone: string; currency: string
}) {
  const t = useT()
  const auth = useAuth().state
  const editable = canEditPrices(auth)
  const state = useStockState(entity, storage.resource).data
  const toPrice = pendingCount(useRefills(editable).data?.rows ?? [], entity)
  const info = useStocks(editable).data?.rows.find((s) => s.entity === entity && s.resource === storage.resource)
  const [dialog, setDialog] = useState<'delivery' | 'gauge' | null>(null)
  const source = storage.source ?? (storage.measured ? 'sensor' : 'computed')
  const u = prettyUnit(unit)

  // Stock rempli par un équipement et sans niveau calculé : rien à dire (comme avant).
  if (source === 'computed' && storage.level === null) return null

  // Niveau estimé (« ≈ ») : d'où il part (dernier niveau du capteur ou relevé de jauge) et, capteur muet, ce qu'il faut faire.
  const sensorState = info?.sensor_state ?? state?.sensor_state ?? null
  const silent = source === 'sensor' && sensorState === 'silent'
  const sinceWhen = storage.since ? fmtInstant(storage.since, timezone) : null
  const sinceKey = storage.base === 'sensor' ? 'panel.storage.sinceSensor' : 'panel.storage.since'
  let level: React.ReactNode = null
  let note: React.ReactNode = null
  if (storage.level !== null) {
    level = <div className="big-number">{storage.estimated ? '≈ ' : ''}{fmtQty(storage.level, unit)}</div>
    const capacity = { capacity: fmtNumber(storage.capacity ?? 0), unit: u }
    if (source === 'sensor' && !storage.estimated) {
      note = (
        <p className="muted">
          {t('panel.storage.capacityMeasured', capacity)}
          {state?.sensor?.model ? ` ${t('panel.storage.sensorModel', { model: state.sensor.model })}` : ''}
        </p>
      )
    } else if (source === 'sensor' || source === 'deduced') {
      note = (
        <>
          <p className="muted">{t(source === 'sensor' ? 'panel.storage.capacityEstimatedSensor' : 'panel.storage.capacityDeduced', capacity)}</p>
          {sinceWhen && <p className="muted">{t(sinceKey, { when: sinceWhen })}</p>}
          {silent && <p className="muted">{t('panel.storage.sensorSilent')}</p>}
        </>
      )
    } else {
      note = <p className="muted">{t('panel.storage.capacity', capacity)}</p>
    }
  } else if (source === 'sensor' || source === 'deduced') {
    // Pas de niveau : déduction interrompue par des mesures manquantes, capteur jamais reçu, ou aucun point de départ.
    const key = storage.since ? 'panel.storage.interrupted'
      : source === 'sensor' ? (sensorState === 'never' ? 'panel.storage.sensorNever' : 'panel.storage.noReading')
      : 'panel.storage.noGauge'
    note = <p className="muted">{t(key)}</p>
  }
  // Un relevé de jauge se saisit sur un stock déduit, ou sur un stock à capteur quand le capteur est muet ou n'a jamais transmis.
  const canGauge = info?.mode === 'deduced' || (info?.mode === 'sensor' && info.sensor_state !== 'ok')

  return (
    <>
      <section className="panel-sec stock-sec">
        <h3>{t('panel.storage.title')}</h3>
        {level}
        {note}
        {(source === 'deduced' || storage.estimated) && state?.last_delivery && (
          <p className="muted">{t('panel.storage.lastDelivery', { quantity: fmtQty(state.last_delivery.quantity, unit), when: fmtInstant(state.last_delivery.t, timezone) })}</p>
        )}
        {editable && toPrice > 0 && (
          <p className="stock-pending"><span className="badge status-pending">{t('refill.stockLine', { n: toPrice })}</span> <a href={refillsHref()}>{t('refill.stockLine.open')}</a></p>
        )}
        {editable && info && (
          <div className="stock-actions">
            {info.delivered && (
              <button type="button" className="btn btn-sm" onClick={() => setDialog('delivery')}><Icon icon={Plus} size={14} />{t('stock.delivery.button')}</button>
            )}
            {canGauge && (
              <button type="button" className={`btn btn-sm${storage.level === null ? ' btn-solid' : ''}`} onClick={() => setDialog('gauge')}>
                <Icon icon={Plus} size={14} />{t('stock.gauge.button')}
              </button>
            )}
          </div>
        )}
        {(source === 'deduced' || source === 'sensor') && canSeeCosts(auth) && <GaugeList entity={entity} resource={storage.resource} unit={unit} timezone={timezone} editable={editable} />}
      </section>
      {(source === 'sensor' || source === 'deduced') && (
        <ConsistencySection entity={entity} resource={storage.resource} unit={unit} deduced={source === 'deduced'} timezone={timezone} />
      )}
      {dialog === 'delivery' && info && <DeliveryDialog stocks={[info]} currency={currency} timezone={timezone} onClose={() => setDialog(null)} />}
      {dialog === 'gauge' && info && <GaugeDialog stocks={[info]} timezone={timezone} onClose={() => setDialog(null)} />}
    </>
  )
}

/** Derniers relevés de jauge du stock ; celui qu'on a saisi par erreur se supprime (deux clics). */
function GaugeList({ entity, resource, unit, timezone, editable }: { entity: string; resource: string; unit: string; timezone: string; editable: boolean }) {
  const t = useT()
  const q = useGauges(entity, resource, true)
  const remove = useDeleteGauge()
  const [confirming, setConfirming] = useState<number | null>(null)
  const rows = q.data?.rows.slice(0, 4) ?? []
  if (rows.length === 0) return null
  return (
    <div className="gauge-list">
      <h4>{t('stock.gauge.recent')}</h4>
      <ul>
        {rows.map((g) => (
          <li key={g.id}>
            <span>{fmtInstant(g.t, timezone)} · <strong>{fmtQty(g.level, unit)}</strong>{g.simulated && <span className="tag" title={t('stock.gauge.simulated.hint')}>{t('refill.simulated')}</span>}</span>
            {editable && (confirming === g.id ? (
              <span className="row-actions">
                <button type="button" className="btn btn-sm btn-danger" disabled={remove.isPending}
                  onClick={() => remove.mutate({ entity, id: g.id }, { onSettled: () => setConfirming(null) })}>{t('refill.delete.confirm')}</button>
                <button type="button" className="link-btn" onClick={() => setConfirming(null)}>{t('common.cancel')}</button>
              </span>
            ) : (
              <button type="button" className="icon-btn" onClick={() => setConfirming(g.id)} aria-label={t('stock.gauge.delete')} title={t('stock.gauge.delete')}><Icon icon={Trash2} size={14} /></button>
            ))}
          </li>
        ))}
      </ul>
      {remove.error && <p className="form-error" role="alert"><ErrorText error={remove.error} /></p>}
    </div>
  )
}
