import { afterEach, describe, expect, it } from 'vitest'
import type { AdminUser } from '../../api/authTypes'
import { setCurrentLang } from '../../i18n'
import { countPending, filterUsers, fmtInstant, needsSelfDemotionConfirm, pendingUsers, sortUsers, statusCounts } from './model'

let n = 0
const u = (over: Partial<AdminUser>): AdminUser => ({
  id: ++n, email: `u${n}@x.be`, display_name: `User ${n}`, role: 'viewer', status: 'active', language: null,
  created_at: '2026-10-01T08:00:00+00:00', approved_at: null, last_login_at: null, must_change_password: false, ...over,
})

describe('administration : listes de comptes', () => {
  const users = [
    u({ id: 10, display_name: 'Zoé Martin', email: 'zoe@x.be', status: 'active', role: 'admin' }),
    u({ id: 11, display_name: 'Élodie Durand', email: 'elodie@x.be', status: 'pending', created_at: '2026-10-05T10:00:00+00:00' }),
    u({ id: 12, display_name: 'Paolo Rossi', email: 'paolo@x.be', status: 'pending', created_at: '2026-10-02T10:00:00+00:00' }),
    u({ id: 13, display_name: 'Alice Dupont', email: 'alice@x.be', status: 'disabled' }),
    u({ id: 14, display_name: 'Bob Leroy', email: 'bob@x.be', status: 'active' }),
  ]
  afterEach(() => setCurrentLang('en'))

  it('demandes en attente : la plus ancienne d’abord', () => {
    expect(pendingUsers(users).map((x) => x.id)).toEqual([12, 11])
    expect(countPending(users)).toBe(2)
    expect(countPending(undefined)).toBe(0)
    expect(countPending([])).toBe(0)
  })
  it('compteurs par statut, pour les filtres', () => {
    expect(statusCounts(users)).toEqual({ all: 5, pending: 2, active: 2, disabled: 1 })
    expect(statusCounts([])).toEqual({ all: 0, pending: 0, active: 0, disabled: 0 })
  })
  it('filtre par statut et recherche sans casse ni accents (nom ou e-mail)', () => {
    expect(filterUsers(users, 'pending', '').map((x) => x.id)).toEqual([11, 12])
    expect(filterUsers(users, 'all', 'ELODIE').map((x) => x.id)).toEqual([11])
    expect(filterUsers(users, 'all', 'zoe').map((x) => x.id)).toEqual([10])             // « Zoé » trouvé sans accent
    expect(filterUsers(users, 'all', 'x.be')).toHaveLength(5)                           // dans l'e-mail
    expect(filterUsers(users, 'active', 'alice')).toEqual([])                           // statut ET recherche
    expect(filterUsers(users, 'all', '  bob ').map((x) => x.id)).toEqual([14])
  })
  it('tri du tableau : en attente, puis actifs, puis désactivés, par nom', () => {
    expect(sortUsers(users).map((x) => x.display_name)).toEqual(['Élodie Durand', 'Paolo Rossi', 'Bob Leroy', 'Zoé Martin', 'Alice Dupont'])
    expect(users[0].id).toBe(10)                                                        // l'original n'est pas modifié
  })
  it('se retirer SOI-MÊME le rôle admin demande une confirmation ; rien d’autre', () => {
    const me = u({ id: 1, role: 'admin' })
    expect(needsSelfDemotionConfirm(1, me, 'viewer')).toBe(true)
    expect(needsSelfDemotionConfirm(1, me, 'admin')).toBe(false)
    expect(needsSelfDemotionConfirm(2, me, 'viewer')).toBe(false)                       // un autre admin rétrograde ce compte : pas de question
    expect(needsSelfDemotionConfirm(1, u({ id: 1, role: 'manager' }), 'viewer')).toBe(false)
    expect(needsSelfDemotionConfirm(undefined, me, 'viewer')).toBe(false)
  })
  it('date et heure dans le fuseau de l’usine et dans la langue ; « — » si absente ou illisible', () => {
    expect(fmtInstant(null, 'Europe/Brussels')).toBe('—')
    expect(fmtInstant('pas une date', 'Europe/Brussels')).toBe('—')
    const iso = '2026-07-14T22:30:00+00:00'                                            // 00:30 le 15 juillet à Bruxelles (UTC+2)
    expect(fmtInstant(iso, 'Europe/Brussels')).toMatch(/15 Jul 2026.*00:30/)
    setCurrentLang('fr')
    expect(fmtInstant(iso, 'Europe/Brussels')).toMatch(/15 juil\.? 2026.*00:30/)
    expect(fmtInstant(iso, 'UTC')).toMatch(/14 juil\.? 2026.*22:30/)
  })
})
