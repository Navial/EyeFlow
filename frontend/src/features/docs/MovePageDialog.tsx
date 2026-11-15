import { useState, type FormEvent } from 'react'
import type { DocPage, DocRow } from '../../api/types'
import { Dialog } from '../../components/Dialog'
import { ErrorText } from '../../components/ErrorText'
import { useT } from '../../i18n'
import { useMoveDoc } from './hooks'
import { descendantsOf } from './model'
import { ParentSelect } from './ParentSelect'

/** Change le parent d'une page (la page prend la dernière place parmi ses nouvelles sœurs). L'ordre se règle ensuite en glissant dans l'arbre. */
export function MovePageDialog({ page, title, rows, onClose, onMoved }: { page: DocPage; title: string; rows: readonly DocRow[]; onClose: () => void; onMoved: () => void }) {
  const t = useT()
  const move = useMoveDoc()
  const [parent, setParent] = useState<number | null>(page.parent_id)
  const blocked = new Set([page.id, ...descendantsOf(rows, page.id)])
  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    if (parent === page.parent_id) { onClose(); return }
    move.mutate({ id: page.id, parent_id: parent }, { onSuccess: onMoved })
  }
  return (
    <Dialog title={t('docs.move.title', { title })} onClose={onClose} dismissOnBackdrop={false}>
      <form className="modal-form" onSubmit={onSubmit}>
        <div className="modal-body">
          <ParentSelect id="doc-move-parent" label={t('docs.move.parent')} rows={rows} value={parent} onChange={setParent} excluded={blocked} />
        </div>
        <footer className="modal-foot">
          {move.error && <div className="form-error" role="alert"><b><ErrorText error={move.error} /></b></div>}
          <div className="modal-actions">
            <button type="button" className="btn" onClick={onClose}>{t('docs.cancel')}</button>
            <button type="submit" className="btn btn-solid" disabled={move.isPending}>{t('docs.move.apply')}</button>
          </div>
        </footer>
      </form>
    </Dialog>
  )
}
