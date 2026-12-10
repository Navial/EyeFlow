/** Rendu (sans navigateur) de l'onglet « Notifications » : liste, états vides, avertissement d'envoi, formulaire d'ajout. Données semées dans le cache. */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import type { AdminUser } from '../../../api/authTypes'
import { RECIPIENTS_KEY, type AlertRecipient, type AlertRecipients } from '../../../api/notifications'
import { setCurrentLang } from '../../../i18n/core'
import { ADMIN_USERS_KEY } from '../hooks'
import { NotificationsSection } from './NotificationsSection'

const user = (id: number, name: string, status: AdminUser['status'] = 'active'): AdminUser =>
  ({ id, email: `${name.toLowerCase()}@x.be`, display_name: name, role: 'viewer', status, language: 'fr', created_at: '', approved_at: null, last_login_at: null, must_change_password: false })
const rec = (id: number, over: Partial<AlertRecipient>): AlertRecipient =>
  ({ id, kind: 'email', user_id: null, name: null, email: `r${id}@x.be`, account_status: null, language: 'fr', min_severity: 'warning', ...over })

function render(data: AlertRecipients | null, users: AdminUser[] = []): string {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  if (data) qc.setQueryData(RECIPIENTS_KEY, data)
  qc.setQueryData(ADMIN_USERS_KEY, users)
  return renderToStaticMarkup(createElement(QueryClientProvider, { client: qc }, createElement(NotificationsSection))).replace(/[  ]/g, ' ')
}

beforeEach(() => setCurrentLang('fr'))
afterEach(() => setCurrentLang('en'))

describe('Administration > Notifications', () => {
  it('chargement : message, pas de formulaire d’ajout', () => {
    const out = render(null)
    expect(out).toContain('Chargement')
    expect(out).not.toContain('Ajouter un destinataire')
  })
  it('liste vide : explication, formulaire d’ajout, comptes actifs proposés', () => {
    const out = render({ recipients: [], smtp_configured: true }, [user(1, 'Ada'), user(2, 'Bob', 'disabled')])
    expect(out).toContain('Personne ne reçoit les alertes par e-mail')
    expect(out).toContain('Ajouter un destinataire')
    expect(out).toContain('Ada (ada@x.be)')
    expect(out).not.toContain('Bob (bob@x.be)')                       // compte désactivé : pas proposé
    expect(out).not.toContain('Aucun serveur d')
  })
  it('serveur d’envoi absent : avertissement', () => {
    expect(render({ recipients: [], smtp_configured: false })).toMatch(/Aucun serveur d\S+envoi d\S+e-mails n\S+est configuré/)
  })
  it('destinataires : compte (nom, adresse), adresse libre avec sa langue, gravité sélectionnée, compte inactif signalé', () => {
    const out = render({
      smtp_configured: true,
      recipients: [
        rec(1, { kind: 'account', user_id: 1, name: 'Ada', email: 'ada@x.be', account_status: 'active', min_severity: 'critical' }),
        rec(2, { email: 'ext@x.be', language: 'it', min_severity: 'info' }),
        rec(3, { kind: 'account', user_id: 2, name: 'Bob', email: 'bob@x.be', account_status: 'disabled' }),
      ],
    }, [user(1, 'Ada'), user(2, 'Bob', 'disabled')])
    expect(out).toContain('Ada')
    expect(out).toContain('ext@x.be')
    expect(out).toContain('<option value="critical" selected="">')
    expect(out).toContain('<option value="it" selected="">')
    expect(out).toContain('Compte inactif : ne reçoit rien')
    expect(out.match(/Retirer</g)).toHaveLength(3)
    expect(out).toContain('Tous les comptes actifs sont déjà dans la liste')   // Ada est déjà destinataire, Bob est désactivé
  })
})
