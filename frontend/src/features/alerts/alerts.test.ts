import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import type { AlertRow } from '../../api/alertTypes'
import { alertsKey } from '../../api/alerts'
import { LANGS, setCurrentLang, translate, translateIn, type Lang, type TKey } from '../../i18n'
import { templateIn } from '../../i18n/core'
import {
  DEFAULT_FILTERS, PAGE_SIZE, RULE_KEYS, RULE_ORDER, SEVERITIES, alertDurationMs, alertFacts, badgeOf, badgeText, barWidths, compareBars, durationLabel, entityNames,
  filterAlerts, flowLink, hasActiveFilters, humanizeCode, parseStatuses, parseTab, ruleTitle, sortAlerts, toQuery, toggleStatus, type AlertFilters, type AlertLabels,
} from './model'
import {
  MESSAGE_FORMS, MESSAGE_VARIANTS, UNKNOWN_FORMS, alertText, messageOf, messageParams, toNumber, variantOf, withUnit,
} from './messages'

const NB = /[\u00a0\u202f]/g
const plain = (s: string): string => s.replace(NB, ' ')

let seq = 0
const row = (over: Partial<AlertRow> = {}): AlertRow => ({
  id: ++seq, rule: 'off_hours_consumption', severity: 'warning', status: 'open', flow: 'tab>comp:elec', entity: 'comp', resource: 'elec',
  message: { key: 'alerts.msg.off_hours_consumption', params: { value: 123.4, expected: 40, unit: 'kWh' } },
  started_at: '2026-11-18T22:00:00Z', last_seen_at: '2026-11-19T01:00:00Z', ended_at: null, detail: null, ack: null, ...over,
})
const labelsOf = (r: AlertRow): AlertLabels => ({
  message: alertText(r), rule: ruleTitle(r.rule), entity: r.entity === 'comp' ? 'Compresseur' : r.entity ?? '', flow: r.flow ?? '', resource: r.resource === 'elec' ? 'Électricité' : r.resource ?? '',
})

beforeEach(() => setCurrentLang('en'))
afterEach(() => setCurrentLang('en'))

describe('onglets et adresse', () => {
  it('parseTab : onglet demandé, « Alertes » sinon', () => {
    expect(parseTab('rules')).toBe('rules')
    expect(parseTab('alerts')).toBe('alerts')
    for (const bad of [null, undefined, '', 'RULES', 'x', 'hours']) expect(parseTab(bad), String(bad)).toBe('alerts')
  })
  it('parseStatuses : valeurs valides dans l’ordre ouvert, acquitté, résolu ; rien d’exploitable = ouvertes + acquittées', () => {
    expect(parseStatuses('open')).toEqual(['open'])
    expect(parseStatuses('resolved,open')).toEqual(['open', 'resolved'])
    expect(parseStatuses('acknowledged, open ,bogus')).toEqual(['open', 'acknowledged'])
    for (const bad of [null, undefined, '', 'x,y']) expect(parseStatuses(bad), String(bad)).toEqual(['open', 'acknowledged'])
  })
  it('toggleStatus : coche / décoche, ordre stable, jamais vide', () => {
    expect(toggleStatus(['open', 'acknowledged'], 'resolved')).toEqual(['open', 'acknowledged', 'resolved'])
    expect(toggleStatus(['open', 'acknowledged', 'resolved'], 'acknowledged')).toEqual(['open', 'resolved'])
    expect(toggleStatus(['resolved', 'open'], 'acknowledged')).toEqual(['open', 'acknowledged', 'resolved'])
    expect(toggleStatus(['open'], 'open')).toEqual(['open'])                 // le dernier statut ne se décoche pas
  })
  it('requête serveur : statuts, gravité, règle, taille de page ; la clé de cache est stable', () => {
    expect(toQuery(DEFAULT_FILTERS)).toEqual({ statuses: ['open', 'acknowledged'], severity: '', rule: '', limit: PAGE_SIZE })
    const q = toQuery({ ...DEFAULT_FILTERS, severity: 'critical', rule: 'no_data' }, 200)
    expect(q).toMatchObject({ severity: 'critical', rule: 'no_data', limit: 200 })
    expect(alertsKey(q)).toEqual(alertsKey({ ...q, statuses: [...q.statuses].reverse() }))
  })
  it('hasActiveFilters : les valeurs par défaut ne comptent pas', () => {
    expect(hasActiveFilters(DEFAULT_FILTERS)).toBe(false)
    expect(hasActiveFilters({ ...DEFAULT_FILTERS, text: '  ' })).toBe(false)
    expect(hasActiveFilters({ ...DEFAULT_FILTERS, text: 'x' })).toBe(true)
    expect(hasActiveFilters({ ...DEFAULT_FILTERS, statuses: ['open'] })).toBe(true)
    expect(hasActiveFilters({ ...DEFAULT_FILTERS, severity: 'info' })).toBe(true)
    expect(hasActiveFilters({ ...DEFAULT_FILTERS, rule: 'no_data' })).toBe(true)
  })
})

describe('filtrage et tri', () => {
  const rows = [
    row({ id: 1, severity: 'critical', status: 'open', rule: 'no_data', message: { key: 'alerts.msg.no_data', params: { hours: 14 } }, entity: 'broyeur', flow: 'tab>broy:elec' }),
    row({ id: 2, severity: 'warning', status: 'acknowledged', ack: { user: 'Léa Martin', at: '2026-11-19T08:00:00Z', comment: 'Maintenance prévue vendredi' } }),
    row({ id: 3, severity: 'info', status: 'resolved', rule: 'source_fallback', message: { key: 'alerts.msg.source_fallback', params: { source: 'Compteur', other: 'Estimation' } }, ended_at: '2026-11-18T10:00:00Z' }),
    row({ id: 4, severity: 'warning', status: 'open', rule: 'stock_low', resource: 'mazout', entity: 'citerne', flow: null, message: { key: 'alerts.msg.stock_low', params: { level: 400, threshold: 1000, unit: 'L' } } }),
  ]
  const f = (over: Partial<AlertFilters> = {}): AlertFilters => ({ ...DEFAULT_FILTERS, statuses: ['open', 'acknowledged', 'resolved'], ...over })
  const ids = (list: AlertRow[]) => list.map((r) => r.id)

  it('par statut : seuls les statuts cochés', () => {
    expect(ids(filterAlerts(rows, { ...DEFAULT_FILTERS }, labelsOf))).toEqual([1, 2, 4])
    expect(ids(filterAlerts(rows, f({ statuses: ['resolved'] }), labelsOf))).toEqual([3])
    expect(ids(filterAlerts(rows, f(), labelsOf))).toEqual([1, 2, 3, 4])
  })
  it('par gravité et par règle', () => {
    expect(ids(filterAlerts(rows, f({ severity: 'warning' }), labelsOf))).toEqual([2, 4])
    expect(ids(filterAlerts(rows, f({ rule: 'no_data' }), labelsOf))).toEqual([1])
    expect(ids(filterAlerts(rows, f({ rule: 'no_data', severity: 'info' }), labelsOf))).toEqual([])
  })
  it('recherche : tous les mots, sans accents ni casse, dans le message, la règle, l’équipement, la ressource et le commentaire', () => {
    expect(ids(filterAlerts(rows, f({ text: 'compresseur' }), labelsOf))).toEqual([2, 3])
    expect(ids(filterAlerts(rows, f({ text: 'ELECTRICITE compresseur' }), labelsOf))).toEqual([2, 3])
    expect(ids(filterAlerts(rows, f({ text: 'maintenance vendredi' }), labelsOf))).toEqual([2])            // commentaire d'acquittement
    expect(ids(filterAlerts(rows, f({ text: 'lea martin' }), labelsOf))).toEqual([2])                         // qui a acquitté
    expect(ids(filterAlerts(rows, f({ text: 'stock' }), labelsOf))).toEqual([4])                               // texte du message
    expect(ids(filterAlerts(rows, f({ text: 'données absentes' }), labelsOf))).toEqual([])                     // l'anglais est la langue courante
    expect(ids(filterAlerts(rows, f({ text: 'introuvable' }), labelsOf))).toEqual([])
  })
  it('tri : ouvertes puis acquittées puis résolues ; les plus graves, puis les plus récentes', () => {
    const more = [...rows, row({ id: 5, severity: 'warning', status: 'open', started_at: '2026-11-19T05:00:00Z' })]
    expect(ids(sortAlerts(more))).toEqual([1, 5, 4, 2, 3])
    expect(rows[0].id).toBe(1)                                                                                  // l'original n'est pas modifié
  })
})

describe('durée', () => {
  const NOW = Date.parse('2026-11-19T12:00:00Z')
  it('alerte ouverte : jusqu’à maintenant ; résolue : jusqu’à sa fin', () => {
    expect(alertDurationMs({ started_at: '2026-11-19T10:00:00Z', ended_at: null }, NOW)).toBe(2 * 3600000)
    expect(alertDurationMs({ started_at: '2026-11-19T10:00:00Z', ended_at: '2026-11-19T11:00:00Z' }, NOW)).toBe(3600000)
    expect(alertDurationMs({ started_at: '2026-11-19T10:00:00Z', ended_at: null, last_seen_at: '2026-11-19T10:00:00Z' }, NOW)).toBe(3600000)   // données arrêtées : durée des données
    expect(alertDurationMs({ started_at: '2026-11-19T13:00:00Z', ended_at: null }, NOW)).toBe(0)               // jamais négative
    expect(alertDurationMs({ started_at: 'n’importe quoi', ended_at: null }, NOW)).toBeNull()
  })
  it('libellés lisibles dans les trois langues', () => {
    const H = 3600000
    expect(durationLabel(0)).toBe('under 1 h')
    expect(durationLabel(5 * H)).toBe('5 h')
    expect(durationLabel(24 * H)).toBe('1 d')
    expect(durationLabel(52 * H)).toBe('2 d 4 h')
    setCurrentLang('fr')
    expect(durationLabel(52 * H)).toBe('2 j 4 h')
    expect(durationLabel(30 * 60000)).toBe('moins de 1 h')
    setCurrentLang('it')
    expect(durationLabel(52 * H)).toBe('2 g 4 h')
  })
})

describe('chiffres du détail', () => {
  it('lus dans les paramètres du message puis dans detail ; un chiffre absent n’existe pas', () => {
    const r = row({ message: { key: 'alerts.msg.max_exceeded', params: { value: 61.5, max: 55, unit: 'kWh' } }, detail: { hours: 2, expected: null, level: 'abc' } })
    expect(alertFacts(r)).toEqual([
      { kind: 'value', amount: 61.5, unit: 'kWh' }, { kind: 'max', amount: 55, unit: 'kWh' }, { kind: 'hours', amount: 2, unit: '' },
    ])
    expect(alertFacts(row({ message: null, detail: null }))).toEqual([])
  })
  it('zéro est une vraie valeur ; vide, null et texte non numérique ne sont pas des zéros', () => {
    const facts = alertFacts(row({ message: { key: 'x', params: { value: 0, expected: '', max: null, level: 'n/a', threshold: '12,5' } } }))
    expect(facts.map((x) => [x.kind, x.amount])).toEqual([['value', 0], ['threshold', 12.5]])
  })
  it('barres de comparaison : mesuré contre habituel (ou maximum), niveau contre seuil', () => {
    const c = compareBars(alertFacts(row()))
    expect(c?.measured.kind).toBe('value')
    expect(c?.reference.kind).toBe('expected')
    expect(barWidths(c!)).toEqual({ measured: 100, reference: 32 })
    const max = compareBars(alertFacts(row({ message: { key: 'x', params: { value: 60, max: 55 } } })))
    expect(max?.reference.kind).toBe('max')
    const stock = compareBars(alertFacts(row({ message: { key: 'x', params: { level: 400, threshold: 1000 } } })))
    expect([stock?.measured.kind, stock?.reference.kind]).toEqual(['level', 'threshold'])
    expect(barWidths(stock!)).toEqual({ measured: 40, reference: 100 })
    expect(compareBars(alertFacts(row({ message: { key: 'x', params: { value: 60 } } })))).toBeNull()      // rien à comparer : pas de barres
    expect(barWidths({ measured: { kind: 'value', amount: 0, unit: '' }, reference: { kind: 'max', amount: 0, unit: '' } })).toEqual({ measured: 0, reference: 0 })
  })
})

describe('pastille de la navigation', () => {
  it('invisible à 0 et sans réponse', () => {
    expect(badgeOf(null)).toBeNull()
    expect(badgeOf(undefined)).toBeNull()
    expect(badgeOf({ unacknowledged: 0, by_severity: { critical: 2 } })).toBeNull()   // des critiques acquittées : plus rien à faire
  })
  it('orange tant qu’il n’y a pas de critique, rouge sinon', () => {
    expect(badgeOf({ unacknowledged: 3, by_severity: { warning: 3 } })).toEqual({ count: 3, tone: 'warning' })
    expect(badgeOf({ unacknowledged: 3, by_severity: { critical: 1, warning: 2 } })).toEqual({ count: 3, tone: 'critical' })
    expect(badgeOf({ unacknowledged: 2, by_severity: {} })).toEqual({ count: 2, tone: 'warning' })
  })
  it('texte plafonné : 99+', () => {
    expect(badgeText(7)).toBe('7')
    expect(badgeText(99)).toBe('99')
    expect(badgeText(100)).toBe('99+')
  })
})

describe('liens et noms', () => {
  it('lien vers la fiche du flux, à l’étape où l’on peut agir', () => {
    expect(flowLink(row({ rule: 'no_data' }))).toBe('#/flux?flow=tab%3Ecomp%3Aelec&step=valeur')
    expect(flowLink(row({ rule: 'source_fallback' }))).toBe('#/flux?flow=tab%3Ecomp%3Aelec&step=valeur')
    expect(flowLink(row({ rule: 'source_drift' }))).toBe('#/flux?flow=tab%3Ecomp%3Aelec&step=controle')
    expect(flowLink(row({ rule: 'max_exceeded' }))).toBe('#/flux?flow=tab%3Ecomp%3Aelec')
    expect(flowLink(row({ flow: null }))).toBeNull()
  })
  it('noms des équipements pris dans l’arbre', () => {
    const names = entityNames({ type: 'site', code: 's', name: 'Usine', children: [{ type: 'zone', code: 'z', name: 'Zone', children: [{ type: 'entity', code: 'comp', name: 'Compresseur' }] }] })
    expect(names.get('comp')).toBe('Compresseur')
    expect(names.has('z')).toBe(false)
    expect(entityNames(undefined).size).toBe(0)
  })
  it('règles : titre traduit, code lisible pour une règle inconnue', () => {
    expect(ruleTitle('no_data')).toBe('No data')
    expect(ruleTitle('new_rule_x')).toBe('new rule x')
    expect(humanizeCode('a_b.c')).toBe('a b c')
    expect(RULE_ORDER).toEqual(Object.keys(RULE_KEYS))
    expect(SEVERITIES).toEqual(['critical', 'warning', 'info'])
  })
})

// ----------------------------------------------------------------------------- registre des messages
describe('registre des messages', () => {
  const KEYS_BY_VARIANT: Record<string, string> = {
    no_data: 'alerts.msg.no_data', off_hours_consumption: 'alerts.msg.off_hours_consumption', abnormal_high: 'alerts.msg.abnormal_high',
    max_exceeded: 'alerts.msg.max_exceeded', stock_low: 'alerts.msg.stock_low', source_fallback: 'alerts.msg.source_fallback', source_drift: 'alerts.msg.source_drift',
  }
  const FULL: Record<string, Record<string, unknown>> = {
    no_data: { hours: 6 },
    off_hours_consumption: { value: 123.4, expected: 40, unit: 'kWh' },
    abnormal_high: { value: 220, expected: 150, unit: 'kWh' },
    max_exceeded: { value: 61.5, max: 55, unit: 'kWh' },
    stock_low: { level: 400, threshold: 1000, unit: 'kg' },
    source_fallback: { source: 'Compteur', other: 'Estimation' },
    source_drift: { source: 'Estimation', other: 'Compteur', gap_pct: -22.4, tolerance_pct: 20 },
  }
  const bad = (s: string): boolean => /undefined|null|NaN|\{|\}|\[object/.test(s)

  it('chaque règle du lot 1 a sa variante, et la clé du contrat `alerts.msg.<variante>` y mène', () => {
    for (const rule of RULE_ORDER) expect(variantOf(`alerts.msg.${rule}`), rule).toBe(rule)
    expect(MESSAGE_VARIANTS).toEqual(expect.arrayContaining(RULE_ORDER))
    expect(MESSAGE_VARIANTS).toContain('source_none')
  })
  it('alias, suffixes et clés étrangères', () => {
    expect(variantOf('alerts.msg.off_hours')).toBe('off_hours_consumption')                // l'exemple du contrat §5.4
    expect(variantOf('alerts.msg.no_data.critical')).toBe('no_data')                       // suffixe inconnu : on retombe sur la variante
    expect(variantOf('alerts.msg.source_fallback.none')).toBe('source_none')
    expect(variantOf('alerts.msg.source_fallback_none')).toBe('source_none')
    expect(variantOf('alerts.msg.inconnue')).toBeNull()
    expect(variantOf('autre.chose')).toBeNull()
    expect(variantOf(null)).toBeNull()
    expect(variantOf('')).toBeNull()
  })
  it('toutes les formes existent en en / fr / it, avec les mêmes marqueurs ; la dernière n’en a aucun', () => {
    const forms = [...Object.values(MESSAGE_FORMS), UNKNOWN_FORMS]
    for (const list of forms) {
      for (const lang of LANGS) {
        const holders = list.map((k) => [...(templateIn(lang, k) ?? '{absent}').matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort().join())
        expect(holders[holders.length - 1], `${lang} ${list[list.length - 1]}`).toBe('')
        expect(holders.every((h) => !h.includes('absent'))).toBe(true)
      }
    }
  })
  it('chaque variante, paramètres complets : un texte sans marqueur ni « undefined », dans les trois langues', () => {
    for (const lang of LANGS) {
      setCurrentLang(lang)
      for (const [variant, key] of Object.entries(KEYS_BY_VARIANT)) {
        const text = alertText(row({ rule: variant, message: { key, params: FULL[variant] } }))
        expect(bad(text), `${lang} ${variant}: ${text}`).toBe(false)
        expect(text.length).toBeGreaterThan(8)
      }
    }
  })
  it('textes attendus (français) avec tous les paramètres', () => {
    setCurrentLang('fr')
    const t = (variant: string) => plain(alertText(row({ rule: variant, message: { key: KEYS_BY_VARIANT[variant], params: FULL[variant] } })))
    expect(t('no_data')).toBe('Aucune valeur reçue depuis 6 h')
    expect(t('off_hours_consumption')).toBe('Consommation hors ouverture : 123 kWh (niveau habituel 40 kWh)')
    expect(t('max_exceeded')).toBe('Maximum dépassé : 61,5 kWh pour une limite de 55 kWh')
    expect(t('stock_low')).toBe('Stock bas : niveau 400 kg (seuil 1 000 kg)')
    expect(t('source_fallback')).toBe('La source « Compteur » ne répond plus : « Estimation » prend le relais')
    expect(t('source_drift')).toBe('« Estimation » s\'écarte de « Compteur » de 22 % (tolérance 20 %)')
  })
  it('un paramètre absent, nul, vide ou illisible ne s’écrit jamais : on prend la forme plus courte', () => {
    const txt = (key: string, params: Record<string, unknown> | null | undefined, rule = 'no_data') => plain(alertText(row({ rule, message: { key, params } })))
    expect(txt('alerts.msg.no_data', {})).toBe('No value received')
    expect(txt('alerts.msg.no_data', { hours: null })).toBe('No value received')
    expect(txt('alerts.msg.no_data', { hours: '' })).toBe('No value received')
    expect(txt('alerts.msg.no_data', { hours: 'bientôt' })).toBe('No value received')
    expect(txt('alerts.msg.no_data', undefined)).toBe('No value received')
    expect(txt('alerts.msg.no_data', null)).toBe('No value received')
    expect(txt('alerts.msg.off_hours_consumption', { value: 12, unit: 'kWh' }, 'off_hours_consumption')).toBe('Consumption outside opening hours: 12 kWh')
    expect(txt('alerts.msg.off_hours_consumption', { expected: 40 }, 'off_hours_consumption')).toBe('Consumption outside opening hours')       // pas de valeur : pas de chiffre
    expect(txt('alerts.msg.stock_low', { level: 5, threshold: NaN }, 'stock_low')).toBe('Low stock: level 5')
    expect(txt('alerts.msg.max_exceeded', { max: 55 }, 'max_exceeded')).toBe('Maximum exceeded')
    expect(txt('alerts.msg.source_drift', { source: 'S', gap_pct: 12 }, 'source_drift')).toBe('“S” differs from another source of the flow by 12%')
    expect(txt('alerts.msg.source_drift', { gap_pct: 12 }, 'source_drift')).toBe('Two sources of the flow no longer agree')
    expect(txt('alerts.msg.source_fallback', { source: 'S' }, 'source_fallback')).toBe('The main source stopped answering')
  })
  it('zéro est une vraie valeur : il s’écrit', () => {
    expect(plain(alertText(row({ rule: 'max_exceeded', message: { key: 'alerts.msg.max_exceeded', params: { value: 0, max: 0, unit: 'kWh' } } })))).toBe('Maximum exceeded: 0 kWh for a limit of 0 kWh')
  })
  it('les chiffres du détail complètent un message sans paramètres ; ceux du message l’emportent', () => {
    const r = row({ message: { key: 'alerts.msg.max_exceeded', params: { value: 70 } }, detail: { value: 99, max: 55, unit: 'kWh' } })
    expect(plain(alertText(r))).toBe('Maximum exceeded: 70 kWh for a limit of 55 kWh')
  })
  it('clé inconnue : la variante de la règle ; règle inconnue : texte générique, jamais la clé brute', () => {
    expect(alertText(row({ rule: 'no_data', message: { key: 'alerts.msg.truc', params: { hours: 4 } } }))).toBe('No value received for 4 h')
    const unknown = alertText(row({ rule: 'rule_x', message: { key: 'alerts.msg.truc', params: {} } }))
    expect(unknown).toBe('Alert (rule_x)')
    expect(unknown).not.toContain('alerts.msg')
    expect(alertText(row({ rule: '', message: { key: 'zzz' } }))).toBe('Alert')
    expect(alertText(row({ rule: 'no_data', message: null, title: null }))).toBe('No value received')
  })
  it('le contrat écrit `title` dans l’exemple et `message` dans le texte : les deux formes sont lues', () => {
    expect(messageOf({ message: { key: 'a' }, title: null })?.key).toBe('a')
    expect(messageOf({ message: null, title: { key: 'b', params: {} } })?.key).toBe('b')
    expect(messageOf({ message: null, title: 'Texte en clair' })).toBeNull()
    expect(alertText(row({ rule: 'no_data', message: null, title: { key: 'alerts.msg.no_data', params: { hours: 3 } } }))).toBe('No value received for 3 h')
  })
  it('paramètres : nombres, unités, pourcentages, textes', () => {
    expect(toNumber(3)).toBe(3)
    expect(toNumber('3,5')).toBe(3.5)
    expect(toNumber(' 7 ')).toBe(7)
    for (const v of [null, undefined, '', '  ', 'x', NaN, Infinity, {}, []]) expect(toNumber(v), String(v)).toBeNull()
    expect(plain(withUnit(1234.5, 'm3'))).toBe('1,235 m³')
    expect(withUnit(2, null)).toBe('2')
    const p = messageParams({ hours: 3, value: 12.5, unit: 'kWh', gap_pct: -8, tolerance_pct: 5, source: ' Cpt ', entity: '', flow: 7 })
    expect(p).toMatchObject({ hours: '3' })
    expect(plain(p.value)).toBe('12.5 kWh')
    expect(p.source).toBe('Cpt')
    expect('entity' in p).toBe(false)
    expect('flow' in p).toBe(false)          // un nombre n'est pas un nom de flux
    expect(messageParams(null)).toEqual({})
    setCurrentLang('fr')
    expect(messageParams({ source: 'Grid meter', source_names: { en: 'Grid meter', fr: 'Compteur réseau' } }).source).toBe('Compteur réseau')
  })
  it('clés écrites par le contrat : traduites dans les trois langues pour la règle la plus courante', () => {
    const r = row({ rule: 'no_data', message: { key: 'alerts.msg.no_data', params: { hours: 14 } } })
    const out = (['en', 'fr', 'it'] as Lang[]).map((l) => { setCurrentLang(l); return plain(alertText(r)) })
    expect(out).toEqual(['No value received for 14 h', 'Aucune valeur reçue depuis 14 h', 'Nessun valore ricevuto da 14 h'])
    setCurrentLang('en')
    expect(translateIn('en', 'alerts.title' as TKey)).toBe('Alerts')
    expect(translate('nav.alerts')).toBe('Alerts')
  })
})
