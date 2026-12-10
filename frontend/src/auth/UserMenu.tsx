import { ChevronDown, KeyRound, LogOut } from 'lucide-react'
import { useEffect, useId, useRef, useState } from 'react'
import { Dialog } from '../components/Dialog'
import { Icon } from '../components/Icon'
import { LanguageSwitch, useT } from '../i18n'
import { useAuth } from './AuthContext'
import { ChangePasswordForm } from './ChangePasswordForm'
import { roleLabel } from './labels'
import { initials } from './model'

/** Pastille colorée du rôle (admin, manager, ouvrier, viewer) : le texte est toujours écrit, la couleur n'est qu'un renfort. */
export function RoleBadge({ role, label }: { role: string; label?: string }) {
  const t = useT()
  return <span className={`badge role-${/^[a-z]+$/.test(role) ? role : 'other'}`}>{roleLabel(t, role, label)}</span>
}

/**
 * Menu utilisateur de l'en-tête : nom, rôle, langue (même sélecteur que partout), changement de mot de passe, déconnexion.
 * Ordinateur : bouton + menu déroulant. Téléphone : le menu est directement déplié dans la feuille (voir auth.css).
 */
export function UserMenu() {
  const t = useT()
  const { user, logout } = useAuth()
  const [open, setOpen] = useState(false)
  const [passwordOpen, setPasswordOpen] = useState(false)
  const root = useRef<HTMLDivElement>(null)
  const panelId = useId()

  useEffect(() => {
    if (!open) return
    const onDown = (e: PointerEvent) => { if (root.current && !root.current.contains(e.target as Node)) setOpen(false) }
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false) }
    document.addEventListener('pointerdown', onDown, true)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('pointerdown', onDown, true)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  if (!user) return null
  return (
    <div className={`user-menu${open ? ' is-open' : ''}`} ref={root}>
      <button type="button" className="user-trigger" onClick={() => setOpen((o) => !o)} aria-expanded={open} aria-controls={panelId}
        aria-haspopup="true" aria-label={t('user.menu', { name: user.display_name })}>
        <span className="avatar" aria-hidden="true">{initials(user.display_name)}</span>
        <span className="user-trigger-name">{user.display_name}</span>
        <Icon icon={ChevronDown} size={15} className="user-chev" />
      </button>
      <div className="user-panel" id={panelId} role="group" aria-label={t('user.account')}>
        <div className="user-id">
          <span className="avatar avatar-lg" aria-hidden="true">{initials(user.display_name)}</span>
          <div className="user-id-text">
            <strong className="user-name">{user.display_name}</strong>
            <span className="user-email">{user.email}</span>
            <RoleBadge role={user.role} />
          </div>
        </div>
        <div className="user-row">
          <span className="user-row-label">{t('lang.switch')}</span>
          <LanguageSwitch />
        </div>
        <button type="button" className="user-item" onClick={() => { setOpen(false); setPasswordOpen(true) }}>
          <Icon icon={KeyRound} size={16} />{t('user.changePassword')}
        </button>
        <button type="button" className="user-item" onClick={() => { setOpen(false); void logout() }}>
          <Icon icon={LogOut} size={16} />{t('user.logout')}
        </button>
      </div>
      {passwordOpen && (
        <Dialog title={t('account.password.title')} onClose={() => setPasswordOpen(false)}>
          <div className="dialog-body">
            <ChangePasswordForm forced={false} onCancel={() => setPasswordOpen(false)} />
          </div>
        </Dialog>
      )}
    </div>
  )
}
