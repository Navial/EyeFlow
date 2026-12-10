/**
 * Rendu côté serveur (sans navigateur) de la page « Flux » avec des données semées dans le cache : liste, fiche (3 étapes), assistant.
 * Attrape les erreurs d'exécution du JSX et vérifie ce que la personne lit : états vides avec l'action à faire, droits, pastilles, alertes.
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createElement, type ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { EditableModel, FlowOverview, FlowSource, FlowSourcesResponse, Resource } from '../../api/types'
import { setCurrentLang } from '../../i18n/core'
import { defaultPeriod } from '../sources/model'

let canEdit = true
vi.mock('../../auth/AuthContext', () => ({ useAuth: () => ({ state: canEdit ? { kind: 'off' } : { kind: 'ready', user: { permissions: ['data.read'] } } }) }))
vi.mock('../../state/theme', () => ({ useTheme: () => ({ mode: 'auto', resolved: 'light', cycle: () => undefined }), useIconColor: () => (c: string) => c }))
vi.mock('../edit/EditContext', () => ({ useEditor: () => ({ notify: () => undefined }) }))

import { FlowList } from './FlowList'
import { FlowSheet } from './FlowSheet'
import { FlowWizard } from './FlowWizard'
import { FlowsView } from './FlowsView'
import type { Step } from './model'

const TZ = 'Europe/Brussels'
const RES: Resource[] = [
  { code: 'elec', name: 'Électricité', unit: 'kWh', category: 'energy', color: '#E0A800', icon: 'zap' },
  { code: 'air', name: 'Air comprimé', unit: 'Nm3', category: 'utility', color: '#4F8EDB', icon: 'wind' },
] as unknown as Resource[]
const flow = (code: string, over: Partial<FlowOverview> = {}): FlowOverview => {
  const [path, resource] = code.split(':')
  const [from, to] = path.split('>')
  return {
    code, resource, from, to, from_name: `De ${from}`, to_name: `Vers ${to}`, loss: false, usage: 'consumption', max: null, description: null, mode: 'measured',
    unit: resource === 'air' ? 'Nm3' : 'kWh', sources_count: 0, active_sources_count: 0, reference_kind: null, reference_source: null, estimated_share: 0,
    open_events: { fallback: 0, drift: 0 }, has_data: true, ...over,
  }
}
const FLOWS = [
  flow('tab>comp:elec', { max: 55, sources_count: 3, active_sources_count: 3, reference_kind: 'sensor', simulated: true, open_events: { fallback: 0, drift: 1 } }),
  flow('tab>prem:elec'),
  flow('comp>air:air', { sources_count: 1, active_sources_count: 1, reference_kind: 'estimate' }),
  flow('chaud>form:air', { mode: 'computed' }),
]
const stats = (hours: number): FlowSource['stats'] => ({ hours, total: hours * 10, reference_hours: 0, gap_pct: null, last_ts: null })
const src = (over: Partial<FlowSource> & { code: string }): FlowSource => ({
  kind: 'sensor', name: over.code, method: null, params: {}, priority: 1, status: 'active', state: 'ok', valid_from: null, valid_to: null, stale_after_hours: 3,
  drift_tolerance_pct: null, origin: 'app', sensor: null, stats: stats(50), ...over,
})
const sourcesOf = (code: string, sources: FlowSource[], events: FlowSourcesResponse['events'] = []): FlowSourcesResponse => ({
  flow: { code, name: null, resource: 'elec', unit: 'kWh', from_entity: 'tab', to_entity: 'comp' }, period: { from: '2026-11-12', to: '2026-11-19' },
  current_reference: sources[0]?.code ?? null, reference_shares: { sensor: 1, estimate: 0, manual: 0 }, sources, events,
})
const EDITABLE: EditableModel = {
  enabled: true, file: 'usine.yaml', zones: [],
  resources: [{ code: 'elec', name: { fr: 'Électricité' }, unit: 'kWh', category: 'energy' }] as unknown as EditableModel['resources'],
  entities: [{ code: 'tab', name: { fr: 'Tableau' } }, { code: 'comp', name: { fr: 'Compresseur' } }] as unknown as EditableModel['entities'],
  flows: [{ code: 'tab>comp:elec', from: 'tab', to: 'comp', resource: 'elec', loss: false, usage: 'consumption', max: null }] as unknown as EditableModel['flows'],
}

interface Seed { flows?: FlowOverview[] | null; sources?: Record<string, FlowSourcesResponse>; editable?: EditableModel | null; editing?: boolean }
function client(seed: Seed): QueryClient {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  qc.setQueryData(['site'], { timezone: TZ, currency: 'EUR', editing: { enabled: seed.editing ?? true } })
  qc.setQueryData(['resources'], RES)
  if (seed.flows !== null) qc.setQueryData(['flows', 'overview'], seed.flows ?? FLOWS)
  if (seed.editable !== null) qc.setQueryData(['editable'], seed.editable ?? EDITABLE)
  const p = defaultPeriod(Date.now(), TZ)
  for (const [code, data] of Object.entries(seed.sources ?? {})) qc.setQueryData(['sources', 'flow', code, p.from, p.to], data)
  return qc
}
// La typographie française met des espaces insécables avant « : » et « % » : on compare avec des espaces ordinaires.
const html = (el: ReactNode, seed: Seed = {}): string =>
  renderToStaticMarkup(createElement(QueryClientProvider, { client: client(seed) }, el)).replace(/[  ]/g, ' ')
const list = (seed: Seed = {}) => html(createElement(FlowList), seed)
const sheet = (code: string, step: Step, seed: Seed = {}) => html(createElement(FlowSheet, { code, step }), seed)
const wizard = (seed: Seed = {}) => html(createElement(FlowWizard, { onDone: () => undefined }), seed)

beforeEach(() => { canEdit = true; setCurrentLang('fr') })
afterEach(() => setCurrentLang('en'))

describe('liste des flux (rendu)', () => {
  it('un tableau accessible : en-têtes triables, une ligne par flux, lien d’ouverture au clavier', () => {
    const out = list()
    expect(out).toContain('<table')
    expect(out).toContain('aria-sort="ascending"')
    expect(out.match(/class="fx-row"/g)).toHaveLength(4)
    expect(out).toContain('href="#/flux?flow=tab%3Ecomp%3Aelec"')
    expect(out).toContain('De tab → Vers comp')
  })
  it('colonnes demandées', () => {
    const out = list()
    for (const col of ['De → Vers', 'Usage / maximum', 'Origine de la valeur', 'Alertes']) expect(out, col).toContain(col)
    expect(out.slice(out.indexOf('<thead>'), out.indexOf('</thead>'))).not.toContain('Ressource')                  // la ressource est un titre de groupe, plus une colonne
    expect(out).toContain('fx-group')
  })
  it('origine : capteur, estimation, « aucune source », calculée', () => {
    const out = list()
    expect(out).toContain('Mesurée par un capteur')
    expect(out).toContain('Estimée')
    expect(out).toContain('Aucune source')
    expect(out).toContain('Sans capteur')                       // flux calculé sans capteur : plus « Valeur de démo » (T2)
    expect(out).not.toContain('Valeur de démo')
  })
  it('le badge « Simulé » n’apparaît que pour une référence issue d’un capteur simulé, jamais pour « Aucune source »', () => {
    const out = list()
    expect(out.match(/class="fx-sim"/g)).toHaveLength(1)
    expect(out).toContain('Simulé')
    expect(out).toContain('Aucune source')
    expect(out.indexOf('fx-sim')).toBeLessThan(out.indexOf('fx-origin-none'))     // le flux simulé précède, dans la liste, le flux sans source
  })
  it('alerte : la dérive en cours est dite dans la ligne', () => {
    expect(list()).toMatch(/1 dérive/)
  })
  it('résumé en pastilles : seulement celles qui ont des flux', () => {
    const out = list()
    expect(out).toContain('Sans source : 1')
    expect(out).toContain('En alerte : 1')
    expect(out).not.toContain('Capteur à vérifier')              // aucun capteur muet : pas de pastille à 0
  })
  it('« Nouveau flux » seulement avec le droit de modifier', () => {
    expect(list()).toContain('href="#/flux?new=1"')
    canEdit = false
    expect(list()).not.toContain('new=1')
  })
  it('aucun flux : l’action à faire, et seulement si on peut la faire', () => {
    const out = list({ flows: [] })
    expect(out).toContain('fx-empty')
    expect(out).toContain('new=1')
    canEdit = false
    const ro = list({ flows: [] })
    expect(ro).toContain('fx-empty')
    expect(ro).not.toContain('new=1')
  })
  it('chargement en cours : un message, pas de tableau', () => {
    const out = list({ flows: null })
    expect(out).not.toContain('<table')
    expect(out).toContain('Chargement')
  })
})

describe('fiche d’un flux (rendu)', () => {
  const code = 'tab>comp:elec'
  const withSources = (extra: Partial<Seed> = {}): Seed => ({
    sources: { [code]: sourcesOf(code, [
      src({ code: 'cpt', name: 'Compteur', kind: 'sensor', priority: 1 }),
      src({ code: 'est', name: 'Puissance', kind: 'estimate', method: 'nominal_power', priority: 2, drift_tolerance_pct: 20 }),
    ], [{
      id: 1, flow_code: code, flow_name: null, source_code: 'est', source_name: 'Puissance', kind: 'drift', started_at: '2026-11-18T06:00:00+01:00', ended_at: null, hours: 8,
      fallback_to: null, against: 'cpt', gap_pct: -22.4, tolerance_pct: 20,
    }]) }, ...extra,
  })
  it('les trois étapes sont des liens, l’étape courante est annoncée', () => {
    const out = sheet(code, 'trajet')
    for (const s of ['trajet', 'valeur', 'controle']) expect(out).toContain(`step=${s}`)
    expect(out).toContain('aria-current="step"')
    expect(out).toContain('Trajet')
    expect(out).toContain('Valeur')
    expect(out).toContain('Contrôle')
  })
  it('étape Trajet d’un stock : champ « Seuil de stock bas » à côté du maximum ; absent pour une consommation', () => {
    const stock = flow('sil>form:elec', { usage: 'storage', max: 8000, low_pct: 20 })
    const seed = { flows: [stock, ...FLOWS] }
    const out = sheet('sil>form:elec', 'trajet', seed)
    expect(out).toContain('Seuil de stock bas')
    expect(out).toContain('value="20"')
    expect(out).toContain('fx-low')
    expect(out).toContain('href="#/alerts?tab=rules"')
    expect(out.indexOf('fe-max')).toBeLessThan(out.indexOf('fx-low'))
    expect(sheet(code, 'trajet')).not.toContain('Seuil de stock bas')
  })
  it('étape Trajet d’un stock en lecture seule : le seuil, ou « défaut de la règle »', () => {
    canEdit = false
    const set = sheet('sil>form:elec', 'trajet', { flows: [flow('sil>form:elec', { usage: 'storage', max: 8000, low_pct: 20 }), ...FLOWS] })
    expect(set).toContain('Seuil de stock bas')
    expect(set).toContain('20 %')
    const unset = sheet('sil>form:elec', 'trajet', { flows: [flow('sil>form:elec', { usage: 'storage', max: 8000 }), ...FLOWS] })
    expect(unset).toContain('défaut de la règle')
    expect(unset).not.toContain('0 %')
  })
  it('étape Trajet : formulaire avec le droit, lecture seule sans', () => {
    const out = sheet(code, 'trajet')
    expect(out).toContain('fx-form')
    expect(out).toContain('Enregistrer')
    canEdit = false
    const ro = sheet(code, 'trajet')
    expect(ro).not.toContain('fx-form')
    expect(ro).not.toContain('Enregistrer')
  })
  it('étape Valeur : la section des sources, sans repli', () => {
    const out = sheet(code, 'valeur', withSources())
    expect(out).toContain('fx-srcpage')
    expect(out).toContain('Compteur')
    expect(out).toContain('Puissance')
  })
  it('étape Valeur d’un flux calculé : on explique, on ne propose pas de source', () => {
    const out = sheet('chaud>form:air', 'valeur')
    expect(out).not.toContain('fx-srcpage')
    expect(out).toContain('bilan')
  })
  it('étape Contrôle : tolérance par source, étalon, dérive en cours', () => {
    const out = sheet(code, 'controle', withSources())
    expect(out).toContain('Écart toléré')
    expect(out).toContain('value="20"')
    expect(out).toContain('Compteur')
    expect(out).toContain('22,4 %')
    expect(out).toContain('En cours')
  })
  it('étape Contrôle sans étalon : on dit quoi faire', () => {
    const out = sheet(code, 'controle', { sources: { [code]: sourcesOf(code, [src({ code: 'est', kind: 'estimate', method: 'nominal_power' })]) } })
    expect(out).toContain('fx-inline-empty')
    expect(out).toContain('Valeur')
  })
  it('étape Contrôle sans droit : tolérances lisibles mais pas modifiables', () => {
    canEdit = false
    const out = sheet(code, 'controle', withSources())
    expect(out).toContain('20')
    expect(out).not.toContain('Enregistrer')
  })
  it('flux inconnu : message clair et retour à la liste', () => {
    const out = sheet('nimporte', 'trajet')
    expect(out).toContain('introuvable')
    expect(out).toContain('href="#/flux"')
  })
})

describe('assistant de création (rendu)', () => {
  it('étape 1 : ressource, de, vers, usage ; la 2e étape est annoncée', () => {
    const out = wizard()
    expect(out).toContain('fx-form')
    expect(out).toContain('Électricité')
    expect(out).toContain('Tableau')
    expect(out).toContain('Compresseur')
    expect(out).toContain('Créer le flux')
    expect(out).toContain('Première source')
  })
  it('sans le droit : refus expliqué, pas de formulaire', () => {
    canEdit = false
    const out = wizard()
    expect(out).not.toContain('fx-form')
    expect(out).toContain('fx-empty')
  })
  it('édition désactivée côté serveur : on dit comment l’activer (sans commande de développeur)', () => {
    const out = wizard({ editable: { ...EDITABLE, enabled: false } })
    expect(out).not.toContain('fx-form')
    expect(out).toContain('--config')
  })
  it('FlowsView aiguille selon l’adresse : assistant, fiche, liste', () => {
    const view = (q: string) => html(createElement(FlowsView, { params: new URLSearchParams(q), navigate: () => undefined }))
    expect(view('new=1')).toContain('Créer le flux')
    expect(view('flow=tab%3Ecomp%3Aelec')).toContain('fx-steps')
    expect(view('')).toContain('<table')
  })
})
