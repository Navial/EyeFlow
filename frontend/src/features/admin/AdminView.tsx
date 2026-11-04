import { useQueryClient } from '@tanstack/react-query'
import { Ban, Check, Copy, KeyRound, Search, UserCheck, X } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import * as api from '../../api/auth'
import type { AccountStatus, AdminUser, RoleInfo } from '../../api/authTypes'
import { ApiError } from '../../api/client'
import { adminAccess } from '../../auth/model'
import { useAuth } from '../../auth/AuthContext'
import { AuthErrorText } from '../../auth/AuthErrorText'
import { KNOWN_ROLES, permissionLabel, roleLabel } from '../../auth/labels'
import { RoleBadge } from '../../auth/UserMenu'
import { Dialog } from '../../components/Dialog'
import { ErrorText } from '../../components/ErrorText'
import { Notice } from '../../components/Form'
import { Icon } from '../../components/Icon'
import { useT } from '../../i18n'
import type { TKey } from '../../i18n/core'
import { copyText, selectContents } from '../../lib/clipboard'
import { RefillList } from '../refills/RefillList'
import { ADMIN_USERS_KEY, useAdminRoles, useAdminUsers } from './hooks'
import {
  STATUS_FILTERS, filterUsers, fmtInstant, needsSelfDemotionConfirm, pendingUsers, sortUsers, statusCounts,
  type ConfirmAction, type StatusFilter,
} from './model'

const STATUS_KEYS: Record<AccountStatus, TKey> = {
  pending: 'admin.status.pending',
  active: 'admin.status.active',
  disabled: 'admin.status.disabled',
}
const FILTER_KEYS: Record<StatusFilter, TKey> = {
  all: 'admin.filter.all',
  pending: 'admin.status.pending',
  active: 'admin.status.active',
  disabled: 'admin.status.disabled',
}

type Flash =
  | { tone: 'success'; key: TKey; params: Record<string, string> }
  | { tone: 'error'; error: unknown }

/** Confirmation en cours : sur quelle ligne (`scope` : carte de la demande ou ligne du tableau), quelle action. */
interface Pending { id: number; action: ConfirmAction; scope: 'req' | 'row'; role?: string }

export function AdminView({ timezone }: { timezone: string }) {
  const t = useT()
  const { state } = useAuth()
  const access = adminAccess(state)
  if (access === 'auth-off') {
    return (
      <div className="fullmsg">
        <h2>{t('admin.authOff.title')}</h2>
        <p>{t('admin.authOff.text')}</p>
      </div>
    )
  }
  if (access === 'denied') {
    return (
      <div className="fullmsg" role="alert">
        <h2>{t('admin.denied.title')}</h2>
        <p>{t('admin.denied.text')}</p>
        <div><a className="btn" href="#/usine">{t('admin.denied.back')}</a></div>
      </div>
    )
  }
  return <AdminPage timezone={timezone} />
}

function StatusBadge({ status }: { status: AccountStatus }) {
  const t = useT()
  return <span className={`badge status-${status}`}>{t(STATUS_KEYS[status])}</span>
}

function AdminPage({ timezone }: { timezone: string }) {
  const t = useT()
  const auth = useAuth()
  const me = auth.user
  const qc = useQueryClient()
  const usersQ = useAdminUsers(true)
  const rolesQ = useAdminRoles(true)
  const [flash, setFlash] = useState<Flash | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [confirm, setConfirm] = useState<Pending | null>(null)
  const [secret, setSecret] = useState<{ user: AdminUser; password: string } | null>(null)
  const [filter, setFilter] = useState<StatusFilter>('all')
  const [query, setQuery] = useState('')

  // Un message de réussite disparaît seul ; une erreur reste jusqu'à ce qu'on la ferme.
  useEffect(() => {
    if (flash?.tone !== 'success') return
    const id = window.setTimeout(() => setFlash(null), 7000)
    return () => window.clearTimeout(id)
  }, [flash])

  const users = usersQ.data
  const pending = useMemo(() => pendingUsers(users ?? []), [users])
  const counts = useMemo(() => statusCounts(users ?? []), [users])
  const shown = useMemo(() => sortUsers(filterUsers(users ?? [], filter, query)), [users, filter, query])
  const roles: RoleInfo[] = useMemo(
    () => rolesQ.data ?? KNOWN_ROLES.map((code) => ({ code, label: code, permissions: [] })),
    [rolesQ.data],
  )

  /** Envoie une action, puis relit la liste (même en cas d'erreur « compte introuvable / état invalide » : la liste a changé sous nos pieds). */
  async function run(key: string, job: () => Promise<void>, success?: { key: TKey; params: Record<string, string> }): Promise<boolean> {
    setBusy(key)
    setFlash(null)
    try {
      await job()
      if (success) setFlash({ tone: 'success', ...success })
      return true
    } catch (error) {
      setFlash({ tone: 'error', error })
      if (error instanceof ApiError && error.code === 'forbidden') void auth.refresh()
      return false
    } finally {
      setBusy(null)
      setConfirm(null)
      void qc.invalidateQueries({ queryKey: ADMIN_USERS_KEY })
    }
  }

  const approve = (u: AdminUser) => run(`${u.id}:approve`, async () => { await api.approveUser(u.id) }, { key: 'admin.notice.approved', params: { name: u.display_name } })
  const reject = (u: AdminUser) => run(`${u.id}:reject`, () => api.rejectUser(u.id), { key: 'admin.notice.rejected', params: { name: u.display_name } })
  const setStatus = (u: AdminUser, status: 'active' | 'disabled') =>
    run(`${u.id}:status`, async () => { await api.patchUser(u.id, { status }) },
      { key: status === 'active' ? 'admin.notice.enabled' : 'admin.notice.disabled', params: { name: u.display_name } })
  const reset = (u: AdminUser) => run(`${u.id}:reset`, async () => { setSecret({ user: u, password: await api.resetPassword(u.id) }) })
  async function setRole(u: AdminUser, role: string) {
    const done = await run(`${u.id}:role`, async () => { await api.patchUser(u.id, { role }) },
      { key: 'admin.notice.role', params: { name: u.display_name, role: roleLabel(t, role, roles.find((r) => r.code === role)?.label) } })
    if (done && me && me.id === u.id && role !== 'admin') {
      await auth.refresh()                    // plus administrateur : la page se ferme (message « accès refusé »)
      window.location.hash = '/usine'
    }
  }

  const askRole = (u: AdminUser, role: string) => {
    if (role === u.role) return
    if (needsSelfDemotionConfirm(me?.id, u, role)) setConfirm({ id: u.id, action: 'demote-self', scope: 'row', role })
    else void setRole(u, role)
  }

  const cancel = () => setConfirm(null)
  const ctx: RowContext = { t, timezone, me: me?.id, roles, busy, confirm, setConfirm, cancel, approve, reject, setStatus, reset, askRole, setRole }

  return (
    <div className="admin" aria-labelledby="admin-title">
      <div className="admin-head">
        <div>
          <h2 id="admin-title" tabIndex={-1}>{t('admin.title')}</h2>
          <p className="muted">{t('admin.subtitle')}</p>
        </div>
      </div>

      {flash && (
        <Notice tone={flash.tone === 'success' ? 'success' : 'error'} onDismiss={() => setFlash(null)} dismissLabel={t('common.dismiss')}>
          {flash.tone === 'success' ? t(flash.key, flash.params) : <AuthErrorText error={flash.error} context="admin" />}
        </Notice>
      )}

      {usersQ.isError && !users && (
        <Notice tone="error">
          <ErrorText error={usersQ.error} />{' '}
          <button type="button" className="link-btn" onClick={() => { void usersQ.refetch() }}>{t('auth.retry')}</button>
        </Notice>
      )}
      {usersQ.isLoading && <p className="muted">{t('app.loading.title')}</p>}

      {users && (
        <>
          <section className="admin-card" aria-labelledby="pending-title">
            <h3 id="pending-title">
              {t('admin.pending.title')}
              {pending.length > 0 && <span className="count-badge" aria-label={t('admin.pending.count', { n: pending.length })}>{pending.length}</span>}
            </h3>
            {pending.length === 0 ? (
              <p className="muted">{t('admin.pending.none')}</p>
            ) : (
              <ul className="req-list">
                {pending.map((u) => (
                  <li key={u.id} className="req">
                    <div className="req-who">
                      <strong>{u.display_name}</strong>
                      <span className="muted req-email">{u.email}</span>
                      <span className="muted req-when">{t('admin.pending.requested', { when: fmtInstant(u.created_at, timezone) })}</span>
                    </div>
                    <RowActions u={u} ctx={ctx} scope="req" />
                  </li>
                ))}
              </ul>
            )}
          </section>

          <RefillList timezone={timezone} titleId="refills-title" />

          <section className="admin-card" aria-labelledby="users-title">
            <div className="admin-card-head">
              <h3 id="users-title">{t('admin.users.title')}<span className="muted count-plain">{counts.all}</span></h3>
              <div className="admin-filters">
                <label className="search-box">
                  <Icon icon={Search} size={15} />
                  <input type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder={t('admin.users.search')} aria-label={t('admin.users.search')} />
                </label>
                <div className="seg" role="group" aria-label={t('admin.filter.label')}>
                  {STATUS_FILTERS.map((f) => (
                    <button key={f} type="button" className={f === filter ? 'is-on' : ''} aria-pressed={f === filter} onClick={() => setFilter(f)}>
                      {t(FILTER_KEYS[f])} <span className="seg-n">{counts[f]}</span>
                    </button>
                  ))}
                </div>
              </div>
            </div>

            {shown.length === 0 ? (
              <p className="muted">{t('admin.users.none')}</p>
            ) : (
              <table className="users-table">
                <thead>
                  <tr>
                    <th scope="col">{t('admin.col.name')}</th>
                    <th scope="col">{t('admin.col.email')}</th>
                    <th scope="col">{t('admin.col.role')}</th>
                    <th scope="col">{t('admin.col.status')}</th>
                    <th scope="col">{t('admin.col.lastLogin')}</th>
                    <th scope="col"><span className="sr-only">{t('admin.col.actions')}</span></th>
                  </tr>
                </thead>
                <tbody>
                  {shown.map((u) => <UserRow key={u.id} u={u} ctx={ctx} />)}
                </tbody>
              </table>
            )}
          </section>

          {rolesQ.data && (
          <section className="admin-card" aria-labelledby="roles-title">
            <h3 id="roles-title">{t('admin.roles.title')}</h3>
            <p className="muted">{t('admin.roles.note')}</p>
            <ul className="role-list">
              {rolesQ.data.map((r) => (
                <li key={r.code}>
                  <RoleBadge role={r.code} label={r.label} />
                  <span className="role-perms">
                    {r.permissions.length ? r.permissions.map((p) => permissionLabel(t, p)).join(' · ') : t('admin.roles.noPermissions')}
                  </span>
                </li>
              ))}
            </ul>
          </section>
          )}
        </>
      )}

      {secret && (
        <TempPasswordDialog user={secret.user} password={secret.password} onClose={() => {
          setSecret(null)
          // Le bouton qui avait ouvert la fenêtre a été remplacé entre-temps : le focus revient au titre de la page (pas perdu dans <body>).
          window.setTimeout(() => document.getElementById('admin-title')?.focus(), 0)
        }} />
      )}
    </div>
  )
}

// ----------------------------------------------------------------------------- lignes et actions
interface RowContext {
  t: ReturnType<typeof useT>
  timezone: string
  me: number | undefined
  roles: RoleInfo[]
  busy: string | null
  confirm: Pending | null
  setConfirm: (p: Pending | null) => void
  cancel: () => void
  approve: (u: AdminUser) => Promise<boolean>
  reject: (u: AdminUser) => Promise<boolean>
  setStatus: (u: AdminUser, s: 'active' | 'disabled') => Promise<boolean>
  reset: (u: AdminUser) => Promise<boolean>
  askRole: (u: AdminUser, role: string) => void
  setRole: (u: AdminUser, role: string) => Promise<void>
}

function UserRow({ u, ctx }: { u: AdminUser; ctx: RowContext }) {
  const { t } = ctx
  const isMe = ctx.me === u.id
  const options = ctx.roles.some((r) => r.code === u.role) ? ctx.roles : [...ctx.roles, { code: u.role, label: u.role, permissions: [] }]
  const roleBusy = ctx.busy === `${u.id}:role`
  return (
    <tr className={`user-row-tr status-${u.status}`}>
      <td data-label={t('admin.col.name')} className="cell-name">
        <strong>{u.display_name}</strong>
        {isMe && <span className="tag">{t('admin.you')}</span>}
        {u.must_change_password && u.status === 'active' && <span className="tag tag-warn" title={t('admin.tag.temporaryHint')}>{t('admin.tag.temporary')}</span>}
      </td>
      <td data-label={t('admin.col.email')} className="cell-email">{u.email}</td>
      <td data-label={t('admin.col.role')}>
        <select value={u.role} disabled={roleBusy || u.status === 'pending'} aria-label={t('admin.role.of', { name: u.display_name })}
          onChange={(e) => ctx.askRole(u, e.target.value)}>
          {options.map((r) => <option key={r.code} value={r.code}>{roleLabel(t, r.code, r.label)}</option>)}
        </select>
      </td>
      <td data-label={t('admin.col.status')}><StatusBadge status={u.status} /></td>
      <td data-label={t('admin.col.lastLogin')} className="cell-date">{u.last_login_at ? fmtInstant(u.last_login_at, ctx.timezone) : <span className="muted">{t('admin.never')}</span>}</td>
      <td className="cell-actions"><RowActions u={u} ctx={ctx} scope="row" /></td>
    </tr>
  )
}

/** Boutons d'une ligne, ou la question de confirmation (dans la page : pas de window.confirm). */
function RowActions({ u, ctx, scope }: { u: AdminUser; ctx: RowContext; scope: 'req' | 'row' }) {
  const { t } = ctx
  const asking = ctx.confirm?.id === u.id && ctx.confirm.scope === scope ? ctx.confirm : null
  const isBusy = !!ctx.busy && ctx.busy.startsWith(`${u.id}:`)

  if (asking) {
    const text: Record<ConfirmAction, TKey> = {
      reject: 'admin.confirm.reject',
      disable: 'admin.confirm.disable',
      reset: 'admin.confirm.reset',
      'demote-self': 'admin.confirm.demoteSelf',
    }
    const go = () => {
      if (asking.action === 'reject') void ctx.reject(u)
      else if (asking.action === 'disable') void ctx.setStatus(u, 'disabled')
      else if (asking.action === 'reset') void ctx.reset(u)
      else if (asking.role) void ctx.setRole(u, asking.role)
    }
    return (
      <div className="confirm" role="group" aria-label={t(text[asking.action], { name: u.display_name })}>
        <p>{t(text[asking.action], { name: u.display_name })}</p>
        <div className="row-actions">
          <button type="button" className="btn btn-danger" onClick={go} disabled={isBusy} autoFocus>{t('common.confirm')}</button>
          <button type="button" className="btn" onClick={ctx.cancel} disabled={isBusy}>{t('common.cancel')}</button>
        </div>
      </div>
    )
  }

  if (u.status === 'pending') {
    return (
      <div className="row-actions">
        <button type="button" className="btn btn-primary btn-sm" disabled={isBusy} onClick={() => { void ctx.approve(u) }}>
          <Icon icon={Check} size={15} />{t('admin.action.approve')}
        </button>
        <button type="button" className="btn btn-sm" disabled={isBusy} onClick={() => ctx.setConfirm({ id: u.id, action: 'reject', scope })}>
          <Icon icon={X} size={15} />{t('admin.action.reject')}
        </button>
      </div>
    )
  }
  return (
    <div className="row-actions">
      {u.status === 'active' ? (
        <button type="button" className="btn btn-sm" disabled={isBusy} onClick={() => ctx.setConfirm({ id: u.id, action: 'disable', scope })}>
          <Icon icon={Ban} size={15} />{t('admin.action.disable')}
        </button>
      ) : (
        <button type="button" className="btn btn-sm" disabled={isBusy} onClick={() => { void ctx.setStatus(u, 'active') }}>
          <Icon icon={UserCheck} size={15} />{t('admin.action.enable')}
        </button>
      )}
      <button type="button" className="btn btn-sm" disabled={isBusy} onClick={() => ctx.setConfirm({ id: u.id, action: 'reset', scope })}>
        <Icon icon={KeyRound} size={15} />{t('admin.action.reset')}
      </button>
    </div>
  )
}

// ----------------------------------------------------------------------------- mot de passe temporaire (affiché une seule fois)
function TempPasswordDialog({ user, password, onClose }: { user: AdminUser; password: string; onClose: () => void }) {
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
