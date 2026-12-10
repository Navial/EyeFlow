import { afterEach, describe, expect, it } from 'vitest'
import type { FlowOverview, FlowSource, SourceEvent } from '../../api/types'
import { setCurrentLang } from '../../i18n/core'
import {
  NO_FILTERS, DEFAULT_SORT, alertCount, buildCreateBody, buildPatch, canCompare, comparisonSource, controlRows, descriptionText, draftFrom, filterFlows, findExisting,
  flowCode, flowCounts, flowEvents, fold, groupByResource, hasFilters, hasNoValue, hasSensorIssue, isEstimated, isAlerting, isDirty, isWithoutSource, newFlowProblems, nextSort, originRank, originState, parseStep,
  pathLabel, sensorIssueText, sortFlows, toleranceValue, trajetProblems, usageSummary, hasLowPct, isLowPct, lowPctProblems, parseLowPct, type NewFlowDraft,
} from './model'

afterEach(() => setCurrentLang('en'))

// ----------------------------------------------------------------------------- données construites
const flow = (code: string, over: Partial<FlowOverview> = {}): FlowOverview => {
  const [path, resource] = code.split(':')
  const [from, to] = path.split('>')
  return {
    code, resource, from, to, from_name: from.toUpperCase(), to_name: to.toUpperCase(), loss: false, usage: 'consumption', max: null, description: null,
    mode: 'measured', unit: 'kWh', sources_count: 0, active_sources_count: 0, reference_kind: null, reference_source: null, estimated_share: 0,
    open_events: { fallback: 0, drift: 0 }, has_data: true, ...over,
  }
}
const stats = (hours: number): FlowSource['stats'] => ({ hours, total: hours * 10, reference_hours: 0, gap_pct: null, last_ts: null })
const source = (over: Partial<FlowSource> & { code: string }): FlowSource => ({
  kind: 'sensor', name: over.code, method: null, params: {}, priority: 1, status: 'active', state: 'ok', valid_from: null, valid_to: null, stale_after_hours: 3,
  drift_tolerance_pct: null, origin: 'app', sensor: null, stats: stats(10), ...over,
})
const event = (over: Partial<SourceEvent> & { id: number }): SourceEvent => ({
  flow_code: 'a>b:elec', flow_name: null, source_code: 'est', source_name: null, kind: 'drift', started_at: '2026-11-10T06:00:00+01:00', ended_at: null,
  hours: 5, fallback_to: null, against: 'cpt', gap_pct: 20, tolerance_pct: 15, ...over,
})

const FLOWS: FlowOverview[] = [
  flow('tab>comp:elec', { max: 55, sources_count: 3, active_sources_count: 3, reference_kind: 'sensor', open_events: { fallback: 0, drift: 1 } }),
  flow('res>tab:elec', { usage: 'transit', sources_count: 2, active_sources_count: 2, reference_kind: 'sensor', open_events: { fallback: 1, drift: 0 } }),
  flow('tab>osmo:elec', { sources_count: 1, active_sources_count: 1, reference_kind: 'manual' }),
  flow('tab>prem:elec'),
  flow('comp>air:air', { unit: 'Nm3', sources_count: 1, active_sources_count: 1, reference_kind: 'estimate' }),
  flow('chaud>form:vapeur', { mode: 'computed', unit: 'kg', description: 'Vapeur déduite par bilan' }),
  flow('form>dech:pse', { loss: true, unit: 'kg', has_data: false }),
]
const NAMES: Record<string, string> = { elec: 'Électricité', air: 'Air comprimé', vapeur: 'Vapeur', pse: 'Polystyrène' }
const rn = (c: string) => NAMES[c] ?? c
const codes = (rows: readonly { code: string }[]) => rows.map((r) => r.code)

// ----------------------------------------------------------------------------- résumé d'un flux
describe('résumé d’un flux', () => {
  it('trajet : nom affiché, sinon le code', () => {
    expect(pathLabel(flow('a>b:elec'))).toBe('A → B')
    expect(pathLabel(flow('a>b:elec', { from_name: null, to_name: '' }))).toBe('a → b')
  })
  it('usage : plafond écrit seulement s’il existe, jamais « max 0 »', () => {
    expect(usageSummary(flow('a>b:elec'))).toBe('Consumption')
    expect(usageSummary(flow('a>b:elec', { max: 40 }))).toContain('40')
    expect(usageSummary(flow('a>b:elec', { max: 0 }))).toBe('Consumption')
    expect(usageSummary(flow('a>b:elec', { usage: 'transit', max: 40 }))).toBe('Transit')
    expect(usageSummary(flow('a>b:elec', { usage: 'storage', max: 8000, unit: 'kg' }))).toMatch(/Storage .*8/)
  })
  it('une perte se dit « perte », quel que soit l’usage', () => {
    expect(usageSummary(flow('a>b:elec', { loss: true, usage: 'storage', max: 3 }))).not.toMatch(/Storage|3/)
  })
  it('alertes : bascules et dérives en cours s’additionnent', () => {
    expect(alertCount(flow('a>b:elec', { open_events: { fallback: 1, drift: 2 } }))).toBe(3)
    expect(isAlerting(flow('a>b:elec'))).toBe(false)
    expect(isAlerting(flow('a>b:elec', { open_events: { fallback: 0, drift: 1 } }))).toBe(true)
  })
  it('origine de la valeur : calculée, aucune source, en attente, valeur', () => {
    expect(originState(flow('a>b:elec', { mode: 'computed' }))).toBe('computed')
    expect(originState(flow('a>b:elec'))).toBe('none')
    expect(originState(flow('a>b:elec', { sources_count: 2 }))).toBe('waiting')
    expect(originState(flow('a>b:elec', { sources_count: 2, reference_kind: 'manual' }))).toBe('value')
  })
  it('« sans source » ne contient pas les flux calculés par bilan', () => {
    expect(isWithoutSource(flow('a>b:elec'))).toBe(true)
    expect(isWithoutSource(flow('a>b:elec', { mode: 'computed' }))).toBe(false)
    expect(isWithoutSource(flow('a>b:elec', { sources_count: 1 }))).toBe(false)
  })
  it('rang de l’origine, ce qui est à traiter d’abord : sans valeur < ni source ni mesure < capteur muet < capteur jamais reçu < estimation < relevé < capteur en ordre < calculée < sans source', () => {
    const ranks = [
      originRank(flow('a>b:elec', { sources_count: 1 })),
      originRank(flow('a>b:elec', { has_data: false })),
      originRank(flow('a>b:elec', { sources_count: 1, reference_kind: 'estimate', sensor_issue: { state: 'silent', hours: 3 } })),
      originRank(flow('a>b:elec', { sources_count: 1, reference_kind: 'estimate', sensor_issue: { state: 'never', hours: null } })),
      originRank(flow('a>b:elec', { sources_count: 1, reference_kind: 'estimate' })),
      originRank(flow('a>b:elec', { sources_count: 1, reference_kind: 'manual' })),
      originRank(flow('a>b:elec', { sources_count: 1, reference_kind: 'sensor' })),
      originRank(flow('a>b:elec', { mode: 'computed' })),
      originRank(flow('a>b:elec')),
    ]
    expect(ranks).toEqual([...ranks].sort((a, b) => a - b))
    expect(new Set(ranks).size).toBe(9)
  })
  it('sans valeur, capteur à vérifier, estimé : les trois pastilles du résumé', () => {
    const waiting = flow('a>b:elec', { sources_count: 1, sensor_issue: { state: 'never', hours: null } })
    const estimated = flow('c>d:elec', { sources_count: 1, reference_kind: 'estimate', sensor_issue: { state: 'silent', hours: 5 } })
    const fine = flow('e>f:elec', { sources_count: 1, reference_kind: 'sensor' })
    expect([waiting, estimated, fine].map(hasNoValue)).toEqual([true, false, false])
    expect([waiting, estimated, fine].map(hasSensorIssue)).toEqual([true, true, false])
    expect([waiting, estimated, fine].map(isEstimated)).toEqual([false, true, false])
    const all = [waiting, estimated, fine]
    expect(codes(filterFlows(all, { ...NO_FILTERS, noValue: true }))).toEqual(['a>b:elec'])
    expect(codes(filterFlows(all, { ...NO_FILTERS, sensorIssue: true }))).toEqual(['a>b:elec', 'c>d:elec'])
    expect(codes(filterFlows(all, { ...NO_FILTERS, estimated: true, sensorIssue: true }))).toEqual(['c>d:elec'])
    expect(hasFilters({ ...NO_FILTERS, estimated: true })).toBe(true)
  })
})

// ----------------------------------------------------------------------------- filtres
describe('filtres de la liste', () => {
  it('aucun filtre : tout, dans l’ordre reçu', () => {
    expect(filterFlows(FLOWS, NO_FILTERS)).toHaveLength(FLOWS.length)
    expect(hasFilters(NO_FILTERS)).toBe(false)
  })
  it('par ressource', () => {
    expect(codes(filterFlows(FLOWS, { ...NO_FILTERS, resource: 'air' }))).toEqual(['comp>air:air'])
    expect(filterFlows(FLOWS, { ...NO_FILTERS, resource: 'elec' })).toHaveLength(4)
    expect(hasFilters({ ...NO_FILTERS, resource: 'air' })).toBe(true)
  })
  it('« sans source » : mesurés sans aucune source, ni calculés ni pertes déjà couvertes', () => {
    expect(codes(filterFlows(FLOWS, { ...NO_FILTERS, noSource: true }))).toEqual(['tab>prem:elec', 'form>dech:pse'])
  })
  it('« en alerte » : au moins un événement en cours', () => {
    expect(codes(filterFlows(FLOWS, { ...NO_FILTERS, alerting: true }))).toEqual(['tab>comp:elec', 'res>tab:elec'])
  })
  it('les filtres se cumulent', () => {
    expect(filterFlows(FLOWS, { ...NO_FILTERS, resource: 'pse', alerting: true })).toEqual([])
    expect(codes(filterFlows(FLOWS, { ...NO_FILTERS, resource: 'elec', noSource: true }))).toEqual(['tab>prem:elec'])
  })
  it('texte : sans accent ni casse, tous les mots, dans ressource, équipements, code et description', () => {
    expect(codes(filterFlows(FLOWS, { ...NO_FILTERS, text: 'electricite' }, rn))).toHaveLength(4)
    expect(codes(filterFlows(FLOWS, { ...NO_FILTERS, text: 'ÉLECTRICITÉ comp' }, rn))).toEqual(['tab>comp:elec'])
    expect(codes(filterFlows(FLOWS, { ...NO_FILTERS, text: 'bilan' }, rn))).toEqual(['chaud>form:vapeur'])
    expect(codes(filterFlows(FLOWS, { ...NO_FILTERS, text: 'osmo' }))).toEqual(['tab>osmo:elec'])
    expect(filterFlows(FLOWS, { ...NO_FILTERS, text: 'zzz' })).toEqual([])
    expect(hasFilters({ ...NO_FILTERS, text: '  ' })).toBe(false)
  })
  it('fold enlève les accents', () => {
    expect(fold('Électricité À Ça')).toBe('electricite a ca')
  })
  it('effectifs des cases à cocher : sur l’ensemble, avant filtre', () => {
    expect(flowCounts(FLOWS)).toEqual({ total: 7, noSource: 2, alerting: 2, noValue: 1, sensorIssue: 0, estimated: 1 })
  })
})

// ----------------------------------------------------------------------------- tri
describe('tri de la liste', () => {
  it('par défaut : flux groupés par ressource croissante, puis par trajet', () => {
    expect(DEFAULT_SORT).toEqual({ key: 'path', dir: 'asc' })
    const sorted = sortFlows(FLOWS, DEFAULT_SORT, rn, 'fr')
    expect(sorted.map((f) => f.resource)).toEqual(['air', 'elec', 'elec', 'elec', 'elec', 'pse', 'vapeur'])
    expect(codes(sorted).slice(1, 5)).toEqual(['res>tab:elec', 'tab>comp:elec', 'tab>osmo:elec', 'tab>prem:elec'])
  })
  it('ne modifie pas le tableau reçu', () => {
    const before = codes(FLOWS)
    sortFlows(FLOWS, { key: 'path', dir: 'desc' })
    expect(codes(FLOWS)).toEqual(before)
  })
  it('décroissant : les groupes gardent leur ordre, l’ordre s’inverse à l’intérieur de chaque groupe', () => {
    const asc = sortFlows(FLOWS, { key: 'path', dir: 'asc' }, rn, 'fr')
    const desc = sortFlows(FLOWS, { key: 'path', dir: 'desc' }, rn, 'fr')
    expect(desc.map((f) => f.resource)).toEqual(asc.map((f) => f.resource))
    expect(codes(desc).slice(1, 5)).toEqual([...codes(asc).slice(1, 5)].reverse())
  })
  it('par usage : consommation, transit, stockage, perte', () => {
    const rows = [flow('a>b:elec', { loss: true }), flow('c>d:elec', { usage: 'storage' }), flow('e>f:elec', { usage: 'transit' }), flow('g>h:elec')]
    expect(codes(sortFlows(rows, { key: 'usage', dir: 'asc' }))).toEqual(['g>h:elec', 'e>f:elec', 'c>d:elec', 'a>b:elec'])
  })
  it('par usage, à usage égal : plafond le plus bas d’abord, sans plafond en dernier', () => {
    const rows = [flow('a>b:elec'), flow('c>d:elec', { max: 50 }), flow('e>f:elec', { max: 10 })]
    expect(codes(sortFlows(rows, { key: 'usage', dir: 'asc' }))).toEqual(['e>f:elec', 'c>d:elec', 'a>b:elec'])
  })
  it('par origine : à l’intérieur d’une ressource, le plus à traiter d’abord, sans source en dernier', () => {
    const sorted = sortFlows(FLOWS, { key: 'origin', dir: 'asc' }, rn, 'fr')
    expect(codes(sorted)).toEqual(['comp>air:air', 'tab>osmo:elec', 'res>tab:elec', 'tab>comp:elec', 'tab>prem:elec', 'form>dech:pse', 'chaud>form:vapeur'])
  })
  it('groupByResource : un groupe par ressource, dans l’ordre du tri', () => {
    const groups = groupByResource(sortFlows(FLOWS, DEFAULT_SORT, rn, 'fr'))
    expect(groups.map((g) => [g.resource, g.rows.length])).toEqual([['air', 1], ['elec', 4], ['pse', 1], ['vapeur', 1]])
    expect(groupByResource([])).toEqual([])
  })
  it('par alertes : les plus nombreuses d’abord en un clic', () => {
    const next = nextSort(DEFAULT_SORT, 'alerts')
    expect(next).toEqual({ key: 'alerts', dir: 'desc' })
    const sorted = sortFlows(FLOWS, next, rn, 'fr')
    expect(codes(sorted).slice(1, 3).sort()).toEqual(['res>tab:elec', 'tab>comp:elec'])
    expect(alertCount(sorted[3])).toBe(0)
  })
  it('clic sur l’en-tête : même colonne = on inverse, autre colonne = croissant', () => {
    expect(nextSort({ key: 'origin', dir: 'asc' }, 'origin')).toEqual({ key: 'origin', dir: 'desc' })
    expect(nextSort({ key: 'origin', dir: 'desc' }, 'origin')).toEqual({ key: 'origin', dir: 'asc' })
    expect(nextSort({ key: 'origin', dir: 'desc' }, 'path')).toEqual({ key: 'path', dir: 'asc' })
  })
})

// ----------------------------------------------------------------------------- étapes
describe('étapes de la fiche', () => {
  it('étape inconnue ou absente = Trajet', () => {
    expect(parseStep('valeur')).toBe('valeur')
    expect(parseStep('controle')).toBe('controle')
    expect(parseStep('trajet')).toBe('trajet')
    expect(parseStep('autre')).toBe('trajet')
    expect(parseStep(null)).toBe('trajet')
    expect(parseStep(undefined)).toBe('trajet')
  })
})

// ----------------------------------------------------------------------------- trajet : modification
describe('modification du trajet', () => {
  const base = flow('a>b:elec', { max: 40, description: 'Atelier' })
  it('rien changé = rien à envoyer', () => {
    expect(buildPatch(base, draftFrom(base))).toEqual({})
    expect(isDirty(base, draftFrom(base))).toBe(false)
  })
  it('seulement les champs modifiés', () => {
    expect(buildPatch(base, { ...draftFrom(base), max: '60' })).toEqual({ max: 60 })
    expect(buildPatch(base, { ...draftFrom(base), max: '60,5' })).toEqual({ max: 60.5 })
    expect(buildPatch(base, { ...draftFrom(base), usage: 'storage' })).toEqual({ usage: 'storage' })
    expect(buildPatch(base, { ...draftFrom(base), description: ' Atelier 2 ' })).toEqual({ description: 'Atelier 2' })
  })
  it('plafond vidé = null ; description vidée = null', () => {
    expect(buildPatch(base, { ...draftFrom(base), max: '' })).toEqual({ max: null })
    expect(buildPatch(base, { ...draftFrom(base), description: '  ' })).toEqual({ description: null })
  })
  it('un espace en fin de description n’est pas une modification', () => {
    expect(buildPatch(base, { ...draftFrom(base), description: 'Atelier  ' })).toEqual({})
  })
  it('description traduite : un seul champ prérempli en français ; inchangée, rien n’est envoyé (les traductions restent) ; modifiée, un texte simple', () => {
    const translated = flow('a>b:elec', { description: 'Main motor', descriptions: { en: 'Main motor', fr: 'Moteur principal', it: 'Motore' } })
    expect(descriptionText(translated)).toBe('Moteur principal')
    expect(descriptionText(flow('a>b:elec', { description: 'Main motor', descriptions: { en: 'Main motor' } }))).toBe('Main motor')
    expect(draftFrom(translated).description).toBe('Moteur principal')
    expect(buildPatch(translated, draftFrom(translated))).toEqual({})
    expect(buildPatch(translated, { ...draftFrom(translated), description: 'Moteur 2' })).toEqual({ description: 'Moteur 2' })
  })
  it('passer en transit supprime le plafond', () => {
    expect(buildPatch(base, { ...draftFrom(base), usage: 'transit' })).toEqual({ usage: 'transit', max: null })
  })
  it('passer en perte remet l’usage et le plafond à zéro', () => {
    expect(buildPatch(base, { ...draftFrom(base), loss: true })).toEqual({ loss: true, max: null })
    const storage = flow('a>b:elec', { usage: 'storage', max: 100 })
    expect(buildPatch(storage, { ...draftFrom(storage), loss: true })).toEqual({ loss: true, usage: 'consumption', max: null })
  })
  it('plafond invalide : signalé, et jamais envoyé', () => {
    for (const bad of ['0', '-5', 'abc']) {
      expect(trajetProblems({ ...draftFrom(base), max: bad }), bad).toEqual(['max_invalid'])
      expect(buildPatch(base, { ...draftFrom(base), max: bad }), bad).toEqual({})
    }
    expect(trajetProblems({ ...draftFrom(base), max: '' })).toEqual([])
    expect(trajetProblems({ ...draftFrom(base), max: 'abc', usage: 'transit' })).toEqual([])
    expect(trajetProblems({ ...draftFrom(base), max: 'abc', loss: true })).toEqual([])
  })
})

// ----------------------------------------------------------------------------- seuil de stock bas (règle « stock bas », NOTES_M.md §5.3)
describe('seuil de stock bas (low_pct)', () => {
  const stock = flow('a>b:pse', { usage: 'storage', max: 8000, unit: 'kg', low_pct: 20 })
  it('seuil valide : un pourcentage de 0 (exclu) à 100', () => {
    for (const ok of [0.5, 15, 100]) expect(isLowPct(ok), String(ok)).toBe(true)
    for (const bad of [0, -1, 100.1, NaN, null, undefined]) expect(isLowPct(bad as number | null | undefined), String(bad)).toBe(false)
  })
  it('saisie : vide = seuil par défaut (null), virgule acceptée, invalide = undefined', () => {
    expect(parseLowPct('')).toBeNull()
    expect(parseLowPct('  ')).toBeNull()
    expect(parseLowPct('15')).toBe(15)
    expect(parseLowPct('12,5')).toBe(12.5)
    for (const bad of ['0', '-3', '101', 'abc', '10 %']) expect(parseLowPct(bad), bad).toBeUndefined()
  })
  it('le brouillon reprend le seuil du flux ; absent = vide (jamais 0)', () => {
    expect(draftFrom(stock).lowPct).toBe('20')
    expect(draftFrom(flow('a>b:pse', { usage: 'storage' })).lowPct).toBe('')
    expect(draftFrom(flow('a>b:pse', { usage: 'storage', low_pct: null })).lowPct).toBe('')
  })
  it('le champ n’existe que pour une entrée de stockage (ni perte, ni consommation, ni transit)', () => {
    expect(hasLowPct(draftFrom(stock))).toBe(true)
    expect(hasLowPct({ ...draftFrom(stock), loss: true })).toBe(false)
    expect(hasLowPct({ ...draftFrom(stock), usage: 'consumption' })).toBe(false)
    expect(hasLowPct({ ...draftFrom(stock), usage: 'transit' })).toBe(false)
  })
  it('PATCH : seulement si le seuil change ; vidé = null (retour au défaut de la règle)', () => {
    expect(buildPatch(stock, draftFrom(stock))).toEqual({})
    expect(buildPatch(stock, { ...draftFrom(stock), lowPct: '25' })).toEqual({ low_pct: 25 })
    expect(buildPatch(stock, { ...draftFrom(stock), lowPct: '12,5' })).toEqual({ low_pct: 12.5 })
    expect(buildPatch(stock, { ...draftFrom(stock), lowPct: '' })).toEqual({ low_pct: null })
    const unset = flow('a>b:pse', { usage: 'storage', max: 8000 })
    expect(buildPatch(unset, { ...draftFrom(unset), lowPct: '' })).toEqual({})
    expect(buildPatch(unset, { ...draftFrom(unset), lowPct: '15' })).toEqual({ low_pct: 15 })
  })
  it('un seuil invalide est signalé et jamais envoyé', () => {
    for (const bad of ['0', '-5', '150', 'abc']) {
      expect(lowPctProblems({ ...draftFrom(stock), lowPct: bad }), bad).toEqual(['low_invalid'])
      expect(buildPatch(stock, { ...draftFrom(stock), lowPct: bad }), bad).toEqual({})
    }
    expect(lowPctProblems({ ...draftFrom(stock), lowPct: '' })).toEqual([])
    expect(lowPctProblems({ ...draftFrom(stock), lowPct: 'abc', usage: 'consumption' })).toEqual([])       // sans objet hors stockage
    expect(trajetProblems({ ...draftFrom(stock), lowPct: 'abc' })).toEqual([])                              // ne touche pas aux problèmes du plafond
  })
  it('hors stockage, le seuil n’est jamais envoyé', () => {
    expect(buildPatch(stock, { ...draftFrom(stock), usage: 'consumption', lowPct: '30' })).toEqual({ usage: 'consumption' })
    expect(buildPatch(stock, { ...draftFrom(stock), loss: true, lowPct: '30' })).toEqual({ loss: true, usage: 'consumption', max: null })
  })
  it('passer à « stockage » avec un seuil : usage et seuil partent ensemble', () => {
    const conso = flow('a>b:pse', { max: 40 })
    expect(buildPatch(conso, { ...draftFrom(conso), usage: 'storage', lowPct: '10' })).toEqual({ usage: 'storage', low_pct: 10 })
  })
  it('résumé : le seuil s’écrit pour un stock qui en a un, jamais « 0 % »', () => {
    expect(usageSummary(stock)).toMatch(/Storage .*capacity.*low below 20%/)
    expect(usageSummary(flow('a>b:pse', { usage: 'storage', max: 8000, unit: 'kg' }))).not.toMatch(/low/)
    expect(usageSummary(flow('a>b:pse', { usage: 'storage', max: 8000, unit: 'kg', low_pct: 0 }))).not.toMatch(/low|0%/)
    expect(usageSummary(flow('a>b:pse', { usage: 'consumption', max: 8000, low_pct: 20 }))).not.toMatch(/low/)
    setCurrentLang('fr')
    expect(usageSummary(stock).replace(/[\u00a0\u202f]/g, ' ')).toMatch(/Stockage .*bas sous 20 %/)
  })
  it('l’assistant de création ne demande pas le seuil et ne l’envoie pas', () => {
    expect(buildCreateBody({ resource: 'pse', from: 'a', to: 'b', loss: false, usage: 'storage', max: '8000', lowPct: '10', description: '' })).not.toHaveProperty('low_pct')
  })
})

// ----------------------------------------------------------------------------- assistant de création
describe('assistant de création', () => {
  const draft = (over: Partial<NewFlowDraft> = {}): NewFlowDraft => ({ resource: 'elec', from: 'res', to: 'comp', loss: false, usage: 'consumption', max: '', lowPct: '', description: '', ...over })
  it('le code suit la règle du fichier d’usine', () => {
    expect(flowCode('res', 'comp', 'elec')).toBe('res>comp:elec')
  })
  it('un flux complet et nouveau est accepté', () => {
    expect(newFlowProblems(draft(), FLOWS)).toEqual([])
  })
  it('origine ou destination manquante', () => {
    expect(newFlowProblems(draft({ from: '' }), FLOWS)).toEqual(['ends'])
    expect(newFlowProblems(draft({ to: '' }), FLOWS)).toEqual(['ends'])
    expect(newFlowProblems(draft({ resource: '' }), FLOWS)).toEqual(['ends'])
  })
  it('origine = destination refusée', () => {
    expect(newFlowProblems(draft({ to: 'res' }), FLOWS)).toEqual(['same'])
  })
  it('flux déjà existant : signalé avec son code', () => {
    const d = draft({ from: 'tab', to: 'osmo' })
    expect(newFlowProblems(d, FLOWS)).toEqual(['exists'])
    expect(findExisting(FLOWS, d)).toBe('tab>osmo:elec')
    expect(findExisting(FLOWS, draft())).toBeNull()
  })
  it('même trajet, autre ressource : permis', () => {
    expect(newFlowProblems(draft({ from: 'tab', to: 'osmo', resource: 'air' }), FLOWS)).toEqual([])
  })
  it('plafond invalide', () => {
    expect(newFlowProblems(draft({ max: '-1' }), FLOWS)).toEqual(['max_invalid'])
  })
  it('corps minimal : seulement ce qui est renseigné', () => {
    expect(buildCreateBody(draft())).toEqual({ from_entity: 'res', to_entity: 'comp', resource: 'elec', loss: false })
  })
  it('corps complet : usage, plafond, description', () => {
    expect(buildCreateBody(draft({ usage: 'storage', max: '8 000', description: ' Silo ' })))
      .toEqual({ from_entity: 'res', to_entity: 'comp', resource: 'elec', loss: false, usage: 'storage', max: 8000, description: 'Silo' })
  })
  it('une perte n’a ni usage ni plafond ; un transit n’a pas de plafond', () => {
    expect(buildCreateBody(draft({ loss: true, usage: 'storage', max: '10' }))).toEqual({ from_entity: 'res', to_entity: 'comp', resource: 'elec', loss: true })
    expect(buildCreateBody(draft({ usage: 'transit', max: '10' }))).toEqual({ from_entity: 'res', to_entity: 'comp', resource: 'elec', loss: false, usage: 'transit' })
  })
})

// ----------------------------------------------------------------------------- contrôle
describe('contrôle des sources', () => {
  const cpt = source({ code: 'cpt', kind: 'sensor', priority: 2 })
  const est = source({ code: 'est', kind: 'estimate', priority: 1, drift_tolerance_pct: 25 })
  const man = source({ code: 'man', kind: 'manual', priority: 3, drift_tolerance_pct: 0 })
  it('l’étalon est le premier capteur ou relevé actif qui a des valeurs, pas une estimation', () => {
    expect(comparisonSource([est, cpt, man])?.code).toBe('cpt')
    expect(comparisonSource([est])).toBeNull()
    expect(comparisonSource([])).toBeNull()
  })
  it('un capteur sans valeur ou retiré ne sert pas d’étalon', () => {
    expect(comparisonSource([source({ code: 'a', stats: stats(0) }), man])?.code).toBe('man')
    expect(comparisonSource([source({ code: 'a', status: 'retired' }), est])).toBeNull()
  })
  it('lignes : par priorité, rôle et tolérance effective', () => {
    const rows = controlRows([man, cpt, est, source({ code: 'old', status: 'retired' })])
    expect(rows.map((r) => [r.source.code, r.role])).toEqual([['est', 'compared'], ['cpt', 'etalon'], ['man', 'compared']])
    expect(rows[0].tolerance).toEqual({ pct: 25, custom: true, off: false })
    expect(rows[2].tolerance).toEqual({ pct: 0, custom: true, off: true })
    expect(controlRows([cpt])[0].tolerance).toEqual({ pct: 15, custom: false, off: false })
  })
  it('comparer n’a de sens qu’avec un étalon et une autre source', () => {
    expect(canCompare(controlRows([cpt, est]))).toBe(true)
    expect(canCompare(controlRows([cpt]))).toBe(false)
    expect(canCompare(controlRows([est]))).toBe(false)
    expect(canCompare(controlRows([]))).toBe(false)
  })
  it('écart toléré saisi : vide = défaut, 0 = pas de contrôle, 1 à 100, sinon invalide', () => {
    expect(toleranceValue('')).toBeNull()
    expect(toleranceValue('0')).toBe(0)
    expect(toleranceValue('12,5')).toBe(12.5)
    expect(toleranceValue('100')).toBe(100)
    for (const bad of ['101', '-3', 'abc', '0,5']) expect(toleranceValue(bad), bad).toBeUndefined()
  })
})

describe('événements d’un flux', () => {
  const sources = [{ code: 'cpt', name: 'Compteur' }, { code: 'est', name: 'Estimation' }, { code: 'bak', name: 'Secours' }]
  it('en cours d’abord, puis du plus récent au plus ancien', () => {
    const list = flowEvents([
      event({ id: 1, started_at: '2026-11-01T00:00:00+01:00', ended_at: '2026-11-02T00:00:00+01:00' }),
      event({ id: 2, started_at: '2026-11-05T00:00:00+01:00', ended_at: '2026-11-06T00:00:00+01:00' }),
      event({ id: 3, started_at: '2026-11-03T00:00:00+01:00', ended_at: null }),
    ], sources)
    expect(list.map((e) => e.id)).toEqual([3, 2, 1])
    expect(list.map((e) => e.open)).toEqual([true, false, false])
  })
  it('dérive : noms des deux sources, écart et tolérance', () => {
    const [e] = flowEvents([event({ id: 1 })], sources)
    expect(e).toMatchObject({ kind: 'drift', sourceName: 'Estimation', otherName: 'Compteur', gapPct: 20, tolerancePct: 15 })
  })
  it('bascule : la source qui remplace, pas d’écart', () => {
    const [e] = flowEvents([event({ id: 1, kind: 'fallback', source_code: 'cpt', fallback_to: 'bak', against: null, gap_pct: null, tolerance_pct: null })], sources)
    expect(e).toMatchObject({ kind: 'fallback', sourceName: 'Compteur', otherName: 'Secours', gapPct: null, tolerancePct: null })
  })
  it('source inconnue : le nom de l’événement, sinon le code', () => {
    const [a] = flowEvents([event({ id: 1, source_code: 'zzz', source_name: 'Ancienne' })], sources)
    const [b] = flowEvents([event({ id: 2, source_code: 'zzz', source_name: null })], sources)
    expect(a.sourceName).toBe('Ancienne')
    expect(b.sourceName).toBe('zzz')
  })
  it('anciens événements sans les champs de dérive : valeurs nulles, pas d’erreur', () => {
    const old: SourceEvent = { id: 1, flow_code: 'a>b:elec', flow_name: null, source_code: 'est', source_name: null, kind: 'fallback', started_at: '2026-11-01T00:00:00+01:00', ended_at: null, hours: 3, fallback_to: 'cpt' }
    const [e] = flowEvents([old], sources)
    expect(e).toMatchObject({ gapPct: null, tolerancePct: null, otherName: 'Compteur' })
  })
})

describe('sensorIssueText : la phrase sur le capteur qui ne parle pas', () => {
  it('jamais reçu, muet depuis N heures (puis jours), muet sans durée connue', () => {
    setCurrentLang('fr')
    expect(sensorIssueText({ state: 'never', hours: null })).toBe('Capteur jamais reçu')
    expect(sensorIssueText({ state: 'silent', hours: 3 })).toBe('Capteur muet depuis 3 h')
    expect(sensorIssueText({ state: 'silent', hours: 52 })).toBe('Capteur muet depuis 2 j 4 h')
    expect(sensorIssueText({ state: 'silent', hours: null })).toBe('Capteur muet')
  })
  it('rien à dire sans problème (ou avec une ancienne API sans le champ)', () => {
    expect(sensorIssueText(null)).toBeNull()
    expect(sensorIssueText(undefined)).toBeNull()
  })
})
