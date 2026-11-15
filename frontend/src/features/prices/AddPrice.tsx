import { useState } from 'react'
import { useResources } from '../../api/queries'
import { Dialog } from '../../components/Dialog'
import { useT } from '../../i18n'
import { usePricingResource } from './hooks'
import { VersionDialog } from './VersionDialog'

/** « Ajouter > Prix » : on choisit la ressource, puis l'assistant habituel (où, rythme, formulaire). */
export function AddPrice({ onClose, resource }: { onClose: () => void; resource?: string }) {
  const t = useT()
  const resources = useResources().data ?? []
  const [code, setCode] = useState<string | null>(resource ?? null)
  const [pick, setPick] = useState('')
  const detail = usePricingResource(code)
  const chosen = pick || resources[0]?.code || ''

  if (code !== null && detail.data && detail.data.resource.code === code) {
    return <VersionDialog data={detail.data} mode={{ type: 'new', line: null }} onClose={onClose} />
  }
  if (code !== null && resource !== undefined) return null   // ressource imposée : l'assistant s'ouvre dès que ses données arrivent
  return (
    <Dialog title={t('prices.addPick.title')} onClose={onClose}>
      <form className="pd-body" onSubmit={(e) => { e.preventDefault(); if (chosen) setCode(chosen) }}>
        <p className="muted">{t('prices.addPick.text')}</p>
        <div className="form-field">
          <label htmlFor="pd-res">{t('prices.addPick.resource')}</label>
          <select id="pd-res" value={chosen} onChange={(e) => setPick(e.target.value)} data-autofocus>
            {resources.map((r) => <option key={r.code} value={r.code}>{r.name}</option>)}
          </select>
        </div>
        <div className="refill-actions">
          <button type="submit" className="btn btn-solid" disabled={!chosen || code !== null}>{t('common.next')}</button>
          <button type="button" className="btn" onClick={onClose}>{t('common.cancel')}</button>
        </div>
      </form>
    </Dialog>
  )
}
