import { useState, type FormEvent } from 'react'
import { useAckAlert } from '../../api/alerts'
import type { AlertRow } from '../../api/alertTypes'
import { Dialog } from '../../components/Dialog'
import { useT } from '../../i18n'
import { ServerError } from '../sources/ConfirmDialog'
import { alertText } from './messages'
import { SeverityBadge } from './parts'

export const COMMENT_MAX = 500

/** Fenêtre d'acquittement : rappelle l'alerte, commentaire facultatif (ce qui est fait, pourquoi on laisse). Se ferme quand le serveur a accepté. */
export function AckDialog({ alert, onClose }: { alert: AlertRow; onClose: () => void }) {
  const t = useT()
  const ack = useAckAlert()
  const [comment, setComment] = useState('')
  const submit = (e: FormEvent) => {
    e.preventDefault()
    ack.mutate({ id: alert.id, comment: comment.trim() }, { onSuccess: onClose })
  }
  return (
    <Dialog title={t('alerts.ack.title')} onClose={onClose}>
      <form className="dialog-body al-ack" onSubmit={submit}>
        <p className="al-ack-alert"><SeverityBadge severity={alert.severity} /> <b>{alertText(alert)}</b></p>
        <p className="muted">{t('alerts.ack.text')}</p>
        <div className="form-field">
          <label htmlFor={`ack-comment-${alert.id}`}>{t('alerts.ack.comment')}</label>
          <textarea id={`ack-comment-${alert.id}`} rows={3} maxLength={COMMENT_MAX} value={comment} placeholder={t('alerts.ack.commentHint')}
            onChange={(e) => setComment(e.target.value)} data-autofocus />
        </div>
        <ServerError error={ack.error} />
        <div className="al-actions">
          <button type="submit" className="btn btn-solid" disabled={ack.isPending}>{ack.isPending ? t('alerts.ack.sending') : t('alerts.ack.confirm')}</button>
          <button type="button" className="btn" onClick={onClose} disabled={ack.isPending}>{t('edit.cancel')}</button>
        </div>
      </form>
    </Dialog>
  )
}
