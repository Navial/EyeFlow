/** Rendu (côté serveur) du journal : chargement, vide, erreur, lignes, « Charger plus ». Les requêtes sont remplacées par des états fabriqués. */
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { AuditFacets, AuditPage, AuditRow } from '../../api/auditTypes'
import { ApiError } from '../../api/client'
import { setCurrentLang } from '../../i18n/core'

interface PagesState {
  data?: { pages: AuditPage[] }
  isLoading?: boolean
  isError?: boolean
  error?: unknown
  hasNextPage?: boolean
  isFetching?: boolean
  isFetchingNextPage?: boolean
}
let pages: PagesState = {}
let facets: { data?: AuditFacets; isError?: boolean } = {}
const calls: unknown[] = []
vi.mock('./hooks', () => ({
  useAuditPages: (query: unknown, enabled: boolean) => { calls.push({ query, enabled }); return { refetch: async () => undefined, fetchNextPage: async () => undefined, ...pages } },
  useAuditFacets: () => ({ refetch: async () => undefined, ...facets }),
}))

import { AuditSection } from './AuditSection'

const FACETS: AuditFacets = {
  actors: [{ id: 1, email: 'ada@x.be', name: 'Ada Lovelace' }, { id: 9, email: 'ancien@x.be', name: null }],
  projects: [{ code: 'usine_nord', name: 'Usine Nord' }, { code: 'supprimee', name: 'supprimee' }],
  actions: ['config.resource_add'],
}
let n = 100
const row = (over: Partial<AuditRow>): AuditRow => ({
  id: --n, ts: '2026-11-20T09:30:15Z', actor: { id: 1, email: 'ada@x.be', name: 'Ada Lovelace' }, source: 'api', category: 'config', action: 'config.resource_add',
  project: 'usine_nord', target: { type: 'resource', code: 'vapeur', label: 'Vapeur' }, details: {}, ip: '10.0.0.7', ...over,
})
const html = (): string => renderToStaticMarkup(createElement(AuditSection, { timezone: 'Europe/Brussels' })).replace(/[  ]/g, ' ')

beforeEach(() => { pages = {}; facets = { data: FACETS }; calls.length = 0; setCurrentLang('en') })
afterEach(() => setCurrentLang('en'))

describe('Journal : états', () => {
  it('chargement : message, pas de tableau, pas de « vide »', () => {
    pages = { isLoading: true }
    const out = html()
    expect(out).toContain('Loading…')
    expect(out).not.toContain('<table')
    expect(out).not.toContain('No action in this period')
  })
  it('vide (aucun filtre) : « Aucune action sur cette période »', () => {
    pages = { data: { pages: [{ rows: [], next_before: null }] } }
    const out = html()
    expect(out).toContain('No action in this period.')
    expect(out).not.toContain('<table')
  })
  it('erreur sans donnée : message d’erreur et « Réessayer » ; pas de « vide » trompeur', () => {
    pages = { isError: true, error: new ApiError('x', 403, 'no', 'forbidden') }
    const out = html()
    expect(out).toContain('role="alert"')
    expect(out).toContain('Retry')
    expect(out).not.toContain('No action in this period')
  })
  it('lignes : date à la seconde dans le fuseau de l’usine, personne, phrase, usine, bouton de détail', () => {
    pages = { data: { pages: [{ rows: [row({})], next_before: null }] } }
    const out = html()
    expect(out).toContain('20 Nov 2026, 10:30:15')
    expect(out).toContain('Ada Lovelace (ada@x.be)')
    expect(out).toContain('Added the resource Vapeur')
    expect(out).toContain('Usine Nord')
    expect(out).toContain('aria-expanded="false"')
    expect(out).toContain('1 entry shown')
    expect(out).not.toContain('Load more')
    expect(out).not.toContain('audit-detail-row')                          // le détail est replié
  })
  it('action commune (comptes) : « Commun » ; connexion refusée : sans auteur, le compte visé est dans la phrase', () => {
    pages = { data: { pages: [{ rows: [
      row({ action: 'auth.login_failed', category: 'auth', actor: null, project: null, target: { type: 'user', code: '7', label: 'lea@x.be' } }),
    ], next_before: null }] } }
    const out = html()
    expect(out).toContain('Failed sign-in on the account lea@x.be')
    expect(out).toContain('Not signed in')
    expect(out).toContain('>Common<')
  })
  it('code d’action inconnu : repli lisible, jamais d’erreur', () => {
    pages = { data: { pages: [{ rows: [row({ action: 'config.nouveau_truc', target: null })], next_before: null }] } }
    expect(html()).toContain('Other action: config · nouveau truc')
  })
  it('« Charger plus » seulement s’il reste des lignes ; plusieurs pages = une seule liste', () => {
    pages = { data: { pages: [{ rows: [row({ id: 50 }), row({ id: 49 })], next_before: 49 }, { rows: [row({ id: 48 })], next_before: 48 }] }, hasNextPage: true }
    const out = html()
    expect(out).toContain('Load more')
    expect(out).toContain('3 entries shown')
    expect(out.match(/class="audit-row/g)).toHaveLength(3)
    pages = { ...pages, isFetchingNextPage: true }
    expect(html()).toMatch(/<button type="button" class="btn" disabled="">Loading…</)
  })
  it('filtres : période de 7 jours par défaut, personnes et usines des facettes (comptes supprimés compris), « Commun »', () => {
    pages = { data: { pages: [{ rows: [], next_before: null }] } }
    const out = html()
    expect(out).toMatch(/<option value="7d" selected="">Last 7 days</)
    expect(out).toContain('<option value="1">Ada Lovelace (ada@x.be)</option>')
    expect(out).toContain('<option value="9">ancien@x.be</option>')
    expect(out).toContain('<option value="usine_nord">Usine Nord</option>')
    expect(out).toContain('<option value="none">Common (accounts)</option>')
    expect(out).toContain('<option value="auth">Sign-ins</option>')
    expect(out).not.toContain('Reset the filters')                         // rien n'est filtré
    expect(out).not.toContain('type="date"')                               // les dates libres n'apparaissent qu'avec « Dates au choix »
  })
  it('la requête envoyée : une borne de début (7 jours) et rien d’autre', () => {
    pages = { data: { pages: [{ rows: [], next_before: null }] } }
    html()
    const first = calls[0] as { query: Record<string, unknown>; enabled: boolean }
    expect(Object.keys(first.query)).toEqual(['from'])
    expect(first.enabled).toBe(true)
  })
  it('listes de filtres indisponibles : le journal reste lisible, un mot l’explique', () => {
    facets = { isError: true }
    pages = { data: { pages: [{ rows: [row({})], next_before: null }] } }
    const out = html()
    expect(out).toContain('could not be loaded')
    expect(out).toContain('Added the resource Vapeur')
  })
  it('lecture seule : aucun bouton de modification ni de suppression', () => {
    pages = { data: { pages: [{ rows: [row({})], next_before: null }] } }
    const out = html()
    expect(out).not.toMatch(/Delete|Edit<|Remove/)
    expect(out).not.toContain('btn-danger')
  })
  it('trois langues : titre et phrase', () => {
    pages = { data: { pages: [{ rows: [row({})], next_before: null }] } }
    for (const [lang, title, phrase] of [['fr', 'Journal d&#x27;audit', 'A ajouté la ressource Vapeur'], ['it', 'Registro delle attività', 'Ha aggiunto la risorsa Vapeur']] as const) {
      setCurrentLang(lang)
      const out = html()
      expect(out).toContain(title)
      expect(out).toContain(phrase)
    }
  })
})

describe('Journal : détail d’une ligne', () => {
  it('changements « Champ : ancien → nouveau », motif, heure, source et adresse IP', async () => {
    const { AuditDetail } = await import('./AuditSection')
    const r = row({ action: 'data.correct', details: { changes: { quantity: [12, 14.5] }, reason: 'capteur bloqué', hour: '2026-11-18T10:00:00+01:00' } as AuditRow['details'], ip: '203.0.113.9' })
    const out = renderToStaticMarkup(createElement(AuditDetail, { row: r, timezone: 'Europe/Brussels' })).replace(/[  ]/g, ' ')
    expect(out).toContain('Quantity: 12 → 14.5')
    expect(out).toContain('Reason: capteur bloqué')
    expect(out).toContain('Hour: 18 Nov 2026, 10:00')
    expect(out).toContain('Source: application')
    expect(out).toContain('IP address: 203.0.113.9')
    expect(out).toContain('Code: data.correct')
  })
  it('ligne de commande : source indiquée, pas d’IP', async () => {
    const { AuditDetail } = await import('./AuditSection')
    const out = renderToStaticMarkup(createElement(AuditDetail, { row: row({ actor: null, source: 'cli', ip: null, details: {} }), timezone: 'Europe/Brussels' }))
    expect(out).toContain('Source: command line')
    expect(out).not.toContain('IP address')
  })
})
