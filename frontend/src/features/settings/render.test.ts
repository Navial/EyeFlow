/**
 * Rendu côté serveur (sans navigateur) de l'écran « Paramètres de l'usine » avec des données semées dans le cache : lecture seule, modifiable, zone sensible,
 * rubriques, liens « En savoir plus », mesures. L'éditeur de texte riche (Tiptap) est remplacé par un témoin : il a besoin d'un navigateur.
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createElement, type ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { scheduleKey } from '../../api/alerts'
import type { SiteSchedule } from '../../api/alertTypes'
import { settingsKey, type SiteSettings } from '../../api/settings'
import { setCurrentLang } from '../../i18n/core'

type TestState = { kind: 'off' } | { kind: 'anonymous' } | { kind: 'ready'; user: { email: string; permissions: string[] } }
let authState: TestState = { kind: 'off' }
vi.mock('../../auth/AuthContext', () => ({
  useAuth: () => ({ state: authState, user: authState.kind === 'ready' ? authState.user : null }),
  useCan: (p: string) => authState.kind === 'ready' && authState.user.permissions.includes(p),
}))
vi.mock('../docs/RichEditor', () => ({
  RichEditor: (p: { value: string; editable: boolean }) => createElement('div', { 'data-rich': String(p.editable) }, p.value),
}))

import { SettingsView } from './SettingsView'

const viewer: TestState = { kind: 'ready', user: { email: 'lea@exemple.be', permissions: ['data.read'] } }
const manager: TestState = { kind: 'ready', user: { email: 'lea@exemple.be', permissions: ['data.read', 'config.edit'] } }
const admin: TestState = { kind: 'ready', user: { email: 'lea@exemple.be', permissions: ['data.read', 'config.edit', 'users.manage'] } }

const SETTINGS: SiteSettings = {
  project: 'usine_nord', code: 'usine_nord', is_default: false, name: 'Usine Nord', description: 'Une **usine** de test',
  timezone: 'Europe/Brussels', currency: 'EUR', sampling_interval_minutes: 60, data_start: '2026-09-19T22:00:00Z', data_end: '2026-11-18T11:00:00Z',
  simulated: true, editable: true, can_delete: true,
}
const SCHEDULE: SiteSchedule = {
  timezone: 'Europe/Brussels', declared: true,
  weekly: { 1: [['06:00', '22:00']], 2: [], 3: [], 4: [], 5: [], 6: [], 7: [] } as unknown as SiteSchedule['weekly'],
  closures: [],
}

interface Seed { settings?: SiteSettings | null; docs?: { id: number; slug: string | null; lang: string }[] | null }
function client(seed: Seed): QueryClient {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  qc.setQueryData(['site'], { timezone: 'Europe/Brussels', currency: 'EUR' })
  qc.setQueryData(scheduleKey, SCHEDULE)
  const settings = seed.settings === undefined ? SETTINGS : seed.settings
  if (settings) qc.setQueryData(settingsKey, settings)
  const docs = seed.docs === undefined ? [{ id: 7, slug: 'projet', lang: 'fr' }] : seed.docs
  if (docs) qc.setQueryData(['docs', 'pages', 'fr', ''], { meta: { q: null }, rows: docs })
  return qc
}
// La typographie française met des espaces insécables avant « : » : on compare avec des espaces ordinaires.
const html = (el: ReactNode, seed: Seed = {}): string =>
  renderToStaticMarkup(createElement(QueryClientProvider, { client: client(seed) }, el)).replace(/[\u00a0\u202f]/g, ' ')
const view = (params = '', seed: Seed = {}) => html(createElement(SettingsView, { params: new URLSearchParams(params) }), seed)

beforeEach(() => { authState = { kind: 'off' }; setCurrentLang('fr') })
afterEach(() => setCurrentLang('en'))

describe('Paramètres de l’usine : page', () => {
  it('titre, sous-titre avec le nom, et les cinq rubriques dans l’ordre', () => {
    authState = admin
    const out = view()
    expect(out).toContain('Paramètres de l&#x27;usine')
    expect(out).toContain('Réglages de « Usine Nord »')
    const ids = [...out.matchAll(/<section id="(st-[a-z]+)"/g)].map((m) => m[1])
    expect(ids).toEqual(['st-identity', 'st-region', 'st-hours', 'st-measures', 'st-danger'])
  })
  it('chaque rubrique : une phrase de description visible (pas une bulle) et un lien « En savoir plus » vers la page de doc « projet »', () => {
    authState = admin
    const out = view()
    expect(out.match(/class="st-more" href="#\/docs\?page=7&amp;lang=fr">En savoir plus</g)).toHaveLength(5)
    expect(out.match(/class="muted st-desc"/g)).toHaveLength(5)
    expect(out).not.toContain('title="Le nom et la description')
    expect(out).toContain('Le nom et la description de cette usine')
    expect(out).toContain('Le fuseau horaire et la devise')
    expect(out).toContain('Quand l&#x27;usine est censée tourner')
    expect(out).toContain('À quelle fréquence une valeur est enregistrée')
  })
  it('page de doc introuvable (liste absente ou sans « projet ») : le lien mène à l’accueil de la documentation', () => {
    authState = manager
    expect(view('', { docs: null })).toContain('class="st-more" href="#/docs">En savoir plus<')
    expect(view('', { docs: [{ id: 3, slug: 'alertes', lang: 'fr' }] })).toContain('class="st-more" href="#/docs">En savoir plus<')
  })
  it('liens de rubrique : de vrais liens #/settings?section=…, la rubrique demandée est marquée', () => {
    authState = admin
    const out = view('section=hours')
    for (const s of ['identity', 'region', 'hours', 'measures', 'danger']) expect(out).toContain(`href="#/settings?section=${s}"`)
    expect(out).toMatch(/href="#\/settings\?section=hours" aria-current="location"/)
    expect(view('section=nimporte')).not.toContain('aria-current="location"')
  })
  it('chargement et erreur : messages, jamais « undefined »', () => {
    const loading = view('', { settings: null })
    expect(loading).toContain('Chargement des paramètres')
    expect(loading).not.toContain('undefined')
    expect(loading).not.toContain('st-identity')
  })
})

describe('Paramètres de l’usine : identité', () => {
  it('modifiable : UN seul champ de nom (avec son aide « unique »), code en lecture seule, compteur, Enregistrer désactivé tant que rien n’a changé', () => {
    authState = manager
    const out = view()
    const identity = out.slice(out.indexOf('id="st-identity"'), out.indexOf('id="st-region"'))
    expect(identity.match(/<input[^>]*type="text"/g)).toHaveLength(1)                        // pas de champ par langue
    expect(identity).toContain('Nom de l&#x27;usine')
    expect(identity).not.toMatch(/Français|English|Italiano/)
    expect(identity).toContain('value="Usine Nord"')
    expect(identity).toContain('Unique, identique dans toutes les langues. 80 caractères au plus.')
    expect(identity).not.toContain('name_taken')
    expect(out).toContain('<code>usine_nord</code>')
    expect(out).toContain('data-rich="true"')
    expect(out).toContain('21 / 5000 caractères')
    expect(out).toMatch(/<button type="submit" class="btn btn-solid" disabled="">Enregistrer</)
    expect(out).toMatch(/<button type="button" class="btn btn-quiet" disabled="">Annuler</)
    expect(out).not.toContain('Usine par défaut')
  })
  it('le champ du nom est le même dans les trois langues (l’étiquette est traduite, pas le nom)', () => {
    authState = manager
    for (const [lang, label] of [['fr', 'Nom de l&#x27;usine'], ['en', 'Factory name'], ['it', 'Nome dello stabilimento']] as const) {
      setCurrentLang(lang)
      const out = view()
      expect(out, lang).toContain(label)
      expect(out, lang).toContain('value="Usine Nord"')
      expect(out.match(/maxLength="120"/g), lang).toHaveLength(1)
    }
  })
  it('lecture seule (sans config.edit) : champs désactivés, éditeur en lecture, aucun bouton d’enregistrement', () => {
    authState = viewer
    const out = view()
    expect(out).toContain('Vous pouvez lire ces réglages mais pas les modifier')
    expect(out.match(/<input [^>]*disabled=""[^>]*value="Usine Nord"/g)).toHaveLength(1)
    expect(out).not.toContain('Unique, identique')
    expect(out).toContain('data-rich="false"')
    expect(out).not.toContain('Enregistrer')
    expect(out).not.toContain('Annuler')
    expect(out).not.toContain('caractères')
  })
  it('lecture seule sans description : message, pas d’éditeur', () => {
    authState = viewer
    const out = view('', { settings: { ...SETTINGS, description: null } })
    expect(out).toContain('Aucune description.')
    expect(out).not.toContain('data-rich')
  })
  it('fichier du projet introuvable (editable faux) : lecture seule avec explication, même pour qui peut modifier', () => {
    authState = manager
    const out = view('', { settings: { ...SETTINGS, editable: false } })
    expect(out).toContain('introuvable sur le serveur')
    expect(out).toContain('data-rich="false"')
    const identity = out.slice(out.indexOf('id="st-identity"'), out.indexOf('id="st-region"'))
    expect(identity).not.toContain('btn-solid')
    expect(identity).not.toContain('Enregistrer')
  })
  it('projet par défaut : pastille « Usine par défaut »', () => {
    authState = manager
    expect(view('', { settings: { ...SETTINGS, is_default: true, can_delete: false } })).toContain('Usine par défaut')
  })
})

describe('Paramètres de l’usine : région, horaires, mesures', () => {
  it('région et unités avec config.edit : le fuseau est un champ avec liste et un bouton « Changer », la devise reste en lecture seule', () => {
    authState = admin
    const out = view()
    const region = out.slice(out.indexOf('id="st-region"'), out.indexOf('id="st-hours"'))
    expect(region).toContain('value="Europe/Brussels"')
    expect(region).toContain('<datalist')
    expect(region).toContain('Changer de fuseau horaire…')
    expect(region).toContain('<dt>Devise</dt><dd>EUR')
    expect(region).toContain('La devise est fixée à la création')
    expect(region).not.toContain('Fixés à la création')                      // l'ancienne phrase disait aussi que le fuseau était figé
    expect(region.match(/<input/g)).toHaveLength(1)                          // une seule saisie : le fuseau (la devise n'est jamais modifiable)
    expect(region).toMatch(/<button type="button" class="btn btn-solid" disabled=""/)       // rien à changer tant que le fuseau est celui de l'usine
  })
  it('région et unités en lecture seule (sans config.edit, ou sans fichier d’usine) : fuseau et devise affichés, aucun champ ni bouton', () => {
    for (const [who, settings] of [[viewer, SETTINGS], [manager, { ...SETTINGS, editable: false }]] as const) {
      authState = who
      const out = view('', { settings })
      const region = out.slice(out.indexOf('id="st-region"'), out.indexOf('id="st-hours"'))
      expect(region).toContain('<dt>Fuseau horaire</dt><dd>Europe/Brussels</dd>')
      expect(region).toContain('EUR')
      expect(region).not.toContain('<input')
      expect(region).not.toContain('<select')
      expect(region).not.toContain('<button')
    }
  })
  it('horaires : le même composant que l’ancien onglet (un jour par ligne, fuseau du site, fermetures)', () => {
    authState = manager
    const out = view()
    const hours = out.slice(out.indexOf('id="st-hours"'), out.indexOf('id="st-measures"'))
    expect(hours.match(/class="al-day"/g)).toHaveLength(7)
    expect(hours).toContain('value="06:00"')
    expect(hours).toContain('Europe/Brussels')
    expect(hours).toContain('Fermeture')
  })
  it('horaires en lecture seule sans config.edit', () => {
    authState = viewer
    const out = view()
    const hours = out.slice(out.indexOf('id="st-hours"'), out.indexOf('id="st-measures"'))
    expect(hours).toContain('Vous pouvez lire les horaires')
    expect(hours).not.toContain('class="al-day"')
  })
  it('mesures : intervalle, période dans le fuseau du site, pastille « Données simulées » si besoin', () => {
    authState = viewer
    const out = view()
    const m = out.slice(out.indexOf('id="st-measures"'))
    expect(m).toContain('1 heure')
    expect(m).toMatch(/de .*2026.* à .*18.*2026.*12:00/)
    expect(m).toContain('Données simulées')
    expect(view('', { settings: { ...SETTINGS, simulated: false } }).slice(out.indexOf('id="st-measures"'))).not.toContain('sim-pill')
  })
  it('mesures sans données : « Aucune valeur pour l’instant », jamais de date vide', () => {
    authState = viewer
    const out = view('', { settings: { ...SETTINGS, data_start: null, data_end: null, simulated: false } })
    expect(out).toContain('Aucune valeur pour l&#x27;instant.')
    expect(out).not.toContain('Invalid')
    expect(out).not.toContain('undefined')
  })
})

describe('Paramètres de l’usine : zone sensible', () => {
  it('visible pour users.manage sur un projet supprimable : bouton rouge « Supprimer cette usine »', () => {
    authState = admin
    const out = view()
    expect(out).toContain('id="st-danger"')
    expect(out).toContain('btn btn-danger')
    expect(out).toContain('Supprimer cette usine')
    expect(out).toContain('Cette action est irréversible')
  })
  it('masquée sans users.manage (même avec config.edit), et pour le projet par défaut (can_delete faux)', () => {
    authState = manager
    expect(view()).not.toContain('st-danger')
    expect(view()).not.toContain('Supprimer cette usine')
    authState = admin
    const out = view('', { settings: { ...SETTINGS, is_default: true, can_delete: false } })
    expect(out).not.toContain('st-danger')
    expect(out).not.toContain('section=danger')
  })
  it('sans authentification (--no-auth) : le serveur ouvre tout, la zone sensible est affichée (comme les autres éditions)', () => {
    authState = { kind: 'off' }
    expect(view()).toContain('st-danger')
  })
})
