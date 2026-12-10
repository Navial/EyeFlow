import { describe, expect, it } from 'vitest'
import type { AdminUser } from '../../../api/authTypes'
import type { AlertRecipient } from '../../../api/notifications'
import { addableAccounts, cleanEmail, isDormant, sortRecipients } from './model'

const user = (id: number, name: string, status: AdminUser['status'] = 'active'): AdminUser =>
  ({ id, email: `${name}@x.be`, display_name: name, role: 'viewer', status, language: 'fr', created_at: '', approved_at: null, last_login_at: null, must_change_password: false })
const rec = (id: number, over: Partial<AlertRecipient>): AlertRecipient =>
  ({ id, kind: 'email', user_id: null, name: null, email: `r${id}@x.be`, account_status: null, language: 'fr', min_severity: 'warning', ...over })

describe('notifications : modèle', () => {
  it('adresse : nettoyée, minuscules ; forme invalide refusée', () => {
    expect(cleanEmail('  Ada@Exemple.BE ')).toBe('ada@exemple.be')
    for (const bad of ['', 'ada', 'a@', '@b', 'a b@c.d', 'a@@b']) expect(cleanEmail(bad)).toBeNull()
    expect(cleanEmail(`${'a'.repeat(251)}@b.c`)).toBeNull()
  })
  it('comptes ajoutables : actifs, pas déjà destinataires, triés par nom', () => {
    const users = [user(1, 'Zoé'), user(2, 'Ada'), user(3, 'Bob', 'disabled'), user(4, 'Cléo')]
    expect(addableAccounts(users, [rec(10, { kind: 'account', user_id: 4 }), rec(11, {})]).map((u) => u.display_name)).toEqual(['Ada', 'Zoé'])
  })
  it('tri : comptes (par nom) puis adresses (par adresse)', () => {
    const list = [rec(1, { email: 'b@x.be' }), rec(2, { kind: 'account', user_id: 2, name: 'Zoé', email: 'z@x.be' }), rec(3, { email: 'a@x.be' }), rec(4, { kind: 'account', user_id: 1, name: 'Ada', email: 'a2@x.be' })]
    expect(sortRecipients(list).map((r) => r.id)).toEqual([4, 2, 3, 1])
  })
  it('compte inactif : signalé', () => {
    expect(isDormant({ kind: 'account', account_status: 'disabled' })).toBe(true)
    expect(isDormant({ kind: 'account', account_status: 'active' })).toBe(false)
    expect(isDormant({ kind: 'email', account_status: null })).toBe(false)
  })
})
