import { Trash2 } from 'lucide-react'
import { useState } from 'react'
import { ApiError } from '../../api/client'
import { useDeleteConfig, type DeleteKind } from '../../api/queries'
import { Icon } from '../../components/Icon'
import { Notice } from '../../components/Form'
import { useT, type TKey } from '../../i18n'
import { ConfirmDialog } from '../sources/ConfirmDialog'
import type { Notice as SavedNotice } from './EditContext'

const EFFECT: Record<DeleteKind, TKey> = {
  resources: 'edit.delete.effect.resource', zones: 'edit.delete.effect.zone', entities: 'edit.delete.effect.entity', flows: 'edit.delete.effect.flow',
}
/** Ce qui bloque, selon l'élément : le serveur refuse (409 `in_use`) et nomme les éléments concernés. */
const IN_USE: Record<DeleteKind, TKey> = {
  resources: 'edit.delete.inUse.resource', zones: 'edit.delete.inUse.zone', entities: 'edit.delete.inUse.flow', flows: 'edit.delete.inUse.flow',
}

/** Bouton « Supprimer » d'un élément du projet et sa confirmation. `flows` : trajets des flux qui partent avec lui (équipement). */
export function DeleteItem({ kind, code, name, flows = [], onDeleted }: {
  kind: DeleteKind; code: string; name: string; flows?: string[]; onDeleted: (n: SavedNotice) => void
}) {
  const t = useT()
  const [open, setOpen] = useState(false)
  const remove = useDeleteConfig()
  const blocked = remove.error instanceof ApiError && remove.error.code === 'in_use' ? remove.error.errors : null
  const close = () => { setOpen(false); remove.reset() }
  // La promesse, pas `mutate(…, { onSuccess })` : la fiche de l'élément supprimé peut disparaître avant la réponse, et React Query n'appellerait plus la suite.
  const confirm = () => remove.mutateAsync({ kind, code }).then((r) => { close(); onDeleted({ title: t('edit.delete.done', { name }), lines: r.warnings }) }, () => undefined)
  return (
    <>
      <button type="button" className="btn btn-delete" onClick={() => setOpen(true)}><Icon icon={Trash2} size={14} /> {t('edit.delete')}</button>
      {open && (
        <ConfirmDialog title={t('edit.delete.title', { name })} confirmLabel={t('edit.delete')} pending={remove.isPending} error={blocked ? null : remove.error}
          onClose={close} onConfirm={() => void confirm()}>
          <p>{t(EFFECT[kind])}</p>
          {flows.length > 0 && <><p>{t('edit.delete.flows', { n: flows.length })}</p><ul className="edit-delete-list">{flows.map((f) => <li key={f}>{f}</li>)}</ul></>}
          {blocked && <Notice tone="error">{t(IN_USE[kind])}<ul className="edit-delete-list">{blocked.map((b) => <li key={b}>{b}</li>)}</ul></Notice>}
        </ConfirmDialog>
      )}
    </>
  )
}
