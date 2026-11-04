import { CircleCheck, LogIn, UserPlus } from 'lucide-react'
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import * as api from '../api/auth'
import { Brand } from '../components/Brand'
import { Checklist, Notice, PasswordField, TextField } from '../components/Form'
import { Icon } from '../components/Icon'
import { ThemeButton } from '../components/ThemeButton'
import { LanguageSwitch, getLang, useT } from '../i18n'
import { useNow } from '../lib/useNow'
import { useAuth } from './AuthContext'
import { AuthErrorText } from './AuthErrorText'
import { ChangePasswordForm } from './ChangePasswordForm'
import { authErrorTone, isRateLimited, retryAfterOf } from './errors'
import { MAX_NAME, MIN_PASSWORD, looksLikeEmail, passwordChecks, passwordOk, secondsLeft } from './model'

/** Page des écrans de compte : marque, sélecteur de langue et thème toujours visibles, carte centrée. */
export function AuthLayout({ title, subtitle, children }: { title: string; subtitle?: ReactNode; children: ReactNode }) {
  const t = useT()
  return (
    <div className="auth-page">
      <header className="auth-top">
        <Brand name={t('app.title')} />
        <div className="top-right"><LanguageSwitch /><ThemeButton /></div>
      </header>
      <main className="auth-main">
        <section className="auth-card" aria-labelledby="auth-title">
          <h2 id="auth-title">{title}</h2>
          {subtitle && <p className="auth-sub">{subtitle}</p>}
          {children}
        </section>
      </main>
    </div>
  )
}

// ----------------------------------------------------------------------------- connexion
function LoginScreen({ initialEmail, onRegister }: { initialEmail: string; onRegister: () => void }) {
  const t = useT()
  const auth = useAuth()
  const [email, setEmail] = useState(initialEmail)
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const [lockedUntil, setLockedUntil] = useState<number | null>(null)
  const passwordRef = useRef<HTMLInputElement>(null)
  const emailRef = useRef<HTMLInputElement>(null)
  const now = useNow(lockedUntil !== null)
  const left = lockedUntil === null ? 0 : secondsLeft(lockedUntil, now)

  useEffect(() => { if (lockedUntil !== null && left === 0) { setLockedUntil(null); setError(null) } }, [lockedUntil, left])
  useEffect(() => { (initialEmail ? passwordRef : emailRef).current?.focus() }, [initialEmail])

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (busy || left > 0) return
    setBusy(true)
    setError(null)
    try {
      await auth.login(email.trim(), password)
    } catch (err) {
      setError(err)
      if (isRateLimited(err)) setLockedUntil(Date.now() + retryAfterOf(err) * 1000)
      setPassword('')
      passwordRef.current?.focus()
    } finally {
      setBusy(false)
    }
  }

  const tone = error === null ? 'error' : authErrorTone(error)
  return (
    <AuthLayout title={t('auth.login.title')} subtitle={t('auth.login.subtitle')}>
      <form className="auth-form" onSubmit={submit} noValidate>
        {auth.expired && error === null && <Notice tone="info">{t('auth.expired')}</Notice>}
        {error !== null && <Notice tone={tone}><AuthErrorText error={error} seconds={left || undefined} /></Notice>}
        <TextField label={t('auth.field.email')} type="email" value={email} onChange={setEmail} autoComplete="username" inputMode="email"
          autoCapitalize="none" autoCorrect="off" spellCheck={false} inputRef={emailRef} required />
        <PasswordField label={t('auth.field.password')} value={password} onChange={setPassword} autoComplete="current-password" inputRef={passwordRef} required />
        <button type="submit" className="btn btn-primary btn-block" disabled={busy || left > 0 || !email.trim() || !password}>
          <Icon icon={LogIn} size={16} />{busy ? t('auth.login.busy') : t('auth.login.submit')}
        </button>
      </form>
      <p className="auth-switch">
        {t('auth.login.noAccount')} <button type="button" className="link-btn" onClick={onRegister}>{t('auth.login.createOne')}</button>
      </p>
    </AuthLayout>
  )
}

// ----------------------------------------------------------------------------- inscription
function RegisterScreen({ onBack, onDone }: { onBack: () => void; onDone: (email: string) => void }) {
  const t = useT()
  const [email, setEmail] = useState('')
  const [name, setName] = useState('')
  const [password, setPassword] = useState('')
  const [confirmation, setConfirmation] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const [submitted, setSubmitted] = useState(false)
  const checks = passwordChecks(password, confirmation)
  const emailRef = useRef<HTMLInputElement>(null)
  useEffect(() => { emailRef.current?.focus() }, [])

  const emailError = submitted && !looksLikeEmail(email) ? t('auth.error.invalid_email') : undefined
  const nameError = submitted && !name.trim() ? t('auth.error.invalid_display_name', { max: MAX_NAME }) : undefined

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (busy) return
    setSubmitted(true)
    setError(null)
    if (!looksLikeEmail(email) || !name.trim() || !passwordOk(checks)) return
    setBusy(true)
    try {
      await api.register({ email: email.trim(), password, display_name: name.trim(), language: getLang() })
      onDone(email.trim())
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthLayout title={t('auth.register.title')} subtitle={t('auth.register.subtitle')}>
      <form className="auth-form" onSubmit={submit} noValidate>
        {error !== null && <Notice tone="error"><AuthErrorText error={error} context="register" /></Notice>}
        <TextField label={t('auth.field.email')} type="email" value={email} onChange={setEmail} autoComplete="username" inputMode="email"
          autoCapitalize="none" autoCorrect="off" spellCheck={false} inputRef={emailRef} error={emailError} required />
        <TextField label={t('auth.field.name')} value={name} onChange={setName} autoComplete="name" maxLength={MAX_NAME} error={nameError}
          hint={t('auth.field.nameHint')} required />
        <PasswordField label={t('auth.field.password')} value={password} onChange={setPassword} autoComplete="new-password" required />
        <PasswordField label={t('account.password.confirm')} value={confirmation} onChange={setConfirmation} autoComplete="new-password" required />
        <Checklist label={t('auth.check.label')} strict={submitted} items={[
          { ok: checks.longEnough, text: t('auth.check.length', { min: MIN_PASSWORD }) },
          { ok: checks.matches, text: t('auth.check.match') },
        ]} />
        <button type="submit" className="btn btn-primary btn-block" disabled={busy}>
          <Icon icon={UserPlus} size={16} />{busy ? t('auth.register.busy') : t('auth.register.submit')}
        </button>
      </form>
      <p className="auth-switch">
        {t('auth.register.haveAccount')} <button type="button" className="link-btn" onClick={onBack}>{t('auth.register.signIn')}</button>
      </p>
    </AuthLayout>
  )
}

function RegisteredScreen({ email, onBack }: { email: string; onBack: () => void }) {
  const t = useT()
  return (
    <AuthLayout title={t('auth.registered.title')}>
      <div className="auth-done">
        <Icon icon={CircleCheck} size={40} className="auth-done-ico" />
        <p>{t('auth.registered.text', { email })}</p>
        <p className="muted">{t('auth.registered.next')}</p>
        <button type="button" className="btn btn-primary btn-block" onClick={onBack} autoFocus>{t('auth.registered.back')}</button>
      </div>
    </AuthLayout>
  )
}

/** Visiteur non connecté : connexion, inscription, confirmation « en attente de validation ». L'adresse (hash) n'est pas touchée : après la connexion on retrouve l'écran demandé. */
export function AccountScreens() {
  const [mode, setMode] = useState<'login' | 'register' | 'registered'>('login')
  const [email, setEmail] = useState('')
  if (mode === 'register') return <RegisterScreen onBack={() => setMode('login')} onDone={(e) => { setEmail(e); setMode('registered') }} />
  if (mode === 'registered') return <RegisteredScreen email={email} onBack={() => setMode('login')} />
  return <LoginScreen initialEmail={email} onRegister={() => setMode('register')} />
}

// ----------------------------------------------------------------------------- changement de mot de passe obligatoire
export function ForcedPasswordScreen() {
  const t = useT()
  const { user } = useAuth()
  return (
    <AuthLayout title={t('account.forced.title')} subtitle={t('account.forced.text', { name: user?.display_name ?? '' })}>
      <ChangePasswordForm forced />
    </AuthLayout>
  )
}
