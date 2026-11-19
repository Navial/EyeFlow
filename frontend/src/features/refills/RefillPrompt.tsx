import { X } from 'lucide-react'
import { useState } from 'react'
import { useResources } from '../../api/queries'
import { useAuth } from '../../auth/AuthContext'
import { canEditPrices } from '../../auth/model'
import { Icon } from '../../components/Icon'
import { useT } from '../../i18n'
import { resourceIcon } from '../../lib/icons'
import { fmtQty } from '../../lib/format'
import { fmtInstant } from '../admin/model'
import { useRefills } from './hooks'
import { PriceForm } from './PriceForm'
import { lastKnownPrice, loadSnoozed, nextPrompt, refillKey, saveSnoozed } from './model'

/**
 * Fenêtre orange, discrète, de la vue Usine : un plein (citerne, silo... : tout stock livré) vient d'être détecté, quel prix ? L'icône est celle de la ressource reçue. Elle ne bloque rien (pas de fenêtre
 * modale, rien n'est masqué sauf un coin du diagramme), se ferme avec « Plus tard » (la question revient à la prochaine ouverture de
 * l'application) et ne s'affiche qu'à ceux qui peuvent chiffrer (`finance.edit`).
 */
export function RefillPrompt({ timezone }: { timezone: string }) {
  const t = useT()
  const allowed = canEditPrices(useAuth().state)
  const q = useRefills(allowed)
  const resources = useResources().data
  const [snoozed, setSnoozed] = useState(loadSnoozed)
  const rows = q.data?.rows ?? []
  const prompt = allowed ? nextPrompt(rows, snoozed) : null
  if (!prompt) return null
  const { refill, others } = prompt
  const later = () => setSnoozed((prev) => {
    const next = new Set(prev).add(refillKey(refill))
    saveSnoozed(next)
    return next
  })

  return (
    <aside className="refill-toast" role="region" aria-live="polite" aria-label={t(refill.kind === 'delivery' ? 'refill.prompt.deliveryTitle' : 'refill.prompt.title', { stock: refill.entity_name })}>
      <div className="refill-toast-head">
        <span className="refill-toast-ico"><Icon icon={resourceIcon(resources?.find((r) => r.code === refill.resource) ?? { category: 'utility' })} size={18} /></span>
        <strong>{t(refill.kind === 'delivery' ? 'refill.prompt.deliveryTitle' : 'refill.prompt.title', { stock: refill.entity_name })}</strong>
        <button type="button" className="icon-btn refill-toast-x" onClick={later} aria-label={t('refill.later')} title={t('refill.later')}><Icon icon={X} size={15} /></button>
      </div>
      <p className="refill-toast-body">
        {t(refill.kind === 'delivery' ? 'refill.prompt.deliveryBody' : 'refill.prompt.body', { quantity: fmtQty(refill.quantity, refill.unit), when: fmtInstant(refill.t, timezone) })}
      </p>
      {/* `key` : une autre demande repart d'un formulaire vide */}
      <PriceForm key={refillKey(refill)} refill={refill} currency={q.data?.meta.currency ?? 'EUR'} lastPrice={lastKnownPrice(rows, refill.resource)}
        onCancel={later} cancelLabel="later" compact />
      {others > 0 && <p className="refill-toast-more muted">{t('refill.prompt.more', { n: others })}</p>}
    </aside>
  )
}
