/**
 * Rendu (côté serveur, sans navigateur) du conteneur Administration, de la section Comptes et de ses fenêtres : onglets selon les droits,
 * accès refusé, boutons de chaque ligne, zone de suppression réservée à un compte désactivé, sessions. Données semées dans le cache.
 * La fenêtre modale est remplacée par un bloc simple (le portail n'existe pas hors navigateur).
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createElement, type ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { AdminSession, AdminUser, RoleInfo } from '../../api/authTypes'
import { setCurrentLang } from '../../i18n/core'

type TestState = { kind: 'off' } | { kind: 'anonymous' } | { kind: 'ready'; user: { id: number; email: string; display_name: string; permissions: string[] } }
let authState: TestState = { kind: 'off' }
vi.mock('../../auth/AuthContext', () => ({
  useAuth: () => ({ state: authState, user: authState.kind === 'ready' ? authState.user : null, refresh: async () => undefined }),
  useCan: (p: string) => authState.kind === 'ready' && authState.user.permissions.includes(p),
}))
vi.mock('../../components/Dialog', async () => {
  const React = await import('react')
  return { Dialog: ({ title, children }: { title: string; children: ReactNode }) => React.createElement('div', { 'data-dialog': title }, children) }
})
vi.mock('./AuditSection', async () => {
  const React = await import('react')
  return { AuditSection: ({ timezone }: { timezone: string }) => React.createElement('div', { 'data-testid': 'audit-section' }, timezone) }
})
vi.mock('./notifications/NotificationsSection', async () => {
  const React = await import('react')
  return { NotificationsSection: () => React.createElement('div', { 'data-testid': 'notifications-section' }, 'notif') }
})
vi.mock('./sensors/SensorsSection', async () => {
  const React = await import('react')
  return { SensorsSection: ({ timezone }: { timezone: string }) => React.createElement('div', { 'data-testid': 'sensors-section' }, timezone) }
})
vi.mock('./data/DataSection', async () => {
  const React = await import('react')
  return { DataSection: ({ timezone }: { timezone: string }) => React.createElement('div', { 'data-testid': 'data-section' }, timezone) }
})

import { AccountsSection } from './AccountsSection'
import { CreateAccountDialog, EditAccountDialog, SessionsDialog } from './AccountDialogs'
import { AdminShell } from './AdminShell'
import { ADMIN_ROLES_KEY, ADMIN_USERS_KEY, adminSessionsKey } from './hooks'

const person = (permissions: string[]): TestState => ({ kind: 'ready', user: { id: 1, email: 'ada@x.be', display_name: 'Ada', permissions } })
const admin = person(['data.read', 'users.manage', 'config.edit', 'audit.read', 'data.correct'])
const manager = person(['data.read', 'data.correct', 'config.edit'])
const auditor = person(['data.read', 'audit.read'])
const viewer = person(['data.read'])

const user = (over: Partial<AdminUser> & { id: number }): AdminUser => ({
  email: `u${over.id}@x.be`, display_name: `User ${over.id}`, role: 'viewer', status: 'active', language: null, created_at: '2026-10-01T08:00:00+00:00',
  approved_at: null, last_login_at: null, must_change_password: false, ...over,
})
const USERS = [
  user({ id: 1, display_name: 'Ada Lovelace', email: 'ada@x.be', role: 'admin' }),
  user({ id: 2, display_name: 'Bob Leroy', email: 'bob@x.be', status: 'disabled' }),
  user({ id: 3, display_name: 'Cléo Martin', email: 'cleo@x.be', status: 'pending' }),
]
const ROLES: RoleInfo[] = [
  { code: 'admin', label: 'Administrator', permissions: ['data.read', 'users.manage', 'audit.read'] },
  { code: 'viewer', label: 'Viewer', permissions: ['data.read'] },
]
const SESSIONS: AdminSession[] = [
  { id: 's1', created_at: '2026-11-20T08:00:00Z', last_seen_at: '2026-11-23T10:00:00Z', expires_at: '2026-11-27T08:00:00Z', ip: '203.0.113.9', current: true,
    user_agent: 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36' },
  { id: 's2', created_at: '2026-11-19T08:00:00Z', last_seen_at: null, expires_at: '2026-11-26T08:00:00Z', ip: null, current: false, user_agent: 'curl/8.5.0' },
]

function client(): QueryClient {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  qc.setQueryData(ADMIN_USERS_KEY, USERS)
  qc.setQueryData(ADMIN_ROLES_KEY, ROLES)
  qc.setQueryData(adminSessionsKey(1), SESSIONS)
  qc.setQueryData(adminSessionsKey(2), [])
  return qc
}
const html = (el: ReactNode): string =>
  renderToStaticMarkup(createElement(QueryClientProvider, { client: client() }, el)).replace(/[  ]/g, ' ')
const shell = (params = '') => html(createElement(AdminShell, { params: new URLSearchParams(params), timezone: 'Europe/Brussels' }))

beforeEach(() => { authState = { kind: 'off' }; setCurrentLang('en') })
afterEach(() => setCurrentLang('en'))

describe('Administration : conteneur', () => {
  it('sans authentification : message habituel, pas d’onglets', () => {
    const out = shell()
    expect(out).toContain('Administration is unavailable')
    expect(out).not.toContain('al-tabs')
  })
  it('aucun droit : texte d’accès refusé, aucun onglet', () => {
    authState = viewer
    const out = shell()
    expect(out).toContain('Access denied')
    expect(out).toContain('role="alert"')
    expect(out).not.toContain('al-tabs')
    authState = { kind: 'anonymous' }
    expect(shell()).toContain('Access denied')
  })
  it('administrateur : cinq onglets dans l’ordre, de vrais liens ; Comptes par défaut', () => {
    authState = admin
    const out = shell()
    expect([...out.matchAll(/href="#\/admin\?section=(\w+)"/g)].map((m) => m[1])).toEqual(['accounts', 'sensors', 'notifications', 'audit', 'data'])
    expect(out).toMatch(/href="#\/admin\?section=accounts" aria-current="page"/)
    expect(out).toContain('Bob Leroy')                                  // la section Comptes est affichée
    expect(out).not.toContain('data-testid="audit-section"')
  })
  it('?section=sensors, audit et data : la bonne section, avec le fuseau de l’usine', () => {
    authState = admin
    const audit = shell('section=audit')
    expect(audit).toContain('<div data-testid="audit-section">Europe/Brussels</div>')
    expect(audit).toMatch(/href="#\/admin\?section=audit" aria-current="page"/)
    expect(shell('section=data')).toContain('<div data-testid="data-section">Europe/Brussels</div>')
    expect(shell('section=sensors')).toContain('<div data-testid="sensors-section">Europe/Brussels</div>')
    expect(shell('section=notifications')).toContain('data-testid="notifications-section"')
  })
  it('section inconnue : retour à la première autorisée', () => {
    authState = admin
    expect(shell('section=nimporte')).toMatch(/href="#\/admin\?section=accounts" aria-current="page"/)
  })
  it('gestionnaire : « Capteurs » et « Données », Capteurs par défaut ; Comptes et Journal demandés à la main = accès refusé', () => {
    authState = manager
    const out = shell()
    expect([...out.matchAll(/href="#\/admin\?section=(\w+)"/g)].map((m) => m[1])).toEqual(['sensors', 'data'])
    expect(out).toContain('data-testid="sensors-section"')
    for (const s of ['accounts', 'audit']) {
      const denied = shell(`section=${s}`)
      expect(denied).toContain('Access denied')
      expect(denied).not.toContain('Bob Leroy')
      expect(denied).not.toContain('data-testid="audit-section"')
      expect(denied).not.toMatch(/aria-current="page"/)               // aucun onglet n'est marqué : la section demandée n'est pas la sienne
    }
  })
  it('auditeur : seulement « Journal »', () => {
    authState = auditor
    const out = shell()
    expect([...out.matchAll(/href="#\/admin\?section=(\w+)"/g)].map((m) => m[1])).toEqual(['audit'])
    expect(out).toContain('data-testid="audit-section"')
  })
  it('trois langues : intitulés des onglets', () => {
    authState = admin
    for (const [lang, labels] of [['en', ['Accounts', 'Sensors', 'Activity log', 'Data']], ['fr', ['Comptes', 'Capteurs', 'Journal', 'Données']], ['it', ['Account', 'Sensori', 'Registro', 'Dati']]] as const) {
      setCurrentLang(lang)
      const out = shell()
      for (const l of labels) expect(out, `${lang} ${l}`).toContain(`>${l}`)
    }
  })
})

describe('Comptes : liste', () => {
  it('bouton « Créer un compte » ; chaque compte (hors demande en attente) a Modifier et Sessions', () => {
    authState = admin
    const out = html(createElement(AccountsSection, { timezone: 'Europe/Brussels' }))
    expect(out).toContain('Create an account')
    expect(out.match(/>Edit</g)).toHaveLength(2)                         // Ada et Bob ; Cléo (en attente) : Approuver / Refuser seulement
    expect(out.match(/>Sessions</g)).toHaveLength(2)
    expect(out).toContain('>Approve<')
    expect(out).toContain('>Reject<')
    expect(out).not.toContain('data-dialog')                             // aucune fenêtre ouverte au départ
  })
})

describe('Comptes : fenêtres', () => {
  const noop = () => undefined
  it('création : e-mail, nom, rôle, langue ; mot de passe temporaire annoncé', () => {
    authState = admin
    const out = html(createElement(CreateAccountDialog, { roles: ROLES, onClose: noop, onCreated: noop }))
    expect(out).toContain('data-dialog="Create an account"')
    expect(out).toContain('type="email"')
    expect(out).toContain('Display name')
    expect(out).toContain('<option value="viewer" selected="">Viewer</option>')
    for (const l of ['English', 'Français', 'Italiano']) expect(out).toContain(l)
    expect(out).toContain('temporary password')
  })
  it('modification d’un compte ACTIF : champs (plus de réglage d’alertes), pas de zone de suppression', () => {
    authState = admin
    const out = html(createElement(EditAccountDialog, { user: USERS[0], roles: ROLES, onClose: noop, onSaved: noop, onDeleted: noop }))
    expect(out).toContain('Edit the account of Ada Lovelace')
    expect(out).toContain('value="ada@x.be"')
    expect(out).not.toContain('Alert emails')
    expect(out).not.toContain('Unchanged')
    expect(out).toMatch(/<button type="submit" class="btn btn-primary" disabled="">Save</)      // rien n'a changé : désactivé
    expect(out).not.toContain('Delete this account')
  })
  it('modification d’un compte DÉSACTIVÉ : zone sensible avec confirmation par l’e-mail, bouton rouge désactivé', () => {
    authState = admin
    const out = html(createElement(EditAccountDialog, { user: USERS[1], roles: ROLES, onClose: noop, onSaved: noop, onDeleted: noop }))
    expect(out).toContain('Delete this account')
    expect(out).toContain('Type the email address bob@x.be to confirm')
    expect(out).toMatch(/<button type="submit" class="btn btn-danger" disabled="">Delete the account</)
  })
  it('jamais de suppression de SOI-MÊME, même désactivé', () => {
    authState = admin
    const me = { ...USERS[0], status: 'disabled' as const }
    const out = html(createElement(EditAccountDialog, { user: me, roles: ROLES, onClose: noop, onSaved: noop, onDeleted: noop }))
    expect(out).not.toContain('Delete this account')
  })
  it('sessions : navigateur et système reconnus, « Inconnu » sinon, session courante repérée, IP, dernière activité', () => {
    authState = admin
    const out = html(createElement(SessionsDialog, { user: USERS[0], timezone: 'Europe/Brussels', onClose: noop }))
    expect(out).toContain('Sessions of Ada Lovelace')
    expect(out).toContain('Chrome on Windows')
    expect(out).toContain('Unknown on Unknown')
    expect(out).toContain('This session')
    expect(out).toContain('IP address: 203.0.113.9')
    expect(out).toContain('IP address: —')
    expect(out).toMatch(/Last activity: 23 Nov 2026, 11:00/)
    expect(out.indexOf('Chrome on Windows')).toBeLessThan(out.indexOf('Unknown on Unknown'))      // la session courante d'abord
    expect(out).toContain('Sign out everywhere')
    expect(out.match(/>Sign out</g)).toHaveLength(2)
  })
  it('sessions : aucune session = message, pas de « Déconnecter partout »', () => {
    authState = admin
    const out = html(createElement(SessionsDialog, { user: USERS[1], timezone: 'Europe/Brussels', onClose: noop }))
    expect(out).toContain('No open session.')
    expect(out).not.toContain('Sign out everywhere')
  })
  it('trois langues : la fenêtre de création est traduite', () => {
    authState = admin
    for (const [lang, title] of [['fr', 'Créer un compte'], ['it', 'Crea un account']] as const) {
      setCurrentLang(lang)
      expect(html(createElement(CreateAccountDialog, { roles: ROLES, onClose: noop, onCreated: noop }))).toContain(`data-dialog="${title}"`)
    }
  })
})
