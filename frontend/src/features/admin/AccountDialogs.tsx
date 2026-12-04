import { Check, Copy, LogOut } from 'lucide-react'
import { useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from 'react'
import type { AdminSession, AdminUser, RoleInfo } from '../../api/authTypes'
import { useAuth } from '../../auth/AuthContext'
import { AuthErrorText } from '../../auth/AuthErrorText'
import { roleLabel } from '../../auth/labels'
import { MAX_NAME } from '../../auth/model'
import { Dialog } from '../../components/Dialog'
import { Notice, TextField } from '../../components/Form'
import { Icon } from '../../components/Icon'
import { LANGS, LANG_NAMES, useT, type Lang, type TKey } from '../../i18n'
import { copyText, selectContents } from '../../lib/clipboard'
import {
  useAccountSessions, useCreateAccount, useDeleteAccount, useRevokeSessions, useSaveAccount,
} from './hooks'
import {
  accountProblems, buildAccountPatch, buildAlertBody, canDeleteAccount, deleteConfirmMatches, fmtInstant, needsSelfDemotionConfirm, parseUserAgent,
  revokesOwnSession, sortSessions, type AccountDraft, type AlertChoice, type SeverityChoice,
} from './model'

// ----------------------------------------------------------------------------- mot de passe temporaire (affiché une seule fois)
export function TempPasswordDialog({ user, password, onClose }: { user: AdminUser; password: string; onClose: () => void }) {
  const t = useT()
  const code = useRef<HTMLElement>(null)
  const [copied, setCopied] = useState<'idle' | 'ok' | 'failed'>('idle')
  useEffect(() => { selectContents(code.current) }, [])

  async function copy() {
    const ok = await copyText(password)
    setCopied(ok ? 'ok' : 'failed')
    if (!ok) selectContents(code.current)       // presse-papiers refusé : le mot de passe reste sélectionné, Ctrl+C suffit
  }

  return (
    <Dialog title={t('admin.temp.title', { name: user.display_name })} onClose={onClose} dismissOnBackdrop={false}>
      <div className="dialog-body">
        <p>{t('admin.temp.intro', { name: user.display_name })}</p>
        <div className="temp-box">
          <code ref={code} className="temp-pass" tabIndex={0} aria-label={t('admin.temp.label')}>{password}</code>
          <button type="button" className="btn btn-primary" onClick={() => { void copy() }} data-autofocus>
            <Icon icon={copied === 'ok' ? Check : Copy} size={16} />{copied === 'ok' ? t('admin.temp.copied') : t('admin.temp.copy')}
          </button>
        </div>
        {copied === 'failed' && <Notice tone="info">{t('admin.temp.copyFailed')}</Notice>}
        <Notice tone="info">{t('admin.temp.once')}</Notice>
        <div className="dialog-actions">
          <button type="button" className="btn" onClick={onClose}>{t('common.close')}</button>
        </div>
      </div>
    </Dialog>
  )
}

// ----------------------------------------------------------------------------- champs communs
/** Liste déroulante étiquetée, dans le style des champs de formulaire de l'administration. */
function SelectField({ label, value, onChange, children, hint, disabled }: {
  label: string; value: string; onChange: (v: string) => void; children: ReactNode; hint?: ReactNode; disabled?: boolean
}) {
  const id = useId()
  return (
    <div className="form-field">
      <label htmlFor={id}>{label}</label>
      <select id={id} value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)} aria-describedby={hint ? `${id}-hint` : undefined}>{children}</select>
      {hint && <div className="field-hint" id={`${id}-hint`}>{hint}</div>}
    </div>
  )
}

function RoleOptions({ roles, current }: { roles: RoleInfo[]; current?: string }) {
  const t = useT()
  const list = current && !roles.some((r) => r.code === current) ? [...roles, { code: current, label: current, permissions: [] }] : roles
  return <>{list.map((r) => <option key={r.code} value={r.code}>{roleLabel(t, r.code, r.label)}</option>)}</>
}

function ServerNotice({ error }: { error: unknown }) {
  if (!error) return null
  return <Notice tone="error"><AuthErrorText error={error} context="admin" /></Notice>
}

// ----------------------------------------------------------------------------- créer un compte
export function CreateAccountDialog({ roles, onClose, onCreated }: {
  roles: RoleInfo[]
  onClose: () => void
  onCreated: (user: AdminUser, temporaryPassword: string) => void
}) {
  const t = useT()
  const create = useCreateAccount()
  const [draft, setDraft] = useState<AccountDraft>({ email: '', name: '', role: roles.some((r) => r.code === 'viewer') ? 'viewer' : roles[0]?.code ?? 'viewer' })
  const [language, setLanguage] = useState<'' | Lang>('')
  const [attempted, setAttempted] = useState(false)
  const problems = accountProblems(draft, MAX_NAME)

  function submit(e: FormEvent) {
    e.preventDefault()
    setAttempted(true)
    if (problems.length > 0 || create.isPending) return
    create.mutate(
      { email: draft.email.trim(), display_name: draft.name.trim(), role: draft.role, ...(language ? { language } : {}) },
      { onSuccess: (res) => onCreated(res.user, res.temporary_password) },
    )
  }

  return (
    <Dialog title={t('admin.create.title')} onClose={onClose} dismissOnBackdrop={false}>
      <form className="dialog-body" onSubmit={submit} noValidate>
        <p className="muted">{t('admin.create.intro')}</p>
        <TextField label={t('admin.col.email')} type="email" value={draft.email} autoComplete="off" onChange={(email) => setDraft((d) => ({ ...d, email }))}
          error={attempted && problems.includes('email') ? t('auth.error.invalid_email') : undefined} />
        <TextField label={t('admin.edit.name')} value={draft.name} autoComplete="off" onChange={(name) => setDraft((d) => ({ ...d, name }))}
          error={attempted && problems.includes('name') ? t('auth.error.invalid_display_name', { max: MAX_NAME }) : undefined} />
        <SelectField label={t('admin.col.role')} value={draft.role} onChange={(role) => setDraft((d) => ({ ...d, role }))}>
          <RoleOptions roles={roles} />
        </SelectField>
        <SelectField label={t('admin.create.language')} value={language} onChange={(v) => setLanguage(v as '' | Lang)} hint={t('admin.create.languageHint')}>
          <option value="">{t('admin.create.languageNone')}</option>
          {LANGS.map((l) => <option key={l} value={l}>{LANG_NAMES[l]}</option>)}
        </SelectField>
        <ServerNotice error={create.error} />
        <div className="dialog-actions">
          <button type="button" className="btn" onClick={onClose} disabled={create.isPending}>{t('common.cancel')}</button>
          <button type="submit" className="btn btn-primary" disabled={create.isPending}>{t('admin.create.submit')}</button>
        </div>
      </form>
    </Dialog>
  )
}

// ----------------------------------------------------------------------------- modifier un compte
const ALERT_EMAIL_LABEL: Record<AlertChoice, TKey> = { keep: 'admin.edit.alerts.keep', on: 'admin.edit.alerts.on', off: 'admin.edit.alerts.off' }
const SEVERITY_LABEL: Record<SeverityChoice, TKey> = {
  keep: 'admin.edit.severity.keep', info: 'alerts.severity.info', warning: 'alerts.severity.warning', critical: 'alerts.severity.critical',
}

export function EditAccountDialog({ user, roles, onClose, onSaved, onDeleted }: {
  user: AdminUser
  roles: RoleInfo[]
  onClose: () => void
  onSaved: (user: AdminUser) => void
  onDeleted: (user: AdminUser) => void
}) {
  const t = useT()
  const auth = useAuth()
  const me = auth.user
  const save = useSaveAccount()
  const [draft, setDraft] = useState<AccountDraft>({ email: user.email, name: user.display_name, role: user.role })
  const [alertEmail, setAlertEmail] = useState<AlertChoice>('keep')
  const [severity, setSeverity] = useState<SeverityChoice>('keep')
  const [attempted, setAttempted] = useState(false)
  const [askDemote, setAskDemote] = useState(false)
  const problems = accountProblems(draft, MAX_NAME)
  const patch = buildAccountPatch(user, draft)
  const alerts = buildAlertBody(alertEmail, severity)
  const dirty = Object.keys(patch).length > 0 || alerts !== null
  const demotesSelf = patch.role !== undefined && needsSelfDemotionConfirm(me?.id, user, patch.role)

  function submit(e: FormEvent) {
    e.preventDefault()
    setAttempted(true)
    if (problems.length > 0 || !dirty || save.isPending) return
    if (demotesSelf && !askDemote) { setAskDemote(true); return }
    save.mutate({ id: user.id, patch, alerts }, {
      onSuccess: async () => {
        if (me && me.id === user.id) await auth.refresh()           // son propre rôle ou nom a pu changer
        if (demotesSelf) window.location.hash = '/usine'             // plus administrateur : la page se ferme
        onSaved({ ...user, display_name: patch.display_name ?? user.display_name })
      },
    })
  }

  return (
    <Dialog title={t('admin.edit.title', { name: user.display_name })} onClose={onClose} dismissOnBackdrop={false}>
      <form className="dialog-body" onSubmit={submit} noValidate>
        <TextField label={t('admin.edit.name')} value={draft.name} autoComplete="off" onChange={(name) => setDraft((d) => ({ ...d, name }))}
          error={attempted && problems.includes('name') ? t('auth.error.invalid_display_name', { max: MAX_NAME }) : undefined} />
        <TextField label={t('admin.col.email')} type="email" value={draft.email} autoComplete="off" onChange={(email) => setDraft((d) => ({ ...d, email }))}
          error={attempted && problems.includes('email') ? t('auth.error.invalid_email') : undefined}
          hint={me?.id === user.id ? undefined : t('admin.edit.emailHint')} />
        <SelectField label={t('admin.col.role')} value={draft.role} onChange={(role) => { setDraft((d) => ({ ...d, role })); setAskDemote(false) }}>
          <RoleOptions roles={roles} current={user.role} />
        </SelectField>

        <fieldset className="admin-fieldset">
          <legend>{t('admin.edit.alerts.title')}</legend>
          <p className="muted field-hint">{t('admin.edit.alerts.note')}</p>
          <SelectField label={t('admin.edit.alerts.email')} value={alertEmail} onChange={(v) => setAlertEmail(v as AlertChoice)}>
            {(['keep', 'on', 'off'] as const).map((c) => <option key={c} value={c}>{t(ALERT_EMAIL_LABEL[c])}</option>)}
          </SelectField>
          <SelectField label={t('admin.edit.alerts.severity')} value={severity} onChange={(v) => setSeverity(v as SeverityChoice)}>
            {(['keep', 'info', 'warning', 'critical'] as const).map((c) => <option key={c} value={c}>{t(SEVERITY_LABEL[c])}</option>)}
          </SelectField>
        </fieldset>

        {askDemote && demotesSelf && <Notice tone="error">{t('admin.confirm.demoteSelf')}</Notice>}
        <ServerNotice error={save.error} />
        <div className="dialog-actions">
          <button type="button" className="btn" onClick={onClose} disabled={save.isPending}>{t('common.cancel')}</button>
          <button type="submit" className={`btn ${askDemote && demotesSelf ? 'btn-danger' : 'btn-primary'}`} disabled={save.isPending || !dirty}>
            {askDemote && demotesSelf ? t('common.confirm') : t('admin.edit.save')}
          </button>
        </div>
      </form>
      {canDeleteAccount(user, me?.id) && <DeleteZone user={user} onDeleted={() => onDeleted(user)} />}
    </Dialog>
  )
}

/** Zone sensible : supprimer un compte désactivé, en retapant son e-mail. Le serveur refuse aussi un compte actif ou soi-même. */
function DeleteZone({ user, onDeleted }: { user: AdminUser; onDeleted: () => void }) {
  const t = useT()
  const del = useDeleteAccount()
  const [typed, setTyped] = useState('')
  const ok = deleteConfirmMatches(user.email, typed)
  function submit(e: FormEvent) {
    e.preventDefault()
    if (!ok || del.isPending) return
    del.mutate({ id: user.id, confirm: typed.trim() }, { onSuccess: onDeleted })
  }
  return (
    <form className="dialog-body admin-danger" onSubmit={submit} noValidate aria-labelledby="admin-danger-title">
      <h3 id="admin-danger-title">{t('admin.delete.title')}</h3>
      <p>{t('admin.delete.text', { name: user.display_name })}</p>
      <TextField label={t('admin.delete.label', { email: user.email })} value={typed} autoComplete="off" onChange={setTyped} />
      <ServerNotice error={del.error} />
      <div className="dialog-actions">
        <button type="submit" className="btn btn-danger" disabled={!ok || del.isPending}>{t('admin.delete.submit')}</button>
      </div>
    </form>
  )
}

// ----------------------------------------------------------------------------- sessions
export function SessionsDialog({ user, timezone, onClose }: { user: AdminUser; timezone: string; onClose: () => void }) {
  const t = useT()
  const me = useAuth().user
  const q = useAccountSessions(user.id)
  const revoke = useRevokeSessions(user.id)
  const [confirming, setConfirming] = useState<string | 'all' | null>(null)
  const sessions = q.data ? sortSessions(q.data) : []
  const ownAccount = me?.id === user.id

  function go(target: string | 'all') {
    revoke.mutate(target, { onSettled: () => setConfirming(null) })
  }

  return (
    <Dialog title={t('admin.sessions.title', { name: user.display_name })} onClose={onClose}>
      <div className="dialog-body">
        <p className="muted">{t('admin.sessions.intro', { name: user.display_name })}</p>
        {q.isError && !q.data && (
          <Notice tone="error">
            <AuthErrorText error={q.error} context="admin" />{' '}
            <button type="button" className="link-btn" onClick={() => { void q.refetch() }}>{t('auth.retry')}</button>
          </Notice>
        )}
        {q.isLoading && <p className="muted">{t('app.loading.title')}</p>}
        {q.data && sessions.length === 0 && <p className="muted">{t('admin.sessions.none')}</p>}
        {sessions.length > 0 && (
          <ul className="session-list">
            {sessions.map((s) => (
              <SessionRow key={s.id} s={s} timezone={timezone} busy={revoke.isPending} confirming={confirming === s.id}
                warnSelf={revokesOwnSession(sessions, s.id, ownAccount)} onAsk={() => setConfirming(s.id)} onCancel={() => setConfirming(null)} onConfirm={() => go(s.id)} />
            ))}
          </ul>
        )}
        <ServerNotice error={revoke.error} />
        {sessions.length > 0 && (
          confirming === 'all' ? (
            <div className="confirm session-confirm" role="group" aria-label={t('admin.sessions.confirmAll', { name: user.display_name })}>
              <p>{t('admin.sessions.confirmAll', { name: user.display_name })}</p>
              {revokesOwnSession(sessions, 'all', ownAccount) && <Notice tone="error">{t('admin.sessions.warnSelf')}</Notice>}
              <div className="row-actions">
                <button type="button" className="btn btn-danger" disabled={revoke.isPending} onClick={() => go('all')} autoFocus>{t('common.confirm')}</button>
                <button type="button" className="btn" disabled={revoke.isPending} onClick={() => setConfirming(null)}>{t('common.cancel')}</button>
              </div>
            </div>
          ) : (
            <div className="dialog-actions">
              <button type="button" className="btn" onClick={() => setConfirming('all')} disabled={revoke.isPending}>
                <Icon icon={LogOut} size={15} />{t('admin.sessions.revokeAll')}
              </button>
            </div>
          )
        )}
        <div className="dialog-actions">
          <button type="button" className="btn" onClick={onClose} data-autofocus>{t('common.close')}</button>
        </div>
      </div>
    </Dialog>
  )
}

function SessionRow({ s, timezone, busy, confirming, warnSelf, onAsk, onCancel, onConfirm }: {
  s: AdminSession; timezone: string; busy: boolean; confirming: boolean; warnSelf: boolean
  onAsk: () => void; onCancel: () => void; onConfirm: () => void
}) {
  const t = useT()
  const { browser, system } = parseUserAgent(s.user_agent)
  const device = t('admin.sessions.device', { browser: browser ?? t('admin.sessions.unknown'), system: system ?? t('admin.sessions.unknown') })
  return (
    <li className={`session${s.current ? ' is-current' : ''}`}>
      <div className="session-main">
        <p className="session-device">
          <strong>{device}</strong>
          {s.current && <span className="tag">{t('admin.sessions.current')}</span>}
        </p>
        <p className="muted session-meta">
          <span>{t('admin.sessions.ip', { ip: s.ip || '—' })}</span>
          <span>{t('admin.sessions.lastSeen', { when: fmtInstant(s.last_seen_at ?? s.created_at, timezone) })}</span>
          <span>{t('admin.sessions.started', { when: fmtInstant(s.created_at, timezone) })}</span>
        </p>
      </div>
      {confirming ? (
        <div className="confirm" role="group" aria-label={t('admin.sessions.confirmOne')}>
          <p>{t('admin.sessions.confirmOne')}</p>
          {warnSelf && <Notice tone="error">{t('admin.sessions.warnSelf')}</Notice>}
          <div className="row-actions">
            <button type="button" className="btn btn-danger btn-sm" disabled={busy} onClick={onConfirm} autoFocus>{t('common.confirm')}</button>
            <button type="button" className="btn btn-sm" disabled={busy} onClick={onCancel}>{t('common.cancel')}</button>
          </div>
        </div>
      ) : (
        <button type="button" className="btn btn-sm" disabled={busy} onClick={onAsk}><Icon icon={LogOut} size={15} />{t('admin.sessions.revoke')}</button>
      )}
    </li>
  )
}
