import { CircleAlert, CircleCheck, Eye, EyeOff, Info, type LucideIcon } from 'lucide-react'
import { useId, useState, type InputHTMLAttributes, type ReactNode, type Ref } from 'react'
import { useT } from '../i18n'
import { Icon } from './Icon'

/** Message encadré : erreur (annoncée tout de suite aux lecteurs d'écran), information ou succès. */
export function Notice({ tone, children, onDismiss, dismissLabel }: {
  tone: 'error' | 'info' | 'success'
  children: ReactNode
  onDismiss?: () => void
  dismissLabel?: string
}) {
  const glyph: LucideIcon = tone === 'error' ? CircleAlert : tone === 'success' ? CircleCheck : Info
  return (
    <div className={`notice is-${tone}`} role={tone === 'error' ? 'alert' : 'status'}>
      <Icon icon={glyph} size={18} className="notice-ico" />
      <div className="notice-body">{children}</div>
      {onDismiss && (
        <button type="button" className="notice-x" onClick={onDismiss} aria-label={dismissLabel}>×</button>
      )}
    </div>
  )
}

interface FieldProps extends Omit<InputHTMLAttributes<HTMLInputElement>, 'onChange' | 'value'> {
  label: string
  value: string
  onChange: (value: string) => void
  /** Message d'erreur du champ (déjà traduit) ; le champ est alors marqué invalide. */
  error?: string
  hint?: ReactNode
  inputRef?: Ref<HTMLInputElement>
}

/** Champ de saisie étiqueté (l'étiquette et le message d'erreur sont reliés au champ pour les lecteurs d'écran). */
export function TextField({ label, value, onChange, error, hint, inputRef, id, ...rest }: FieldProps) {
  const auto = useId()
  const fid = id ?? auto
  const describedBy = [error ? `${fid}-err` : '', hint ? `${fid}-hint` : ''].filter(Boolean).join(' ') || undefined
  return (
    <div className="form-field">
      <label htmlFor={fid}>{label}</label>
      <input id={fid} ref={inputRef} value={value} onChange={(e) => onChange(e.target.value)} aria-invalid={error ? true : undefined}
        aria-describedby={describedBy} {...rest} />
      {hint && <div className="field-hint" id={`${fid}-hint`}>{hint}</div>}
      {error && <div className="field-error" id={`${fid}-err`}>{error}</div>}
    </div>
  )
}

/** Champ de mot de passe avec bouton « afficher / masquer ». */
export function PasswordField({ label, value, onChange, error, hint, inputRef, id, ...rest }: Omit<FieldProps, 'type'>) {
  const t = useT()
  const auto = useId()
  const fid = id ?? auto
  const [shown, setShown] = useState(false)
  const describedBy = [error ? `${fid}-err` : '', hint ? `${fid}-hint` : ''].filter(Boolean).join(' ') || undefined
  return (
    <div className="form-field">
      <label htmlFor={fid}>{label}</label>
      <div className="input-wrap">
        <input id={fid} ref={inputRef} type={shown ? 'text' : 'password'} value={value} onChange={(e) => onChange(e.target.value)}
          aria-invalid={error ? true : undefined} aria-describedby={describedBy} autoCapitalize="none" autoCorrect="off" spellCheck={false} {...rest} />
        <button type="button" className="input-eye" onClick={() => setShown((s) => !s)} aria-pressed={shown}
          aria-label={shown ? t('auth.password.hide') : t('auth.password.show')} title={shown ? t('auth.password.hide') : t('auth.password.show')}>
          <Icon icon={shown ? EyeOff : Eye} size={17} />
        </button>
      </div>
      {hint && <div className="field-hint" id={`${fid}-hint`}>{hint}</div>}
      {error && <div className="field-error" id={`${fid}-err`}>{error}</div>}
    </div>
  )
}

/** Liste de conditions (✓ rempli, ○ pas encore) : l'état est aussi écrit pour les lecteurs d'écran. */
/** `strict` : les conditions non remplies passent en rouge (après une tentative d'envoi). */
export function Checklist({ items, label, strict = false }: { items: { ok: boolean; text: string }[]; label: string; strict?: boolean }) {
  const t = useT()
  return (
    <ul className="checklist" aria-label={label}>
      {items.map((it) => (
        <li key={it.text} className={it.ok ? 'is-ok' : strict ? 'is-bad' : ''}>
          <span className="check-mark" aria-hidden="true">{it.ok ? '✓' : '○'}</span>
          <span>{it.text}</span>
          <span className="sr-only">{it.ok ? t('auth.check.met') : t('auth.check.unmet')}</span>
        </li>
      ))}
    </ul>
  )
}
