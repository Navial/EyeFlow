/**
 * Rendu (côté serveur, sans navigateur) de la fenêtre d'ajout / modification et des relevés d'index : un formulaire par type et par méthode,
 * avec les champs EXACTS du contrat (NOTES_H.md §4). La fenêtre modale est remplacée par un simple bloc (le portail n'existe pas hors navigateur).
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { FlowSource, GraphResponse, SourceReading } from '../../api/types'
import { setCurrentLang } from '../../i18n/core'
import { ReadingsPanel } from './ReadingsPanel'
import { SourceDialog } from './SourceDialog'

vi.mock('../../components/Dialog', async () => {
  const React = await import('react')
  return { Dialog: ({ title, children }: { title: string; children: React.ReactNode }) => React.createElement('div', { 'data-dialog': title }, children) }
})

const TZ = 'Europe/Brussels'
const FLOW = 'compresseur>reseau_air:air'
const graph = {
  resources: [{ code: 'elec', name: 'Électricité', unit: 'kWh' }, { code: 'air', name: 'Air comprimé', unit: 'Nm3' }],
  nodes: [{ code: 'tab', name: 'Tableau' }, { code: 'comp', name: 'Compresseur' }, { code: 'res', name: 'Réseau d’air' }],
  edges: [
    { code: 'tab>comp:elec', from_entity: 'tab', to_entity: 'comp', resource: 'elec' },
    { code: FLOW, from_entity: 'comp', to_entity: 'res', resource: 'air' },
  ],
} as unknown as GraphResponse

const stats = { hours: 0, total: 0, reference_hours: 0, gap_pct: null, last_ts: null }
const src = (over: Partial<FlowSource> & { code: string }): FlowSource => ({
  kind: 'estimate', name: over.code, method: null, params: {}, priority: 1, status: 'active', state: 'ok', valid_from: null, valid_to: null, stale_after_hours: 3,
  drift_tolerance_pct: null, origin: 'app', sensor: null, stats, ...over,
})
const profile24 = [0, 0, 0, 0, 0, 0, 1, 3, 4, 4, 4, 4, 3, 4, 4, 4, 3, 1, 0, 0, 0, 0, 0, 0]
const manual = src({ code: 'rel_index', name: 'Relevé index', kind: 'manual', params: { distribute: 'flat' } })

function client(): QueryClient {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  qc.setQueryData(['graph', null, 'hour'], graph)
  return qc
}

const html = (el: ReturnType<typeof createElement>) => renderToStaticMarkup(createElement(QueryClientProvider, { client: client() }, el)).replace(/[  ]/g, ' ')
const dialog = (source: FlowSource | null, sources: FlowSource[] = [manual]) =>
  html(createElement(SourceDialog, { flow: FLOW, unit: 'Nm3', sources, source, onClose: () => undefined }))

beforeEach(() => setCurrentLang('fr'))
afterEach(() => setCurrentLang('en'))

describe('fenêtre de source : ajout', () => {
  it('trois types au choix, formulaire de capteur par défaut avec tous les protocoles', () => {
    const h = dialog(null)
    expect(h).toContain('Ajouter une source')
    for (const kind of ['Capteur', 'Estimation', 'Manuel']) expect(h).toContain(`<strong>${kind}</strong>`)
    for (const p of ['Simulé', 'Modbus', 'MQTT', 'M-Bus', 'API', 'Impulsions', 'Autre']) expect(h).toContain(`>${p}</option>`)
    expect(h).toContain('Modèle')
    for (const s of ['Prévu', 'Installé', 'En défaut', 'Retiré']) expect(h).toContain(`>${s}</option>`)
    expect(h).toContain('Délai avant bascule (heures)')
    expect(h).toContain('value="2"') // priorité proposée : après la source manuelle existante
  })
  it('un champ de nom par langue', () => {
    const h = dialog(null)
    for (const l of ['EN', 'FR', 'IT']) expect(h).toContain(`<span>${l}</span>`)
  })
  it('aucune erreur affichée avant le premier envoi', () => {
    const h = dialog(null)
    expect(h).not.toContain('field-error')
    expect(h).not.toContain('aria-invalid="true"')
  })
})

describe('fenêtre de source : modification, un formulaire par méthode', () => {
  it('capteur : protocole, modèle, état du matériel prérempli ; le type ne se change pas', () => {
    const s = src({ code: 'cpt', kind: 'sensor', name: 'Débitmètre', sensor: { code: 'cpt', model: 'DM-1', protocol: 'mqtt', status: 'faulty', connection: {} } })
    const h = dialog(s, [s])
    expect(h).toContain('Modifier la source')
    expect(h).not.toContain('src-cards')
    expect(h).toContain('value="DM-1"')
    expect(h).toMatch(/<option value="mqtt" selected="">MQTT/)
    expect(h).toMatch(/<option value="faulty" selected="">En défaut/)
  })
  it('capteur simulé : l’état « Simulé » du matériel est conservé', () => {
    const s = src({ code: 'cpt', kind: 'sensor', sensor: { code: 'cpt', model: null, protocol: 'simulated', status: 'simulated', connection: {} } })
    expect(dialog(s, [s])).toMatch(/<option value="simulated" selected="">Simulé/)
  })
  it('débit fixe : quantité par heure (avec l’unité) et plages horaires avec jours', () => {
    const s = src({ code: 'e', method: 'fixed_rate', params: { quantity_per_hour: 7.5, schedule: [{ days: [1, 2, 3, 4, 5], from: 6, to: 18 }] } })
    const h = dialog(s, [s])
    expect(h).toContain('Quantité par heure')
    expect(h).toContain('Nm³/h')
    expect(h).toContain('value="7.5"')
    expect(h).toContain('Plages horaires (facultatif)')
    for (const d of ['Lun', 'Mar', 'Mer', 'Jeu', 'Ven', 'Sam', 'Dim']) expect(h).toContain(`<span>${d}</span>`)
    expect(h).toContain('value="6"')
    expect(h).toContain('value="18"')
    expect(h.match(/src-day is-on/g)).toHaveLength(5)
    expect(h).toContain('Ajouter une plage')
  })
  it('ratio : liste des autres flux (sans le flux courant), ratio, décalage', () => {
    const s = src({ code: 'e', method: 'flow_ratio', params: { flow: 'tab>comp:elec', ratio: 0.8, offset_per_hour: 2 } })
    const h = dialog(s, [s])
    expect(h).toContain('Autre flux')
    expect(h).toMatch(/<option value="tab&gt;comp:elec" selected="">Électricité : Tableau → Compresseur/)
    expect(h).not.toContain('<option value="compresseur&gt;reseau_air:air"')
    expect(h).toContain('Ratio')
    expect(h).toContain('value="0.8"')
    expect(h).toContain('Décalage par heure')
    expect(h).toContain('value="2"')
  })
  it('puissance nominale : débit à pleine charge, flux « en marche », seuil (unité du flux choisi), charge en %, ralenti', () => {
    const s = src({ code: 'e', method: 'nominal_power', params: { power_per_hour: 120, running_flow: 'tab>comp:elec', running_threshold: 1, load: 0.8, idle_per_hour: 3 } })
    const h = dialog(s, [s])
    expect(h).toContain('Débit à pleine charge (par heure)')
    expect(h).toContain('value="120"')
    expect(h).toContain('Flux « en marche »')
    expect(h).toContain('Seuil')
    expect(h).toContain('>kWh<')
    expect(h).toContain('Charge')
    expect(h).toContain('value="80"')
    expect(h).toContain('Débit au ralenti (par heure)')
  })
  it('profil horaire : 24 cases semaine + 24 cases week-end, collage de 24 nombres, total par jour', () => {
    const s = src({ code: 'e', method: 'hourly_profile', params: { weekday: profile24, weekend: Array(24).fill(0), total_per_day: 2400 } })
    const h = dialog(s, [s])
    expect(h).toContain('Semaine (lundi au vendredi)')
    expect(h).toContain('Week-end (samedi et dimanche)')
    expect(h.match(/class="src-hour"/g)).toHaveLength(48)
    expect(h.match(/Coller 24 nombres/g)?.length).toBeGreaterThanOrEqual(2)
    expect(h).toContain('Quantité par jour')
    expect(h).toContain('value="2400"')
    expect(h).toContain('Nm³/jour')
  })
  it('profil horaire ancré : liste des sources manuelles du même flux', () => {
    const s = src({ code: 'e', method: 'hourly_profile', params: { weekday: profile24, weekend: profile24, anchor: 'rel_index' } })
    const h = dialog(s, [s, manual])
    expect(h).toMatch(/<option value="rel_index" selected="">Relevé index/)
  })
  it('profil horaire ancré sans source manuelle : message clair, liste désactivée', () => {
    const s = src({ code: 'e', method: 'hourly_profile', params: { weekday: profile24, weekend: profile24, anchor: 'rel_index' } })
    const h = dialog(s, [s])
    expect(h).toContain('Ajoutez d’abord une source manuelle à ce flux')
  })
  it('source manuelle : répartition à parts égales ou selon un profil (24 cases)', () => {
    expect(dialog(manual, [manual])).toContain('À parts égales entre les heures')
    expect(dialog(manual, [manual])).not.toContain('src-hour')
    const withProfile = src({ code: 'm', kind: 'manual', params: { distribute: 'profile', weekday: profile24, weekend: profile24 } })
    expect(dialog(withProfile, [withProfile]).match(/class="src-hour"/g)).toHaveLength(48)
  })
  it('champs communs : priorité, statut, dates de validité (pas de délai de bascule pour une estimation)', () => {
    const s = src({ code: 'e', method: 'fixed_rate', priority: 4, valid_from: '2026-01-01', params: { quantity_per_hour: 1 } })
    const h = dialog(s, [s])
    expect(h).toContain('Priorité')
    expect(h).toContain('value="4"')
    expect(h).toContain('value="2026-01-01"')
    expect(h).toContain('Valable jusqu’au (non inclus)')
    expect(h).not.toContain('Délai avant bascule')
    expect(dialog(manual, [manual])).toContain('Délai avant bascule')
  })
  it('écart toléré : champ pour tous les types, vide par défaut (15 % en indication), prérempli à la modification', () => {
    for (const kind of ['sensor', 'estimate', 'manual'] as const) {
      const h = html(createElement(SourceDialog, { flow: FLOW, unit: 'Nm3', sources: [], source: null, initialKind: kind, onClose: () => undefined }))
      expect(h, kind).toContain('Écart toléré')
      expect(h, kind).toContain('placeholder="15"')
      expect(h, kind).toContain('Vide : 15 %. 0 : aucun contrôle pour cette source.')
    }
    const s = src({ code: 'e', method: 'fixed_rate', params: { quantity_per_hour: 1 }, drift_tolerance_pct: 25 })
    expect(dialog(s, [s])).toContain('value="25"')
  })
  it('à l’ajout, le type demandé par l’assistant est présélectionné', () => {
    const h = html(createElement(SourceDialog, { flow: FLOW, unit: 'Nm3', sources: [], source: null, initialKind: 'manual', onClose: () => undefined }))
    expect(h).toMatch(/<input[^>]*checked=""[^>]*\/>\s*<strong>Manuel<\/strong>/)
    expect(h).toContain('Répartition') // champs propres à une source manuelle
  })
  it('anglais et italien : aucun libellé brut', () => {
    const s = src({ code: 'e', method: 'nominal_power', params: { power_per_hour: 1, running_flow: 'tab>comp:elec' } })
    for (const lang of ['en', 'it'] as const) {
      setCurrentLang(lang)
      expect(dialog(s, [s]), lang).not.toMatch(/sources\.[a-z]+\.[A-Za-z.]+/)
    }
  })
})

describe('relevés d’index', () => {
  const readings: SourceReading[] = [
    { id: 1, ts: '2026-11-01T08:00:00Z', index_value: 1000 }, { id: 2, ts: '2026-11-08T08:00:00Z', index_value: 1500 }, { id: 3, ts: '2026-11-15T08:00:00Z', index_value: 20 },
  ]
  const panel = (editable: boolean, data: SourceReading[] | null = readings) => {
    const qc = client()
    if (data) qc.setQueryData(['sources', 'readings', 'rel_index'], data)
    return renderToStaticMarkup(createElement(QueryClientProvider, { client: qc }, createElement(ReadingsPanel, { code: 'rel_index', unit: 'm3', timezone: TZ, editable }))).replace(/[  ]/g, ' ')
  }
  it('tableau du plus récent au plus ancien, index dans l’unité de la ressource, remise à zéro signalée', () => {
    const h = panel(true)
    expect(h).toContain('Index (m³)')
    expect(h.indexOf('15 nov.')).toBeLessThan(h.indexOf('1 nov.'))
    expect(h).toContain('src-tag-reset')
    expect(h.match(/src-tag-reset/g)).toHaveLength(1)
    expect(h).toContain('Remise à zéro')
  })
  it('éditeur : formulaire d’ajout (date locale, index) et suppression par ligne', () => {
    const h = panel(true)
    expect(h).toContain('type="datetime-local"')
    expect(h).toContain('Ajouter le relevé')
    expect(h.match(/aria-label="Supprimer le relevé du/g)).toHaveLength(3)
  })
  it('lecture seule : le tableau, sans formulaire ni suppression', () => {
    const h = panel(false)
    expect(h).toContain('src-readings-table')
    expect(h).not.toContain('datetime-local')
    expect(h).not.toContain('Supprimer le relevé')
  })
  it('aucun relevé : message simple ; pas de tableau', () => {
    const h = panel(true, [])
    expect(h).toContain('Aucun relevé pour l’instant.')
    expect(h).not.toContain('src-readings-table')
  })
})
