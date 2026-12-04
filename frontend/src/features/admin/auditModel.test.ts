import { existsSync, readFileSync } from 'node:fs'
import { afterEach, describe, expect, it } from 'vitest'
import type { AuditRow } from '../../api/auditTypes'
import { en } from '../../i18n/en'
import { fr } from '../../i18n/fr'
import { it as itDict } from '../../i18n/it'
import { getLocale, setCurrentLang, translate, type TFunction } from '../../i18n/core'
import { toApiTime, zonedToEpoch } from '../../lib/time'
import {
  DEFAULT_AUDIT_FILTERS, KNOWN_ACTION_CODES, actionKey, authorText, changeLines, customRangeInvalid, describeAction, extraLines, fieldLabel, fmtAuditTime, fmtValue,
  hasActiveFilters, hasDetail, humanizeAction, mergePages, personText, projectText, tidyPhrase, toAuditQuery, type AuditFilters,
} from './auditModel'

const TZ = 'Europe/Brussels'
const t: TFunction = (key, params) => translate(key, params)
afterEach(() => setCurrentLang('en'))

let n = 0
const row = (over: Partial<AuditRow>): AuditRow => ({
  id: ++n, ts: '2026-11-20T09:30:15Z', actor: { id: 1, email: 'ada@x.be', name: 'Ada Lovelace' }, source: 'api', category: 'config', action: 'config.resource_add',
  project: 'usine_nord', target: { type: 'resource', code: 'vapeur', label: 'Vapeur' }, details: {}, ip: '10.0.0.7', ...over,
})

describe('catalogue des actions', () => {
  it('une clé de traduction pour chaque code du serveur (backend/flowmon/audit.py : ACTIONS), y compris config.flow_edit', () => {
    const path = new URL('../../../../backend/flowmon/audit.py', import.meta.url).pathname
    if (!existsSync(path)) return                                                      // dépôt sans backend (déploiement du seul frontend)
    const text = readFileSync(path, 'utf8')
    const block = text.slice(text.indexOf('ACTIONS: dict[str, str]'), text.indexOf('CATEGORIES ='))
    const codes = [...block.matchAll(/"((?:auth|account|config|data)\.[a-z_]+)"/g)].map((m) => m[1])
    expect(codes.length).toBeGreaterThanOrEqual(52)
    expect(codes).toContain('config.flow_edit')
    expect(codes.filter((c) => !actionKey(c))).toEqual([])                             // aucun code sans clé
    expect([...KNOWN_ACTION_CODES].sort()).toEqual([...codes].sort())                  // et aucune clé en trop
  })
  it('chaque clé existe dans les trois langues et fait une phrase non vide', () => {
    for (const code of KNOWN_ACTION_CODES) {
      const key = actionKey(code)!
      expect(key).toBe(`audit.action.${code}`)
      for (const dict of [en, fr, itDict] as Record<string, string>[]) expect(dict[key]?.trim(), key).toBeTruthy()
    }
  })
  it('un code inconnu n’a pas de clé ; on ne confond pas avec les propriétés héritées', () => {
    expect(actionKey('config.nouveau_truc')).toBeUndefined()
    expect(actionKey('inconnu')).toBeUndefined()
    expect(actionKey('constructor.name')).toBeUndefined()
    expect(actionKey('config.constructor')).toBeUndefined()
    expect(actionKey('')).toBeUndefined()
  })
  it('repli lisible', () => {
    expect(humanizeAction('config.price_version_edit')).toBe('config · price version edit')
    expect(humanizeAction('truc')).toBe('truc')
    expect(describeAction(row({ action: 'config.nouveau_truc', target: null }), t, TZ)).toBe('Other action: config · nouveau truc')
    setCurrentLang('fr')
    expect(describeAction(row({ action: 'x.y_z', target: null }), t, TZ)).toMatch(/^Autre action\s:\sx · y z$/)
  })
})

describe('phrase d’une action', () => {
  it('ajout d’une ressource : le libellé de la cible, jamais son code quand il y a un libellé', () => {
    expect(describeAction(row({}), t, TZ)).toBe('Added the resource Vapeur')
    expect(describeAction(row({ target: { type: 'resource', code: 'vapeur', label: null } }), t, TZ)).toBe('Added the resource vapeur')
  })
  it('purge des données simulées (ligne de commande) : phrase en en / fr / it, avec le nombre de lignes et l’usine, sans auteur', () => {
    const purge = row({ action: 'data.purge_simulated', category: 'data', actor: null, source: 'cli', ip: null, target: { type: 'project', code: 'usine_nord', label: 'Usine Nord' }, details: { count: 12345, rows: { measurement: 12000, price_hourly: 345 } } })
    expect(describeAction(purge, t, TZ)).toBe('Deleted the simulated data of Usine Nord (12345 rows)')
    expect(authorText(purge, t)).toBe(t('audit.person.cli'))
    setCurrentLang('fr')
    expect(describeAction(purge, t, TZ)).toMatch(/^A supprimé les données simulées de Usine Nord \(12\s?345 lignes\)$/)
    setCurrentLang('it')
    expect(describeAction(purge, t, TZ)).toMatch(/^Ha eliminato i dati simulati di Usine Nord \(12\s?345 righe\)$/)
    expect(describeAction({ ...purge, target: null, details: {} }, t, TZ)).not.toMatch(/[{}]/)
  })
  it('sans cible : pas de marqueur ni de séparateur qui traîne', () => {
    expect(describeAction(row({ action: 'config.source_add', target: null }), t, TZ)).toBe('Added a value source')
    expect(describeAction(row({ action: 'data.correct', target: null }), t, TZ)).not.toMatch(/[{}]|\(\s*\)/)
    expect(describeAction(row({ action: 'config.order', target: null }), t, TZ)).toBe('Changed the display order of the factory items')
  })
  it('connexion refusée : pas d’auteur, le compte visé est dans la cible ; la raison est traduite', () => {
    const failed = row({ action: 'auth.login_failed', category: 'auth', actor: null, project: null, target: { type: 'user', code: '7', label: 'lea@x.be' }, details: {} })
    expect(describeAction(failed, t, TZ)).toBe('Failed sign-in on the account lea@x.be')
    const blocked = row({ ...failed, id: 999, action: 'auth.login_blocked', details: { reason: 'pending' } })
    expect(describeAction(blocked, t, TZ)).toBe('Sign-in refused on the account lea@x.be (awaiting approval)')
    expect(describeAction({ ...blocked, details: { reason: 'disabled' } }, t, TZ)).toBe('Sign-in refused on the account lea@x.be (account disabled)')
    expect(describeAction({ ...blocked, details: {} }, t, TZ)).toBe('Sign-in refused on the account lea@x.be (—)')
    expect(authorText(failed, t)).toBe('Not signed in')
  })
  it('comptes : rôle traduit, portée de la déconnexion forcée', () => {
    const create = row({ action: 'account.create', category: 'account', project: null, target: { type: 'user', code: '8', label: 'bob@x.be' }, details: { role: 'manager', language: 'fr' } })
    expect(describeAction(create, t, TZ)).toBe('Created the account bob@x.be (role: Manager)')
    const one = row({ action: 'account.session_revoke', category: 'account', project: null, target: { type: 'user', code: '8', label: 'bob@x.be' }, details: { scope: 'one', count: 1 } })
    expect(describeAction(one, t, TZ)).toBe('Signed bob@x.be out: one session')
    expect(describeAction({ ...one, details: { scope: 'all', count: 3 } }, t, TZ)).toBe('Signed bob@x.be out: all sessions (3)')
  })
  it('correction d’une valeur : l’heure est dans le fuseau de l’usine', () => {
    const fix = row({ action: 'data.correct', category: 'data', target: { type: 'flow', code: 'a>b:elec', label: 'Compresseur' }, details: { hour: '2026-11-18T10:00:00+01:00', reason: 'capteur bloqué' } })
    expect(describeAction(fix, t, TZ)).toMatch(/^Corrected an hourly value of Compresseur \(18 Nov 2026, 10:00\)$/)
    expect(describeAction(fix, t, 'Asia/Tokyo')).toMatch(/\(18 Nov 2026, 18:00\)$/)
  })
  it('trois langues : la phrase existe et ne laisse aucun marqueur', () => {
    for (const lang of ['en', 'fr', 'it'] as const) {
      setCurrentLang(lang)
      for (const code of KNOWN_ACTION_CODES) {
        const s = describeAction(row({ action: code, details: { role: 'viewer', scope: 'all', count: 2, hour: '2026-11-18T10:00:00+01:00', reason: 'pending' } }), t, TZ)
        expect(s, `${lang} ${code}`).not.toMatch(/[{}]/)
        expect(s.length, `${lang} ${code}`).toBeGreaterThan(5)
      }
    }
  })
  it('tidyPhrase retire les restes d’un marqueur vide', () => {
    expect(tidyPhrase('Ajouté : ')).toBe('Ajouté')
    expect(tidyPhrase('Corrigé ( )')).toBe('Corrigé')
    expect(tidyPhrase('a   b')).toBe('a b')
    expect(tidyPhrase('Rôle (viewer)')).toBe('Rôle (viewer)')
  })
})

describe('personnes et usines', () => {
  it('nom (e-mail), l’un des deux, ou rien', () => {
    expect(personText({ id: 1, email: 'ada@x.be', name: 'Ada' })).toBe('Ada (ada@x.be)')
    expect(personText({ id: 1, email: 'ada@x.be', name: null })).toBe('ada@x.be')
    expect(personText({ id: 1, email: null, name: 'Ada' })).toBe('Ada')
    expect(personText({ id: 1, email: 'Ada@x.be', name: 'ada@x.be' })).toBe('ada@x.be')            // nom identique à l'e-mail : une seule fois
    expect(personText({ id: null, email: null, name: null })).toBeNull()
    expect(personText(null)).toBeNull()
  })
  it('colonne Personne : l’auteur, la ligne de commande, ou « sans auteur »', () => {
    expect(authorText(row({}), t)).toBe('Ada Lovelace (ada@x.be)')
    expect(authorText(row({ actor: null, source: 'cli' }), t)).toBe('Command line')
    expect(authorText(row({ actor: null }), t)).toBe('No author')
  })
  it('usine : son nom, sinon son code (usine supprimée), « commun » = null', () => {
    const names = new Map([['usine_nord', 'Usine Nord']])
    expect(projectText(row({ project: 'usine_nord' }), names)).toBe('Usine Nord')
    expect(projectText(row({ project: 'ancienne' }), names)).toBe('ancienne')
    expect(projectText(row({ project: null }), names)).toBeNull()
  })
})

describe('détail : changements', () => {
  const changes: Record<string, unknown> = { display_name: ['Ada', 'Ada L.'], role: ['viewer', 'admin'], enabled: [false, true], max: [null, 12.5], 'flow a>b:elec: usage': ['transit', 'consumption'], truc_inconnu: ['a', { x: 1 }] }
  it('une ligne « Champ : ancien → nouveau » par changement, dans l’ordre du serveur', () => {
    const lines = changeLines(row({ details: { changes } as unknown as AuditRow['details'] }), t)
    expect(lines).toEqual([
      'Display name: Ada → Ada L.',
      'Role: Viewer → Administrator',
      'Enabled: no → yes',
      'Maximum: — → 12.5',
      'Flow a>b:elec · Usage: transit → consumption',
      'truc inconnu: a → {"x":1}',
    ])
  })
  it('traduit aussi le libellé, en français avec la ponctuation de la langue', () => {
    setCurrentLang('fr')
    const lines = changeLines(row({ details: { changes: { role: ['viewer', 'admin'] } } as AuditRow['details'] }), t)
    expect(lines.map((l) => l.replace(/[\u00a0\u202f]/g, ' '))).toEqual(['Rôle : Lecteur → Administrateur'])      // espace insécable avant « : »
  })
  it('entrées mal formées ignorées ; pas de changements = liste vide', () => {
    expect(changeLines(row({ details: { changes: { a: 'oups', b: [1], c: [1, 2, 3], d: [1, 2] } } as unknown as AuditRow['details'] }), t)).toEqual(['d: 1 → 2'])
    expect(changeLines(row({ details: {} }), t)).toEqual([])
    expect(changeLines(row({ details: { changes: null } as unknown as AuditRow['details'] }), t)).toEqual([])
  })
  it('valeurs : vide, booléens, longs textes coupés', () => {
    expect(fmtValue('x', null, t)).toBe('—')
    expect(fmtValue('x', '', t)).toBe('—')
    expect(fmtValue('x', true, t)).toBe('yes')
    expect(fmtValue('x', 0, t)).toBe('0')
    expect(fmtValue('x', 'a'.repeat(300), t)).toHaveLength(141)
    expect(fmtValue('status', 'disabled', t)).toBe('Disabled')
    expect(fmtValue('severity', 'critical', t)).toBe('Critical')
    expect(fmtValue('role', 'rôle_maison', t)).toBe('rôle_maison')
  })
  it('intitulé de champ : traduit s’il est connu, sinon lisible', () => {
    expect(fieldLabel('valid_from', t)).toBe('Valid from')
    expect(fieldLabel('un_champ_nouveau', t)).toBe('un champ nouveau')
    expect(fieldLabel('constructor', t)).toBe('constructor')
  })
  it('lignes en plus : motif, heure, flux ajoutés et retirés', () => {
    const r = row({ details: { reason: 'capteur bloqué', hour: '2026-11-18T10:00:00+01:00', flows_added: ['a>b:elec', 'c>d:air'], flows_removed: [] } })
    expect(extraLines(r, t, TZ)).toEqual(['Reason: capteur bloqué', 'Hour: 18 Nov 2026, 10:00', 'Flows added: a>b:elec, c>d:air'])
    expect(extraLines(row({ action: 'auth.login_blocked', details: { reason: 'pending' } }), t, TZ)).toEqual([])   // `reason` d'une connexion refusée : déjà dans la phrase
    expect(extraLines(row({ action: 'data.correct', details: { reason: 'pending' } }), t, TZ)).toEqual(['Reason: pending'])
    expect(extraLines(row({ details: {} }), t, TZ)).toEqual([])
  })
  it('détail dépliable quand il y a quelque chose à montrer', () => {
    expect(hasDetail(row({ ip: '1.2.3.4' }))).toBe(true)
    expect(hasDetail(row({ ip: null, source: 'api', details: {} }))).toBe(false)
    expect(hasDetail(row({ ip: null, source: 'cli' }))).toBe(true)
    expect(hasDetail(row({ ip: null, details: { changes: { a: [1, 2] } } as AuditRow['details'] }))).toBe(true)
    expect(hasDetail(row({ ip: null, details: { reason: 'x' } }))).toBe(true)
  })
})

describe('filtres -> paramètres de l’API', () => {
  const now = Date.UTC(2026, 10, 23, 15, 30)                                              // lundi 23/11/2026 16:30 à Bruxelles
  const f = (over: Partial<AuditFilters>): AuditFilters => ({ ...DEFAULT_AUDIT_FILTERS, ...over })

  it('par défaut : 7 jours locaux, aujourd’hui compris (début de journée à l’heure de l’usine) ; rien d’autre', () => {
    const q = toAuditQuery(DEFAULT_AUDIT_FILTERS, now, TZ)
    expect(q).toEqual({ from: toApiTime(zonedToEpoch({ y: 2026, m: 11, d: 17 }, TZ)) })
    expect(q.from).toBe('2026-11-16T23:00:00Z')
    expect(Object.keys(q)).toEqual(['from'])
  })
  it('autres périodes : 24 heures glissantes, 30 et 90 jours, tout (aucune borne)', () => {
    expect(toAuditQuery(f({ period: '24h' }), now, TZ).from).toBe('2026-11-22T15:30:00Z')
    expect(toAuditQuery(f({ period: '30d' }), now, TZ).from).toBe('2026-10-24T22:00:00Z')    // 24/10 : encore l'heure d'été (UTC+2)
    expect(toAuditQuery(f({ period: '90d' }), now, TZ).from).toBe('2026-08-25T22:00:00Z')
    expect(toAuditQuery(f({ period: 'all' }), now, TZ)).toEqual({})
  })
  it('période libre : du jour de début inclus au jour de fin inclus (borne exclue = lendemain), à l’heure de l’usine', () => {
    const q = toAuditQuery(f({ period: 'custom', fromDate: '2026-11-01', toDate: '2026-11-03' }), now, TZ)
    expect(q).toEqual({ from: '2026-10-31T23:00:00Z', to: '2026-11-03T23:00:00Z' })
    expect(toAuditQuery(f({ period: 'custom', fromDate: '2026-11-01' }), now, TZ)).toEqual({ from: '2026-10-31T23:00:00Z' })
    expect(toAuditQuery(f({ period: 'custom', fromDate: 'pas une date', toDate: '' }), now, TZ)).toEqual({})
    expect(toAuditQuery(f({ period: 'custom', toDate: '2026-03-28' }), now, TZ)).toEqual({ to: '2026-03-28T23:00:00Z' })    // la nuit du changement d'heure : 29/03 00:00 = 23:00Z
  })
  it('catégorie, personne, usine, recherche : envoyés seulement s’ils sont renseignés', () => {
    const q = toAuditQuery(f({ period: 'all', category: 'config', actor: '12', project: 'none', q: '  vapeur ' }), now, TZ)
    expect(q).toEqual({ category: 'config', actor: 12, project: 'none', q: 'vapeur' })
    expect(toAuditQuery(f({ period: 'all', actor: 'abc', q: '   ' }), now, TZ)).toEqual({})
    expect(toAuditQuery(f({ period: 'all', actor: '-3' }), now, TZ)).toEqual({})
    expect(toAuditQuery(f({ period: 'all', q: 'x'.repeat(150) }), now, TZ).q).toHaveLength(100)
  })
  it('la requête ne change pas avec l’horloge si `now` est le même (clé de cache stable)', () => {
    expect(toAuditQuery(DEFAULT_AUDIT_FILTERS, now, TZ)).toEqual(toAuditQuery(DEFAULT_AUDIT_FILTERS, now, TZ))
  })
  it('filtres actifs (pour « Réinitialiser ») et période libre incohérente', () => {
    expect(hasActiveFilters(DEFAULT_AUDIT_FILTERS)).toBe(false)
    expect(hasActiveFilters(f({ period: '30d' }))).toBe(true)
    expect(hasActiveFilters(f({ q: ' ' }))).toBe(false)
    expect(hasActiveFilters(f({ category: 'auth' }))).toBe(true)
    expect(customRangeInvalid(f({ period: 'custom', fromDate: '2026-11-05', toDate: '2026-11-01' }))).toBe(true)
    expect(customRangeInvalid(f({ period: 'custom', fromDate: '2026-11-01', toDate: '2026-11-01' }))).toBe(false)
    expect(customRangeInvalid(f({ period: '7d', fromDate: '2026-11-05', toDate: '2026-11-01' }))).toBe(false)
  })
})

describe('pages et dates', () => {
  it('pages fusionnées sans doublon, dans l’ordre', () => {
    const a = row({ id: 30 }), b = row({ id: 29 }), c = row({ id: 28 })
    expect(mergePages([{ rows: [a, b] }, { rows: [b, c] }]).map((r) => r.id)).toEqual([30, 29, 28])
    expect(mergePages([])).toEqual([])
  })
  it('date et heure à la seconde, dans le fuseau de l’usine', () => {
    expect(fmtAuditTime('2026-11-20T09:30:15Z', TZ, getLocale())).toMatch(/20 Nov 2026.*10:30:15/)
    expect(fmtAuditTime('2026-07-20T09:30:15Z', TZ, getLocale())).toMatch(/11:30:15/)
    expect(fmtAuditTime(null, TZ, getLocale())).toBe('—')
    expect(fmtAuditTime('illisible', TZ, getLocale())).toBe('—')
  })
})
