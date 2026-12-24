/**
 * Rendu de la section « Sources » côté serveur (sans navigateur) avec des données semées dans le cache : attrape les erreurs d'exécution
 * du JSX (clé manquante, champ absent, hook mal placé) et vérifie ce que la personne lit : libellés, états avec icône, alerte, actions selon les droits.
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createElement, type ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { FlowSource, FlowSourcesResponse, SourceEvent } from '../../api/types'
import { setCurrentLang } from '../../i18n/core'
import { defaultPeriod } from './model'

let canEdit = true
vi.mock('../../auth/AuthContext', () => ({ useAuth: () => ({ state: canEdit ? { kind: 'off' } : { kind: 'ready', user: { permissions: ['data.read'] } } }) }))
vi.mock('../../state/theme', () => ({ useTheme: () => ({ mode: 'auto', resolved: 'dark', cycle: () => undefined }) }))

const TZ = 'Europe/Brussels'
const FLOW = 'compresseur>reseau_air:air'
const stats = (over: Partial<FlowSource['stats']>): FlowSource['stats'] => ({ hours: 100, total: 5000, reference_hours: 0, gap_pct: null, last_ts: null, ...over })
const src = (over: Partial<FlowSource> & { code: string }): FlowSource => ({
  kind: 'sensor', name: over.code, method: null, params: {}, priority: 1, status: 'active', state: 'ok', valid_from: null, valid_to: null, stale_after_hours: 3,
  drift_tolerance_pct: null, origin: 'app', sensor: null, stats: stats({}), ...over,
})

function response(over: Partial<FlowSourcesResponse> = {}): FlowSourcesResponse {
  return {
    flow: { code: FLOW, name: 'Air', resource: 'air', unit: 'Nm3', from_entity: 'compresseur', to_entity: 'reseau_air' },
    period: { from: '2026-11-12', to: '2026-11-19' }, current_reference: 'est_nominal',
    reference_shares: { sensor: 0.6, estimate: 0.3, manual: 0.1 },
    sources: [
      src({ code: 'cpt_air', name: 'Débitmètre air', custom_name: 'Débitmètre air', priority: 1, state: 'silent', sensor: { code: 'cpt_air', model: 'DM-1', protocol: 'modbus', status: 'installed', connection: {} }, stats: stats({ reference_hours: 100, last_ts: '2026-11-18T09:00:00+01:00' }) }),
      src({ code: 'est_nominal', name: 'Puissance nominale', kind: 'estimate', method: 'nominal_power', priority: 2, stats: stats({ reference_hours: 40, gap_pct: -3.2, last_ts: '2026-11-18T13:00:00+01:00' }) }),
      src({ code: 'rel_index', name: 'Relevé index', kind: 'manual', priority: 3, state: 'planned', status: 'planned', stats: stats({ gap_pct: 12.34 }) }),
      src({ code: 'cpt_ancien', name: 'Ancien capteur', priority: 4, status: 'retired', state: 'retired' }),
    ],
    events: [{
      id: 1, flow_code: FLOW, flow_name: 'Air', source_code: 'cpt_air', source_name: 'Débitmètre air', kind: 'fallback', started_at: '2026-11-18T10:00:00+01:00',
      ended_at: null, hours: 4, fallback_to: 'est_nominal',
    }],
    ...over,
  }
}

function render(data: FlowSourcesResponse | null, flow = FLOW, embedded = false): string {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  qc.setQueryData(['site'], { timezone: TZ, currency: 'EUR' })
  const p = defaultPeriod(Date.now(), TZ)
  if (data) qc.setQueryData(['sources', 'flow', flow, p.from, p.to], data)
  // La typographie française met des espaces insécables avant « : » et « % » : on compare avec des espaces ordinaires.
  return renderToStaticMarkup(createElement(QueryClientProvider, { client: qc }, createElement(Section, { flow, embedded }) as ReactNode)).replace(/[\u00a0\u202f]/g, ' ')
}

import { SourcesSection } from './SourcesSection'
const Section = SourcesSection

beforeEach(() => { canEdit = true; setCurrentLang('fr') })
afterEach(() => setCurrentLang('en'))

describe('SourcesSection (rendu)', () => {
  it('rien tant que la réponse n’est pas arrivée', () => {
    expect(render(null)).toBe('')
  })

  it('flux sans source : une phrase simple et, si on a le droit, le bouton d’ajout', () => {
    const html = render(response({ sources: [], events: [], current_reference: null, reference_shares: { sensor: 0, estimate: 0, manual: 0 } }))
    expect(html).toContain('Aucune source déclarée : les valeurs sont enregistrées directement.')
    expect(html).toContain('Ajouter une source')
    expect(html).not.toContain('src-list')
  })

  it('capteur : le modèle est affiché, jamais le protocole ni la connexion (champs sans effet : NOTES_O §5.5)', () => {
    const html = render(response())
    expect(html).toContain('DM-1')
    expect(html).not.toMatch(/Modbus|MQTT|rotocole|onnexion/)
  })

  it('capteur jamais reçu, sans relais : « Jamais reçu », jamais « une autre source a pris le relais » (non-régression T1.5)', () => {
    const never = src({ code: 'cpt_osmo', name: 'Compteur osmoseur', state: 'never', relayed: false, stats: stats({ hours: 0, total: 0 }) })
    const html = render(response({ sources: [never], events: [], current_reference: null }))
    expect(html).toContain('Jamais reçu')
    expect(html).not.toContain('Silencieux')
    expect(html).not.toContain('a pris le relais')
    expect(html).toContain('aucune autre source ne prend le relais')
    const silent = src({ code: 'cpt_osmo', name: 'Compteur osmoseur', state: 'silent', relayed: false })
    expect(render(response({ sources: [silent], events: [], current_reference: null }))).not.toContain('a pris le relais')
    const relayed = src({ code: 'cpt_osmo', name: 'Compteur osmoseur', state: 'silent', relayed: true })
    expect(render(response({ sources: [relayed], events: [], current_reference: null }))).toContain('une autre source a pris le relais')
  })

  it('capteur : nature, facteur et rebouclage affichés tels que renvoyés ; rien pour un champ absent ; jamais l’écart maximal', () => {
    const sensor = (extra: object) => ({ code: 'cpt_air', model: 'DM-1', protocol: 'other', status: 'installed', connection: {}, ...extra })
    const only = (s: FlowSource) => render(response({ sources: [s], events: [], current_reference: s.code }))
    const full = only(src({ code: 'cpt_air', name: 'Débitmètre air', sensor: sensor({ nature: 'index', factor: 0.001, rollover: 99999, max_gap_minutes: 15 }) }))
    expect(full).toContain('Un index cumulé de compteur')
    expect(full).toContain('0,001')
    expect(full).toContain('Valeur de rebouclage')
    expect(full).not.toContain('15 min')
    expect(full).not.toContain('Écart maximal entre deux lectures')
    const rate = only(src({ code: 'cpt_air', name: 'Débitmètre air', sensor: sensor({ nature: 'rate', factor: 1, rollover: null, max_gap_minutes: 5 }) }))
    expect(rate).toContain('Un débit ou une puissance instantanés')
    expect(rate).not.toContain('Valeur de rebouclage')
    expect(rate).not.toContain('5 min')
    const old = only(src({ code: 'cpt_air', name: 'Débitmètre air', sensor: sensor({}) }))
    expect(old).not.toContain('Facteur')
  })

  it('flux sans source, lecture seule : la phrase sans bouton', () => {
    canEdit = false
    const html = render(response({ sources: [], events: [] }))
    expect(html).toContain('Aucune source déclarée')
    expect(html).not.toContain('Ajouter une source')
  })

  it('flux avec sources : alerte de bascule en cours, répartition, liste dans l’ordre, états en lettres', () => {
    const html = render(response())
    // alerte
    expect(html).toContain('src-alert')
    expect(html).toContain('Le capteur')
    expect(html).toContain('Débitmètre air')
    expect(html).toContain('ne fournit plus de valeur depuis le')
    expect(html).toContain('la valeur affichée vient de')
    expect(html).toContain('Puissance nominale')
    // répartition
    expect(html).toContain('60 % capteur')
    expect(html).toContain('30 % estimation')
    expect(html).toContain('10 % manuel')
    // ordre de priorité
    expect(html.indexOf('Débitmètre air', html.indexOf('src-list'))).toBeLessThan(html.indexOf('Relevé index'))
    expect(html).not.toContain('Ancien capteur')                                          // retirée : ni fiche, ni courbe
    expect(new Set(html.match(/src-swatch" style="background:[^"]+/g)).size).toBe(3)       // une couleur par source
    // états : libellé ET icône (svg), jamais la couleur seule
    for (const label of ['Silencieux', 'Prévu']) expect(html).toContain(label)
    expect(html.match(/class="src-state is-/g)?.length).toBe(3)
    expect(html.match(/<span class="src-state[^>]*><svg/g)?.length).toBe(3)
    // la référence courante
    expect(html.match(/Source utilisée/g)).toHaveLength(1)
    expect(html).toContain('src-item is-ok is-ref')
    // chiffres : écart avec signe explicite, part des heures de référence
    expect(html).toContain('−3,2 %')
    expect(html).toContain('+12,3 %')
    expect(html).toContain('71 % des heures')
    // type
    for (const label of ['Capteur', 'Estimation', 'Manuel']) expect(html).toContain(label)
    expect(html).toContain('Priorité 1')
  })

  it('actions réservées à config.edit : monter / descendre, modifier, retirer, relevés', () => {
    const html = render(response())
    expect(html).toContain('Monter « Débitmètre air »')
    expect(html).toContain('Descendre « Débitmètre air »')
    expect(html).toContain('Modifier « Puissance nominale »')
    expect(html).toContain('Retirer « Relevé index »')
    expect(html).toContain('Saisir un relevé')
    // la première ne peut pas monter, la dernière active ne peut pas descendre
    expect(html).toMatch(/disabled=""[^>]*aria-label="Monter « Débitmètre air »/)
    expect(html).toMatch(/disabled=""[^>]*aria-label="Descendre « Relevé index »/)
    // une source retirée n'a aucune action
    expect(html).not.toContain('Monter « Ancien capteur »')
    expect(html).not.toContain('Retirer « Ancien capteur »')
  })

  it('lecture seule : la liste et l’alerte restent visibles, sans bouton d’édition', () => {
    canEdit = false
    const html = render(response())
    expect(html).toContain('src-alert')
    expect(html).toContain('Débitmètre air')
    for (const forbidden of ['Monter «', 'Descendre «', 'Modifier «', 'Retirer «', 'Ajouter une source', 'Saisir un relevé']) expect(html).not.toContain(forbidden)
    expect(html).toContain('Voir les relevés')
  })

  it('pas de bascule en cours : pas d’alerte ; un événement terminé n’en est pas une', () => {
    const r = response()
    const closed = { ...r.events[0], ended_at: '2026-11-18T12:00:00+01:00' }
    expect(render({ ...r, events: [closed] })).not.toContain('src-alert')
    expect(render({ ...r, events: [] })).not.toContain('src-alert')
  })

  it('alerte sans source de remplacement : sans « vient de »', () => {
    const r = response()
    const html = render({ ...r, events: [{ ...r.events[0], fallback_to: null }] })
    expect(html).toContain('src-alert')
    expect(html).not.toContain('la valeur affichée vient de')
  })

  it('un flux dont toutes les sources sont retirées le dit clairement', () => {
    const r = response()
    const html = render({ ...r, events: [], current_reference: null, sources: r.sources.map((s) => ({ ...s, status: 'retired' as const, state: 'retired' as const })) })
    expect(html).toContain('Toutes les sources sont retirées')
  })

  it('historique des sources : dès une source, et au-dessus de la liste', () => {
    const r = response()
    for (const html of [render({ ...r, sources: [r.sources[0]] }), render(r)]) {
      expect(html).toContain('Historique des sources')
      expect(html.indexOf('Historique des sources')).toBeLessThan(html.indexOf('class="src-list"'))
    }
  })

  const drift = (over: Partial<SourceEvent> = {}): SourceEvent => ({
    id: 7, flow_code: FLOW, flow_name: 'Air', source_code: 'est_nominal', source_name: 'Puissance nominale', kind: 'drift', started_at: '2026-11-18T08:00:00+01:00',
    ended_at: null, hours: 5, fallback_to: null, against: 'cpt_air', gap_pct: -22.44, tolerance_pct: 15, ...over,
  })

  it('dérive en cours : alerte neutre « écart de X % entre A et B depuis le… » avec la tolérance, sans dire laquelle des deux se trompe', () => {
    const html = render(response({ events: [drift()] }))
    expect(html).toContain('src-alert')
    expect(html).toContain('Écart de 22,4 % entre « Puissance nominale » et « Débitmètre air » depuis le')
    expect(html).toContain('(toléré : 15 %)')
    expect(html).not.toContain('la valeur affichée vient de')
  })

  it('bascule ET dérive en même temps : deux alertes distinctes', () => {
    const r = response()
    const html = render({ ...r, events: [...r.events, drift()] })
    expect(html.match(/class="src-alert"/g)).toHaveLength(2)
    expect(html).toContain('la valeur affichée vient de')
    expect(html).toContain('Écart de 22,4 %')
  })

  it('dérive terminée, ou serveur sans les nouveaux champs : pas de phrase cassée', () => {
    expect(render(response({ events: [drift({ ended_at: '2026-11-18T09:00:00+01:00' })] }))).not.toContain('Écart de')
    const bare = drift() as Partial<SourceEvent>
    delete bare.gap_pct; delete bare.tolerance_pct
    const html = render(response({ events: [bare as SourceEvent] }))
    expect(html).toContain('Écart important entre « Puissance nominale » et « Débitmètre air »')
    expect(html).not.toContain('toléré')
    expect(html).not.toContain('undefined')
    expect(html).not.toContain('NaN')
  })

  it('dans la page Flux (embedded) : pas de rubrique repliable ; sans source, les trois types sont proposés', () => {
    const empty = response({ sources: [], events: [], current_reference: null, reference_shares: { sensor: 0, estimate: 0, manual: 0 } })
    const html = render(empty, FLOW, true)
    expect(html).toContain('fx-srcpage')
    expect(html).not.toContain('src-fold')
    expect(html).toContain('Aucune source pour l’instant')
    for (const kind of ['Capteur', 'Estimation', 'Manuel']) expect(html).toContain(kind)
    expect(html.match(/class="fx-starter-card"/g)).toHaveLength(3)
    // lecture seule : la phrase simple, aucun bouton d'ajout
    canEdit = false
    const ro = render(empty, FLOW, true)
    expect(ro).toContain('Aucune source déclarée')
    expect(ro).not.toContain('fx-starter-card')
  })

  it('dans la page Flux avec des sources : liste, alertes et bouton d’ajout, toujours sans rubrique repliable', () => {
    const html = render(response(), FLOW, true)
    expect(html).toContain('src-list')
    expect(html).toContain('Ajouter une source')
    expect(html).not.toContain('src-fold')
  })

  it('anglais et italien : mêmes sections, aucun libellé brut', () => {
    for (const lang of ['en', 'it'] as const) {
      setCurrentLang(lang)
      const html = render(response())
      expect(html, lang).not.toMatch(/sources\.[a-z]+\.?[A-Za-z.]*</)
      expect(html, lang).toContain('src-alert')
      expect(render(response({ events: [{ ...response().events[0], kind: 'drift', fallback_to: null, against: 'est_nominal', gap_pct: 30, tolerance_pct: 15 }] })), lang).toContain('src-alert')
    }
    setCurrentLang('it')
    expect(render(response())).toContain('Fonti')
  })
})
