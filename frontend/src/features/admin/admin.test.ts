import { afterEach, describe, expect, it } from 'vitest'
import type { AdminUser } from '../../api/authTypes'
import { setCurrentLang } from '../../i18n'
import {
  accountProblems, buildAccountPatch, buildAlertBody, canDeleteAccount, countPending, deleteConfirmMatches, filterUsers, fmtInstant, needsSelfDemotionConfirm,
  normalizeEmail, parseUserAgent, pendingUsers, resolveSection, revokesOwnSession, sortSessions, sortUsers, statusCounts,
} from './model'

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

// ----------------------------------------------------------------------------- comptes : ajouts du cadrage §7.3

const UA = {
  chromeWin: 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36',
  edgeWin: 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36 Edg/126.0.0.0',
  firefoxLinux: 'Mozilla/5.0 (X11; Ubuntu; Linux x86_64; rv:127.0) Gecko/20100101 Firefox/127.0',
  safariMac: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Safari/605.1.15',
  safariIphone: 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1',
  chromeIos: 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) CriOS/126.0.6478.153 Mobile/15E148 Safari/604.1',
  chromeAndroid: 'Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Mobile Safari/537.36',
  edgeAndroid: 'Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Mobile Safari/537.36 EdgA/126.0.0.0',
  firefoxIos: 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) FxiOS/127.0 Mobile/15E148 Safari/605.1.15',
  opera: 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36 OPR/111.0.0.0',
  curl: 'curl/8.5.0',
}

describe('sessions : navigateur et système reconnus simplement', () => {
  it('les cinq navigateurs et les cinq systèmes', () => {
    expect(parseUserAgent(UA.chromeWin)).toEqual({ browser: 'Chrome', system: 'Windows' })
    expect(parseUserAgent(UA.edgeWin)).toEqual({ browser: 'Edge', system: 'Windows' })          // Edge se présente aussi comme Chrome et Safari
    expect(parseUserAgent(UA.firefoxLinux)).toEqual({ browser: 'Firefox', system: 'Linux' })
    expect(parseUserAgent(UA.safariMac)).toEqual({ browser: 'Safari', system: 'macOS' })
    expect(parseUserAgent(UA.safariIphone)).toEqual({ browser: 'Safari', system: 'iOS' })       // iOS mentionne « Mac OS X »
    expect(parseUserAgent(UA.chromeAndroid)).toEqual({ browser: 'Chrome', system: 'Android' })  // Android mentionne « Linux »
  })
  it('les variantes mobiles (CriOS, FxiOS, EdgA)', () => {
    expect(parseUserAgent(UA.chromeIos)).toEqual({ browser: 'Chrome', system: 'iOS' })
    expect(parseUserAgent(UA.firefoxIos)).toEqual({ browser: 'Firefox', system: 'iOS' })
    expect(parseUserAgent(UA.edgeAndroid)).toEqual({ browser: 'Edge', system: 'Android' })
  })
  it('sinon inconnu (null) : Opera, un outil en ligne de commande, texte vide ou absent', () => {
    expect(parseUserAgent(UA.opera)).toEqual({ browser: null, system: 'Windows' })
    expect(parseUserAgent(UA.curl)).toEqual({ browser: null, system: null })
    expect(parseUserAgent('')).toEqual({ browser: null, system: null })
    expect(parseUserAgent(null)).toEqual({ browser: null, system: null })
    expect(parseUserAgent(undefined)).toEqual({ browser: null, system: null })
  })
})

describe('comptes : formulaires', () => {
  it('e-mail comparé sans espaces ni casse', () => {
    expect(normalizeEmail('  Ada@Exemple.BE ')).toBe('ada@exemple.be')
  })
  it('saisie d’un compte : e-mail plausible et nom non vide, dans la limite', () => {
    expect(accountProblems({ email: 'a@b.be', name: 'Ada', role: 'viewer' }, 100)).toEqual([])
    expect(accountProblems({ email: 'pas-un-email', name: 'Ada', role: 'viewer' }, 100)).toEqual(['email'])
    expect(accountProblems({ email: 'a@b.be', name: '   ', role: 'viewer' }, 100)).toEqual(['name'])
    expect(accountProblems({ email: '', name: '', role: 'viewer' }, 100)).toEqual(['email', 'name'])
    expect(accountProblems({ email: 'a@b.be', name: 'x'.repeat(101), role: 'viewer' }, 100)).toEqual(['name'])
    expect(accountProblems({ email: ' a@b.be ', name: 'Ada', role: 'viewer' }, 100)).toEqual([])
  })
  it('PATCH : seulement ce qui a changé (e-mail comparé sans casse), rien si rien n’a bougé', () => {
    const user = { email: 'ada@x.be', display_name: 'Ada', role: 'viewer' }
    expect(buildAccountPatch(user, { email: 'ADA@x.be ', name: ' Ada ', role: 'viewer' })).toEqual({})
    expect(buildAccountPatch(user, { email: 'ada@x.be', name: 'Ada L.', role: 'viewer' })).toEqual({ display_name: 'Ada L.' })
    expect(buildAccountPatch(user, { email: 'nouvelle@x.be', name: 'Ada', role: 'manager' })).toEqual({ email: 'nouvelle@x.be', role: 'manager' })
  })
  it('alertes d’un autre compte : on n’envoie que ce qui est choisi (l’API ne permet pas de lire ses réglages)', () => {
    expect(buildAlertBody('keep', 'keep')).toBeNull()
    expect(buildAlertBody('on', 'keep')).toEqual({ alert_email: true })
    expect(buildAlertBody('off', 'keep')).toEqual({ alert_email: false })
    expect(buildAlertBody('keep', 'critical')).toEqual({ alert_min_severity: 'critical' })
    expect(buildAlertBody('on', 'warning')).toEqual({ alert_email: true, alert_min_severity: 'warning' })
  })
  it('suppression : seulement un compte DÉSACTIVÉ qui n’est pas soi-même', () => {
    expect(canDeleteAccount({ id: 5, status: 'disabled' }, 1)).toBe(true)
    expect(canDeleteAccount({ id: 5, status: 'active' }, 1)).toBe(false)
    expect(canDeleteAccount({ id: 5, status: 'pending' }, 1)).toBe(false)
    expect(canDeleteAccount({ id: 1, status: 'disabled' }, 1)).toBe(false)
    expect(canDeleteAccount({ id: 5, status: 'disabled' }, undefined)).toBe(true)
  })
  it('suppression : confirmation par saisie de l’e-mail (sans casse ni espaces), jamais avec un champ vide', () => {
    expect(deleteConfirmMatches('ada@x.be', 'ada@x.be')).toBe(true)
    expect(deleteConfirmMatches('ada@x.be', '  ADA@x.be ')).toBe(true)
    expect(deleteConfirmMatches('ada@x.be', 'ada@x')).toBe(false)
    expect(deleteConfirmMatches('ada@x.be', '')).toBe(false)
    expect(deleteConfirmMatches('', '')).toBe(false)
  })
})

describe('sessions : liste et avertissement sur sa propre session', () => {
  const sessions = [
    { id: 'a', current: false, last_seen_at: '2026-11-20T10:00:00Z', created_at: '2026-11-01T10:00:00Z' },
    { id: 'b', current: false, last_seen_at: '2026-11-22T10:00:00Z', created_at: '2026-11-02T10:00:00Z' },
    { id: 'c', current: true, last_seen_at: null, created_at: '2026-11-03T10:00:00Z' },
    { id: 'd', current: false, last_seen_at: null, created_at: '2026-11-21T10:00:00Z' },
  ]
  it('la session courante d’abord, puis la plus récemment active (à défaut, la date d’ouverture)', () => {
    expect(sortSessions(sessions).map((s) => s.id)).toEqual(['c', 'b', 'd', 'a'])
    expect(sessions[0].id).toBe('a')                                                          // l’original n’est pas modifié
  })
  it('révoquer SA session, ou toutes les sessions de SON compte, déconnecte la personne qui agit', () => {
    expect(revokesOwnSession(sessions, 'c', false)).toBe(true)
    expect(revokesOwnSession(sessions, 'a', false)).toBe(false)
    expect(revokesOwnSession(sessions, 'all', false)).toBe(true)                              // une des sessions est la courante
    expect(revokesOwnSession(sessions.filter((s) => !s.current), 'all', false)).toBe(false)   // compte d'un autre : rien à craindre
    expect(revokesOwnSession([], 'all', true)).toBe(true)
    expect(revokesOwnSession(sessions, 'zzz', false)).toBe(false)
  })
})

describe('administration : section affichée', () => {
  it('sans section demandée : la première autorisée ; aucune autorisée : refusé', () => {
    expect(resolveSection(['accounts', 'audit', 'data'], null)).toEqual({ section: 'accounts', denied: false })
    expect(resolveSection(['data'], null)).toEqual({ section: 'data', denied: false })
    expect(resolveSection([], null)).toEqual({ section: null, denied: true })
  })
  it('section demandée : affichée si autorisée, sinon texte d’accès refusé', () => {
    expect(resolveSection(['accounts', 'audit'], 'audit')).toEqual({ section: 'audit', denied: false })
    expect(resolveSection(['data'], 'accounts')).toEqual({ section: 'accounts', denied: true })
    expect(resolveSection([], 'data')).toEqual({ section: 'data', denied: true })
  })
})
