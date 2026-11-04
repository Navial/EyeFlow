import { LogOut } from 'lucide-react'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Checklist, Notice, PasswordField } from '../components/Form'
import { Icon } from '../components/Icon'
import { useT } from '../i18n'
import { useNow } from '../lib/useNow'
import { useAuth } from './AuthContext'
import { AuthErrorText } from './AuthErrorText'
import { isRateLimited, retryAfterOf } from './errors'
import { MIN_PASSWORD, passwordChecks, passwordOk, secondsLeft } from './model'

/**
 * Formulaire de changement de mot de passe. `forced` : connexion avec un mot de passe temporaire (écran plein, impossible à quitter
 * autrement qu'en se déconnectant) ; sinon fenêtre ouverte depuis le menu utilisateur.
 */
export function ChangePasswordForm({ forced, onDone, onCancel }: { forced: boolean; onDone?: () => void; onCancel?: () => void }) {
  const t = useT()
  const auth = useAuth()
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [confirmation, setConfirmation] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const [lockedUntil, setLockedUntil] = useState<number | null>(null)
  const [done, setDone] = useState(false)
  const first = useRef<HTMLInputElement>(null)
  const now = useNow(lockedUntil !== null)
  const left = lockedUntil === null ? 0 : secondsLeft(lockedUntil, now)

  useEffect(() => { if (lockedUntil !== null && left === 0) { setLockedUntil(null); setError(null) } }, [lockedUntil, left])
  useEffect(() => { first.current?.focus() }, [])

  const checks = passwordChecks(next, confirmation, current)
  const canSubmit = current.length > 0 && passwordOk(checks) && !busy && left === 0

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (!canSubmit) return
    setBusy(true)
    setError(null)
    try {
      await auth.changePassword(current, next)
      setDone(true)
      onDone?.()
    } catch (err) {
      setError(err)
      if (isRateLimited(err)) setLockedUntil(Date.now() + retryAfterOf(err) * 1000)
      setCurrent('')
      first.current?.focus()
    } finally {
      setBusy(false)
    }
  }

  if (done && !forced) {
    return (
      <div>
        <Notice tone="success">{t('account.password.done')}</Notice>
        <div className="dialog-actions">
          <button type="button" className="btn btn-primary" data-autofocus onClick={onCancel}>{t('common.close')}</button>
        </div>
      </div>
    )
  }

  return (
    <form className="auth-form" onSubmit={submit} noValidate>
      {!forced && <p className="muted">{t('account.password.intro')}</p>}
      {error !== null && (
        <Notice tone="error"><AuthErrorText error={error} context="password" seconds={left || undefined} /></Notice>
      )}
      <PasswordField label={forced ? t('account.password.temporary') : t('account.password.current')} value={current} onChange={setCurrent}
        autoComplete="current-password" inputRef={first} required />
      <PasswordField label={t('account.password.new')} value={next} onChange={setNext} autoComplete="new-password" required />
      <PasswordField label={t('account.password.confirm')} value={confirmation} onChange={setConfirmation} autoComplete="new-password" required />
      <Checklist label={t('auth.check.label')} items={[
        { ok: checks.longEnough, text: t('auth.check.length', { min: MIN_PASSWORD }) },
        { ok: checks.matches, text: t('auth.check.match') },
        { ok: next.length > 0 && checks.differs, text: t('account.password.differs') },
      ]} />
      <div className={forced ? 'form-actions' : 'dialog-actions'}>
        {forced ? (
          <>
            <button type="submit" className="btn btn-primary btn-block" disabled={!canSubmit}>
              {busy ? t('account.password.saving') : t('account.password.submit')}
            </button>
            <button type="button" className="btn btn-quiet btn-block" onClick={() => { void auth.logout() }}>
              <Icon icon={LogOut} size={16} />{t('user.logout')}
            </button>
          </>
        ) : (
          <>
            <button type="button" className="btn" onClick={onCancel}>{t('common.cancel')}</button>
            <button type="submit" className="btn btn-primary" disabled={!canSubmit}>
              {busy ? t('account.password.saving') : t('account.password.submit')}
            </button>
          </>
        )}
      </div>
    </form>
  )
}
