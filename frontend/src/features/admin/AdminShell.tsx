import { useEffect, useRef } from 'react'
import { useAuth } from '../../auth/AuthContext'
import { adminAccess, allowedAdminSections, canManageAccounts, parseAdminSection, type AdminSection } from '../../auth/model'
import { useT, type TKey } from '../../i18n'
import { routeHref } from '../../state/route'
import { AccountsSection } from './AccountsSection'
import { AuditSection } from './AuditSection'
import { DataSection } from './data/DataSection'
import { NotificationsSection } from './notifications/NotificationsSection'
import { usePendingCount } from './hooks'
import { SensorsSection } from './sensors/SensorsSection'
import { resolveSection } from './model'

const SECTION_TITLE: Record<AdminSection, TKey> = { accounts: 'admin.section.accounts', sensors: 'admin.section.sensors', notifications: 'admin.section.notifications', audit: 'admin.section.audit', data: 'admin.section.data' }
const SECTION_DESC: Record<AdminSection, TKey> = { accounts: 'admin.section.accounts.desc', sensors: 'admin.section.sensors.desc', notifications: 'admin.section.notifications.desc', audit: 'admin.section.audit.desc', data: 'admin.section.data.desc' }

function Denied() {
  const t = useT()
  return (
    <div className="fullmsg" role="alert">
      <h2>{t('admin.denied.title')}</h2>
      <p>{t('admin.denied.text')}</p>
      <div><a className="btn" href="#/usine">{t('admin.denied.back')}</a></div>
    </div>
  )
}

/**
 * Écran « Administration » (`#/admin?section=accounts|sensors|notifications|audit|data`) : un onglet par section, visible selon les droits
 * (`users.manage` : Comptes et Notifications, `config.edit` : Capteurs, `audit.read` : Journal, `data.correct` : Données). Sans `section` : la première section autorisée.
 * Section interdite ou aucun droit : texte d'accès refusé. Sans authentification : message « administration indisponible ».
 */
export function AdminShell({ params, timezone }: { params: URLSearchParams; timezone: string }) {
  const t = useT()
  const { state } = useAuth()
  const heading = useRef<HTMLHeadingElement>(null)
  const access = adminAccess(state)
  const allowed = allowedAdminSections(state)
  const pending = usePendingCount(canManageAccounts(state))
  useEffect(() => { if (access === 'allowed') heading.current?.focus() }, [access])

  if (access === 'auth-off') {
    return (
      <div className="fullmsg">
        <h2>{t('admin.authOff.title')}</h2>
        <p>{t('admin.authOff.text')}</p>
      </div>
    )
  }
  if (access === 'denied') return <Denied />

  const { section, denied } = resolveSection(allowed, parseAdminSection(params.get('section')))
  return (
    <div className="admin" aria-labelledby="admin-title">
      <div className="admin-head">
        <h2 id="admin-title" tabIndex={-1} ref={heading}>{t('admin.title')}</h2>
        <p className="muted">{t('admin.subtitle')}</p>
      </div>
      <nav aria-label={t('admin.sections.label')}>
        <ul className="al-tabs">
          {allowed.map((s) => (
            <li key={s}>
              <a href={routeHref('admin', { section: s })} aria-current={s === section && !denied ? 'page' : undefined}>
                {t(SECTION_TITLE[s])}
                {s === 'accounts' && pending ? <span className="count-badge" aria-label={t('admin.pending.count', { n: pending })}>{pending}</span> : null}
              </a>
            </li>
          ))}
        </ul>
      </nav>
      {denied || section === null ? (
        <Denied />
      ) : (
        <>
          <p className="muted admin-section-desc">{t(SECTION_DESC[section])}</p>
          {section === 'accounts' && <AccountsSection timezone={timezone} />}
          {section === 'sensors' && <SensorsSection timezone={timezone} />}
          {section === 'notifications' && <NotificationsSection />}
          {section === 'audit' && <AuditSection timezone={timezone} />}
          {section === 'data' && <DataSection timezone={timezone} initialFlow={params.get('flow')} />}
        </>
      )}
    </div>
  )
}
