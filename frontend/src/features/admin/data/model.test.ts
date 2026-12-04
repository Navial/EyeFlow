import { describe, expect, it } from 'vitest'
import type { DataHour } from '../../../api/data'
import type { FlowOverview, TreeNodeDto } from '../../../api/types'
import { setCurrentLang } from '../../../i18n/core'
import { ApiError } from '../../../api/client'
import {
  DATA_ERROR_CODES, MAX_DAYS, buildCorrectionBody, canCorrectRow, canRestore, chartModel, clampPeriod, completedHours, dataErrorKey, defaultPeriod, exceedsMax,
  groupFlows, hourParam, isDataAffectedKey, isRepeatedHour, needsAttention, offsetLabel, periodDays, periodError, periodParams, provenanceOf, reasonLength, rowState,
  summarize, validateQuantity, validateReason, zoneByEntity,
} from './model'
import { translate, type TKey } from '../../../i18n/core'

const TZ = 'Europe/Brussels'
const NOW = Date.parse('2026-11-23T12:30:00+01:00')
const hour = (t: string, over: Partial<DataHour> = {}): DataHour => ({ t, quantity: 10, quality: 0, origin: 'sensor', source: { code: 'cpt', kind: 'sensor' }, correction: null, ...over })
const corr = { id: 1, original_quantity: 99, reason: 'capteur bloqué', by: 'Ana', at: '2026-11-23T09:00:00+01:00' }

describe('période', () => {
  it('par défaut : les 7 derniers jours, aujourd’hui compris, dans le fuseau de l’usine', () => {
    expect(defaultPeriod(NOW, TZ)).toEqual({ from: '2026-11-17', to: '2026-11-23' })
    // 23 h 30 UTC le 22 = déjà le 23 à Bruxelles
    expect(defaultPeriod(Date.parse('2026-11-22T23:30:00Z'), TZ).to).toBe('2026-11-23')
    expect(defaultPeriod(Date.parse('2026-11-22T23:30:00Z'), 'UTC').to).toBe('2026-11-22')
  })
  it('31 jours au plus, bornes comprises', () => {
    expect(defaultPeriod(NOW, TZ, 31)).toEqual({ from: '2026-10-24', to: '2026-11-23' })
    expect(periodDays({ from: '2026-10-24', to: '2026-11-23' })).toBe(MAX_DAYS)
    expect(periodError({ from: '2026-10-24', to: '2026-11-23' })).toBeNull()
    expect(periodError({ from: '2026-10-23', to: '2026-11-23' })).toBe('tooLong')
    expect(defaultPeriod(NOW, TZ, 90).from).toBe('2026-10-24')
  })
  it('refuse les dates illisibles ou à l’envers', () => {
    expect(periodError({ from: '', to: '2026-11-23' })).toBe('invalid')
    expect(periodError({ from: '2026-02-30', to: '2026-03-02' })).toBe('invalid')
    expect(periodError({ from: '2026-11-24', to: '2026-11-23' })).toBe('order')
    expect(periodDays({ from: '2026-11-24', to: '2026-11-23' })).toBe(0)
  })
  it('paramètres de requête : dates locales, fin exclue (lendemain du dernier jour), y compris à la fin d’un mois', () => {
    expect(periodParams({ from: '2026-11-17', to: '2026-11-23' })).toEqual({ from: '2026-11-17', to: '2026-11-24' })
    expect(periodParams({ from: '2026-10-31', to: '2026-10-31' })).toEqual({ from: '2026-10-31', to: '2026-11-01' })
    expect(periodParams({ from: '2026-12-30', to: '2026-12-31' }).to).toBe('2027-01-01')
  })
  it('une période trop longue est ramenée aux 31 derniers jours', () => {
    expect(clampPeriod({ from: '2026-01-01', to: '2026-11-23' })).toEqual({ from: '2026-10-24', to: '2026-11-23' })
    const ok = { from: '2026-11-17', to: '2026-11-23' }
    expect(clampPeriod(ok)).toBe(ok)
  })
})

describe('heure envoyée', () => {
  it('garde le décalage du serveur : l’heure répétée du passage à l’heure d’hiver reste distincte', () => {
    const a = hourParam('2026-10-25T02:00:00+02:00', TZ)
    const b = hourParam('2026-10-25T02:00:00+01:00', TZ)
    expect(a).toBe('2026-10-25T02:00:00+02:00')
    expect(b).toBe('2026-10-25T02:00:00+01:00')
    expect(a).not.toBe(b)
    expect(hourParam('2026-11-23T10:00:00Z', TZ)).toBe('2026-11-23T10:00:00Z')
  })
  it('sans décalage : instant UTC explicite (jamais une heure « flottante »)', () => {
    expect(hourParam('2026-11-23T10:00:00', TZ)).toBe('2026-11-23T09:00:00Z')
    expect(hourParam('2026-07-01T10:00', TZ)).toBe('2026-07-01T08:00:00Z')
  })
  it('décalage lisible et détection de l’heure répétée', () => {
    expect(offsetLabel('2026-10-25T02:00:00+01:00')).toBe('UTC+01:00')
    expect(offsetLabel('2026-10-25T02:00:00+0200')).toBe('UTC+02:00')
    expect(offsetLabel('2026-10-25T02:00:00Z')).toBe('UTC')
    expect(offsetLabel('2026-10-25T02:00:00')).toBe('')
    expect(isRepeatedHour('2026-10-25T02:00:00+02:00', TZ)).toBe(true)
    expect(isRepeatedHour('2026-10-25T02:00:00+01:00', TZ)).toBe(true)
    expect(isRepeatedHour('2026-10-25T03:00:00+01:00', TZ)).toBe(false)
    expect(isRepeatedHour('2026-11-23T10:00:00+01:00', TZ)).toBe(false)
  })
})

describe('état et provenance d’une ligne', () => {
  const past = '2026-11-23T09:00:00+01:00'
  it('une heure qui n’est pas terminée n’est ni un trou ni corrigeable', () => {
    const cur = hour('2026-11-23T12:00:00+01:00', { quantity: null, quality: null, origin: null, source: null })
    expect(rowState(cur, NOW)).toBe('future')
    expect(rowState(hour('2026-11-23T11:00:00+01:00'), NOW)).toBe('ok') // terminée à 12 h
    expect(completedHours([cur, hour(past)], NOW)).toHaveLength(1)
    expect(canCorrectRow({ correctable: true }, cur, NOW, true)).toBe(false)
  })
  it('trou, suspecte, corrigée, normale', () => {
    expect(rowState(hour(past, { quantity: null, quality: null, origin: null, source: null }), NOW)).toBe('gap')
    expect(rowState(hour(past, { quality: 2 }), NOW)).toBe('suspect')
    expect(rowState(hour(past, { origin: 'manual', source: null, correction: corr }), NOW)).toBe('corrected')
    expect(rowState(hour(past), NOW)).toBe('ok')
    expect(rowState(hour(past, { quantity: 0 }), NOW)).toBe('ok') // zéro n’est pas un trou
  })
  it('provenance : mesurée, estimée, manuelle ; rien pour un trou', () => {
    expect(provenanceOf(hour(past))).toBe('measured')
    expect(provenanceOf(hour(past, { quality: 1, source: { code: 'est', kind: 'estimate' } }))).toBe('estimated')
    expect(provenanceOf(hour(past, { source: { code: 'idx', kind: 'manual' } }))).toBe('manual')
    expect(provenanceOf(hour(past, { origin: 'manual', source: null, correction: corr }))).toBe('manual')
    expect(provenanceOf(hour(past, { quantity: null, quality: null, origin: null, source: null }))).toBeNull()
  })
  it('« Corriger » : droit, flux corrigeable et heure terminée, tous les trois', () => {
    const h = hour(past)
    expect(canCorrectRow({ correctable: true }, h, NOW, true)).toBe(true)
    expect(canCorrectRow({ correctable: true }, h, NOW, false)).toBe(false)
    expect(canCorrectRow({ correctable: false }, h, NOW, true)).toBe(false)
  })
  it('résumé et heures à vérifier', () => {
    const hs = [hour(past), hour(past.replace('09', '08'), { quantity: null, quality: null, origin: null, source: null }), hour(past.replace('09', '07'), { quality: 2 }),
      hour(past.replace('09', '06'), { correction: corr, origin: 'manual', source: null }), hour('2026-11-23T12:00:00+01:00')]
    expect(summarize(hs, NOW)).toEqual({ total: 4, gaps: 1, suspects: 1, corrected: 1 })
    expect(hs.filter((h) => needsAttention(h, NOW))).toHaveLength(3)
  })
  it('courbe : ordre du temps, trou = null, points corrigés et suspects à part', () => {
    const hs = [hour('2026-11-23T07:00:00+01:00', { quantity: 5 }), hour('2026-11-23T08:00:00+01:00', { quantity: null, quality: null, origin: null, source: null }),
      hour('2026-11-23T09:00:00+01:00', { quantity: 50, quality: 2 }), hour('2026-11-23T10:00:00+01:00', { quantity: 7, correction: corr, origin: 'manual', source: null })]
    const m = chartModel(hs, NOW)
    expect(m.values).toEqual([5, null, 50, 7])
    expect(m.suspect).toEqual([null, null, 50, null])
    expect(m.corrected).toEqual([null, null, null, 7])
  })
})

describe('quantité et motif', () => {
  it('quantité : virgule ou point, zéro accepté', () => {
    expect(validateQuantity('12,5')).toEqual({ ok: true, value: 12.5 })
    expect(validateQuantity(' 1 200.75 ')).toEqual({ ok: true, value: 1200.75 })
    expect(validateQuantity('0')).toEqual({ ok: true, value: 0 })
  })
  it('quantité : vide, texte, négatif, infini refusés', () => {
    expect(validateQuantity('')).toEqual({ ok: false, error: 'empty' })
    expect(validateQuantity('  ')).toEqual({ ok: false, error: 'empty' })
    expect(validateQuantity('abc')).toEqual({ ok: false, error: 'nan' })
    expect(validateQuantity('NaN')).toEqual({ ok: false, error: 'nan' })
    expect(validateQuantity('Infinity')).toEqual({ ok: false, error: 'nan' })
    expect(validateQuantity('1e3')).toEqual({ ok: false, error: 'nan' })
    expect(validateQuantity('-3')).toEqual({ ok: false, error: 'negative' })
  })
  it('motif : 5 à 500 caractères, espaces de bord ignorés', () => {
    expect(validateReason('abcd')).toEqual({ ok: false, error: 'short' })
    expect(validateReason('   abcd   ')).toEqual({ ok: false, error: 'short' })
    expect(validateReason('abcde')).toEqual({ ok: true, value: 'abcde' })
    expect(validateReason('  capteur bloqué  ')).toEqual({ ok: true, value: 'capteur bloqué' })
    expect(validateReason('x'.repeat(500)).ok).toBe(true)
    expect(validateReason('x'.repeat(501))).toEqual({ ok: false, error: 'long' })
    expect(reasonLength('éééé😀')).toBe(5) // des caractères, pas des octets
  })
  it('avertissement : seulement quand le maximum est connu et très dépassé', () => {
    expect(exceedsMax(100, 40)).toBe(true)
    expect(exceedsMax(50, 40)).toBe(false)
    expect(exceedsMax(60, 40)).toBe(false) // 1,5 x exactement : pas encore « largement »
    expect(exceedsMax(1e6, null)).toBe(false)
    expect(exceedsMax(1e6, 0)).toBe(false)
  })
  it('corps de la requête : flux, heure décalée, quantité numérique, motif nettoyé ; null si invalide', () => {
    expect(buildCorrectionBody('a>b:elec', '2026-10-25T02:00:00+01:00', '12,5', '  capteur bloqué  ', TZ))
      .toEqual({ flow: 'a>b:elec', t: '2026-10-25T02:00:00+01:00', quantity: 12.5, reason: 'capteur bloqué' })
    expect(buildCorrectionBody('a>b:elec', '2026-10-25T02:00:00+01:00', '', 'capteur bloqué', TZ)).toBeNull()
    expect(buildCorrectionBody('a>b:elec', '2026-10-25T02:00:00+01:00', '1', 'non', TZ)).toBeNull()
  })
})

describe('codes d’erreur du contrat', () => {
  const codes = ['computed_flow', 'future_hour', 'hour_not_aligned', 'invalid_quantity', 'reason_required', 'range_too_long', 'not_active', 'compressed_range',
    'invalid_time', 'invalid_range', 'invalid_status', 'unknown_correction', 'validation_error']
  it('chaque code a un message dans les trois langues', () => {
    for (const code of codes) {
      expect(DATA_ERROR_CODES).toContain(code)
      const key = dataErrorKey(new ApiError('x', 422, '', code)) as TKey
      expect(key, code).toBe(`dataview.err.${code}`)
      for (const lang of ['en', 'fr', 'it'] as const) {
        setCurrentLang(lang)
        expect(translate(key), `${lang} ${code}`).not.toBe(key)
      }
    }
    setCurrentLang('en')
  })
  it('code inconnu ou absent : message générique du statut', () => {
    expect(dataErrorKey(new ApiError('x', 500, '', 'boom'))).toBeNull()
    expect(dataErrorKey(new ApiError('x', 500))).toBeNull()
    expect(dataErrorKey(null)).toBeNull()
  })
})

describe('rétablir, invalidation, sélecteur de flux', () => {
  it('seule une correction active se rétablit, et avec le droit', () => {
    expect(canRestore({ status: 'active' }, true)).toBe(true)
    expect(canRestore({ status: 'active' }, false)).toBe(false)
    for (const s of ['reverted', 'superseded'] as const) expect(canRestore({ status: s }, true)).toBe(false)
  })
  it('invalide la vue, les séries et le diagramme de l’usine, les stocks et les coûts ; pas le reste', () => {
    for (const k of [['data', 'hours', 'f'], ['graph', null, 'hour'], ['series', {}], ['entity-series', 'x'], ['storage-state', 'e'], ['costs', 'bill'], ['bill', 'a'], ['flows', 'overview']]) {
      expect(isDataAffectedKey(k), String(k[0])).toBe(true)
    }
    for (const k of [['tree'], ['resources'], ['projects'], ['admin', 'users'], ['site', 'settings']]) expect(isDataAffectedKey(k), String(k[0])).toBe(false)
  })
  const tree: TreeNodeDto = { type: 'site', code: 's', name: 'Usine', children: [
    { type: 'zone', code: 'z1', name: 'Production', children: [{ type: 'entity', code: 'comp', name: 'Compresseur' }, { type: 'zone', code: 'z1a', name: 'Atelier', children: [{ type: 'entity', code: 'four', name: 'Four' }] }] },
    { type: 'zone', code: 'z2', name: 'Utilités', children: [{ type: 'entity', code: 'tab', name: 'Tableau' }] },
  ] }
  const flow = (code: string, over: Partial<FlowOverview> = {}): FlowOverview => {
    const [path, resource] = code.split(':')
    const [from, to] = path.split('>')
    return { code, resource, from, to, from_name: from, to_name: to, mode: 'measured', unit: 'kWh' } as FlowOverview & typeof over
  }
  it('zone la plus proche de chaque équipement', () => {
    const z = zoneByEntity(tree)
    expect(z.get('comp')).toBe('Production')
    expect(z.get('four')).toBe('Atelier')
    expect(z.get('tab')).toBe('Utilités')
    expect(zoneByEntity(null).size).toBe(0)
  })
  it('groupé par zone d’origine, zone inconnue en dernier, recherche sans accents ni casse', () => {
    const flows = [flow('tab>comp:elec'), flow('comp>res:air'), flow('ext>comp:elec', {}), flow('four>res:air')]
    const res = (c: string) => (c === 'air' ? 'Air comprimé' : 'Électricité')
    const g = groupFlows(flows, zoneByEntity(tree), '', res)
    expect(g.map((x) => x.zone)).toEqual(['Production', 'Atelier', 'Utilités', ''])
    expect(g[0].flows.map((f) => f.code)).toEqual(['comp>res:air'])
    expect(groupFlows(flows, zoneByEntity(tree), 'ELECTRICITE comp', res).flatMap((x) => x.flows.map((f) => f.code))).toEqual(['tab>comp:elec', 'ext>comp:elec'])
    expect(groupFlows(flows, zoneByEntity(tree), 'zzz', res)).toEqual([])
  })
})
