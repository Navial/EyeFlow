/**
 * Rendu (côté serveur, sans navigateur) de la section « Données » avec des données semées dans le cache : lecture seule, modifiable, flux calculé,
 * vide, chargement, erreur ; historique des corrections ; fenêtre de correction. Vérifie ce que la personne lit et les boutons qu'elle voit.
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createElement, type ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../../../api/client'
import type { CorrectionRow, DataHour, DataHoursResponse } from '../../../api/data'
import type { FlowOverview, Resource, TreeNodeDto } from '../../../api/types'
import { setCurrentLang } from '../../../i18n/core'
import { HOUR } from '../../../lib/time'

let role: 'manager' | 'viewer' = 'manager'
vi.mock('../../../auth/AuthContext', () => ({
  useAuth: () => ({ state: { kind: 'ready', user: { permissions: role === 'manager' ? ['data.read', 'data.correct'] : ['data.read'] } } }),
}))
vi.mock('../../../state/theme', () => ({ useTheme: () => ({ mode: 'auto', resolved: 'light', cycle: () => undefined }), useIconColor: () => (c: string) => c }))
vi.mock('../../../components/Dialog', async () => {
  const React = await import('react')
  return { Dialog: ({ title, children }: { title: string; children: React.ReactNode }) => React.createElement('div', { 'data-dialog': title }, children) }
})

import { CorrectDialog } from './CorrectDialog'
import { CorrectionsPanel } from './CorrectionsPanel'
import { DataSection } from './DataSection'
import { DataError } from './parts'
import { periodParams, defaultPeriod } from './model'
import { ValuesPanel } from './ValuesPanel'

const TZ = 'Europe/Brussels'
const FLOW = 'comp>res:air'
const CALC = 'chaud>form:air'
const flow = (code: string, over: Partial<FlowOverview> = {}): FlowOverview => {
  const [path, resource] = code.split(':')
  const [from, to] = path.split('>')
  return { code, resource, from, to, from_name: `De ${from}`, to_name: `Vers ${to}`, loss: false, usage: 'consumption', max: 40, description: null, mode: 'measured',
    unit: 'Nm3', sources_count: 0, active_sources_count: 0, reference_kind: null, reference_source: null, estimated_share: 0, open_events: { fallback: 0, drift: 0 }, has_data: true, ...over }
}
const FLOWS = [flow(FLOW), flow(CALC, { mode: 'computed', max: null })]
const RES = [{ code: 'air', name: 'Air comprimé', unit: 'Nm3', category: 'utility', color: '#4F8EDB' }] as unknown as Resource[]
const TREE: TreeNodeDto = { type: 'site', code: 's', name: 'Usine', children: [
  { type: 'zone', code: 'z1', name: 'Production', children: [{ type: 'entity', code: 'comp', name: 'Compresseur' }] },
  { type: 'zone', code: 'z2', name: 'Chaufferie', children: [{ type: 'entity', code: 'chaud', name: 'Chaudière' }] },
] }

const top = Math.floor(Date.now() / HOUR) * HOUR
const at = (k: number): string => new Date(top - k * HOUR).toISOString().replace('.000Z', 'Z')
const hr = (k: number, over: Partial<DataHour> = {}): DataHour => ({ t: at(k), quantity: 10 + k, quality: 0, origin: 'sensor', source: { code: 'cpt_air', kind: 'sensor' }, correction: null, ...over })
const info = (over: Partial<DataHoursResponse['flow']> = {}): DataHoursResponse['flow'] => ({ code: FLOW, name: null, unit: 'Nm3', resource: 'air', computed: false, correctable: true, ...over })
const GAP: Partial<DataHour> = { quantity: null, quality: null, origin: null, source: null }
const CORRECTION = { id: 7, original_quantity: 99, reason: 'Capteur bloqué à 99', by: 'Ana Martin', at: at(1) }
const HOURS: DataHour[] = [
  hr(6), hr(5, GAP), hr(4, { quantity: 500, quality: 2 }), hr(3, { quality: 1, source: { code: 'est_air', kind: 'estimate' } }),
  hr(2, { quantity: 12, origin: 'manual', source: null, correction: CORRECTION }), hr(1),
  { t: new Date(top + HOUR).toISOString().replace('.000Z', 'Z'), quantity: null, quality: null, origin: null, source: null, correction: null }, // heure à venir
]

const period = periodParams(defaultPeriod(Date.now(), TZ))
interface Seed { hours?: Record<string, DataHoursResponse>; error?: Record<string, ApiError>; corrections?: CorrectionRow[]; status?: string }
function client(seed: Seed = {}): QueryClient {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, retryOnMount: false } } })
  qc.setQueryData(['flows', 'overview'], FLOWS)
  qc.setQueryData(['tree'], TREE)
  qc.setQueryData(['resources'], RES)
  for (const [code, data] of Object.entries(seed.hours ?? {})) qc.setQueryData(['data', 'hours', code, period.from, period.to], data)
  for (const [code, error] of Object.entries(seed.error ?? {})) {
    qc.getQueryCache().build(qc, { queryKey: ['data', 'hours', code, period.from, period.to] }).setState({ status: 'error', error, fetchStatus: 'idle', data: undefined })
  }
  if (seed.corrections) qc.setQueryData(['data', 'corrections', seed.status ?? ''], { corrections: seed.corrections })
  return qc
}
const html = (el: ReactNode, seed: Seed = {}): string =>
  renderToStaticMarkup(createElement(QueryClientProvider, { client: client(seed) }, el)).replace(/[\u00a0\u202f]/g, ' ').replace(/&#x27;/g, "'")
const values = (seed: Seed = {}, flowCode: string | null = FLOW) =>
  html(createElement(ValuesPanel, { flows: FLOWS, zones: new Map([['comp', 'Production'], ['chaud', 'Chaufferie']]), resourceName: () => 'Air comprimé', timezone: TZ, canCorrect: role === 'manager', initialFlow: flowCode }), seed)
const withHours = (hours: DataHour[], over: Partial<DataHoursResponse['flow']> = {}): Seed => ({
  hours: { [FLOW]: { flow: info(over), from: '', to: '', hours }, [CALC]: { flow: info({ code: CALC, computed: true, correctable: false }), from: '', to: '', hours } },
})

beforeEach(() => { role = 'manager'; setCurrentLang('fr') })
afterEach(() => setCurrentLang('en'))

describe('section Données : conteneur', () => {
  it('deux onglets, titre, aucun flux choisi : invitation à en choisir un', () => {
    const out = html(createElement(DataSection, { timezone: TZ }))
    expect(out).toContain('role="tablist"')
    expect(out).toContain('>Valeurs</button>')
    expect(out).toContain('>Corrections</button>')
    expect(out).toContain('Choisissez un flux pour voir ses valeurs heure par heure.')
  })
})

describe('valeurs : sélecteur et période', () => {
  it('flux groupés par zone, flux calculé signalé, période de 7 jours par défaut', () => {
    const out = values({}, null)
    expect(out).toContain('<optgroup label="Production">')
    expect(out).toContain('<optgroup label="Chaufferie">')
    expect(out).toMatch(/De chaud → Vers form · Air comprimé · calculé/)
    expect(out).toContain(`value="${defaultPeriod(Date.now(), TZ).from}"`)
    expect(out).toContain('31 jours au plus')
  })
})

describe('valeurs : modifiable', () => {
  it('colonnes demandées, heures à venir absentes, un bouton « Corriger » par heure terminée', () => {
    const out = values(withHours(HOURS))
    for (const c of ['Heure', 'Valeur', 'Unité', 'Provenance', 'État']) expect(out, c).toContain(`>${c}</th>`)
    expect(out.match(/class="dv-row /g)).toHaveLength(6)
    expect(out.match(/>Corriger<\/button>/g)).toHaveLength(6)
    expect(out).toContain('Heures affichées : 6')
  })
  it('états : trou, suspecte, corrigée avec info-bulle (origine, motif, auteur, date) ; provenances', () => {
    const out = values(withHours(HOURS))
    expect(out).toContain('>Trou</span>')
    expect(out).toContain('>Suspecte</span>')
    expect(out).toMatch(/title="Valeur d'origine : 99 Nm³\nMotif : Capteur bloqué à 99\nPar Ana Martin, le /)
    for (const p of ['Mesurée', 'Estimée', 'Manuelle']) expect(out, p).toContain(p)
    expect(out).toContain('cpt_air')
    expect(out).toContain('est_air')
    expect(out).toContain('≈') // valeur estimée
  })
  it('un trou affiche « — » (jamais zéro) et peut être comblé', () => {
    const out = values(withHours([hr(2, GAP)]))
    expect(out).toContain('<td class="num">—</td>')
    expect(out).toContain('>Corriger<')
  })
})

describe('valeurs : lecture seule', () => {
  it('sans data.correct : aucun bouton, ni colonne d’actions, mais une explication', () => {
    role = 'viewer'
    const out = values(withHours(HOURS))
    expect(out).not.toContain('>Corriger<')
    expect(out).not.toContain('dv-act')
    expect(out).toContain('Votre rôle permet de lire ces valeurs, pas de les corriger.')
    expect(out).toContain('>Corrigée</span>') // l'historique reste lisible
  })
  it('flux calculé : lecture seule avec explication, aucun bouton même avec le droit', () => {
    const out = values(withHours(HOURS), CALC)
    expect(out).toContain('Ce flux est calculé')
    expect(out).not.toContain('>Corriger<')
    expect(out).toContain('>Heure</th>')
  })
})

describe('valeurs : vide, chargement, erreur', () => {
  it('aucune heure terminée', () => {
    expect(values(withHours([hr(-1, GAP)]))).toContain('Aucune heure terminée sur cette période.')
  })
  it('chargement', () => {
    expect(values({})).toContain('Chargement…')
  })
  it('erreur du serveur avec un code du contrat : message clair', () => {
    const out = values({ error: { [FLOW]: new ApiError('x', 422, 'The period is limited to 31 days', 'range_too_long') } })
    expect(out).toContain('role="alert"')
    expect(out).toContain('La période est trop longue : 31 jours au plus.')
    expect(out).not.toContain('Chargement…')
  })
  it('erreur sans code connu : message générique du statut HTTP', () => {
    expect(html(createElement(DataError, { error: new ApiError('x', 500, 'boom') }))).toContain('Erreur du serveur')
  })
})

describe('historique des corrections', () => {
  const rows: CorrectionRow[] = [
    { id: 3, flow: { code: FLOW, name: null, unit: 'Nm3' }, t: at(2), new_quantity: 12, original_quantity: 99, original_quality: 0, original_origin: 'sensor', original_source: 'cpt_air',
      reason: 'Capteur bloqué à 99', status: 'active', created_by: { id: 1, name: 'Ana Martin' }, created_at: at(1), reverted_by: null, reverted_at: null },
    { id: 2, flow: { code: FLOW, name: null, unit: 'Nm3' }, t: at(9), new_quantity: 4, original_quantity: null, original_quality: null, original_origin: null, original_source: null,
      reason: 'Heure manquante comblée', status: 'reverted', created_by: { id: 1, name: 'Ana Martin' }, created_at: at(8), reverted_by: { id: 2, name: 'Paul' }, reverted_at: at(7) },
    { id: 1, flow: { code: FLOW, name: null, unit: 'Nm3' }, t: at(20), new_quantity: 8, original_quantity: 50, original_quality: 0, original_origin: 'sensor', original_source: null,
      reason: 'Premier essai', status: 'superseded', created_by: null, created_at: at(19), reverted_by: null, reverted_at: null },
  ]
  const panel = (seed: Seed) => html(createElement(CorrectionsPanel, { flows: FLOWS, resourceName: () => 'Air comprimé', timezone: TZ, canCorrect: role === 'manager' }), seed)
  it('colonnes, avant → après, motif, auteur, statut ; « Rétablir » seulement sur une correction active', () => {
    const out = panel({ corrections: rows })
    for (const c of ['Heure', 'Flux', 'Avant → après', 'Motif', 'Auteur', 'Corrigée le', 'État']) expect(out, c).toContain(`>${c}</th>`)
    expect(out).toContain('99 Nm³</span> → <strong>12 Nm³</strong>')
    expect(out).toContain('aucune valeur</span> → <strong>4 Nm³</strong>')
    expect(out).toContain('De comp → Vers res · Air comprimé')
    expect(out).toContain('Rétablie par Paul')
    expect(out).toContain('Inconnu')
    expect(out.match(/>Rétablir<\/button>/g)).toHaveLength(1)
  })
  it('sans data.correct : aucun bouton Rétablir', () => {
    role = 'viewer'
    const out = panel({ corrections: rows })
    expect(out).not.toContain('>Rétablir<')
    expect(out).toContain('Capteur bloqué à 99')
  })
  it('filtre de statut et état vide', () => {
    const out = panel({ corrections: [] })
    for (const s of ['Tous', 'Active', 'Rétablie', 'Remplacée']) expect(out, s).toContain(`>${s}</option>`)
    expect(out).toContain('Aucune correction pour cette sélection.')
    expect(panel({})).toContain('Chargement…')
  })
})

describe('fenêtre de correction', () => {
  const dialog = (over: Record<string, unknown> = {}, hour: DataHour = hr(2)) =>
    html(createElement(CorrectDialog, { flow: info(), hour, timezone: TZ, max: 40, pending: false, error: null, onSubmit: () => undefined, onClose: () => undefined, ...over }))
  it('valeur actuelle, nouvelle valeur, motif obligatoire (5 à 500), rappel de conservation', () => {
    const out = dialog()
    expect(out).toContain('Valeur actuelle')
    expect(out).toContain('12 Nm³')
    expect(out).toContain('Nouvelle valeur (Nm3)')
    expect(out).toContain('De 5 à 500 caractères')
    expect(out).toContain('La valeur d\'origine est conservée')
    expect(out).not.toContain('field-error')
    expect(out).not.toContain('dépasse largement')
  })
  it('un trou : « aucune (trou) »', () => {
    expect(dialog({}, hr(2, GAP))).toContain('aucune (trou)')
  })
  it('heure déjà corrigée : la nouvelle correction remplace l’ancienne', () => {
    expect(dialog({}, hr(2, { correction: CORRECTION, origin: 'manual', source: null }))).toContain('a déjà été corrigée')
  })
  it('erreur du serveur affichée dans la fenêtre', () => {
    const out = dialog({ error: new ApiError('x', 422, '', 'future_hour') })
    expect(out).toContain('pas encore terminée')
  })
  it('enregistrement en cours : bouton désactivé', () => {
    expect(dialog({ pending: true })).toMatch(/disabled=""[^>]*>Enregistrement…/)
  })
})
