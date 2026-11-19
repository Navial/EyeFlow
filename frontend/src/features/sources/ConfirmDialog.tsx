import type { ReactNode } from 'react'
import { ApiError } from '../../api/client'
import { Dialog } from '../../components/Dialog'
import { ErrorText } from '../../components/ErrorText'
import { Notice } from '../../components/Form'
import { useT } from '../../i18n'

/** Erreur d'une écriture : message de la langue courante, détail du serveur en petit, et la liste d'erreurs de validation (422) si elle existe. */
export function ServerError({ error }: { error: unknown }) {
  if (!error) return null
  const list = error instanceof ApiError ? error.errors : []
  return (
    <Notice tone="error">
      <ErrorText error={error} />
      {list.length > 0 && <ul className="src-errlist">{list.map((e) => <li key={e}>{e}</li>)}</ul>}
    </Notice>
  )
}

/** Confirmation dans la page (pas de window.confirm) : texte clair, bouton d'action nommé, erreur du serveur affichée sous le texte. */
export function ConfirmDialog({ title, children, confirmLabel, pending, error, onConfirm, onClose }: {
  title: string
  children: ReactNode
  confirmLabel: string
  pending: boolean
  error: unknown
  onConfirm: () => void
  onClose: () => void
}) {
  const t = useT()
  return (
    <Dialog title={title} onClose={onClose}>
      <div className="dialog-body src-confirm">
        {children}
        <ServerError error={error} />
        <div className="dialog-actions">
          <button type="button" className="btn" disabled={pending} onClick={onClose} data-autofocus>{t('common.cancel')}</button>
          <button type="button" className="btn btn-danger" disabled={pending} onClick={onConfirm}>{confirmLabel}</button>
        </div>
      </div>
    </Dialog>
  )
}
