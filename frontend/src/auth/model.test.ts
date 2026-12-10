import { afterEach, describe, expect, it } from 'vitest'
import type { AuthUser } from '../api/authTypes'
import { ApiError } from '../api/client'
import { hasKey, setCurrentLang, translate, translateIn, LANGS } from '../i18n'
import { authErrorKey, authErrorTone, isKnownCode, isRateLimited, retryAfterOf } from './errors'
import { PERMISSION_KEYS, ROLE_KEYS, permissionLabel, roleLabel } from './labels'
import {
  MIN_PASSWORD, adminAccess, allowedAdminSections, canAckAlerts, canCorrectData, canManageAccounts, canReadAudit, parseAdminSection, canReadData, canEditConfig, canEditPrices, canSeeCosts, hasPermission, initials, looksLikeEmail, passwordChecks, passwordOk, resolveAuthState, sameUser, secondsLeft, userOf,
} from './model'

const user = (over: Partial<AuthUser> = {}): AuthUser => ({
  id: 1, email: 'a@b.be', display_name: 'Ada Lovelace', role: 'viewer', status: 'active', language: null, must_change_password: false,
  permissions: ['data.read'], ...over,
})
const admin = user({ id: 2, role: 'admin', permissions: ['data.read', 'users.manage'] })

describe('état d’authentification (resolveAuthState)', () => {
  it('chargement tant que /health ou /auth/me n’ont pas répondu', () => {
    expect(resolveAuthState(null, null)).toEqual({ kind: 'loading' })
    expect(resolveAuthState({ auth: 'on' }, null)).toEqual({ kind: 'loading' })
  })
  it('API injoignable ou en erreur : « unreachable », avec l’erreur', () => {
    const e = new Error('réseau')
    expect(resolveAuthState({ error: e }, null)).toEqual({ kind: 'unreachable', error: e })
    expect(resolveAuthState({ auth: 'on' }, { error: e })).toEqual({ kind: 'unreachable', error: e })
  })
  it('auth « off » : l’application s’ouvre sans connexion, même sans réponse de /auth/me', () => {
    expect(resolveAuthState({ auth: 'off' }, null)).toEqual({ kind: 'off' })
    expect(resolveAuthState({ auth: 'off' }, 'anonymous')).toEqual({ kind: 'off' })
  })
  it('auth active et pas de session : écran de connexion', () => {
    expect(resolveAuthState({ auth: 'on' }, 'anonymous')).toEqual({ kind: 'anonymous' })
  })
  it('session valide : prête ; mot de passe temporaire : changement obligatoire avant tout', () => {
    expect(resolveAuthState({ auth: 'on' }, { user: user() })).toEqual({ kind: 'ready', user: user() })
    const temp = user({ must_change_password: true })
    expect(resolveAuthState({ auth: 'on' }, { user: temp })).toEqual({ kind: 'must_change', user: temp })
  })
  it('un compte en attente ou désactivé n’ouvre jamais l’application', () => {
    expect(resolveAuthState({ auth: 'on' }, { user: user({ status: 'pending' }) })).toEqual({ kind: 'anonymous' })
    expect(resolveAuthState({ auth: 'on' }, { user: user({ status: 'disabled' }) })).toEqual({ kind: 'anonymous' })
  })
  it('userOf : l’utilisateur seulement quand il est connecté (même avec un mot de passe à changer)', () => {
    expect(userOf({ kind: 'ready', user: user() })?.id).toBe(1)
    expect(userOf({ kind: 'must_change', user: user() })?.id).toBe(1)
    for (const s of [{ kind: 'off' }, { kind: 'anonymous' }, { kind: 'loading' }] as const) expect(userOf(s)).toBeNull()
  })
})

describe('permissions', () => {
  it('hasPermission lit `permissions` de /auth/me', () => {
    expect(hasPermission(admin, 'users.manage')).toBe(true)
    expect(hasPermission(user(), 'users.manage')).toBe(false)
    expect(hasPermission(user(), 'data.read')).toBe(true)
    expect(hasPermission(null, 'data.read')).toBe(false)
    expect(hasPermission(undefined, 'users.manage')).toBe(false)
  })
  it('accès à la page d’administration : seulement avec users.manage ; sans authentification il n’y a rien à gérer', () => {
    expect(adminAccess({ kind: 'ready', user: admin })).toBe('allowed')
    expect(adminAccess({ kind: 'ready', user: user() })).toBe('denied')
    expect(adminAccess({ kind: 'anonymous' })).toBe('denied')
    expect(adminAccess({ kind: 'must_change', user: admin })).toBe('denied')
    expect(adminAccess({ kind: 'off' })).toBe('auth-off')
  })
  it('administration : une des trois permissions suffit (users.manage, audit.read, data.correct)', () => {
    const only = (...permissions: string[]) => ({ kind: 'ready', user: user({ permissions: ['data.read', ...permissions] }) }) as const
    expect(adminAccess(only('audit.read'))).toBe('allowed')
    expect(adminAccess(only('data.correct'))).toBe('allowed')
    expect(adminAccess(only('users.manage'))).toBe('allowed')
    expect(adminAccess(only())).toBe('denied')
    expect(adminAccess({ kind: 'must_change', user: user({ permissions: ['audit.read'] }) })).toBe('denied')
  })
  it('une fonction par section : comptes, journal, données (jamais ouvertes sans authentification)', () => {
    const only = (...permissions: string[]) => ({ kind: 'ready', user: user({ permissions }) }) as const
    expect([canManageAccounts(only('users.manage')), canReadAudit(only('users.manage')), canCorrectData(only('users.manage'))]).toEqual([true, false, false])
    expect([canManageAccounts(only('audit.read')), canReadAudit(only('audit.read')), canCorrectData(only('audit.read'))]).toEqual([false, true, false])
    expect([canManageAccounts(only('data.correct')), canReadAudit(only('data.correct')), canCorrectData(only('data.correct'))]).toEqual([false, false, true])
    for (const f of [canManageAccounts, canReadAudit, canCorrectData]) {
      expect(f({ kind: 'off' })).toBe(false)
      expect(f({ kind: 'anonymous' })).toBe(false)
      expect(f({ kind: 'must_change', user: user({ permissions: ['users.manage', 'audit.read', 'data.correct'] }) })).toBe(false)
    }
  })
  it('sections autorisées dans l’ordre des onglets : l’administrateur voit cinq sections, le gestionnaire « Capteurs » et « Données »', () => {
    const admin3 = { kind: 'ready', user: user({ role: 'admin', permissions: ['data.read', 'users.manage', 'config.edit', 'audit.read', 'data.correct'] }) } as const
    const manager = { kind: 'ready', user: user({ role: 'manager', permissions: ['data.read', 'data.correct', 'config.edit'] }) } as const
    expect(allowedAdminSections(admin3)).toEqual(['accounts', 'sensors', 'notifications', 'audit', 'data'])
    expect(allowedAdminSections(manager)).toEqual(['sensors', 'data'])
    expect(allowedAdminSections({ kind: 'ready', user: user() })).toEqual([])
    expect(allowedAdminSections({ kind: 'off' })).toEqual([])
  })
  it('?section= : valeur connue ou null', () => {
    expect(parseAdminSection('audit')).toBe('audit')
    expect(parseAdminSection('accounts')).toBe('accounts')
    expect(parseAdminSection('data')).toBe('data')
    expect(parseAdminSection('sensors')).toBe('sensors')
    expect(parseAdminSection('autre')).toBeNull()
    expect(parseAdminSection('')).toBeNull()
    expect(parseAdminSection(null)).toBeNull()
    expect(parseAdminSection('constructor')).toBeNull()
  })
  it('édition de la configuration : permission config.edit ; sans authentification, ouverte comme le serveur', () => {
    expect(canEditConfig({ kind: 'ready', user: user({ role: 'manager', permissions: ['data.read', 'config.edit'] }) })).toBe(true)
    expect(canEditConfig({ kind: 'ready', user: user() })).toBe(false)
    expect(canSeeCosts({ kind: 'ready', user: user({ permissions: ['data.read', 'finance.read'] }) })).toBe(true)
    expect(canSeeCosts({ kind: 'ready', user: user() })).toBe(false)          // l'ouvrier : pas d'euros
    expect(canSeeCosts({ kind: 'must_change', user: user({ permissions: ['finance.read'] }) })).toBe(false)
    expect(canSeeCosts({ kind: 'off' })).toBe(true)
    expect(canEditPrices({ kind: 'ready', user: user({ role: 'manager', permissions: ['data.read', 'finance.read', 'finance.edit'] }) })).toBe(true)
    expect(canEditPrices({ kind: 'ready', user: user({ permissions: ['data.read', 'finance.read'] }) })).toBe(false)     // le lecteur voit les prix, ne les saisit pas
    expect(canEditPrices({ kind: 'must_change', user: user({ permissions: ['finance.edit'] }) })).toBe(false)
    expect(canEditPrices({ kind: 'anonymous' })).toBe(false)
    expect(canEditPrices({ kind: 'off' })).toBe(true)
    expect(canEditConfig({ kind: 'must_change', user: user({ permissions: ['config.edit'] }) })).toBe(false)
    expect(canEditConfig({ kind: 'anonymous' })).toBe(false)
    expect(canEditConfig({ kind: 'off' })).toBe(true)
  })
  it('acquitter une alerte : permission alerts.ack (pas le lecteur) ; sans authentification, ouvert comme le serveur', () => {
    expect(canAckAlerts({ kind: 'ready', user: user({ role: 'ouvrier', permissions: ['data.read', 'alerts.ack'] }) })).toBe(true)
    expect(canAckAlerts({ kind: 'ready', user: user() })).toBe(false)
    expect(canAckAlerts({ kind: 'must_change', user: user({ permissions: ['alerts.ack'] }) })).toBe(false)
    expect(canAckAlerts({ kind: 'anonymous' })).toBe(false)
    expect(canAckAlerts({ kind: 'off' })).toBe(true)
  })
  it('paramètres de l’usine (engrenage) : permission data.read, donc tout compte actif ; sans authentification, ouvert', () => {
    expect(canReadData({ kind: 'ready', user: user() })).toBe(true)
    expect(canReadData({ kind: 'ready', user: user({ permissions: [] }) })).toBe(false)
    expect(canReadData({ kind: 'must_change', user: user() })).toBe(false)
    expect(canReadData({ kind: 'anonymous' })).toBe(false)
    expect(canReadData({ kind: 'off' })).toBe(true)
  })
  it('sameUser : égalité de toutes les données affichées (la relecture périodique ne redessine rien si rien n’a changé)', () => {
    expect(sameUser(admin, { ...admin, permissions: [...admin.permissions] })).toBe(true)
    expect(sameUser(admin, { ...admin, role: 'manager' })).toBe(false)
    expect(sameUser(admin, { ...admin, permissions: ['data.read'] })).toBe(false)
    expect(sameUser(user(), user({ language: 'fr' }))).toBe(false)
    expect(sameUser(user(), user({ must_change_password: true }))).toBe(false)
  })
  it('initiales : première lettre du premier et du dernier mot', () => {
    expect(initials('Ada Lovelace')).toBe('AL')
    expect(initials('  marie   claire  dupont ')).toBe('MD')
    expect(initials('Léa')).toBe('L')
    expect(initials('')).toBe('?')
    expect(initials('élodie Ünal')).toBe('ÉÜ')
  })
})

describe('mots de passe et formulaires', () => {
  it('8 caractères minimum, comme le serveur', () => {
    expect(MIN_PASSWORD).toBe(8)
    expect(passwordChecks('1234567', '1234567').longEnough).toBe(false)
    expect(passwordChecks('12345678', '12345678').longEnough).toBe(true)
    expect(passwordChecks('éééééééé', 'éééééééé').longEnough).toBe(true)      // 8 caractères (et non 16 octets)
  })
  it('confirmation identique et non vide ; différent de l’ancien mot de passe quand il y en a un', () => {
    expect(passwordChecks('abcdefgh', 'abcdefgX').matches).toBe(false)
    expect(passwordChecks('', '').matches).toBe(false)
    expect(passwordChecks('abcdefgh', 'abcdefgh', 'abcdefgh').differs).toBe(false)
    expect(passwordChecks('abcdefgh', 'abcdefgh', 'autre-mdp').differs).toBe(true)
    expect(passwordChecks('abcdefgh', 'abcdefgh').differs).toBe(true)
    expect(passwordOk(passwordChecks('abcdefgh', 'abcdefgh', 'x'))).toBe(true)
    expect(passwordOk(passwordChecks('abcdefgh', 'abcdefgh', 'abcdefgh'))).toBe(false)
    expect(passwordOk(passwordChecks('court', 'court'))).toBe(false)
  })
  it('forme d’une adresse e-mail', () => {
    for (const ok of ['a@b.be', ' marie@flowmon.test ', 'x.y+z@sub.exemple.com']) expect(looksLikeEmail(ok), ok).toBe(true)
    for (const bad of ['', 'abc', 'a@b', '@b.be', 'a b@c.de', 'a@@b.be']) expect(looksLikeEmail(bad), bad).toBe(false)
  })
  it('compte à rebours : arrondi au supérieur, jamais négatif', () => {
    expect(secondsLeft(60_000, 0)).toBe(60)
    expect(secondsLeft(60_000, 59_001)).toBe(1)
    expect(secondsLeft(60_000, 60_000)).toBe(0)
    expect(secondsLeft(60_000, 90_000)).toBe(0)
  })
})

describe('codes d’erreur -> messages', () => {
  const err = (status: number, code: string, retryAfter: number | null = null) => new ApiError('x', status, 'detail', code, retryAfter)
  afterEach(() => setCurrentLang('en'))

  const CODES: [number, string][] = [
    [401, 'invalid_credentials'], [403, 'account_pending'], [403, 'account_disabled'], [429, 'too_many_attempts'], [409, 'email_taken'],
    [422, 'invalid_email'], [422, 'invalid_display_name'], [422, 'weak_password'], [422, 'validation_error'], [401, 'not_authenticated'],
    [403, 'must_change_password'], [403, 'forbidden'], [429, 'too_many_registrations'], [503, 'registrations_full'], [409, 'last_admin'], [404, 'not_found'], [409, 'invalid_state'], [422, 'invalid_role'],
  ]
  it('chaque code du contrat du flux B a son message propre (pas le message générique du statut)', () => {
    for (const [status, code] of CODES) {
      const key = authErrorKey(err(status, code))
      expect(key, code).toMatch(/^(auth|admin)\.error\./)
      expect(hasKey(key), key).toBe(true)
      expect(isKnownCode(code), code).toBe(true)
    }
  })
  it('chaque message existe en anglais, français et italien, et se distingue d’une langue à l’autre', () => {
    const params = { seconds: 42, min: 8, max: 100, status: 500 }
    for (const [status, code] of CODES) {
      const key = authErrorKey(err(status, code))
      const texts = LANGS.map((l) => translateIn(l, key, params))
      for (const text of texts) expect(text, `${code} ${text}`).not.toMatch(/\{\w+\}/)
      expect(new Set(texts).size, code).toBe(3)
    }
  })
  it('« compte en attente » et « compte désactivé » sont des messages distincts de « identifiants invalides »', () => {
    const keys = ['invalid_credentials', 'account_pending', 'account_disabled'].map((c) => authErrorKey(err(401, c)))
    expect(new Set(keys).size).toBe(3)
  })
  it('« trop de tentatives » : le message donne les secondes d’attente (Retry-After), dans la langue courante', () => {
    const e = err(429, 'too_many_attempts', 57)
    expect(isRateLimited(e)).toBe(true)
    expect(retryAfterOf(e)).toBe(57)
    expect(retryAfterOf(err(429, 'too_many_attempts'))).toBe(60)
    expect(translate(authErrorKey(e), { seconds: retryAfterOf(e) })).toBe('Too many failed attempts. Try again in 57 s.')
    setCurrentLang('fr')
    expect(translate(authErrorKey(e), { seconds: 57 })).toBe('Trop de tentatives échouées. Réessayez dans 57 s.')
    expect(isRateLimited(err(401, 'invalid_credentials'))).toBe(false)
    expect(isRateLimited(new Error('x'))).toBe(false)
  })
  it('`invalid_credentials` veut dire « mot de passe actuel incorrect » au changement de mot de passe', () => {
    expect(authErrorKey(err(401, 'invalid_credentials'), 'login')).toBe('auth.error.invalid_credentials')
    expect(authErrorKey(err(401, 'invalid_credentials'), 'password')).toBe('auth.error.current_password')
    expect(translateIn('fr', 'auth.error.current_password')).toContain('actuel')
  })
  it('code inconnu ou absent : le message du statut HTTP (réseau, serveur...)', () => {
    expect(authErrorKey(err(0, ''))).toBe('error.network')
    expect(authErrorKey(err(500, ''))).toBe('error.server')
    expect(authErrorKey(err(418, 'teapot'))).toBe('error.generic')
    expect(authErrorKey(new Error('boum'))).toBe('error.generic')
    expect(isKnownCode('teapot')).toBe(false)
  })
  it('seul « compte en attente » est une information, le reste une erreur', () => {
    expect(authErrorTone(err(403, 'account_pending'))).toBe('info')
    expect(authErrorTone(err(403, 'account_disabled'))).toBe('error')
    expect(authErrorTone(err(401, 'invalid_credentials'))).toBe('error')
    expect(authErrorTone(null)).toBe('error')
  })
  it('last_admin est expliqué (il faut un autre administrateur)', () => {
    expect(translateIn('en', authErrorKey(err(409, 'last_admin'), 'admin'))).toMatch(/at least one active administrator/)
    expect(translateIn('fr', authErrorKey(err(409, 'last_admin'), 'admin'))).toMatch(/au moins un administrateur actif/)
    expect(translateIn('it', authErrorKey(err(409, 'last_admin'), 'admin'))).toMatch(/almeno un amministratore attivo/)
  })
})

describe('libellés des rôles et des permissions', () => {
  afterEach(() => setCurrentLang('en'))
  it('quatre rôles connus, traduits ; un rôle inconnu garde le libellé de l’API puis son code', () => {
    const t = (k: Parameters<typeof translate>[0]) => translate(k)
    expect(Object.keys(ROLE_KEYS).sort()).toEqual(['admin', 'manager', 'ouvrier', 'viewer'])
    expect(roleLabel(t, 'admin')).toBe('Administrator')
    setCurrentLang('fr')
    expect(roleLabel(t, 'viewer')).toBe('Lecteur')
    expect(roleLabel(t, 'ouvrier')).toBe('Ouvrier')
    expect(roleLabel(t, 'stagiaire', 'Intern')).toBe('Intern')
    expect(roleLabel(t, 'stagiaire')).toBe('stagiaire')
  })
  it('permissions du registre du serveur (data.read, finance.read, finance.edit, users.manage, config.edit, wiki.edit, alerts.ack, audit.read, data.correct) traduites ; une inconnue reste son code', () => {
    const t = (k: Parameters<typeof translate>[0]) => translate(k)
    expect(Object.keys(PERMISSION_KEYS).sort()).toEqual(['alerts.ack', 'audit.read', 'config.edit', 'data.correct', 'data.read', 'finance.edit', 'finance.read', 'users.manage', 'wiki.edit'])
    expect(permissionLabel(t, 'alerts.ack')).toBe('Acknowledge alerts')
    expect(permissionLabel(t, 'users.manage')).toBe('Manage user accounts and roles')
    expect(permissionLabel(t, 'reports.export')).toBe('reports.export')
  })
})
