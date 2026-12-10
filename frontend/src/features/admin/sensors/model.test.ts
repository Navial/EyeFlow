import { beforeEach, describe, expect, it } from 'vitest'
import type { IngestToken, SensorRow } from '../../../api/sensors'
import { setCurrentLang } from '../../../i18n/core'
import {
  DEFAULT_SENSOR_SORT, NO_SENSOR_FILTERS, applySensorFilters, collectorUrl, filterSensors, hasSensorFilters, hoursSinceReading, nextSensorSort, offReason, sensorCounts,
  sensorLink, sensorTarget, sensorView, sortSensors, sortSensorsBy, sortTokens, tokenName, viewHint, viewText,
} from './model'

const NOW = Date.parse('2026-12-10T12:00:00+01:00')
const sensor = (code: string, over: Partial<SensorRow> = {}): SensorRow => ({
  code, model: null, protocol: 'other', status: 'installed', kind: 'flow', flow_code: 'a>b:elec', from_name: 'Tableau', to_name: 'Compresseur', level_entity: null,
  level_entity_name: null, level_resource: null, ingestable: true, state: 'ok', last_reading: { ts: '2026-12-10T11:30:00+01:00', value: 1, received_at: '2026-12-10T11:31:00+01:00' },
  reading_count: 3, ...over,
})
const never = sensor('never', { state: 'never', last_reading: null, reading_count: 0 })
const silent = sensor('silent', { state: 'silent', last_reading: { ts: '2026-12-10T07:00:00+01:00', value: 1, received_at: '2026-12-10T07:01:00+01:00' } })
const older = sensor('older', { state: 'silent', last_reading: { ts: '2026-12-09T07:00:00+01:00', value: 1, received_at: '2026-12-09T07:01:00+01:00' } })
const ok = sensor('ok')
const planned = sensor('planned', { status: 'planned', ingestable: false, state: null, last_reading: null, reading_count: 0 })
const simulated = sensor('sim', { protocol: 'simulated', ingestable: false, state: null, last_reading: null, reading_count: 0 })
const ALL = [ok, simulated, planned, never, silent, older]

beforeEach(() => setCurrentLang('fr'))
const plain = (text: string): string => text.replace(/[\u00a0\u202f]/g, ' ')            // la typographie française met une espace insécable avant « : »

describe('état d’un capteur', () => {
  it('un capteur simulé n’a pas d’état de réception ; un capteur qui ne reçoit rien est « hors service »', () => {
    expect(ALL.map(sensorView)).toEqual(['ok', 'simulated', 'off', 'never', 'silent', 'silent'])
  })
  it('pourquoi un capteur hors service ne reçoit rien', () => {
    expect(['planned', 'faulty', 'removed', 'installed'].map((status) => offReason({ status }))).toEqual(['planned', 'faulty', 'removed', 'unlinked'])
  })
  it('les textes d’état disent la durée du silence, sans inventer de durée quand rien n’a été reçu', () => {
    expect(viewText('ok', ok, NOW)).toBe('En ordre')
    expect(viewText('never', never, NOW)).toBe('Jamais reçu')
    expect(viewText('silent', silent, NOW)).toBe('Muet depuis 5 h')
    expect(viewText('silent', older, NOW)).toBe('Muet depuis 1 j 5 h')
    expect(viewText('silent', { status: 'installed', last_reading: null }, NOW)).toBe('Muet')
    expect(viewText('off', planned, NOW)).toBe('Prévu, pas encore posé')
    expect(viewText('simulated', simulated, NOW)).toBe('Simulé')
  })
  it('heures depuis la dernière lecture : arrondies vers le bas, jamais négatives', () => {
    expect(hoursSinceReading(silent, NOW)).toBe(5)
    expect(hoursSinceReading(sensor('futur', { last_reading: { ts: '2026-12-10T14:00:00+01:00', value: 1, received_at: '' } }), NOW)).toBe(0)
    expect(hoursSinceReading(never, NOW)).toBeNull()
  })
})

describe('liste des capteurs', () => {
  it('pastilles : muets, jamais reçus, hors service (les simulés et ceux en ordre n’en ont pas)', () => {
    expect(sensorCounts(ALL)).toEqual({ silent: 2, never: 1, off: 1 })
    expect(sensorCounts([ok, simulated])).toEqual({ silent: 0, never: 0, off: 0 })
  })
  it('un filtre garde les capteurs de son état ; sans filtre, tous', () => {
    expect(filterSensors(ALL, 'silent').map((s) => s.code)).toEqual(['silent', 'older'])
    expect(filterSensors(ALL, 'never').map((s) => s.code)).toEqual(['never'])
    expect(filterSensors(ALL, 'off').map((s) => s.code)).toEqual(['planned'])
    expect(filterSensors(ALL, null)).toHaveLength(6)
  })
  it('tri : le muet depuis le plus longtemps d’abord, puis jamais reçu, en ordre, hors service, simulés', () => {
    expect(sortSensors(ALL).map((s) => s.code)).toEqual(['older', 'silent', 'never', 'ok', 'planned', 'sim'])
  })
  it('ce que mesure le capteur : le trajet du flux, ou le stock ; le code à défaut de nom', () => {
    expect(sensorTarget(ok)).toBe('Tableau → Compresseur')
    expect(sensorTarget(sensor('x', { from_name: null, to_name: null }))).toBe('a>b:elec')
    const level = sensor('niv', { kind: 'level', flow_code: null, from_name: null, to_name: null, level_entity: 'citerne', level_entity_name: 'Citerne mazout' })
    expect(plain(sensorTarget(level))).toBe('Niveau : Citerne mazout')
    expect(plain(sensorTarget({ ...level, level_entity_name: null }))).toBe('Niveau : citerne')
  })
})

describe('recherche, tri par colonne, lien et explication', () => {
  const level = sensor('niv', { kind: 'level', flow_code: null, from_name: null, to_name: null, level_entity: 'citerne', level_entity_name: 'Citerne mazout', model: 'Radar Ö' })
  const codes = (rows: SensorRow[]) => rows.map((s) => s.code)
  const WITH = [...ALL, level]

  it('recherche : code, modèle, ce que le capteur mesure, code du flux ; sans accents ni majuscules ; tous les mots', () => {
    const f = (text: string) => codes(applySensorFilters(WITH, { ...NO_SENSOR_FILTERS, text }))
    expect(f('CITERNE')).toEqual(['niv'])
    expect(f('radar o')).toEqual(['niv'])                                   // modèle « Radar Ö »
    expect(f('compresseur tableau')).toHaveLength(6)                        // les six capteurs de flux
    expect(f('a>b:elec')).toHaveLength(6)
    expect(f('planned')).toEqual(['planned'])
    expect(f('zzz')).toEqual([])
    expect(f('   ')).toHaveLength(7)                                        // que des espaces : pas de filtre
  })
  it('type et état se combinent avec la recherche', () => {
    expect(codes(applySensorFilters(WITH, { text: '', kind: 'level', view: null }))).toEqual(['niv'])
    expect(codes(applySensorFilters(WITH, { text: '', kind: 'flow', view: 'silent' }))).toEqual(['silent', 'older'])
    expect(codes(applySensorFilters(WITH, { text: 'older', kind: 'flow', view: 'silent' }))).toEqual(['older'])
    expect(codes(applySensorFilters(WITH, { text: 'older', kind: 'level', view: null }))).toEqual([])
  })
  it('« filtres actifs » : texte non vide, type ou état choisi', () => {
    expect(hasSensorFilters(NO_SENSOR_FILTERS)).toBe(false)
    expect(hasSensorFilters({ ...NO_SENSOR_FILTERS, text: '  ' })).toBe(false)
    expect([{ text: 'a' }, { kind: 'flow' }, { view: 'never' }].map((p) => hasSensorFilters({ ...NO_SENSOR_FILTERS, ...p } as never))).toEqual([true, true, true])
  })
  it('tri par colonne ; ordre inversé ; égalités par code', () => {
    const by = (key: 'sensor' | 'target' | 'state' | 'last', dir: 'asc' | 'desc') => codes(sortSensorsBy(WITH, { key, dir }))
    expect(by('state', 'asc')).toEqual(codes(sortSensors(WITH)))
    expect(by('sensor', 'asc')).toEqual(['never', 'niv', 'ok', 'older', 'planned', 'silent', 'sim'])
    expect(by('sensor', 'desc')).toEqual(['sim', 'silent', 'planned', 'older', 'ok', 'niv', 'never'])
    expect(by('last', 'asc')).toEqual(['never', 'planned', 'sim', 'older', 'silent', 'niv', 'ok'])    // sans lecture d'abord, puis la plus ancienne
    expect(by('target', 'asc')[0]).toBe('niv')                              // « Niveau : … » avant « Tableau → … »
    expect(by('target', 'desc')[0]).not.toBe('niv')
  })
  it('clic sur un en-tête : même colonne = inverse, autre colonne = croissant', () => {
    expect(nextSensorSort(DEFAULT_SENSOR_SORT, 'state')).toEqual({ key: 'state', dir: 'desc' })
    expect(nextSensorSort({ key: 'state', dir: 'desc' }, 'sensor')).toEqual({ key: 'sensor', dir: 'asc' })
  })
  it('lien : onglet Valeur du flux, fiche du stock ; rien si on ne sait pas où le capteur est relié', () => {
    expect(sensorLink(ok)).toEqual({ route: 'flux', params: { flow: 'a>b:elec', step: 'valeur' }, label: 'admin.sensors.act.flow' })
    expect(sensorLink(level)).toEqual({ route: 'consommations', params: { entity: 'citerne' }, label: 'admin.sensors.act.level' })
    expect(sensorLink(sensor('x', { flow_code: null }))).toBeNull()
    expect(sensorLink({ ...level, level_entity: null })).toBeNull()
  })
  it('explication de l’état : seulement pour « hors service » (par cause) et « simulé » ; les autres se lisent d’eux-mêmes', () => {
    for (const [v, s] of [['ok', ok], ['never', never], ['silent', silent]] as const) expect(viewHint(v, s)).toBeNull()
    expect(plain(viewHint('off', sensor('f', { status: 'faulty' }))!)).toContain('Déclaré en panne')
    expect(plain(viewHint('off', planned)!)).toContain('Matériel prévu')
    expect(plain(viewHint('off', sensor('r', { status: 'removed' }))!)).toContain('Retiré')
    expect(plain(viewHint('simulated', simulated)!)).toContain('simulateur')
  })
})

describe('jetons', () => {
  const tok = (id: number, revoked: string | null): IngestToken => ({ id, name: `t${id}`, prefix: 'fmi_x', created_at: '', created_by_name: null, last_used_at: null, revoked_at: revoked })
  it('les jetons actifs d’abord, du plus récent au plus ancien ; les révoqués ensuite', () => {
    expect(sortTokens([tok(1, null), tok(2, '2026-12-01'), tok(3, null), tok(4, '2026-12-02')]).map((t) => t.id)).toEqual([3, 1, 4, 2])
  })
  it('nom : espaces retirés ; vide ou trop long refusé', () => {
    expect(tokenName('  Atelier  ')).toBe('Atelier')
    expect(tokenName('   ')).toBeNull()
    expect(tokenName('x'.repeat(81))).toBeNull()
    expect(tokenName('x'.repeat(80))).toBe('x'.repeat(80))
  })
  it('adresse du collecteur : l’origine, sans barre finale', () => {
    expect(collectorUrl('https://bepos.be/')).toBe('https://bepos.be')
    expect(collectorUrl('http://localhost:5173')).toBe('http://localhost:5173')
  })
})
