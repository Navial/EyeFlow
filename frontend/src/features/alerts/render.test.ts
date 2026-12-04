/**
 * Rendu côté serveur (sans navigateur) de l'écran « Alertes » avec des données semées dans le cache : onglets, liste et états (chargement, vide, filtré),
 * détail, droits (acquitter, modifier), règles, horaires, notifications et pastille. Attrape les erreurs d'exécution du JSX et vérifie ce que la personne lit.
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createElement, type ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { AlertNotifications, AlertRow, AlertRuleInfo, AlertsResponse, AlertsSummary, SiteSchedule } from '../../api/alertTypes'
import { alertsKey, myNotificationsKey, rulesKey, scheduleKey, summaryKey } from '../../api/alerts'
import type { FlowOverview, Resource, TreeNodeDto } from '../../api/types'
import { setCurrentLang } from '../../i18n/core'

type TestState = { kind: 'off' } | { kind: 'anonymous' } | { kind: 'ready'; user: { email: string; permissions: string[] } }
let authState: TestState = { kind: 'off' }
vi.mock('../../auth/AuthContext', () => ({ useAuth: () => ({ state: authState }) }))

import { AlertsBadge } from './AlertsBadge'
import { AlertsTab, AlertDetail, AlertItem } from './AlertsTab'
import { AlertsView } from './AlertsView'
import { DEFAULT_FILTERS, toQuery } from './model'
import { HoursTab } from './HoursTab'
import { NotificationsCard, RulesTab } from './RulesTab'

const TZ = 'Europe/Brussels'
const viewer: TestState = { kind: 'ready', user: { email: 'lea@exemple.be', permissions: ['data.read'] } }
const worker: TestState = { kind: 'ready', user: { email: 'lea@exemple.be', permissions: ['data.read', 'alerts.ack'] } }
const manager: TestState = { kind: 'ready', user: { email: 'lea@exemple.be', permissions: ['data.read', 'alerts.ack', 'config.edit'] } }

const TREE: TreeNodeDto = { type: 'site', code: 's', name: 'Usine', children: [{ type: 'entity', code: 'comp', name: 'Compresseur' }, { type: 'entity', code: 'broyeur', name: 'Broyeur' }] }
const RES = [{ code: 'elec', name: 'Électricité', unit: 'kWh', category: 'energy', color: '#E0A800', icon: 'zap' }] as unknown as Resource[]
const FLOWS = [
  { code: 'tab>comp:elec', resource: 'elec', from: 'tab', to: 'comp', from_name: 'Tableau', to_name: 'Compresseur', loss: false, usage: 'consumption', max: 55, unit: 'kWh', mode: 'measured' },
] as unknown as FlowOverview[]

let seq = 0
const row = (over: Partial<AlertRow> = {}): AlertRow => ({
  id: ++seq, rule: 'off_hours_consumption', severity: 'warning', status: 'open', flow: 'tab>comp:elec', entity: 'comp', resource: 'elec',
  message: { key: 'alerts.msg.off_hours_consumption', params: { value: 123.4, expected: 40, unit: 'kWh' } },
  started_at: '2026-11-18T22:00:00Z', last_seen_at: '2026-11-19T01:00:00Z', ended_at: null, detail: null, ack: null, ...over,
})
const ROWS: AlertRow[] = [
  row({ id: 11, severity: 'warning', status: 'open' }),
  row({ id: 12, severity: 'critical', status: 'open', rule: 'no_data', entity: 'broyeur', flow: null, resource: null, message: { key: 'alerts.msg.no_data', params: { hours: 14 } } }),
  row({ id: 13, severity: 'warning', status: 'acknowledged', rule: 'max_exceeded', message: { key: 'alerts.msg.max_exceeded', params: { value: 61.5, max: 55, unit: 'kWh' } },
    ack: { user: 'Léa Martin', at: '2026-11-19T08:00:00Z', comment: 'Compresseur arrêté vendredi' } }),
]

const RULES: AlertRuleInfo[] = [
  { rule: 'no_data', enabled: true, severity: 'warning', params: { hours: 3 }, defaults: { hours: 3 }, param_schema: [{ key: 'hours', type: 'int', min: 1, max: 48, unit: 'h' }] },
  { rule: 'off_hours_consumption', enabled: false, severity: 'warning', params: { ratio: 0.5, min_hours: 2 }, defaults: { ratio: 0.35, min_hours: 2 },
    param_schema: [{ key: 'ratio', type: 'float', min: 0.05, max: 1 }, { key: 'min_hours', type: 'int', min: 1, max: 24, unit: 'h' }] },
  { rule: 'source_drift', enabled: true, severity: 'info', params: {}, defaults: {}, param_schema: [] },
  { rule: 'future_rule', enabled: true, severity: 'info', params: { bonus_level: 7 }, defaults: { bonus_level: 7 }, param_schema: [{ key: 'bonus_level', type: 'int' }] },
]
const SCHEDULE: SiteSchedule = {
  timezone: TZ, declared: true,
  weekly: { 1: [['06:00', '22:00']], 2: [['06:00', '12:00'], ['13:00', '22:00']], 3: [], 4: [], 5: [], 6: [], 7: [] } as unknown as SiteSchedule['weekly'],
  closures: [{ id: 1, from: '2026-12-24', to: '2027-01-02', label: 'Fermeture annuelle', kind: 'closed' }],
}

interface Seed {
  alerts?: AlertsResponse | null
  rules?: AlertRuleInfo[] | null
  schedule?: SiteSchedule | null
  mine?: AlertNotifications | null
  summary?: AlertsSummary | null
}
function client(seed: Seed): QueryClient {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  qc.setQueryData(['site'], { timezone: TZ, currency: 'EUR' })
  qc.setQueryData(['tree'], TREE)
  qc.setQueryData(['resources'], RES)
  qc.setQueryData(['flows', 'overview'], FLOWS)
  const alerts = seed.alerts === undefined ? { total: ROWS.length, rows: ROWS } : seed.alerts
  if (alerts) qc.setQueryData(alertsKey(toQuery(DEFAULT_FILTERS)), alerts)
  const rules = seed.rules === undefined ? RULES : seed.rules
  if (rules) qc.setQueryData(rulesKey, rules)
  const schedule = seed.schedule === undefined ? SCHEDULE : seed.schedule
  if (schedule) qc.setQueryData(scheduleKey, schedule)
  if (seed.mine) qc.setQueryData(myNotificationsKey, seed.mine)
  if (seed.summary) qc.setQueryData(summaryKey, seed.summary)
  return qc
}
// La typographie française met des espaces insécables avant « : » et « % » : on compare avec des espaces ordinaires.
const html = (el: ReactNode, seed: Seed = {}): string =>
  renderToStaticMarkup(createElement(QueryClientProvider, { client: client(seed) }, el)).replace(/[  ]/g, ' ')
const view = (params = '', seed: Seed = {}) => html(createElement(AlertsView, { params: new URLSearchParams(params), timezone: TZ }), seed)
const list = (seed: Seed = {}) => html(createElement(AlertsTab, { timezone: TZ }), seed)

beforeEach(() => { authState = { kind: 'off' }; setCurrentLang('fr') })
afterEach(() => setCurrentLang('en'))

describe('écran « Alertes » : onglets', () => {
  it('deux onglets qui sont de vrais liens ; « Alertes » est l’onglet par défaut ; les horaires ont rejoint les paramètres de l’usine', () => {
    const out = view()
    expect(out).toContain('href="#/alerts"')
    expect(out).toContain('href="#/alerts?tab=rules"')
    expect(out).not.toContain('tab=hours')
    expect(out.match(/<li><a href="#\/alerts/g)).toHaveLength(2)
    expect(out).toMatch(/<a href="#\/alerts" aria-current="page">Alertes<\/a>/)
  })
  it('?tab= choisit l’onglet ; un onglet inconnu retombe sur « Alertes »', () => {
    expect(view('tab=rules')).toMatch(/aria-current="page">Règles</)
    expect(view('tab=hours')).toMatch(/aria-current="page">Alertes</)   // l'ancienne adresse est redirigée plus haut (state/route.ts) ; ici, repli
    expect(view('tab=nimporte')).toMatch(/aria-current="page">Alertes</)
  })
  it('?status=open : seule la case « Ouverte » est cochée au départ', () => {
    const only = view('status=open')
    expect(only.match(/type="checkbox" checked=""/g)).toHaveLength(1)
    const dflt = view()
    expect(dflt.match(/type="checkbox" checked=""/g)).toHaveLength(2)
  })
})

describe('onglet Alertes : liste', () => {
  it('une ligne par alerte, les plus graves d’abord, message traduit, équipement et flux nommés', () => {
    const out = list()
    expect(out.match(/class="al-item/g)).toHaveLength(3)
    expect(out.indexOf('Aucune valeur reçue depuis 14 h')).toBeLessThan(out.indexOf('Consommation hors ouverture : 123 kWh (niveau habituel 40 kWh)'))
    expect(out).toContain('Maximum dépassé : 61,5 kWh pour une limite de 55 kWh')
    expect(out).toContain('Compresseur')
    expect(out).toContain('Broyeur')
    expect(out).toContain('Tableau → Compresseur')
    expect(out).toContain('href="#/flux?flow=tab%3Ecomp%3Aelec"')
    expect(out).toContain('3 alertes affichées sur 3')
  })
  it('gravité et statut écrits en toutes lettres (jamais la couleur seule)', () => {
    const out = list()
    for (const w of ['Critique', 'Avertissement', 'Ouverte', 'Acquittée']) expect(out, w).toContain(w)
  })
  it('durée : en cours pour une alerte ouverte', () => {
    expect(list()).toMatch(/En cours depuis \d+ h/)
  })
  it('sans droit d’acquitter : aucun bouton, et on le dit', () => {
    authState = viewer
    const out = list()
    expect(out).not.toContain('>Acquitter<')
    expect(out).not.toContain('Annuler l&#x27;acquittement')
    expect(out).toContain('votre rôle ne permet pas de les acquitter')
  })
  it('avec le droit : « Acquitter » sur une alerte ouverte, « Annuler l’acquittement » sur une acquittée', () => {
    authState = worker
    const out = list()
    expect(out.match(/>Acquitter</g)).toHaveLength(2)
    expect(out.match(/Annuler l&#x27;acquittement/g)).toHaveLength(1)
    expect(out).not.toContain('votre rôle ne permet pas')
  })
  it('sans authentification (démo locale) : tout est permis', () => {
    expect(list().match(/>Acquitter</g)).toHaveLength(2)
  })
  it('filtres : statuts, gravité, règle (règles du lot 1), recherche', () => {
    const out = list()
    for (const w of ['Ouverte', 'Acquittée', 'Résolue', 'Toutes les gravités', 'Toutes les règles', 'Données absentes', 'Stock bas', 'Bascule de source']) expect(out, w).toContain(w)
    expect(out).toContain('type="search"')
    expect(out).not.toContain('Effacer les filtres')           // les valeurs par défaut ne comptent pas comme des filtres actifs
  })
  it('aucune alerte : message clair qui dit où voir les résolues', () => {
    const out = list({ alerts: { total: 0, rows: [] } })
    expect(out).toContain('Aucune alerte')
    expect(out).toContain('Rien d&#x27;anormal')
    expect(out).toContain('Résolue')
    expect(out).not.toContain('class="al-item')
  })
  it('chargement : un message, pas de liste', () => {
    const out = list({ alerts: null })
    expect(out).toContain('Chargement des alertes')
    expect(out).not.toContain('al-list')
  })
  it('« afficher plus » seulement quand le serveur a davantage que ce qui est chargé', () => {
    expect(list()).not.toContain('Afficher plus')
    const many = Array.from({ length: 100 }, (_, i) => row({ id: 1000 + i }))
    expect(list({ alerts: { total: 250, rows: many } })).toContain('Afficher plus')
    expect(list({ alerts: { total: 100, rows: many } })).not.toContain('Afficher plus')
  })
})

describe('détail d’une alerte', () => {
  const names = { entity: (c: string) => (c === 'comp' ? 'Compresseur' : c), flow: (c: string) => c, resource: (c: string) => (c === 'elec' ? 'Électricité' : c) }
  const item = (alert: AlertRow, initiallyOpen = true) =>
    html(createElement(AlertItem, { alert, names, timezone: TZ, now: Date.parse('2026-11-19T12:00:00Z'), canAck: true, initiallyOpen }))
  it('replié par défaut (bouton « Détails » annoncé), déplié sur demande', () => {
    const closed = item(ROWS[0], false)
    expect(closed).toContain('aria-expanded="false"')
    expect(closed).not.toContain('class="al-detail"')
    const open = item(ROWS[0])
    expect(open).toContain('aria-expanded="true"')
    expect(open).toContain('class="al-detail"')
  })
  it('chiffres : mesuré, niveau habituel ; barres de comparaison avec un nom accessible', () => {
    const out = item(ROWS[0])
    expect(out).toContain('Mesuré')
    expect(out).toContain('123 kWh')
    expect(out).toContain('Niveau habituel')
    expect(out).toContain('40 kWh')
    expect(out).toContain('role="img"')
    expect(out).toContain('width:100%')
    expect(out).toContain('width:32%')
  })
  it('durée : alerte ouverte = en cours ; résolue = « a duré »', () => {
    expect(item(ROWS[0])).toContain('En cours depuis 4 h')
    const resolved = item(row({ status: 'resolved', ended_at: '2026-11-19T01:00:00Z' }))
    expect(resolved).toContain('A duré 3 h')
    expect(resolved).toContain('Close le')
  })
  it('acquittement : qui, quand, commentaire', () => {
    const out = item(ROWS[2])
    expect(out).toContain('Acquittée par Léa Martin')
    expect(out).toContain('Compresseur arrêté vendredi')
    expect(out).toContain('Annuler l&#x27;acquittement')
  })
  it('sans chiffres : on le dit, pas de barres ; aucune valeur inventée', () => {
    const out = item(row({ rule: 'source_none_x', message: { key: 'alerts.msg.truc' }, flow: null, entity: null, resource: null }))
    expect(out).toContain('Aucun chiffre')
    expect(out).not.toContain('al-bars')
    expect(out).toContain('Alerte (source_none_x)')                  // règle inconnue : texte générique, jamais la clé
    expect(out).not.toContain('alerts.msg')
    expect(out).not.toContain('undefined')
  })
  it('lien vers la fiche du flux, à l’étape utile', () => {
    expect(item(ROWS[0])).toContain('href="#/flux?flow=tab%3Ecomp%3Aelec"')
    expect(item(row({ rule: 'source_drift' }))).toContain('step=controle')
    expect(html(createElement(AlertDetail, { alert: row({ flow: null }), timezone: TZ, names }))).not.toContain('Ouvrir le flux')
  })
  it('règle rappelée avec sa description', () => {
    expect(item(ROWS[1])).toContain('Données absentes')
  })
})

describe('onglet Règles', () => {
  const rules = (seed: Seed = {}) => html(createElement(RulesTab), seed)
  it('la règle « hors ouverture » dit où se règlent les horaires : lien vers Paramètres de l’usine > Horaires', () => {
    const out = rules()
    expect(out).toContain('Les horaires d\'ouverture se règlent dans <a href="#/settings?section=hours">Paramètres de l\'usine &gt; Horaires d\'ouverture</a>.'.replace(/'/g, '&#x27;'))
    expect(out.match(/section=hours/g)).toHaveLength(1)           // seulement cette règle
  })
  it('une carte par règle, dans l’ordre du contrat, la règle inconnue à la fin', () => {
    const out = rules()
    expect(out.match(/class="fx-card al-rule/g)).toHaveLength(4)
    expect(out.indexOf('Données absentes')).toBeLessThan(out.indexOf('Consommation hors ouverture'))
    expect(out.indexOf('Dérive de source')).toBeLessThan(out.indexOf('future rule'))
  })
  it('avec le droit de modifier : champs, valeurs actuelles, unités, défaut, bornes, boutons', () => {
    authState = manager
    const out = rules()
    expect(out).toContain('value="3"')
    expect(out).toContain('value="0.5"')
    expect(out).toContain('Par défaut : 3 h.')
    expect(out).toContain('Par défaut : 0,35.')
    expect(out).toContain('De 0,05 à 1.')
    expect(out).toContain('De 1 à 48.')
    expect(out).toContain('Valeurs par défaut')
    expect(out).toContain('Enregistrer')
    expect(out).toContain('Rien à enregistrer')
    expect(out).toContain('Désactivée')                             // la règle hors ouverture est désactivée : on le voit
    expect(out).toContain('Heures consécutives requises')
    expect(out).toContain('bonus level')                            // réglage inconnu : libellé lisible, pas le code brut
    expect(out).toContain('Cette règle n&#x27;a aucun réglage')
    expect(out).not.toContain('votre rôle')
  })
  it('sans le droit : lecture seule (aucun champ de règle), valeurs lisibles', () => {
    authState = viewer
    const out = rules()
    expect(out).toContain('mais pas les modifier')
    expect(out).not.toContain('Valeurs par défaut')
    expect(out).toMatch(/Heures sans donnée avant l&#x27;alerte<\/dt><dd>3 h</)
    expect(out).toContain('Activée')
    expect(out).toContain('Désactivée')
  })
  it('états : chargement, aucune règle', () => {
    expect(rules({ rules: null })).toContain('Chargement des règles')
    expect(rules({ rules: [] })).toContain('Aucune règle disponible')
  })
})

describe('Mes notifications', () => {
  const card = (seed: Seed = {}) => html(createElement(NotificationsCard), seed)
  it('connecté : case e-mail, adresse, gravité minimale (de la moins grave à la plus grave), enregistrer', () => {
    authState = worker
    const out = card({ mine: { alert_email: true, alert_min_severity: 'warning' } })
    expect(out).toContain('Recevoir les alertes par e-mail')
    expect(out).toContain('checked=""')
    expect(out).toContain('Envoyé à lea@exemple.be')
    expect(out.indexOf('Information')).toBeLessThan(out.indexOf('Critique'))
    expect(out).toContain('<option value="warning" selected="">')
    expect(out).toContain('Enregistrer')
  })
  it('case décochée : la gravité minimale est grisée', () => {
    authState = worker
    expect(card({ mine: { alert_email: false, alert_min_severity: 'warning' } })).toContain('disabled=""')
  })
  it('réglage personnel : disponible aussi pour le lecteur (pas de droit particulier)', () => {
    authState = viewer
    expect(card({ mine: { alert_email: false, alert_min_severity: 'info' } })).toContain('Recevoir les alertes par e-mail')
  })
  it('sans comptes (serveur sans authentification) : explication, pas de formulaire', () => {
    const out = card()
    expect(out).toContain('rien à régler ici')
    expect(out).not.toContain('<form')
  })
  it('en attente des réglages : message', () => {
    authState = worker
    expect(card()).toContain('Chargement de vos réglages')
  })
})

describe('Horaires (carte des paramètres de l’usine)', () => {
  const hours = (seed: Seed = {}) => html(createElement(HoursTab), seed)
  it('modifiable : un jour par ligne, intervalles lisibles, fuseau du site, fermetures', () => {
    authState = manager
    const out = hours()
    expect(out.match(/class="al-day"/g)).toHaveLength(7)
    expect(out).toContain('value="06:00"')
    expect(out).toContain('value="22:00"')
    expect(out).toContain('value="13:00"')
    expect(out).toContain('Europe/Brussels')
    expect(out).toContain('Fermé toute la journée')
    expect(out).toContain('Ajouter un intervalle')
    expect(out).toContain('Copier sur les jours ouvrés')
    expect(out).toContain('type="date" value="2026-12-24"')
    expect(out).toContain('value="Fermeture annuelle"')
    expect(out).toContain('Ouverture exceptionnelle')
    expect(out).toContain('Enregistrer')
    expect(out).toContain('dès 00:00 le lendemain')
  })
  it('« copier sur les jours ouvrés » seulement sur un jour ouvré qui a des intervalles', () => {
    authState = manager
    expect(hours().match(/Copier sur les jours ouvrés/g)).toHaveLength(2)          // lundi et mardi ; pas les jours vides, pas le week-end
  })
  it('enregistrement explicite : pas de formulaire qui s’envoie à la frappe, bouton désactivé tant que rien ne change', () => {
    authState = manager
    const out = hours()
    expect(out).toMatch(/<button type="submit" class="btn btn-solid" disabled="">Enregistrer</)
    expect(out).toContain('Rien à enregistrer')
  })
  it('horaires non déclarés : on explique que la règle est inactive', () => {
    authState = manager
    const out = hours({ schedule: { ...SCHEDULE, declared: false, weekly: { 1: [], 2: [], 3: [], 4: [], 5: [], 6: [], 7: [] } as unknown as SiteSchedule['weekly'], closures: [] } })
    expect(out).toContain('Aucun horaire d&#x27;ouverture déclaré')
    expect(out).toContain('Aucune fermeture ni ouverture exceptionnelle déclarée')
  })
  it('lecture seule sans le droit : texte, aucun champ', () => {
    authState = viewer
    const out = hours()
    expect(out).toContain('mais pas les modifier')
    expect(out).toContain('06:00–22:00')
    expect(out).toContain('06:00–12:00 · 13:00–22:00')
    expect(out).toContain('<b>Fermeture</b> · 2026-12-24 → 2027-01-02 · Fermeture annuelle')
    expect(out).not.toContain('<input')
    expect(out).not.toContain('Enregistrer')
  })
  it('états : chargement', () => {
    expect(hours({ schedule: null })).toContain('Chargement des horaires')
  })
  it('heures en anglais et en italien : mêmes données, mots traduits', () => {
    authState = manager
    setCurrentLang('en')
    expect(hours()).toContain('Add an interval')
    setCurrentLang('it')
    expect(hours()).toContain('Aggiungi un intervallo')
  })
})

describe('pastille de la navigation', () => {
  const badge = (summary: AlertsSummary | null) => html(createElement(AlertsBadge), { summary })
  it('invisible à 0 et sans réponse du serveur', () => {
    expect(badge({ open: 2, by_severity: { warning: 2 }, unacknowledged: 0 })).toBe('')
    expect(badge(null)).toBe('')
  })
  it('orange : nombre d’alertes non acquittées, nom accessible', () => {
    const out = badge({ open: 3, by_severity: { warning: 3 }, unacknowledged: 2 })
    expect(out).toContain('>2<')
    expect(out).toContain('is-warning')
    expect(out).toContain('aria-label="2 alertes ouvertes non acquittées"')
  })
  it('rouge avec une critique, et le nom accessible le dit', () => {
    const out = badge({ open: 3, by_severity: { critical: 1, warning: 2 }, unacknowledged: 3 })
    expect(out).toContain('is-critical')
    expect(out).toContain('dont une critique')
  })
  it('singulier, et plafond 99+', () => {
    expect(badge({ open: 1, by_severity: { warning: 1 }, unacknowledged: 1 })).toContain('1 alerte ouverte non acquittée')
    expect(badge({ open: 130, by_severity: { warning: 130 }, unacknowledged: 130 })).toContain('>99+<')
  })
})
