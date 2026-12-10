import { Plus } from 'lucide-react'
import { useId, useState, type FormEvent, type ReactNode } from 'react'
import type { AlertSeverity } from '../../../api/alertTypes'
import { useAddRecipient, useAlertRecipients, useEditRecipient, useRemoveRecipient, type AlertRecipient, type RecipientLanguage } from '../../../api/notifications'
import { AuthErrorText } from '../../../auth/AuthErrorText'
import { ErrorText } from '../../../components/ErrorText'
import { Notice } from '../../../components/Form'
import { Icon } from '../../../components/Icon'
import { LANG_NAMES, LANGS } from '../../../i18n/core'
import { useT } from '../../../i18n'
import { SEVERITIES, SEVERITY_KEY } from '../../alerts/model'
import { useAdminUsers } from '../hooks'
import { addableAccounts, cleanEmail, EMAIL_MAX, isDormant, sortRecipients } from './model'

const DEFAULT_SEVERITY: AlertSeverity = 'warning'

function SeveritySelect({ id, value, onChange, label }: { id?: string; value: AlertSeverity; onChange: (v: AlertSeverity) => void; label?: string }) {
  const t = useT()
  return (
    <select id={id} value={value} aria-label={label} onChange={(e) => onChange(e.target.value as AlertSeverity)}>
      {[...SEVERITIES].reverse().map((s) => <option key={s} value={s}>{t(SEVERITY_KEY[s])}</option>)}
    </select>
  )
}

function LanguageSelect({ id, value, onChange, label }: { id?: string; value: RecipientLanguage; onChange: (v: RecipientLanguage) => void; label?: string }) {
  return (
    <select id={id} value={value} aria-label={label} onChange={(e) => onChange(e.target.value as RecipientLanguage)}>
      {LANGS.map((l) => <option key={l} value={l}>{LANG_NAMES[l]}</option>)}
    </select>
  )
}

function Field({ label, htmlFor, children }: { label: string; htmlFor: string; children: ReactNode }) {
  return <div className="form-field"><label htmlFor={htmlFor}>{label}</label>{children}</div>
}

/**
 * Onglet « Notifications » : qui reçoit, par e-mail, les nouvelles alertes de l'usine. Réservé à `users.manage`.
 * Un destinataire est un compte actif ou une adresse libre, avec une gravité minimale ; les modifications sont journalisées par le serveur.
 */
export function NotificationsSection() {
  const t = useT()
  const q = useAlertRecipients()
  const recipients = q.data?.recipients ?? []
  return (
    <div className="admin-section">
      {q.data && !q.data.smtp_configured && (
        <Notice tone="info">{t('admin.notif.smtpOff')}</Notice>
      )}
      <section className="admin-card" aria-labelledby="nt-list-title">
        <h3 id="nt-list-title">{t('admin.notif.title')}</h3>
        <p className="muted">{t('admin.notif.intro')}</p>
        {q.isError && !q.data ? (
          <div role="alert"><p className="form-error"><ErrorText error={q.error} /></p><button type="button" className="btn" onClick={() => { void q.refetch() }}>{t('auth.retry')}</button></div>
        ) : !q.data ? (
          <p className="muted">{t('admin.notif.loading')}</p>
        ) : recipients.length === 0 ? (
          <p className="muted">{t('admin.notif.none')}</p>
        ) : (
          <RecipientsTable recipients={sortRecipients(recipients)} />
        )}
      </section>
      {q.data && <AddCard recipients={recipients} />}
    </div>
  )
}

function RecipientsTable({ recipients }: { recipients: AlertRecipient[] }) {
  const t = useT()
  const edit = useEditRecipient()
  const remove = useRemoveRecipient()
  const [asking, setAsking] = useState<number | null>(null)
  return (
    <>
      {edit.isError && <Notice tone="error"><AuthErrorText error={edit.error} context="admin" /></Notice>}
      {remove.isError && <Notice tone="error"><AuthErrorText error={remove.error} context="admin" /></Notice>}
      <div className="fx-scroll">
        <table className="users-table nt-table">
          <thead>
            <tr>
              <th scope="col">{t('admin.notif.col.recipient')}</th>
              <th scope="col">{t('admin.notif.col.min')}</th>
              <th scope="col">{t('admin.notif.col.language')}</th>
              <th scope="col"><span className="sr-only">{t('admin.col.actions')}</span></th>
            </tr>
          </thead>
          <tbody>
            {recipients.map((r) => (
              <tr key={r.id} className={isDormant(r) ? 'sn-revoked' : undefined}>
                <td>
                  {r.kind === 'account' ? r.name : r.email}
                  <span className="sn-model muted">{r.kind === 'account' ? `${t('admin.notif.kind.account')} · ${r.email}` : t('admin.notif.kind.email')}</span>
                  {isDormant(r) && <span className="prov-badge sn-state is-muted">{t('admin.notif.dormant')}</span>}
                </td>
                <td>
                  <SeveritySelect value={r.min_severity} label={t('admin.notif.minFor', { name: r.name ?? r.email })}
                    onChange={(min_severity) => edit.mutate({ id: r.id, body: { min_severity } })} />
                </td>
                <td>
                  {r.kind === 'email' && r.language
                    ? <LanguageSelect value={r.language} label={t('admin.notif.langFor', { name: r.email })} onChange={(language) => edit.mutate({ id: r.id, body: { language } })} />
                    : r.language ? LANG_NAMES[r.language] : <span className="muted">{t('admin.notif.langDefault')}</span>}
                </td>
                <td className="cell-actions">
                  {asking === r.id ? (
                    <div className="confirm" role="group" aria-label={t('admin.notif.confirm', { name: r.name ?? r.email })}>
                      <p>{t('admin.notif.confirm', { name: r.name ?? r.email })}</p>
                      <div className="row-actions">
                        <button type="button" className="btn btn-danger" disabled={remove.isPending} autoFocus
                          onClick={() => remove.mutate(r.id, { onSettled: () => setAsking(null) })}>{t('common.confirm')}</button>
                        <button type="button" className="btn" disabled={remove.isPending} onClick={() => setAsking(null)}>{t('common.cancel')}</button>
                      </div>
                    </div>
                  ) : (
                    <button type="button" className="btn btn-sm" onClick={() => setAsking(r.id)}>{t('admin.notif.remove')}</button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  )
}

type Kind = 'account' | 'email'

function AddCard({ recipients }: { recipients: AlertRecipient[] }) {
  const t = useT()
  const add = useAddRecipient()
  const users = useAdminUsers(true)
  const ids = { kind: useId(), account: useId(), email: useId(), lang: useId(), sev: useId() }
  const [kind, setKind] = useState<Kind>('account')
  const [account, setAccount] = useState('')
  const [email, setEmail] = useState('')
  const [language, setLanguage] = useState<RecipientLanguage>('fr')
  const [severity, setSeverity] = useState<AlertSeverity>(DEFAULT_SEVERITY)
  const accounts = addableAccounts(users.data ?? [], recipients)
  const cleaned = cleanEmail(email)
  const ready = kind === 'account' ? account !== '' : cleaned !== null

  function submit(e: FormEvent) {
    e.preventDefault()
    if (!ready || add.isPending) return
    const body = kind === 'account' ? { user_id: Number(account), min_severity: severity } : { email: cleaned as string, language, min_severity: severity }
    add.mutate(body, { onSuccess: () => { setAccount(''); setEmail('') } })
  }
  return (
    <section className="admin-card" aria-labelledby="nt-add-title">
      <h3 id="nt-add-title">{t('admin.notif.add.title')}</h3>
      <form className="sn-new" onSubmit={submit} noValidate>
        <Field label={t('admin.notif.add.kind')} htmlFor={ids.kind}>
          <select id={ids.kind} value={kind} onChange={(e) => setKind(e.target.value as Kind)}>
            <option value="account">{t('admin.notif.kind.account')}</option>
            <option value="email">{t('admin.notif.kind.email')}</option>
          </select>
        </Field>
        {kind === 'account' ? (
          <Field label={t('admin.notif.add.account')} htmlFor={ids.account}>
            <select id={ids.account} value={account} onChange={(e) => setAccount(e.target.value)} disabled={accounts.length === 0}>
              <option value="">{accounts.length === 0 ? t('admin.notif.add.noAccount') : t('admin.notif.add.pick')}</option>
              {accounts.map((u) => <option key={u.id} value={u.id}>{u.display_name} ({u.email})</option>)}
            </select>
          </Field>
        ) : (
          <>
            <Field label={t('admin.notif.add.email')} htmlFor={ids.email}>
              <input id={ids.email} type="email" value={email} maxLength={EMAIL_MAX} autoComplete="off" placeholder={t('admin.notif.add.emailPh')} onChange={(e) => setEmail(e.target.value)} />
            </Field>
            <Field label={t('admin.notif.add.language')} htmlFor={ids.lang}><LanguageSelect id={ids.lang} value={language} onChange={setLanguage} /></Field>
          </>
        )}
        <Field label={t('admin.notif.col.min')} htmlFor={ids.sev}><SeveritySelect id={ids.sev} value={severity} onChange={setSeverity} /></Field>
        <button type="submit" className="btn btn-primary" disabled={!ready || add.isPending}><Icon icon={Plus} size={16} />{t('admin.notif.add.submit')}</button>
      </form>
      <p className="muted field-hint">{t('admin.notif.minHint')}</p>
      {add.isError && <Notice tone="error"><AuthErrorText error={add.error} context="admin" /></Notice>}
    </section>
  )
}
